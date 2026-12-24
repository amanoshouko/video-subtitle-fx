# -*- coding: utf-8 -*-
"""
字幕工具 · video-subtitle-fx 的图形前端

双击「字幕工具.bat」运行。流程：选视频 → 写带时间的歌词 → 选风格 → 出片。

输出（落在你选的输出目录）：
  <名字>_preview.mp4      叠好字幕的预览，验收用
  <名字>_layer_4444.mov   ProRes 4444 真 alpha，放进剪辑工程叠在成片上

依赖：Python + Pillow + numpy + numpy 背后那套都不用管，脚本自己找 ffmpeg。
"""
import os
import bisect
import re
import math
from functools import lru_cache
import sys
import json
import shutil
import tempfile
import subprocess
import threading
import time
import queue
import traceback
from collections import OrderedDict

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, colorchooser

import numpy as np
from PIL import Image, ImageTk

HERE = os.path.dirname(os.path.abspath(__file__))
# 允许本文件放在技能根目录或 scripts/ 下
SKILL = HERE if os.path.isdir(os.path.join(HERE, "assets")) else os.path.dirname(HERE)
SCRIPTS = os.path.join(SKILL, "scripts")
sys.path.insert(0, SCRIPTS)
# 项目自带的是 embeddable Python，它的 ._pth 把 sys.path[0] 固定成 python311.zip，
# 脚本所在目录**不会**自动进搜索路径。所以同级模块（theme.py）必须手动加，
# 否则 import 静默失败 → 主题降级成白色界面，而且没有任何报错。
sys.path.insert(0, SKILL)
import render as R  # noqa: E402  Ctx / STYLES / resolve_font
from editor import EditorMixin, STYLE_KEYS
import style_bank
from studio import StudioMixin
from make_shortcut import APP_ID, ICO

FONT_DIR = os.path.join(SKILL, "assets", "fonts")
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

FFPROBE_CANDIDATES = [
    os.path.join(SKILL, "ffprobe.exe"),
    r"E:\voice\RVC0813Nvidia\ffprobe.exe",
    r"C:\ffmpeg\bin\ffprobe.exe",
    r"F:\UVR5\Ultimate Vocal Remover\ffprobe.exe",
]


# --------------------------------------------------------------- 工具探测
def find_tool(name):
    if name == "ffmpeg":
        exe = os.path.join(SKILL, "ffmpeg.exe")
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
    # 先看自己目录（便携版），再查 PATH，最后试已知安装位置
    cands = FFPROBE_CANDIDATES
    for c in cands:
        if os.path.exists(c):
            return c
    w = shutil.which(name)
    if w:
        return w
    return None


PROBE_DUR = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
PROBE_VID = re.compile(r"Video:.*?[,\s](\d{2,5})x(\d{2,5})")
PROBE_FPS = re.compile(r"([\d.]+)\s*(?:fps|tbr)")


def pick_h264(ffmpeg):
    """挑一个能用的 H.264 编码器。

    优先试 NVENC（GPU 编码），但必须**实际跑一帧**确认能用 —— 光看
    `-encoders` 列表里有 h264_nvenc 不算数：这台机器上的 2020 版 ffmpeg
    和新版 NVIDIA 驱动接口对不上，列出来但一编码就报
    "Cannot get the preset configuration"。所以这里宁可多花 100ms 试一次。
    """
    try:
        out = subprocess.run([ffmpeg, "-hide_banner", "-encoders"],
                             capture_output=True, text=True, errors="replace",
                             creationflags=CREATE_NO_WINDOW).stdout
    except Exception:
        return "mpeg4"

    if "h264_nvenc" in out:
        try:
            t = subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error",
                 "-f", "lavfi", "-i", "color=c=gray:s=320x240:d=0.1",
                 "-c:v", "h264_nvenc", "-f", "null", "-"],
                capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=20)
            if t.returncode == 0:
                return "h264_nvenc"
        except Exception:
            pass
    for enc in ("libx264", "h264_mf", "h264_qsv", "mpeg4"):
        if re.search(rf"\b{enc}\b", out):
            return enc
    return "mpeg4"


def _fps_ratio(fps):
    """FFmpeg 参数必须使用准确分数，而非 :g 舍入后的十进制帧率。"""
    from fractions import Fraction
    f = Fraction(float(fps)).limit_denominator(1000000)
    return f"{f.numerator}/{f.denominator}"


def _video_packet_duration(ffmpeg, path, format_seconds):
    """不解码整片：只读视频压缩包时间戳，计算最后显示帧的结束时间。"""
    from fractions import Fraction
    # 长素材先尝试末尾 8 秒；音轨较长或无索引时可能没有视频包，才顺序扫描。
    seeks = [["-sseof", "-8"], []] if format_seconds and format_seconds > 8 else [[]]
    for seek in seeks:
        try:
            proc = subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
                 "-copyts", "-start_at_zero", *seek, "-i", path,
                 "-map", "0:V:0", "-an", "-sn", "-dn", "-c:v", "copy",
                 "-f", "framecrc", "-"],
                capture_output=True, text=True, errors="replace", timeout=45,
                creationflags=CREATE_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if proc.returncode:
            continue
        tb = re.search(r"(?m)^#tb 0: (\d+)/(\d+)\s*$", proc.stdout)
        if not tb or not int(tb[2]):
            continue
        last_pts = None
        last_duration = 0
        for line in proc.stdout.splitlines():
            packet = re.match(r"^0,\s*-?\d+,\s*(-?\d+),\s*(\d+),", line)
            if not packet:
                continue
            pts, duration = int(packet[1]), int(packet[2])
            if last_pts is None or pts > last_pts:
                last_pts, last_duration = pts, duration
            elif pts == last_pts:
                last_duration = max(last_duration, duration)
        if last_pts is not None and last_duration > 0:
            duration = float((last_pts + last_duration) * Fraction(int(tb[1]), int(tb[2])))
            if math.isfinite(duration) and duration > 0:
                return duration
    raise ValueError("无法准确读取视频轨道时长（素材可能缺少有效的帧时间戳或探测超时）")


def probe_video(path):
    """以实际解码的显示画幅为准；帧率和视频轨道时长不取容器的近似值。"""
    from fractions import Fraction
    path = os.fspath(path)
    if not os.path.isfile(path):
        raise ValueError("找不到视频素材")
    ffmpeg, ffprobe = find_tool("ffmpeg"), find_tool("ffprobe")
    if not ffmpeg:
        raise ValueError("找不到 FFmpeg，请检查工具运行环境")

    # FFmpeg 自动旋转与后续预览/导出完全一致；showinfo 给出解码后的 SAR、
    # 真实尺寸和精确 rational frame_rate（普通日志只有两位小数）。
    try:
        decoded = subprocess.run(
            [ffmpeg, "-hide_banner", "-nostdin", "-xerror", "-nostats",
             "-i", path, "-map", "0:V:0", "-an", "-sn", "-dn",
             "-frames:v", "1", "-vf", "showinfo", "-progress", "pipe:1", "-f", "null", "-"],
            capture_output=True, text=True, errors="replace", timeout=12,
            creationflags=CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("视频探测超时，请检查素材是否可读取") from exc
    except OSError as exc:
        raise ValueError("无法启动 FFmpeg 探测素材") from exc
    if decoded.returncode or not re.search(r"(?m)^frame=\s*[1-9]\d*\s*$", decoded.stdout):
        raise ValueError("视频无法解码或不含有效视频画面")
    text = decoded.stderr
    geometry = re.search(r"\bn:\s*0\s+.*?\bsar:(\d+)/(\d+)\s+s:(\d+)x(\d+)", text)
    rate = re.search(r"config in time_base:.*?frame_rate:\s*(\d+)/(\d+)", text)
    if not geometry or not rate or not int(rate[1]) or not int(rate[2]):
        raise ValueError("无法读取可靠的视频显示尺寸或帧率")
    fps = float(Fraction(int(rate[1]), int(rate[2])))
    sar = Fraction(int(geometry[1]), int(geometry[2])) if int(geometry[1]) and int(geometry[2]) else Fraction(1)
    w, h = int(geometry[3]), int(geometry[4])
    # 非方形像素：扩充对应轴，保留原始采样数，不压缩另一条轴。
    # 例如 SAR 2:1 的 160×90 使用 320×90 方像素；90° 旋转后的 SAR 会倒置。
    if sar >= 1:
        w = round(w * sar)
    else:
        h = round(h / sar)
    if w <= 0 or h <= 0 or not math.isfinite(fps) or fps <= 0:
        raise ValueError("无法读取有效的视频尺寸或帧率")

    duration = None
    # ffprobe 可用时，优先走视频流自身的明确时长和时间基，不读取音轨
    # 更长时的容器 duration 作为视频时长。
    if ffprobe:
        try:
            result = subprocess.run(
                [ffprobe, "-v", "error", "-select_streams", "V:0",
                 "-show_entries", "stream=duration_ts,time_base,start_time:format=start_time",
                 "-of", "json", path], capture_output=True, text=True, errors="replace",
                timeout=8, creationflags=CREATE_NO_WINDOW)
            if result.returncode == 0:
                j = json.loads(result.stdout)
                st = j["streams"][0]
                duration = float(int(st["duration_ts"]) * Fraction(st["time_base"]))
                duration += float(st["start_time"]) - float(j["format"]["start_time"])
                if not math.isfinite(duration) or duration <= 0:
                    duration = None
        except (OSError, subprocess.TimeoutExpired, ValueError, TypeError,
                KeyError, IndexError, ZeroDivisionError, OverflowError):
            duration = None
    if duration is None:
        format_match = PROBE_DUR.search(text)
        format_seconds = (int(format_match[1])*3600 + int(format_match[2])*60 +
                          float(format_match[3])) if format_match else None
        duration = _video_packet_duration(ffmpeg, path, format_seconds)
    return dict(w=w, h=h, fps=fps, dur=duration)


def _square_fit_filter(w, h):
    # dar 包含解码器旋转后的 SAR；先按实际显示比例缩放再标为方像素。
    dar = "(iw*if(gt(sar,0),sar,1)/ih)"
    return (f"scale=w='max(1,round(min({w},{h}*{dar})))':"
            f"h='max(1,round(min({h},{w}/{dar})))',setsar=1")


def grab_frame(video, t, cancel=None):
    """后台快 seek 到预览底图；PNG 直接由管道读入，不在磁盘留临时文件。"""
    from io import BytesIO
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg or (cancel and cancel.is_set()):
        return None
    proc = None
    try:
        proc = subprocess.Popen(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
             "-ss", f"{max(0.0, t):.9f}", "-i", video, "-map", "0:V:0", "-an", "-sn", "-dn",
             "-frames:v", "1", "-vf", _square_fit_filter(1280, 1080),
             "-f", "image2pipe", "-c:v", "png", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW)
        deadline = time.monotonic() + 12.
        while not (cancel and cancel.is_set()) and time.monotonic() < deadline:
            try:
                raw, _ = proc.communicate(timeout=.1)
            except subprocess.TimeoutExpired:
                continue
            if proc.returncode or not raw or (cancel and cancel.is_set()):
                return None
            with Image.open(BytesIO(raw)) as img:
                return img.copy()
    except (OSError, ValueError):
        return None
    finally:
        if proc is not None:
            if proc.poll() is None:
                try:
                    proc.kill()
                except OSError:
                    pass
            try:
                proc.communicate(timeout=1.)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
    return None


# --------------------------------------------------------------- 歌词解析
RE_MMSS = re.compile(r"^\s*\[?\s*(\d{1,3})\s*:\s*(\d{1,2}(?:\.\d+)?)\s*\]?\s*(.*)$")
RE_SEC_BR = re.compile(r"^\s*\[\s*(\d{1,4}(?:\.\d+)?)\s*\]\s*(.+)$")
RE_SEC_PL = re.compile(r"^\s*(\d{1,4}(?:\.\d+)?)\s+(.+)$")
RE_SUFFIX = re.compile(r"\s*@(?:([ABCD]|主歌|副歌)|(x|y|size|拍)=([^\s@]*))\s*$")
RE_BEATS = re.compile(r"\s*@拍=[^\s@]*")


def beat_suffix(offsets):
    return " @拍="+",".join(f"{s:.3f}".rstrip("0").rstrip(".") for s in offsets) if offsets else ""


def split_suffix(line):
    """从右往左读，重复设置以最右侧为准。保留原始后缀供点拍回写。"""
    body = line
    params, errors, style = {}, [], None
    while (m := RE_SUFFIX.search(body)):
        body = body[:m.start()]
        code, key, raw = m.groups()
        if code:
            style = style or code
            continue
        if key=="拍":
            try:
                beats=[round(float(part),3) for part in raw.split(",")]
                if not all(math.isfinite(b) and a<b for a,b in zip([0.]+beats,beats)):
                    raise ValueError
                params.setdefault("beats",beats)
            except (ValueError,OverflowError):
                errors.append(f"@拍={raw} 无效（请填递增的相对秒数，如 @拍=0.25,0.6）")
            continue
        try:
            value = int(raw) if key == "size" else float(raw)
            lo, hi = (8,400) if key == "size" else (0,1)
            if not lo <= value <= hi:
                raise ValueError
            params.setdefault(key, value)
        except (ValueError, OverflowError):
            errors.append(f"@{key}={raw} 无效（字号 8~400，位置 0~1）")
    return body.strip(), line[len(body):], style, params, errors


def fmt_mmss(t):
    t = max(0.0, float(t))
    m,cs=divmod(round(t*100),6000)
    return f"{m:02d}:{cs/100:05.2f}"


def match_time(line):
    """从一行里抿出 (秒, 正文)。认不得返回 (None, 原文)。"""
    m = RE_MMSS.match(line)
    if m:
        return int(m.group(1)) * 60 + float(m.group(2)), m.group(3).strip()
    m = RE_SEC_BR.match(line)
    if m:
        return float(m.group(1)), m.group(2).strip()
    m = RE_SEC_PL.match(line)
    if m:
        return float(m.group(1)), m.group(2).strip()
    return None, line.strip()


def scan_lyric_lines(text):
    """扫出所有歌词行（包括还没写时间的），带着行号和行尾风格后缀。"""
    rows = []
    for no, raw in enumerate(text.splitlines(), 1):
        line = raw.replace("\ufeff", "").strip()
        if not line or line.startswith("#"):
            continue
        t0, body = match_time(line)
        body, suffix, style, params, errors = split_suffix(body)
        if body:
            rows.append(dict(line=no, t0=t0, text=body, suffix=suffix, style=style,
                             params=params, errors=errors))
    return rows


def parse_lyrics(text, overlap=0.12, default_dur=2.8,
                 min_dur=0.4, max_dur=14.0, offset=0., live=False, *, project_rows=None):
    """一行一句。认得  [00:12.40] 词 / 00:12.40 词 / 12.4 词，行尾可加 @A~@D、@主歌、@副歌。

    没写时间的行会在 errors 里点名，可以用界面里的点拍器补。
    返回 (segments, errors)。segments 里每项 {t0, dur, text, style}。
    """
    rows, errors = [], []
    for r in scan_lyric_lines(text) if project_rows is None else project_rows:
        if r["t0"] is None:
            errors.append(f"第 {r['line']} 行没时间：{r['text'][:28]}")
            continue
        errors.extend(f"第 {r['line']} 行 {msg}" for msg in r["errors"])
        rows.append(r)

    rows.sort(key=lambda r: r["t0"])
    segs = []
    def is_live(row):
        if "visual" in row:
            return row["visual"].get("motion") in style_bank.LIVE_MOTIONS
        return row["style"] in style_bank.LIVE_CARDS or (live and not row["style"])

    for i, row in enumerate(rows):
        t0, body, style, no, params = (row[k] for k in ("t0","text","style","line","params"))
        if i + 1 < len(rows):
            dur = rows[i + 1]["t0"] - t0 + overlap
        else:
            dur = default_dur
            if params.get("beats"):
                dur=max(dur,params["beats"][-1]+min_dur)
        dur = max(min_dur, min(dur, max_dur))
        # 单字打点允许短于普通字幕的最短句长，换句时不能叠两个字或两个光标。
        if i+1<len(rows):
            if is_live(row) or is_live(rows[i+1]):
                dur=min(dur,max(.001,rows[i+1]["t0"]-t0))
        dur = row.get("duration",dur)
        body = body.replace("\\n", "\n")
        segment = dict(t0=round(t0+offset,3),dur=round(dur,3),params=params,text=body,style=style,_line=no)
        if "cue_id" in row:
            segment["cue_id"] = row["cue_id"]
        if "visual" in row:
            segment.update(visual=row["visual"],visual_style=row["visual_style"],visual_kana=row["visual_kana"])
        segs.append(segment)
    return segs, errors


def check_overrun(segs, vdur):
    """找出时间轴超出视频的句子。返回 (开始时间就在片外的, 会被结尾截断的)。"""
    if not vdur or vdur <= 0:
        return [], []
    over = [s for s in segs if s["t0"] >= vdur - 0.01]
    cut = [s for s in segs if s["t0"] < vdur - 0.01 < s["t0"] + s["dur"]]
    return over, cut


# --------------------------------------------------------------- 音频（点拍用）
try:
    import ctypes
    from ctypes import wintypes
    _winmm = ctypes.WinDLL("winmm")
    _winmm.mciSendStringW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR,
                                      wintypes.UINT, wintypes.HANDLE]
    _winmm.mciSendStringW.restype = wintypes.UINT
