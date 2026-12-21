"""基于原文行号的时间轴。波形由随附 ffmpeg 以 10 ms 为单位提取。"""
import math
import subprocess
import threading
import tkinter as tk
from tkinter import ttk
import numpy as np
from PIL import Image,ImageDraw,ImageTk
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


class TimelineMixin:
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
        self.snap=False
        self.snap_btn=button(f,"吸附",self.toggle_snap,"snap")
        button(f,"自动对齐",self.align_clip,"align")
        button(f,"",lambda:self.zoom_by(1),"plus","right")
        self.zoom=tk.DoubleVar(value=4)
        ttk.Scale(f,from_=0,to=8,length=145,variable=self.zoom,command=self.change_zoom).pack(side="right")
        button(f,"",lambda:self.zoom_by(-1),"minus","right")
        label(f,"",textvariable=self.status,style="Hint.TLabel").pack_configure(padx=14)
        divider(self.tracks)
        self.scroll=ttk.Scrollbar(self.tracks,orient="horizontal",command=self.scroll_track)
        self.scroll.pack(side="bottom",fill="x")
        self.timeline=tk.Canvas(self.tracks,bg=P.BG,width=1,height=1,highlightthickness=0,cursor="crosshair")
        self.timeline.pack(fill="both",expand=True)
        self.timeline.bind("<MouseWheel>",lambda e:self.scroll_track("scroll",-int(e.delta/120),"units"))
        self.timeline.bind("<Control-MouseWheel>",lambda e:self.zoom_by(1 if e.delta>0 else -1))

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
        return max(self.info["dur"],max((s["t0"]+s["dur"] for s in self.segs),default=0),.1)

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
        self.rule_h=r=min(41,h//4)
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
        tick=next((p for p in (.1,.2,.5,1,2,5,10,15,30,60,120) if p*self.pps>=72),120)
        for n in range(int(start/tick),int((start+self.span)/tick)+1):
            x=self._x(n*tick)
            stamp=self.api.fmt_mmss(n*tick)
            c.create_text(x+2,10,text=stamp if tick<1 else stamp.split(".")[0],
                          fill=P.FG,anchor="w",font=("Consolas",-13))
            for j in range(10):
                xx=x+j*tick*self.pps/10
                c.create_line(xx,r-(12 if j==0 else 7 if j==5 else 4),xx,r,fill="#727384")
        self.clips=[]
        self.drawn_line=getattr(self,"_line",None)
        for i,s in enumerate(self.segs):
            t=s["t0"]
            end=min(t+s["dur"],self.segs[i+1]["t0"] if i+1<len(self.segs) else d)
            x1=max(g+2,self._x(t)+2)
            x2=min(w-1,self._x(end)-2)
            if x2<=x1:
                continue
            self.clips.append((x1,x2,i))
            hot=s["_line"]==self.drawn_line
            dur=self.info["dur"]
            outside=t+s["dur"]<=0 or (dur and t>=dur)
            clipped=t<0 or (dur and t+s["dur"]>dur)
            color="#662f45" if outside else "#574236" if clipped else "#2d2e38"
            inset=max(3,(a-r)*.16)
            c.create_rectangle(x1,r+inset,x2,a-inset,fill="#443961" if hot else color,
                               outline=P.ACCENT if hot else "#444550",width=2 if hot else 1)
            if clipped:
                c.create_line(x1,r+inset,x2,r+inset,fill="#ff758c" if outside else "#ffbb77",width=2)
            count=int((x2-x1-16)//15)
            if count>0:
                txt=s["text"].replace("\n"," ")
                txt=txt if len(txt)<=count else txt[:count-1]+"…"
                c.create_text(x1+9,(a+r)/2,text=txt,anchor="w",font=("Microsoft YaHei UI",-14),fill=P.FG)
        c.create_rectangle(0,0,g,h,fill=P.BG,width=0)
        for y in (r,a):
            c.create_line(0,y,w,y,fill=P.BORDER)
        c.create_line(g,0,g,h,fill=P.BORDER)
        c.create_text(g/2,(a+r)/2,text="T   字幕",fill=P.FG)
        c.create_text(g/2+10,(a+h)/2,text="音频",fill=P.FG)
        c.create_image(21,(a+h)/2,image=self.icons["align"])
        c.create_line(0,0,0,h,fill=P.ACCENT,width=2,tags="cursor")
        c.create_polygon(0,0,0,0,0,0,fill=P.ACCENT,tags="head")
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
        if not hasattr(self,"rule_h"):
            return
        # 原文编辑中不能自动选中下一整行，否则下一次输入可能覆盖歌词。
        if self._pv_playing and not self.beat_mode and not self.raw and not self._loop_range:
            self.select_time(t)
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

    def seek(self,t):
        if self.beat_mode:
            return
        self.preview_stop()
        self._reparse()
        limit=self.info["dur"] or self.duration()
        t=max(0,min(t,limit-1/max(1,self.info["fps"])))
        self._pv_paused_at=t
        self.select_time(t)
        self.refresh_preview()

    def step_frame(self,delta):
        self.seek(self.playhead+delta/max(1,self.info["fps"]))

    def _tl_press(self,e):
        if self.beat_mode or e.x<self.gutter or not hasattr(self,"clips"):
            return
        self.was_playing=self._pv_playing
        self.preview_stop()
        self._reparse()
        i=next((i for left,right,i in self.clips if left<=e.x<=right),None) if self.rule_h<e.y<self.audio_y else None
        self.gesture=e.x,i
        self.gesture_text=self.lyric.get("1.0","end-1c")
        self._tl_drag(e)

    def _tl_drag(self,e):
        if self.gesture is None:
            return
        x,i=self.gesture
        if self.gesture_text!=self.lyric.get("1.0","end-1c"):
            self.gesture=None
            self.cursor(self.playhead)
            return
        t=self._tl_at(e.x)
        if i is not None and abs(e.x-x)>3:
            t=self.segs[i]["t0"]+(e.x-x)/self.pps
            if self.snap:
                near=self.onset(t,min(.12,10/self.pps))
                if near is not None:
                    t=near
                if abs(t-self.playhead)*self.pps<=8:
                    t=self.playhead
        self.target=max(0,t)
        self.cursor(self.target)

    def _tl_release(self,e):
        if self.gesture is None:
            return
        self._tl_drag(e)
        if self.gesture is None:
            return
        x,i=self.gesture
        self.gesture=None
        if i is not None and abs(e.x-x)>3:
            self.retime(i,self.target)
        else:
            self.seek(self.target)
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
        self.preview_stop()
        r=next(r for r in self.rows if r["line"]==self.segs[i]["_line"])
        lo=max(0,self.offset_value(),self.segs[i-1]["t0"]+.04 if i else 0)
        hi=self.segs[i+1]["t0"]-.04 if i+1<len(self.segs) else (self.info["dur"] or float("inf"))
        if not lo<=t<=hi:
            self.status.set("调整超出相邻句范围，时间未修改")
            self.cursor(self.playhead)
            return
        self.commit_edit()
        self.set_line_time(r["line"],t-self.offset_value(),r["text"],r["suffix"])
        self._jump_to(r["line"])
        self.commit_edit()
        self._pv_paused_at=None
        self.redraw_editor()

    def split_clip(self):
        if self.beat_mode:
            return
        self.preview_stop()
        self._reparse()
        t=self.playhead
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
                delta=round(t-s["t0"],2)
                count=min(len(positions)-1,1+sum(v<delta for v in beats))
                k=positions[count]
                suffix=self.api.RE_BEATS.sub("",r["suffix"])
                left_suffix=suffix+self.api.beat_suffix(beats[:count-1])
                right_suffix=suffix+self.api.beat_suffix([v-delta for v in beats[count:] if v>delta])
            if txt[k-1:k+1]=="\\n":
                break
            self.commit_edit()
            line=self._line
            self.set_line_time(line,r["t0"],txt[:k].rstrip(),left_suffix)
            stamp=self.api.fmt_mmss(t-self.offset_value())
            self.lyric.insert(f"{line}.end",f"\n[{stamp}] "+txt[k:].lstrip()+right_suffix)
            self._jump_to(line+1)
            self.commit_edit()
            self._pv_paused_at=None
            self.redraw_editor()
            return
        self.status.set("请将播放头放在至少有两个字的本句中间")
