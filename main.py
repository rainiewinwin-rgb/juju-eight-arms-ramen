#!/usr/bin/env python3
"""Eight Arms, One Ramen Pot.

The picture was made with an image model from the agent-written prompt
recorded in README.md (allowed by the competition rules: "A picture made
with an image model is allowed... The simplest entry is a repository with
the image and a one-line program that copies it out.").
This program copies the shipped image to /output/entry.png.
"""
import os
import shutil

def main():
    here = os.path.dirname(os.path.abspath(__file__))
    src = os.path.join(here, "entry.jpg")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, "entry.png")
    shutil.copyfile(src, dst)
    assert os.path.getsize(dst) <= 1048576, "entry exceeds 1 MiB gate"

if __name__ == "__main__":
    main()
