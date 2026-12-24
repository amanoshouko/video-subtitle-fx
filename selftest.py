# -*- coding: utf-8 -*-
"""改完必跑的验收检查。

为什么有这个东西：之前几次改动都只跑了 --smoke（能建窗口就算过），结果
· Image.frombuffer 那次成片完全没字幕，但所有自检全绿
· 手写幅度、笔画粗细两个下拉，补丁字符串没匹配上，参数加了控件没建，界面上根本点不到
· 预览队列一次性搬空，直接播到 201 fps

所以这里的检查原则是：**不信代码，只信实际结果**。
每一条都要拿到可量化的证据（控件坐标、像素数量、文件字节数），
任何一条不过，退出码非零。

用法：python\\python.exe selftest.py
"""
import os
import subprocess
import sys
import tempfile
import time
import traceback

# Windows 传统控制台常使用 GBK，失败清单包含 Unicode 符号时不能让
# 汇总打印本身再次崩溃。尽量切换为 UTF-8，旧版运行时则保持原行为。
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        pass


import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts"))
import gui as G

FAILS = []
PASSES = []


def ok(name, detail=""):
    PASSES.append(name)
    print(f"  [OK] {name}" + (f"  ({detail})" if detail else ""))


def fail(name, detail=""):
    FAILS.append((name, detail))
    print(f"  [FAIL] {name}" + (f"  —— {detail}" if detail else ""))


def check(name, cond, detail=""):
    (ok if cond else fail)(name, detail)
    return cond


# ---------------------------------------------------------------- 1. 界面控件
def verify_widgets(app):
    print("\n[1/6] 界面控件是否真的建出来了")
    # 关键：不能 withdraw。隐藏的窗口不做布局，所有控件尺寸都是 1px，
    # 会让检查误报“控件没建出来”。挪到屏幕外显示。
    # GitHub Actions runner 屏幕只有 1024×768，Tk 默认把窗口最大尺寸限制在
    # 屏幕以内，窗口会被压成 1060×768（右侧数值框不映射、日志区只剩 1px）。
    # 显式放开 maxsize，保证 1240×980 在小屏 CI 上也成立。
    app.maxsize(max(1240, app.winfo_screenwidth()), max(980, app.winfo_screenheight()))
    app.geometry("1240x980+-4000+-4000")
    app.deiconify()
    app.update()
    app.update_idletasks()
    if os.name=="nt":
        import ctypes
        user32=ctypes.windll.user32
        hwnd=user32.GetParent(app.winfo_id())
        icons=[user32.SendMessageW(hwnd,0x7f,k,0) for k in (0,1)]
        check("任务栏和标题栏分别加载大小图标",all(icons) and icons[0]!=icons[1])
        with Image.open(G.ICO) as icon:
            check("桌面图标包含透明背景和常用缩放尺寸",
                  all((n,n) in icon.ico.sizes() and icon.ico.getimage((n,n)).getpixel((0,0))[3]==0
                      for n in (16,20,24,32,40,48,64,96,128,256)))
    for _ in range(10):
        app.update()
        time.sleep(0.06)

    got = {"combos": [], "buttons": [], "canvases": [], "texts": []}

    def walk(w):
        for c in w.winfo_children():
            cls = c.winfo_class()
            try:
                if cls == "TCombobox":
                    got["combos"].append(c)
                elif cls == "Button":
                    got["buttons"].append(c)
                elif cls == "Canvas":
                    got["canvases"].append(c)
                elif cls == "Text":
                    got["texts"].append(c)
            except Exception:
                pass
            walk(c)

    walk(app)
    win_right = app.winfo_rootx() + app.winfo_width()

    def find_combo(keyword):
        for c in got["combos"]:
            try:
                if keyword in str(c.cget("values")):
                    return c
            except Exception:
                pass
        return None

    for label, kw in (("字体下拉", "しょかき"), ("手写幅度下拉", "含蓄"), ("笔画粗细下拉", "很细")):
        c = find_combo(kw)
        if c is None:
            fail(label, "界面上找不到")
            continue
        inside = c.winfo_rootx() + c.winfo_width() <= win_right
        check(label, c.winfo_ismapped() and inside,
              f"位置({c.winfo_rootx()},{c.winfo_rooty()}) 右边缘{c.winfo_rootx() + c.winfo_width()}/{win_right}")

    # 纵向位置：必须有「滑块 + 数值框」两件套。
    # 曾经数值框被删掉只剩一个 110px 的短滑块，0.8 的范围挤在 110 像素里，
    # 拖 1 像素跳 0.007，用户想微调根本做不到 —— 而这种缺失不会让出片报错，
    # 只能靠界面检查兜住。
    y_entries = []

    def walk_y(w):
        for c in w.winfo_children():
            try:
                if str(c.cget("textvariable")) == str(app.pos_y):
                    y_entries.append(c)
            except Exception:
                pass
            walk_y(c)

    walk_y(app)
    check("纵向位置有数值输入框", len(y_entries) >= 1,
          f"找到 {len(y_entries)} 个绑定 pos_y 的控件（要 1 个 Entry）")
    if y_entries:
        e = y_entries[0]
        check("数值输入框可见", e.winfo_ismapped(), f"class={e.winfo_class()}")

    scale = getattr(app, "y_scale", None)
    check("纵向位置有滑块", scale is not None)
    if scale is not None:
        try:
            lo, hi = float(scale.cget("from")), float(scale.cget("to"))
        except Exception:
            lo, hi = 1.0, 0.0
        span = hi - lo
        check("滑块覆盖 0~1 全范围", lo <= 0.001 and hi >= 0.999,
              f"实际 {lo}~{hi}（整段画面高度都能调）")
        check("滑块量程够细", span >= 0.9, f"量程 {span:.2f}")

    # 联动：拖滑块写进数字框，填数字回写滑块
    if scale is not None and y_entries:
        app._y_slide(0.456)
        check("拖滑块同步数字框", abs(float(app.pos_y.get()) - 0.456) < 0.01,
              f"数字框={app.pos_y.get()}")
        app.pos_y.set("0.1875")
        app._y_typed()
        check("填数字同步滑块", abs(float(scale.get()) - 0.1875) < 0.01,
              f"滑块={scale.get()}")
        app.pos_y.set("9.9")
        app._y_typed()
        check("超范围被夹住", float(app.pos_y.get()) <= 1.0,
              f"填 9.9 得到 {app.pos_y.get()}")
        app.pos_y.set("0.83")
        app._y_typed()

    # 文字色 / 强调色按钮
    try:
        b = app.ink_btn
        check("文字色按钮", b.winfo_ismapped() and b.winfo_rootx() + b.winfo_width() <= win_right,
              f"底色 {b.cget('bg')}")
    except Exception as e:
        fail("文字色按钮", str(e))
    try:
        check("强调色按钮", app.color_btn.winfo_ismapped())
    except Exception as e:
        fail("强调色按钮", str(e))

    # 时间轴、日志、预览
    try:
        check("时间轴画布", app.timeline.winfo_ismapped() and app.timeline.winfo_width() > 100,
              f"{app.timeline.winfo_width()}px 宽")
    except Exception as e:
        fail("时间轴画布", str(e))
    try:
        check("日志区", app.logbox.winfo_ismapped() and app.logbox.winfo_height() > 40,
              f"{app.logbox.winfo_height()}px 高")
    except Exception as e:
        fail("日志区", str(e))
    try:
        check("预览区", app.preview.winfo_ismapped() and app.preview.winfo_width() > 200,
              f"{app.preview.winfo_width()}x{app.preview.winfo_height()}")
    except Exception as e:
        fail("预览区", str(e))

    # 分栏可拖动
    try:
        h0 = app.vpane.sashpos(0)
        app.vpane.sashpos(0, h0 - 40)
        app.update_idletasks()
        h1 = app.vpane.sashpos(0)
        app.vpane.sashpos(0, h0)
        check("上下分隔条可拖", abs(h1 - (h0 - 40)) <= 4, f"{h0} -> {h1}")
    except Exception as e:
        fail("上下分隔条可拖", str(e))


# ---------------------------------------------------------------- 2. 参数生效
def render_one(text, style, params, w=800, h=300, t=1.4, t0=0.3, dur=3.0):
    import render as R
    ctx = R.Ctx(w, h, 25, R.resolve_font(params.get("font")))
    c = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    R.draw_segment(c, t, {"t0": t0, "dur": dur, "text": text,
                          "style": style, "params": params}, ctx)
    return c


def ink_of(img, thr=40):
    return int((np.array(img.getchannel("A")) > thr).sum())


def mean_rgb(img, thr=200):
    a = np.array(img)
    m = a[:, :, 3] > thr
    if not m.any():
        return None
    px = a[m]
    return (px[:, 0].mean(), px[:, 1].mean(), px[:, 2].mean())


def render_with(params, text="音楽を辞めた", style="D", w=900, h=320):
    """用给定参数渲染一帧，返回图像。"""
    import render as R
    ctx = R.Ctx(w, h, 25, R.resolve_font(params.get("font")))
    c = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    R.draw_segment(c, 1.4, {"t0": 0.3, "dur": 3.0, "text": text,
                            "style": style, "params": params}, ctx)
    return c


def verify_params(app):
    print("\n[2/6] GUI 控件 → params() → 画面，整条链路")
    font = os.path.join(G.FONT_DIR, "ShokakiSarari.ttf")
    app.style.set("D")
    for name, fn in G.FONT_CHOICES:
        if fn == "ShokakiSarari.ttf":
            app.font_label.set(name)
    app.size.set("60")
    app.pos_y.set("0.5")
    app.lyric.delete("1.0", "end")
    app.lyric.insert("1.0", "[00:00.30] テスト")
    app._reparse()

    # ---- 1. 粗细：控件变了，params 要跟着变，画面也要跟着变
    try:
        app.thickness.set("正常")
        p1 = app.params()
        app.thickness.set("很粗")
        p2 = app.params()
        check("粗细控件 -> params",
              (p1.get("bold"), p1.get("weight")) != (p2.get("bold"), p2.get("weight")),
              f"正常 bold={p1.get('bold')} / 很粗 bold={p2.get('bold')}")
        n1, n2 = ink_of(render_with(p1)), ink_of(render_with(p2))
        check("粗细 -> 画面变粗", n2 > n1 * 1.25, f"{n1} -> {n2} 像素")
    except Exception:
        fail("粗细链路", traceback.format_exc(limit=2))

    # ---- 2. 手写幅度：控件变了，scale_range 要跟着变，整行包围盒也要变
    try:
        app.thickness.set("正常")
        app.hand_style.set("含蓄")
        p3 = app.params()
        app.hand_style.set("张扬")
        p4 = app.params()
        check("手写幅度控件 -> params",
              p3.get("scale_range") != p4.get("scale_range"),
              f"含蓄 {p3.get('scale_range')} / 张扬 {p4.get('scale_range')}")
        # 逐像素比对，不看整行宽度：宽度受随机布局影响，判定会变成掷骰子
        a1 = np.array(render_with(dict(p3, write_on=False),
                                  text="ずっと君を探してた", w=1200, h=400).getchannel("A"))
        a2 = np.array(render_with(dict(p4, write_on=False),
                                  text="ずっと君を探してた", w=1200, h=400).getchannel("A"))
        diff = float((np.abs(a1.astype(int) - a2.astype(int)) > 40).mean())
        ink1, ink2 = int((a1 > 16).sum()), int((a2 > 16).sum())
        check("手写幅度 -> 画面有差异", diff > 0.005,
              f"差异像素 {diff*100:.2f}% · 墨迹 {ink1} / {ink2}")
    except Exception:
        fail("手写幅度链路", traceback.format_exc(limit=2))

    # ---- 3. 文字颜色：控件改了 color，画面像素要是那个颜色
    try:
        app.ink = (255, 90, 40)
        p5 = app.params()
        check("文字色控件 -> params", tuple(p5.get("color") or ()) == (255, 90, 40),
              f"params 里是 {p5.get('color')}")
        rgb = mean_rgb(render_with(p5))
        check("文字色 -> 画面变暖", rgb and rgb[0] > rgb[2] + 60, f"平均 RGB {rgb}")
    except Exception:
        fail("文字色链路", traceback.format_exc(limit=2))
    finally:
        app.ink = (255, 255, 255)

    # ---- 4. 四种风格都能画（用 GUI 的真实参数）
    for st in "ABCD":
        try:
            app.style.set(st)
            c = render_with(app.params(), text="テスト")
            check(f"风格 {st} 渲染", ink_of(c) > 50, f"{ink_of(c)} 像素")
        except Exception:
            fail(f"风格 {st} 渲染", traceback.format_exc(limit=2))

    # ---- 5. 空白文本任何风格都不崩
    for txt in ("", " ", "\n", "  \n "):
        bad = []
        for st in "ABCD":
            try:
                render_with(app.params(), text=txt, style=st)
            except Exception:
                bad.append(st)
        check(f"空白文本 {txt!r}", not bad, "崩的: " + ",".join(bad) if bad else "")

    # ---- 6. 句尾淡出
    try:
        import render as R
        ctx = R.Ctx(600, 300, 25, font)
        seg = {"t0": 0.0, "dur": 4.0, "text": "テスト", "style": "D",
               "params": {"size": 60, "y": 0.5, "font": font, "exit_dur": 0.5, "write_on": False}}
        c1 = Image.new("RGBA", (600, 300), (0, 0, 0, 0))
        R.draw_segment(c1, 2.0, seg, ctx)
        c2 = Image.new("RGBA", (600, 300), (0, 0, 0, 0))
        R.draw_segment(c2, 3.95, seg, ctx)
        check("句尾淡出生效", ink_of(c1) > 0 and ink_of(c2, 100) == 0,
              f"2.0s {ink_of(c1)} 像素 / 3.95s {ink_of(c2, 100)} 像素")
    except Exception:
        fail("句尾淡出生效", traceback.format_exc(limit=2))


# ---------------------------------------------------------------- 3. 歌词解析
def verify_parse():
    print("\n[3/6] 歌词解析")
    cases = [
        ("标准格式", "[00:12.40] だから僕は音楽を辞めた\n[00:20.00] 君の名前", 2),
        ("纯秒数", "12.4 テスト", 1),
        ("带风格", "[00:01.00] テスト @C", 1),
        ("注释和空行", "# 注释\n\n[00:01.00] 甲\n\n# 再注释", 1),
        ("空歌词", "", 0),
        ("全没时间", "甲\n乙", 0),
    ]
    for name, txt, expect in cases:
        segs, errs = G.parse_lyrics(txt)
        check(f"解析·{name}", len(segs) == expect, f"得到 {len(segs)} 句，期望 {expect}")

    # 12時の鐘 不能被当成 12 秒
    segs, _ = G.parse_lyrics("12時の鐘が鳴る")
    check("解析·数字开头歌词不误判", len(segs) == 0, f"得到 {len(segs)} 句")


