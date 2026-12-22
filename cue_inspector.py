"""当前字幕及多选字幕的属性面板。"""
import math
import tkinter as tk
from tkinter import colorchooser, ttk

import style_bank


TEXT_FIELDS = {"keyword": "强调词"}
NUMERIC_FIELDS = {
    "size": ("字号", 8, 400), "pos_x": ("横向位置", 0, 1), "pos_y": ("纵向位置", 0, 1),
    "spacing": ("字距 %", 0, 35), "slant": ("倾斜 %", -30, 30),
    "leading": ("行距 %", 100, 220), "angle": ("斜排角度", -45, 45),
    "rotation": ("整句旋转 °", -180, 180),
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
    "font_label","size","ink","thickness","pos_x","pos_y","rotation","vertical","arrangement","angle",
    "spacing","leading","multiline","motion","enter_dur","exit_dur","out_motion",
    "hold_time","cursor_width","blink_hz","cut_mode","cut_interval","cut_fx",
    "cut_duration","glow_strength","glow_range","hand_style","write_on","write_dur",
    "natural","cross_join","texture","opacity","edge","shade","keyword","accent","kana","rule",
)
PRIORITY = {
    "大字": ("cut_mode","size","ink","cut_fx","cut_interval","cut_duration","glow_strength","glow_range"),
    "打字": ("enter_dur","size","ink","hold_time","cursor_width","blink_hz","out_motion"),
    "手写": ("write_on","size","ink","write_dur","natural","cross_join","hand_style","texture"),
}
GROUPS = (
    ("常用",("font_label","size","ink")),
    ("字体与位置",("font_label","size","ink","thickness","hand_style","pos_x","pos_y","rotation","vertical","arrangement")),
    ("动效",("motion","enter_dur","exit_dur","out_motion","hold_time","cursor_width","blink_hz","cut_mode",
             "cut_interval","cut_fx","cut_duration","hand_style","write_on","write_dur","natural","cross_join")),
    ("精细调整",FIELD_ORDER),
)