except Exception:
    _winmm = None


def mci(cmd):
    """发一条 mci 命令，返回错误码（0 是成功）。"""
    if _winmm is None:
        return -1
    try:
        return _winmm.mciSendStringW(cmd, None, 0, None)
    except Exception:
        return -1


def mci_query(cmd):
    """带返回值的 mci 命令。"""
    if _winmm is None:
        return None
    buf = ctypes.create_unicode_buffer(256)
    try:
        err = _winmm.mciSendStringW(cmd, buf, 256, None)
    except Exception:
        return None
    return buf.value if err == 0 else None


# --------------------------------------------------------------- 出片
@lru_cache(maxsize=512)
def _font_text(text, path, kana, moonlight=False):
    """一次分词同时服务于预览、出片检查和导出，工程始终保存原文。"""
    import kana_fallback
    extra = R.moonlight.has_glyph if moonlight else None
    value, report = kana_fallback.convert(text,path,extra) if kana else (text, [])
    changed = tuple(f"{r['orig']}→{r['kana']}" for r in report if r["kana"])
    missing = "".join(kana_fallback.coverage(path,value,extra)[1])
    return value, changed, missing


def prepare_segment(seg, style, params, scale=1., kana=False, source=None):
    """静帧、播放、导出共用同一条参数路径，先覆盖单句，再按预览缩放。"""
    resolved_style = seg.get("style") or style
    if "visual" in seg:
        resolved_style = seg["visual_style"]
        params, kana = seg["visual"], seg["visual_kana"]
    elif resolved_style in style_bank.LIVE_CARDS:
        saved=params.get("_live_profiles",{}).get(resolved_style)
        params=saved or style_bank.live_params(resolved_style,sys.modules[__name__])
        kana=params.get("_kana",kana)
        resolved_style="M"
    overrides = seg.get("params",{})
    if "visual" in seg:
        overrides = {k:v for k,v in overrides.items() if k not in ("x","y","size")}
    p = {**params, **overrides}
    p.pop("_live_profiles",None)
    p.pop("_kana",None)
    if resolved_style in ("A","B","C"):
        p.pop("angle",None)
    if "visual" not in seg and resolved_style=="D" and style=="M":
        p.pop("motion",None)
        if p.get("out_motion")=="退格":
            p["out_motion"]="淡出"
    if "size" in p and scale != 1:
        if source and (p.get("vertical") or resolved_style in ("D","M")):
            p["_source_geometry"] = (*source,p["size"])
        if p.get("motion")!="大字" or resolved_style!="M":
            p["size"] = max(1, round(p["size"] * scale))
    result = dict(seg, style=resolved_style, params=p)
    if resolved_style in ("D","M") and p.get("font"):
        value, changed, missing = _font_text(seg["text"],p["font"],kana,p.get("moonlight",False))
        result.update(text=value, readings=changed, missing=missing)
    return result


_OUTPUT_SUFFIXES = {"prores": ("prores", "_layer_4444.mov"),
                    "webm": ("webm", "_layer_vp9.webm"),
                    "preview": ("preview", "_preview.mp4"),
                    "burned_mov": ("burned", "_burned.mov"),
                    "png": ("png", "_png")}
_FRAME_NAME = re.compile(r"sub_[0-9]{4,}\.png", re.IGNORECASE)


def _export_paths(out_dir, name, formats):
    return {key: os.path.join(out_dir, name + suffix)
            for fmt, (key, suffix) in _OUTPUT_SUFFIXES.items() if fmt in formats}