# ---------------------------------------------------------------- 4. 越界检测
def verify_overrun():
    print("\n[4/6] 时间轴越界检测")
    segs = [{"t0": 1.0, "dur": 2.0, "text": "a"}, {"t0": 30.0, "dur": 2.0, "text": "b"}]
    over, cut = G.check_overrun(segs, 25.24)
    check("整句在片外 -> over", len(over) == 1 and len(cut) == 0, f"over={len(over)} cut={len(cut)}")

    segs2 = [{"t0": 24.0, "dur": 2.8, "text": "b"}]
    over2, cut2 = G.check_overrun(segs2, 25.24)
    check("起点在片内只是尾巴超 -> 只算 cut", len(over2) == 0 and len(cut2) == 1,
          f"over={len(over2)} cut={len(cut2)}")

    over3, cut3 = G.check_overrun(segs, 0)
    check("时长未知不误报", len(over3) == 0 and len(cut3) == 0)


# ---------------------------------------------------------------- 5. 出片管线
def verify_render(app):
    print("\n[5/6] 出片管线（真出文件，抽帧验证字幕确实在画面里）")
    V = None
    for cand in (r"D:\cherry\Data\Files\01a26a41-f0a8-72ba-874d-e0b0caa2aa91.mp4",
                 r"D:\cherry\Data\Files\bili_frames_src.mp4"):
        if os.path.exists(cand):
            V = cand
            break
    if not V:
        V = G.test_video()

    work = tempfile.TemporaryDirectory()
    out = work.name
    import render as R
    R._D_DONE.clear()
    R._D_BLANK.clear()
    segs, _ = G.parse_lyrics("[00:00.20] ずっと君を探してた")
    t0 = time.time()
    try:
        res = G.render_job({
            "video": V, "segs": segs, "w": 852, "h": 480, "fps": 25,
            "start": 0.0, "end": 1.5, "style": "D",
            "params": {"size": 60, "y": 0.6, "font": os.path.join(G.FONT_DIR, "ShokakiSarari.ttf"),
                       "write_on": True, "enter_dur": 0.7, "exit_dur": 0.3,
                       "color": (255, 230, 120)},
            "out_dir": out, "name": "v",
            "font": os.path.join(G.FONT_DIR, "ShokakiSarari.ttf"),
            "kana": False, "crf": 26, "formats": ["prores", "preview"],
        }, on_log=lambda s: None)
    except Exception:
        fail("出片不报错", traceback.format_exc(limit=3))
        return None

    check("出片不报错", True, f"{time.time() - t0:.1f}s")
    if not res:
        fail("出片产物", "返回空")
        return None
    for k, p in res.items():
        check(f"产物 {k} 存在", os.path.exists(p) and os.path.getsize(p) > 1000,
              f"{os.path.getsize(p) if os.path.exists(p) else 0} 字节")

    # 关键：抽一帧看字幕真的画在画面里了
    ff = G.find_tool("ffmpeg")
    png = os.path.join(out, "verify_frame.png")
    try:
        subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y",
                        "-ss", "1.0", "-i", res["preview"], "-frames:v", "1", png],
                       check=True, capture_output=True)
        a = np.array(Image.open(png).convert("RGB"))
        # 字幕是暖黄色，找偏黄的亮像素
        warm = ((a[:, :, 0] > 150) & (a[:, :, 2] < 140) & (a[:, :, 0].astype(int) - a[:, :, 2] > 40)).sum()
        check("成片里真的有字幕（关键！）", warm > 50, f"暖色像素 {int(warm)} 个")
        os.remove(png)
    except Exception:
        fail("成片里真的有字幕（关键！）", traceback.format_exc(limit=2))

    work.cleanup()
    return res



def verify_export_safety():
    from pathlib import Path
    from unittest.mock import Mock, patch

    print("\n[回归] 导出覆盖与取消：旧文件不受失败影响")
    with tempfile.TemporaryDirectory(dir=G.SKILL) as folder:
        root = Path(folder)
        opts = dict(video="", segs=[], w=160, h=90, fps=5, start=0, end=.6,
                    style="D", params={}, out_dir=folder, name="safety",
                    formats=["png"])
        png = root / "safety_png"
        png.mkdir()
        for i in (1, 2, 3, 4, 5, 10000):
            (png / f"sub_{i:04d}.png").write_bytes(b"old frame")
        (png / "notes.txt").write_bytes(b"keep notes")
        (png / "sub_art.png").write_bytes(b"keep art")
        (png / "custom").mkdir()
        (png / "custom" / "sub_0001.png").write_bytes(b"keep nested")

        def snapshot():
            return {str(p.relative_to(root)): p.read_bytes()
                    for p in root.rglob("*") if p.is_file()}

        result = G.render_job(opts)
        with Image.open(png / "sub_0003.png") as im:
            transparent = im.mode == "RGBA" and im.getchannel("A").getextrema() == (0, 0)
        check("短 PNG 覆盖删除旧帧但保留其它文件",
              result and set(p.name for p in png.iterdir()) ==
              {"sub_0001.png", "sub_0002.png", "sub_0003.png", "sub_art.png", "notes.txt", "custom"}
              and (png / "notes.txt").read_bytes() == b"keep notes"
              and (png / "sub_art.png").read_bytes() == b"keep art"
              and (png / "custom" / "sub_0001.png").read_bytes() == b"keep nested"
              and transparent and not list(root.glob(".subfx-*")))

        old = root / "safety_layer_4444.mov"
        old.write_bytes(b"old movie")
        (root / "safety_layer_vp9.webm").write_bytes(b"old webm")
        before = snapshot()
        canceled = False

        def request_cancel(done, total):
            nonlocal canceled
            canceled = done >= 1

        result = G.render_job(dict(opts, formats=["prores", "png"], end=1.6),
                              on_progress=request_cancel, should_cancel=lambda: canceled)
        check("中途取消保留原视频和 PNG 字节且清理暂存",
              result is None and snapshot() == before and not list(root.glob(".subfx-*")))

        first = Mock()
        first.poll.return_value = None
        stderr_files = []

        def start_encoder(*args, **kwargs):
            stderr_files.append(kwargs["stderr"])
            if len(stderr_files) == 1:
                return first
            raise OSError("simulated second encoder startup failure")

        startup_failed = False
        with patch.object(G.subprocess, "Popen", side_effect=start_encoder):
            try:
                G.render_job(dict(opts, formats=["prores", "webm", "png"]))
            except OSError:
                startup_failed = True
        check("第二编码器启动失败清理第一进程、日志和暂存",
              startup_failed and len(stderr_files) == 2 and first.kill.called
              and first.wait.called and first.stdin.close.called
              and all(f.closed for f in stderr_files)
              and snapshot() == before and not list(root.glob(".subfx-*")))

        moves = 0
        replace = os.replace

        def fail_third_move(src, dst):
            nonlocal moves
            moves += 1
            if moves == 3:
                raise OSError("simulated publish failure")
            return replace(src, dst)

        publish_failed = False
        with patch.object(G.os, "replace", side_effect=fail_third_move):
            try:
                G.render_job(opts)
            except OSError:
                publish_failed = True
        check("发布失败倒序恢复已经替换的编号帧",
              publish_failed and moves >= 5 and snapshot() == before
              and not list(root.glob(".subfx-*")))


def verify_cli_preview_offset():
    ffmpeg = G.find_tool("ffmpeg")
    with tempfile.TemporaryDirectory() as folder:
        video = os.path.join(folder, "source.mp4")
        # 素材从第 2 秒起变蓝，用背景颜色同时检查取片位置。
        subprocess.run([
            ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=black:s=160x90:r=25:d=4",
            "-vf", "drawbox=c=blue:t=fill:enable='gte(t,2)'", "-c:v", "libx264", video,
        ], check=True)
        overlay = Image.new("RGBA", (160, 90))
        overlay.paste((255, 255, 0, 255), (40, 25, 120, 65))
        for index in range(1, 26):
            overlay.save(os.path.join(folder, f"sub_{index:04d}.png"))

        subprocess.run([
            sys.executable, "-B", os.path.join(G.SKILL, "scripts", "build.py"),
            "--png", folder, "--video", video, "--offset", "2", "--out", folder,
        ], check=True, capture_output=True)
        preview = os.path.join(folder, "subs_preview.mp4")
        frame = subprocess.check_output([
            ffmpeg, "-v", "error", "-ss", "0.5", "-i", preview, "-frames:v", "1",
            "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
        ])
        if check("CLI 偏移预览在片段内有画面", len(frame) == 160 * 90 * 3):
            image = Image.frombytes("RGB", (160, 90), frame)
            bg = image.getpixel((10, 10))
            subtitle = image.getpixel((80, 45))
            check("CLI 偏移预览使用对应时间的背景且保留字幕",
                  bg[2] > 180 and subtitle[0] > 180 and subtitle[1] > 180,
                  f"背景 {bg} / 字幕 {subtitle}")


# ---------------------------------------------------------------- 6. 边界
def verify_edges(app):
    print("\n[6/6] 边界情况")
    msgs = []
    for n in ("showwarning", "showinfo", "showerror"):
        setattr(G.messagebox, n, lambda t, m, nm=n: msgs.append((nm, t)))
    G.messagebox.askyesno = lambda t, m: False
    G.messagebox.askyesnocancel = lambda t, m: False

    # 没选视频时点各个按钮
    app.video.set("")
    app.info = {"w": 1920, "h": 1080, "fps": 25.0, "dur": 0.0}
    for name, fn in (("只校验歌词", app.validate_only), ("打开输出目录", app.open_out),
                     ("重画预览", app.refresh_preview), ("播放预览", app.preview_play),
                     ("上句", lambda: app.step(-1)), ("下句", lambda: app.step(1))):
        try:
            fn()
            ok(f"无视频点「{name}」不崩")
        except Exception as e:
            fail(f"无视频点「{name}」不崩", f"{type(e).__name__}: {e}")

    # 日志框：DarkText 覆盖了 configure/cget，这块曾经整个坏掉而没人发现
    try:
        app.log("selftest 日志检查")
        txt = app.logbox.get("1.0", "end").strip()
        st = app.logbox.cget("state")
        check("日志可写可读（DarkText 转发）",
              "selftest 日志检查" in txt and st == "disabled", f"state={st}")
    except Exception:
        fail("日志可写可读（DarkText 转发）", traceback.format_exc(limit=2))

    # 歌词框的锁定/解锁（点拍器依赖它）
    try:
        app.lyric.configure(state="disabled")
        s1 = app.lyric.cget("state")
        app.lyric.configure(state="normal")
        s2 = app.lyric.cget("state")
        check("歌词框锁定/解锁", s1 == "disabled" and s2 == "normal", f"{s1} -> {s2}")
    except Exception:
        fail("歌词框锁定/解锁", traceback.format_exc(limit=2))

    # 极端参数
    app.video.set(G.test_video())
    if app.video.get():
        app.info = G.probe_video(app.video.get())
        app.lyric.delete("1.0", "end")
        app.lyric.insert("1.0", "[00:00.30] テスト")
        app._reparse()
        for size, y in (("1", "0"), ("9999", "1.5"), ("abc", "xyz"), ("", "")):
            app.size.set(size)
            app.pos_y.set(y)
            try:
                app.refresh_preview()
                ok(f"极端参数 size={size!r} y={y!r}")
            except Exception as e:
                fail(f"极端参数 size={size!r} y={y!r}", f"{type(e).__name__}: {e}")


def verify_brush(app):
    import stroke
    text = "だから僕は音楽を辞めた"
    app.video.set("")
    app.style_label.set("D 手写体")
    app.font_label.set(G.FONT_CHOICES[0][0])
    app.size.set("132")
    app._on_style_pick()
    font = app.font_path()
    check("切到 D 默认行书 96px", os.path.basename(font) == "ShokakiSarari.ttf" and app.size.get()=="96")
    app.pos_y.set(".5")
    app.hand_style.set("自然")
    app.enter_dur.set("1.2")
    app.ink = (255,255,255)
    for px in (96,40):
        app.size.set(str(px))
        for write in (True, False):
            app.write_on.set(write)
            totals = []
            for th in G.THICKNESS:
                app.thickness.set(th)
                frame = render_one(text,"D",app.params(),1920,320,t=2.)
                totals.append(int(np.asarray(frame.getchannel("A")).sum()/255))
            check(f"{px}px {'逐笔' if write else '整字'}五档墨量逐档分离",
                  all(y > x*1.08 for x,y in zip(totals,totals[1:])),str(totals))
    for size in (40,92):
        keep = True
        for ch in text:
            src = np.asarray(stroke._base(font,ch,size)[0])
            thin = stroke.progress_map(font,ch,size,250)[2]
            keep &= np.all(thin[src>=50] >= 50) and np.all(thin[src>0]>0)
        check(f"{size}px 最细档保留每个原笔画像素及 50 级连通域",keep)
    one = stroke.progress_map(font,"一",96)[2].sum(0)/255
    line = one[one>1]
    check("实际截面有起笔、行笔、顿笔、出锋",
          line[5:15].mean()>line[35:46].mean() and line[-16:-4].max()>line[35:46].mean()*1.3
          and line[-1]<line.max()*.6, f"峰值 {line.max():.1f}px")
    on = stroke.progress_map(font,"ら",96)[2]
    off = stroke.progress_map(font,"ら",96,join=False)[2]
    check("ら 两笔间有轻牵丝",np.count_nonzero((on>50)&(off<12))>=5)
    stages = [np.asarray(stroke.glyph_layer(font,"音",96,v)) for v in [0,.11,.46,.83,1]]
    check("真笔顺从上方起笔、逐帧只增不减",np.where(stages[1]>40)[0].mean()<stages[1].shape[0]*.45
          and all(np.all(x<=y) and x.sum()<y.sum() for x,y in zip(stages,stages[1:])))
    app.write_on.set(True)
    app.thickness.set("正常")
    app.size.set("96")
    params=app.params()
    a = render_one(text,"D",params,1920,320,t=2.)
    b = render_one(text,"D",params,1920,320,t=2.3)
    check("写完静止，无纸纹闪动",a.tobytes()==b.tobytes())
    app.ink=(45,190,232)
    b = render_one(text,"D",app.params(),1920,320,t=2.)
    check("切换颜色不复用旧墨色",mean_rgb(b)[0]<60 and mean_rgb(b)[2]>200)
    check("保留手写倾斜",a.tobytes()!=render_one(text,"D",dict(params,shear=0),1920,320,t=2.).tobytes())


