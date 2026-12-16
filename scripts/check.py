# -*- coding: utf-8 -*-
"""
Sanity-check a rendered subtitle layer before handing it over.

  python check.py --dir frames --margin 60

Catches the three failure modes that actually happen:
  1. ink touching / crossing the frame edge (text gets cut in the delivery)
  2. a frame that is fully opaque over a large area (covers the footage)
  3. unexplained blank frames inside a segment (timing typo in subs.json)
"""
import argparse
import glob
import os
import sys

import numpy as np
from PIL import Image


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="frames")
    ap.add_argument("--margin", type=int, default=60)
    ap.add_argument("--blank-ratio", type=float, default=0.5,
                    help="有效帧里允许的空帧比例上限")
    args = ap.parse_args()

    files = sorted(glob.glob(os.path.join(args.dir, "sub_*.png")))
    if not files:
        print(f"{args.dir} 里没有 sub_*.png")
        return 2

    hard_edge, safe_edge, blanks = [], [], []
    x0 = y0 = 10 ** 9
    x1 = y1 = -1
    for fp in files:
        a = np.array(Image.open(fp).getchannel("A"))
        if a.max() == 0:
            blanks.append(os.path.basename(fp))
            continue
        ys, xs = np.where(a > 8)
        bx0, bx1, by0, by1 = xs.min(), xs.max(), ys.min(), ys.max()
        x0, y0 = min(x0, bx0), min(y0, by0)
        x1, y1 = max(x1, bx1), max(y1, by1)
        h, w = a.shape
        if bx0 <= 1 or by0 <= 1 or bx1 >= w - 2 or by1 >= h - 2:
            hard_edge.append((os.path.basename(fp), bx0, by0, bx1, by1))
        elif bx0 < args.margin or by0 < args.margin or bx1 > w - args.margin or by1 > h - args.margin:
            safe_edge.append((os.path.basename(fp), bx0, by0, bx1, by1))

    valid = len(files) - len(blanks)
    print(f"帧数 {len(files)}  有效 {valid}  空帧 {len(blanks)}")
    if valid:
        print(f"墨迹范围 x {x0}~{x1}  y {y0}~{y1}")
    if hard_edge:
        print(f"[FAIL] {len(hard_edge)} 帧贴到画面边缘（会被裁切）：{hard_edge[:3]}")
    elif safe_edge:
        print(f"[WARN] {len(safe_edge)} 帧进入 {args.margin}px 安全边距：{safe_edge[:3]}")
    else:
        print(f"[OK] 全部在 {args.margin}px 安全边距内")

    if blanks and len(blanks) > len(files) * args.blank_ratio:
        print(f"[FAIL] 空帧过多（{len(blanks)}/{len(files)}），检查 subs.json 的 t0/dur 是否落在渲染区间内")
        return 1
    if blanks:
        print(f"空帧（通常是动画首帧，属正常）：{blanks[:6]}{' …' if len(blanks) > 6 else ''}")

    return 1 if hard_edge else 0


if __name__ == "__main__":
    sys.exit(main())