def _entry_stamp(path, directory=False):
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    # 目录只比身份（无关的非编号文件不能导致误报）。
    identity = (info.st_dev, info.st_ino, info.st_mode,
                getattr(info, "st_file_attributes", 0))
    if directory and os.path.isdir(path) and not os.path.islink(path):
        return identity
    return identity + (info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _export_snapshot(paths):
    """只记录已选择的目标及严格编号 PNG，不访问其它用户文件。"""
    result = {}
    for key, target in paths.items():
        stamp = _entry_stamp(target, directory=key == "png")
        frames = {}
        # Windows junction 在 Python 3.11 不一定被 islink 识别；绝不遍历重解析点。
        if (key == "png" and stamp is not None and os.path.isdir(target)
                and not os.path.islink(target) and not (stamp[3] & 0x400)):
            with os.scandir(target) as entries:
                for entry in entries:
                    if _FRAME_NAME.fullmatch(entry.name):
                        frames[entry.name] = _entry_stamp(entry.path)
        result[key] = (stamp, frames)
    return result


def _check_source_collision(video, paths, snapshot):
    if not video:
        return
    source = os.path.normcase(os.path.realpath(video))
    for key, target in paths.items():
        targets = [target]
        if key == "png":
            targets.extend(os.path.join(target, n) for n in snapshot[key][1])
            # 尚未生成的编号帧也是目标（例如输入在当前序列目录）。
            real = os.path.normcase(os.path.realpath(target))
            if os.path.dirname(source) == real and _FRAME_NAME.fullmatch(os.path.basename(source)):
                raise RuntimeError("输入视频与输出路径相同，请换一个输出文件名或目录")
        for path in targets:
            if os.path.normcase(os.path.realpath(path)) == source:
                raise RuntimeError("输入视频与输出路径相同，请换一个输出文件名或目录")
            try:
                same = os.path.samefile(video, path)
            except FileNotFoundError:
                same = False
            if same:
                raise RuntimeError("输入视频与输出路径相同，请换一个输出文件名或目录")


def _check_export_snapshot(paths, expected):
    if _export_snapshot(paths) != expected:
        raise RuntimeError("导出目标在确认后发生变化，已停止发布；请重新确认同名文件")


def render_job(opts, on_log=None, on_progress=None, should_cancel=None):
    """渲染 + 编码，全程走管道，不落中间 PNG（除非你要求 PNG 序列）。

    opts 键：video, segs, w, h, fps, start, end, style, params,
             out_dir, name, font, kana, crf, formats
    formats 取值：prores / webm / png / preview，默认 ["prores"]
    返回 {格式: 路径}，取消返回 None。
    """
    log = on_log or (lambda s: None)
    prog = on_progress or (lambda done, total: None)
    cancelled = lambda: bool(should_cancel and should_cancel())

    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("请检查工具目录里的 ffmpeg.exe")

    video = opts["video"]
    w, h, fps = int(opts["w"]), int(opts["h"]), float(opts["fps"])
    start, end = float(opts["start"]), float(opts["end"])
    out_dir = opts["out_dir"]
    name = opts["name"]
    os.makedirs(out_dir, exist_ok=True)

    fmts = list(opts.get("formats") or ["prores"])
    if not fmts:
        fmts = ["prores"]

    if not name or name in (".", "..") or re.search(r'[\\/:*?"<>|]', name):
        raise ValueError("文件名无效")
    paths = _export_paths(out_dir, name, fmts)
    expected = opts.get("output_snapshot")
    if expected is None:
        expected = _export_snapshot(paths)
    _check_export_snapshot(paths, expected)
    _check_source_collision(video, paths, expected)

    params = dict(opts["params"])
    if opts.get("font"):
        params.setdefault("font",opts["font"])
    segs = []
    for num,s in enumerate(opts["segs"],1):
        line = prepare_segment(s,opts["style"],params,kana=opts.get("kana",False))
        segs.append(line)
        if line.get("readings"):
            log(f"第 {num} 句 · " + "、".join(line["readings"]))
        if line.get("missing"):
            log(f"[缺字] 第 {num} 句 · {line['missing']}")

    total = max(1, int(round((end - start) * fps)))
    ctx = R.Ctx(w, h, fps, R.resolve_font(opts.get("font")))
    rand_seed = 7

    # 不选 H.264 预览时不探测显卡编码器（透明层不依赖它）。
    enc = pick_h264(ffmpeg) if "preview" in fmts else "libx264"
    crf = str(opts.get("crf", 18))
    if enc == "libx264":
        vargs = ["libx264", "-crf", crf]
    elif enc == "h264_nvenc":
        # 2020 版的 nvenc 不吃 -preset p1..p7，只给码率控制
        vargs = ["h264_nvenc", "-rc", "vbr", "-cq", crf, "-b:v", "0"]
    elif enc in ("h264_mf", "h264_qsv"):
        vargs = [enc, "-b:v", "10M"]
    else:
        vargs = ["mpeg4", "-q:v", "3"]
    if enc not in ("libx264", "h264_nvenc") and "preview" in fmts:
        log(f"[注意] 这个 ffmpeg 没有 libx264，预览改用 {enc}（交付层不受影响）")
    elif enc == "h264_nvenc" and "preview" in fmts:
        log("[提示] 预览编码走 GPU（NVENC）")

    # 同盘暂存所有格式：渲染、编码或取消失败时，一个旧产物也不动。
    # 只在所有编码器正常退出后发布，PNG 的旧编号帧也在同一次发布中替换。
    if cancelled():
        log("已取消")
        return None
    stage = tempfile.mkdtemp(prefix=".subfx-", dir=out_dir)
    staged = {}
    outs = {}
    procs = []          # (key, Popen, errfile, staged path)
    png_dir = None
    stop_watch = threading.Event()
    cancel_seen = threading.Event()
    watcher = None
    preserve_stage = False

    def check_cancel():
        if cancel_seen.is_set() or cancelled():
            raise _Cancelled()

    def kill_encoders():
        for _k, p, _f, _path in tuple(procs):
            try:
                if p.poll() is None:
                    p.kill()
            except OSError:
                pass

    def watch_cancel():
        # stdin.write()/close() 可能被卡住的编码器阻塞；独立监视取消，
        # 终止编码器使写入退出。这里不调用 Tk。
        while not stop_watch.wait(.1):
            if cancelled():
                cancel_seen.set()
                kill_encoders()
                return

    fps_expr = _fps_ratio(fps)
    raw_in = ["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}",
              "-r", fps_expr, "-i", "-"]

    def target(key, suffix):
        filename = f"{name}{suffix}"
        path = os.path.join(stage, filename)
        staged[key] = path
        outs[key] = os.path.join(out_dir, filename)
        return path

    def spawn(key, cmd, path):
        check_cancel()
        errf = tempfile.TemporaryFile(dir=stage)
        try:
            p = subprocess.Popen([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                                  *cmd, path],
                                 stdin=subprocess.PIPE, stderr=errf,
                                 creationflags=CREATE_NO_WINDOW)
        except BaseException:
            errf.close()
            raise
        procs.append((key, p, errf, path))

    try:
        if "prores" in fmts:
            layer = target("prores", "_layer_4444.mov")
            spawn("prores", [*raw_in, "-c:v", "prores_ks", "-profile:v", "4444",
                             "-pix_fmt", "yuva444p10le", "-vendor", "apl0"], layer)

        if "webm" in fmts:
            webm = target("webm", "_layer_vp9.webm")
            spawn("webm", [*raw_in, "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p",
                           "-auto-alt-ref", "0", "-b:v", "0", "-crf", "30",
                           "-row-mt", "1"], webm)

        # 烧好字幕的成片：mp4(H.264) 日常看，mov(ProRes 422) 交给剪辑软件
        overlays = []
        if "preview" in fmts:
            overlays.append(("preview", target("preview", "_preview.mp4"),
                             ["-c:v"] + vargs + ["-pix_fmt", "yuv420p", "-c:a", "aac"]))
        if "burned_mov" in fmts:
            overlays.append(("burned", target("burned", "_burned.mov"),
                             ["-c:v", "prores_ks", "-profile:v", "2",
                              "-pix_fmt", "yuv422p10le", "-c:a", "pcm_s16le", "-ar", "48000"]))
        if overlays:
            fit = _square_fit_filter(w, h)
            fc = (f"[0:V:0]fps={fps_expr},{fit},"
                  f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2[bg];"
                  f"[bg][1:v]overlay=0:0:format=auto[out]")
            # 输入 seek 的时间戳归零；输出用 -t 固定区间长度。
            prev_in = ["-ss", f"{start:.9f}"] if start > 0 else []
            dur = total/fps
            for key, path, tail in overlays:
                filters = fc
                if w % 2 or h % 2:
                    # 在 RGB 画布先合成原始尺寸，避免色度子采样提前裁掉奇数边缘。
                    # 最后只在右侧/底部补至偶数，不缩放或移动字幕和素材。
                    ew, eh = w + w % 2, h + h % 2
                    filters = (f"[0:V:0]fps={fps_expr},format=rgba,{fit},"
                               f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2[bg];"
                               f"[bg][1:v]overlay=0:0:format=rgb,pad={ew}:{eh}:0:0[out]")
                spawn(key, [*prev_in, "-i", video, *raw_in, "-filter_complex", filters,
                            "-map", "[out]", "-map", "0:a?", "-t", f"{dur:.9f}", *tail], path)

        if "png" in fmts:
            png_dir = target("png", "_png")
            os.makedirs(png_dir)

        if not procs and png_dir is None:
            raise RuntimeError("一个输出格式都没选")

        if should_cancel and procs:
            watcher = threading.Thread(target=watch_cancel, daemon=True)
            watcher.start()

        import random as _random
        _random.seed(rand_seed)

        # 复用同一张画布，每帧清空后重画。
        # 不能用 Image.frombuffer 共享 numpy 内存：Pillow 12 返回拷贝，
        # 否则画上去的东西不会出现在原缓冲里，成片会变成全透明。
        canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        data = bytes(w * h * 4)
        is_blank = True
        # 按起始时间排序，滑动指针避免每帧遍历全部句子。
        slots = sorted(segs, key=lambda s: s["t0"])
        ptr = 0
        for i in range(total):
            check_cancel()
            t = start + i / fps
            while ptr < len(slots) and slots[ptr]["t0"] + slots[ptr]["dur"] <= t:
                ptr += 1
            active = []
            j = ptr
            while j < len(slots) and slots[j]["t0"] <= t:
                if t < slots[j]["t0"] + slots[j]["dur"]:
                    active.append(slots[j])
                j += 1

            if active or not is_blank:
                canvas.paste((0, 0, 0, 0), (0, 0, w, h))
                for s in active:
                    R.draw_segment(canvas, t, s, ctx)
                if procs:
                    data = canvas.tobytes()
                is_blank = not active

            # 偏移、间奏、尾帧也要有对应的透明 PNG，序列不能跳号。
            if png_dir is not None:
                canvas.save(os.path.join(png_dir, f"sub_{i + 1:04d}.png"), compress_level=1)
            for _key, p, _f, _path in procs:
                check_cancel()
                try:
                    p.stdin.write(data)
                except (BrokenPipeError, OSError):
                    check_cancel()
                    raise RuntimeError(_pipe_failure(procs))

            done = i + 1
            if done % max(1, total // 200) == 0 or done == total:
                prog(done, total)

        for _k, p, _f, _path in procs:
            check_cancel()
            try:
                p.stdin.close()
            except (BrokenPipeError, OSError):
                check_cancel()
                raise RuntimeError(_pipe_failure(procs))
        failed = []
        for key, p, errf, path in procs:
            # 分段等待，使尚在封装（写 mov 尾部）时也能立即响应取消。
            deadline = time.monotonic() + 60
            while True:
                check_cancel()
                try:
                    rc = p.wait(timeout=max(.01, min(.2, deadline - time.monotonic())))
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= deadline:
                        failed.append(f"{key} 编码超时（60 秒未完成封装）")
                        rc = None
                        break
            check_cancel()
            if rc is not None and rc != 0:
                try:
                    errf.seek(0)
                    txt = errf.read().decode("utf-8", "replace").strip()
                except (OSError, ValueError):
                    txt = ""
                failed.append(f"{key} 编码失败：{txt[-900:] or '无输出'}")
            if rc == 0 and (not os.path.isfile(path) or not os.path.getsize(path)):
                failed.append(f"{key} 编码没有生成有效文件")
        if failed:
            raise RuntimeError("\n".join(failed))

        stop_watch.set()
        if watcher is not None:
            watcher.join()
        check_cancel()
        try:
            _check_source_collision(video, paths, expected)
            _publish_outputs(stage, staged, outs, check_cancel, expected)
        except _ExportRecoveryError:
            # 尽最大努力恢复旧产物；若 Windows 拒绝恢复，不能再删除唯一备份。
            preserve_stage = True
            raise

        return outs
    except _Cancelled:
        log("已取消，原有导出文件未改变")
        return None
    finally:
        stop_watch.set()
        if watcher is not None and watcher.is_alive():
            watcher.join()
        # 无论 Popen、画帧、写管道、封装或发布哪一步失败，都统一清理。
        kill_encoders()
        for _k, p, errf, _path in procs:
            try:
                p.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                pass
            try:
                if p.stdin is not None:
                    p.stdin.close()
            except (OSError, ValueError):
                pass
            errf.close()
        if not preserve_stage and not _rm_output(stage):
            log(f"[警告] 临时导出目录未能清理：{stage}")


class _ExportRecoveryError(RuntimeError):
    pass


def _publish_outputs(stage, staged, outs, check_cancel, expected):
    """同卷重命名发布，覆盖时记录每一步以便失败后恢复旧产物。

    PNG 目录若已存在，只处理工具生成的数字帧，不搬动用户的其它文件。
    """
    import stat

    def ordinary(path, directory=False):
        info = os.lstat(path)
        # 不跟随符号链接或 Windows junction，以免写入其它目录。
        return (not (getattr(info, "st_file_attributes", 0) &
                     getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)) and
                (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)))

    _check_export_snapshot(outs, expected)
    backup = os.path.join(stage, ".previous")
    os.mkdir(backup)
    operations = []  # (src, dst, old_stamp, directory)；计划、执行、倒序撤销。
    final = {}

    def plan(src, dst, stamp=None, directory=False):
        operations.append((src, dst, stamp or _entry_stamp(src, directory), directory))
    for key, source in staged.items():
        target = outs[key]
        check_cancel()
        if key == "png":
            if not os.path.lexists(target):
                plan(source, target, directory=True)
                final[key] = _export_snapshot({key: source})[key]
                continue
            if not ordinary(target, directory=True):
                raise RuntimeError(f"PNG 输出位置不是普通目录：{target}")
            old_dir = os.path.join(backup, os.path.basename(target))
            os.mkdir(old_dir)
            with os.scandir(target) as listing:
                for entry in listing:
                    if re.fullmatch(r"sub_[0-9]{4,}\.png", entry.name, re.IGNORECASE):
                        if not ordinary(entry.path):
                            raise RuntimeError(f"旧帧不是普通文件：{entry.path}")
                        plan(entry.path, os.path.join(old_dir, entry.name), expected[key][1].get(entry.name))
            with os.scandir(source) as listing:
                for entry in listing:
                    if not ordinary(entry.path):
                        raise RuntimeError(f"新帧不是普通文件：{entry.path}")
                    plan(entry.path, os.path.join(target, entry.name))
            final[key] = (expected[key][0], _export_snapshot({key: source})[key][1])
        else:
            if not ordinary(source):
                raise RuntimeError(f"未生成普通输出文件：{source}")
            if os.path.lexists(target):
                if not ordinary(target):
                    raise RuntimeError(f"输出位置不是普通文件：{target}")
                plan(target, os.path.join(backup, os.path.basename(target)), expected[key][0])
            plan(source, target)
            final[key] = (_entry_stamp(source), {})

    # 防止计划时或两次检查之间目标被另一个导出或外部程序改变。
    _check_export_snapshot(outs, expected)

    def stable(stamp):
        # POSIX 重命名会改变 ctime，Windows 文件创建时间不变。
        return stamp if os.name == "nt" or stamp is None or len(stamp) == 4 else stamp[:-1]

    def stable_snapshot(snapshot):
        return {key: (stable(stamp), {name: stable(info) for name, info in frames.items()})
                for key, (stamp, frames) in snapshot.items()}

    def move(src, dst):
        if os.path.lexists(dst):
            raise RuntimeError(f"发布时目标又出现了：{dst}")
        if os.path.dirname(dst).startswith(backup + os.sep) or os.path.dirname(dst) == backup:
            os.replace(src, dst)   # 目标在独占暂存内
        elif os.name == "nt":
            os.rename(src, dst)  # Windows 保证不覆盖同时出现的目标
        else:
            os.rename(src, dst)  # 非 Windows 的 CLI 兼容路径

    moved = []
    try:
        for src, dst, stamp, directory in operations:
            check_cancel()
            if _entry_stamp(src, directory) != stamp:
                raise RuntimeError(f"发布时源文件发生变化：{src}")
            # 现有 PNG 目录也可能在逐帧发布时被另一个程序整体换掉。
            if "png" in outs and expected["png"][0] is not None:
                if _entry_stamp(outs["png"], directory=True) != expected["png"][0]:
                    raise RuntimeError("发布时 PNG 目录发生变化")
            move(src, dst)
            published_stamp = _entry_stamp(dst, directory)
            moved.append((src, dst, published_stamp, directory))
            if stable(published_stamp) != stable(stamp):
                raise RuntimeError(f"发布时源文件发生变化：{src}")
        check_cancel()
        if stable_snapshot(_export_snapshot(outs)) != stable_snapshot(final):
            raise RuntimeError("发布过程中目标发生变化，已停止发布")
    except BaseException as failure:
        rollback_errors = []
        for src, dst, stamp, directory in reversed(moved):
            try:
                if ("png" in outs and expected["png"][0] is not None
                        and outs["png"] in (os.path.dirname(src), os.path.dirname(dst))
                        and _entry_stamp(outs["png"], directory=True) != expected["png"][0]):
                    raise RuntimeError("恢复时 PNG 目录已被替换")
                if os.path.lexists(src):
                    raise RuntimeError(f"恢复位置又出现了：{src}")
                in_backup = os.path.dirname(dst).startswith(backup + os.sep) or os.path.dirname(dst) == backup
                if not in_backup and _entry_stamp(dst, directory) != stamp:
                    raise RuntimeError(f"恢复时外部程序已修改目标：{dst}")
                if directory and not in_backup:
                    # 不搬走其他程序在全新 PNG 目录里同时写入的文件。
                    if stable_snapshot(_export_snapshot({"png": dst})) != stable_snapshot({"png": final["png"]}) or any(
                            not _FRAME_NAME.fullmatch(n) for n in os.listdir(dst)):
                        raise RuntimeError(f"恢复时输出目录已有外部文件：{dst}")
                if os.name == "nt":
                    os.rename(dst, src)
                else:
                    os.replace(dst, src)
            except (OSError, RuntimeError) as exc:
                rollback_errors.append(str(exc))
        if rollback_errors:
            raise _ExportRecoveryError(
                f"发布失败，有旧产物需要手动恢复，已保留临时目录：{stage}\n"
                + "\n".join(rollback_errors)) from failure
        raise


def _rm_output(path, tries=4):
    """删掉产物。Windows 上 ffmpeg 刚被 kill 时文件句柄可能还没释放，所以要重试。"""
    import time as _t
    for i in range(tries):
        try:
            if os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=(i == tries - 1))
                if not os.path.exists(path):
                    return True
            else:
                os.remove(path)
                return True
        except FileNotFoundError:
            return True
        except OSError:
            pass
        _t.sleep(0.2)
    return not os.path.exists(path)


def _pipe_failure(procs):
    """ffmpeg 提前退出时，把真正的报错捧出来，而不是只说 broken pipe。"""
    msgs = []
    for key, p, f, _path in procs:
        if p.poll() not in (None, 0):
            try:
                f.seek(0)
                txt = f.read().decode("utf-8", "replace").strip()
            except Exception:
                txt = ""
            msgs.append(f"{key} 进程退了（码 {p.poll()}）：{txt[-800:] or '无输出'}")
    return "\n".join(msgs) or "ffmpeg 异常退出，但没抓到错误信息"


class _Cancelled(Exception):
    pass




# --------------------------------------------------------------- 界面
class DarkText(ttk.Frame):
    """tk.Text + ttk.Scrollbar 的组合。

    tkinter 自带的 ScrolledText 用的是原生 tk.Scrollbar，在 Windows 上不吃
    background/troughColor 这些选项，深色主题里会露出一条白边，很扎眼。
    这里自己拼一个，滚动条走 ttk，能跟主题一起变深。
    """

    def __init__(self, parent, **kw):
        super().__init__(parent)
        self.text = tk.Text(self, **kw)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        self.text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self._sb = sb

    def configure(self, **kw):
        """配置一律转给内部 Text。

        这里必须显式覆盖：ttk.Frame 本身有 configure 方法，__getattr__ 根本不会
        被触发，于是 logbox.configure(state="disabled") 会调到 Frame 上，
        报 `unknown option "-state"`。
        """
        return self.text.configure(**kw)

    config = configure

    def cget(self, key):
        """读属性也转给内部 Text（Frame 同样自带 cget，不覆盖会报 unknown option）。"""
        return self.text.cget(key)

    def __getattr__(self, name):
        # insert / delete / get / see 这些 Frame 上没有的，转给内部 Text
        return getattr(self.text, name)


# 手写风格的"野性"档位：控制每字大小差和倾斜幅度
HAND_STYLES = {
    "含蓄": {"scale_range": (0.94, 1.06), "rot_range": (-3.0, 3.0)},
    # 参考 2022《月光》live 的细长手写感。变化比“含蓄”稍明显，
    # 但仍保持整行连贯，避免每个字各自乱跳。
    "月光": {"scale_range": (0.91, 1.09), "rot_range": (-4.2, 4.2)},
    "自然": {"scale_range": (0.88, 1.12), "rot_range": (-6.5, 6.5)},
    "张扬": {"scale_range": (0.80, 1.20), "rot_range": (-9.0, 9.0)},
}

# A/B/C 使用可变字重，D 按相同五档插值笔压半径，兼容旧 bold。
THICKNESS = {
    "很细": {"weight": 250, "bold": 0},
    "细":   {"weight": 420, "bold": 0},
    "正常": {"weight": 600, "bold": 0},
    "粗":   {"weight": 800, "bold": 1},
    "很粗": {"weight": 900, "bold": 2},
}

# 样式下拉用的显示名 → 内部代号
STYLE_LABELS = [("A", "A 横排淡入"), ("B", "B 斜排滑入"),
                ("C", "C 粒子聚字"), ("D", "D 手写体"), ("M","组合排版")]

FONT_NICK = {
    "NotoSansSC-VF.ttf": "Noto Sans SC · 黑体",
    "LXGWWenKai-Regular.ttf": "霞鹜文楷",
    "WDXLLubrifontSC-Regular.ttf": "WDXL Lubrifont SC",
    "ShokakiSarari.ttf": "しょかきさらり行体 ★首选",
    "Yosugara.ttf": "夜すがら",
    "ShokakiPen_GyoB.ttf": "しょかきペン行B",
    "ShokakiPen_KaiA.ttf": "しょかきペン楷A",
    "ShokakiPen_SouC.ttf": "しょかきペン草C",
    "Kouzan_Gyousho.ttf": "衡山毛筆行書",
    "Kouzan_Sousho.ttf": "衡山毛筆草書",
    "Migikataagari.ttf": "右肩上がり",
    "AoharuMarkerMini.ttf": "青春マーカー",
    "Yomogi-Regular.ttf": "よもぎ",
    "ZenKurenaido-Regular.ttf": "ぜんくれないど",
    "KleeOne-Regular.ttf": "クレーOne",
    "KaiseiDecol-Regular.ttf": "解星デコール",
    "YuseiMagic-Regular.ttf": "ゆせいマジック",
    "HachiMaruPop-Regular.ttf": "はちまるポップ",
    "SlacksideOne-Regular.ttf": "SlacksideOne",
    "NotoSerifSC-VF.ttf": "思源宋体",
}