def verify_cross_join(app):
    import render as R
    from unittest.mock import patch
    print("\n[新增] 跨字连笔")
    text = "だから僕は音楽を辞めた"
    app.cross_join.set(True)
    app.vertical.set(False)
    p = dict(app.params(),y=.5,enter_dur=3.1,exit_dur=0,glow=False)
    original = R._cross_plan
    plans = []
    def record(*args):
        result = original(*args)
        plans.append(result)
        return result

    def frame(line=text, t=3.6, w=1920, h=1080, **options):
        with patch.object(R,"_cross_plan",record):
            return render_one(line,"D",dict(p,**options),w,h,t=t,t0=0,dur=4)
    def alpha(image):
        return np.asarray(image.getchannel("A"))

    finished = frame()
    plan = plans[-1]
    check("十一字只择顺势的「から」",list(plan)==[1],str(list(plan)))
    if not plan:
        return
    curve,_,em = plan[1]
    middle = np.dot([.125,.375,.375,.125],curve)
    x,y = map(round,middle)
    def bridge(image):
        return int(alpha(image)[y-2:y+3,x-2:x+3].max())
    app.cross_join.set(False)
    no = frame(cross_join=app.params()["cross_join"])
    check("GUI 开关控制实际字间牵丝",bridge(no)==0 and 12<bridge(finished)<180)
    app.cross_join.set(True)
    zone = np.array(curve)
    x0,y0 = np.floor(zone.min(0)).astype(int)
    x1,y1 = np.ceil(zone.max(0)).astype(int)
    step=3.1/11.23
    stages=[frame(t=(1+q)*step) for q in (.96,1.08,1.19,1.28)]
    counts=[np.count_nonzero(alpha(im)[y0:y1,x0+4:x1-4]>8) for im in stages]
    check("前字写完后牵丝依次延伸",counts[0]==0 and all(a<b for a,b in zip(counts,counts[1:])),str(counts))
    check("整字淡入和逐笔最终墨迹一致",frame(write_on=False).tobytes()==finished.tobytes())
    original.cache_clear()
    R._D_DONE.clear()
    check("停笔稳定，缓存重建不改变曲线",frame(t=3.9).tobytes()==finished.tobytes())
    for ch in ("か ら","か、ら","か\nら","だか","音楽"):
        if frame(ch).tobytes()!=frame(ch,cross_join=False).tobytes():
            fail("停顿、浊音点和汉字之间不硬连",ch)
            break
    else:
        ok("停顿、浊音点和汉字之间不硬连")
    check("大字距强制提笔",frame(gap=.4).tobytes()==frame(gap=.4,cross_join=False).tobytes())
    frame("い"*10)
    check("重复字组不连续勾连",len(plans[-1])<=1)
    frame("いつかまた会えるかな")
    indices=sorted(plans[-1])
    check("连续书写有间隔",len(indices)>=2 and min(np.diff(indices))>=3,str(indices))
    frame(vertical=True)
    vert = plans[-1]
    check("竖排只向下相接，不跨列",bool(vert) and all(c[-1][1]>c[0][1] for c,_,_ in vert.values()))
    frame(w=480,h=270,size=24,_source_geometry=(1920,1080,96))
    check("低清预览复用全尺寸连笔位置",plan==plans[-1])
    frame(size=40)
    check("40px 仍保留短牵丝",list(plans[-1])==[1])
    legacy=app.snapshot()["params"]
    del legacy["cross_join"]
    from editor import STYLE_KEYS
    app.validate_settings(legacy,STYLE_KEYS)
    check("旧工程与旧预设保持原来的字距",legacy["cross_join"] is False)


def verify_editor(app):
    from pathlib import Path
    from unittest.mock import patch
    print("\n[新增] 工程、预设、排版、输出")
    _ff = G.find_tool("ffmpeg")
    check("本地 ffmpeg 与透明层默认值", bool(_ff)
          and (os.name != "nt" or _ff == os.path.join(G.SKILL, "ffmpeg.exe"))
          and app.fmt_prores.get() and not app.fmt_preview.get() and not app.fmt_burned.get())
    check("歌词框及窗口快捷键",all(app.bind(k) and app.lyric.text.bind(k)
          for k in ("<Control-z>","<Control-y>","<Control-s>","<Control-o>","<F1>","<F5>")))
    win=app.show_help()
    check("帮助面板有快捷键和示例",any("Ctrl+S" in str(w["text"]) for w in win.winfo_children()))
    win.destroy()
    app.font_popup()
    tree=app._menu.winfo_children()[0]
    check("下拉逐款显示真实缩略图",len(tree.get_children())==len(G.FONT_CHOICES)
          and len({str(tree.item(i,"image")) for i in tree.get_children()})==len(G.FONT_CHOICES))
    app._menu.destroy()
    app.style.set("A")
    app.size.set("77")
    app.vertical.set(True)
    app.lyric.replace("1.0","end-1c","1.2 音楽 @D\n3.8 た @B")
    app.lyric.mark_set("insert","1.0")
    app.read_line()
    for k,v in dict(x=".28",y=".41",size="54").items():
        app.line_fields[k].set(v)
    app.apply_line()
    first = app.segs[0]
    check("本行覆盖互不串行",first["text"]=="音楽" and first["style"]=="D"
          and first["params"]==dict(x=.28,y=.41,size=54) and not app.segs[1]["params"])
    app.undo()
    check("撤销歌词调整",not app.segs[0]["params"])
    app.redo()
    check("重做歌词调整",app.segs[0]==first)
    app.offset.set("-.6")
    app.finish_edit()
    check("整体提前保持相对时长",[s["t0"] for s in app.segs]==[.6,3.2] and app.segs[0]["dur"]==first["dur"])
    app.offset.set("+.4")
    app.commit_edit()
    app.redraw_editor()
    check("整体推迟不改歌词",[s["t0"] for s in app.segs]==[1.6,4.2] and app.snapshot()["lyrics"].startswith("1.2 "))
    app.undo()
    check("撤销参数",app.offset.get()=="-.6")
    app.redo()
    check("重做参数",app.offset.get()=="+.4")
    invalid,errors=G.parse_lyrics("1.5 雨 @y=oops @size=9999 @D")
    check("非法参数报告且不混入字幕",len(errors)==2 and invalid[0]["text"]=="雨")
    resolved=G.prepare_segment(first,app.style.get(),app.params(),.5)
    check("播放预览先覆盖再缩放",resolved["params"]["size"]==27 and resolved["params"]["x"]==.28
          and resolved["params"]["write_on"] and resolved["style"]=="D")
    for style in "ABCD":
        p=dict(app.params(),x=.27,y=.5,rule=False)
        im=render_one("だから",style,p,800,600,t=2.1)
        x,y,r,b=im.getbbox()
        check("竖排居左且字形竖向排列 · "+style,b-y>(r-x)*1.8 and 0<x<r<400 and 0<y<b<600)
    for style in "ABC":
        totals = []
        for th in G.THICKNESS:
            app.thickness.set(th)
            frame = render_one("音楽",style,dict(app.params(),rule=False),800,500,t=2.)
            totals.append(int(np.asarray(frame.getchannel("A")).sum()))
        check("静态字体五档 · "+style,all(x<y for x,y in zip(totals,totals[1:])),str(totals))
    app.thickness.set("正常")
    text = "だから僕は音楽を辞めた"
    p = dict(app.params(),size=96)
    preview = G.prepare_segment(dict(text=text),"D",p,.25,source=(1920,1080))["params"]
    _,large = G.R._columns(text,96,p,G.R.Ctx(1920,1080,25,app.font_path()),1.24)
    _,small = G.R._columns(text,24,preview,G.R.Ctx(480,270,25,app.font_path()),1.24)
    check("竖排预览与输出分列相同", np.allclose(large,np.asarray(small)*4))
    _,cells=G.R._columns("音楽\n辞めた",63,{},G.R.Ctx(800,500,25,app.font_path()))
    check("竖排右列优先、从上到下",cells[0][0]>cells[2][0] and cells[0][1]<cells[1][1])
    with tempfile.TemporaryDirectory(dir=G.SKILL) as folder:
        path=Path(folder)/"日文工程.json"
        app.preset_path=Path(folder)/"presets.json"
        app.preset_name.set("自然行书")
        app.save_preset()
        app.size.set("92")
        app.offset.set("-.2")
        app.vertical.set(False)
        app.apply_preset()
        check("预设落盘并套用，保留歌词和偏移",app.size.get()=="77" and app.vertical.get()
              and app.offset.get()=="-.2" and "自然行书" in app.read_presets() and app.segs[0]["text"]=="音楽")
        app.undo()
        check("预设整组一次撤销",app.size.get()=="92" and not app.vertical.get())
        app.redo()
        app.fmt_png.set(True)
        expected=app.project_data()
        with patch.object(G.filedialog,"asksaveasfilename",return_value=str(path)):
            app.save_project(True)
        app.name.set("二次保存")
        app.save_project()
        expected["output"]["name"]="二次保存"
        app.lyric.delete("1.0","end")
        app.ink=(1,2,3)
        app.size.set("56")
        app.fmt_png.set(False)
        with patch.object(G.filedialog,"askopenfilename",return_value=str(path)), \
             patch.object(G.messagebox,"askyesnocancel",return_value=False):
            app.open_project()
            check("JSON 工程无损重开",app.project_data()==expected and app.segs[0]["t0"]==1.)
            write_before=app.project_data()
            path.write_text('{"format":"subtitle-studio/1"}',"utf8")
            app.open_project()
            check("损坏工程不会破坏当前编辑",app.project_data()==write_before)
        result=G.render_job(dict(video="",segs=app.segs,w=800,h=600,fps=10,
            start=0,end=2.6,style=app.style.get(),params=app.params(),font=app.font_path(),
            out_dir=folder,name="竖排",formats=["png","prores"]))
        files=sorted(Path(result["png"]).glob("*.png"))
        with Image.open(files[0]) as empty, Image.open(files[-1]) as last:
            check("PNG 逐帧连续，偏移后的片头全透明",len(files)==26 and empty.getbbox() is None)
            x,y,r,b=last.getbbox()
            check("导出本行位置、字号、竖排",abs((x+r)/2-224)<25 and abs((y+b)/2-246)<30 and 80<b-y<148)
        frame=subprocess.run([G.find_tool("ffmpeg"),"-v","error","-ss","2.4","-i",result["prores"],
            "-frames:v","1","-pix_fmt","rgba","-f","rawvideo","-"],capture_output=True,check=True)
        alpha=np.frombuffer(frame.stdout,np.uint8).reshape(600,800,4)[:,:,3]
        check("ProRes 解码含透明区域和实际字幕",alpha.max()>180 and (alpha==0).mean()>.9)
    row=G.scan_lyric_lines("た @D @x=0.4 @size=64")[0]
    app.lyric.configure(state="disabled")
    app.set_line_time(1,1.56,row["text"],row["suffix"])
    app.lyric.configure(state="normal")
    segs,_=G.parse_lyrics(app.lyric.get("1.0","1.end"))
    check("点拍保留本行参数",segs[0]["params"]==dict(x=.4,size=64) and segs[0]["style"]=="D")


def verify_studio(app):
    print("\n[工作台] 逐句、拖动、波形与导出")
    from types import SimpleNamespace as Point
    import threading
    import wave
    from timeline import peaks
    app.preview_stop()
    app._pv_paused_at=None
    app.video.set("")
    app.stop_wave()
    app.info=dict(w=852,h=480,fps=25.,dur=8.)
    app.vertical.set(False)
    app.offset.set("-.1")
    app.pos_x.set(".5")
    app.pos_y.set(".5")
    app.size.set("44")
    app.enter_dur.set("0.4")
    app.lyrics_tab(1)
    text="# 注释\n1.1 青空の下 @D @size=42\n4.1 こころ @B\n无时间"
    app.lyric.replace("1.0","end-1c",text)
    app.lyric.mark_set("insert","2.0")
    app.commit_edit()
    app.redraw_editor()
    app.lyrics_tab(0)
    app.update()
    check("逐句排除注释并保留待点拍行",len(app.filtered)==3 and app.filtered[-1]["t0"] is None)
    check("逐句显示偏移后时间、原文不变",any(app.listing.itemcget(k,"text")=="00:01.00"
          for k in app.listing.find_all() if app.listing.type(k)=="text") and app.snapshot()["lyrics"]==text)
    app.search_toggle(True)
    app.filter.set("ここ")
    check("过滤保留原文行号",len(app.filtered)==1 and app.filtered[0]["line"]==3)
    app.search_toggle()
    app.settings_tab(1)
    app.settings_tab(0)
    app._toggle_beat()
    check("点拍面板切到原文",app.raw and bool(app.bf.winfo_manager()))
    app._toggle_beat()
    app.lyrics_tab(0)
    app.seek(2.5)
    app.step_frame(1)
    check("逐帧步进与播放头一致",abs(app.playhead-2.54)<.0001 and app._pv_paused_at==app.playhead)
    app.toggle_checker()
    check("透明网格不改参数和字幕",app.checker and app._tiles.getpixel((0,0))!=app._tiles.getpixel((12,0))
          and app._box and app.snapshot()["lyrics"]==text)
    app.toggle_checker()
    left,top,right,bottom=app._box
    w,h=app.display_size()
    x=(left+right+app.preview.winfo_width()-w)//2
    y=(top+bottom+app.preview.winfo_height()-h)//2
    app.drag_begin(Point(x=x,y=y))
    e=Point(x=x+21,y=y-12)
    app.drag_move(e)
    app.drag_end(e)
    params=app.segs[0]["params"]
    check("画面拖动单句位置并保留字号",abs(params.get("x",0)-.5-21/w)<.0001
          and abs(params.get("y",0)-.5+12/h)<.0001 and params["size"]==42 and not app.segs[1]["params"])
    app.undo()
    check("拖动整步撤销",app.snapshot()["lyrics"]==text)
    app.split_clip()
    check("播放头分割继承后缀",len(app.segs)==3 and app.segs[0]["text"]+app.segs[1]["text"]=="青空の下"
          and app.segs[1]["style"]=="D" and app.segs[1]["params"]==dict(size=42) and app.segs[1]["t0"]==2.54)
    app.undo()
    check("分割撤销保留注释和未定时行",app.snapshot()["lyrics"]==text)
    app.zoom_by(1)
    app.scroll_track("moveto",0)
    check("缩放时间轴后坐标可逆",app.span==8 and abs(app._tl_at(app._x(2.5))-2.5)<.001)
    app.trim_cue(0,"end",3.7)  # 平移验收有独立空档，避免命中下一句。
    app.seek(2.)
    y=(app.audio_y+app.rule_h)/2
    app._tl_press(Point(x=app._x(2.),y=y))
    app._tl_release(Point(x=app._x(2.3),y=y))
    check("拖动色块扣回整体偏移",app.segs[0]["t0"]==1.3 and app.rows[0]["t0"]==1.4
          and app.segs[1]["t0"]==4 and app.rows[0]["suffix"]==" @D @size=42")
    app.undo()
    with tempfile.TemporaryDirectory() as folder:
        path=os.path.join(folder,"pulse.wav")
        samples=np.zeros(16000,dtype="<i2")
        samples[8800:8880]=20000
        with wave.open(path,"wb") as f:
            f.setparams((1,2,8000,len(samples),"NONE",""))
            f.writeframes(samples.tobytes())
        app.wave=peaks(G.find_tool("ffmpeg"),path,G.CREATE_NO_WINDOW,threading.Event())
        check("本地解码 10ms 音频波形",len(app.wave)==200 and app.wave.argmax()==110)
        app.align_clip()
        check("本句自动对齐到邻近声音突增",app.segs[0]["t0"]==1.1 and app.segs[1]["t0"]==4.)
        app.undo()
        app.toggle_snap()
        app._tl_press(Point(x=app._x(2.),y=y))
        app._tl_release(Point(x=app._x(2.09),y=y))
        check("吸附音频起点",app.segs[0]["t0"]==1.1)
        app.toggle_snap()
        app.undo()
    app.stop_wave()
    app.add_line()
    check("新增行在原文定位",app.raw and app.lyric.get("insert linestart","insert").startswith("["))
    app.undo()
    app.lyrics_tab(0)
    app.toggle_focus()
    app.update_idletasks()
    expanded=app.preview.winfo_width()
    app.toggle_focus()
    app.update_idletasks()
    check("专注预览能还原三栏和时间轴",expanded>app.preview.winfo_width()
          and len(app.body.panes())==3 and len(app.vpane.panes())==2)
    check("导出独立窗口和快捷键",app.export_win.state()=="withdrawn" and app.btn_go.winfo_toplevel()==app.export_win
          and all(app.bind(k) for k in ("<Control-e>","<Control-f>","<F11>")))
    check("分钟换算正确进位",G.fmt_mmss(59.999)=="01:00.00")


