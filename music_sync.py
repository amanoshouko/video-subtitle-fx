"""歌曲标记、工作区间与时间轴导航，时间统一使用素材秒数。"""
import math
import tkinter as tk
from tkinter import simpledialog, ttk

import style_bank
from theme import Palette as P


MARKER_LABELS = ("前奏","主歌","副歌","间奏","桥段","尾奏")
MARKER_COLOR = {"前奏":"#79b3d7","主歌":"#74b6ad","副歌":"#e7a76f","间奏":"#9fa7b8",
                "桥段":"#bc97dd","尾奏":"#9fa7b8"}


def validate_music(data):
    """读取旧工程时，缺少此字段表示从空时间轴标记开始。"""
    if not isinstance(data,dict):
        raise ValueError("歌曲标记或区间格式无效")
    markers, bounds = data.get("markers",[]), data.get("range",[None,None])
    def valid_time(value):
        return type(value) in (int,float) and math.isfinite(value) and value>=0
    if (not isinstance(markers,list) or not isinstance(bounds,list) or len(bounds)!=2
            or any(v is not None and not valid_time(v) for v in bounds)):
        raise ValueError("区间起止时间无效")
    if all(v is not None for v in bounds) and bounds[1]<=bounds[0]:
        raise ValueError("区间结束必须晚于开始")
    times = set()
    for mark in markers:
        if (not isinstance(mark,dict) or not valid_time(mark.get("time"))
                or not isinstance(mark.get("label"),str) or not mark["label"].strip()
                or len(mark["label"])>48 or any(c in mark["label"] for c in "\n\r")):
            raise ValueError("歌曲标记无效")
        if mark["time"] in times:
            raise ValueError("歌曲标记的时间重复")
        times.add(mark["time"])