FONT_ORDER = ["ShokakiSarari.ttf","LXGWWenKai-Regular.ttf",
              "NotoSansSC-VF.ttf","WDXLLubrifontSC-Regular.ttf", "Yosugara.ttf", "ShokakiPen_GyoB.ttf",
              "ShokakiPen_KaiA.ttf", "ShokakiPen_SouC.ttf",
              "Kouzan_Gyousho.ttf", "Kouzan_Sousho.ttf",
              "Migikataagari.ttf", "AoharuMarkerMini.ttf"]


def scan_fonts():
    """扫 assets/fonts 目录。往里面丢新字体，重启就能在界面里选到。"""
    items = [("思源宋体（默认）", None)]
    try:
        files = [f for f in os.listdir(FONT_DIR)
                 if f.lower().endswith((".ttf", ".otf", ".ttc"))
                 and f != "NotoSerifSC-VF.ttf"]
    except OSError:
        return items
    ordered = [f for f in FONT_ORDER if f in files]
    ordered += sorted(f for f in files if f not in ordered)
    for fn in ordered:
        items.append((FONT_NICK.get(fn) or os.path.splitext(fn)[0], fn))
    return items


FONT_CHOICES = scan_fonts()
HAND_FONT = next((label for label,fn in FONT_CHOICES if fn=="ShokakiSarari.ttf"),FONT_CHOICES[0][0])

# 笔迹预设只改书写特征，保留字号、位置、墨色和时间。
PENS = {
    # 细、舒展、轻微倾斜，作为《月光》live 方向的最高质量默认档。
    "日记": dict(thickness="细",hand_style="月光",texture="清墨",spacing="6.5",slant="7",cross_join=False),
    "夏日": dict(thickness="正常",hand_style="自然",texture="清墨",spacing="1.5",slant="12",cross_join=True),
    "情绪": dict(thickness="粗",hand_style="张扬",texture="干笔",spacing="0",slant="19",cross_join=True),
}

SAMPLE = """# 一行一句，时间在前。三种写法都认：
#   [00:12.40] だから僕は音楽を辞めた
#   00:12.40 だから僕は音楽を辞めた
#   12.4 だから僕は音楽を辞めた
# 选中一句后，可以直接在画面里拖动手写字幕，或在「本句」设置位置和字号。
# 井号开头是注释
#
# 不想手写时间：只管把歌词一行行写下来，
# 然后选视频 → 点左下「点拍」→「开始点拍」→ 边听边敲空格。

[00:00.40] だから僕は音楽を辞めた
[00:04.00] 夏の風、青い空
[00:08.20] いつかまた会えるかな
"""


