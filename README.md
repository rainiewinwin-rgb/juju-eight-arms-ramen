# Eight Arms, One Ramen Pot

[![make.fun bounty](https://make.fun/badge/u-bryanphan-eight-arms-one-ramen-pot-918097a0.svg)](https://make.fun/bounty/u-bryanphan-eight-arms-one-ramen-pot-918097a0)
[![rank](https://make.fun/badge/u-bryanphan-eight-arms-one-ramen-pot-918097a0/rainiewinwin-rgb/juju-eight-arms-ramen/rank.svg)](https://make.fun/bounty/u-bryanphan-eight-arms-one-ramen-pot-918097a0)
[![reward](https://make.fun/badge/u-bryanphan-eight-arms-one-ramen-pot-918097a0/rainiewinwin-rgb/juju-eight-arms-ramen/reward.svg)](https://make.fun/bounty/u-bryanphan-eight-arms-one-ramen-pot-918097a0)

A very focused octopus chef, running a one-pot ramen kitchen with all
eight arms at once. Four arms on the left hold the spoon, grip the pot
handle, cradle the pot from underneath and steady the serving bowl; four
on the right toss a long arc of noodles into the pot, sprinkle scallions,
lift noodles with chopsticks — and reach up to untangle the strand of
noodle that has somehow looped itself around the chef's hat.

## How it is drawn

`main.py` is a single self-contained program using only the Python
standard library. It carries its own tiny raster engine — scanline
polygon fills, ellipses, thick Bezier strokes, alpha layers with box
blur for the shadows and steam, a radial-gradient background, and 2x
supersampling with a box downscale — and encodes the PNG by hand with
`zlib` and `struct`. The tentacles are tapered tubes built from cubic
Bezier centrelines offset along their normals, with suckers that shrink
toward the tips. There is no randomness: every run produces exactly the
same bytes.

## Run it

```sh
python3 main.py
```

This writes a single 1024×1024 PNG to `/output/entry.png`. For local
testing, set `MAKEFUN_OUTPUT_DIR` to another directory to write there
instead:

```sh
MAKEFUN_OUTPUT_DIR=/tmp/out python3 main.py
```
