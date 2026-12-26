#!/usr/bin/env python3
"""Eight Arms, One Ramen Pot.

A deterministic, programmatic drawing for the make.fun bounty of the same
name.  The grader environment promises nothing beyond the Python standard
library, so this file carries its own tiny raster engine: scanline polygon
fills, ellipses, thick Bezier strokes, alpha layers with box blur for the
shadows and steam, a radial-gradient background, 2x supersampling with a
box downscale, and a hand-written PNG encoder (zlib + struct).  No third
party imports, no randomness -- the same bytes come out every run.

Run:  python3 main.py            (writes /output/entry.png)
Local testing may override the output directory with MAKEFUN_OUTPUT_DIR.
"""

import binascii
import math
import os
import struct
import zlib

S = 2  # supersampling factor: draw at 2048, shrink to 1024
SIZE = 1024
W = SIZE * S

# Palette (warm kitchen, no pure-black outlines)
BG_EDGE = (245, 213, 138)       # #F5D58A
BG_CENTER = (255, 240, 186)     # #FFF0BA
OCTO = (217, 117, 104)          # #D97568
OCTO_DARK = (142, 70, 80)       # #8E4650
OCTO_LIGHT = (243, 169, 154)    # #F3A99A
HAT = (255, 245, 218)           # #FFF5DA
POT = (66, 80, 86)              # softened #39454A family
POT_DARK = (57, 69, 74)         # #39454A
POT_RIM = (170, 181, 170)       # #AAB5AA
NOODLE = (246, 200, 95)         # #F6C85F
NOODLE_DARK = (201, 138, 52)
SOUP = (217, 138, 67)           # #D98A43
SCALLION = (110, 152, 96)       # #6E9860
CREAM = (255, 250, 235)


def p(x, y):
    return (x * S, y * S)


def box(x0, y0, x1, y1):
    return [x0 * S, y0 * S, x1 * S, y1 * S]


def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


# --------------------------------------------------------------------------
# Tiny raster engine.  All coordinates here are in supersampled pixels.
# Fills write whole spans with slice assignment (C-speed memcpy); Python
# only loops over rows, edges and stamp centres.
# --------------------------------------------------------------------------

