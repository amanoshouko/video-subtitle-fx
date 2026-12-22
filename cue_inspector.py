"""当前字幕及多选字幕的属性面板。"""
import math
import tkinter as tk
from tkinter import colorchooser, simpledialog, ttk

import style_bank


TEXT_FIELDS = {"keyword": "强调词"}
NUMERIC_FIELDS = {
    "size": ("字号", 8, 400), "pos_x": ("横向位置", 0, 1), "pos_y": ("纵向位置", 0, 1),
    "spacing": ("字距 %", 0, 35), "slant": ("倾斜 %", -30, 30),
    "leading": ("行距 %", 100, 220), "angle": ("斜排角度", -45, 45),
    "opacity": ("不透明度 %", 0, 100), "enter_dur": ("入场秒数", 0, 3600),
    "exit_dur": ("退场秒数", 0, 3600), "write_dur": ("每字秒数", .05, 3600),
    "hold_time": ("整句最短停留", 0, 60), "cursor_width": ("光标粗细 %", 0, 25),
    "blink_hz": ("闪烁频率 Hz", 0, 5), "cut_interval": ("切字间隔", .05, 2),
    "cut_duration": ("动效秒数", 0, .5), "glow_strength": ("发光强度 %", 0, 100),
    "glow_range": ("发光范围 %", 0, 100),
}
SWITCHES = {
    "vertical": "竖排", "multiline": "自动分行", "natural": "自然运笔",
    "write_on": "逐笔书写", "cross_join": "跨字连笔", "kana": "缺字转假名", "rule": "装饰线",
}
COLORS = {"ink": "文字颜色", "accent": "强调颜色", "shade": "边缘颜色"}
FIELD_ORDER = (
    "font_label","size","ink","thickness","pos_x","pos_y","vertical","arrangement","angle",
    "spacing","leading","multiline","motion","enter_dur","exit_dur","out_motion",
    "hold_time","cursor_width","blink_hz","cut_mode","cut_interval","cut_fx",
    "cut_duration","glow_strength","glow_range","hand_style","write_on","write_dur",
    "natural","cross_join","texture","opacity","edge","shade","keyword","accent","kana","rule",
)