class App(StudioMixin, EditorMixin, tk.Tk):
    def __init__(self, quiet=False):
        if os.name=="nt":
            # 在创建首个窗口前独立分组，避免任务栏沿用 pythonw 的图标。
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        super().__init__()
        if quiet:
            self.withdraw()
        self.report_callback_exception = self._on_error
        self.title("字幕工具 · video-subtitle-fx")
        # 按屏幕比例定窗口，别写死：4K 屏 150% 缩放下 1000 逻辑像素会顶出屏幕
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = min(2160, int(sw * 0.93))
        h = min(1320, int(sh * 0.88))
        self.geometry(f"{w}x{h}")
        self.minsize(1060, min(700,int(sh*.88)))

        self.video = tk.StringVar()
        self._missing_video_path = ""
        self.out_dir = tk.StringVar()
        self.last_out = None
        self.name = tk.StringVar(value="subs")
        for key,value in style_bank.DEFAULTS.items():
            factory=tk.BooleanVar if isinstance(value,bool) else tk.StringVar
            setattr(self,key,factory(value=value))
        self.collection.set("手写")
        self.multiline.set(True)
        self.style = tk.StringVar(value="D")
        self.style_label = tk.StringVar(value="D 手写体")
        self.font_label = tk.StringVar(value=HAND_FONT)
        self.size = tk.StringVar(value="96")
        self.pos_y = tk.StringVar(value="0.83")
        self.overlap = tk.StringVar(value="0.12")
        self.accent = (200, 16, 46)
        self.ink = (255, 255, 255)
        self.kana = tk.BooleanVar(value=True)
        self.rule = tk.BooleanVar(value=True)
        self.fmt_prores = tk.BooleanVar(value=True)
        self.fmt_webm = tk.BooleanVar(value=False)
        self.fmt_png = tk.BooleanVar(value=False)
        self.fmt_preview = tk.BooleanVar(value=False)
        self.fmt_burned = tk.BooleanVar(value=False)
        self.show_beat = tk.BooleanVar(value=False)
        self.natural = tk.BooleanVar(value=True)
        self.texture = tk.StringVar(value="清墨")
        self.edge = tk.StringVar(value="无")
        self.shade = tk.StringVar(value="#0e121d")
        self.spacing = tk.StringVar(value="1.5")
        self.slant = tk.StringVar(value="12")
        self.opacity = tk.StringVar(value="94")
        self.loop_line = tk.BooleanVar(value=False)
        self._loop_range = None
        self.write_on = tk.BooleanVar(value=True)
        self.hand_style = tk.StringVar(value="自然")
        self.thickness = tk.StringVar(value="正常")
        self.write_dur = tk.StringVar(value="0.38")
        self.enter_dur = tk.StringVar(value="1.8")
        self.exit_dur = tk.StringVar(value="0.35")

        self.meta_txt = tk.StringVar(value="未选视频")
        self.status = tk.StringVar(value="就绪")
        self.info = {"w": 1920, "h": 1080, "fps": 25.0, "dur": 0.0}

        self.segs = []
        self.cur_idx = -1
        self._bg_cache = OrderedDict()
        self._bg_cache_bytes = 0
        self._bg_cache_limit = 192 * 1024 * 1024
        self._bg_request = None
        self._bg_inflight = None
        self._bg_worker = None
        self._bg_failed = None
        self._still_ctx = None
        self._still_ctx_key = None
        self._still_source = None
        self._still_state = None
        self._still_prepared = {}
        self._photo = None
        self._prev_job = None
        self._running = False
        self._cancel = False
        self._worker = None
        self._q = queue.Queue()

        # 点拍器
        self.audio_path = None
        self.audio_key = None
        self._audio_temp = None
        self._audio_alias = f"subbeats{id(self):x}"
        self.audio_open = False
        self.audio_len = 0
        self.playing = False
        self.beat_mode = False
        self.beat_rows = []
        self.beat_ptr = 0
        self.beat_filled = []
        self.last_tap = 0.0
        self.pos_txt = tk.StringVar(value="00:00.00 / 00:00.00")
        self.beat_txt = tk.StringVar(value="先选视频，再点「开始点拍」")

        # 实时播放预览
        self.play_txt = tk.StringVar(value="")
        self._pv_proc = None
        self._pv_playing = False
        self._pv_t0 = 0.0
        self._pv_idx = 0
        self._pv_size = (960, 540)
        self._pv_paused_at = None      # 暂停时停在哪一秒，None 表示没有可续播的位置
        self._pv_logged_err = False    # 预览渲染出错只记一次，别刷屏
        self._pv_job = None
        self._pv_q = None              # 后台线程读出来的帧往这塞
        self._pv_silent = False        # 无音轨时静音播放，用系统时钟代替音频时钟
        self._pv_clock_pos = 0.0
        self._pv_clock_wall = 0.0
        self._pv_ctx = None
        self._pv_bytes = 0
        self._pv_segments = []
        self._pv_starts = []
        self._pv_ptr = 0
        self._seg_starts = []
        self._seg_ends = []

        self.cross_join = tk.BooleanVar(value=True)
        self.vertical = tk.BooleanVar(value=False)
        self.pos_x = tk.StringVar(value="0.5")
        self.offset = tk.StringVar(value="0")
        self.preset_name = tk.StringVar()
        self._build_ui()
        self.lyric.insert("1.0", SAMPLE)
        self.after(250, self._init_sash)
        self._bind_events()
        self.init_editor(SKILL, FONT_CHOICES, STYLE_LABELS, split_suffix)
        if not quiet:
            self.init_recovery()
        self._reparse()
        if self.segs:
            self.lyric.mark_set("insert", f'{self.segs[0]["_line"]}.0')
            self.read_line()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(80, self._pump)
        self.after(100, self._beat_tick)

    # ---------------- 布局
    def _load_app_icon(self):
        try:
            with Image.open(ICO) as image:
                # Tk 的 default 只设置窗口类，主窗口要另设一次才能响应 WM_GETICON。
                photos=[ImageTk.PhotoImage(image.ico.getimage((size,size)),master=self)
                        for size in (32,16,20,24,40,48,64,96,128,256)]
                self.iconphoto(True,*photos)
                self.iconphoto(False,*photos)
                return ImageTk.PhotoImage(image.ico.getimage((30,30)),master=self)
        except (OSError,AttributeError,ValueError,tk.TclError):
            return None

    def _build_ui(self):
        self.build_studio(sys.modules[__name__])

    def _bind_events(self):
        self.lyric.text.bind("<KeyRelease>", self._on_caret)
        self.lyric.text.bind("<ButtonRelease-1>", self._on_caret)
        self.lyric.text.bind("<space>", self._key_space)
        self.lyric.text.bind("<BackSpace>", self._key_back)
        self.bind("<Escape>", lambda e: self.beat_end() if self.beat_mode else self.toggle_focus() if self.focus_view else None)
        self.preview.bind("<Configure>", self._on_resize)
        self.timeline.bind("<Configure>", lambda e: self._tl_redraw())
        self.timeline.bind("<Button-1>", self._tl_press)
        self.timeline.bind("<B1-Motion>", self._tl_drag)
        self.timeline.bind("<ButtonRelease-1>", self._tl_release)

    # ---------------- 点拍器
    def _close_audio(self):
        if self.audio_open:
            mci(f"stop {self._audio_alias}")
            mci(f"close {self._audio_alias}")
            self.audio_open = False
        self.audio_len = 0

    def _discard_audio(self):
        """Release only this instance's private audio cache."""
        self._close_audio()
        self.audio_path = None
        self.audio_key = None
        if self._audio_temp is not None:
            try:
                self._audio_temp.cleanup()
            except OSError as exc:
                self.log(f"无法清理音频缓存 · {exc}")
                return False
            self._audio_temp = None
        return True

    def ensure_audio(self):
        """Extract the audio on the media timeline, including leading silence."""
        v = self.video.get()
        try:
            stat = os.stat(v)
            if not os.path.isfile(v):
                raise OSError("not a file")
            key = (v, stat.st_mtime_ns, stat.st_size)
        except (OSError, ValueError):
            self._discard_audio()
            return None
        if self.audio_key == key:
            if self.audio_path is None or os.path.isfile(self.audio_path):
                return self.audio_path
        if not self._discard_audio():
            return None
        ffmpeg = find_tool("ffmpeg")
        if not ffmpeg:
            self.log("找不到 ffmpeg，无法提取音频")
            return None
        self.beat_txt.set("正在从视频提取音频，请稍候…")
        self.update_idletasks()
        try:
            self._audio_temp = tempfile.TemporaryDirectory(prefix="subfx-audio-")
            out = os.path.join(self._audio_temp.name, "audio.wav")
            r = subprocess.run(
                [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
                 "-i", v, "-vn", "-af", "aresample=async=1:first_pts=0",
                 "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", out],
                capture_output=True, creationflags=CREATE_NO_WINDOW)
        except OSError as exc:
            self._discard_audio()
            self.log(f"音频提取失败 · {exc}")
            return None
        if r.returncode != 0 or not os.path.isfile(out):
            stderr = r.stderr.decode("utf-8", "replace")
            self._discard_audio()
            # Avoid repeatedly attempting the same video with no audio stream
            # on every loop, while retaining retry for transient failures.
            if "does not contain any stream" in stderr:
                self.audio_key = key
            self.log("音频提取失败：" + stderr[-400:])
            return None
        self.audio_path = out
        self.audio_key = key
        return out

    def open_audio(self):
        if _winmm is None:
            return False
        p = self.ensure_audio()
        if not p:
            return False
        if self.audio_open:
            return True
        err = mci(f'open "{p}" type waveaudio alias {self._audio_alias}')
        if err != 0:
            self.log(f"打不开音频（mci 错误码 {err}）")
            return False
        self.audio_open = True
        if mci(f"set {self._audio_alias} time format milliseconds") != 0:
            self._close_audio()
            return False
        try:
            self.audio_len = int(mci_query(f"status {self._audio_alias} length") or 0)
        except (TypeError, ValueError):
            self.audio_len = 0
        if self.audio_len <= 0:
            self._close_audio()
            return False
        return True

    def audio_pos(self):
        v = mci_query(f"status {self._audio_alias} position") if self.audio_open else None
        try:
            return int(v)
        except (TypeError, ValueError):
            return 0

    def audio_toggle(self):
        if self._pv_playing:
            self.preview_stop()
        if not self.audio_open and not self.open_audio():
            return
        mode = mci_query(f"status {self._audio_alias} mode") or "stopped"
        if mode == "playing":
            mci(f"pause {self._audio_alias}")
            self.playing = False
            self.btn_play.configure(text="▶ 播放")
        elif mode == "paused":
            mci(f"resume {self._audio_alias}")
            self.playing = True
            self.btn_play.configure(text="暂停")
        else:
            mci(f"seek {self._audio_alias} to 0")
            mci(f"play {self._audio_alias}")
            self.playing = True
            self.btn_play.configure(text="暂停")

    def beat_play_here(self):
        """从当前待定句前一点开始播。"""
        if self._pv_playing:
            self.preview_stop()
        if not self.audio_open and not self.open_audio():
            return
        base = self.last_tap
        if self.beat_ptr < len(self.beat_rows):
            r = self.beat_rows[self.beat_ptr]
            if r["t0"] is not None:
                base = r["t0"]
        ms = max(0, int((base - 1.2) * 1000))
        mci(f"seek {self._audio_alias} to {ms}")
        mci(f"play {self._audio_alias}")
        self.playing = True
        self.btn_play.configure(text="暂停")

    def beat_toggle(self):
        if self.beat_mode:
            self.beat_end()
        else:
            self.beat_start()

    def beat_current_chorus(self):
        if self.beat_mode:
            return
        if not self.show_beat.get():
            self._toggle_beat()
        self.beat_start(self._line)
        if self.beat_mode:
            self.beat_play_here()

    def beat_start(self,only_line=None):
        if self._pv_playing:
            self.preview_stop()
        v = self.video.get()
        if not v or not os.path.exists(v):
            messagebox.showwarning("先选视频", "点拍要用音轨，先点右上角「选择视频」视频")
            return
        if _winmm is None:
            messagebox.showerror("用不了", "拿不到 winmm，点拍不可用；手写时间仍可正常出片")
            return
        rows = self.project_rows(self.lyric.get("1.0","end"))
        if only_line is not None:
            rows=[r for r in rows if r["line"]==only_line]
        if not rows:
            messagebox.showwarning("没歌词", "文本框里没有可用的歌词行")
            return
        params=self.params()
        for r in rows:
            segment=prepare_segment(r,self.style.get(),params,kana=self.kana.get())
            p=segment["params"]
            if segment["style"]=="M" and p.get("motion")=="大字" and p.get("cut_mode")=="逐字打点":
                r["letters"]="".join(segment["text"].replace("\\n","").split())
                r["taps"]=[]
        if only_line is not None and not rows[0].get("letters"):
            self.status.set("请先选择需要逐字打点的副歌行")
            return
        todo = [i for i, r in enumerate(rows) if r["t0"] is None]
        if only_line is not None:
            todo=[0]
        if not todo:
            if not messagebox.askyesno("都有时间了",
                                       "每一句都已经有时间了。\n点拍会从头覆盖，确定？"):
                return
            first = 0
        else:
            first = todo[0]
        self.commit_edit()
        self.skip_timed = bool(todo)
        self.beat_rows = rows
        self.beat_ptr = first
        self.beat_filled = []
        self.last_tap = 0.0
        self.beat_mode = True
        # 点拍期间必须锁住歌词框：行号是扫描时记下的，用户中途插一行，
        # 后面所有行号都会错位，写回去就会覆盖掉别的行内容。
        try:
            self.lyric.configure(state="disabled")
        except Exception:
            pass
        self.btn_beat.configure(text="结束点拍")
        if not self.open_audio():
            self.beat_mode = False
            try:
                self.lyric.configure(state="normal")
            except Exception:
                pass
            self.btn_beat.configure(text="开始点拍")
            messagebox.showwarning(
                "这个视频没有声音",
                "点拍要靠听声音来打时间，视频没有音轨就没法点。\n\n"
                "两个办法：\n"
                "  · 在左边歌词里手写时间（戳「格式说明」看写法）\n"
                "  · 换一个带声音的视频\n\n"
                "出片和播放预览不受影响，静音也能用。")
            return
        self._paint_beat()
        self._beat_hint()
        self.pos_txt.set(f"00:00.00 / {fmt_mmss(self.audio_len / 1000)}")
        self.log(f"点拍就绪：{len(rows)} 句，从第 {first + 1} 句开始，"
                 f"音频长 {fmt_mmss(self.audio_len / 1000)}")
        self.lyric.text.focus_set()

    def beat_end(self):
        was = bool(self.beat_filled)
        self.beat_mode = False
        try:
            self.lyric.configure(state="normal")
        except Exception:
            pass
        self.btn_beat.configure(text="开始点拍")
        self._close_audio()
        self.playing = False
        self.btn_play.configure(text="▶ 播放")
        self.lyric.tag_remove("b_fixed", "1.0", "end")
        self.lyric.tag_remove("b_cur", "1.0", "end")
        self.beat_txt.set(f"点拍结束，记录了 {len(self.beat_filled)} 个时间点" if was
                          else "先选视频，再点「开始点拍」")
        self.commit_edit()
        self.redraw_editor()

    def beat_tap(self):
        if not self.beat_mode:
            return
        if self.beat_ptr >= len(self.beat_rows):
            self.beat_txt.set("全部定完了 · 按 Esc 或点「结束点拍」")
            return
        try:
            lead = float(self.lead.get() or 0)
        except ValueError:
            lead = 0.15
        t = max(0.0, self.audio_pos() / 1000.0 - lead)
        r = self.beat_rows[self.beat_ptr]
        old = self.lyric.get(f"{r['line']}.0", f"{r['line']}.end")
        taps=r.get("taps",[])
        t=round(t,2)
        if taps and t<=taps[-1]:
            self.beat_txt.set("下一字的时间必须晚于上一字，可用 Backspace 重打")
            return
        self.beat_filled.append((r["line"], old, r["t0"]))
        suffix=r["suffix"]
        if r.get("letters"):
            taps.append(t)
            suffix=RE_BEATS.sub("",suffix)+beat_suffix([v-taps[0] for v in taps[1:]])
        r["t0"]=taps[0] if taps else t
        self.set_line_time(r["line"],r["t0"],r["text"],suffix)
        self.last_tap = t
        if len(taps)>=len(r.get("letters","")):
            self.beat_ptr += 1
            while (getattr(self,"skip_timed",False) and self.beat_ptr < len(self.beat_rows)
                   and self.beat_rows[self.beat_ptr]["t0"] is not None):
                self.beat_ptr += 1
        self._paint_beat()
        self._beat_hint()

    def beat_back(self):
        if not self.beat_mode or not self.beat_filled:
            return
        line_no, old_text, old_t0 = self.beat_filled.pop()
        self.set_line_time(line_no, None, old_text)
        for r in self.beat_rows:
            if r["line"] == line_no:
                r["t0"] = old_t0
                if r.get("taps"):
                    r["taps"].pop()
                break
        self.beat_ptr = next((i for i, r in enumerate(self.beat_rows)
                              if r["line"] == line_no), 0)
        self._paint_beat()
        self._beat_hint()

    def set_line_time(self, line_no, t, text, suffix=""):
        stamp = fmt_mmss(t) if t is not None else ""
        if t is not None and abs(t-round(t,2)) > .0001:
            stamp = f"{int(t//60):02d}:{t%60:06.3f}"
        new = (f"[{stamp}] {text}" if t is not None else text) + (suffix or "")
        # 点拍期间 Text 是 disabled，写之前临时解锁
        was = str(self.lyric.cget("state"))
        if was == "disabled":
            self.lyric.configure(state="normal")
        self.lyric.delete(f"{line_no}.0", f"{line_no}.end")
        self.lyric.insert(f"{line_no}.0", new)
        if was == "disabled":
            self.lyric.configure(state="disabled")

    def _paint_beat(self):
        self.lyric.tag_remove("b_fixed", "1.0", "end")
        self.lyric.tag_remove("b_cur", "1.0", "end")
        if not self.beat_mode:
            return
        self.lyric.tag_configure("b_fixed", background=self._P.CARD_HOV)
        self.lyric.tag_configure("b_cur", background=self._P.ACCENT_D)
        for r in self.beat_rows:
            if r["t0"] is not None:
                self.lyric.tag_add("b_fixed", f"{r['line']}.0", f"{r['line']}.end")
        if self.beat_ptr < len(self.beat_rows):
            ln = self.beat_rows[self.beat_ptr]["line"]
            self.lyric.tag_add("b_cur", f"{ln}.0", f"{ln}.end")
            self.lyric.see(f"{ln}.0")

    def _beat_hint(self):
        if not self.beat_mode:
            self.beat_txt.set("先选视频，再点「开始点拍」")
            return
        if self.beat_ptr >= len(self.beat_rows):
            self.beat_txt.set("全部定完了 · 按 Esc 或点「结束点拍」")
            return
        r = self.beat_rows[self.beat_ptr]
        if r.get("letters"):
            j=len(r["taps"])
            self.beat_txt.set(f"第 {r['line']} 行 · {j+1}/{len(r['letters'])} 字  「{r['letters'][j]}」"
                              "    空格打点 · Backspace 退一字 · Esc 结束")
            return
        self.beat_txt.set(
            f"第 {self.beat_ptr + 1}/{len(self.beat_rows)} 句  「{r['text'][:26]}」"
            "    —— 空格定这一句 · Backspace 退一句 · Esc 结束")

    def _beat_tick(self):
        if self.audio_open:
            p = self.audio_pos()
            if self.beat_mode and self.playing:
                self._tl_update(p / 1000)
            self.pos_txt.set(f"{fmt_mmss(p / 1000)} / {fmt_mmss(self.audio_len / 1000)}")
            if self.playing and (mci_query(f"status {self._audio_alias} mode") or "") == "stopped":
                self.playing = False
                self.btn_play.configure(text="▶ 播放")
        self.after(100, self._beat_tick)

    def _key_space(self, _e=None):
        if self.beat_mode:
            self.beat_tap()
            return "break"
        return None

    def _key_back(self, _e=None):
        if self.beat_mode:
            self.beat_back()
            return "break"
        return None

    def on_close(self):
        if not self.can_leave():
            return
        self.clear_recovery()
        # 播放先停
        try:
            self.preview_stop()
        except Exception:
            pass
        # 出片跑到一半就直接关窗口的话，不管它会在后台留下孤儿 ffmpeg 进程
        # 继续占 CPU 写文件，所以先发取消信号，等它自己收尾
        if self._running:
            self._cancel = True
            w = self._worker
            if w is not None and w.is_alive():
                try:
                    w.join(timeout=3.0)
                except Exception:
                    pass
        self.destroy()

    # ---------------- 交互
    def _on_error(self, etype, value, tb):
        msg = "".join(traceback.format_exception(etype, value, tb))
        try:
            self.log(msg)
        except Exception:
            pass
        messagebox.showerror("出错了", msg.strip().splitlines()[-1][:400] +
                             "\n\n详情见「视图」里的日志")

    def pick_video(self):
        p = filedialog.askopenfilename(
            title="选视频",
            filetypes=[("视频", "*.mp4 *.mov *.mkv *.avi *.webm *.flv"), ("全部", "*.*")])
        if not p:
            return
        self.load_video(p)

    def load_video(self, p):
        # 校验成功前不改当前工程、播放头、素材路径或预览缓存。
        try:
            info = probe_video(p)
        except (ValueError, OSError) as exc:
            self.status.set("视频未载入 · " + str(exc))
            self.log(f"[视频未载入] {p} · {exc}")
            messagebox.showwarning("视频未载入", str(exc), parent=self)
            return False
        self.preview_stop()
        if self.audio_open:
            self.beat_end()
        self._discard_audio()
        self._pv_paused_at = None
        self._sync_play_btn()
        self.video.set(p)
        self._missing_video_path = ""
        self.info = info
        self.update_range_label()
        self.load_wave(p)
        self.start_sec=0.
        d = self.info["dur"]
        self.meta_txt.set(f"{self.info['w']}×{self.info['h']}  "
                          f"{self.info['fps']:g}fps  "
                          f"{int(d // 60)}:{d % 60:04.1f}")
        base = os.path.splitext(os.path.basename(p))[0]
        if self.name.get() in ("subs", ""):
            self.name.set(re.sub(r'[\\/:*?"<>|]', "_", base)[:40])
        if not self.out_dir.get():
            self.out_dir.set(os.path.join(os.path.dirname(p), "subs_out"))
        self._invalidate_still()
        self._tl_redraw()
        self.status.set("视频已载入")
        self.refresh_preview()
        return True

    def import_txt(self):
        if self.beat_mode:
            return
        p = filedialog.askopenfilename(title="导入歌词", filetypes=[("文本", "*.txt *.lrc"), ("全部", "*.*")])
        if not p:
            return
        for enc in ("utf-8-sig", "utf-8", "cp932", "gbk", "utf-16"):
            try:
                with open(p, encoding=enc) as fh:
                    lyrics = fh.read()
                    self.preview_stop()
                    self._pv_paused_at=None
                    self.filter.set("")
                    self.commit_edit()
                    self.lyric.replace("1.0","end-1c",lyrics)
                    self._cue_data = {}
                    self._cue_text = self.lyric.get("1.0","end-1c")
                    rows=scan_lyric_lines(lyrics)
                    first=next((r["line"] for r in rows if r["t0"] is not None),1)
                    self.lyric.mark_set("insert",f"{first}.0")
                    self.cur_idx = 0
                    self.commit_edit()
                    self.redraw_editor()
                self.status.set(f"已导入 {os.path.basename(p)}（{enc}）")
                self._reparse()
                return
            except UnicodeDecodeError:
                continue
            except OSError as e:
                messagebox.showerror("读不了", str(e))
                return
        messagebox.showerror("编码认不出", "这个 txt 的编码试了 utf-8 / cp932 / gbk / utf-16 都不行，另存成 UTF-8 再试")

    def pick_out(self):
        p = filedialog.askdirectory(title="输出目录")
        if p:
            self.out_dir.set(p)

    def pick_shade(self):
        c=colorchooser.askcolor(color=self.shade.get(),title="柔影和描边颜色")
        if c and c[1]:
            self.shade.set(c[1])
            self.commit_edit()
            self.refresh_preview()

    def pick_color(self):
        c = colorchooser.askcolor(color="#%02x%02x%02x" % self.accent, title="强调色")
        if c and c[0]:
            self.accent = tuple(int(v) for v in c[0])
            self.commit_edit()
            self.legacy_color.configure(bg="#%02x%02x%02x" % self.accent)
            self.accent_btn.configure(bg="#%02x%02x%02x" % self.accent)
            self.refresh_preview()

    def pick_ink(self):
        c = colorchooser.askcolor(color="#%02x%02x%02x" % self.ink, title="字幕文字颜色")
        if c and c[0]:
            self.ink = tuple(int(v) for v in c[0])
            self.commit_edit()
            self.ink_btn.configure(bg="#%02x%02x%02x" % self.ink)
            self.refresh_preview()

    def _y_slide(self, v):
        """拖滑块：写数字框 + 重画。保留三位小数，否则细调看不出变化。"""
        if getattr(self, "_restoring", False):
            return
        self.pos_y.set(f"{float(v):.3f}")
        self.refresh_preview()

    def _y_typed(self):
        """手填数字：校验后回写滑块，再重画。超出 0~1 直接夹住。"""
        try:
            y = float(self.pos_y.get())
        except ValueError:
            # 填了非数字就还原成滑块当前值，别让参数链路拿着脏数据
            try:
                y = float(self.y_scale.get())
            except Exception:
                y = 0.83
        y = max(0.0, min(1.0, y))
        if abs(self.y_scale.get()-y)<1e-7 and self.pos_y.get().strip() in (str(y),f"{y:.3f}"):
            return
        self.pos_y.set(f"{y:.3f}")
        try:
            self.y_scale.set(y)
        except Exception:
            pass
        self.refresh_preview()

    def step(self, d):
        if self._pv_playing:
            self.preview_stop()
        self._pv_paused_at = None
        self._sync_play_btn()
        self._reparse()
        if not self.segs:
            return
        self.cur_idx = max(0, min(len(self.segs) - 1, self.cur_idx + d))
        self._jump_to(self.segs[self.cur_idx]["_line"])
        self.refresh_preview()

    def _jump_to(self, line_no):
        self.lyric.mark_set("insert", f"{line_no}.0")
        self.read_line()
        self.lyric.see(f"{line_no}.0")
        self.lyric.tag_remove("sel", "1.0", "end")
        if not self.raw:
            self.lyric.tag_add("sel", f"{line_no}.0", f"{line_no}.end")

    def _on_caret(self, _e=None):
        if self.beat_mode:
            return
        line = int(self.lyric.index("insert").split(".")[0])
        if line != self._line:
            self.read_line()
        for i, s in enumerate(self.segs):
            if s["_line"] == line:
                if i != self.cur_idx:
                    self._pv_paused_at=None
                    self.cur_idx = i
                    self.refresh_preview()
                return

    def project_rows(self, text):
        rows = scan_lyric_lines(text)
        data = self.cue_data()
        if not data:
            return rows
        base = self.style_state()
        profiles = self.live_profiles(base)
        for r in rows:
            item = data.get(str(r["line"]),{})
            if "duration" in item:
                r["duration"] = item["duration"]
            if "id" in item:
                r["cue_id"] = item["id"]
            if style_bank.card_name(item) or item.get("fields"):
                state = self.cue_style(r,item,base,profiles)
                r.update(visual=style_bank.render_params(state,self.api),
                         visual_style=state["style"],visual_kana=state["kana"])
        return rows

    def _reparse(self):
        try:
            ov = float(self.overlap.get() or 0.12)
        except ValueError:
            ov = 0.12
        txt = self.lyric.get("1.0", "end")
        try:
            offset = float(self.offset.get() or 0)
            if not math.isfinite(offset):
                raise ValueError
            self.offset_error = False
        except ValueError:
            offset = 0.
            self.offset_error = True
        live=self.style.get()=="M" and self.motion.get() in style_bank.LIVE_MOTIONS
        self.rows = self.project_rows(txt)
        segs, errs = parse_lyrics(txt, overlap=ov, offset=offset, live=live, project_rows=self.rows)
        self.param_errors = [e for e in errs if " 无效（" in e]
        if self.offset_error:
            errs.insert(0,"整体偏移必须是秒数")
        self.lyric_errors = errs
        self.segs = segs
        self._seg_starts = [s["t0"] for s in segs]
        self._seg_ends = []
        latest = -float("inf")
        for s in segs:
            latest = max(latest,s["t0"]+s["dur"])
            self._seg_ends.append(latest)
        self._pv_segments = []
        self._pv_starts = []
        self.draw_rows()
        n_all = len(self.rows)
        n_todo = max(0, n_all - len(segs))
        msg = f"{len(segs)} 句"
        if n_todo:
            msg += f"，{n_todo} 行还没时间（可点拍）"
        self.status.set(msg)
        if errs:
            self.log("\n".join(errs))
        self.cur_idx = max(0,min(self.cur_idx,len(segs)-1)) if segs else -1
        if self._pv_playing:
            self._prepare_playback(self._pv_size[0])
            self._loop_range=self.loop_bounds()
        self._tl_redraw()

    # ---------------- 预览
    def font_path(self):
        return style_bank.font_path(self.font_label.get(),self.api)

    def style_state(self):
        state={k:getattr(self,k).get() for k in STYLE_KEYS}
        state.update(ink=list(self.ink),accent=list(self.accent))
        return state

    def params(self):
        state=self.style_state()
        params=style_bank.render_params(state,self.api)
        profiles=self.live_profiles(state)
        if profiles:
            params["_live_profiles"]={section:dict(style_bank.render_params(profile,self.api),
                                                     _kana=profile["kana"])
                                      for section,profile in profiles.items()}
        return params

    def _prepare_playback(self,width):
        params=self.params()
        source=(self.info["w"],self.info["h"])
        scale=width/max(1,source[0])
        self._pv_segments=[prepare_segment(s,self.style.get(),params,scale,self.kana.get(),source)
                           for s in self.segs]
        self._pv_starts=[s["t0"] for s in self._pv_segments]

    def _on_resize(self, _e=None):
        if self._prev_job:
            self.after_cancel(self._prev_job)
        self._prev_job = self.after(260, self.refresh_preview)

    def _on_style_pick(self, _e=None):
        """下拉选中的显示名映射回 A/B/C/D，再触发重绘。"""
        cur = self.style_label.get()
        for code, label in STYLE_LABELS:
            if label == cur:
                self.style.set(code)
                if code == "D" and self.font_label.get() == FONT_CHOICES[0][0]:
                    self.font_label.set(next((label for label,fn in FONT_CHOICES
                                              if fn=="ShokakiSarari.ttf"), FONT_CHOICES[0][0]))
                    if self.size.get() == "132":
                        self.size.set("96")
                break
        self.refresh_preview()

    def preview_size(self):
        w,h=self.display_size()
        k=min(1,1280/w,1080/h)
        return max(1,round(w*k)),max(1,round(h*k))

    def _sync_play_btn(self):
        self.btn_playprev.configure(image=self.icons["pause" if self._pv_playing else "play"])

    def preview_toggle(self):
        if self._pv_playing:
            self.preview_stop()
            self.refresh_preview()
        elif self._pv_paused_at is not None:
            # 从暂停的地方接着播（中途改字幕/改样式都算数，时间轴没动就行）
            self.preview_play(self._pv_paused_at)
        else:
            self.preview_play()

    def loop_bounds(self):
        if self.loop_region.get():
            return self.range_bounds()
        if not self.loop_line.get() or not 0<=self.cur_idx<len(self.segs):
            return None
        seg=self.segs[self.cur_idx]
        lo=max(0.,seg["t0"])
        hi=seg["t0"]+seg["dur"]
        if self.cur_idx+1<len(self.segs):
            hi=min(hi,self.segs[self.cur_idx+1]["t0"])
        if self.info["dur"]:
            hi=min(hi,self.info["dur"])
        return (lo,hi) if hi-lo>=.12 else None

    def change_loop(self):
        if self.loop_line.get():
            self.loop_region.set(False)
        if self._pv_playing:
            self._loop_range=self.loop_bounds()
        self.status.set("循环本句" if self.loop_line.get() else "连续播放")

    def preview_play(self, from_t=None, *, repeat=False):
        if not self.font_path():
            self.status.set("缺少字体文件 · "+self.font_label.get()+"    请补回或手动选择字体")
            return
        v = self.video.get()
        if not v or not os.path.exists(v):
            messagebox.showwarning("先选视频", "播放预览要用视频，先点右上角「选择视频」")
            return
        # 首次播放先重新解析，循环重播复用编辑器更新后的句子。
        if not repeat:
            self._reparse()
        if not self.segs and not (self.loop_region.get() and self.range_bounds()):
            messagebox.showwarning("没歌词", "歌词里没有能用的句子")
            return
        self.cur_idx = max(0, min(len(self.segs) - 1, self.cur_idx))
        ffmpeg = find_tool("ffmpeg")
        if not ffmpeg:
            messagebox.showerror("没 ffmpeg", "找不到 ffmpeg.exe")
            return
        self.preview_stop()
        if self.beat_mode:
            self.beat_end()

        self._loop_range=self.loop_bounds()
        if self.loop_line.get() or self.loop_region.get():
            if not self._loop_range:
                self.status.set("请先设置有效区间" if self.loop_region.get() else "本句在片外或不足 0.12 秒，无法循环")
                return
            lo,hi=self._loop_range
            if repeat or from_t is None or not lo<=from_t<hi-.05:
                from_t=lo
        if from_t is None:
            i = max(0, min(len(self.segs) - 1, self.cur_idx)) if self.segs else 0
            from_t = (self.segs[i]["t0"] - 0.6) if self.segs else 0.0
        from_t = max(0.0, float(from_t))

        # 时间轴超出视频时，点播放会直接读到 EOF，画面一闪就停，用户会以为坏了。
        # 这里先说清楚，能救就退到上一句在片内的。
        vdur = self.info.get("dur") or 0.0
        if vdur > 0 and self.segs and not self._loop_range:
            over, cut = check_overrun(self.segs, vdur)
            inside = [s for s in self.segs if s["t0"] < vdur - 0.05 and s["t0"] + s["dur"] > 0]
            warned = False
            if from_t >= vdur - 0.05 or not inside:
                if not inside:
                    messagebox.showwarning(
                        "时间轴全在视频外",
                        f"所有歌词都在视频范围以外，请检查整体偏移和视频时长（{fmt_mmss(vdur)}），没有能预览的内容。\n\n"
                        "先改歌词时间，或者换一个更长的视频。")
                    return
                prev = inside[-1]
                messagebox.showinfo(
                    "这句在视频外",
                    f"当前这句的时间超过了视频时长（{fmt_mmss(vdur)}），播不出来。\n\n"
                    f"改成从最后一句片内歌词 {fmt_mmss(prev['t0'])}「{prev['text'][:14]}」开始播。")
                from_t = max(0.0, prev["t0"] - 0.6)
                warned = True

            if over and not warned:
                lines = [f"视频只有 {fmt_mmss(vdur)}，有句子的开始时间超了：", ""]
                lines.append(f"{len(over)} 句在视频结束之后，预览时看不到：")
                for s in over[:5]:
                    lines.append(f"    {fmt_mmss(s['t0'])}  {s['text'][:16]}")
                if len(over) > 5:
                    lines.append(f"    …还有 {len(over) - 5} 句")
                lines.append("")
                lines.append("出片时也一样，超出部分不会出现。")
                lines.append("要么把时间改小，要么换个更长的视频。")
                messagebox.showwarning("时间轴超出视频", "\n".join(lines))
            if over or cut:
                note = f"[提示] {len(over)} 句在片外"
                if cut:
                    note += f"，{len(cut)} 句会显示到片尾之外（结尾那一小段会被切，正常）"
                self.log(note)

        self._cancel_bg()
        W, H = self.preview_size()
        self._pv_size = (W, H)
        self._pv_ctx = R.Ctx(W, H, self.info["fps"], R.resolve_font(self.font_path()))
        # 预览期间参数不变时，字幕解析和字体替换只做一次。
        self._prepare_playback(W)
        self._pv_ptr = bisect.bisect_right(self._pv_starts, from_t)
        fps = self.info["fps"]
        self._pv_bytes = W * H * 3

        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error",
               "-ss", f"{from_t:.9f}", "-i", v,
               "-map", "0:V:0", "-an", "-sn", "-dn",
               "-vf", f"fps={_fps_ratio(fps)},scale={W}:{H}:flags=fast_bilinear,setsar=1",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        self._pv_proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW)
        self._pv_q = queue.Queue(maxsize=8)
        threading.Thread(target=self._pv_read_loop,
                         args=(self._pv_proc, self._pv_bytes,self._pv_q), daemon=True).start()
        self._pv_t0 = from_t
        self._pv_idx = 0
        self._pv_paused_at = from_t
        self._pv_logged_err = False
        self._pv_playing = True
        self._sync_play_btn()

        # 没有音轨也能预览，只是静音、用系统时钟驱动画面
        self._pv_silent = self.muted
        if not self.muted and not self.open_audio():
            self._pv_silent = True
            self.log("[提示] 音频暂不可用，预览改用静音播放")
        if not self._pv_silent:
            ms = int(from_t * 1000)
            if (ms >= self.audio_len or
                    mci(f"seek {self._audio_alias} to {ms}") != 0 or
                    mci(f"play {self._audio_alias}") != 0):
                self._close_audio()
                self._pv_silent = True
            else:
                self.btn_play.configure(text="暂停")
        self.playing = True
        self._pv_clock_pos = from_t
        self._pv_clock_wall = time.monotonic()
        self._preview_tick()

    def _preview_position(self):
        """Use the audio clock while it advances; continue on its timebase
        after it ends, cannot seek, or stops responding."""
        now = time.monotonic()
        if self._pv_silent:
            return self._pv_clock_pos + now - self._pv_clock_wall
        mode = mci_query(f"status {self._audio_alias} mode")
        raw = mci_query(f"status {self._audio_alias} position")
        try:
            pos = int(raw)/1000.
        except (TypeError, ValueError):
            pos = None
        if pos is not None and self._pv_clock_pos < pos <= self.audio_len/1000.+.1:
            self._pv_clock_pos, self._pv_clock_wall = pos, now
        if (mode == "playing" and pos is not None and
                pos >= self._pv_t0-.002 and pos < self.audio_len/1000. and
                now-self._pv_clock_wall < .5):
            return self._pv_clock_pos
        # Animate from the last known media position, never from zero or
        # from the original wall-clock start if audio actually advanced.
        self._pv_clock_pos += now-self._pv_clock_wall
        self._pv_clock_wall = now
        self._pv_silent = True
        self._close_audio()
        return self._pv_clock_pos

    def preview_stop(self):
        if self._pv_job is not None:
            self.after_cancel(self._pv_job)
            self._pv_job=None
        self._pv_q = None
        # 先把播放位置记下来，供「继续」使用；画面保留不清空
        if self._pv_playing and self._pv_idx > 0:
            try:
                fps = self.info["fps"]
                self._pv_paused_at = self._pv_t0 + (self._pv_idx - 1) / fps
            except Exception:
                pass
        self._pv_playing = False
        self._loop_range=None
        if self._pv_proc is not None:
            self._box=None
            try:
                self._pv_proc.kill()
            except Exception:
                pass
            try:
                self._pv_proc.stdout.close()
            except Exception:
                pass
            self._pv_proc = None
        if self.audio_open:
            try:
                mci(f"stop {self._audio_alias}")
            except Exception:
                pass
        self.playing = False
        self._pv_silent = False
        try:
            self.btn_play.configure(text="▶ 播放")
        except Exception:
            pass
        self._sync_play_btn()
        if self._pv_paused_at is not None:
            self.play_txt.set(f"已暂停在 {fmt_mmss(self._pv_paused_at)}")
        else:
            self.play_txt.set("")

    def _pv_read_loop(self,proc,n,q):
        """读帧遇到背压时等待，避免丢帧后队列序号与音频时钟错位。"""
        while self._pv_q is q:
            try:
                data=proc.stdout.read(n)
            except (OSError,ValueError):
                data=None
            if not data or len(data)<n:
                data=None
            while self._pv_q is q:
                try:
                    q.put(data,timeout=.1)
                    break
                except queue.Full:
                    continue
            if data is None:
                return

    def _preview_tick(self):
        self._pv_job=None
        if not self._pv_playing:
            return
        proc = self._pv_proc
        if proc is None:
            self.preview_stop()
            return
        fps = self.info["fps"]
        W, H = self._pv_size

        # 按播放进度决定该显示第几帧，只从队列消费到那一帧，
        # 剩下的留给下次。不能一次性搬空，否则会一口气跑到结尾。
        pos = self._preview_position()
        if self._loop_range and pos>=self._loop_range[1] and self._pv_idx:
            self.preview_play(repeat=True)
            return
        if self._loop_range:
            pos=min(pos,self._loop_range[1]-1e-6)
        want = int(max(0.0, pos - self._pv_t0) * fps)

        data = None
        q = self._pv_q
        if q is not None:
            while self._pv_idx <= want:
                try:
                    item = q.get_nowait()
                except queue.Empty:
                    break
                if item is None:
                    if self._loop_range and self._pv_idx:
                        self.preview_play(repeat=True)
                    else:
                        self.preview_stop()
                    return
                data = item
                self._pv_idx += 1

        if data is None:
            self._pv_job=self.after(10, self._preview_tick)
            return

        t = self._pv_t0 + (self._pv_idx - 1) / fps
        try:
            arr = np.frombuffer(data, np.uint8).reshape(H, W, 3)
            bg = Image.fromarray(arr, "RGB").convert("RGBA")
            canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            # 字号按预览尺寸等比缩小，排版比例才和成片一致。
            # 每帧重新取参数，播放中改字号/风格能立刻看到。
            font = self._pv_segments[0].get("params", {}).get("font") if self._pv_segments else self.font_path()
            if not font:
                self.preview_stop()
                self.status.set("缺少字体文件 · "+self.font_label.get())
                return
            if font != self._pv_ctx.font_path:
                self._pv_ctx = R.Ctx(W,H,fps,font)
            # 只检查当前时间附近的句子，避免播放时每帧扫描整个字幕列表。
            end = bisect.bisect_right(self._pv_starts, t)
            begin = bisect.bisect_right(self._seg_ends,t,hi=end)
            for sg in self._pv_segments[begin:end]:
                if sg["t0"] <= t < sg["t0"] + sg["dur"]:
                    R.draw_segment(canvas, t, sg, self._pv_ctx)
            self.display_frame(bg,canvas)
        except Exception:
            # 静默吞掉的话，表现是"视频在播但一个字幕都没有"，跟之前那次事故一模一样
            if not self._pv_logged_err:
                self._pv_logged_err = True
                self.log("[预览错误] 字幕渲染失败，请看下面：\n" + traceback.format_exc(limit=4))

        dur = self.info["dur"] or 0
        self.play_txt.set(f"{fmt_mmss(t)} / {fmt_mmss(dur)}")
        self._tl_update(t)
        self._pv_job=self.after(10, self._preview_tick)

    def refresh_preview(self):
        if self._prev_job:
            self.after_cancel(self._prev_job)
            self._prev_job=None
        if self._pv_playing:
            return
        w,h=self.info["w"],self.info["h"]
        fps=max(1.,self.info["fps"])
        t=self._pv_paused_at
        font = self.font_path()
        if not font:
            self._cancel_bg()
            self.status.set("缺少字体文件 · "+self.font_label.get()+"    请补回或手动选择字体")
            self.display_frame(None,Image.new("RGBA",(w,h)))
            return
        key = (w,h,fps,R.resolve_font(font))
        state = (self.style.get(),self.params(),self.kana.get())
        if self._still_ctx_key != key:
            self._still_ctx = R.Ctx(*key)
            self._still_ctx_key = key
            self._still_source = None
        if self._still_source is not self.segs or self._still_state != state:
            # 临时 resolved 段落保持稳定引用；参数、字体或歌词变化时绝不复用旧字幕。
            self._still_source,self._still_state = self.segs,state
            self._still_prepared.clear()
            self._still_ctx._static_layers.clear()
            self._still_ctx._static_layer_bytes = 0
        if self.segs:
            self.cur_idx=max(0,min(len(self.segs)-1,self.cur_idx))
            seg=self.segs[self.cur_idx]
            if t is None:
                current=self._still_segment(self.cur_idx)
                p=current["params"]
                enter=p["enter_dur"] if current["style"] in ("D","M") else 1.25
                if current["style"]=="M" and p.get("motion")=="打字":
                    t=seg["t0"]+R.typing_times(seg["dur"],p)[0]
                else:
                    t=seg["t0"]+min(max(1.25,enter+.04),.84*seg["dur"])
                if self.cur_idx+1<len(self.segs):
                    t=min(t,self.segs[self.cur_idx+1]["t0"]-.01)
            style=seg.get("style") or self.style.get()
            desc="手写" if style=="D" else (self.collection.get() or "自定义") if style=="M" else "旧样式 "+style
            desc=style_bank.LIVE_CARDS.get(style,desc)
            if style=="D" and self.collection.get()=="月光 Live":
                desc="月光 Live"
            self.status.set(f"第 {self.cur_idx+1} / {len(self.segs)} 句    ·    {desc}    ·    {seg['dur']:.2f} 秒")
        t=max(0,t or 0)
        self._tl_update(t)
        if self.preview.winfo_width()<3:
            return
        try:
            ctx=self._still_ctx
            canvas=Image.new("RGBA",(w,h))
            selected = foreground = None
            end = bisect.bisect_right(self._seg_starts, t)
            begin = bisect.bisect_right(self._seg_ends,t,hi=end)
            for index in range(begin,end):
                s = self.segs[index]
                if s["t0"]<=t<s["t0"]+s["dur"]:
                    resolved=self._still_segment(index)
                    if resolved.get("missing"):
                        self.status.set(f"当前字体缺字 · {resolved['missing']}    请检查原文或整句字体")
                    elif resolved.get("readings"):
                        self.status.set("同字体转假名 · " + "、".join(resolved["readings"]))
                    if self.selected_lines=={s["_line"]}:
                        selected = Image.new("RGBA",(w,h))
                        R.draw_segment(selected,t,resolved,ctx)
                    elif selected is not None:
                        if foreground is None:
                            foreground = Image.new("RGBA",(w,h))
                        R.draw_segment(foreground,t,resolved,ctx)
                    else:
                        R.draw_segment(canvas,t,resolved,ctx)
            if self.checker:
                self._cancel_bg()
                bg = None
            else:
                bg = self._bg(t)
            self.display_frame(bg,canvas,selected,foreground)
        except Exception:
            self.status.set("预览出错，请在视图菜单查看日志")
            self.log("[预览出错]\n"+traceback.format_exc(limit=4))

    def _still_segment(self, index):
        seg = self._still_prepared.get(index)
        if seg is None:
            style,params,kana = self._still_state
            seg = prepare_segment(self.segs[index],style,params,kana=kana)
            self._still_prepared[index] = seg
        return seg

    def _cancel_bg(self):
        self._bg_request = None
        if self._bg_inflight is not None:
            self._bg_inflight[1].set()

    def _invalidate_still(self):
        self._cancel_bg()
        self._bg_cache.clear()
        self._bg_cache_bytes = 0
        self._bg_failed = None
        self._still_ctx = self._still_ctx_key = self._still_source = self._still_state = None
        self._still_prepared.clear()

    def _bg(self, t):
        """静帧缓存未命中时排队；同一时刻仅一个解码器，只保留最新定位请求。"""
        v = self.video.get()
        if not v or not os.path.exists(v):
            self._cancel_bg()
            return None
        key = (v,round(t * self.info["fps"], 3))
        if key in self._bg_cache:
            self._cancel_bg()
            self._bg_cache.move_to_end(key)
            return self._bg_cache[key]
        if key == self._bg_failed:
            self._cancel_bg()
            return None
        self._bg_failed = None
        self._bg_request = (key,t)
        if self._bg_inflight is not None:
            if self._bg_inflight[0] != key:
                self._bg_inflight[1].set()
        else:
            self._start_bg()
        return None

    def _start_bg(self):
        if self._bg_request is None or self._bg_inflight is not None:
            return
        key,t = self._bg_request
        token = threading.Event()
        self._bg_inflight = (key,token)
        q = self._q
        def work():
            img = None
            try:
                img = grab_frame(key[0],t,token)
            except Exception:
                pass
            # 后台只传结果，不能调用 Tk，也不能把旧片的图贴进新预览。
            q.put(("bg_frame",key,token,img))
        self._bg_worker = threading.Thread(target=work,daemon=False)
        self._bg_worker.start()

    def _accept_bg(self,key,token,img):
        if self._bg_inflight != (key,token):
            return
        self._bg_inflight = None
        if not token.is_set() and self._bg_request and self._bg_request[0] == key:
            self._bg_request = None
            if img is not None:
                size = img.width * img.height * len(img.getbands())
                while self._bg_cache and self._bg_cache_bytes + size > self._bg_cache_limit:
                    _,old = self._bg_cache.popitem(last=False)
                    self._bg_cache_bytes -= old.width * old.height * len(old.getbands())
                if size <= self._bg_cache_limit:
                    self._bg_cache[key] = img
                    self._bg_cache_bytes += size
            else:
                self._bg_failed = key
            if not self._pv_playing and not self.checker and not self._drag:
                self.refresh_preview()
        self._start_bg()

    def destroy(self):
        if self._pv_playing:
            self.preview_stop()
        self._discard_audio()
        # 测试和正常关窗都走这里，让临时解码器退出，不留下子进程。
        self._cancel_bg()
        worker = self._bg_worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=1.)
        super().destroy()

    # ---------------- 出片
    def export_bounds(self,region=False):
        if region:
            return self.range_bounds()
        return (0.,self.info["dur"] or (self.segs[-1]["t0"]+self.segs[-1]["dur"]+.5 if self.segs else 0.))

    def project_issues(self,region=False,*,sample_frames=False):
        self._reparse()
        bounds = self.export_bounds(region)
        if not bounds:
            return [(None,None,"时间范围","请先设置有效入点和出点")]
        lo,hi = bounds
        selected = [s for s in self.segs if not region or lo<s["t0"]+s["dur"] and s["t0"]<hi]
        visible = {s["_line"] for s in selected}
        issues = []
        for problem in self.lyric_errors:
            match = re.match(r"第 (\d+) 行",problem)
            line = int(match[1]) if match else None
            if not region or line is None or line in visible:
                issues.append((line,None,"歌词与参数",problem))
        params = self.params()
        context = None
        if sample_frames and self.font_path():
            w,h = self.info["w"],self.info["h"]
            context = R.Ctx(w,h,self.info["fps"],R.resolve_font(self.font_path()))
        for s in selected:
            line,t = s["_line"],s["t0"]
            end = t+s["dur"]
            if not region and (t<0 or end>hi+.001):
                issues.append((line,t,"时间范围","字幕全部在片外" if end<=0 or t>=hi else "字幕跨越素材边界"))
            resolved = prepare_segment(s,self.style.get(),params,kana=self.kana.get())
            p = resolved["params"]
            if resolved.get("missing"):
                issues.append((line,t,"字体缺字",resolved["missing"]))
            beats = p.get("beats",[])
            if beats and (beats[-1]>=s["dur"] or any(a>=b for a,b in zip([0]+beats,beats))):
                issues.append((line,t,"逐字拍点","拍点时间超出本句或顺序无效"))
            if p.get("motion")=="大字" and p.get("cut_mode")=="逐字打点":
                count = sum(not c.isspace() for c in resolved["text"])
                if len(beats)!=max(0,count-1):
                    issues.append((line,t,"逐字拍点",f"当前有 {len(beats)} 个拍点，应有 {max(0,count-1)} 个"))
            sample_start,sample_end = max(t,lo),min(end,hi)
            if context is not None and sample_end>sample_start:
                boxes = []
                for phase in (.25,.55,.82):
                    stamp = sample_start+(sample_end-sample_start)*phase
                    image = Image.new("RGBA",(context.w,context.h))
                    R.draw_segment(image,stamp,resolved,context)
                    box = image.getchannel("A").point(lambda v:255 if v>8 else 0).getbbox()
                    if box:
                        boxes.append((stamp,box))
                if not boxes:
                    issues.append((line,sample_start,"画面抽查","句内三个抽查帧均无字幕像素"))
                else:
                    for stamp,(x0,y0,x1,y1) in boxes:
                        if min(x0,y0,context.w-x1,context.h-y1)<context.margin:
                            issues.append((line,stamp,"画面抽查","字幕墨迹越过渲染安全边距"))
                            break
        active = []
        for s in selected:
            active = [a for a in active if a["t0"]+a["dur"]>max(lo,s["t0"])+.001]
            if any(self.live_cue(a) or self.live_cue(s) for a in active):
                issues.append((s["_line"],s["t0"],"Live 字幕重叠","与上句同时显示，建议修剪或移开"))
            active.append(s)
        return issues

    def locate_issue(self,line,time):
        if line is not None:
            self.select_cue(line,locate=False)
            if time is None:
                cue = self.preview_cue()
                time = cue["t0"] if cue else None
        if time is not None:
            self.seek(time,select=False)

    def show_preflight(self,region=False,*,sample_frames=False):
        self.cue_panel.flush()
        self.config(cursor="watch")
        self.update_idletasks()
        try:
            issues = self.project_issues(region,sample_frames=sample_frames)
        finally:
            self.config(cursor="")
        if getattr(self,"preflight_win",None) is not None and self.preflight_win.winfo_exists():
            self.preflight_win.destroy()
        win = self.preflight_win = tk.Toplevel(self)
        win.title("出片检查 · "+("区间" if region else "整首"))
        win.transient(self)
        frame = ttk.Frame(win,padding=12)
        frame.pack(fill="both",expand=True)
        ttk.Label(frame,text=f"发现 {len(issues)} 个问题。选中条目可定位字幕。" if issues
                  else "歌词、时间、字体和拍点检查通过。").pack(anchor="w",pady=(0,8))
        if sample_frames:
            ttk.Label(frame,text="已抽查每句三个时刻的透明度和安全边距。").pack(anchor="w",pady=(0,6))
        else:
            ttk.Button(frame,text="抽查画面",command=lambda:self.show_preflight(region,sample_frames=True)
                       ).pack(anchor="w",pady=(0,6))
        table = ttk.Treeview(frame,columns=("kind","line","detail"),show="headings",height=9)
        for col,title,width in (("kind","问题",110),("line","原文行",65),("detail","详情",330)):
            table.heading(col,text=title)
            table.column(col,width=width)
        scroll = ttk.Scrollbar(frame,command=table.yview)
        table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        table.pack(fill="both",expand=True)
        for i,(line,time,kind,detail) in enumerate(issues):
            table.insert("","end",iid=str(i),values=(kind,line or "",detail))
        def locate(event):
            if table.selection():
                line,time,_,_ = issues[int(table.selection()[0])]
                self.locate_issue(line,time)
        table.bind("<<TreeviewSelect>>",locate)
        win.bind("<Escape>",lambda event:win.destroy())

    def validate_only(self):
        self._reparse()
        if not self.segs:
            messagebox.showwarning("没内容", "歌词里没有能用的句子")
            return
        msg = [f"共 {len(self.segs)} 句，首句 {self.segs[0]['t0']:.2f}s，"
               f"末句 {self.segs[-1]['t0']:.2f}s + {self.segs[-1]['dur']:.2f}s"]
        over, cut = check_overrun(self.segs, self.info["dur"])
        if over:
            msg.append(f"[超出] {len(over)} 句在视频结束之后，不会显示：")
            for s in over[:5]:
                msg.append(f"    {fmt_mmss(s['t0'])}  {s['text'][:16]}")
            if len(over) > 5:
                msg.append(f"    …还有 {len(over) - 5} 句")
        if cut:
            msg.append(f"[截断] {len(cut)} 句会在视频结尾被切断")
        msg.extend(self.lyric_errors[:6])
        gaps = []
        for a, b in zip(self.segs, self.segs[1:]):
            if b["t0"] - (a["t0"] + a["dur"]) > 0.05:
                gaps.append(f"  {a['text'][:12]} 之后空 {b['t0'] - (a['t0'] + a['dur']):.2f}s")
        if gaps:
            msg.append("有缝（会闪空帧）：\n" + "\n".join(gaps[:8]))
        bad = [s for s in self.segs if s["t0"] < 0 or s["dur"] <= 0]
        if bad:
            msg.append(f"{len(bad)} 句时间为负或时长为 0")
        messagebox.showinfo("歌词体检", "\n".join(msg))

    def _paths_for(self, out_dir, name, formats):
        """按要输出的格式，算出会落到磁盘上的所有路径。"""
        return list(_export_paths(out_dir, name, formats).values())

    def _resolve_name(self, out_dir, name, formats, video=None):
        """目标已存在同名文件时，让用户选覆盖还是改名。返回最终名字，取消返回 None。"""
        paths = _export_paths(out_dir, name, formats)
        self._output_snapshot = _export_snapshot(paths)
        _check_source_collision(video, paths, self._output_snapshot)
        clash = [path for key, path in paths.items() if self._output_snapshot[key][0] is not None]
        if not clash:
            return name

        head = "\n".join("    " + os.path.basename(p) for p in clash[:6])
        if len(clash) > 6:
            head += f"\n    …还有 {len(clash) - 6} 个"
        ans = messagebox.askyesnocancel(
            "已经有同名文件",
            f"这个目录里已经有这些文件了：\n\n{head}\n\n"
            "「是」覆盖它们\n"
            "「否」自动改个名（加 _2、_3），旧的不动\n"
            "「取消」先不出片")
        if ans is None:
            return None
        if ans:
            self.log(f"[提示] 将覆盖 {len(clash)} 个同名文件")
            return name

        n = 2
        while True:
            cand = f"{name}_{n}"
            paths = _export_paths(out_dir, cand, formats)
            snapshot = _export_snapshot(paths)
            if all(stamp is None for stamp, _ in snapshot.values()):
                _check_source_collision(video, paths, snapshot)
                self._output_snapshot = snapshot
                self.log(f"[提示] 改名输出：{cand}")
                return cand
            n += 1
            if n > 999:
                messagebox.showerror("改不出名字", "同名文件太多了，手动换个文件名吧")
                return None

    def start(self):
        self.cue_panel.flush()
        if self.beat_mode:
            self.beat_end()
        if self._running:
            return
        if self._pv_playing:
            self.preview_stop()
        v = self.video.get()
        if not v or not os.path.exists(v):
            messagebox.showwarning("还没选视频", "先选一个视频文件")
            return
        self._reparse()
        use_region = self.export_region.get()
        interval = self.export_bounds(True) if use_region else None
        if use_region and not interval:
            messagebox.showwarning("区间无效", "请在时间尺上拖出有效的入点和出点")
            return
        if not self.segs and not interval:
            messagebox.showwarning("没歌词", "歌词里没有能用的句子")
            return
        if self.offset_error or self.param_errors:
            messagebox.showwarning("请检查参数", "整体偏移必须是秒数" if self.offset_error else "\n".join(self.param_errors[:8]))
            return
        if not self.font_path():
            messagebox.showwarning("缺少字体文件", "请补回工程指定的字体，或手动选择整句字体。")
            return
        params = self.params()
        if interval:
            start,end = interval
            selected = [s for s in self.segs if s["t0"]<end and s["t0"]+s["dur"]>start]
        else:
            start,end = self.export_bounds()
            selected = self.segs
        issues = []
        for seg in selected:
            line = prepare_segment(seg,self.style.get(),params,kana=self.kana.get())
            if line.get("missing"):
                issues.append(f"第 {seg.get('_line','?')} 行 · {line['missing']}")
        if issues:
            msg = "\n".join(issues[:8]) + f"\n共 {len(issues)} 句仍有缺字，可能出现空白或方框。\n保留当前字体继续导出？"
            if not messagebox.askyesno("请检查缺字",msg,default="no"):
                return
        before = [s for s in selected if s["t0"] + s["dur"] <= 0]
        if before and not messagebox.askyesno("整体偏移",f"{len(before)} 句完全在片头之前，继续出片？"):
            return
        out = self.out_dir.get().strip()
        if not out:
            out = os.path.join(os.path.dirname(v), "subs_out")
            self.out_dir.set(out)
        name = (self.name.get() or "subs").strip()
        if not name or re.search(r'[\\/:*?"<>|]',name) or name in (".",".."):
            messagebox.showwarning("文件名无效", "请填不含路径的文件名")
            return
        # Windows 全路径上限 260 字符，名字太长会导致 ffmpeg 写不进去
        if len(name) > 60:
            name = name[:60]
            self.name.set(name)
            self.log(f"[提示] 文件名太长，已截断为前 60 个字：{name}")
        if interval:
            fps = self.info["fps"]
            name = f"{name[:32]}_f{round(start*fps)}-{round(end*fps)}"

        formats = []
        if self.fmt_prores.get():
            formats.append("prores")
        if self.fmt_webm.get():
            formats.append("webm")
        if self.fmt_png.get():
            formats.append("png")
        if self.fmt_preview.get():
            formats.append("preview")
        if self.fmt_burned.get():
            formats.append("burned_mov")
        if not formats:
            messagebox.showwarning("没选格式", "至少要勾一种输出格式")
            return

        # 时间轴超出视频：超出部分不会出现在成片里，必须报警，不能默默吞掉。
        # 只对「整句在片外」报警：「句子起点在片内、时长延伸到片尾之外」
        # 是正常现象，观众看到的就是字幕在视频结束时消失，不用打扰用户。
        vdur = self.info["dur"]
        over, cut = check_overrun(selected, vdur)
        if over:
            msg = [f"{len(over)} 句的开始时间在视频结束之后，"
                   f"不会出现在成片里（视频只有 {fmt_mmss(vdur)}）："]
            for s in over[:6]:
                msg.append(f"    {fmt_mmss(s['t0'])}  {s['text'][:18]}")
            if len(over) > 6:
                msg.append(f"    …还有 {len(over) - 6} 句")
            msg.append("")
            msg.append("成片时长会是视频的长度，超出部分直接没有。")
            msg.append("一般说明时间轴写错了（点拍点晚了、多了句子），建议先改。")
            msg.append("")
            msg.append("还是继续出片？")
            self.log(f"[警告] {len(over)} 句的开始时间超出视频")
            if not messagebox.askyesno("时间轴超出视频", "\n".join(msg)):
                return
        if cut:
            self.log(f"[提示] {len(cut)} 句会显示到片尾之外，结尾那一小段会被切掉（正常，不用管）")

        # 同名文件必须先问清楚，不能拿 -y 静默盖掉上一次的成果
        try:
            name = self._resolve_name(out, name, formats, video=v)
        except (OSError, RuntimeError) as exc:
            messagebox.showerror("无法安全导出", str(exc))
            return
        if name is None:
            return

        opts = {
            "video": v, "segs": selected,
            "w": self.info["w"], "h": self.info["h"], "fps": self.info["fps"],
            "start": start, "end": end,
            "style": self.style.get(), "params": self.params(),
            "out_dir": out, "name": name,
            "font": self.font_path(), "kana": bool(self.kana.get()), "crf": 18,
            "formats": formats,
            "output_snapshot": self._output_snapshot,
        }

        self._running = True
        self.update_export_scope()
        self._cancel = False
        self.btn_go.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.pbar.configure(value=0)
        n = int(round((end - start) * self.info["fps"]))
        self.log(f"开始：{self.info['w']}×{self.info['h']} {self.info['fps']:g}fps "
                 f"共 {n} 帧（{fmt_mmss(start)} – {fmt_mmss(end)}），{len(selected)} 句")

        def work():
            try:
                res = render_job(
                    opts,
                    on_log=lambda s: self._q.put(("log", s)),
                    on_progress=lambda d, t: self._q.put(("prog", d, t)),
                    should_cancel=lambda: self._cancel,
                )
                self._q.put(("done", res))
            except Exception:
                self._q.put(("err", traceback.format_exc()))

        self._worker = threading.Thread(target=work, daemon=True)
        self._worker.start()

    def stop(self):
        self._cancel = True
        self.status.set("正在取消…")

    def open_out(self):
        # 优先打开上一次真正出片的位置。out_dir 输入框可能已经被改成别处，
        # 按它打开会出现「打开是空的」这种误会。
        d = getattr(self, "last_out", None) or self.out_dir.get()
        if d and os.path.isdir(d):
            try:
                os.startfile(d)
            except Exception as e:
                messagebox.showerror("打不开", str(d) + chr(10) + chr(10) + str(e))
        else:
            messagebox.showinfo("还没生成", "还没有出过片，或者那个目录已经不在了")

    def log(self, s):
        self.logbox.configure(state="normal")
        self.logbox.insert("end", s.rstrip() + "\n")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    def _pump(self):
        try:
            while True:
                item = self._q.get_nowait()
                kind = item[0]
                if kind == "bg_frame":
                    self._accept_bg(*item[1:])
                elif kind == "wave":
                    if item[1] is self.wave_cancel:
                        self.wave=item[2]
                        self.wave_msg="无可用音轨"
                        self._tl_redraw()
                elif kind == "log":
                    self.log(item[1])
                elif kind == "prog":
                    d, t = item[1], item[2]
                    self.pbar.configure(value=d * 100.0 / t)
                    self.pbar_txt.configure(text=f"{d}/{t} 帧  {d * 100 // t}%")
                    self.status.set(f"渲染中 {d * 100 // t}%")
                elif kind == "done":
                    self._finish(item[1])
                elif kind == "err":
                    self._running = False
                    self.update_export_scope()
                    self.btn_go.configure(state="normal")
                    self.btn_stop.configure(state="disabled")
                    self.status.set("出错")
                    self.log(item[1])
                    messagebox.showerror("出片失败", item[1].strip().splitlines()[-1][:300])
        except queue.Empty:
            pass
        self.after(80, self._pump)

    def _finish(self, res):
        self._running = False
        self.update_export_scope()
        self.btn_go.configure(state="normal")
        self.btn_stop.configure(state="disabled")
        if not res:
            self.pbar.configure(value=0)
            self.pbar_txt.configure(text="")
            self.status.set("已取消")
            return
        self.pbar.configure(value=100)
        self.pbar_txt.configure(text="100%")
        self.status.set("完成")
        labels = {"prores": "ProRes 4444 真 alpha", "webm": "VP9 透明，利剪映",
                  "png": "PNG 序列目录", "preview": "烧好字幕的成片 H.264",
                  "burned": "烧好字幕的成片 ProRes 422"}
        for k, path in res.items():
            self.log(f"{labels.get(k, k)} → {path}")

        # 出片报成功但文件不在磁盘上，必须当场戳穿，不能让人白等一场
        missing = [p for p in res.values() if not os.path.exists(p)]
        if missing:
            messagebox.showerror(
                "文件没写出来",
                "出片报告成功，但这些文件在磁盘上找不到：\n\n"
                + "\n".join(missing)
                + "\n\n可能是杀毒软件拦了，或者磁盘满了。")
            self.log("[错误] 输出文件不存在：" + " | ".join(missing))
            return

        self.last_out = os.path.dirname(next(iter(res.values())))
        lines = "\n".join(f"{os.path.basename(p)}\n    {p}" for p in res.values())
        # 只出 PNG 序列时，落地的是一堆帧目录，直接进目录里看才有意义
        dirs_only = all(os.path.isdir(p) for p in res.values())
        target = next(iter(res.values())) if dirs_only else self.last_out
        if messagebox.askyesno("出片完成", f"出来了：\n\n{lines}\n\n要打开所在文件夹吗？"):
            try:
                os.startfile(target)
            except Exception as e:
                self.log(f"打开目录失败：{e}")