class Canvas:
    def __init__(self, width=W, height=W):
        self.w = width
        self.h = height
        self.buf = bytearray(width * height * 3)

    def span(self, y, x0, x1, colour_bytes):
        if y < 0 or y >= self.h:
            return
        x0 = max(0, int(x0))
        x1 = min(self.w, int(x1))
        if x1 <= x0:
            return
        start = (y * self.w + x0) * 3
        self.buf[start:start + (x1 - x0) * 3] = colour_bytes * (x1 - x0)

    def radial_gradient(self, cx, cy, centre, edge, radius):
        """Warm glow behind the chef; blocky in x/y by a few pixels, which
        is far below one colour step of this gentle gradient."""
        block = 32
        cache = {}
        row_template = None
        for y in range(self.h):
            if y % 4 == 0:
                row_template = bytearray(self.w * 3)
                dy = (y + 2 - cy) / 0.92
                for bx in range(0, self.w, block):
                    dx = bx + block // 2 - cx
                    bucket = int(math.hypot(dx, dy) / 10)
                    colour = cache.get(bucket)
                    if colour is None:
                        t = min(1.0, bucket * 10 / radius)
                        colour = bytes(lerp(centre, edge, t ** 1.25))
                        cache[bucket] = colour
                    row_template[bx * 3:(bx + block) * 3] = colour * block
            start = y * self.w * 3
            self.buf[start:start + self.w * 3] = row_template

    def polygon(self, pts, fill):
        """Scanline fill.  `fill` is an RGB tuple or a callable taking the
        1024-space y of the row and returning an RGB tuple (gradients)."""
        rows = {}
        n = len(pts)
        for i in range(n):
            x0, y0 = pts[i]
            x1, y1 = pts[(i + 1) % n]
            if y0 == y1:
                continue
            if y0 > y1:
                x0, y0, x1, y1 = x1, y1, x0, y0
            ya = max(0, math.ceil(y0 - 0.5))
            yb = min(self.h - 1, math.ceil(y1 - 0.5) - 1)
            slope = (x1 - x0) / (y1 - y0)
            for y in range(ya, yb + 1):
                rows.setdefault(y, []).append(x0 + (y + 0.5 - y0) * slope)
        for y, xs in rows.items():
            xs.sort()
            colour = fill(y / S) if callable(fill) else fill
            colour_bytes = bytes(colour)
            for i in range(0, len(xs) - 1, 2):
                self.span(y, math.ceil(xs[i] - 0.5), math.ceil(xs[i + 1] - 0.5),
                          colour_bytes)

    def ellipse(self, bbox, fill=None, outline=None, width=1):
        x0, y0, x1, y1 = bbox
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        rx, ry = (x1 - x0) / 2, (y1 - y0) / 2
        if fill is not None and rx > 0 and ry > 0:
            colour_bytes = bytes(fill)
            for y in range(max(0, int(y0)), min(self.h, math.ceil(y1))):
                t = (y + 0.5 - cy) / ry
                if abs(t) >= 1:
                    continue
                dx = rx * math.sqrt(1 - t * t)
                self.span(y, math.ceil(cx - dx - 0.5), math.ceil(cx + dx - 0.5),
                          colour_bytes)
        if outline is not None:
            pts = [(cx + rx * math.cos(a), cy + ry * math.sin(a))
                   for a in [i * math.pi / 36 for i in range(72)]]
            self.line(pts + [pts[0]], fill=outline, width=width)

    def rectangle(self, bbox, fill):
        x0, y0, x1, y1 = (int(v) for v in bbox)
        colour_bytes = bytes(fill)
        for y in range(max(0, y0), min(self.h, y1)):
            self.span(y, x0, x1, colour_bytes)

    def rounded_rectangle(self, bbox, radius=0, fill=None, outline=None, width=1):
        x0, y0, x1, y1 = bbox
        r = min(radius, (x1 - x0) / 2, (y1 - y0) / 2)
        if fill is not None:
            colour_bytes = bytes(fill)
            for y in range(max(0, int(y0)), min(self.h, math.ceil(y1))):
                inset = 0
                if y + 0.5 < y0 + r:
                    d = (y0 + r) - (y + 0.5)
                    inset = r - math.sqrt(max(0.0, r * r - d * d))
                elif y + 0.5 > y1 - r:
                    d = (y + 0.5) - (y1 - r)
                    inset = r - math.sqrt(max(0.0, r * r - d * d))
                self.span(y, math.ceil(x0 + inset - 0.5),
                          math.ceil(x1 - inset - 0.5), colour_bytes)
        if outline is not None:
            pts = []
            for cx, cy, start in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0),
                                  (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
                for i in range(13):
                    a = math.radians(start + i * 7.5)
                    pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
            self.line(pts + [pts[0]], fill=outline, width=width)

    def stamp(self, cx, cy, radius, colour_bytes):
        r = radius
        for y in range(math.floor(cy - r), math.ceil(cy + r) + 1):
            dy = y + 0.5 - cy
            if abs(dy) > r:
                continue
            dx = math.sqrt(r * r - dy * dy)
            self.span(y, math.ceil(cx - dx - 0.5), math.ceil(cx + dx - 0.5),
                      colour_bytes)

    def line(self, pts, fill, width=1):
        """Thick polyline with round joints/caps, via circle stamps."""
        colour_bytes = bytes(fill)
        radius = width / 2
        step = max(2.0, radius * 0.55)
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            dist = math.hypot(x1 - x0, y1 - y0)
            count = max(1, int(dist / step))
            for i in range(count + 1):
                t = i / count
                self.stamp(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t,
                           radius, colour_bytes)

    def arc(self, bbox, start, end, fill, width=1):
        x0, y0, x1, y1 = bbox
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        rx, ry = (x1 - x0) / 2, (y1 - y0) / 2
        steps = max(8, int(abs(end - start) / 6))
        pts = []
        for i in range(steps + 1):
            a = math.radians(start + (end - start) * i / steps)
            pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
        self.line(pts, fill=fill, width=width)


class AlphaLayer:
    """Single-channel layer over a bounding box, for shadows and steam.
    Stamps set alpha, a separable box blur softens it, then it is blended
    over the canvas in one colour."""

    def __init__(self, bbox):
        self.x0, self.y0, self.x1, self.y1 = (int(v) for v in bbox)
        self.w = self.x1 - self.x0
        self.h = self.y1 - self.y0
        self.rows = [bytearray(self.w) for _ in range(self.h)]

    def stamp(self, cx, cy, radius, alpha):
        cx -= self.x0
        cy -= self.y0
        value = bytes([alpha])
        for y in range(max(0, math.floor(cy - radius)),
                       min(self.h, math.ceil(cy + radius) + 1)):
            dy = y + 0.5 - cy
            if abs(dy) > radius:
                continue
            dx = math.sqrt(radius * radius - dy * dy)
            xa = max(0, math.ceil(cx - dx - 0.5))
            xb = min(self.w, math.ceil(cx + dx - 0.5))
            if xb > xa:
                self.rows[y][xa:xb] = value * (xb - xa)

    def line(self, pts, width, alpha):
        radius = width / 2
        step = max(3.0, radius * 0.6)
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            dist = math.hypot(x1 - x0, y1 - y0)
            count = max(1, int(dist / step))
            for i in range(count + 1):
                t = i / count
                self.stamp(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, radius, alpha)

    def ellipse(self, bbox, alpha):
        x0, y0, x1, y1 = bbox
        cx, cy = (x0 + x1) / 2 - self.x0, (y0 + y1) / 2 - self.y0
        rx, ry = (x1 - x0) / 2, (y1 - y0) / 2
        value = bytes([alpha])
        for y in range(max(0, int(cy - ry)), min(self.h, math.ceil(cy + ry))):
            t = (y + 0.5 - cy) / ry
            if abs(t) >= 1:
                continue
            dx = rx * math.sqrt(1 - t * t)
            xa = max(0, math.ceil(cx - dx - 0.5))
            xb = min(self.w, math.ceil(cx + dx - 0.5))
            if xb > xa:
                self.rows[y][xa:xb] = value * (xb - xa)

    def blur(self, radius):
        if radius <= 0:
            return
        # horizontal pass
        for y in range(self.h):
            row = self.rows[y]
            out = bytearray(self.w)
            window = sum(row[:radius + 1])
            for x in range(self.w):
                lo = max(0, x - radius)
                hi = min(self.w - 1, x + radius)
                out[x] = window // (hi - lo + 1)
                if x - radius >= 0:
                    window -= row[x - radius]
                if x + radius + 1 < self.w:
                    window += row[x + radius + 1]
            self.rows[y] = out
        # vertical pass
        col_sums = [0] * self.w
        for y in range(min(self.h, radius + 1)):
            row = self.rows[y]
            for x in range(self.w):
                col_sums[x] += row[x]
        blurred = []
        for y in range(self.h):
            lo = max(0, y - radius)
            hi = min(self.h - 1, y + radius)
            count = hi - lo + 1
            blurred.append(bytearray(v // count for v in col_sums))
            if y - radius >= 0:
                row = self.rows[y - radius]
                for x in range(self.w):
                    col_sums[x] -= row[x]
            if y + radius + 1 < self.h:
                row = self.rows[y + radius + 1]
                for x in range(self.w):
                    col_sums[x] += row[x]
        self.rows = blurred

    def composite(self, canvas, colour):
        cr, cg, cb = colour
        buf = canvas.buf
        for y in range(self.h):
            cy = self.y0 + y
            if cy < 0 or cy >= canvas.h:
                continue
            row = self.rows[y]
            base = (cy * canvas.w + self.x0) * 3
            for x, alpha in enumerate(row):
                if alpha:
                    i = base + x * 3
                    inv = 255 - alpha
                    buf[i] = (cr * alpha + buf[i] * inv) // 255
                    buf[i + 1] = (cg * alpha + buf[i + 1] * inv) // 255
                    buf[i + 2] = (cb * alpha + buf[i + 2] * inv) // 255


def _average_bytes(a, b):
    """Per-byte floor average of two equal-length byte strings, computed
    with SWAR big-int arithmetic (no cross-byte carries)."""
    mask7f = int.from_bytes(b"\x7f" * len(a), "big")
    mask01 = int.from_bytes(b"\x01" * len(a), "big")
    ai = int.from_bytes(a, "big")
    bi = int.from_bytes(b, "big")
    avg = ((ai >> 1) & mask7f) + ((bi >> 1) & mask7f) + (ai & bi & mask01)
    return avg.to_bytes(len(a), "big")


def downscale(canvas):
    """2x box downscale to SIZE x SIZE, returning raw RGB rows."""
    rows = []
    buf = canvas.buf
    stride = canvas.w * 3
    for y in range(SIZE):
        top = buf[(2 * y) * stride:(2 * y + 1) * stride]
        bottom = buf[(2 * y + 1) * stride:(2 * y + 2) * stride]
        paired = _average_bytes(bytes(top), bytes(bottom))
        out = bytearray(SIZE * 3)
        for channel in range(3):
            chan = paired[channel::3]
            out[channel::3] = _average_bytes(chan[0::2], chan[1::2])
        rows.append(bytes(out))
    return rows


def encode_png(rows, width=SIZE, height=SIZE):
    raw = b"".join(b"\x00" + row for row in rows)

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", binascii.crc32(kind + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


# --------------------------------------------------------------------------
# Scene drawing.  Coordinates below are in 1024-space; helpers scale them.
# --------------------------------------------------------------------------

def cubic(p0, p1, p2, p3, n=64):
    """Sample a cubic Bezier curve (points in 1024-space)."""
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        x = u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0]
        y = u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def path_of(segments, n=48):
    pts = []
    for seg in segments:
        sampled = cubic(*seg, n=n)
        pts.extend(sampled[1:] if pts else sampled)
    return pts


def line(draw, pts, width, fill):
    draw.line([p(x, y) for x, y in pts], fill=fill, width=width * S)


def tube_polygon(center, widths):
    """Offset a centerline along its normals to build a tapered tube."""
    left, right = [], []
    for i, (x, y) in enumerate(center):
        if i == 0:
            dx, dy = center[1][0] - x, center[1][1] - y
        elif i == len(center) - 1:
            dx, dy = x - center[i - 1][0], y - center[i - 1][1]
        else:
            dx, dy = center[i + 1][0] - center[i - 1][0], center[i + 1][1] - center[i - 1][1]
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length, dx / length
        half = widths[i] / 2
        left.append((x + nx * half, y + ny * half))
        right.append((x - nx * half, y - ny * half))
    return left + right[::-1]


def tentacle(draw, segments, w0, w1, sucker_side=1, suckers=True):
    """Draw one tentacle: dark under-shape, main shape, suckers, highlight."""
    center = path_of(segments)
    count = len(center)
    widths = []
    for i in range(count):
        t = i / (count - 1)
        # gentle bulge near the root, steady taper to the tip
        widths.append((w0 + (w1 - w0) * t) * (1 + 0.16 * math.sin(math.pi * min(t * 1.6, 1))))
    # dark under-shape gives a soft outline without a hard black edge
    dark = tube_polygon(center, [w + 9 for w in widths])
    draw.polygon([p(x, y) for x, y in dark], fill=OCTO_DARK)
    main = tube_polygon(center, widths)
    draw.polygon([p(x, y) for x, y in main], fill=OCTO)
    # round root and tip caps
    for (x, y), w in ((center[0], widths[0]), (center[-1], widths[-1])):
        draw.ellipse(box(x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=OCTO)
    # warm highlight running along the upper side
    hi = []
    for i, (x, y) in enumerate(center):
        if i in (0, count - 1):
            continue
        dx = center[i + 1][0] - center[i - 1][0]
        dy = center[i + 1][1] - center[i - 1][1]
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length, dx / length
        if ny > 0:  # keep the highlight on the lamp side
            nx, ny = -nx, -ny
        hi.append((x + nx * widths[i] * 0.26, y + ny * widths[i] * 0.26))
    line(draw, hi[4:-4], 6, (233, 143, 129))
    if suckers:
        for frac in (0.30, 0.45, 0.60, 0.74, 0.86):
            i = int(frac * (count - 1))
            x, y = center[i]
            dx = center[i + 1][0] - center[i - 1][0]
            dy = center[i + 1][1] - center[i - 1][1]
            length = math.hypot(dx, dy) or 1.0
            nx, ny = -dy / length * sucker_side, dx / length * sucker_side
            r = max(4.0, widths[i] * 0.20)
            cx, cy = x + nx * widths[i] * 0.20, y + ny * widths[i] * 0.20
            draw.ellipse(box(cx - r, cy - r * 0.82, cx + r, cy + r * 0.82),
                         fill=(250, 205, 190), outline=OCTO_DARK, width=2 * S)
    return center[-1]


def grip(draw, x, y, r=17):
    """A little curled tip wrapped around whatever the tentacle holds."""
    draw.ellipse(box(x - r, y - r, x + r, y + r), fill=OCTO,
                 outline=OCTO_DARK, width=3 * S)
    draw.arc(box(x - r * 0.55, y - r * 0.55, x + r * 0.55, y + r * 0.55),
             start=300, end=170, fill=OCTO_DARK, width=3 * S)


def noodle_strand(draw, segments, width=9, dark=True):
    pts = path_of(segments, n=56)
    if dark:
        line(draw, pts, width + 5, NOODLE_DARK)
    line(draw, pts, width, NOODLE)


def background(draw):
    draw.radial_gradient(520 * S, 400 * S, BG_CENTER, BG_EDGE, 980 * S)
    # quiet kitchen shapes, kept soft so the chef stays the subject
    soft = (232, 190, 112)
    softer = (240, 205, 130)
    # window, upper right
    draw.rounded_rectangle(box(806, 96, 964, 316), radius=18 * S, fill=softer)
    draw.rounded_rectangle(box(822, 112, 948, 300), radius=12 * S, fill=(255, 244, 205))
    draw.line([p(885, 112), p(885, 300)], fill=soft, width=8 * S)
    draw.line([p(822, 206), p(948, 206)], fill=soft, width=8 * S)
    draw.ellipse(box(896, 128, 936, 168), fill=(255, 214, 120))  # low sun
    # shelf with jars, upper left
    draw.rounded_rectangle(box(52, 252, 252, 268), radius=6 * S, fill=soft)
    for x, w, h, c in ((72, 44, 62, (226, 160, 110)), (132, 36, 48, (214, 140, 100)),
                       (184, 48, 70, (232, 178, 118))):
        draw.rounded_rectangle(box(x, 252 - h, x + w, 252), radius=8 * S, fill=c)
        draw.rounded_rectangle(box(x + 4, 252 - h - 10, x + w - 4, 252 - h + 4),
                               radius=4 * S, fill=soft)
    # hanging lamp, top left of centre
    draw.line([p(250, 0), p(250, 92)], fill=(196, 146, 84), width=6 * S)
    draw.polygon([p(196, 150), p(304, 150), p(268, 88), p(232, 88)], fill=(205, 120, 84))
    draw.ellipse(box(228, 138, 272, 172), fill=(255, 232, 160))
    # counter the pot and bowl sit on
    draw.rectangle(box(0, 902, 1024, 1024), fill=(203, 144, 88))
    draw.ellipse(box(-160, 862, 1184, 946), fill=(219, 162, 102))


def soft_shadow(canvas, cx, cy, rx, ry, alpha=90):
    pad = 40
    layer = AlphaLayer(box(cx - rx - pad, cy - ry - pad,
                           cx + rx + pad, cy + ry + pad))
    layer.ellipse(box(cx - rx, cy - ry, cx + rx, cy + ry), alpha)
    layer.blur(16 * S)
    layer.composite(canvas, (120, 70, 40))


def head(draw):
    # blob-shaped head via a closed Bezier outline, filled with a gradient
    outline = []
    outline += cubic((372, 470), (366, 330), (440, 238), (545, 232), n=40)
    outline += cubic((545, 232), (660, 238), (726, 332), (718, 472), n=40)[1:]
    outline += cubic((718, 472), (714, 566), (640, 624), (545, 624), n=40)[1:]
    outline += cubic((545, 624), (452, 624), (376, 562), (372, 470), n=40)[1:]
    # dark under-shape, slightly larger, as the soft outline
    cx, cy = 545, 428
    grown = [(cx + (x - cx) * 1.028, cy + (y - cy) * 1.028) for x, y in outline]
    draw.polygon([p(x, y) for x, y in grown], fill=OCTO_DARK)

    def gradient(y):
        t = min(1.0, max(0.0, (y - 220) / 420))
        return lerp((236, 146, 130), (208, 104, 96), t)

    draw.polygon([p(x, y) for x, y in outline], fill=gradient)
    # freckle spots and a warm sheen from the lamp
    for x, y, r in ((430, 330, 13), (462, 300, 9), (660, 320, 11), (688, 372, 8),
                    (404, 392, 8)):
        draw.ellipse(box(x - r, y - r * 0.8, x + r, y + r * 0.8), fill=(226, 132, 116))
    sheen = path_of([((438, 292), (470, 262), (520, 250), (566, 258))])
    line(draw, sheen, 13, OCTO_LIGHT)
    # blush
    for x in (432, 658):
        draw.ellipse(box(x - 30, 478, x + 30, 512), fill=(240, 150, 138))
    # eyes, pupils pulled down-left toward the pot: total concentration
    for ex in (478, 612):
        draw.ellipse(box(ex - 40, 392, ex + 40, 472), fill=CREAM,
                     outline=OCTO_DARK, width=4 * S)
        draw.ellipse(box(ex - 37, 410, ex + 1, 466), fill=(74, 44, 48))
        draw.ellipse(box(ex - 27, 418, ex - 11, 434), fill=(255, 255, 255))
        draw.ellipse(box(ex - 9, 444, ex, 453), fill=(255, 240, 220))
        # upper lid line
        lid = path_of([((ex - 40, 420), (ex - 18, 392), (ex + 20, 392), (ex + 40, 418))])
        line(draw, lid, 7, OCTO_DARK)
    # brows angled in and down -- focused, not cross
    line(draw, [(444, 368), (508, 386)], 10, OCTO_DARK)
    line(draw, [(646, 368), (584, 386)], 10, OCTO_DARK)
    # small, determined mouth, slightly off to one side
    mouth = path_of([((524, 524), (536, 532), (552, 532), (566, 522))])
    line(draw, mouth, 8, OCTO_DARK)
    line(draw, [(566, 522), (574, 524)], 7, OCTO_DARK)


def chef_hat(draw):
    # puffy top: overlapping cream lobes with soft shading
    for x, y, rx, ry in ((545, 150, 150, 96), (452, 182, 82, 72), (640, 182, 82, 72),
                         (545, 118, 104, 78)):
        draw.ellipse(box(x - rx, y - ry, x + rx, y + ry), fill=HAT,
                     outline=(216, 188, 150), width=4 * S)
    draw.ellipse(box(448, 98, 548, 152), fill=(255, 251, 238))  # top sheen
    for seg in (((470, 196), (486, 160), (500, 140), (522, 128)),
                ((622, 196), (610, 162), (598, 142), (578, 130))):
        line(draw, path_of([seg]), 6, (232, 208, 168))
    # band
    draw.rounded_rectangle(box(408, 216, 682, 292), radius=26 * S, fill=HAT,
                           outline=(216, 188, 150), width=4 * S)
    draw.line([p(424, 276), p(666, 276)], fill=(232, 208, 168), width=5 * S)
    # the little accident: a noodle looped diagonally around the hat band
    # (two strands, so it reads as noodles and not a headband), one end
    # dangling down the right side waiting to be untangled
    for dy in (0, 15):
        loop = path_of([((414, 240 + dy), (502, 226 + dy), (606, 238 + dy),
                         (680, 268 + dy))], n=56)
        line(draw, loop, 12, NOODLE_DARK)
        line(draw, loop, 7, NOODLE)
    noodle_strand(draw, [((680, 276), (714, 306), (722, 352), (704, 390)),
                         ((704, 390), (692, 416), (714, 430), (730, 412))], width=8)
    noodle_strand(draw, [((414, 244), (400, 268), (404, 292), (420, 304))], width=7)


def pot(draw):
    # handles first, behind the body
    for seg in (((92, 724), (48, 736), (48, 786), (96, 798)),
                ((482, 724), (526, 736), (526, 786), (478, 798))):
        line(draw, path_of([seg]), 17, POT_DARK)
        line(draw, path_of([seg]), 7, (96, 112, 116))
    # body
    body = [(78, 700), (496, 700), (472, 884), (430, 922), (144, 922), (102, 884)]
    draw.polygon([p(x, y) for x, y in body], fill=POT)
    draw.ellipse(box(102, 856, 472, 946), fill=POT)
    draw.rectangle(box(102, 700, 472, 902), fill=POT)
    # sheen stripe upper left
    sheen = path_of([((150, 730), (140, 800), (148, 862), (168, 896))])
    line(draw, sheen, 16, (116, 134, 136))
    band = path_of([((104, 824), (220, 842), (354, 842), (470, 824))], n=40)
    line(draw, band, 7, (96, 112, 116))
    for x in (128, 446):  # rivets
        draw.ellipse(box(x - 8, 736, x + 8, 752), fill=POT_RIM)
    # rim and soup
    draw.ellipse(box(64, 652, 510, 742), fill=POT_RIM)
    draw.ellipse(box(76, 658, 498, 736), fill=(128, 142, 138))
    draw.ellipse(box(88, 664, 486, 730), fill=SOUP)
    draw.ellipse(box(120, 672, 360, 714), fill=(232, 160, 84))  # soup sheen
    # noodles swirling in the soup
    for seg, w in ((((150, 700), (210, 682), (280, 684), (330, 698)), 9),
                   (((196, 712), (260, 696), (340, 698), (404, 708)), 8),
                   (((250, 690), (300, 678), (356, 682), (398, 694)), 7)):
        noodle_strand(draw, [seg], width=w)
    # a halved egg and scallions for colour
    draw.ellipse(box(140, 680, 202, 714), fill=CREAM)
    draw.ellipse(box(158, 688, 186, 708), fill=(244, 166, 60))
    for x, y in ((300, 706), (356, 690), (226, 686), (420, 706), (252, 714)):
        draw.ellipse(box(x - 8, y - 5, x + 8, y + 5), fill=SCALLION)
        draw.ellipse(box(x - 3, y - 2, x + 3, y + 2), fill=(168, 196, 140))


def bowl(draw):
    # foot and body
    draw.rounded_rectangle(box(664, 944, 756, 968), radius=8 * S, fill=(120, 64, 58))
    body = path_of([((548, 848), (566, 930), (626, 962), (710, 962)),
                    ((710, 962), (794, 962), (854, 930), (872, 848))], n=40)
    draw.polygon([p(x, y) for x, y in body] + [p(872, 848), p(548, 848)],
                 fill=(176, 84, 72))
    draw.ellipse(box(548, 818, 872, 884), fill=(196, 100, 84))
    draw.ellipse(box(562, 824, 858, 878), fill=SOUP)
    draw.ellipse(box(596, 830, 780, 864), fill=(232, 160, 84))
    for seg, w in ((((612, 852), (668, 838), (734, 840), (788, 852)), 8),
                   (((650, 862), (706, 850), (768, 852), (816, 860)), 7)):
        noodle_strand(draw, [seg], width=w)
    for x, y in ((640, 848), (726, 856), (790, 846)):
        draw.ellipse(box(x - 8, y - 5, x + 8, y + 5), fill=SCALLION)
    # painted stripe and sheen
    stripe = path_of([((574, 902), (650, 934), (770, 934), (846, 902))], n=40)
    line(draw, stripe, 9, (250, 214, 170))
    sheen = path_of([((596, 876), (612, 910), (640, 932), (672, 942))])
    line(draw, sheen, 11, (214, 130, 112))


def steam(canvas):
    layer = AlphaLayer(box(120, 420, 480, 680))
    for seg, w in ((((196, 642), (160, 584), (226, 540), (196, 478)), 28),
                   (((292, 648), (262, 592), (326, 552), (300, 492)), 22),
                   (((386, 642), (362, 598), (408, 564), (392, 514)), 17)):
        pts = path_of([seg], n=56)
        layer.line([p(x, y) for x, y in pts], w * S, 76)
    layer.blur(10 * S)
    layer.composite(canvas, (255, 252, 244))


def render_png():
    canvas = Canvas()
    draw = canvas
    background(draw)
    soft_shadow(canvas, 292, 928, 240, 34)
    soft_shadow(canvas, 712, 966, 190, 28)
    soft_shadow(canvas, 545, 946, 260, 30, alpha=55)

    # ---- eight tentacles, four a side, fanned out, one job each ----
    # left 1: holding the spoon, tasting as it goes
    tentacle(draw, [((392, 452), (300, 420), (214, 462), (168, 532)),
                    ((168, 532), (152, 558), (160, 578), (186, 578))],
             52, 26, sucker_side=1)
    # left 2: gripping the pot handle
    tentacle(draw, [((386, 536), (268, 572), (150, 642), (92, 724)),
                    ((92, 724), (76, 748), (86, 768), (112, 764))],
             56, 28, sucker_side=-1)
    # left 3: cradling the pot from underneath, tip curling up at its foot
    tentacle(draw, [((424, 604), (336, 738), (292, 880), (196, 934)),
                    ((196, 934), (140, 958), (96, 932), (108, 892))],
             58, 27, sucker_side=1)
    # left 4: steadying the serving bowl, visible in the gap beside the pot
    tentacle(draw, [((492, 628), (478, 742), (506, 838), (572, 882)),
                    ((572, 882), (598, 896), (620, 884), (618, 858))],
             54, 27, sucker_side=-1)
    # right 1: reaching up to untangle the noodle from the hat
    tentacle(draw, [((698, 414), (782, 362), (796, 282), (748, 232)),
                    ((748, 232), (726, 214), (702, 228), (704, 258))],
             48, 24, sucker_side=-1)
    # right 2: the big noodle toss, held high and wide of the hat arm
    tentacle(draw, [((708, 492), (828, 458), (900, 404), (910, 330)),
                    ((910, 330), (914, 298), (892, 284), (874, 302))],
             56, 27, sucker_side=1)
    # right 3: sprinkling scallions over the bowl, tip clear of the
    # tossed-noodle strands so the arm stays countable
    tentacle(draw, [((700, 558), (796, 540), (862, 578), (866, 634)),
                    ((866, 634), (868, 660), (844, 668), (834, 648))],
             50, 25, sucker_side=1)
    # right 4: chopsticks, lifting noodles from the bowl
    tentacle(draw, [((652, 624), (748, 686), (832, 726), (892, 766)),
                    ((892, 766), (912, 782), (904, 806), (880, 804))],
             54, 27, sucker_side=-1)

    head(draw)
    chef_hat(draw)
    pot(draw)
    # the pot-cradling arm wraps around the front foot of the pot, so its
    # whole run (not just the tip) stays visible and countable
    cradle = path_of([((116, 900), (210, 938), (360, 942), (466, 908))], n=56)
    line(draw, cradle, 40, OCTO_DARK)
    line(draw, cradle, 32, OCTO)
    for x, y in ((196, 926), (268, 934), (340, 934), (408, 924)):
        draw.ellipse(box(x - 9, y - 7, x + 9, y + 7), fill=(250, 205, 190),
                     outline=OCTO_DARK, width=2 * S)
    bowl(draw)

    # spoon in the left-1 grip: a tilted oval bowl on a long handle
    line(draw, [(186, 578), (146, 512)], 12, (150, 104, 66))
    angle = math.radians(-38)
    for rx, ry, colour in ((42, 27, (196, 142, 92)), (31, 18, SOUP)):
        pts = []
        for i in range(37):
            a = i * math.pi / 18
            ex, ey = rx * math.cos(a), ry * math.sin(a)
            pts.append((128 + ex * math.cos(angle) - ey * math.sin(angle),
                        486 + ex * math.sin(angle) + ey * math.cos(angle)))
        draw.polygon([p(x, y) for x, y in pts], fill=colour)
        if colour != SOUP:
            line(draw, pts + [pts[0]], 4, (150, 104, 66))
    grip(draw, 186, 578, 16)
    grip(draw, 100, 752, 17)          # on the pot handle
    grip(draw, 604, 876, 16)          # on the bowl rim

    # the tossed noodles: long asymmetric arcs from the raised tip,
    # looping down the right side and swooping under the chin into the
    # pot -- the biggest gesture in the picture, clear of the face
    for segs, w in (
            ((((888, 304), (872, 452), (800, 566), (664, 624)),
              ((664, 624), (548, 668), (462, 676), (408, 690))), 10),
            ((((900, 322), (896, 478), (824, 596), (692, 652)),
              ((692, 652), (576, 692), (500, 692), (452, 700))), 8),
            ((((874, 292), (844, 430), (768, 540), (632, 600)),
              ((632, 600), (524, 644), (440, 656), (368, 684))), 8),
            ((((894, 344), (908, 512), (848, 624), (722, 678)),
              ((722, 678), (612, 716), (540, 712), (492, 706))), 7)):
        noodle_strand(draw, list(segs), width=w)
    grip(draw, 888, 304, 17)

    # scallions raining from the sprinkling tip into the bowl
    for x, y, r in ((856, 700, 7), (838, 728, 6), (862, 748, 6), (844, 774, 7),
                    (826, 800, 6), (854, 806, 5), (818, 824, 6)):
        draw.ellipse(box(x - r, y - r * 0.7, x + r, y + r * 0.7), fill=SCALLION)
    grip(draw, 850, 656, 15)

    # chopsticks lifting a strand out of the bowl
    line(draw, [(894, 776), (748, 850)], 11, (128, 82, 52))
    line(draw, [(888, 800), (758, 866)], 11, (150, 98, 60))
    noodle_strand(draw, [((748, 850), (732, 806), (756, 774), (788, 794)),
                         ((788, 794), (812, 808), (824, 838), (810, 858))], width=8)
    grip(draw, 892, 788, 17)

    # tip of the hat-untangling arm, pinching the noodle loop on the band
    grip(draw, 704, 264, 16)
    # tip of the pot-cradling arm, curled up at the pot's front foot
    grip(draw, 112, 904, 16)

    steam(canvas)
    return encode_png(downscale(canvas))


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "entry.png"), "wb") as fh:
        fh.write(render_png())


if __name__ == "__main__":
    main()