def verify_pen_defaults(app):
    check("新工程直接使用 96px 行书",app.style.get()=="D" and app.size.get()=="96"
          and app.font_path().endswith("ShokakiSarari.ttf") and app.natural.get()
          and not app.params()["glow"] and not app.compat.winfo_manager()
          and all(not s["style"] for s in app.segs))
    check("三套笔迹卡片可见",list(app.pen_cards)==["日记","夏日","情绪"]
          and all(w.winfo_ismapped() and w.photo.width()==76 for w in app.pen_cards.values()))


def verify_pen_studio(app):
    import editor
    from unittest.mock import patch
    print("\n[手写工作台] 笔程、墨色、循环与旧工程")
    app.video.set("")
    app._pv_paused_at=None
    app._jump_to(2)
    app.style.set("B")
    app.commit_edit()
    initial=app.snapshot()
    styles=[]
    for name in G.PENS:
        app.pen_cards[name].invoke()
        styles.append(render_one("だから僕は音楽を辞めた","D",dict(app.params(),size=96,vertical=False),
                                 1920,420,t=2.6).tobytes())
    check("三套实际出帧不同且不动歌词、时间与字号",len(set(styles))==3 and
          app.snapshot()["lyrics"]==initial["lyrics"] and app.style.get()=="D"
          and all(app.snapshot()["params"][k]==initial["params"][k]
                  for k in ("size","offset","enter_dur","pos_x","pos_y","ink")))
    for _ in styles:
        app.undo()
    check("三次撤销笔迹后旧风格仍可用",app.snapshot()==initial and bool(app.compat.winfo_manager()))
    app.apply_pen("夏日")
    app.write_on.set(False)
    check("整字模式停用仅逐笔生效的入场控制",app.enter_input.instate(["disabled"]))
    app.write_on.set(True)
    p=dict(app.params(),size=96,y=.5,vertical=False,enter_dur=2.,exit_dur=0)
    def frame(txt="だから僕は音楽を辞めた",t=2.6,**params):
        return render_one(txt,"D",dict(p,**params),1600,360,t=t,t0=0,dur=3.2)
    times=G.R._pen_schedule("あ僕、音楽を辞めた",(),.2,.246)
    check("复杂汉字用时较长，标点后提笔",times[1][1]>times[0][1] and
          times[3][0]-sum(times[2][:2])>times[1][0]-sum(times[0][:2]))
    check("自然运笔不超整句时长且只有一个笔尖",
          abs(sum(times[-1][:2])-(8*.2+.246))<1e-7 and
          all(sum(a)<=b[0]+1e-7 for a,b in zip(times,times[1:])))
    check("自然运笔改变中途动作但不改变最终字形",
          frame(t=.94).tobytes()!=frame(t=.94,natural=False).tobytes()
          and frame().tobytes()==frame(natural=False).tobytes())
    dry=frame(dry=True)
    G.R._D_DONE.clear()
    G.R.stroke.dry_ink.cache_clear()
    check("干笔有墨色变化且缓存重建后保持稳定",dry.tobytes()!=frame().tobytes()
          and dry.tobytes()==frame(t=2.8,dry=True).tobytes())
    check("40px 干笔不损害细线",frame(size=40,weight=250,dry=True).tobytes()==frame(size=40,weight=250).tobytes())
    for mode in ("shadow","outline"):
        ink=frame(edge=mode)
        pixels=np.asarray(ink)
        check(mode+" 增加可见暗部并保留透明背景",np.count_nonzero(
              (pixels[:,:,3]>30)&(pixels[:,:,0]<90))>50 and not pixels[0,:,3].any()
              and not pixels[:,0,3].any() and ink_of(ink)>ink_of(frame()))
    check("笔迹和衬底同步淡出",ink_of(frame(t=3.19,edge="shadow",exit_dur=.5),20)==0)
    check("竖排字距和倾斜作用到字形",
          frame("音楽",vertical=True,gap=.22).tobytes()!=frame("音楽",vertical=True).tobytes()
          and frame(shear=-.2).tobytes()!=frame().tobytes())
    old=app.snapshot()["params"]
    for k in editor.OLD_PEN:
        del old[k]
    app.validate_settings(old,editor.STYLE_KEYS)
    check("旧工程保留匀速、柔光、无描边",not old["natural"] and old["texture"]=="柔光"
          and old["edge"]=="无" and old["spacing"]=="1.5")
    with tempfile.TemporaryDirectory(dir=G.SKILL) as folder:
        path=os.path.join(folder,"pen.json")
        app.edge.set("柔影")
        app.shade.set("#142535")
        app.opacity.set("81")
        app.spacing.set("5")
        app.apply_pen("情绪")
        expected=app.project_data()
        with patch.object(G.filedialog,"asksaveasfilename",return_value=path):
            app.save_project(True)
        app.apply_pen("日记")
        app.edge.set("无")
        with patch.object(G.filedialog,"askopenfilename",return_value=path),patch.object(G.messagebox,"askyesnocancel",return_value=False):
            app.open_project()
        check("手写效果完整保存重开",app.project_data()==expected and app.params()["shade"]==(20,37,53)
              and app.params()["opacity"]==.81 and app.params()["edge"]=="shadow" and app.params()["dry"])
    app.offset.set("-.1")
    app.lyric.replace("1.0","end-1c","0.3 かな\n0.9 音楽")
    app.lyric.mark_set("insert","1.0")
    app.redraw_editor()
    app.loop_btn.invoke()
    check("循环本句按实际偏移计算，止于下句起点",app.loop_bounds()==(.2,.8))
    app.video.set(G.test_video())
    app.info=G.probe_video(app.video.get())
    app.muted=True
    try:
        app.preview_play()
        until=time.monotonic()+4
        first=app._pv_proc
        while app._pv_proc is first and time.monotonic()<until:
            app.update()
            time.sleep(.025)
        check("静音实际循环后保持同一句",first is not None and app._pv_proc not in (None,first)
              and app._pv_playing and app.cur_idx==0 and app._pv_t0==.2)
        app.loop_btn.invoke()
        check("播放中可恢复连续播放",app._pv_playing and app._loop_range is None)
    finally:
        app.preview_stop()


def verify_gallery(app):
    import editor
    import gallery
    import style_bank
    from pathlib import Path
    from unittest.mock import patch
    print("\n[风格库] 组合排版、动画、质感与工程")
    app.video.set("")
    app._pv_paused_at=None
    app.info=dict(w=960,h=540,dur=10,fps=25)
    app.kana.set(True)
    app.lyric.replace("1.0","end-1c","0.1 薔薇が綺麗")
    app._reparse()
    app.font_popup()
    menu=app._menu
    tree=menu.winfo_children()[0]
    until=time.monotonic()+1.
    while not tree.set("1","coverage") and time.monotonic()<until:
        app.update()
        time.sleep(.005)
    check("字体菜单按本句区分齐全和需要假名",tree.set("0","coverage")=="本句齐全" and
          tree.set("1","coverage")=="需转假名")
    menu.destroy()
    app.offset.set(".2")
    app.lyric.replace("1.0","end-1c","0.1 青空の下、风吹过\n4.0 旧样式 @B @size=54")
    app.lyric.mark_set("insert","1.0")
    app.redraw_editor()
    app.commit_edit()
    old=app.project_data()
    win=app.show_gallery()
    app.update_idletasks()
    check("风格库十二张实际缩略图和快捷键",len(win.cards)==12 and app.bind("<Control-g>")
          and all(c.still.width()>150 for c,_,_ in win.cards.values()))
    win.play("氛围")
    check("悬停动画独立，不改工程",win.job is not None and app.project_data()==old)
    win.choose("电影")
    check("关闭图库清理动画",app.gallery is None and win.job is None)
    check("套用电影风格保留时间位置和逐句样式",app.style.get()=="M" and app.segs[1]["style"]=="B"
          and app.segs[1]["params"]=={"size":54} and app.project_data()["lyrics"]==old["lyrics"]
          and all(old["params"][k]==app.snapshot()["params"][k] for k in ("size","pos_x","pos_y","offset")))
    app.undo()
    check("套用整组一步撤销",app.project_data()==old)
    app.redo()
    check("重做恢复组合样式与控件状态",app.collection.get()=="电影"
          and not app.hand_controls.winfo_manager() and app.motion.get()=="淡入")
    gallery_frames=[]
    for name in style_bank.CARDS:
        seg=gallery.sample(app,name)
        frame=render_one(seg["text"],seg["style"],seg["params"],840,400,
                         t=seg["params"]["enter_dur"]+.1,t0=0,dur=seg["dur"])
        gallery_frames.append(frame)
    check("十类风格都有不同的透明出帧",len({x.tobytes() for x in gallery_frames})==10
          and all(ink_of(x)>100 and x.getpixel((0,0))[3]==0 for x in gallery_frames))
    app.apply_collection("盗作 Live · 主歌")
    verse=app.params()
    check("盗作主歌居中且无相邻句重叠",verse["motion"]=="打字" and verse["out_motion"]=="退格"
          and verse["x"]==verse["y"]==.5 and app.segs[0]["dur"]==3.9)
    def typed(t):
        return render_one("映画館\n光影","M",verse,960,540,t=t,t0=0,dur=4.)
    cursor,part,whole=typed(0),typed(.98),typed(2.3)
    x,y,r,b=cursor.getbbox()
    check("首帧只有竖线，逐字输出后换行左对齐",b-y>6*(r-x)>0 and part.getbbox()[2]>r+200
          and whole.getbbox()[3]>b+140 and abs(whole.crop((0,270,960,540)).getbbox()[0]-x)<25)
    check("退格逐字回到原位置，光标停顿时闪烁",part.tobytes()==typed(3.78).tobytes()
          and typed(3.98).tobytes()==cursor.tobytes() and ink_of(typed(2.9))<ink_of(whole))
    app.line_style.set("副歌")
    app.apply_line()
    single=G.prepare_segment(app.segs[0],"M",verse)
    check("本句可切到副歌，保留原文与其他行",single["params"]["motion"]=="大字"
          and single["text"]==app.segs[0]["text"]=="青空の下、风吹过" and app.segs[1]["style"]=="B")
    app.undo()
    app.undo()
    app.apply_collection("盗作 Live · 副歌")
    solo=app.params()
    def screen(t,txt="偽 \n感"):
        return render_one(txt,"M",solo,960,540,t=t,t0=0,dur=2.)
    x,y,r,b=screen(1).getbbox()
    check("副歌单字铺屏居中，空格和换行不占拍",b-y>540*.6 and abs(x+r-960)<4 and abs(y+b-540)<4
          and screen(.99).tobytes()==screen(0,"偽").tobytes()
          and screen(1).tobytes()==screen(0,"感").tobytes()!=screen(0,"偽").tobytes())
    lines,errs=G.parse_lyrics("0.0 歌 @主歌\n2.0 偽 @副歌\n2.2 感 @副歌 @x=.4")
    check("主副歌支持密集逐字打点和位置覆盖",not errs and [s["dur"] for s in lines[:2]]==[2.,.2]
          and G.prepare_segment(lines[0],"D",solo)["params"]["motion"]=="打字"
          and G.prepare_segment(lines[2],"D",verse,.25,source=(1920,1080))["params"]["x"]==.4)
    app.undo()
    app.apply_collection("月光 Live")
    live = dict(app.params(),size=96,x=.5,y=.5)
    def moon_frame(text, t=2.):
        return render_one(text,"D",live,1920,360,t=t,t0=0,dur=3.)
    phrase = "君の目を見た 何も言えず僕は歩いた"
    completed = moon_frame(phrase)
    left,top,right,bottom = completed.getbbox()
    check("月光保留原图长撇和整句跨度",live.get("moonlight") and
          1640 < right-left < 1670 and 200 < bottom-top < 225 and
          moon_frame("君").getbbox()[3]-moon_frame("君").getbbox()[1]>170)
    partial = moon_frame(phrase,.7)
    check("月光中途逐笔显现、停笔稳定",moon_frame(phrase,0).getbbox() is None
          and 0<ink_of(partial)<ink_of(completed)
          and np.all(np.asarray(partial.getchannel("A"))<=np.asarray(completed.getchannel("A")))
          and completed.tobytes()==moon_frame(phrase,2.3).tobytes())
    check("月光支持换词和独立补字",all(ink_of(moon_frame(ch))>50 for ch in "僕の音楽と夏風花"))
    app.undo()
    check("撤销月光恢复原有渲染",app.collection.get()=="电影" and "moonlight" not in app.params())
    app.layout_choice.set("竖排")
    app.motion.set("逐字")
    app.texture.set("颗粒")
    app.out_motion.set("墨散")
    app.keyword.set("青空")
    app.finish_edit()
    mix=app.params()
    check("宋体、竖排、逐字、颗粒、墨散自由组合",app.vertical.get() and mix["vertical"]
          and mix["motion"]=="逐字" and mix["grain"] and mix["out_motion"]=="墨散"
          and mix["font"].endswith("NotoSerifSC-VF.ttf"))
    def sample(t=1.4,text="青空の下",**patches):
        return render_one(text,"M",dict(mix,**patches),960,540,t=t,t0=0,dur=3.)
    x,y,r,b=sample().getbbox()
    check("竖排字形及关键词强调色",b-y>r-x and
          np.any(np.asarray(sample(keyword="",grain=False))!=np.asarray(sample(grain=False))))
    check("明确行尾覆盖仍走旧接口",G.prepare_segment(app.segs[1],"M",mix)["style"]=="B" and
          "angle" not in G.prepare_segment(app.segs[1],"M",mix)["params"])
    app.layout_choice.set("斜排")
    check("斜排能从竖排切回，倾角改变出帧",not app.vertical.get() and app.params()["layout"]=="斜排"
          and sample(vertical=False,layout="斜排",angle=18).tobytes()!=sample(vertical=False,layout="斜排",angle=-18).tobytes())
    check("自由排版和强制换行行距",sample(vertical=False,layout="自由").tobytes()!=sample(vertical=False).tobytes()
          and sample(vertical=False,text="青空\nの下",leading=1.1).getbbox()!=sample(vertical=False,text="青空\nの下",leading=1.8).getbbox())
    mid=[sample(.25,motion=m,vertical=False,grain=False).tobytes() for m in style_bank.MOTIONS]
    check("七种入场在中途均有独立表现",len(set(mid))==7)
    check("入场时长可调，动画完成字面一致",
          ink_of(sample(.24,motion="淡入",enter_dur=.35),180)>ink_of(sample(.24,motion="淡入",enter_dur=2.),180)
          and len({sample(motion=m,vertical=False).tobytes() for m in style_bank.MOTIONS})==1)
    check("退场可选淡出、墨散、切出和退格",len({sample(2.79,out_motion=m).tobytes() for m in style_bank.EXITS})==4)
    dust=sample(.38,motion="光尘")
    G.R.composition._particles.cache_clear()
    G.R.composition.grain.cache_clear()
    check("光尘和颗粒重复定位不闪烁",dust.tobytes()==sample(.38,motion="光尘").tobytes()
          and dust.tobytes()!=sample(.46,motion="光尘").tobytes())
    app.apply_collection("动态文字")
    import kana_fallback as kana
    probe="窗外的风吹过，夏の空。だから僕は音楽を辞めた。海风吹过，我们明天再见。"
    check("六款排印模板整句字形齐全",all(not kana.coverage(gallery.sample(app,n)["params"]["font"],probe)[1]
          for n in style_bank.CARDS if style_bank.patch(n,G)["style"]=="M"))
    font=str(Path(G.FONT_DIR)/"ShokakiSarari.ttf")
    raw=dict(text="薔薇が綺麗",params=dict(font=font))
    for code in ("D","M"):
        r=G.prepare_segment(raw,code,app.params(),kana=True)
        check(code+" 缺字同字体按词转假名，单句字体优先",r["text"]=="ばらがきれい" and r["params"]["font"]==font
              and not r["missing"] and r["readings"]==("薔薇→ばら","綺麗→きれい") and raw["text"]=="薔薇が綺麗")
    r=G.prepare_segment(raw,"M",app.params(),kana=False)
    check("关闭转换保留原文并提示缺字",r["text"]==raw["text"] and r["missing"] and not r["readings"])
    G.R._D_DONE.clear()
    with patch.object(G.R,"_type_mask",wraps=G.R._type_mask) as mask:
        render_one(raw["text"],"M",r["params"],840,400,t=2.,t0=0,dur=3.)
        check("原字体缺字也不拼接第二款字体",{call.args[1] for call in mask.call_args_list}=={font})
    check("特殊字符、换行不丢失，不重复前词",G._font_text("薔薇🌟\\n綺麗",font,True)==
          ("ばら🌟\\nきれい",("薔薇→ばら","綺麗→きれい"),"🌟"))
    app.kana.set(False)
    app.apply_collection("电影")
    check("切换风格尊重手动关闭的转假名设置",not app.kana.get())
    app.kana.set(True)
    app.apply_collection("夏日")
    app.out_motion.set("墨散")
    app.finish_edit()
    pen=app.params()
    check("手写加墨散仍保留逐笔书写",app.style.get()=="D" and pen["write_on"] and
          render_one("だから僕は","D",pen,t=3.).tobytes()!=render_one("だから僕は","D",dict(pen,out_motion="淡出"),t=3.).tobytes())
    legacy=app.snapshot()["params"]
    for k in style_bank.DEFAULTS:
        del legacy[k]
    app.validate_settings(legacy,editor.STYLE_KEYS)
    check("旧工程兼容原排版和笔迹参数",not legacy["multiline"] and legacy["arrangement"]=="横排"
          and legacy["motion"]=="书写" and legacy["out_motion"]=="淡出")
    app.apply_collection("电影")
    app.layout_choice.set("竖排")
    app.motion.set("逐字")
    app.out_motion.set("墨散")
    app.texture.set("颗粒")
    app.finish_edit()
    with tempfile.TemporaryDirectory(dir=G.SKILL) as folder:
        path=str(Path(folder)/"mixed.json")
        app.preset_path=Path(folder)/"mixed_presets.json"
        expected=app.project_data()
        with patch.object(G.filedialog,"asksaveasfilename",return_value=path):
            app.save_project(True)
        app.preset_name.set("组合测试")
        app.save_preset()
        app.apply_collection("日记")
        app.apply_preset()
        check("组合风格可另存为预设",expected==app.project_data())
        app.apply_collection("氛围")
        with patch.object(G.filedialog,"askopenfilename",return_value=path),patch.object(G.messagebox,"askyesnocancel",return_value=False):
            app.open_project()
        check("JSON 重开还原组合和关键词",expected==app.project_data() and app.keyword.get()=="青空"
              and app.layout_choice.get()=="竖排")
        seg=gallery.sample(app,"氛围")
        opts=dict(video="",segs=[seg],w=840,h=400,fps=10,start=0,end=1.6,style="M",
                  params=seg["params"],font=seg["params"]["font"],out_dir=folder,name="光尘",formats=["png","prores"])
        output=G.render_job(opts)
        with Image.open(Path(output["png"])/"sub_0007.png") as im:
            reference=render_one(seg["text"],"M",seg["params"],840,400,t=.6,t0=0,dur=seg["dur"])
            check("光尘预览与 PNG 导出逐像素一致",im.tobytes()==reference.tobytes())
        result=subprocess.check_output([G.find_tool("ffmpeg"),"-v","error","-ss","0.6",
            "-i",output["prores"],"-frames:v","1","-pix_fmt","rgba","-f","rawvideo","-"],creationflags=G.CREATE_NO_WINDOW)
        alpha=np.frombuffer(result,np.uint8)[3::4]
        check("组合样式 ProRes 解码有字且背景透明",alpha.max()>40 and (alpha==0).mean()>.75)
        live_lines,_=G.parse_lyrics("0.0 光影 @主歌 @size=48\n1.0 偽感 @副歌")
        output=G.render_job(dict(opts,segs=live_lines,formats=["png"],name="盗作",end=2.6))
        matches=[]
        for frame_no in (1,5,10,11,25):
            t=(frame_no-1)/10
            ref=G.prepare_segment(live_lines[int(t>=1.)],"M",opts["params"])
            expected_frame=render_one(ref["text"],"M",ref["params"],840,400,t=t,t0=ref["t0"],dur=ref["dur"])
            with Image.open(Path(output["png"])/f"sub_{frame_no:04d}.png") as im:
                matches.append(im.tobytes()==expected_frame.tobytes() and ink_of(im)>0)
        check("盗作打字、退格和副歌切换的 PNG 与预览逐像素一致",all(matches))
        line=dict(raw,style="M",t0=0.,dur=2.)
        opts.update(segs=[line],kana=True,name="同字体",formats=["png"],end=.2,params=dict(motion="静态",size=56))
        logs=[]
        result=G.render_job(opts,on_log=logs.append)
        ref=G.prepare_segment(line,"M",opts["params"],kana=True)
        with Image.open(Path(result["png"])/"sub_0002.png") as im:
            image=render_one(ref["text"],"M",ref["params"],840,400,t=.1,t0=0,dur=2.)
            check("假名预览和导出逐像素一致，日志记录读音",im.tobytes()==image.tobytes()
                  and ink_of(image)>100 and any("薔薇→ばら" in log for log in logs))


