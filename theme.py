"""字幕工作台的深色主题与控件。"""
import ctypes
import tkinter as tk
from ctypes import wintypes
from tkinter import ttk


class Palette:
    """配色。全部集中在这里改，别散落到各处。"""
    BG        = "#191a20"    # 窗口底
    CARD      = "#191a20"    # 卡片（设置区）
    CARD_HI   = "#24252e"    # 输入框、按钮底
    CARD_HOV  = "#343540"    # 悬停
    BORDER    = "#393a45"    # 分隔线
    FG        = "#e6e6ec"    # 正文
    FG_DIM    = "#acadbb"    # 次要说明
    FG_MUTED  = "#5f5f6d"    # 占位
    ACCENT    = "#ab95ff"    # 工作台强调色
    ACCENT_D  = "#655198"    # 强调色按下
    INK       = "#101116"    # 预览区底色


def _make_indicators(size=15):
    """画复选框指示器：未选中是描边圆角方块，选中是实心强调色 + 白色对勾。"""
    from PIL import Image, ImageDraw
    P = Palette
    out = {}
    S = size * 3          # 画三倍再缩，边缘干净

    def rounded(fill, outline, with_check):
        im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        pad = S // 8
        r = S // 4
        d.rounded_rectangle([pad, pad, S - pad, S - pad], radius=r, fill=fill,
                            outline=outline, width=max(1, S // 12))
        if with_check:
            w = max(2, S // 7)
            d.line([(S * 0.26, S * 0.52), (S * 0.43, S * 0.69), (S * 0.74, S * 0.32)],
                   fill=(255, 255, 255, 255), width=w, joint="curve")
        return im.resize((size, size), Image.LANCZOS)

    out["off"] = rounded((0, 0, 0, 0), P.FG_MUTED, False)
    out["off_hot"] = rounded((0, 0, 0, 0), P.FG, False)
    out["on"] = rounded(P.ACCENT, P.ACCENT, True)
    out["on_hot"] = rounded(P.ACCENT_D, P.ACCENT_D, True)
    out["dis"] = rounded((0, 0, 0, 0), P.BORDER, False)
    return out


def apply(app):
    """把深色主题应用到 app 上。"""
    style = ttk.Style(app)
    try:
        style.theme_use("clam")      # vista 主题很多颜色是写死的，改不动
    except tk.TclError:
        pass

    P = Palette
    app.configure(bg=P.BG)

    # ---- 基础
    style.configure(".", background=P.BG, foreground=P.FG,
                    fieldbackground=P.CARD_HI, bordercolor=P.BORDER,
                    font=("Microsoft YaHei UI", -14))
    style.configure("TFrame", background=P.BG)
    style.configure("Card.TFrame", background=P.CARD)
    style.configure("TLabel", background=P.BG, foreground=P.FG)
    style.configure("Card.TLabel", background=P.CARD, foreground=P.FG)
    style.configure("Hint.TLabel", background=P.BG, foreground=P.FG_DIM,
                    font=("Microsoft YaHei UI", -13))
    style.configure("CardHint.TLabel", background=P.CARD, foreground=P.FG_DIM,
                    font=("Microsoft YaHei UI", -13))
    style.configure("Mono.TLabel", background=P.BG, foreground=P.FG_DIM,
                    font=("Consolas", -14))
    # 分组小标题：比正文小、比说明亮
    # 参数区字段名
    style.configure("Field.TLabel", background=P.CARD, foreground=P.FG_DIM,
                    font=("Microsoft YaHei UI", -13))
    style.configure("Section.TLabel", background=P.CARD, foreground=P.FG_DIM,
                    font=("Microsoft YaHei UI", -13, "bold"))
    # 顶栏 / 状态栏
    style.configure("Bar.TFrame", background=P.CARD, relief="flat")
    style.configure("Bar.TLabel", background=P.CARD, foreground=P.FG,
                    font=("Microsoft YaHei UI", 11, "bold"))
    style.configure("Brand.TLabel", background=P.CARD, foreground=P.FG,
                    font=("Microsoft YaHei UI", -17, "bold"))
    style.configure("BrandSub.TLabel", background=P.CARD, foreground=P.FG_MUTED,
                    font=("Segoe UI", 8))
    style.configure("BarHint.TLabel", background=P.CARD, foreground=P.FG_DIM,
                    font=("Microsoft YaHei UI", -13))
    style.configure("Title.TLabel", background=P.BG, foreground=P.FG,
                    font=("Microsoft YaHei UI", -17, "bold"))

    # ---- 分组：去掉 LabelFrame 那圈土边框，用卡片底色分层
    style.configure("TLabelframe", background=P.CARD, bordercolor=P.BORDER,
                    lightcolor=P.CARD, darkcolor=P.CARD, relief="flat", borderwidth=0)
    style.configure("TLabelframe.Label", background=P.CARD, foreground=P.FG_DIM,
                    font=("Microsoft YaHei UI", -13))

    # ---- 按钮
    style.configure("TButton", background=P.CARD_HI, foreground=P.FG,
                    borderwidth=0, focusthickness=0, padding=(12, 6),
                    font=("Microsoft YaHei UI", -14))
    style.map("TButton",
              background=[("pressed", P.CARD_HOV), ("active", P.CARD_HOV),
                          ("disabled", P.CARD)],
              foreground=[("disabled", P.FG_MUTED)])
    # 主按钮：强调色实心
    style.configure("Accent.TButton", background=P.ACCENT, foreground="#ffffff",
                    borderwidth=0, padding=(16, 7),
                    font=("Microsoft YaHei UI", -14, "bold"))
    style.map("Accent.TButton",
              background=[("pressed", P.ACCENT_D), ("active", P.ACCENT_D),
                          ("disabled", P.CARD_HI)],
              foreground=[("disabled", P.FG_MUTED)])
    # 次要按钮：不填色，只留文字
    style.configure("Ghost.TButton", background=P.CARD, foreground=P.FG_DIM,
                    borderwidth=0, padding=(10, 5),
                    font=("Microsoft YaHei UI", -13))
    style.map("Ghost.TButton",
              background=[("active", P.CARD_HI)],
              foreground=[("active", P.FG)])

    # ---- 输入
    for name in ("TEntry", "TSpinbox"):
        style.configure(name, fieldbackground=P.CARD_HI, foreground=P.FG,
                        bordercolor=P.BORDER, lightcolor=P.CARD_HI,
                        darkcolor=P.CARD_HI, insertcolor=P.ACCENT,
                        borderwidth=0, padding=(6, 4))
        style.map(name, fieldbackground=[("focus", P.CARD_HOV)],
                  bordercolor=[("focus", P.ACCENT)])

    style.configure("TCombobox", fieldbackground=P.CARD_HI, background=P.CARD_HI,
                    foreground=P.FG, arrowcolor=P.FG_DIM,
                    bordercolor=P.BORDER, lightcolor=P.CARD_HI,
                    darkcolor=P.CARD_HI, borderwidth=0, padding=(6, 4))
    style.map("TCombobox",
              fieldbackground=[("readonly", P.CARD_HI), ("active", P.CARD_HOV)],
              foreground=[("readonly", P.FG)],
              arrowcolor=[("active", P.ACCENT)])
    # 下拉列表是原生 Listbox，单独配
    app.option_add("*TCombobox*Listbox.background", P.CARD)
    app.option_add("*TCombobox*Listbox.foreground", P.FG)
    app.option_add("*TCombobox*Listbox.selectBackground", P.ACCENT)
    app.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
    app.option_add("*TCombobox*Listbox.font", ("Microsoft YaHei UI", -14))

    # ---- 勾选 / 单选：用自绘图片替换 clam 那套「方块打叉」
    try:
        from PIL import ImageTk
        imgs = _make_indicators()
        photos = {k: ImageTk.PhotoImage(v, master=app) for k, v in imgs.items()}
        app._indicator_imgs = photos        # 必须留引用，否则被回收
        style.element_create("Custom.Check.indicator", "image",
                             photos["off"],
                             ("selected", photos["on"]),
                             ("disabled", photos["dis"]),
                             ("active", photos["off_hot"]),
                             ("selected", "active", photos["on_hot"]),
                             border=1, sticky="w")
        style.layout("Custom.TCheckbutton", [
            ("Checkbutton.padding", {"sticky": "nswe", "children": [
                ("Custom.Check.indicator", {"side": "left", "sticky": ""}),
                ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                    ("Checkbutton.label", {"sticky": "nswe"})
                ]})
            ]})
        ])
        style.configure("Custom.TCheckbutton", background=P.CARD, foreground=P.FG,
                        padding=(1, 4), font=("Microsoft YaHei UI", -14))
        style.map("Custom.TCheckbutton",
                  background=[("active", P.CARD)],
                  foreground=[("disabled", P.FG_MUTED)])
    except Exception:
        pass                            # 自绘失败就退回默认指示器

    for name in ("TCheckbutton", "TRadiobutton"):
        style.configure(name, background=P.CARD, foreground=P.FG,
                        indicatorcolor=P.CARD_HI, focuscolor=P.ACCENT,
                        bordercolor=P.BORDER, padding=(2, 3))
        style.map(name,
                  background=[("active", P.CARD)],
                  foreground=[("active", P.FG), ("disabled", P.FG_MUTED)],
                  indicatorcolor=[("selected", P.ACCENT), ("pressed", P.ACCENT_D)])
    # 放在窗口底（非卡片）上的那批
    style.configure("Bg.TCheckbutton", background=P.BG, foreground=P.FG)
    style.map("Bg.TCheckbutton", background=[("active", P.BG)])

    # ---- 进度条
    style.configure("Horizontal.TProgressbar", background=P.ACCENT,
                    troughcolor="#333340", bordercolor=P.CARD_HI,
                    lightcolor=P.ACCENT, darkcolor=P.ACCENT,
                    thickness=10, troughrelief="flat")
    # 保留 ttk.Scale 的键盘和鼠标行为，用细轨与圆形手柄替换 clam 的条纹滑块。
    from PIL import Image, ImageDraw, ImageTk
    rail=Image.new("RGBA",(8,16))
    ImageDraw.Draw(rail).rounded_rectangle((0,6,7,9),2,fill="#5b5b6b")
    knob=Image.new("RGBA",(64,64))
    ImageDraw.Draw(knob).ellipse((4,4,59,59),fill=P.FG)
    app._scale_images=(ImageTk.PhotoImage(rail,master=app),
                       ImageTk.PhotoImage(knob.resize((16,16),Image.LANCZOS),master=app))
    style.element_create("Studio.trough","image",app._scale_images[0],border=(3,0),sticky="ew")
    style.element_create("Studio.slider","image",app._scale_images[1],sticky="")
    style.layout("Horizontal.TScale",[
        ("Studio.trough",{"sticky":"ew","children":[("Studio.slider",{"side":"left","sticky":""})]})
    ])

    # ---- 分隔条 / 滚动条
    style.configure("TPanedwindow", background=P.BG)
    style.configure("Sash", background=P.BORDER, gripcount=0, sashthickness=3)
    style.configure("TPanedwindow",background=P.BORDER)
    style.configure("Vertical.Sash",background=P.BORDER,sashthickness=3)
    style.configure("Horizontal.Sash",background=P.BORDER,sashthickness=3)
    style.configure("TScrollbar", background=P.CARD_HI, troughcolor=P.BG,
                    bordercolor=P.BG, arrowcolor=P.FG_DIM, borderwidth=0,
                    lightcolor=P.CARD_HI, darkcolor=P.CARD_HI)
    style.map("TScrollbar", background=[("active", P.CARD_HOV)])

    # ---- 原生滚动条（ScrolledText 内部用的是 tk.Scrollbar，不走 ttk）
    for opt, val in (("background", P.CARD_HI), ("troughColor", P.BG),
                     ("activeBackground", P.CARD_HOV), ("borderWidth", 0),
                     ("width", 10), ("highlightThickness", 0)):
        app.option_add("*Scrollbar." + opt, val)

    app.option_add("*TEntry.font", ("Microsoft YaHei UI", -14))
    app.option_add("*TSpinbox.font", ("Microsoft YaHei UI", -14))
    app.option_add("*TCombobox.font", ("Microsoft YaHei UI", -14))
    for name in ("TCombobox","TEntry","TSpinbox"):
        style.configure(name, bordercolor="#50515e", arrowsize=13, arrowcolor=P.FG_DIM,
                        background=P.CARD_HI, padding=(6,4))
    style.configure("Accent.TButton",foreground="#161320")
    style.map("Accent.TButton", foreground=[("disabled",P.FG_MUTED),
                                             ("pressed",P.FG),("active",P.FG)])
    style.configure("InspectorTitle.TLabel",foreground=P.FG,font=("Microsoft YaHei UI",-15,"bold"))
    style.configure("InspectorSection.TButton",anchor="w",background=P.CARD_HI,
                    foreground=P.FG,padding=(7,3),font=("Microsoft YaHei UI",-13,"bold"))
    style.configure("Project.TMenubutton",background=P.CARD_HI,foreground=P.FG,
                    padding=(8,5),font=("Microsoft YaHei UI",-13))
    style.configure("ExportScope.TFrame",background=P.CARD_HI)
    style.configure("ExportScope.TLabel",background=P.CARD_HI,foreground=P.FG_DIM)
    style.configure("ExportSummary.TLabel",background=P.CARD_HI,foreground=P.FG,
                    font=("Microsoft YaHei UI",-15,"bold"))
    style.configure("ExportScope.TCheckbutton",background=P.CARD_HI,foreground=P.FG)
    style.configure("Ghost.TButton", foreground=P.FG, padding=(9,6),font=("Microsoft YaHei UI",-14))
    style.configure("TScrollbar",arrowsize=9)
    style.layout("Vertical.TScrollbar",[("Vertical.Scrollbar.trough", {"sticky":"ns",
        "children":[("Vertical.Scrollbar.thumb", {"expand":1,"sticky":"nswe"})]})])
    # ---- 标题栏深色（Win10 1809+ / Win11）
    try:
        app.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(app.winfo_id())
        for attr in (20, 19):      # 20=DWMWA_USE_IMMERSIVE_DARK_MODE(Win11), 19=旧版
            val = wintypes.BOOL(1)
            r = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(val), ctypes.sizeof(val))
            if r == 0:
                break
    except Exception:
        pass