class CueInspector(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent,padding=(10,8))
        self.app = app
        self.lines = ()
        self.pending = None
        self.pending_time = None
        self.shared = None
        self.values = {}
        self.widgets = {}
        self.rows = {}
        self.labels = {}
        self.field_reset = {}
        self.active_fields = ()
        self.sections = {}
        self.section_rows = {}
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
        self.title = ttk.Label(self,style="InspectorTitle.TLabel",wraplength=250)
        self.title.pack(fill="x",pady=(0,5))
        bar = ttk.Frame(self)
        bar.pack(fill="x",pady=(0,4))
        self.card = ttk.Combobox(bar,state="readonly",values=("跟随全局",*app.api.PENS,*style_bank.CARDS))
        self.card.pack(side="left",fill="x",expand=True)
        self.card.bind("<<ComboboxSelected>>",self.choose)
        self.gallery = ttk.Button(bar,text="风格库",command=lambda:app.show_gallery(self.lines))
        self.gallery.pack(side="right")
        bar = ttk.Frame(self)
        bar.pack(fill="x",pady=(0,5))
        self.lock = ttk.Button(bar,text="设为独立",command=lambda:app.apply_cue_style(lock=True))
        self.lock.pack(side="left")
        self.reset = ttk.Button(bar,text="重置覆盖",command=lambda:app.apply_cue_style(reset=True))
        self.reset.pack(side="left")
        self.presets = ttk.Button(bar,text="我的预设",command=lambda:app.manage_style_presets(self.lines))
        self.presets.pack(side="left")
        self.share = ttk.Button(self,command=self.toggle_shared)
        self.share.pack(fill="x",pady=(0,4))
        self.beat = ttk.Button(self,text="逐字点拍本句",command=app.beat_current_chorus)
        self.times = ttk.Frame(self)
        self.times.columnconfigure((1,3),weight=1)
        self.time_values = {}
        self.time_entries = {}
        for i,(key,caption) in enumerate((("start","开始"),("end","结束"),("duration","时长 (秒)"))):
            row,col = divmod(i,2)
            ttk.Label(self.times,text=caption).grid(row=row,column=col*2,sticky="w",padx=(0,4),pady=2)
            value = self.time_values[key] = tk.StringVar(self)
            entry = self.time_entries[key] = ttk.Entry(self.times,textvariable=value,width=7)
            entry.grid(row=row,column=col*2+1,sticky="ew",padx=(0,5),pady=2)
            entry.bind("<FocusIn>",lambda event,k=key:self.begin_time(k))
            entry.bind("<FocusOut>",lambda event,k=key:self.flush_time(k))
            entry.bind("<Return>",lambda event,k=key:self.confirm_time(k))
        self.locate = ttk.Button(self.times,text="定位本句",command=app.locate_cue)
        self.locate.grid(row=1,column=2,columnspan=2,sticky="e",pady=2)
        self.fields = ttk.Frame(self)
        self.fields.pack(fill="x")
        for title,_ in GROUPS:
            self.sections[title] = ttk.Button(self.fields,style="InspectorSection.TButton",
                                             command=lambda name=title:self.toggle_section(name))
        self.collapsed = {"动效","精细调整"}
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
            self.field_reset[key] = ttk.Button(line,text="↶",width=2,
                command=lambda k=key:self.app.apply_cue_style(reset_key=k))
            widget.pack(side="right",fill="x",expand=True)

    def choose(self, event=None):
        card = self.card.get()
        self.app.apply_cue_style(card="" if card=="跟随全局" else card)

    def toggle_shared(self):
        self.flush()
        self.shared = None if self.shared else style_bank.LIVE_SECTIONS.get(self.card.get())
        self.app.refresh_cue_panel()
        self.app.refresh_preview()

    def toggle_section(self,name):
        self.flush()
        if name in self.collapsed:
            self.collapsed.remove(name)
        else:
            self.collapsed.add(name)
        self.layout_sections()

    def layout_sections(self):
        for widget in (*self.sections.values(),*self.rows.values()):
            widget.pack_forget()
        for title,keys in self.section_rows.items():
            header = self.sections[title]
            header.configure(text=("▸ " if title in self.collapsed else "▾ ")+title)
            header.pack(fill="x",pady=(5,2))
            if title not in self.collapsed:
                for key in keys:
                    self.rows[key].pack(fill="x",pady=1)

    def field_menu(self,event,key):
        if self.shared:
            return
        menu = tk.Menu(self,tearoff=False)
        menu.add_command(label="恢复该项的样式值",command=lambda:self.app.apply_cue_style(reset_key=key))
        menu.tk_popup(event.x_root,event.y_root)

    def write_fields(self, fields, lines=None):
        fields = {key:value for key,value in fields.items()
                  if key in self.active_fields or (key in ("size","out_motion") and "motion" in fields)}
        if not fields:
            return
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
        if key is None:
            self.flush_time()
        if self.pending and (key is None or self.pending[0] == key):
            field, lines, original = self.pending
            self.pending = None
            if original != self.values[field].get():
                self.changed(field,lines)

    def changed(self, key, lines=None):
        if key not in self.active_fields:
            return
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
        fields = {key:value}
        if key=="motion":
            if not self.shared:
                selected = set(self.lines if lines is None else lines)
                per_line = {r["line"]:self.motion_fields(self.app.cue_style(r),value)
                            for r in self.app.rows if r["line"] in selected}
                self.app.apply_cue_style(lines=selected,per_line=per_line)
                return
            fields = self.motion_fields({"motion":"大字" if self.big else "",
                                         "out_motion":self.values["out_motion"].get()},value)
        self.write_fields(fields,lines)

    @staticmethod
    def motion_fields(state,motion):
        fields = {"motion":motion}
        if (motion=="大字")!=(state["motion"]=="大字"):
            fields["size"] = "72" if motion=="大字" else "96"
        if motion=="大字":
            fields["out_motion"] = "切出"
        elif state["out_motion"]=="退格" and motion!="打字":
            fields["out_motion"] = "淡出"
        return fields

    def color(self,key):
        value = self.values[key].get()
        _, chosen = colorchooser.askcolor(value if value.startswith("#") else "#ffffff",parent=self)
        if chosen:
            value = chosen if key=="shade" else list(bytes.fromhex(chosen[1:]))
            self.write_fields({key:value})

    def change_time(self,key):
        if len(self.lines)!=1 or self.shared or self.app.beat_mode:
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

    def begin_time(self,key):
        self.pending_time = key,self.lines,self.time_values[key].get()

    def flush_time(self,key=None):
        pending = self.pending_time
        if pending is not None and (key is None or pending[0]==key):
            field,lines,initial = pending
            self.pending_time = None
            if lines==self.lines and initial!=self.time_values[field].get():
                self.change_time(field)

    def confirm_time(self,key):
        if self.pending_time:
            self.flush_time(key)
        else:
            self.change_time(key)
        self.begin_time(key)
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
            self.title.configure(text=f"本句 · 第 {rows[0]['line']} 行 · {rows[0]['text'][:24]}" if len(rows)==1
                                 else f"已选 {len(rows)} 句")
            cards = set()
            for r in rows:
                entry = data.get(str(r["line"]),{})
                if entry.get("preset_name"):
                    cards.add("预设 · "+entry["preset_name"])
                else:
                    cards.add(style_bank.card_name(entry) or style_bank.LIVE_CARDS.get(r["style"],r["style"]) or "跟随全局")
            self.card.set(next(iter(cards)) if len(cards)==1 else "混合")
            states = [app.cue_style(r,data.get(str(r["line"]),{})) for r in rows]
        section = style_bank.LIVE_SECTIONS.get(self.card.get())
        if self.shared:
            section = self.shared
            count = sum((style_bank.card_name(data.get(str(r["line"]),{}))==style_bank.LIVE_CARDS[section]
                         or (not style_bank.card_name(data.get(str(r["line"]),{})) and r["style"]==section))
                        for r in app.rows)
            self.title.configure(text=f"共享样式 · 盗作 Live {section} · {count} 句")
            base = app.style_state()
            states = [{**base,**(app.live_profiles(base).get(section) or
                                 style_bank.patch(style_bank.LIVE_CARDS[section],app.api))}]
        self.share.configure(text="返回本句" if self.shared else f"编辑共享{section or ''}样式",
                             state="normal" if section else "disabled")
        self.card.configure(state="readonly" if rows and not self.shared else "disabled")
        for button in (self.lock,self.reset,self.presets,self.gallery):
            button.configure(state="normal" if rows and not self.shared else "disabled")
        motions = {s["motion"] for s in states}
        styles = {s["style"] for s in states}
        self.big = motions=={"大字"}
        self.mixed_size = "大字" in motions and not self.big
        self.labels["size"].configure(text="字号 %" if self.big else "字号 px")
        show = set(FIELD_ORDER) if states else set()
        for key, choices in (("motion",style_bank.motion_choices),("out_motion",style_bank.exit_choices)):
            if states:
                common = tuple(option for option in choices(states[0]) if all(option in choices(s) for s in states[1:]))
                self.widgets[key].configure(values=common,state="readonly" if common else "disabled")
                if not common:
                    show.discard(key)
        if motions!={"打字"}:
            show -= {"hold_time","cursor_width","blink_hz"}
        if not self.big:
            show -= {"cut_mode","cut_interval","cut_fx","cut_duration","glow_strength","glow_range"}
        if styles!={"D"}:
            show -= {"hand_style","write_on","cross_join","natural","write_dur"}
        if not styles or not styles.issubset(("A","B","C")):
            show.discard("rule")
        if self.mixed_size:
            show.discard("size")  # 百分比与像素不能混改。
        if "大字" in motions:
            show -= {"vertical","arrangement","angle","slant","leading","multiline","spacing"}
        if len(rows)==1 and not self.shared and self.big and states[0]["cut_mode"]=="逐字打点":
            self.beat.pack(fill="x",before=self.fields,pady=4)
        else:
            self.beat.pack_forget()
        timed = next((s for s in app.segs if len(lines)==1 and s["_line"]==lines[0]),None)
        if timed and not self.shared:
            self.times.pack(fill="x",before=self.fields,pady=4)
            for key,value in (("start",timed["t0"]),("end",timed["t0"]+timed["dur"]),
                              ("duration",timed["dur"])):
                if not self.pending_time or self.pending_time[:2]!=(key,lines):
                    self.time_values[key].set(f"{value:.3f}")
        else:
            self.times.pack_forget()
        mode = next(iter(motions)) if len(motions)==1 else None
        priority = PRIORITY.get(mode,PRIORITY["手写"] if styles=={"D"} else GROUPS[0][1])
        # 常用组只放首屏操作，其余相关参数仍可在各组展开。
        remaining = set(show)
        sections = {}
        for title,keys in GROUPS:
            group = tuple(k for k in (priority[:4] if title=="常用" else keys) if k in remaining)
            if group:
                sections[title] = group
                remaining.difference_update(group)
        if sections!=self.section_rows:
            self.section_rows = sections
            self.layout_sections()
        self.active_fields = visible = tuple(k for group in sections.values() for k in group)
        for key in visible:
            reset = self.field_reset[key]
            if not self.shared and any(key in data.get(str(line),{}).get("fields",{}) for line in lines):
                reset.pack(side="right",before=self.widgets[key])
            else:
                reset.pack_forget()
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