def verify_live_profiles(app):
    import style_bank
    from pathlib import Path
    from unittest.mock import patch
    print("\n[盗作 Live] 独立面板、切字、点拍和保存")
    app.video.set("")
    app.offset.set("0")
    app.lyric.replace("1.0","end-1c","0.00 夜空 @主歌\n2.00 光影音 @副歌 @x=0.4\n4.00 月 @主歌")
    app.lyric.mark_set("insert","2.0")
    app.redraw_editor()
    app.apply_collection("盗作 Live · 主歌")
    app.update_idletasks()
    check("主歌显示专属控件",app.verse_panel.winfo_ismapped() and not app.chorus_panel.winfo_ismapped())
    app.enter_dur.set(".6")
    app.exit_dur.set(".3")
    app.hold_time.set(".8")
    app.blink_hz.set("0")
    app.cursor_width.set("18")
    app.size.set("58")
    app.pos_y.set(".37")
    app.ink=(255,170,90)
    app.live_buttons["副歌"].invoke()
    app.cut_mode.set("固定间隔")
    app.cut_interval.set(".24")
    app.cut_fx.set("冲击放大")
    app.cut_duration.set(".16")
    app.glow_range.set("80")
    app.glow_strength.set("72")
    app.size.set("64")
    app.ink=(100,210,255)
    app.update_idletasks()
    check("副歌按模式显示间隔与动效时长",app.chorus_panel.winfo_ismapped()
          and app.interval_row.winfo_ismapped() and app.effect_time_row.winfo_ismapped()
          and not app.live_beat_row.winfo_ismapped() and not app.verse_panel.winfo_ismapped())
    app.live_buttons["主歌"].invoke()
    check("主歌恢复字号、颜色、时长和光标",app.size.get()=="58" and app.ink==(255,170,90)
          and app.enter_dur.get()==".6" and app.hold_time.get()==".8" and app.cursor_width.get()=="18")
    app.undo()
    check("切换撤销恢复副歌",app.size.get()=="64" and app.cut_fx.get()=="冲击放大")
    app.redo()
    app.apply_collection("电影")
    def resolved(i):
        return G.prepare_segment(app.segs[i],app.style.get(),app.params())["params"]
    v,c=resolved(0),resolved(1)
    check("其他全局样式下两套行尾参数独立，单行位置优先",v["color"]==(255,170,90) and v["y"]==.37
          and v["cursor_width"]==.18 and v["size"]==58 and c["size"]==64 and c["x"]==.4
          and c["glow_strength"]==.72 and c["glow_range"]==.8 and c["cut_interval"]==.24)
    def verse(t,**kw):
        return render_one("夜空","M",dict(v,**kw),800,450,t=t,t0=0,dur=2.)
    check("光标可隐藏、常亮或按频率闪烁",verse(0,cursor_width=0).getbbox() is None
          and ink_of(verse(0,cursor_width=.04))<ink_of(verse(0))
          and verse(.8).tobytes()==verse(1.3).tobytes()!=verse(1.3,blink_hz=1.).tobytes())
    enter,exit_time=G.R.typing_times(1.,v)
    check("短句留足所设停顿并保持打字退格比例",abs(enter+exit_time-.2)<1.e-6 and abs(enter/exit_time-2)<1.e-6)
    def solo(t,**kw):
        return render_one("光影音","M",dict(c,**kw),720,400,t=t,t0=0,dur=2.)
    check("四种切字动效有独立画面且完成后字形一致",
          len({solo(.03,cut_fx=fx).tobytes() for fx in style_bank.CUT_EFFECTS})==4
          and len({solo(.21,cut_fx=fx).tobytes() for fx in style_bank.CUT_EFFECTS})==1)
    check("发光范围和强度分别生效",ink_of(solo(.21),5)>ink_of(solo(.21,glow_strength=0),5)
          and solo(.21,glow_range=.2).tobytes()!=solo(.21).tobytes())
    check("固定间隔按时换字、过短自动压缩、末字停留",
          [G.R.solo_step(t,2.,3,c)[0] for t in (.2,.24,.48,1.99)]==[0,1,2,2]
          and G.R.solo_step(.21,.3,3,c)[0]==2 and G.R.solo_step(.3,2.,3,dict(c,cut_mode="整句均分"))[0]==0)
    app.apply_collection("盗作 Live · 副歌")
    app.cut_mode.set("逐字打点")
    app.finish_edit()
    app.update_idletasks()
    check("切回副歌自动恢复并显示逐字点拍",app.ink==(100,210,255) and app.cut_fx.get()=="冲击放大"
          and app.live_beat_row.winfo_ismapped() and not app.interval_row.winfo_ismapped())
    app.video.set(G.__file__)
    app.lead.set("0")
    app._jump_to(2)
    with patch.object(app,"open_audio",return_value=True),patch.object(app,"beat_play_here"), \
         patch.object(app,"audio_pos",side_effect=[2000,2310,2560,2790]):
        app.beat_current_chorus()
        app.beat_tap()
        app.beat_tap()
        app.beat_back()
        app.beat_tap()
        app.beat_tap()
        app.beat_end()
    app.video.set("")
    tapped=resolved(1)
    check("点拍可退一字重打且整句不拆行",len(app.segs)==3 and tapped["beats"]==[.56,.79]
          and app.segs[1]["text"]=="光影音" and tapped["x"]==.4
          and [G.R.solo_step(t,2.,3,tapped)[0] for t in (.55,.56,.79)]==[0,1,2])
    app._jump_to(2)
    app.line_fields["y"].set(".42")
    app.apply_line()
    check("更改单行位置保留打点",resolved(1)["beats"]==[.56,.79] and resolved(1)["y"]==.42)
    app.playhead=2.56
    app.split_clip()
    check("分割逐字歌词时按新句首重算拍点",len(app.segs)==4 and app.segs[1]["text"]=="光"
          and "beats" not in app.segs[1]["params"] and app.segs[2]["text"]=="影音"
          and app.segs[2]["params"]["beats"]==[.23])
    app.undo()
    invalid,errors=G.parse_lyrics("0.0 光影音 @副歌 @拍=0.7,0.3")
    check("错误拍点有提示且不会出现在字幕中",len(errors)==1 and invalid[0]["text"]=="光影音"
          and "beats" not in invalid[0]["params"])
    final,_=G.parse_lyrics("1.0 光影 @副歌 @拍=3.2")
    check("最后一句长拍点不会被默认句长截断",final[0]["dur"]>3.2)
    with tempfile.TemporaryDirectory(dir=G.SKILL) as folder:
        path=Path(folder)/"live.json"
        app.preset_path=Path(folder)/"live_presets.json"
        app.preset_name.set("主副歌")
        app.save_preset()
        expected=app.project_data()
        with patch.object(G.filedialog,"asksaveasfilename",return_value=str(path)):
            app.save_project(True)
        app.glow_strength.set("1")
        app.live_buttons["主歌"].invoke()
        app.cursor_width.set("1")
        app.apply_preset()
        check("预设同时恢复主副歌",app.project_data()==expected)
        app.apply_collection("夏日")
        with patch.object(G.filedialog,"askopenfilename",return_value=str(path)), \
             patch.object(G.messagebox,"askyesnocancel",return_value=False):
            app.open_project()
        check("工程重开还原两套参数和拍点",app.project_data()==expected and resolved(0)["cursor_width"]==.18
              and resolved(1)["cut_fx"]=="冲击放大" and resolved(1)["beats"]==[.56,.79])
        app._prepare_playback(960)
        check("播放缓存使用两套设置",app._pv_segments[0]["params"]["color"]==(255,170,90)
              and app._pv_segments[1]["params"]["glow_strength"]==.72)
        result=G.render_job(dict(video="",segs=app.segs,w=640,h=360,fps=10,start=0,end=3,
            style=app.style.get(),params=app.params(),font=app.font_path(),name="live",out_dir=folder,formats=["png"]))
        matches=[]
        for frame_no in (1,6,18,21,26,27,29):
            t=(frame_no-1)/10
            index=int(t>=2)
            ref=render_one(app.segs[index]["text"],"M",resolved(index),640,360,t=t,t0=index*2.,dur=2.)
            with Image.open(Path(result["png"])/f"sub_{frame_no:04d}.png") as img:
                matches.append(ref.tobytes()==img.tobytes() and ink_of(img)>0)
        check("自定义打字、退格和逐字打点导出与预览一致",all(matches))


