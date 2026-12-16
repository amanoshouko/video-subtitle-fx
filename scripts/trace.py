# -*- coding: utf-8 -*-
"""
Turn a photo/scan of handwriting into a transparent PNG.

  python trace.py --in handwriting.jpg --out line.png [--threshold 180] [--invert]

The common case is dark ink on white paper: the script keeps the dark strokes as
opaque and everything lighter becomes transparent, then trims the empty border so
the PNG can be placed precisely. Use --invert for white chalk on a blackboard.

Why bother: no font reproduces real handwriting (connected strokes, pen pressure).
If the user cares about that look, having them write the line once is faster and
better than any amount of parameter fiddling.
"""
import argparse
import sys

import numpy as np
from PIL import Image, ImageFilter


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", required=True)
    ap.add_argument("--out", dest="dst", required=True)
    ap.add_argument("--threshold", type=int, default=180,
                    help="低于此亮度视为墨迹（0-255）")
    ap.add_argument("--invert", action="store_true", help="深底浅字")
    ap.add_argument("--color", default="255,255,255", help="输出颜色 R,G,B")
    ap.add_argument("--feather", type=float, default=0.8, help="边缘柔化半径，0 为硬边")
    ap.add_argument("--keep-size", action="store_true", help="不裁剪空白边")
    args = ap.parse_args()

    im = Image.open(args.src).convert("RGB")
    g = np.array(im.convert("L")).astype(np.float32)

    if args.invert:
        alpha = np.clip((g - args.threshold) / max(255 - args.threshold, 1), 0, 1) * 255
    else:
        alpha = np.clip((args.threshold - g) / max(args.threshold, 1), 0, 1) * 255

    try:
        parts = [int(x) for x in args.color.split(",")]
        if len(parts) != 3:
            raise ValueError
        r, gg, b = parts
    except ValueError:
        raise SystemExit("--color 要写成 R,G,B 三个 0-255 的数，例如 20,20,24")
    rgba = np.zeros((g.shape[0], g.shape[1], 4), dtype=np.uint8)
    rgba[..., 0], rgba[..., 1], rgba[..., 2] = r, gg, b
    rgba[..., 3] = alpha.astype(np.uint8)

    out = Image.fromarray(rgba, "RGBA")
    if args.feather > 0:
        out.putalpha(out.getchannel("A").filter(ImageFilter.GaussianBlur(args.feather)))

    if not args.keep_size:
        bbox = out.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
        if bbox:
            out = out.crop(bbox)

    out.save(args.dst)
    print(f"{args.dst}  {out.size[0]}x{out.size[1]}  非透明像素 "
          f"{int((np.array(out.getchannel('A')) > 8).sum())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())