class CueInspector(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.lines = ()
        self.pending = None
        self.shared = None
        self.values = {}
        self.widgets = {}
        self.rows = {}
        self.labels = {}
        self.active_fields = ()
        choices = {
            "font_label": ("字体", tuple(name for name,_ in app.api.FONT_CHOICES)),
            "thickness": ("字重", tuple(app.api.THICKNESS)),
            "arrangement": ("排版", ("横排","斜排","自由")),
            "motion": ("入场", style_bank.MOTIONS+style_bank.LIVE_MOTIONS),
            "out_motion": ("退场", style_bank.EXITS),
            "texture": ("质感", style_bank.TEXTURES),
            "edge": ("边缘", ("无","柔影","描边")),
            "hand_style": ("手写幅度", tuple(app.api.HAND_STYLES)),
            "cut_mode": ("切字方式", style_bank.CUT_MODES),
            "cut_fx": ("切换动效", style_bank.CUT_EFFECTS),
        }
        self.title = ttk.Label(self, wraplength=220)
        self.title.pack(fill="x",pady=(0,5))
        bar = ttk.Frame(self)
        bar.pack(fill="x",pady=(0,4))
        self.card = ttk.Combobox(bar,state="readonly",values=("跟随全局",*app.api.PENS,*style_bank.CARDS))
        self.card.pack(side="left",fill="x",expand=True)
        self.card.bind("<<ComboboxSelected>>",self.choose)
        ttk.Button(bar,text="风格库",command=lambda:app.show_gallery(self.lines)).pack(side="right")
        bar = ttk.Frame(self)
        bar.pack(fill="x",pady=(0,5))
        self.lock = ttk.Button(bar,text="设为独立",command=lambda:app.apply_cue_style(lock=True))
        self.lock.pack(side="left")
        self.reset = ttk.Button(bar,text="重置",command=lambda:app.apply_cue_style(reset=True))
        self.reset.pack(side="left")
        self.presets = ttk.Button(bar,text="预设",command=self.preset_menu)
        self.presets.pack(side="left")
        self.share = ttk.Button(self,command=self.toggle_shared)
        self.share.pack(fill="x",pady=(0,4))
        self.beat = ttk.Button(self,text="逐字点拍本句",command=app.beat_current_chorus)
        self.times = ttk.Frame(self)
        self.time_values = {}
        for key,caption in (("start","开始 (秒)"),("end","结束 (秒)"),("duration","时长 (秒)")):
            ttk.Label(self.times,text=caption).pack(side="left",padx=(0,2))
            value = self.time_values[key] = tk.StringVar(self)
            entry = ttk.Entry(self.times,textvariable=value,width=7)
            entry.pack(side="left",padx=(0,3))
            entry.bind("<Return>",lambda event,k=key:self.change_time(k))
        self.fields = ttk.Frame(self)
        self.fields.pack(fill="x")
        for key in FIELD_ORDER:
            line = self.rows[key] = ttk.Frame(self.fields)
            var = self.values[key] = tk.StringVar(self)
            if key in choices:
                caption, options = choices[key]
                widget = ttk.Combobox(line,textvariable=var,values=options,state="readonly",width=12)
                widget.bind("<<ComboboxSelected>>",lambda event,k=key:self.changed(k))
            elif key in COLORS:
                caption = COLORS[key]
                widget = ttk.Button(line,textvariable=var,command=lambda k=key:self.color(k))
            elif key in SWITCHES:
                caption = SWITCHES[key]
                widget = ttk.Combobox(line,textvariable=var,values=("开","关"),state="readonly",width=12)
                widget.bind("<<ComboboxSelected>>",lambda event,k=key:self.changed(k))
            else:
                caption = NUMERIC_FIELDS[key][0] if key in NUMERIC_FIELDS else TEXT_FIELDS[key]
                widget = ttk.Entry(line,textvariable=var,width=14)
                widget.bind("<FocusIn>",lambda event,k=key:self.begin(k))
                widget.bind("<FocusOut>",lambda event,k=key:self.flush(k))
                widget.bind("<Return>",lambda event,k=key:self.confirm(k))
            self.widgets[key] = widget
            widget.bind("<Button-3>",lambda event,k=key:self.field_menu(event,k),add="+")
            self.labels[key] = ttk.Label(line,text=caption)
            self.labels[key].pack(side="left",padx=(0,5))
            widget.pack(side="right",fill="x",expand=True)

    def choose(self, event=None):
        card = self.card.get()
        self.app.apply_cue_style(card="" if card=="跟随全局" else card)

    def toggle_shared(self):
        self.flush()
        self.shared = None if self.shared else style_bank.LIVE_SECTIONS.get(self.card.get())
        self.app.refresh_cue_panel()

    def field_menu(self,event,key):
        if self.shared:
            return
        menu = tk.Menu(self,tearoff=False)
        menu.add_command(label="恢复该项的样式值",command=lambda:self.app.apply_cue_style(reset_key=key))
        menu.tk_popup(event.x_root,event.y_root)

    def preset_menu(self):
        if not self.lines:
            return
        self.flush()
        menu = tk.Menu(self,tearoff=False)
        if len(self.lines)==1:
            menu.add_command(label="将本句保存为预设",command=self.save_preset)
        try:
            presets = self.app.read_presets()
        except (OSError,ValueError,TypeError) as error:
            self.app.status.set(f"读取预设失败 · {error}")
            return
        for name,preset in presets.items():
            menu.add_command(label=name,command=lambda p=preset:self.app.apply_cue_preset(p))
        menu.tk_popup(self.presets.winfo_rootx(),self.presets.winfo_rooty()+self.presets.winfo_height())

    def save_preset(self):
        from editor import STYLE_KEYS, write_json
        name = simpledialog.askstring("本句预设","预设名称",parent=self)
        if not name or not name.strip():
            return
        name = name.strip()
        app = self.app
        try:
            presets = app.read_presets()
            if name in presets:
                app.status.set("这个预设名已存在，请使用其他名称")
                return
            rows = app.api.scan_lyric_lines(app.lyric.get("1.0","end-1c"))
            selected = next((r for r in rows if r["line"] in self.lines),None)
            if selected is None:
                return
            state = app.cue_style(selected)
            presets[name] = {k:state[k] for k in STYLE_KEYS+("ink","accent")}
            write_json(app.preset_path,presets)
            app.preset_combo.configure(values=list(presets))
            app.status.set(f"已保存预设 · {name}")
        except (OSError,ValueError,TypeError) as error:
            app.status.set(f"保存预设失败 · {error}")

    def write_fields(self, fields, lines=None):
        if self.shared:
            self.app.edit_shared_profile(self.shared,fields)
        else:
            self.app.apply_cue_style(fields=fields,lines=lines)

    def begin(self, key):
        self.pending = key,self.lines,self.values[key].get()

    def confirm(self,key):
        self.flush(key)
        self.begin(key)
        return "break"

    def flush(self, key=None):
        if self.pending and (key is None or self.pending[0] == key):
            field, lines, original = self.pending
            self.pending = None
            if original != self.values[field].get():
                self.changed(field,lines)

    def changed(self, key, lines=None):
        value = self.values[key].get()
        if key in NUMERIC_FIELDS:
            _,low,high = NUMERIC_FIELDS[key]
            if key=="size" and self.big:
                high = 90
            try:
                number = float(value)
                if not math.isfinite(number) or not low<=number<=high or (key=="size" and not number.is_integer()):
                    raise ValueError
                if key=="size":
                    value = str(int(number))
            except ValueError:
                self.app.refresh_cue_panel()
                self.app.status.set(f"{self.labels[key].cget('text')}须在 {low:g} 至 {high:g} 之间")
                return
        elif key in SWITCHES:
            value = value=="开"
        self.write_fields({key:value},lines)

    def color(self,key):
        value = self.values[key].get()
        _, chosen = colorchooser.askcolor(value if value.startswith("#") else "#ffffff",parent=self)
        if chosen:
            value = chosen if key=="shade" else list(bytes.fromhex(chosen[1:]))
            self.write_fields({key:value})

    def change_time(self,key):
        if len(self.lines)!=1:
            return "break"
        app = self.app
        index = next((i for i,s in enumerate(app.segs) if s["_line"]==self.lines[0]),None)
        if index is None:
            return "break"
        try:
            value = float(self.time_values[key].get())
            if not math.isfinite(value) or value<0:
                raise ValueError
        except ValueError:
            app.refresh_cue_panel()
            app.status.set("请输入有效的时间秒数")
            return "break"
        if key=="duration":
            value += app.segs[index]["t0"]
        app.trim_cue(index,"start" if key=="start" else "end",value)
        return "break"

    def display(self, rows, data):
        app = self.app
        lines = tuple(r["line"] for r in rows)
        if self.lines != lines:
            self.shared = None
        self.lines = lines
        if not rows:
            self.title.configure(text="选中歌词或时间轴字幕块")
            self.card.set("")
            states = []
        else:
            self.title.configure(text=f"第 {rows[0]['line']} 行 · {rows[0]['text'][:24]}" if len(rows)==1
                                 else f"已选 {len(rows)} 句")
            cards = {data.get(str(r["line"]),{}).get("card") or style_bank.LIVE_CARDS.get(r["style"],r["style"])
                     or "跟随全局" for r in rows}
            self.card.set(next(iter(cards)) if len(cards)==1 else "混合")
            states = [app.cue_style(r,data.get(str(r["line"]),{})) for r in rows]
        section = style_bank.LIVE_SECTIONS.get(self.card.get())
        if self.shared:
            section = self.shared
            self.title.configure(text=f"共享样式 · 盗作 Live {section}")
            base = app.style_state()
            states = [{**base,**(app.live_profiles(base).get(section) or
                                 style_bank.patch(style_bank.LIVE_CARDS[section],app.api))}]
        self.share.configure(text="返回本句" if self.shared else f"编辑共享{section or ''}样式",
                             state="normal" if section else "disabled")
        self.card.configure(state="readonly" if rows and not self.shared else "disabled")
        for button in (self.lock,self.reset,self.presets):
            button.configure(state="normal" if rows and not self.shared else "disabled")
        motions = {s["motion"] for s in states}
        styles = {s["style"] for s in states}
        self.big = motions=={"大字"}
        self.labels["size"].configure(text="字号 %" if self.big else "字号 px")
        show = set(FIELD_ORDER) if states else set()
        if "打字" not in motions:
            show -= {"hold_time","cursor_width","blink_hz"}
        if "大字" not in motions:
            show -= {"cut_mode","cut_interval","cut_fx","cut_duration","glow_strength","glow_range"}
        if "D" not in styles:
            show -= {"hand_style","write_on","cross_join","natural","write_dur"}
        if not styles.intersection(("A","B","C")):
            show.discard("rule")
        if "大字" in motions and len(motions)>1:
            show.discard("size")  # 百分比与像素不能混改。
        if len(rows)==1 and not self.shared and self.big and states[0]["cut_mode"]=="逐字打点":
            self.beat.pack(fill="x",before=self.fields,pady=4)
        else:
            self.beat.pack_forget()
        timed = next((s for s in app.segs if len(lines)==1 and s["_line"]==lines[0]),None)
        if timed and not self.shared:
            self.times.pack(fill="x",before=self.fields,pady=4)
            for key,value in (("start",timed["t0"]),("end",timed["t0"]+timed["dur"]),
                              ("duration",timed["dur"])):
                self.time_values[key].set(f"{value:.3f}")
        else:
            self.times.pack_forget()
        visible = tuple(k for k in FIELD_ORDER if k in show)
        if visible != self.active_fields:
            for k in self.active_fields:
                self.rows[k].pack_forget()
            for k in visible:
                self.rows[k].pack(fill="x",pady=2)
            self.active_fields = visible
        for key in visible:
            if self.pending and self.pending[:2] == (key,self.lines):
                continue
            values = [state[key] for state in states]
            value = values[0]
            if any(v!=value for v in values[1:]):
                value = "混合"
            elif key in ("ink","accent"):
                value = "#%02x%02x%02x" % tuple(value)
            elif key in SWITCHES:
                value = "开" if value else "关"
            self.values[key].set(value)