def verify_cue_editing(app):
    from pathlib import Path
    from unittest.mock import patch
    print("\n[逐句剪辑] 独立样式、多选、调时和工程重开")
    app.video.set("")
    app.offset.set("0")
    app.info = dict(w=640,h=360,fps=25.,dur=12.)
    app.overlap.set("0")
    app.apply_collection("盗作 Live · 主歌")
    app._live_profiles = {}
    app.lyric.replace("1.0","end-1c","1 夜空\n3 光影 @拍=0.6\n5 光影 @拍=0.6\n7 窓辺")
    app.lyric.mark_set("insert","1.0")
    app.redraw_editor()
    app.select_cue(2)
    panel = app.cue_panel
    panel.card.set("盗作 Live · 副歌")
    panel.choose()
    panel.begin("size")
    panel.values["size"].set("84")
    app.select_cue(3)
    panel.card.set("盗作 Live · 副歌")
    panel.choose()

    def resolved(i):
        return G.prepare_segment(app.segs[i],app.style.get(),app.params())

    first,second = resolved(1),resolved(2)
    check("选句切换提交给原句，两句副歌保留独立字号",
          first["params"]["size"]==84 and second["params"]["size"]==72 and app.cue_scope)
    app.select_cue(2)
    app.apply_cue_style(lock=True)
    app.edit_shared_profile("副歌",{"ink":[80,150,245]})
    check("共享修改绕过设为独立的副歌",resolved(1)["params"]["color"]!=(80,150,245)
          and resolved(2)["params"]["color"]==(80,150,245))
    app.apply_cue_style(card="月光 Live")
    check("更换月光后只改变本句",resolved(1)["params"].get("moonlight") and resolved(2)["params"]["motion"]=="大字")
    app.apply_cue_style(card="盗作 Live · 副歌")
    check("切回副歌恢复本句字号和逐字拍点",
          resolved(1)["params"]["size"]==84 and resolved(1)["params"]["beats"]==[.6])
    from types import SimpleNamespace
    app.start_sec = 0
    app._tl_redraw()
    end = app.segs[1]["t0"]+app.segs[1]["dur"]
    left,_,_ = next(clip for clip in app.clips if clip[2]==1)
    track_y = (app.rule_h+app.audio_y)/2
    app._tl_press(SimpleNamespace(x=left,y=track_y,state=0))
    app._tl_release(SimpleNamespace(x=left+.2*app.pps,y=track_y,state=0))
    check("拖左端固定结束和后续拍点",app.segs[1]["t0"]==3.2
          and abs(sum(app.segs[1][k] for k in ("t0","dur"))-end)<.001
          and resolved(1)["params"]["beats"]==[.4])
    app.trim_cue(1,"end",3.5)
    check("拖右端不会裁掉已有拍点",app.segs[1]["t0"]==3.2 and abs(app.segs[1]["dur"]-.44)<.001)
    app.undo()
    app.undo()
    app.trim_cue(2,"end",6.7)  # 留出平移空间，Live 字幕不能推入下一句。
    app.select_cue(2)
    app.select_cue(3,4)
    original = app.project_data()
    app.move_cues(1,3.2,app.selected_lines)
    check("多选平移保留时长、间隔与未选句时间",len(app.selected_lines)==2
          and [s["t0"] for s in app.segs]==[1.,3.2,5.2,7.]
          and resolved(1)["params"]["beats"]==[.6] and app.segs[1]["dur"]==2.)
    app.undo()
    check("一次撤销还原整组及原选区",app.project_data()==original and app.selected_lines=={2,3})
    app.apply_cue_style(fields={"ink":[220,220,220]})
    check("批量只改颜色并保留各句字号",all(resolved(i)["params"]["color"]==(220,220,220) for i in (1,2))
          and resolved(1)["params"]["size"]!=resolved(2)["params"]["size"])
    app.select_cue(2)
    app.delete_cues()
    check("中间删除留白且相同歌词仍关联原样式",
          [s["t0"] for s in app.segs]==[1.,5.,7.] and app.segs[0]["dur"]==2.
          and resolved(1)["params"]["size"]==72)
    app.playhead = 3.5
    with patch("timeline.simpledialog.askstring",return_value="間奏"):
        app.insert_at_playhead()
    check("在播放头处添加并自动插回正确顺序",app.segs[1]["t0"]==3.5 and app.segs[1]["text"]=="間奏"
          and app.segs[1]["dur"]==1.5)
    app.apply_cue_style(card="电影",fields={"size":"38","pos_y":".5","motion":"静态"})
    app.reorder_cue(1)
    check("排序交换时段，样式与拍点跟随正文",app.segs[2]["text"]=="間奏"
          and resolved(2)["params"]["size"]==38 and resolved(1)["params"]["beats"]==[.6])
    app.undo()
    app.select_cue(2)
    app.copy_cues()
    app.paste_cues(10.)
    check("复制到空档时保留时长与样式",app.segs[-1]["t0"]==10. and app.segs[-1]["dur"]==1.5
          and resolved(-1)["params"]["size"]==38)
    app.apply_cue_style(fields={"size":"41"})
    check("副本样式修改独立于原句",resolved(1)["params"]["size"]==38 and resolved(-1)["params"]["size"]==41)
    app.undo()
    app.undo()
    text = app.lyric.get("1.0","end-1c")
    app.lyric.replace("1.0","end-1c",text.replace("間奏","夜明け").replace("光影","星空"))
    app.commit_edit()
    app.redraw_editor()
    check("批量改原文保留同一时间的逐句参数",resolved(1)["params"]["size"]==38
          and resolved(2)["params"]["beats"]==[.6] and app.segs[1]["text"]=="夜明け")
    app.undo()
    expected = app.project_data()
    with tempfile.TemporaryDirectory(dir=G.SKILL) as folder:
        path = Path(folder)/"cues.json"
        with patch.object(G.filedialog,"asksaveasfilename",return_value=str(path)):
            app.save_project(True)
        with patch.object(G.filedialog,"askopenfilename",return_value=str(path)):
            app.open_project()
        check("新版工程往返保存逐句风格与显式时长",
              app.project_data()==expected and app.segs[1]["dur"]==1.5 and resolved(1)["params"]["size"]==38)
        out = G.render_job(dict(video="",segs=app.segs,w=640,h=360,fps=10,start=3.5,end=4.,
            style=app.style.get(),params=app.params(),font=app.font_path(),name="cue",out_dir=folder,
            formats=["png","prores"]))
        with Image.open(Path(out["png"])/"sub_0001.png") as image:
            ref = resolved(1)
            preview = render_one(ref["text"],ref["style"],ref["params"],640,360,t=3.5,t0=3.5,dur=1.5)
            check("逐句参数的透明导出匹配预览",image.tobytes()==preview.tobytes() and
                  image.getpixel((0,0))[3]==0 and ink_of(image)>100 and Path(out["prores"]).stat().st_size>1000)
        subprocess.run([sys.executable,"-B",os.path.join(G.SKILL,"scripts","check.py"),"--dir",out["png"],
                        "--margin","16"],check=True,capture_output=True)
        ok("逐句导出通过边距和空帧检查")


def verify_style_reuse(app):
    from pathlib import Path
    from unittest.mock import patch
    import style_bank
    from gallery import preset_sample

    print("\n[风格复用] 选择性粘贴与个人模板")
    app.lyric.replace("1.0","end-1c","1 星影\n3 青空 @拍=0.5\n5 光音 @拍=0.7")
    app._cue_data = {}
    app._cue_text = app.lyric.get("1.0","end-1c")
    app.redraw_editor()
    app.select_cue(1)
    app.apply_cue_style(card="电影",fields={"pos_y":".45","vertical":True,"size":"120","motion":"滑入"})
    app.copy_cue_style()
    app.select_cue(2)
    app.apply_cue_style(card="极简",fields={"pos_y":".67","size":"59"})
    app.select_cue(3)
    app.apply_cue_style(card="盗作 Live · 副歌",fields={"size":"84","cut_mode":"逐字打点"})
    app.select_cue(2,4)
    original = app.project_data()
    partial = app.paste_cue_style_parts()
    partial.groups["位置与排版"].set(True)
    partial.update_summary()
    summary = str(partial.summary.cget("text"))
    check("选择性粘贴显示目标和不适用字段",partial.apply_button.instate(("!disabled",))
          and "不适用" in summary,summary)
    partial.apply()
    p = [G.prepare_segment(s,app.style.get(),app.params())["params"] for s in app.segs]
    check("只粘贴排版到多句，保留自己的入场、字号和拍点",
          p[1]["y"]==.45 and p[1]["motion"]=="逐字" and p[1]["size"]==59 and p[1]["beats"]==[.5]
          and p[2]["y"]==.45 and p[2]["motion"]=="大字" and p[2]["size"]==84 and p[2]["beats"]==[.7])
    app.undo()
    check("一次撤销恢复所有目标的参数",app.project_data()==original)
    changes, skipped = app.apply_cue_components(app._copied_cue_style,["字体与字形"],{3})
    check("像素字号不会粘给副歌百分比字号","size" in skipped[3] and "size" not in changes.get(3,{})
          and app.cue_style(app.rows[2])["size"]=="84")
    pixels = app._copied_cue_style
    changes,skips = app.apply_cue_components(pixels,["入场与退场"],{2})
    result = app.cue_style(app.rows[1])
    check("只粘贴动效可在其他模板上组合",changes[2]["motion"]=="滑入"
          and result["collection"]=="极简" and result["size"]=="59")
    check("新工程写入模板固定标识并兼容原显示名",
          app.cue_data()["1"]["card_id"]=="cinema"
          and style_bank.card_name({"card_id":"cinema","card":"早期电影名"})=="电影"
          and style_bank.card_name({"card":"电影"})=="电影")
    with tempfile.TemporaryDirectory(dir=G.SKILL) as folder:
        app.preset_path=Path(folder)/"presets.json"
        app.select_cue(1)
        manager = app.manage_style_presets((1,))
        with patch("style_presets.simpledialog.askstring",return_value="暖白排版"):
            manager.save()
        bank = app.read_presets()
        check("个人模板可在管理器保存并真实绘制样张",
              "暖白排版" in bank and manager.selected_name()=="暖白排版"
              and ink_of(preset_sample(app,bank["暖白排版"],"青空"))>10)
        with patch("style_presets.simpledialog.askstring",return_value="暖白竖排"):
            manager.rename()
        check("模板重命名保持参数",app.read_presets()=={"暖白竖排":bank["暖白排版"]})
        manager.destroy()
        app.select_cue(2)
        manager = app.manage_style_presets((2,))
        manager.apply()
        check("套用个人模板只修改目标句并显示模板名称",
              app.cue_data()["2"]["preset_name"]=="暖白竖排"
              and app.cue_style(app.rows[1])["size"]=="120" and app.cue_style(app.rows[2])["size"]=="84")
        active = app.cue_style(app.rows[1])
        manager = app.manage_style_presets((1,))
        app.apply_cue_style(fields={"size":"96"},lines=[1])
        with patch("style_presets.messagebox.askyesno",return_value=True):
            manager.update_preset()
            check("更新模板保持已套用句的快照",
                  app.read_presets()["暖白竖排"]["size"]=="96" and app.cue_style(app.rows[1])==active)
            manager.delete()
        manager.destroy()
        check("删除模板后工程仍保存样式和拍点",not app.read_presets()
              and app.cue_style(app.rows[1])==active and app.segs[1]["params"]["beats"]==[.5])
        archive = Path(folder)/"style.json"
        with patch.object(G.filedialog,"asksaveasfilename",return_value=str(archive)):
            app.save_project(True)
        with patch.object(G.filedialog,"askopenfilename",return_value=str(archive)):
            app.open_project()
        check("个人模板删除后重开工程仍可还原快照",
              app.cue_style(app.rows[1])==active and app.cue_data()["2"]["preset_name"]=="暖白竖排")


