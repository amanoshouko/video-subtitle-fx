# -*- coding: utf-8 -*-
"""
Compose the rendered PNG sequence into deliverables.

  python build.py --png frames --video input.mp4 --offset 2.0 --out out --name demo

Outputs (in --out):
  <name>_preview.mp4     footage with subtitles burned in, for reviewing
  <name>_layer_4444.mov  ProRes 4444 with real alpha — the deliverable for editing
Add --webm for a VP9-alpha copy (small, imports into 剪映), --zip for the raw PNGs.

Why ProRes 4444: it keeps a true alpha channel and every editor (Premiere,
Resolve, 剪映) reads it natively. A "black background + screen blend" hack never
looks right on gradient footage, so don't substitute it.
"""
import argparse
import glob
import os
import shutil
import subprocess
import sys

FFMPEG_FALLBACKS = [
    r"F:\UVR5\Ultimate Vocal Remover\ffmpeg.exe",
    r"C:\ffmpeg\bin\ffmpeg.exe",
]


def find_tool(name):
    if name == "ffmpeg":
        exe = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ffmpeg.exe")
        if os.path.isfile(exe):
            return exe
        # 未随包携带 ffmpeg 时（Linux / Codex Cloud）回退到环境变量或 PATH
        p = os.environ.get("FFMPEG")
        if p and os.path.exists(p):
            return p
        return shutil.which("ffmpeg")
    p = os.environ.get(name.upper())
    if p and os.path.exists(p):
        return p
    w = shutil.which(name)
    if w:
        return w
    for cand in FFMPEG_FALLBACKS:
        if name == "ffprobe":
            sib = cand.replace("ffmpeg.exe", "ffprobe.exe")
            if os.path.exists(sib):
                return sib
    return None


def probe(ffprobe, video):
    out = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0",
                          "-show_entries", "stream=width,height,r_frame_rate",
                          "-of", "csv=p=0", video],
                         capture_output=True, text=True).stdout.strip()
    w, h, rate = out.split(",")
    num, den = rate.split("/")
    return int(w), int(h), float(num) / float(den)


def run(cmd):
    print("+", " ".join(f'"{c}"' if " " in str(c) else str(c) for c in cmd))
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[-1500:], file=sys.stderr)
        raise SystemExit(f"ffmpeg 失败（退出码 {r.returncode}）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--png", default="frames")
    ap.add_argument("--video", default=None, help="原始素材，用于生成预览；省略则只出透明层")
    ap.add_argument("--offset", type=float, default=0.0, help="帧序列对应视频的起始秒，也是正偏移时预览的取片位置")
    ap.add_argument("--fps", type=float, default=25)
    ap.add_argument("--out", default="out")
    ap.add_argument("--name", default="subs")
    ap.add_argument("--crf", type=int, default=18)
    ap.add_argument("--webm", action="store_true")
    ap.add_argument("--zip", action="store_true")
    args = ap.parse_args()

    ffmpeg = find_tool("ffmpeg")
    ffprobe = find_tool("ffprobe")
    if not ffmpeg:
        raise SystemExit("找不到工具目录里的 ffmpeg.exe")

    files = sorted(glob.glob(os.path.join(args.png, "sub_*.png")))
    if not files:
        raise SystemExit(f"{args.png} 里没有 sub_*.png，先跑 render.py")
    os.makedirs(args.out, exist_ok=True)
    first = files[0]

    if args.video and ffprobe:
        vw, vh, vfps = probe(ffprobe, args.video)
        print(f"素材 {vw}x{vh} @ {vfps:g}fps, 帧序列 {len(files)} 帧")
        if abs(vfps - args.fps) > 0.01:
            print(f"[警告] 素材帧率 {vfps:g} 与渲染帧率 {args.fps:g} 不一致，字幕时序会漂", file=sys.stderr)
        from PIL import Image
        pw, ph = Image.open(first).size
        if (pw, ph) != (vw, vh):
            print(f"[警告] 帧尺寸 {pw}x{ph} 与素材 {vw}x{vh} 不一致", file=sys.stderr)

    # 1) 透明层：交付物
    layer = os.path.join(args.out, f"{args.name}_layer_4444.mov")
    run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
         "-framerate", str(args.fps), "-start_number", "1", "-i",
         os.path.join(args.png, "sub_%04d.png"),
         "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le",
         "-vendor", "apl0", layer])
    print(f"→ {layer}")

    # 2) 预览从对应的素材位置开始，输出长度沿用帧序列的时长。
    if args.video:
        dur = len(files) / float(args.fps)
        preview = os.path.join(args.out, f"{args.name}_preview.mp4")
        inputs = []
        if args.offset > 0:
            inputs += ["-ss", str(args.offset)]
        inputs += ["-i", args.video]
        if args.offset < 0:
            inputs += ["-itsoffset", str(args.offset)]
        run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *inputs,
             "-framerate", str(args.fps),
             "-start_number", "1", "-i", os.path.join(args.png, "sub_%04d.png"),
             "-filter_complex", "[0:v][1:v]overlay=0:0",
             "-t", f"{dur:.4f}",
             "-c:v", "libx264", "-crf", str(args.crf), "-pix_fmt", "yuv420p",
             # 正偏移时一起解码并裁切音轨，避免保留 seek 前的音频包。
             "-c:a", "aac" if args.offset > 0 else "copy", preview])
        print(f"→ {preview}")

    # 3) 可选：VP9 alpha / 原始 PNG
    if args.webm:
        webm = os.path.join(args.out, f"{args.name}_layer_vp9alpha.webm")
        run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
             "-framerate", str(args.fps), "-start_number", "1", "-i",
             os.path.join(args.png, "sub_%04d.png"),
             "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "28",
             "-auto-alt-ref", "0", webm])
        print(f"→ {webm}")

    if args.zip:
        import zipfile
        zp = os.path.join(args.out, f"{args.name}_png.zip")
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
            for f in files:
                z.write(f, os.path.basename(f))
        print(f"→ {zp}")

    print("完成。")


if __name__ == "__main__":
    main()
