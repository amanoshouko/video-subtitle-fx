"""基于原文行号的时间轴。波形由随附 ffmpeg 以 10 ms 为单位提取。"""
import math
from copy import deepcopy
import subprocess
import threading
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
import numpy as np
from PIL import Image,ImageDraw,ImageTk
from music_sync import MusicSyncMixin
from theme import Palette as P


def peaks(ffmpeg,path,flags,cancel):
    parts=[]
    with subprocess.Popen([ffmpeg,"-nostdin","-v","error","-i",path,"-vn","-ac","1",
                           "-ar","8000","-f","s16le","-"],creationflags=flags,
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as proc:
        while True:
            if cancel.is_set():
                proc.kill()
                return None
            data=proc.stdout.read(160*500)
            if not data:
                break
            samples=np.frombuffer(data,"<i2").astype(np.float32)
            if len(samples)%80:
                samples=np.pad(samples,(0,80-len(samples)%80))
            parts.append(np.abs(samples.reshape(-1,80)).max(axis=1))
        if parts and not proc.wait():
            wave=np.concatenate(parts)
            return wave/max(1,wave.max())


class TimelineMixin(MusicSyncMixin):
    start_sec=0.
    wave=None
    wave_cancel=None
    wave_msg="选择视频后显示波形"
    gutter=88
    gesture=None

    def build_tracks(self):
        from studio import row,label,button,divider
        f=row(self.tracks,10,4)
        button(f,"分割",self.split_clip,"split")
        button(f,"添加字幕",self.insert_at_playhead)
        button(f,"删除",self.delete_cues)
        self.snap=False
        self.snap_btn=button(f,"吸附",self.toggle_snap,"snap")
        button(f,"自动对齐",self.align_clip,"align")
        self.build_music_tools(f)
        button(f,"",lambda:self.zoom_by(1),"plus","right")
        self.zoom=tk.DoubleVar(value=4)
        ttk.Scale(f,from_=0,to=8,length=122,variable=self.zoom,command=self.change_zoom).pack(side="right")
        button(f,"",lambda:self.zoom_by(-1),"minus","right")
        status_bar=row(self.tracks,12,2,side="bottom")
        self.timeline_status=label(status_bar,"",textvariable=self.status,style="Hint.TLabel")
        divider(self.tracks)
        self.scroll=ttk.Scrollbar(self.tracks,orient="horizontal",command=self.scroll_track)
        self.scroll.pack(side="bottom",fill="x")
        self.timeline=tk.Canvas(self.tracks,bg=P.BG,width=1,height=1,highlightthickness=0,cursor="crosshair")
        self.timeline.pack(fill="both",expand=True)
        self.timeline.bind("<MouseWheel>",lambda e:self.scroll_track("scroll",-int(e.delta/120),"units"))
        self.timeline.bind("<Control-MouseWheel>",lambda e:self.zoom_by(1 if e.delta>0 else -1))
        self.timeline.bind("<Delete>",lambda e:self.delete_cues())
        self.timeline.bind("<Control-c>",self.copy_cues)
        self.timeline.bind("<Control-v>",lambda e:self.paste_cues())
        self.timeline.bind("<Escape>",self.cancel_timeline_drag)
        self.timeline.bind("<Motion>",self.timeline_hover)
        self.timeline.bind("<Button-3>",self.timeline_menu)
        self.timeline.bind("<KeyPress-i>",lambda e:self.set_range_point(0))
        self.timeline.bind("<KeyPress-o>",lambda e:self.set_range_point(1))
        self.timeline.bind("<KeyPress-m>",lambda e:self.ask_marker())

    def stop_wave(self):
        if self.wave_cancel:
            self.wave_cancel.set()
        self.wave_cancel=None
        self.wave=None
        self.wave_msg="选择视频后显示波形"

    def load_wave(self,path):
        self.stop_wave()
        token=self.wave_cancel=threading.Event()
        self.wave_msg="正在读取音轨…"
        ffmpeg=self.api.find_tool("ffmpeg")
        flags=self.api.CREATE_NO_WINDOW
        q=self._q
        def work():
            try:
                data=peaks(ffmpeg,path,flags,token) if ffmpeg else None
            except OSError:
                data=None
            if not token.is_set():
                q.put(("wave",token,data))
        threading.Thread(target=work,daemon=True).start()

    def offset_value(self):
        try:
            v=float(self.offset.get())
            if math.isfinite(v):
                return v
        except ValueError:
            pass
        return 0.

    @property
    def span(self):
        return 2**(8-self.zoom.get())

    def duration(self):
        return max(self.info["dur"],max((s["t0"]+s["dur"] for s in self.segs),default=0),
                   max((m["time"] for m in self.song_markers),default=0),self.work_range[1] or 0,.1)

    def scroll_track(self,kind,n,unit=None):
        delta=self.span*(.8 if unit=="pages" else .08)
        self.start_sec=float(n)*self.duration() if kind=="moveto" else self.start_sec+int(n)*delta
        self._tl_redraw()

    def zoom_by(self,d):
        self.zoom.set(max(0,min(8,self.zoom.get()+d)))
        self.change_zoom()

    def change_zoom(self,*_):
        self.start_sec=self.playhead-self.span*.33
        self._tl_redraw()

    def toggle_snap(self):
        self.snap=not self.snap
        self.snap_btn.configure(style="Accent.TButton" if self.snap else "Ghost.TButton")

    def _tl_at(self,x):
        return max(0,min(self.duration(),self.start_sec+(x-self.gutter)/self.pps))

    @property
    def pps(self):
        return max(1,self.timeline.winfo_width()-self.gutter)/self.span

    def _x(self,t):
        return self.gutter+(t-self.start_sec)*self.pps

    def _tl_redraw(self,*_):
        c=self.timeline
        w,h=c.winfo_width(),c.winfo_height()
        if w<120 or h<48:
            return
        d=self.duration()
        start=self.start_sec=max(0,min(self.start_sec,d-self.span))
        self.scroll.set(start/d,min(1,(start+self.span)/d))
        g=self.gutter
        c.delete("all")
        self.rule_h=r=min(43,max(31,h//4))
        self.audio_y=a=(h+r)//2
        c.create_rectangle(g,a,w,h,fill="#222232",width=0)
        if self.wave is not None:
            im=Image.new("RGB",(w-g,h-a),"#222232")
            pen=ImageDraw.Draw(im)
            mid=(h-a)//2
            ii=np.floor(np.linspace(start,start+self.span,w-g+1)*100).astype(int)
            for x,(lo,hi) in enumerate(zip(ii,ii[1:])):
                if lo>=len(self.wave):
                    break
                v=max(1,int(mid*.94*float(self.wave[lo:max(lo+1,hi)].max())**1.1))
                pen.line((x,mid-v,x,mid+v),fill="#a39af5")
            self._wave_image=ImageTk.PhotoImage(im,master=self)
            c.create_image(g,a,anchor="nw",image=self._wave_image)
        else:
            c.create_text(g+16,(a+h)/2,text=self.wave_msg,anchor="w",fill=P.FG_DIM)
        self.draw_music_ruler(c,w)
        tick=next((p for p in (.1,.2,.5,1,2,5,10,15,30,60,120) if p*self.pps>=72),120)
        for n in range(int(start/tick),int((start+self.span)/tick)+1):
            x=self._x(n*tick)
            stamp=self.api.fmt_mmss(n*tick)
            c.create_text(x+2,25,text=stamp if tick<1 else stamp.split(".")[0],
                          fill=P.FG,anchor="w",font=("Consolas",-13))
            for j in range(10):
                xx=x+j*tick*self.pps/10
                c.create_line(xx,r-(12 if j==0 else 7 if j==5 else 4),xx,r,fill="#727384")
        self.clips=[]
        self.drawn_line=getattr(self,"_line",None)
        project_style,project_motion = self.style.get(),self.motion.get()
        for i,s in enumerate(self.segs):
            t=s["t0"]
            end=t+s["dur"]
            x1=max(g+2,self._x(t)+2)
            x2=min(w-1,max(self._x(end)-2,self._x(t)+6))
            if x2<=x1:
                continue
            self.clips.append((x1,x2,i))
            hot=s["_line"] in self.selected_lines
            dur=self.info["dur"]
            outside=t+s["dur"]<=0 or (dur and t>=dur)
            clipped=t<0 or (dur and t+s["dur"]>dur)
            color="#662f45" if outside else "#574236" if clipped else "#2d2e38"
            visual = s.get("visual",{})
            style = s.get("visual_style",s.get("style") or project_style)
            motion = visual.get("motion",project_motion if s.get("style") is None else "")
            category = ("副歌","#c98d57") if style=="副歌" or motion=="大字" else (
                       ("主歌","#68a6a5") if style=="主歌" or motion=="打字" else
                       ("手写","#967abb") if style=="D" else ("排版","#77869d"))
            inset=max(3,(a-r)*.16)
            c.create_rectangle(x1,r+inset,x2,a-inset,fill="#443961" if hot else color,
                               outline=P.ACCENT if hot else "#444550",width=2 if hot else 1)
            if hot:
                handles = (x1+3,x2-3) if x2-x1>=16 else (x1-3,x2+3)
                for edge in handles:
                    c.create_line(edge,r+inset+4,edge,a-inset-4,fill=P.ACCENT)
                for beat in s["params"].get("beats",[]):
                    x = self._x(t+beat)
                    if x1+4<x<x2-4:
                        c.create_line(x,a-inset-9,x,a-inset-3,fill="#f3c47b")
            if clipped:
                c.create_line(x1,r+inset,x2,r+inset,fill="#ff758c" if outside else "#ffbb77",width=2)
            elif x2-x1>12:
                c.create_line(x1+1,a-inset-2,x2-1,a-inset-2,fill=category[1],width=2)
            count=int((x2-x1-16)//15)
            if count>0:
                txt=s["text"].replace("\n"," ")
                if count>=12:
                    txt=category[0]+" · "+txt
                txt=txt if len(txt)<=count else txt[:count-1]+"…"
                c.create_text(x1+9,(a+r)/2,text=txt,anchor="w",font=("Microsoft YaHei UI",-14),fill=P.FG)
        c.create_rectangle(0,0,g,h,fill=P.BG,width=0)
        for y in (r,a):
            c.create_line(0,y,w,y,fill=P.BORDER)
        c.create_line(g,0,g,h,fill=P.BORDER)
        c.create_text(g/2,(a+r)/2,text="T   字幕",fill=P.FG)
        c.create_text(g/2+10,(a+h)/2,text="音频",fill=P.FG)
        c.create_image(21,(a+h)/2,image=self.icons["align"])
        c.create_line(0,0,0,h,fill="#f3c47b",width=2,tags="cursor")
        c.create_polygon(0,0,0,0,0,0,fill="#f3c47b",tags="head")
        self.cursor(self.playhead)

    def cursor(self,t):
        c=self.timeline
        x=self._x(t)
        if x<self.gutter or x>c.winfo_width():
            x=-20
        r=self.rule_h
        c.coords("cursor",x,r-4,x,c.winfo_height())
        c.coords("head",x-7,r-12,x+7,r-12,x,r)
        fmt=self.api.fmt_mmss
        self.clock.set(fmt(t)+" / "+fmt(self.info["dur"] or self.duration()))

    def _tl_update(self,t):
        self.playhead=t
        self.update_preview_context(t)
        if not hasattr(self,"rule_h"):
            return
        if not self.start_sec<=t<=self.start_sec+self.span:
            self.start_sec=t-self.span*.2
            self._tl_redraw()
        elif self.drawn_line!=self._line:
            self._tl_redraw()
        else:
            self.cursor(t)

    def select_time(self,t):
        idx=next((i for i in reversed(range(len(self.segs))) if self.segs[i]["t0"]<=t),0)
        if self.segs and self._line!=self.segs[idx]["_line"]:
            self._jump_to(self.segs[idx]["_line"])
            self.status.set(f"第 {idx+1} / {len(self.segs)} 句")
        if self.segs:
            self.cur_idx=idx

    def seek(self,t,select=True):
        if self.beat_mode:
            return
        self.preview_stop()
        self._reparse()
        limit=self.info["dur"] or self.duration()
        t=max(0,min(t,limit-1/max(1,self.info["fps"])))
        self._pv_paused_at=t
        if select:
            self.select_time(t)
        self.refresh_preview()

    def step_frame(self,delta):
        self.seek(self.playhead+delta/max(1,self.info["fps"]),select=False)

    def select_cue(self,line,modifiers=0,*,focus_panel=True,locate=True):
        self.cue_panel.flush()
        if self.commit_edit():
            self._reparse()
        if locate:
            self.preview_stop()
        previous = set(self.selected_lines)
        if modifiers & 4:
            previous.symmetric_difference_update({line})
        elif modifiers & 1:
            ordered = [s["_line"] for s in self.segs]
            ordered.extend(r["line"] for r in self.rows if r["line"] not in ordered)
            anchor = getattr(self,"_selection_anchor",line)
            a,b = sorted((ordered.index(anchor) if anchor in ordered else ordered.index(line),ordered.index(line)))
            previous = set(ordered[a:b+1])
        else:
            previous = {line}
            self._selection_anchor = line
        if locate:
            self._pv_paused_at = None
        elif self._pv_paused_at is None:
            self._pv_paused_at = self.playhead
        self._jump_to(line if line in previous or not previous else min(previous))
        self.selected_lines = previous
        self._history_selection = set(previous)
        if focus_panel:
            self.settings_tab(1)
        self.cur_idx = next((i for i,s in enumerate(self.segs) if s["_line"]==self._line),-1)
        if self._pv_playing:
            self._loop_range = self.loop_bounds()
        else:
            self.refresh_preview()
        self.refresh_cue_panel()
        self.draw_rows(True)
        self._tl_redraw()

    def locate_cue(self):
        segment = next((s for s in self.segs if s["_line"]==self._line
                        and s["_line"] in self.selected_lines),None)
        if segment is not None:
            self.seek(segment["t0"],select=False)

    def timeline_hit(self,e):
        if not hasattr(self,"clips") or not self.rule_h<e.y<self.audio_y:
            return None,"seek"
        hits = [(left,right,i) for left,right,i in self.clips if left-2<=e.x<=right+2]
        for left,right,i in self.clips:
            if self.segs[i]["_line"] in self.selected_lines:
                wide = right-left>=16
                left_hit = abs(e.x-left)<=6 if wide else left-6<=e.x<left
                right_hit = abs(e.x-right)<=6 if wide else right<e.x<=right+6
                if left_hit and self._x(self.segs[i]["t0"])>=self.gutter:
                    return i,"start"
                if right_hit and self._x(self.segs[i]["t0"]+self.segs[i]["dur"])<=self.timeline.winfo_width():
                    return i,"end"
        return (hits[-1][2],"move") if hits else (None,"box")

    def timeline_hover(self,e):
        i,kind = self.timeline_hit(e)
        self.timeline.configure(cursor="sb_h_double_arrow" if kind in ("start","end") else
                                "fleur" if i is not None else "crosshair")

    def timeline_menu(self,event):
        if self.beat_mode or event.x<self.gutter:
            return
        self.timeline.focus_set()
        index,_ = self.timeline_hit(event)
        menu = tk.Menu(self,tearoff=False)
        marker = self.marker_at(event.x,event.y)
        if marker:
            time = marker["time"]
            menu.add_command(label="重命名段落…",command=lambda:self.ask_marker(time,marker["label"]))
            menu.add_command(label="删除段落标记",command=lambda:self.delete_marker(time))
        elif index is None:
            point = self._tl_at(event.x)
            menu.add_command(label=f"在 {self.api.fmt_mmss(point)} 添加字幕",
                             command=lambda:self.insert_at_playhead(point))
            if getattr(self,"_copied_cues",None):
                menu.add_command(label="在此粘贴字幕",command=lambda:self.paste_cues(point))
            menu.add_command(label="在此添加段落标记…",command=lambda:self.ask_marker(point))
            menu.add_command(label="设为入点",command=lambda:self.set_work_range(point,self.work_range[1]))
            menu.add_command(label="设为出点",command=lambda:self.set_work_range(self.work_range[0],point))
        else:
            line = self.segs[index]["_line"]
            if line not in self.selected_lines:
                self.select_cue(line,locate=False)
            menu.add_command(label="更换风格",command=lambda:self.show_gallery(tuple(self.selected_lines)))
            menu.add_command(label="复制所选字幕",command=self.copy_cues)
            if len(self.selected_lines)==1:
                menu.add_command(label="复制样式",command=self.copy_cue_style)
            if getattr(self,"_copied_cue_style",None):
                menu.add_command(label="粘贴样式",command=self.paste_cue_style)
                menu.add_command(label="选择性粘贴样式",command=self.paste_cue_style_parts)
            if getattr(self,"_copied_cues",None):
                menu.add_command(label="将整段样式应用到所选",command=self.paste_chorus_styles)
                menu.add_command(label="将相对时间应用到所选",command=self.paste_chorus_timing)
            menu.add_command(label="删除所选字幕",command=self.delete_cues)
        menu.tk_popup(event.x_root,event.y_root)

    def cancel_timeline_drag(self,event=None):
        self.gesture = None
        self.timeline.delete("drag_box")
        self.cursor(self.playhead)
        return "break"

    def _tl_press(self,e):
        if self.beat_mode or e.x<self.gutter or not hasattr(self,"clips"):
            return
        self.was_playing=self._pv_playing
        self.cue_panel.flush()
        self.timeline.focus_set()
        self.preview_stop()
        self._reparse()
        i,kind = self.timeline_hit(e)
        if e.y<=self.rule_h:
            kind = "ruler"
        self.gesture_marker = self.marker_at(e.x,e.y)
        self.gesture=e.x,i,kind,getattr(e,"state",0)
        self.gesture_text=self.lyric.get("1.0","end-1c")
        self._tl_drag(e)

    def _tl_drag(self,e):
        if self.gesture is None:
            return
        x,i,kind,_=self.gesture
        if self.gesture_text!=self.lyric.get("1.0","end-1c"):
            self.gesture=None
            self.cursor(self.playhead)
            return
        self.timeline.delete("drag_box")
        if kind=="ruler" and abs(e.x-x)>3:
            lo,hi = sorted((self.frame_time(self._tl_at(x)),self.frame_time(self._tl_at(e.x))))
            self.timeline.create_rectangle(self._x(lo),20,self._x(hi),self.rule_h-1,
                                           fill="#31505c",outline="#6baabf",tags="drag_box")
            self.cursor(hi)
            return
        if kind=="box" and abs(e.x-x)>3:
            self.timeline.create_rectangle(x,self.rule_h,e.x,self.audio_y,
                                           outline=P.ACCENT,dash=(3,2),tags="drag_box")
            return
        t=self._tl_at(e.x)
        if i is not None and abs(e.x-x)>3:
            segment=self.segs[i]
            origin=segment["t0"]+(segment["dur"] if kind=="end" else 0)
            t=origin+(e.x-x)/self.pps
            if self.snap:
                near=self.onset(t,min(.12,10/self.pps))
                if near is not None:
                    t=near
                edges = [self.playhead,*[m["time"] for m in self.song_markers],
                         *(v for v in self.work_range if v is not None)]
                for s in self.segs:
                    if s is not segment and s["_line"] not in self.selected_lines:
                        edges.extend((s["t0"],s["t0"]+s["dur"]))
                closest = min(edges,key=lambda value:abs(value-t))
                if abs(t-closest)*self.pps<=8:
                    t=closest
            if kind=="move":
                line = segment["_line"]
                lines = self.selected_lines if line in self.selected_lines else {line}
                t = segment["t0"]+self.cue_move_delta(i,t,lines)
            else:
                t = self.cue_trim_bounds(i,kind,t)
        self.target=max(0,t)
        self.cursor(self.target)
        if i is not None and abs(e.x-x)>3:
            start,end = segment["t0"],segment["t0"]+segment["dur"]
            if kind=="move":
                start,end = self.target,self.target+segment["dur"]
                if segment["_line"] in self.selected_lines:
                    delta = start-segment["t0"]
                    for cue in self.segs:
                        if cue is not segment and cue["_line"] in self.selected_lines:
                            left = self._x(cue["t0"]+delta)
                            right = self._x(cue["t0"]+delta+cue["dur"])
                            self.timeline.create_rectangle(left,self.rule_h,right,self.audio_y,
                                                           outline=P.ACCENT,dash=(3,2),tags="drag_box")
            elif kind=="start":
                start = min(self.target,end)
            else:
                end = max(self.target,start)
            note = f"{self.api.fmt_mmss(start)} – {self.api.fmt_mmss(end)} · {end-start:.3f} 秒"
            self.timeline.create_rectangle(self._x(start),self.rule_h,self._x(end),self.audio_y,
                                           outline=P.ACCENT,dash=(3,2),tags="drag_box")
            canvas = self.timeline
            tx = max(self.gutter+6,min(e.x+12,canvas.winfo_width()-272))
            ty = self.audio_y+5 if self.audio_y+30<canvas.winfo_height() else self.rule_h+4
            item = canvas.create_text(tx,ty,anchor="nw",text=note,fill=P.FG,tags="drag_box")
            x0,y0,x1,y1 = canvas.bbox(item)
            backing = canvas.create_rectangle(x0-5,y0-2,x1+5,y1+2,fill=P.INK,outline=P.BORDER,tags="drag_box")
            canvas.tag_lower(backing,item)

    def _tl_release(self,e):
        if self.gesture is None:
            return
        self._tl_drag(e)
        if self.gesture is None:
            return
        x,i,kind,modifiers=self.gesture
        self.gesture=None
        self.timeline.delete("drag_box")
        if kind=="ruler" and abs(e.x-x)>3:
            self.set_work_range(*sorted((self._tl_at(x),self._tl_at(e.x))))
        elif kind=="ruler" and self.gesture_marker:
            self.seek(self.gesture_marker["time"],select=False)
        elif i is not None and abs(e.x-x)>3:
            line = self.segs[i]["_line"]
            if kind in ("start","end"):
                self.trim_cue(i,kind,self.target)
            else:
                lines = self.selected_lines if line in self.selected_lines else {line}
                self.move_cues(i,self.target,lines)
        elif i is not None:
            self.select_cue(self.segs[i]["_line"],modifiers,locate=False)
            if self.was_playing:
                self.preview_play(self._pv_paused_at)
        elif kind=="box" and abs(e.x-x)>3:
            lo,hi = sorted((x,e.x))
            lines = {self.segs[j]["_line"] for a,b,j in self.clips if a<=hi and b>=lo}
            if modifiers & 4:
                lines |= self.selected_lines
            if lines:
                self.select_cue(min(lines),locate=False)
            self.selected_lines = lines
            self.refresh_cue_panel()
            self.draw_rows()
            self._tl_redraw()
        else:
            if kind=="box":
                self.selected_lines.clear()
                self.draw_rows()
                self.refresh_cue_panel()
            self.seek(self.target,select=False)
            if self.was_playing:
                self.preview_play(self._pv_paused_at)

    def onset(self,t,radius):
        if self.wave is None:
            return
        lo=max(4,int((t-radius)*100))
        hi=min(len(self.wave),int((t+radius)*100)+1)
        if hi<=lo:
            return
        gain=self.wave[lo:hi]-self.wave[lo-4:hi-4]
        best=int(gain.argmax())
        if gain[best]>.08:
            return (best+lo)/100

    def align_clip(self):
        if self.beat_mode:
            return
        self._reparse()
        i=next((i for i,s in enumerate(self.segs) if s["_line"]==self._line),None)
        t=self.onset(self.segs[i]["t0"],.32) if i is not None else None
        if t is None:
            self.status.set("请选中已定时的句子，附近需有明显的声音起点")
            return
        self.retime(i,t)

    def retime(self,i,t):
        if self.beat_mode or self.offset_error:
            self.cursor(self.playhead)
            return
        self.move_cues(i,t,{self.segs[i]["_line"]})

    def live_cue(self, segment):
        if "visual" in segment:
            return (segment["visual_style"]=="M"
                    and segment["visual"].get("motion") in ("打字","大字"))
        if segment.get("style"):
            return segment["style"] in ("主歌","副歌")
        return self.style.get()=="M" and self.motion.get() in ("打字","大字")

    def cue_overlap(self,left,right):
        if self.live_cue(left) or self.live_cue(right):
            return 0.
        try:
            value = float(self.overlap.get() or .12)
        except ValueError:
            return .12
        return max(0.,value) if math.isfinite(value) else .12

    def cue_move_delta(self,index,target,lines):
        if not lines <= {s["_line"] for s in self.segs}:
            return 0.
        delta = target-self.segs[index]["t0"]
        lower,upper = -float("inf"),float("inf")
        limit = self.info["dur"] or float("inf")
        minimum = max(0,self.offset_value())
        for i,s in enumerate(self.segs):
            if s["_line"] not in lines:
                continue
            t,end = s["t0"],s["t0"]+s["dur"]
            lower,upper = max(lower,min(0,minimum-t)),min(upper,max(0,limit-end))
            if i and self.segs[i-1]["_line"] not in lines:
                before = self.segs[i-1]
                boundary = max(before["t0"]+.04,before["t0"]+before["dur"]-self.cue_overlap(before,s))
                lower = max(lower,min(0,boundary-t))
            if i+1<len(self.segs) and self.segs[i+1]["_line"] not in lines:
                after = self.segs[i+1]
                boundary = min(after["t0"]-.04-t,after["t0"]-end+self.cue_overlap(s,after))
                upper = min(upper,max(0,boundary))
        return round(max(lower,min(upper,delta)),3)

    def move_cues(self, index, target, lines):
        if self.beat_mode or self.offset_error:
            return
        if not lines <= {s["_line"] for s in self.segs}:
            self.status.set("所选歌词中有待点拍的句子")
            return
        delta = self.cue_move_delta(index,target,lines)
        if not delta:
            self.cursor(self.playhead)
            return
        self.preview_stop()
        self.commit_edit()
        data = self.cue_data()
        rows = {r["line"]:r for r in self.rows}
        for i,s in enumerate(self.segs):
            if s["_line"] not in lines:
                continue
            self.keep_duration(data,s)
            if i:
                self.keep_duration(data,self.segs[i-1])
            r = rows[s["_line"]]
            self.set_line_time(r["line"],round(r["t0"]+delta,3),r["text"],r["suffix"])
        self.finish_cue_timing(data,lines,self.segs[index]["_line"])

    def keep_duration(self,data,segment):
        data.setdefault(str(segment["_line"]),{}).setdefault("duration",segment["dur"])

    def finish_cue_timing(self,data,lines,primary):
        for line in lines:
            if self.lyric.get(f"{line}.0",f"{line}.end").strip():
                self.identify_cue(data,line)
        self._cue_data = data
        self._cue_text = self.lyric.get("1.0","end-1c")
        self.selected_lines = set(lines)
        self.lyric.mark_set("insert",f"{primary}.0")
        if self._pv_paused_at is None:
            self._pv_paused_at = self.playhead
        self.commit_edit()
        self.redraw_editor()

    def cue_trim_bounds(self,index,edge,target):
        segment = self.segs[index]
        start,end = segment["t0"],segment["t0"]+segment["dur"]
        frame = 1/max(1,self.info["fps"])
        beats = segment["params"].get("beats",[])
        if edge=="start":
            lo = min(start,max(0,self.offset_value()))
            if index:
                previous = self.segs[index-1]
                lo = max(lo,min(start,max(previous["t0"]+.04,
                            previous["t0"]+previous["dur"]-self.cue_overlap(previous,segment))))
            hi = min(end-frame,start+beats[0]-.001) if beats else end-frame
            return round(min(max(start,hi),max(lo,target)),3)
        lo = start+max(frame,(beats[-1]+frame) if beats else 0)
        hi = max(end,self.info["dur"] or float("inf"))
        if index+1<len(self.segs):
            after = self.segs[index+1]
            hi = min(hi,max(end,after["t0"]+self.cue_overlap(segment,after)))
        return round(max(min(lo,end),min(hi,target)),3)

    def trim_cue(self,index,edge,target):
        if self.beat_mode or self.offset_error:
            return
        segment = self.segs[index]
        line = segment["_line"]
        r = next(r for r in self.rows if r["line"]==line)
        start,end = segment["t0"],segment["t0"]+segment["dur"]
        new = self.cue_trim_bounds(index,edge,target)
        suffix = r["suffix"]
        if edge=="start":
            if abs(new-start)<.0005:
                self.refresh_cue_panel()
                return
            beats = r["params"].get("beats",[])
            if beats:
                suffix = self.api.RE_BEATS.sub("",suffix)+self.api.beat_suffix([round(start+b-new,3) for b in beats])
            start = new
        else:
            if abs(new-end)<.0005:
                self.refresh_cue_panel()
                return
            end = new
        self.preview_stop()
        self.commit_edit()
        data = self.cue_data()
        if index:
            self.keep_duration(data,self.segs[index-1])
        data.setdefault(str(line),{})["duration"] = round(end-start,3)
        self.set_line_time(line,round(start-self.offset_value(),3),r["text"],suffix)
        self.finish_cue_timing(data,self.selected_lines|{line},line)

    def delete_cues(self):
        if self.beat_mode or not self.selected_lines:
            return "break"
        self.cue_panel.flush()
        self.preview_stop()
        self._reparse()
        lines = self.selected_lines & {r["line"] for r in self.rows}
        if not lines:
            return "break"
        self.commit_edit()
        data = self.cue_data()
        for i,s in enumerate(self.segs):
            if i and s["_line"] in lines and self.segs[i-1]["_line"] not in lines:
                self.keep_duration(data,self.segs[i-1])
        text = self.lyric.get("1.0","end-1c").split("\n")
        retained = [(n,value) for n,value in enumerate(text,1) if n not in lines]
        remapped = {str(new):data[str(old)] for new,(old,_) in enumerate(retained,1) if str(old) in data}
        self.lyric.replace("1.0","end-1c","\n".join(value for _,value in retained))
        available = [n for n,(_,value) in enumerate(retained,1) if self.api.scan_lyric_lines(value)]
        primary = next((n for n in available if n>=min(lines)),available[-1] if available else 1)
        self.finish_cue_timing(remapped,{primary} if available else set(),primary)
        return "break"

    def insert_at_playhead(self,point=None):
        if self.beat_mode:
            return
        self.cue_panel.flush()
        self.preview_stop()
        self._reparse()
        playhead = round(self.playhead if point is None else point,3)
        start = round(playhead-self.offset_value(),3)
        frame = 1/max(1,self.info["fps"])
        if (self.offset_error or start<0 or
                self.info["dur"] and playhead+frame>self.info["dur"]):
            self.status.set("当前位置不足一帧，或整体偏移使起点为负")
            return
        upcoming = next((s for s in self.segs if s["t0"]>=playhead),None)
        if upcoming and upcoming["t0"]-playhead<frame:
            self.status.set("当前位置与已有字幕起点过近")
            return
        previous = next((s for s in reversed(self.segs) if s["t0"]<playhead),None)
        if previous:
            beats = previous["params"].get("beats",[])
            if beats and previous["t0"]+beats[-1]+frame>playhead:
                self.status.set("在最后一个逐字拍点之后添加")
                return
        prompt = f"开始 {self.api.fmt_mmss(playhead)}"
        if previous and previous["t0"]+previous["dur"]>playhead:
            if playhead-previous["t0"]<frame:
                self.status.set("插入会让上一句不足一帧")
                return
            prompt += "，上一句将在此结束"
        value = simpledialog.askstring("添加字幕",prompt,parent=self)
        if not value or not value.strip():
            return
        self.commit_edit()
        data = self.cue_data()
        raw = self.lyric.get("1.0","end-1c")
        line = upcoming["_line"] if upcoming else len(raw.split("\n"))+1 if raw else 1
        if previous and previous["t0"]+previous["dur"]>playhead:
            data.setdefault(str(previous["_line"]),{})["duration"] = round(playhead-previous["t0"],3)
        remapped = {str(int(k)+(int(k)>=line)):v for k,v in data.items()}
        end = min(playhead+2.8,upcoming["t0"] if upcoming else float("inf"),
                  self.info["dur"] or float("inf"))
        remapped[str(line)] = {"duration":round(end-playhead,3)}
        rows = raw.split("\n") if raw else []
        rows.insert(line-1,"")
        self.lyric.replace("1.0","end-1c","\n".join(rows))
        self.set_line_time(line,start,value.strip().replace("\n","\\n"))
        self.finish_cue_timing(remapped,{line},line)
        self.settings_tab(1)

    def copy_cues(self,event=None):
        if self.beat_mode:
            return "break"
        self.cue_panel.flush()
        self._reparse()
        selected = [s for s in self.segs if s["_line"] in self.selected_lines]
        if not selected or len(selected)!=len(self.selected_lines):
            self.status.set("请选中已定时的字幕再复制")
            return "break"
        first = selected[0]["t0"]
        end = max(s["t0"]+s["dur"] for s in selected)
        self.copy_music_cues(selected,first,end)
        return "break"

    def copy_range_cues(self):
        if self.beat_mode:
            return
        self.cue_panel.flush()
        self._reparse()
        bounds = self.range_bounds()
        if not bounds:
            return
        first,end = bounds
        complete = [s for s in self.segs if s["t0"]>=first-.0005 and s["t0"]+s["dur"]<=end+.0005]
        if not complete:
            self.status.set("区间内没有完整字幕，可调整区间边界")
            return
        self.copy_music_cues(complete,first,end)

    def copy_music_cues(self,selected,first,end):
        from editor import STYLE_KEYS
        rows = {r["line"]:r for r in self.rows}
        data = self.cue_data()
        fields = STYLE_KEYS+("ink","accent")
        copied = []
        for segment in selected:
            line = segment["_line"]
            row = rows[line]
            state = self.cue_style(row)
            item = deepcopy({**data.get(str(line),{}),"duration":segment["dur"],
                             "fields":{key:state[key] for key in fields if key!="overlap"}})
            item.pop("id",None)
            copied.append((round(segment["t0"]-first,3),row["text"],row["suffix"],item))
        self._copied_cues = copied
        self._copied_span = end-first
        self.status.set(f"已复制 {len(selected)} 句，可在时间轴空白处粘贴")

    def fit_paste_range(self):
        bounds = self.range_bounds()
        span = getattr(self,"_copied_span",0)
        if not bounds or not span:
            self.status.set("先复制已定时的字幕，再选目标区间")
            return
        start,end = bounds
        ratio = (end-start)/span
        copied = self._copied_cues
        first = start+copied[0][0]*ratio
        last = start+max(delta+item["duration"] for delta,_,_,item in copied)*ratio
        beats = [beat for _,_,suffix,_ in copied for beat in self.split_suffix("句"+suffix)[3].get("beats",[])]
        note = f"逐字拍点也会缩放，如 {beats[0]:.3f} 秒 → {beats[0]*ratio:.3f} 秒。" if beats else ""
        fmt = self.api.fmt_mmss
        if messagebox.askyesno("拉伸并粘贴到区间",
                               f"{len(copied)} 句，{span:.2f} 秒 → {end-start:.2f} 秒\n"
                               f"字幕起止 {fmt(first)} – {fmt(last)}\n{note}",parent=self):
            return self.paste_cues(start,ratio=ratio)

    def paste_cues(self,point=None,*,ratio=1.):
        copied = getattr(self,"_copied_cues",None)
        if self.beat_mode or not copied:
            return "break"
        self.cue_panel.flush()
        self.preview_stop()
        self._reparse()
        target = self.playhead if point is None else point
        offset = self.offset_value()
        if self.offset_error or target<offset or target<0:
            self.status.set("当前位置无法粘贴字幕")
            return "break"
        prepared = []
        origin = target-offset
        for delta,body,suffix,item in copied:
            # Quantize absolute endpoints once so an exact in/out fit does not
            # accumulate one rounding error at the start and another in length.
            begin = round(origin+delta*ratio,3)
            end = round(origin+(delta+item["duration"])*ratio,3)
            duration = round(end-begin,3)
            if ratio!=1:
                beats = self.split_suffix("句"+suffix)[3].get("beats",[])
                taps = [round(b*ratio,3) for b in beats]
                if (duration<.001 or any(a>=b for a,b in zip([0]+taps,taps))
                        or taps and taps[-1]>=duration):
                    self.status.set("区间太短，部分字幕或拍点没有可用时长")
                    return "break"
                if taps:
                    suffix = self.api.RE_BEATS.sub("",suffix)+self.api.beat_suffix(taps)
            prepared.append((begin,body,suffix,dict(item,duration=duration)))
        if ratio!=1 and any(a[0]>=b[0] for a,b in zip(prepared,prepared[1:])):
            self.status.set("区间太短，拉伸后的句首重合")
            return "break"
        end = max(round(begin+offset,3)+item["duration"] for begin,_,_,item in prepared)
        limit = self.frame_time(self.info["dur"])
        if ((limit and end>limit+.001000001) or
                any(s["t0"]<end-.0005 and s["t0"]+s["dur"]>target+.0005 for s in self.segs)):
            self.status.set("粘贴范围越界或已有字幕，请移到空档")
            return "break"
        self.commit_edit()
        source = self.lyric.get("1.0","end-1c")
        raw = source.split("\n") if source else []
        following = next((s for s in self.segs if s["t0"]>=target),None)
        line = following["_line"] if following else len(raw)+1
        data = self.cue_data()
        previous = next((s for s in reversed(self.segs) if s["t0"]<target),None)
        if previous:
            self.keep_duration(data,previous)
        remapped = {str(int(k)+(len(copied) if int(k)>=line else 0)):v for k,v in data.items()}
        raw[line-1:line-1] = [""]*len(copied)
        self.lyric.replace("1.0","end-1c","\n".join(raw))
        lines = set()
        for n,(begin,body,suffix,item) in enumerate(prepared,line):
            self.set_line_time(n,begin,body,suffix)
            remapped[str(n)] = deepcopy(item)
            lines.add(n)
        self.finish_cue_timing(remapped,lines,line)
        self.status.set(f"已粘贴 {len(lines)} 句")
        return "break"

    def chorus_targets(self):
        self.cue_panel.flush()
        self._reparse()
        copied = getattr(self,"_copied_cues",None)
        cues = [s for s in self.segs if s["_line"] in self.selected_lines]
        if not copied or len(cues)!=len(self.selected_lines) or len(copied)!=len(cues):
            self.status.set("请选中与复制段落句数相同的已定时字幕")
            return None,None
        return copied,cues

    def paste_chorus_styles(self):
        if self.beat_mode:
            return
        copied,cues = self.chorus_targets()
        if not copied:
            return
        fields = {s["_line"]:original[3]["fields"] for s,original in zip(cues,copied)}
        self.apply_cue_style(per_line=fields,lines=fields.keys())
        self.status.set(f"已套用 {len(fields)} 句的样式")

    def paste_chorus_timing(self):
        if self.beat_mode or self.offset_error:
            return
        self.preview_stop()
        copied,cues = self.chorus_targets()
        if not copied or self.offset_error:
            return
        origin = cues[0]["t0"]-copied[0][0]
        offset = self.offset_value()
        limit = self.info["dur"]
        changes = []
        other = [s for s in self.segs if s["_line"] not in self.selected_lines]
        for s,(delta,_,_,item) in zip(cues,copied):
            begin = round(origin+delta,3)
            duration = item["duration"]
            end = begin+duration
            beats = s["params"].get("beats",[])
            if begin<max(0.,offset) or limit and end>limit+1e-6 or beats and beats[-1]>=duration:
                self.status.set("目标时段越界或短于已有逐字拍点")
                return
            if any(n["t0"]<end-.0005 and n["t0"]+n["dur"]>begin+.0005 for n in other):
                self.status.set("目标时间与未选字幕重叠")
                return
            changes.append((s["_line"],begin-offset,duration))
        self.commit_edit()
        data = self.cue_data()
        by_line = {r["line"]:r for r in self.rows}
        for previous,current in zip(self.segs,self.segs[1:]):
            if current["_line"] in self.selected_lines and previous["_line"] not in self.selected_lines:
                self.keep_duration(data,previous)
        for line,start,duration in changes:
            r = by_line[line]
            self.set_line_time(line,round(start,3),r["text"],r["suffix"])
            data.setdefault(str(line),{})["duration"] = duration
        self.finish_cue_timing(data,self.selected_lines,cues[0]["_line"])
        self.status.set(f"已对齐 {len(changes)} 句的相对时间")

    def split_clip(self):
        if self.beat_mode or len(self.selected_lines)>1:
            return
        self.preview_stop()
        self._reparse()
        # Match the millisecond timestamp that set_line_time/parse_lyrics
        # will actually persist, including the global offset.
        offset = self.offset_value()
        cut = round(self.playhead-offset,3)
        t = round(cut+offset,3)
        for i,s in enumerate(self.segs):
            if s["_line"]!=self._line or self.offset_error:
                continue
            end=s["t0"]+s["dur"]
            if i+1<len(self.segs):
                end=min(end,self.segs[i+1]["t0"])
            r=next(r for r in self.rows if r["line"]==self._line)
            txt=r["text"]
            if not s["t0"]+.05<t<end-.05 or len(txt)<2:
                break
            k=max(1,min(len(txt)-1,round(len(txt)*(t-s["t0"])/(end-s["t0"]))))
            left_suffix=right_suffix=r["suffix"]
            beats=r["params"].get("beats")
            if beats:
                # 逐字点拍只记录后续字的相对秒数。拆句后从新句首重新计时。
                positions=[j for j,ch in enumerate(txt.replace("\\n","  ")) if not ch.isspace()]
                if len(positions)<2:
                    break
                delta=round(t-s["t0"],3)
                count=min(len(positions)-1,1+sum(v<delta for v in beats))
                k=positions[count]
                suffix=self.api.RE_BEATS.sub("",r["suffix"])
                left_suffix=suffix+self.api.beat_suffix(beats[:count-1])
                right_suffix=suffix+self.api.beat_suffix([v-delta for v in beats[count:] if v>delta])
            if txt[k-1:k+1]=="\\n":
                break
            self.commit_edit()
            line=self._line
            original = self.cue_data()
            self.identify_cue(original,line)
            data = {str(int(k)+(int(k)>line)):v for k,v in original.items()}
            item = deepcopy(data.get(str(line),{}))
            right = deepcopy(item)
            right.pop("id",None)
            # Even inferred durations must become explicit on split:
            # otherwise each half inherits the global overlap/default length.
            # Use the original (possibly overlapping) end, not the boundary
            # used above solely to constrain the split position.
            item["duration"] = round(t-s["t0"],3)
            right["duration"] = round(s["t0"]+s["dur"]-t,3)
            data[str(line)] = item
            data[str(line+1)] = right
            self.set_line_time(line,r["t0"],txt[:k].rstrip(),left_suffix)
            self.lyric.insert(f"{line}.end","\n")
            self.set_line_time(line+1,cut,txt[k:].lstrip(),right_suffix)
            self.finish_cue_timing(data,{line+1},line+1)
            return
        self.status.set("请将播放头放在至少有两个字的本句中间")