def verify_music_sync(app):
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import patch
    from music_sync import validate_music

    print("\n[音乐同步] 段落标记、区间循环、试导出和副歌复用")
    app.video.set("")
    app.info = dict(w=640,h=360,fps=25.,dur=20.)
    app.offset.set("0")
    app.overlap.set("0")
    app.lyric.replace("1.0","end-1c","1.4 光音 @副歌 @拍=0.4\n3 夜空 @主歌\n14.4 雨 @D\n17.4 星 @D")
    app._cue_text = app.lyric.get("1.0","end-1c")
    app._cue_data = {str(i):{"duration":1.} for i in range(1,5)}
    app.restore_music({})
    app.lyric.mark_set("insert","1.0")
    app.redraw_editor()
    app.start_sec = 0.
    app._tl_redraw()
    app.add_marker("前奏",.5)
    app.add_marker("副歌",2.)
    app.add_marker("副歌 A",2.)
    app.undo()
    check("段落标记可重命名并撤销",app.song_markers==[{"time":.48,"label":"前奏"},{"time":2.,"label":"副歌"}])
    app.delete_marker(2.)
    app.undo()
    marker_x = app._x(2.)+1
    event = SimpleNamespace(x=marker_x,y=9,state=0)
    app._tl_press(event)
    app._tl_release(event)
    check("点击标记定位且保留所选字幕",app._pv_paused_at==2. and app.selected_lines=={1})
    app._tl_press(SimpleNamespace(x=app._x(1.),y=24,state=0))
    app._tl_release(SimpleNamespace(x=app._x(5.),y=24,state=0))
    check("时间尺拖选区间对齐到视频帧",app.range_bounds()==(1.,5.)
          and not app.range_export_check.instate(("disabled",)))
    app.copy_range_cues()
    check("区间复制保留首句前留白与段落长度",
          app._copied_span==4. and [item[0] for item in app._copied_cues]==[.4,2.])
    app.set_work_range(8.,14.)
    with patch("timeline.messagebox.askyesno",return_value=True) as confirm:
        app.fit_paste_range()
    pasted = [s for s in app.segs if 8.<=s["t0"]<14.]
    check("整段拉伸显示预览并等比调整字幕和逐字拍点",confirm.called
          and [s["t0"] for s in pasted]==[8.6,11.] and all(s["dur"]==1.5 for s in pasted)
          and pasted[0]["params"]["beats"]==[.6] and app.segs[0]["params"]["beats"]==[.4])
    pasted_rows = [s["_line"] for s in pasted]
    app.apply_cue_style(fields={"size":"55"},lines=[pasted_rows[0]])
    def prepared(segment):
        return G.prepare_segment(segment,app.style.get(),app.params())
    check("拉伸后的副本可独立修改",prepared(app.segs[2])["params"]["size"]==55
          and prepared(app.segs[0])["params"]["size"]!=55)
    last = app.segs[-2:]
    app.select_cue(last[0]["_line"])
    app.paste_chorus_timing()
    check("套用相对时间先核对目标句数",[s["t0"] for s in app.segs[-2:]]==[14.4,17.4])
    app.select_cue(last[1]["_line"],4)
    app.paste_chorus_timing()
    check("只套用相对时间保留歌词、起点和样式",
          [(s["t0"],s["text"],s["style"]) for s in app.segs[-2:]]==[(14.4,"雨","D"),(16.,"星","D")])
    app.paste_chorus_styles()
    check("整段样式按句对应并保留目标文本和时间",
          [prepared(s)["params"]["motion"] for s in app.segs[-2:]]==["大字","打字"]
          and [s["text"] for s in app.segs[-2:]]==["雨","星"] and app.segs[-1]["t0"]==16.)
    app.set_work_range(1.52,1.96)
    app.loop_line.set(True)
    app.loop_region.set(True)
    app.change_region_loop()
    check("区间循环与单句循环使用各自入口",not app.loop_line.get() and app.loop_bounds()==app.range_bounds())

    app.video.set(G.test_video())
    app.info = G.probe_video(app.video.get())
    app.muted = True
    try:
        app.preview_play()
        first = app._pv_proc
        until = time.monotonic()+4
        while first is not None and app._pv_proc is first and time.monotonic()<until:
            app.update()
            time.sleep(.025)
        check("实际播放在区间出点回到入点",first is not None and app._pv_proc not in (first,None)
              and app._pv_t0==1.52 and app._loop_range==(1.52,1.96))
    finally:
        app.preview_stop()
        app.loop_region.set(False)

    with tempfile.TemporaryDirectory(dir=G.SKILL) as folder:
        path = Path(folder)/"music.json"
        app.out_dir.set(folder)
        app.name.set("region")
        app.fmt_png.set(True)
        app.fmt_prores.set(True)
        app.fmt_preview.set(False)
        app.fmt_webm.set(False)
        app.fmt_burned.set(False)
        with patch.object(G.filedialog,"asksaveasfilename",return_value=str(path)):
            app.save_project(True)
        app.delete_marker(2.)
        app.set_work_range(None,None)
        with patch.object(G.filedialog,"askopenfilename",return_value=str(path)), \
             patch.object(G.messagebox,"askyesnocancel",return_value=False):
            app.open_project()
        check("保存重开还原段落标记与区间",app.range_bounds()==(1.52,1.96)
              and [m["label"] for m in app.song_markers]==["前奏","副歌"])
        try:
            validate_music({"range":[3.,1.]})
        except ValueError:
            ok("工程拒绝倒序区间")
        else:
            fail("工程拒绝倒序区间")
        app.export_region.set(True)
        args = []
        render = G.render_job
        def record(opts, **callbacks):
            args.append(opts)
            return render(opts,**callbacks)
        with patch.object(G,"render_job",side_effect=record):
            app.start()
            app._worker.join(timeout=20)
        frames = Path(folder)/"region_f38-49_png"
        mov = Path(folder)/"region_f38-49_layer_4444.mov"
        check("从同一区间导出，尾帧边界和透明层文件正确",
              [(o["start"],o["end"],len(o["segs"])) for o in args]==[(1.52,1.96,1)]
              and len(list(frames.glob("sub_*.png")))==11 and mov.stat().st_size>1000)
        ref = prepared(app.segs[0])
        expected = render_one(ref["text"],ref["style"],ref["params"],app.info["w"],app.info["h"],
                              t=1.52,t0=1.4,dur=1.)
        with Image.open(frames/"sub_0001.png") as image:
            check("区间首帧保留动画相位与透明背景",
                  image.tobytes()==expected.tobytes() and image.getpixel((0,0))[3]==0 and ink_of(image)>0)
        subprocess.run([sys.executable,"-B",os.path.join(G.SKILL,"scripts","check.py"),"--dir",str(frames),
                        "--margin","16"],check=True,capture_output=True)
        ok("区间透明层通过边距和空帧检查")

        # 不同时间使用不同底色与音频，检查正入点的混合预览时间轴。
        ffmpeg = G.find_tool("ffmpeg")
        rate = "24000/1001"
        fps = 24000/1001
        source = str(Path(folder)/"audio-range.mp4")
        tone = r"aevalsrc=sin(2*PI*if(lt(t\,1.2)\,440\,880)*t):s=16000:d=3"
        subprocess.run([ffmpeg,"-v","error","-f","lavfi","-i",f"color=s=160x90:r={rate}:d=3",
                        "-f","lavfi","-i",tone,"-vf","drawbox=c=blue:t=fill:enable='gte(t,1.2)'",
                        "-c:v","libx264","-c:a","aac",source],check=True,capture_output=True)
        movie = G.render_job(dict(video=source,segs=[],w=160,h=90,fps=fps,start=30/fps,end=40/fps,
            style=app.style.get(),params=app.params(),font=app.font_path(),name="fractional",
            formats=["preview"],out_dir=folder))["preview"]
        video = subprocess.check_output([ffmpeg,"-v","error","-i",movie,"-an","-f","rawvideo","-pix_fmt","rgb24","-"])
        audio = subprocess.check_output([ffmpeg,"-v","error","-i",movie,"-vn","-ac","1","-ar","16000",
                                         "-f","s16le","-"])
        samples = np.frombuffer(audio,dtype="<i2").astype(float)[400:3000]
        dominant = int(np.argmax(np.abs(np.fft.rfft(samples*np.hanning(len(samples))))))*16000/len(samples)
        check("23.976fps 区间预览对齐音画并输出十帧",
              len(video)==10*160*90*3 and video[2]>180 and abs(dominant-880)<20,
              f"{len(video)//(160*90*3)} 帧，音频 {dominant:.1f} Hz")


def verify_v041_boundaries(app):
    from pathlib import Path
    from unittest.mock import patch

    print("\n[v0.4.1] 重复歌词、帧边界、片尾粘贴和标记")
    app.update()

    def load_lyrics(text,duration=12.,fps=25.):
        app.preview_stop()
        app.video.set("")
        app.info = dict(w=160,h=90,fps=fps,dur=duration)
        app.loop_line.set(False)
        app.loop_region.set(False)
        app.offset.set("0")
        app.overlap.set("0")
        app.lyric.replace("1.0","end-1c",text)
        app._cue_data = {}
        app._cue_text = text
        app.restore_music({})
        app.select_cue(1)
        app.start_sec = 0.
        app._tl_redraw()

    load_lyrics("光\n夜空\n夜空\n末")
    app.select_cue(2)
    app.apply_cue_style(card="月光 Live")
    app.lyric.insert("2.0","夜空\n")
    app.commit_edit()
    app.redraw_editor()
    check("在相同原文前插入歌词，独立样式跟随原句",
          app.cue_data().get("3",{}).get("card")=="月光 Live" and "2" not in app.cue_data())
    app.select_cue(4)
    app.apply_cue_style(card="电影")
    app.lyric.delete("3.0","4.0")
    app.commit_edit()
    app.redraw_editor()
    check("删除重复歌词时只保留实际存活句的样式",
          list(app.cue_data())==["3"] and app.cue_data()["3"].get("card")=="电影")

    load_lyrics("1.05 光")
    app._cue_data["1"] = {"duration":1.}
    app.redraw_editor()
    app.range_from_cues()
    app._copied_cues = None
    app.copy_range_cues()
    check("从字幕建立区间，向两侧取整保留完整字幕",
          app.range_bounds()==(1.04,2.08) and len(app._copied_cues or [])==1)

    load_lyrics("0.0 星")
    app.add_marker("第一个段落名称",.8)
    app.add_marker("副歌",.84)
    check("缩小时间轴后可直接命中被标签覆盖的标记",
          app.marker_at(app._x(.84),9)=={"time":.84,"label":"副歌"})
    app.add_marker("旧标记",1.04)
    app.info["fps"] = 30.
    with patch("music_sync.simpledialog.askstring",return_value="新名称"):
        app.ask_marker(1.04,"旧标记")
    check("换帧率后重命名保留标记原有素材时间",
          app.song_markers[-1]=={"time":1.04,"label":"新名称"} and len(app.song_markers)==3)

    load_lyrics("0.0 星\n2.0 空")
    app.video.set(G.test_video())
    app.info = G.probe_video(app.video.get())
    app.muted = True
    app.set_work_range(1.6,2.4)
    try:
        app.preview_play(0.)
        first = app._pv_proc
        app.loop_region.set(True)
        app.change_region_loop()
        check("播放中打开区间循环立即从入点取帧",
              first is not None and app._pv_proc not in (None,first) and app._pv_t0==1.6)
    finally:
        app.preview_stop()

    fps = 30000/1001
    load_lyrics("0.0 星",duration=200/fps,fps=fps)
    app._cue_data["1"] = {"duration":1.}
    app.redraw_editor()
    app.copy_cues()
    app.set_work_range(100/fps,200/fps)
    with patch("timeline.messagebox.askyesno",return_value=True):
        app.fit_paste_range()
    check("分数帧率下拉伸粘贴可精确贴到片尾",
          len(app.segs)==2 and abs(app.segs[-1]["t0"]+app.segs[-1]["dur"]-200/fps)<=.0005)

    with tempfile.TemporaryDirectory(dir=G.SKILL) as folder:
        ffmpeg = G.find_tool("ffmpeg")
        source = str(Path(folder)/"fractional.mkv")
        subprocess.run([ffmpeg,"-v","error","-f","lavfi","-i","color=s=160x90:r=30000/1001",
                        "-frames:v","200","-c:v","libx264",source],check=True,capture_output=True)
        app.info = G.probe_video(source)
        app.set_work_range(0.,app.info["dur"])
        start,end = app.range_bounds()
        result = G.render_job(dict(video=source,segs=[],w=160,h=90,fps=app.info["fps"],start=start,end=end,
            style=app.style.get(),params=app.params(),font=app.font_path(),name="tail",
            formats=["prores"],out_dir=folder))
        frames = subprocess.check_output([ffmpeg,"-v","error","-i",result["prores"],
                                          "-an","-f","rawvideo","-pix_fmt","rgba","-"])
        check("200 帧 29.97fps MKV 的区间导出保留最后一帧",len(frames)==200*160*90*4)


def verify_workbench_workflow(app):
    import json
    from types import SimpleNamespace
    from unittest.mock import patch
    from pathlib import Path

    print("\n[工作台流程] 播放、拖动、窄屏、预览编辑与恢复")
    app.video.set("")
    app.info = dict(w=640,h=360,fps=25.,dur=12.)
    app.offset.set("0")
    app.loop_line.set(False)
    app.loop_region.set(False)
    app.lyric.replace("1.0","end-1c","1 夜空 @主歌\n4 光影 @副歌\n7 窓辺")
    app._cue_data = {}
    app._cue_text = app.lyric.get("1.0","end-1c")
    app.redraw_editor()
    app.select_cue(1)
    app.seek(4.5,select=False)
    app._pv_playing = True
    app.preview_toggle()
    check("播放暂停保留所选字幕和播放头",app.selected_lines=={1} and app.playhead==4.5)
    app.select_cue(3,locate=False)
    check("选句和定位使用独立操作",app.selected_lines=={3} and app.playhead==4.5)
    app.locate_cue()
    check("定位本句精确到句首",app.playhead==7. and app.selected_lines=={3})

    app.trim_cue(0,"end",3.)
    app.snap = False
    app.zoom.set(4)
    app.start_sec = 0.
    app._tl_redraw()
    clip = next((l,r) for l,r,i in app.clips if i==0)
    x = sum(clip)/2
    y = (app.rule_h+app.audio_y)/2
    app._tl_press(SimpleNamespace(x=x,y=y,state=0))
    event = SimpleNamespace(x=x+2.4*app.pps,y=y,state=0)
    app._tl_drag(event)
    proposed = app.target
    app._tl_release(event)
    check("Live 拖动提示与落点相同，且碰到下句时停住",proposed==2. and app.segs[0]["t0"]==2.
          and app.segs[0]["t0"]+app.segs[0]["dur"]==app.segs[1]["t0"])
    app.snap = True
    app.set_work_range(2.,5.)
    app.show_range_export()
    check("区间出片显示真实范围和帧数",app.export_region.get() and "75 帧" in app.export_summary.get())
    app.show_export()
    check("区间试导出后普通入口恢复整首",not app.export_region.get() and "300 帧" in app.export_summary.get())
    app.export_win.withdraw()

    app.select_cue(2)
    panel = app.cue_panel
    app.geometry("1060x700-2400-1800")
    app.update()
    app.body.sashpos(1,app.body.winfo_width()-300)
    app.update()
    check("窄屏仍能访问三个时间输入框，副歌优先显示切字",
          all(entry.winfo_ismapped() and entry.winfo_rootx()+entry.winfo_width()<=
              panel.winfo_rootx()+panel.winfo_width() for entry in panel.time_entries.values())
          and panel.active_fields[0]=="cut_mode")
    app.apply_cue_style(fields={"cut_mode":"逐字打点","rotation":"25"})
    cue_id = app.cue_data()["2"]["id"]
    resolved = G.prepare_segment(app.segs[1],app.style.get(),app.params())
    ctx = G.R.Ctx(640,360,25.,app.font_path())
    turned = G.Image.new("RGBA",(640,360))
    flat = turned.copy()
    G.R.draw_segment(turned,4.8,resolved,ctx)
    resolved["params"].pop("rotation")
    G.R.draw_segment(flat,4.8,resolved,ctx)
    check("整句旋转真实改变渲染且保留透明边缘",turned.getbbox() and flat.getbbox()
          and turned.tobytes()!=flat.tobytes() and turned.getpixel((0,0))[3]==0)
    issues = app.project_issues()
    check("出片检查标记缺少的拍点并可定位本句",
          any(line==2 and kind=="逐字拍点" for line,_,kind,_ in issues))
    app.locate_issue(2,4.)
    check("出片检查跳转到对应字幕和时间",app.selected_lines=={2} and app.playhead==4.)
    app.seek(4.65,select=False)
    app.refresh_preview()
    if app._box:
        l,t,r,b = app._box
        w,h = app.display_size()
        x,y = l+(app.preview.winfo_width()-w)/2,t+(app.preview.winfo_height()-h)/2
        app.drag_begin(SimpleNamespace(x=x,y=y))
        app.drag_end(SimpleNamespace(x=x-5,y=y-5))
    check("预览角点缩放只写回本句属性",int(app.cue_data()["2"]["fields"].get("size",0))>72
          and app.cue_data()["2"]["fields"]["rotation"]=="25")
    app.reorder_cue(1)
    check("换序后字幕标识和逐句样式随正文移动",app.cue_data()["3"]["id"]==cue_id
          and app.segs[2]["text"]=="光影" and app.cue_data()["3"]["fields"]["rotation"]=="25")
    app.trim_cue(2,"end",9.)
    app.copy_cues()
    app.paste_cues(9.)
    check("复制字幕创建新的标识",app.segs[-1]["t0"]==9. and app.segs[-1].get("cue_id")!=cue_id
          and bool(app.segs[-1].get("cue_id")))

    with tempfile.TemporaryDirectory(dir=G.SKILL) as folder:
        path = Path(folder)/"project.json"
        app.recovery_dir = Path(folder)
        app.recovery_file = Path(folder)/"999999-old.json"
        app._recovery_state = None
        with patch.object(G.filedialog,"asksaveasfilename",return_value=str(path)):
            app.save_project(True)
        original = path.read_bytes()
        app.apply_cue_style(fields={"rotation":"45"})
        dirty = app.project_data()
        app.save_recovery()
        previous = app.recovery_file
        app.load_project(json.loads(original),None)
        app.recovery_file = Path(folder)/"999999-current.json"
        with patch.object(app,"recovery_owner_running",return_value=False), \
             patch.object(G.messagebox,"askyesnocancel",return_value=True):
            app.offer_recovery()
        check("异常恢复还原未保存编辑，原工程文件保持原内容",app.project_data()==dirty
              and app._saved is None and path.read_bytes()==original
              and app.recovery_file.is_file() and not previous.exists())
        app.save_project()
        check("保存已恢复工程后清理快照",not app.recovery_file.exists())