class MusicSyncMixin:
    def build_music_tools(self,parent):
        self.song_markers = []
        self.work_range = (None,None)
        self.loop_region = tk.BooleanVar(self,value=False)
        self.export_region = tk.BooleanVar(self,value=False)
        self.range_label = tk.StringVar(self,value="未设区间")
        self.marker_hits = []
        marks = ttk.Menubutton(parent,text="段落",takefocus=True)
        region = ttk.Menubutton(parent,text="区间",takefocus=True)
        for widget in (marks,region):
            widget.pack(side="left")
        self.marker_menu = tk.Menu(marks,tearoff=False,postcommand=self.populate_markers)
        self.range_menu = tk.Menu(region,tearoff=False,postcommand=self.populate_range_menu)
        marks.configure(menu=self.marker_menu)
        region.configure(menu=self.range_menu)

    def music_snapshot(self):
        if self.song_markers or any(t is not None for t in self.work_range):
            return {"markers":[dict(mark) for mark in self.song_markers],"range":list(self.work_range)}
        return {}

    def restore_music(self,state):
        self.song_markers = sorted((dict(mark) for mark in state.get("markers",[])),key=lambda mark:mark["time"])
        self.work_range = tuple(state.get("range",(None,None)))
        self.update_range_label()

    def populate_markers(self):
        menu = self.marker_menu
        menu.delete(0,"end")
        for label in MARKER_LABELS:
            menu.add_command(label=f"添加{label}",command=lambda name=label:self.add_marker(name))
        menu.add_command(label="添加自定义标记…",command=self.ask_marker)
        if self.song_markers:
            menu.add_separator()
        for mark in self.song_markers:
            time = mark["time"]
            menu.add_command(label=f'{self.api.fmt_mmss(time)}  {mark["label"]}',
                             command=lambda t=time:self.seek(t,select=False))

    def populate_range_menu(self):
        menu = self.range_menu
        menu.delete(0,"end")
        menu.add_command(label=self.range_label.get(),state="disabled")
        menu.add_separator()
        menu.add_command(label="播放头设为入点 (I)",command=lambda:self.set_range_point(0))
        menu.add_command(label="播放头设为出点 (O)",command=lambda:self.set_range_point(1))
        menu.add_command(label="从所选字幕设置区间",command=self.range_from_cues)
        menu.add_separator()
        valid = "normal" if self.range_bounds() else "disabled"
        menu.add_checkbutton(label="循环区间",variable=self.loop_region,command=self.change_region_loop,state=valid)
        menu.add_command(label="导出区间…",command=self.show_range_export,state=valid)
        menu.add_command(label="复制区间字幕",command=self.copy_range_cues,state=valid)
        menu.add_command(label="拉伸并粘贴到区间…",command=self.fit_paste_range,
                         state=valid if getattr(self,"_copied_cues",None) else "disabled")
        menu.add_command(label="清除区间",command=lambda:self.set_work_range(None,None))

    def frame_time(self,t,*,edge=None):
        fps = max(1.,self.info["fps"])
        position = max(0.,t)*fps
        if edge=="start":
            frame = math.floor(position+1e-7)
        elif edge=="end":
            frame = math.ceil(position-1e-7)
        else:
            frame = round(position)
        if self.info["dur"]:
            # MKV duration may be rounded to milliseconds, slightly below EOF.
            frame = min(frame,round(self.info["dur"]*fps))
        return frame/fps

    def range_bounds(self):
        start,end = self.work_range
        if start is None or end is None:
            return None
        start,end = self.frame_time(start),self.frame_time(end)
        return (start,end) if end>start else None

    def update_range_label(self):
        fmt = self.api.fmt_mmss
        bounds = self.range_bounds()
        if bounds:
            start,end = bounds
            self.range_label.set(f"{fmt(start)} – {fmt(end)}  ·  {end-start:.2f} 秒")
        else:
            labels = ["入点 "+fmt(self.work_range[0]) if self.work_range[0] is not None else "",
                      "出点 "+fmt(self.work_range[1]) if self.work_range[1] is not None else ""]
            self.range_label.set(" ".join(p for p in labels if p) or "未设区间")
            self.loop_region.set(False)
            self.export_region.set(False)
        if hasattr(self,"range_export_check"):
            self.range_export_check.configure(state="normal" if bounds else "disabled")
            self.update_export_scope()

    def set_work_range(self,start,end):
        if self.beat_mode:
            return "break"
        new = tuple(self.frame_time(t) if t is not None else None for t in (start,end))
        if all(t is not None for t in new) and new[1]<=new[0]:
            self.status.set("入点与出点至少相隔一帧")
            return "break"
        if new==self.work_range:
            return "break"
        self.cue_panel.flush()
        self.preview_stop()
        self.commit_edit()
        self.work_range = new
        self.update_range_label()
        self.commit_edit()
        self._tl_redraw()
        return "break"

    def set_range_point(self,index):
        bounds = list(self.work_range)
        bounds[index] = self.playhead
        return self.set_work_range(*bounds)

    def range_from_cues(self):
        cues = [s for s in self.segs if s["_line"] in self.selected_lines]
        if cues:
            start = self.frame_time(min(s["t0"] for s in cues),edge="start")
            end = self.frame_time(max(s["t0"]+s["dur"] for s in cues),edge="end")
            return self.set_work_range(start,end)
        self.status.set("请先选择已定时的字幕")
        return "break"

    def change_region_loop(self):
        if self.loop_region.get():
            self.loop_line.set(False)
        if self._pv_playing:
            self._loop_range = self.loop_bounds()
            if self._loop_range and not self._loop_range[0]<=self.playhead<self._loop_range[1]:
                self.preview_play(self._loop_range[0],repeat=True)
        self.status.set("循环区间" if self.loop_region.get() else "连续播放")

    def show_range_export(self):
        if self.range_bounds():
            self.show_export(region=True)

    def add_marker(self,label,point=None):
        if self.beat_mode:
            return False
        time = round(self.frame_time(self.playhead if point is None else point),6)
        return self.store_marker(label,time)

    def store_marker(self,label,time):
        label = " ".join(label.split())[:48].strip()
        if not label:
            return False
        mark = dict(time=time,label=label)
        if mark in self.song_markers:
            return False
        self.commit_edit()
        self.song_markers = sorted([m for m in self.song_markers if m["time"]!=time]+[mark],
                                   key=lambda m:m["time"])
        self.commit_edit()
        self._tl_redraw()
        return True

    def ask_marker(self,time=None,initial=""):
        if self.beat_mode:
            return
        point = self.playhead if time is None else time
        self.preview_stop()
        label = simpledialog.askstring("歌曲段落标记","段落名称",initialvalue=initial,parent=self)
        if label:
            if time is not None and any(m["time"]==time for m in self.song_markers):
                self.store_marker(label,time)
            else:
                self.add_marker(label,point)

    def delete_marker(self,time):
        if self.beat_mode or not any(m["time"]==time for m in self.song_markers):
            return
        self.commit_edit()
        self.song_markers = [m for m in self.song_markers if m["time"]!=time]
        self.commit_edit()
        self._tl_redraw()

    def marker_at(self,x,y):
        if y<19:
            hits = [mark for left,right,mark in self.marker_hits if left<=x<=right]
            return min(hits,key=lambda mark:abs(x-self._x(mark["time"])),default=None)

    def draw_music_ruler(self,canvas,width):
        self.marker_hits = []
        g = self.gutter
        for point in (self.work_range[0],self.work_range[1]):
            if point is not None:
                x = self._x(point)
                if g<=x<width:
                    canvas.create_line(x,19,x,canvas.winfo_height(),fill="#6baabf",dash=(3,4))
        bounds = self.range_bounds()
        if bounds:
            x1,x2 = max(g,self._x(bounds[0])),min(width,self._x(bounds[1]))
            if x1<x2:
                canvas.create_rectangle(x1,20,x2,self.rule_h-1,fill="#31505c",outline="#6baabf")
        last_right = g
        for mark in self.song_markers:
            x = self._x(mark["time"])
            if not g<=x<width:
                continue
            accent = MARKER_COLOR.get(mark["label"],"#a3a0ff")
            canvas.create_line(x,2,x,self.rule_h-2,fill=accent)
            if x>=last_right:
                text = mark["label"][:9]
                item = canvas.create_text(x+4,9,text=text,fill=accent,anchor="w",
                                          font=("Microsoft YaHei UI",-12))
                bbox = canvas.bbox(item)
                last_right = min(x+120,bbox[2]+4) if bbox else x+8
                self.marker_hits.append((x,last_right,mark))
            else:
                self.marker_hits.append((x-2,x+2,mark))