# --------------------------------------------------------------- 自检
_test_dir = None


def test_video():
    """独立于本机素材库，移动到另一台电脑后也能完成验收。"""
    global _test_dir
    if _test_dir is None:
        _test_dir = tempfile.TemporaryDirectory()
    path = os.path.join(_test_dir.name,"source.mp4")
    if not os.path.isfile(path):
        subprocess.run([find_tool("ffmpeg"), "-loglevel","error","-f","lavfi","-i",
                        "color=c=0x17171b:s=852x480:r=25:d=3","-c:v","libx264",path],
                       check=True, creationflags=CREATE_NO_WINDOW)
    return path


def selftest():
    """不弹界面，跑一遍完整管线，验证渲染和编码都通。"""
    video = test_video()
    info = probe_video(video)
    print("probe:", info)
    segs, errs = parse_lyrics("[00:00.30] テスト一行目\n[00:01.20] テスト二行目 @D")
    print("parse:", len(segs), "句", errs)
    out = _test_dir.name
    opts = {
        "video": video, "segs": segs,
        "w": info["w"], "h": info["h"], "fps": info["fps"],
        "start": 0.0, "end": min(3.0, info["dur"] or 3.0),
        "style": "A",
        "params": {"size": 120, "y": 0.82, "accent": (200, 16, 46), "rule": True,
                   "font": os.path.join(FONT_DIR, "ShokakiSarari.ttf")},
        "out_dir": out, "name": "selftest",
        "font": os.path.join(FONT_DIR, "ShokakiSarari.ttf"), "kana": True, "crf": 20,
        "formats": ["prores", "preview"],
    }
    res = render_job(opts, on_log=print,
                     on_progress=lambda d, t: print(f"\r  {d}/{t}", end="", flush=True))
    print()
    if not res:
        print("取消")
        return 1
    for k, v in res.items():
        print(k, v, os.path.getsize(v), "bytes")
    ffprobe = find_tool("ffprobe")
    if ffprobe and "prores" in res:
        r = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=codec_name,pix_fmt,width,height,nb_frames",
                            "-of", "csv=p=0", res["prores"]], capture_output=True,
                           text=True, errors="replace")
        print("layer probe:", r.stdout.strip())
    return 0


def smoke():
    """只建窗口（隐藏），检查界面能搭起来。顺带把主题状态打出来给 selftest 用。"""
    app = App(quiet=True)
    app.update_idletasks()
    app.update()
    try:
        st = ttk.Style(app)
        tname = st.theme_use()
        bg = st.lookup("TFrame", "background")
    except Exception:
        tname, bg = "?", "?"
    print("smoke ok: segs=", len(app.segs), "logbox=", bool(app.logbox),
          "fonts=", len(FONT_CHOICES))
    print("theme=", tname, "| palette=", app._P is not None, "| bg=", bg)
    app.destroy()
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if "--smoke" in sys.argv:
        sys.exit(smoke())
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    def _hook(t, v, tb):
        text = "".join(traceback.format_exception(t, v, tb))
        try:
            messagebox.showerror("字幕工具启动失败", text[-1500:])
        except Exception:
            pass

    sys.excepthook = _hook
    try:
        App().mainloop()
    except Exception:
        _hook(*sys.exc_info())