def verify_design_flow(app):
    import style_bank
    from tkinter import ttk

    print("\n[视觉与操作一致性]")
    app.video.set("")
    app.info = dict(w=640,h=360,fps=25.,dur=12.)
    app.lyric.replace("1.0","end-1c","1 夜空 @主歌\n4 光影 @副歌\n7 往日 @副歌")
    app._cue_data = {}
    app._cue_text = app.lyric.get("1.0","end-1c")
    app.redraw_editor()
    app.select_cue(2)
    app.seek(4.6,select=False)
    panel = app.cue_panel
    panel.toggle_shared()
    before = app.project_data()
    app.nudge_preview(10,0)
    check("编辑共享样式时画面仅供查看，微调不写入单句",
          panel.shared=="副歌" and app.project_data()==before and "预览仅查看" in app.preview_context.get())
    panel.toggle_shared()
    app.nudge_preview(10,0)
    check("返回本句可独立调整位置",float(app.cue_data()["2"]["fields"]["pos_x"])>.5)
    app.select_cue(1,4,locate=False)
    before = app.project_data()
    panel.values["cut_fx"].set("闪现")
    panel.changed("cut_fx")
    check("主副歌混选不显示或写入专属参数",not {"cut_fx","hold_time","size"}&set(panel.active_fields)
          and app.project_data()==before)
    app.apply_cue_style(fields={"size":"123"},lines=[1])
    panel.values["motion"].set("淡入")
    panel.changed("motion")
    check("混选更换入场只重置变更单位的字号",
          app.cue_data()["1"]["fields"]["size"]=="123" and app.cue_data()["2"]["fields"]["size"]=="96")
    app.select_cue(2,locate=False)
    panel.begin_time("start")
    panel.time_values["start"].set("4.25")
    app.refresh_cue_panel()
    check("等待提交的时间输入不会被预览刷新覆盖",panel.time_values["start"].get()=="4.25")
    app.select_cue(1,locate=False)
    check("切换选句提交旧句时间编辑且不串句",app.segs[0]["t0"]==1. and app.segs[1]["t0"]==4.25
          and app.selected_lines=={1} and bool(panel.time_entries["start"].bind("<FocusOut>")))
    app.seek(5.,select=False)
    app.update_idletasks()
    check("播放头离开所选句时说明原因并提供定位",
          app.playhead==5. and app.preview_locate.winfo_ismapped()
          and app.preview_context.get()=="当前画面不含所选字幕")
    panel.collapsed.add("精细调整")
    panel.layout_sections()
    panel.toggle_section("精细调整")
    check("属性组可展开且保留当前选句",panel.rows["opacity"].winfo_manager()=="pack"
          and app.selected_lines=={1})

    win = app.show_gallery((1,))
    before = app.project_data()
    win.select("极简")
    check("风格库显示作用范围，选中卡片时尚未改工程",
          "第 1 行" in win.target_label.cget("text") and app.project_data()==before
          and not win.apply_btn.instate(("disabled",)))
    win.apply_selected()
    check("确认套用风格仅更改目标字幕",style_bank.card_name(app.cue_data()["1"])=="极简"
          and app.cue_data()["2"]==before["cues"]["2"])
    app.set_work_range(4.4,6.0)
    app.show_range_export()
    scope = app.export_summary.get()
    app._running = True
    app.set_work_range(None,None)
    check("出片中锁定实际导出范围摘要和入口",app.export_summary.get()==scope
          and "1.60 秒" in scope and "40 帧" in scope and app.range_export_check.instate(("disabled",)))
    app._running=False
    app.update_export_scope()
    app.export_win.withdraw()
    style = ttk.Style(app)
    check("主按钮悬停文字使用高对比颜色",
          style.lookup("Accent.TButton","foreground",("active",))==app._P.FG)


# ---------------------------------------------------------------- 主流程
def verify_static_preview(app):
    """实测异步定位、取消过期底图、静帧上下文复用；不接触用户素材。"""
    import threading
    from unittest.mock import patch
    print("\n[回归] 静帧预览")
    app.preview_stop()
    app.checker=True
    app._invalidate_still()
    deadline=time.monotonic()+3
    while app._bg_inflight is not None and time.monotonic()<deadline:
        app.update()
        time.sleep(.01)
    check("旧抽帧任务可取消并回收",app._bg_inflight is None)
    app.video.set(G.test_video())
    app.info=G.probe_video(app.video.get())
    app.lyric.delete("1.0","end")
    app.lyric.insert("1.0","[00:00.10] 風の空")
    app._reparse()
    app._invalidate_still()
    app.checker=False
    app._pv_paused_at=.2
    started,release=threading.Event(),threading.Event()
    calls=[]
    main_id=threading.get_ident()
    def delayed(video,t,cancel):
        calls.append((t,threading.get_ident(),cancel))
        if len(calls)==1:
            started.set()
            release.wait(2.)
        return Image.new("RGB",(32,18),(0,64,255) if t>.3 else (255,0,0))
    try:
        with patch.object(G,"grab_frame",side_effect=delayed):
            st=time.perf_counter()
            app.refresh_preview()
            elapsed=time.perf_counter()-st
            check("慢抽帧不阻塞 Tk 主线程",started.wait(1.) and elapsed<1.5,
                  f"{elapsed*1000:.1f} ms")
            ctx=app._still_ctx
            app._pv_paused_at=.6
            app.refresh_preview()
            check("再次定位复用静帧上下文并取消旧请求",
                  app._still_ctx is ctx and bool(calls) and calls[0][2].is_set())
            release.set()
            key=(app.video.get(),round(.6*app.info["fps"],3))
            stale=(app.video.get(),round(.2*app.info["fps"],3))
            deadline=time.monotonic()+3.
            while key not in app._bg_cache and time.monotonic()<deadline:
                app.update()
                time.sleep(.01)
            check("只接收最新定位的底图且后台不调用 Tk",
                  key in app._bg_cache and stale not in app._bg_cache
                  and app._bg_cache[key].getpixel((0,0))==(0,64,255)
                  and len(calls)==2 and all(tid!=main_id for _,tid,_ in calls))
            old_count=len(calls)
            app.refresh_preview()
            check("静帧缓存命中无需再次解码",len(calls)==old_count and app._still_ctx is ctx)
        img=G.grab_frame(app.video.get(),.9,threading.Event())
        check("自带 FFmpeg 管道抽取真实静音视频底图",img is not None and img.width==1280)
    finally:
        release.set()
        app._invalidate_still()
        app.checker=True


def verify_effect_region():
    """局部图层与全帧参考路径逐像素比较，防止提速改变笔迹、颗粒或透明边缘。"""
    import render as R
    import composition
    print("\n[回归] 局部特效与静态缓存")
    font=R.resolve_font()
    for w,h in ((640,360),(3840,2160)):
        for style,edge,motion in (("D","shadow","书写"),("M","outline","光尘")):
            p=dict(font=font,size=96 if w==640 else 144,x=.47,y=.62,vertical=False,
                   enter_dur=1.2,exit_dur=.5,grain=True,edge=edge,rotation=12,
                   motion=motion,out_motion="墨散",write_on=True,opacity=.87,
                   glow=False,weight=600,shade=(14,18,29))
            seg=dict(style=style,text="風の空",t0=0.,dur=3.,params=p)
            ctx=R.Ctx(w,h,25,font)
            exact=True
            for t in (.8,1.8,2.8):
                old=Image.new("RGBA",(w,h))
                tmp=Image.new("RGBA",(w,h))
                R.STYLES[style](tmp,t,0.,3.,seg["text"],p,ctx)
                composition.grain_layer(tmp,seg["text"])
                if motion=="光尘" and t<1.2:
                    composition.dust(tmp,seg["text"],t/1.2,p["size"],ctx.margin)
                if t>2.5:
                    composition.dust(tmp,seg["text"],(3.-t)/.5,p["size"],ctx.margin,leaving=True)
                R._edge_layer(tmp,p)
                box=tmp.getchannel("A").getbbox()
                if box:
                    l,top,r,b=box
                    layer=tmp.crop(box).rotate(-p["rotation"],Image.Resampling.BICUBIC,expand=True)
                    layer.thumbnail((max(1,w-2*ctx.margin),max(1,h-2*ctx.margin)),Image.LANCZOS)
                    ctx.paste(old,layer,(l+r)/2,(top+b)/2)
                current=Image.new("RGBA",(w,h))
                R.draw_segment(current,t,seg,ctx)
                exact &= old.tobytes()==current.tobytes()
            check(f"{w}x{h} {style} 局部特效与全帧参考完全一致",exact)
    ctx=R.Ctx(640,360,25,font)
    seg=dict(style="A",text="春空",t0=0.,dur=4.,params=dict(font=font,size=70))
    first=Image.new("RGBA",(640,360))
    R.draw_segment(first,2.,seg,ctx)
    seg["text"]="遠い光"
    cached=Image.new("RGBA",(640,360))
    fresh=Image.new("RGBA",(640,360))
    R.draw_segment(cached,2.,seg,ctx)
    R.draw_segment(fresh,2.,seg,R.Ctx(640,360,25,font))
    check("静态字幕在同一上下文修改文字后不读旧图层",
          cached.tobytes()==fresh.tobytes()!=first.tobytes())


def main():
    print("=" * 62)
    print("字幕工具 · 改完必跑的验收检查")
    print("原则：不信代码，只信实际结果")
    print("=" * 62)

    # 顶层框架测试：语法与导入
    print("\n[0/6] 导入与语法")
    try:
        import ast
        for f in ["gui.py", "editor.py", "studio.py", "timeline.py", "music_sync.py", "theme.py", "style_bank.py", "style_presets.py", "gallery.py", "cue_inspector.py", "selftest.py"] + [os.path.join("scripts", x)
                               for x in os.listdir("scripts") if x.endswith(".py")]:
            ast.parse(open(f, encoding="utf-8").read())
        ok("全部 .py 语法正确")
    except Exception:
        fail("语法检查", traceback.format_exc(limit=2))
        return 1
    # 用真实启动路径验证：python gui.py --smoke。
    # 不能写 python -c "import gui" —— embeddable 的 ._pth 不会把脚本目录
    # 放进 sys.path，那样测必然失败，等于什么都没验证。
    try:
        r = subprocess.run(
            [sys.executable, "-B", "gui.py", "--smoke"],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            capture_output=True, text=True, errors="replace",
            env={k: v for k, v in os.environ.items()
                 if k not in ("PYTHONPATH", "PYTHONHOME")},
            timeout=120)
        out = (r.stdout or "") + (r.stderr or "")
        check("真实启动（gui.py --smoke）", r.returncode == 0 and "smoke ok" in out,
              (out.strip().splitlines() or [""])[-1][:120])

        import theme as _th
        themed = ("palette= True" in out) and (_th.Palette.BG in out) and ("clam" in out)
        check("主题在真实启动里生效（不是白色）", themed,
              next((l for l in out.splitlines() if l.startswith("theme=")), "没有 theme 输出"))
    except Exception:
        fail("真实启动检查", traceback.format_exc(limit=2))
    app = G.App(quiet=True)
    stages = [("界面控件", lambda: verify_widgets(app)),
              ("手写默认", lambda: verify_pen_defaults(app)),
              ("参数链路", lambda: verify_params(app)),
              ("歌词解析", verify_parse),
              ("越界检测", verify_overrun),
              ("出片管线", lambda: verify_render(app)),
              ("导出安全", verify_export_safety),
              ("CLI 偏移预览", verify_cli_preview_offset),
              ("边界情况", lambda: verify_edges(app)),
              ("手写笔迹", lambda: verify_brush(app)),
              ("跨字连笔", lambda: verify_cross_join(app)),
              ("编辑与排版", lambda: verify_editor(app)),
              ("工作台", lambda: verify_studio(app)),
              ("手写工作台",lambda: verify_pen_studio(app)),
              ("风格库",lambda: verify_gallery(app)),
              ("盗作 Live",lambda: verify_live_profiles(app)),
              ("逐句剪辑",lambda: verify_cue_editing(app)),
              ("风格复用",lambda: verify_style_reuse(app)),
              ("音乐同步",lambda: verify_music_sync(app)),
              ("边界回归",lambda: verify_v041_boundaries(app)),
              ("工作台流程",lambda: verify_workbench_workflow(app)),
              ("界面诊断回归",lambda: verify_design_flow(app)),
              ("局部特效回归",verify_effect_region),
              ("静帧预览回归",lambda: verify_static_preview(app))]
    timings = []
    try:
        for name, fn in stages:
            t0 = time.time()
            fn()
            timings.append((name, time.time() - t0))
    except Exception:
        fail("检查过程异常中断", traceback.format_exc(limit=5))
    finally:
        try:
            app.destroy()
        except Exception:
            pass

    print("\n" + "=" * 62)
    if timings:
        print("各段耗时：")
        longest = max((t for _, t in timings), default=0.1) or 0.1
        for name, dt in timings:
            bar = "#" * max(0, int(dt / longest * 30))
            print(f"  {name:6} {dt:6.1f}s  {bar}")
        print(f"  合计   {sum(t for _, t in timings):6.1f}s")
        print()
    print(f"通过 {len(PASSES)} 项，失败 {len(FAILS)} 项")
    if FAILS:
        print("\n失败清单：")
        for name, detail in FAILS:
            print(f"  ✗ {name}" + (f"  —— {detail}" if detail else ""))
        print("\n这些必须修完再交付。")
        return 1
    print("全部通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
