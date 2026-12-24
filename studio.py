"""字幕工作台。编辑命令在 editor，音视频与出片由 gui 提供。"""
import math
import tkinter as tk
from tkinter import font as tkfont, simpledialog, ttk
from PIL import Image, ImageDraw, ImageTk
import theme
import style_bank
from gallery import Gallery
from theme import Palette as P
from timeline import TimelineMixin

FONT = ("Microsoft YaHei UI", -14)
MONO = ("Consolas", -14)
SELECT = "#332e47"


def row(parent, pad=0, gap=0, side="top"):
    f = ttk.Frame(parent)
    f.pack(side=side, fill="x", padx=pad, pady=gap)
    return f


def divider(parent, gap=0):
    tk.Frame(parent, bg=P.BORDER, height=1).pack(fill="x", pady=gap)


def label(parent, text, **kw):
    w = ttk.Label(parent, text=text, **kw)
    w.pack(side="left")
    return w


def button(parent, text, command, icon=None, side="left", primary=False, **kw):
    if icon:
        kw.update(image=parent._root().icons[icon], compound="left")
        if text:
            text = "  " + text
    b = ttk.Button(parent, text=text, command=command, width=0,
                   style="Accent.TButton" if primary else "Ghost.TButton", **kw)
    b.pack(side=side, padx=2)
    return b


def icons(app):
    # 独立于系统图标字体，4 倍抗锯齿
    result = {}
    for name in ("logo search plus minus fit grid undo redo export play pause prev next "
                 "back forward split snap align beat sound mute down right").split():
        im = Image.new("RGBA",(96,96))
        d = ImageDraw.Draw(im)
        fg = P.ACCENT if name=="logo" else P.FG
        def line(*pts):
            d.line([int(v*4) for v in pts],fill=fg,width=7,joint="curve")
        def fill(*pts):
            d.polygon([int(v*4) for v in pts],fill=fg)
        if name=="logo":
            logo=app._load_app_icon()
            if logo is not None:
                result[name]=logo
                continue
            for x in (5,9,18,22):
                line(x,3,x-4,21)
            for y in (5,12,19):
                line(5-y/5,y,22-y/5,y)
        elif name=="search":
            d.ellipse((11,10,67,66),outline=fg,width=7)
            line(15,15,22,22)
        elif name in ("plus","minus"):
            line(3,12,21,12)
            if name=="plus":
                line(12,3,12,21)
        elif name=="fit":
            for x in (3,21):
                for y in (3,21):
                    line(x,12+(y-12)/3,x,y,12+(x-12)/3,y)
        elif name=="grid":
            d.rectangle((8,8,88,88),outline=fg,width=6)
            for x in range(4):
                for y in range(4):
                    if (x+y)%2:
                        d.rectangle((8+x*20,8+y*20,28+x*20,28+y*20),fill=fg)
        elif name in ("undo","redo"):
            line(9,3,3,9,9,15)
            line(3,9,15,9)
            d.arc((33,33,85,83),270,90,fill=fg,width=7)
            line(15,20,9,20)
            if name=="redo":
                im=im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        elif name=="export":
            line(6,9,12,3,18,9)
            line(12,3,12,15)
            line(3,14,3,21,21,21,21,14)
        elif name=="pause":
            for x in (6,15):
                d.rectangle((x*4,11,x*4+14,84),fill=fg)
        elif name in ("play","prev","next","back","forward"):
            fill(6,3,20,12,6,21)
            if name in ("prev","next"):
                line(21,3,21,21)
            if name in ("prev","back"):
                im=im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        elif name=="split":
            for x in (5,19):
                d.ellipse((x*4-13,60,x*4+13,86),outline=fg,width=6)
                line(x,3,12+(12-x)*.7,16)
        elif name=="snap":
            d.arc((12,9,84,81),180,360,fill=fg,width=8)
            for x in (3,21):
                line(x,11,x,21,12+(x-12)*.5,21,12+(x-12)*.5,14)
        elif name=="align":
            for x,h in ((3,3),(8,7),(13,10),(18,5),(22,2)):
                line(x,12-h,x,12+h)
        elif name=="beat":
            line(2,21,9,3,15,3,22,21,2,21)
            line(10,18,18,7)
        elif name in ("sound","mute"):
            line(2,9,6,9,12,4,12,20,6,15,2,15,2,9)
            if name=="sound":
                for r in (7,11):
                    d.arc((44-r*4,48-r*4,44+r*4,48+r*4),313,47,fill=fg,width=6)
            else:
                line(16,9,22,15)
                line(22,9,16,15)
        else:
            line(6,9,12,15,18,9)
            if name=="right":
                im=im.transpose(Image.Transpose.ROTATE_90)
        size = {"play":24,"pause":24,"logo":30,"back":15,"forward":15}.get(name,18)
        result[name]=ImageTk.PhotoImage(im.resize((size,size),Image.LANCZOS),master=app)
    for key,color,x in (("off","#474854",4),("on",P.ACCENT,76)):
        im=Image.new("RGBA",(156,84))
        d=ImageDraw.Draw(im)
        d.rounded_rectangle((0,0,155,83),radius=42,fill=color)
        d.ellipse((x+4,8,x+71,75),fill="#faf9ff")
        result[key]=ImageTk.PhotoImage(im.resize((39,21),Image.LANCZOS),master=app)
    return result


class Segments(ttk.Combobox):
    """同一个选择器支持点击分段和键盘选择。"""
    def __init__(self,parent,var,choices):
        super().__init__(parent,values=list(choices),textvariable=var,state="readonly",width=5)
        self.pack(side="left",expand=True,fill="x")
        cells = {}
        def paint(*_):
            for key,cell in cells.items():
                on = key==var.get()
                cell.configure(bg="#514575" if on else P.CARD_HI,
                               highlightbackground=P.ACCENT if on else P.BORDER)
        for i,key in enumerate(choices):
            cell = cells[key] = tk.Label(self,text=key,font=FONT,fg=P.FG,cursor="hand2",
                                          highlightthickness=1,bd=0)
            cell.place(relx=i/len(choices),relwidth=1/len(choices),relheight=1)
            cell.bind("<Button-1>",lambda e,k=key: var.set(k))
        var.trace_add("write",paint)
        paint()


class StudioMixin(TimelineMixin):
    def build_studio(self,api):
        self.api=api
        theme.apply(self)
        self._P=P
        self.icons=icons(self)
        self.playhead=0.
        self.checker=False
        self.focus_view=False
        self._drag=None
        self.muted=False
        self.zoom_view=tk.StringVar(value="适应")
        self.lead=tk.StringVar(value="0.15")
        self.project_title=tk.StringVar(value="未命名工程")
        self._header()
        divider(self)
        self.vpane=ttk.PanedWindow(self,orient="vertical")
        self.vpane.pack(expand=True,fill="both")
        self.body=ttk.PanedWindow(self.vpane,orient="horizontal")
        self.tracks=ttk.Frame(self.vpane)
        self.vpane.add(self.body,weight=3)
        self.vpane.add(self.tracks,weight=1)
        self.left,self.stage,self.right=[ttk.Frame(self.body) for _ in range(3)]
        for panel,weight in zip((self.left,self.stage,self.right),(1,4,1)):
            self.body.add(panel,weight=weight)
        self._lyrics()
        self._monitor()
        self._settings()
        self.build_tracks()
        self._export_dialog()
        self.log("工作台已就绪    F1 查看快捷键")
        self.bind("<Control-e>",lambda e:self.show_export())
        self.bind("<Control-f>",lambda e:self.search_toggle(True))
        self.bind("<F11>",lambda e:self.toggle_focus())
        self.bind("<Destroy>",lambda e:self.stop_wave() if e.widget==self else None,add="+")

    def _init_sash(self):
        w,h=self.body.winfo_width(),self.vpane.winfo_height()
        if w<100 or self.focus_view:
            return
        self.body.sashpos(0,max(190,int(w*.19)))
        self.body.sashpos(1,w-max(312,int(w*.235)))
        self.vpane.sashpos(0,h-max(180,int(h*.29)))
        if bool(self.position_frame.winfo_manager()) != (h>=895):
            self.fold_position()
        if h>=895 and not self.log_visible:
            self._toggle_log()
        self.refresh_preview()

    def _header(self):
        top=row(self,14,5)
        label(top,"  字幕工具     ",image=self.icons["logo"],compound="left",style="Brand.TLabel")
        for title,items in [
            ("文件",[("打开工程","Ctrl+O",self.open_project),("保存工程","Ctrl+S",self.save_project),
                    ("另存为","Ctrl+Shift+S",lambda:self.save_project(True)),("选择视频","",self.pick_video),
                    ("导入歌词","",self.import_txt),("导出","Ctrl+E",self.show_export)]),
            ("编辑",[("撤销","Ctrl+Z",self.undo),("重做","Ctrl+Y",self.redo),
                    ("查找歌词","Ctrl+F",lambda:self.search_toggle(True)),("出片检查","",self.show_preflight)]),
            ("视图",[("专注预览","F11",self.toggle_focus),("透明网格","",self.toggle_checker),
                    ("重画预览","",self.refresh_preview),("显示或隐藏日志","",self._toggle_log),
                    ("恢复布局","",self._init_sash)])]:
            menu=tk.Menu(top,tearoff=0,bg=P.CARD_HI,fg=P.FG,activebackground=P.ACCENT_D,
                         activeforeground=P.FG,font=FONT)
            for name,key,fn in items:
                menu.add_command(label=name,accelerator=key,command=fn)
            b=button(top,title,None)
            b.configure(command=lambda w=b,m=menu:m.tk_popup(w.winfo_rootx(),w.winfo_rooty()+w.winfo_height()))
        button(top,"帮助",self.show_help)
        button(top,"",self.undo,"undo")
        button(top,"",self.redo,"redo")
        button(top,"导出",self.show_export,"export","right",True)
        button(top,"选择视频",self.pick_video,side="right")
        project = tk.Menu(top,tearoff=0,bg=P.CARD_HI,fg=P.FG,activebackground=P.ACCENT_D,
                          activeforeground=P.FG,font=FONT)
        project.add_command(label="打开工程…",command=self.open_project,accelerator="Ctrl+O")
        project.add_command(label="保存工程",command=self.save_project,accelerator="Ctrl+S")
        project.add_command(label="另存为…",command=lambda:self.save_project(True),accelerator="Ctrl+Shift+S")
        self.title_btn=ttk.Menubutton(top,textvariable=self.project_title,menu=project,
                                      style="Project.TMenubutton",width=19)
        self.title_btn.pack(anchor="center",fill="none")

    def _tabs(self,parent,names,callback):
        f=row(parent,10)
        tabs=[]
        def switch(i):
            if callback(i) is False:
                return
            for j,(text,bar) in enumerate(tabs):
                text.configure(fg=P.ACCENT if j==i else P.FG_DIM)
                bar.configure(bg=P.ACCENT if j==i else P.CARD)
        for i,name in enumerate(names):
            col=ttk.Frame(f)
            col.pack(side="left",padx=(2,20))
            text=tk.Label(col,text=name,bg=P.CARD,font=(FONT[0],-15,"bold"),cursor="hand2",padx=6,pady=9)
            text.pack()
            bar=tk.Frame(col,height=3)
            bar.pack(fill="x")
            tabs.append((text,bar))
            for widget in (text,bar):
                widget.bind("<Button-1>",lambda e,j=i:switch(j))
        divider(parent)
        return f,switch

    def _lyrics(self):
        self.filter=tk.StringVar()
        self.rows=[]
        def show(idx):
            if self.beat_mode and not idx:
                return False
            self.raw=bool(idx)
            (self.lyric if idx else self.list_frame).tkraise()
            if idx:
                self.lyric.tag_remove("sel","1.0","end")
                self.lyric.see("insert")
            elif hasattr(self,"_line"):
                self._reparse()
                self.draw_rows(True)
        f,self.lyrics_tab=self._tabs(self.left,["逐句","原文"],show)
        button(f,"",self.add_line,"plus","right")
        button(f,"",self.search_toggle,"search","right")
        self.searchbar=ttk.Frame(self.left)
        self.searchbox=ttk.Entry(self.searchbar,textvariable=self.filter)
        self.searchbox.pack(fill="x",expand=True,side="left")
        self.searchbox.bind("<Escape>",lambda e:self.search_toggle())
        self.filter.trace_add("write",lambda *_:self.draw_rows())
        foot=row(self.left,7,8,side="bottom")
        button(foot,"点拍",self._toggle_beat,"beat")
        ttk.Spinbox(foot,textvariable=self.offset,from_=-3600,to=3600,increment=.05,
                    format="%.2f",width=6).pack(side="right")
        ttk.Label(foot,text="偏移 (秒)  ",style="Hint.TLabel").pack(side="right")
        self.bf=ttk.Frame(self.left)
        f=row(self.bf,6)
        self.btn_play=button(f,"播放",self.audio_toggle)
        button(f,"本句",self.beat_play_here)
        self.btn_beat=button(f,"开始点拍",self.beat_toggle)
        for b in f.winfo_children():
            b.configure(padding=(4,5))
        f=row(self.bf,12,4)
        label(f,"提前量 (秒) ")
        ttk.Entry(f,width=6,textvariable=self.lead).pack(side="right")
        for var in (self.pos_txt,self.beat_txt):
            ttk.Label(self.bf,textvariable=var,style="Hint.TLabel",wraplength=210).pack(anchor="w",padx=12)
        self.stack=ttk.Frame(self.left)
        self.stack.pack(fill="both",expand=True)
        self.stack.columnconfigure(0,weight=1)
        self.stack.rowconfigure(0,weight=1)
        self.list_frame=ttk.Frame(self.stack)
        self.list_frame.grid(row=0,column=0,sticky="nsew")
        self.listing=c=tk.Canvas(self.list_frame,width=1,height=1,bg=P.BG,highlightthickness=0,
                                 cursor="hand2",yscrollincrement=12)
        self.cue_row_height=56
        self.list_font=tkfont.Font(root=self,family=FONT[0],size=-15)
        self.list_metadata_font=tkfont.Font(root=self,family=MONO[0],size=-13)
        bar=ttk.Scrollbar(self.list_frame,command=c.yview)
        c.configure(yscrollcommand=bar.set)
        c.pack(side="left",expand=True,fill="both")
        bar.pack(side="right",fill="y")
        c.bind("<Configure>",lambda e:self.draw_rows())
        c.bind("<MouseWheel>",lambda e:c.yview_scroll(-int(e.delta/40),"units"))
        c.bind("<Button-1>",self.pick_row)
        c.bind("<Double-1>",lambda e:self.pick_row(e,True))
        c.bind("<B1-Motion>",self.drag_cue_row)
        c.bind("<ButtonRelease-1>",self.drop_cue_row)
        c.bind("<Delete>",lambda e:self.delete_cues())
        c.bind("<Control-c>",self.copy_cues)
        c.bind("<Control-v>",lambda e:self.paste_cues())
        c.bind("<Button-3>",self.cue_list_menu)
        c.bind("<Alt-Up>",lambda e:self.reorder_cue(-1))
        c.bind("<Alt-Down>",lambda e:self.reorder_cue(1))
        self.lyric=self.api.DarkText(self.stack,width=1,height=1,wrap="char",font=FONT,
                    bg=P.CARD,fg=P.FG,insertbackground=P.ACCENT,selectbackground=P.ACCENT_D,
                    selectforeground=P.FG,relief="flat",padx=12,pady=10,spacing3=7,undo=False)
        self.lyric.grid(row=0,column=0,sticky="nsew")
        self.lyric.text.bind("<Button-1>",lambda e:self.pause_for_edit(),add="+")
        self.lyrics_tab(0)

    def pause_for_edit(self):
        if self._pv_playing:
            self.preview_stop()
            self.refresh_preview()

    def draw_rows(self,follow=False):
        c=self.listing
        w=c.winfo_width()
        c.delete("all")
        query=self.filter.get().casefold()
        self.filtered=[r for r in self.rows if query in r["text"].casefold()]
        height=self.cue_row_height=46 if 1<c.winfo_height()<485 else 56
        total=height*len(self.filtered)
        c.configure(scrollregion=(0,0,w,total))
        if not total:
            c.create_text(18,24,anchor="w",text="没有匹配的歌词" if query else "点击 + 添加歌词",fill=P.FG_DIM,font=FONT)
        offset=self.offset_value()
        for i,r in enumerate(self.filtered):
            y=i*height
            hot=r["line"] in getattr(self,"selected_lines",())
            if hot:
                c.create_rectangle(0,y,w,y+height,fill=SELECT,width=0)
                c.create_rectangle(0,y,4,y+height,fill=P.ACCENT,width=0)
                if follow and (y<c.canvasy(0) or y+height>c.canvasy(c.winfo_height())):
                    c.yview_moveto(max(0,y-height)/total)
            t=r["t0"]
            stamp="待点拍"
            if t is not None:
                t+=offset
                stamp=("−" if t<0 else "")+self.api.fmt_mmss(abs(t))
            c.create_text(14,y+13,text=stamp,
                          anchor="w",font=self.list_metadata_font,fill=P.ACCENT if hot else P.FG_DIM)
            entry = self._cue_data.get(str(r["line"]),{}) if hasattr(self,"_cue_data") else {}
            card = entry.get("preset_name") or style_bank.card_name(entry)
            mark = card or r["style"]
            available=w-39-self.list_metadata_font.measure(stamp)
            if mark and mark!="D" and available>18:
                c.create_text(w-12,y+13,text=self.fit_caption(mark,self.list_metadata_font,available),
                              fill=P.ACCENT,font=self.list_metadata_font,anchor="e")
            text=self.fit_caption(r["text"].replace("\\n"," "),self.list_font,w-26)
            c.create_text(14,y+height-14,text=text,anchor="w",fill=P.FG,font=self.list_font)
            c.create_line(12,y+height-1,w-4,y+height-1,fill=P.BORDER)

    @staticmethod
    def fit_caption(text,font,width):
        if width<font.measure("…"):
            return ""
        if font.measure(text)<=width:
            return text
        left,right=0,len(text)
        while left<right:
            middle=(left+right+1)//2
            if font.measure(text[:middle]+"…")<=width:
                left=middle
            else:
                right=middle-1
        return text[:left]+"…"

    def pick_row(self,e,edit=False):
        i=int(self.listing.canvasy(e.y)//self.cue_row_height)
        if self.beat_mode or not 0<=i<len(self.filtered):
            return
        self.listing.focus_set()
        self.select_cue(self.filtered[i]["line"],getattr(e,"state",0),locate=False)
        self._cue_row_drag = None if edit or e.state & 5 or self.filter.get() else (i,e.y)
        if edit:
            self.lyrics_tab(1)
            self.lyric.tag_remove("sel","1.0","end")
            self.lyric.mark_set("insert",f"{self._line}.end")
            self.lyric.text.focus_set()

    def drag_cue_row(self,event):
        origin = getattr(self,"_cue_row_drag",None)
        self.listing.delete("cue_drop")
        if origin and abs(event.y-origin[1])>6:
            y = self.listing.canvasy(event.y)
            index = int(y//self.cue_row_height)
            if 0<=index<len(self.filtered):
                boundary = (index+int(index>origin[0]))*self.cue_row_height
                self.listing.create_line(0,boundary,self.listing.winfo_width(),boundary,
                                         fill=P.ACCENT,width=2,tags="cue_drop")

    def drop_cue_row(self,event):
        origin = getattr(self,"_cue_row_drag",None)
        self._cue_row_drag = None
        self.listing.delete("cue_drop")
        if origin and abs(event.y-origin[1])>6:
            index = int(self.listing.canvasy(event.y)//self.cue_row_height)
            if 0<=index<len(self.filtered) and index!=origin[0]:
                self.reorder_cue(index-origin[0])

    def cue_list_menu(self,event):
        index = int(self.listing.canvasy(event.y)//self.cue_row_height)
        if not 0<=index<len(self.filtered) or self.beat_mode:
            return
        line = self.filtered[index]["line"]
        if line not in self.selected_lines:
            self.select_cue(line,locate=False)
        self.listing.focus_set()
        menu = tk.Menu(self,tearoff=False)
        if len(self.selected_lines)==1:
            menu.add_command(label="上移",command=lambda:self.reorder_cue(-1))
            menu.add_command(label="下移",command=lambda:self.reorder_cue(1))
            menu.add_command(label="复制样式",command=self.copy_cue_style)
        menu.add_command(label="复制所选字幕",command=self.copy_cues)
        if getattr(self,"_copied_cues",None):
            menu.add_command(label="粘贴到播放头",command=self.paste_cues)
        if getattr(self,"_copied_cue_style",None):
            menu.add_command(label="粘贴样式",command=self.paste_cue_style)
            menu.add_command(label="选择性粘贴样式",command=self.paste_cue_style_parts)
        menu.add_command(label="更换风格",command=lambda:self.show_gallery(tuple(self.selected_lines)))
        menu.add_command(label="删除所选字幕",command=self.delete_cues)
        menu.tk_popup(event.x_root,event.y_root)

    def reorder_cue(self,direction):
        if self.beat_mode or len(self.selected_lines)!=1:
            return "break"
        self.cue_panel.flush()
        self.preview_stop()
        self._reparse()
        line = next(iter(self.selected_lines))
        current = next((i for i,r in enumerate(self.rows) if r["line"]==line),None)
        if current is None or not 0<=current+direction<len(self.rows):
            return "break"
        target = current+direction
        lo,hi = sorted((current,target))
        slots = self.rows[lo:hi+1]
        if len({r["t0"] is None for r in slots})!=1:
            self.status.set("已定时字幕与待点拍歌词分别排序")
            return "break"
        moved = list(slots)
        moved.insert(target-lo,moved.pop(current-lo))
        segments = {s["_line"]:s for s in self.segs}
        for slot,source in zip(slots,moved):
            if slot["line"] in segments:
                dur = segments[slot["line"]]["dur"]
                beats = source["params"].get("beats",[])
                if beats and beats[-1]>=dur:
                    self.status.set("目标时段短于逐字拍点，无法排序")
                    return "break"
        self.commit_edit()
        items = self.cue_data()
        for r in slots:
            self.identify_cue(items,r["line"])
        originals = {r["line"]:items.pop(str(r["line"])) for r in slots}
        for slot,source in zip(slots,moved):
            dest = slot["line"]
            item = originals[source["line"]]
            if dest in segments:
                item["duration"] = segments[dest]["dur"]
            if item:
                items[str(dest)] = item
            self.set_line_time(dest,slot["t0"],source["text"],source["suffix"])
        line = self.rows[target]["line"]
        self.finish_cue_timing(items,{line},line)
        return "break"

    def search_toggle(self,force=False):
        if self.beat_mode:
            return
        if self.focus_view:
            self.toggle_focus()
        if self.searchbar.winfo_manager() and not force:
            self.searchbar.pack_forget()
            self.filter.set("")
        else:
            self.lyrics_tab(0)
            self.searchbar.pack(before=self.stack,fill="x",padx=10,pady=5)
            self.searchbox.focus_set()

    def add_line(self):
        if self.beat_mode:
            return
        self.preview_stop()
        self._pv_paused_at=None
        self.lyrics_tab(1)
        self.filter.set("")
        self.commit_edit()
        idx=self.lyric.index("insert linestart")
        t=self.playhead-self.offset_value()
        self.lyric.insert(idx+" lineend","\n["+self.api.fmt_mmss(max(0,t))+"] ")
        self.lyric.mark_set("insert",idx+" +1 lines lineend")
        self.lyric.tag_remove("sel","1.0","end")
        self.lyric.see("insert")
        self.lyric.text.focus_set()

    def _toggle_beat(self):
        if self.show_beat.get():
            if self.beat_mode:
                self.beat_end()
            self.bf.pack_forget()
        else:
            self.lyrics_tab(1)
            self.bf.pack(side="bottom",before=self.stack,fill="x")
        self.show_beat.set(not self.show_beat.get())

    def _monitor(self):
        f=row(self.stage,10,6)
        label(f,"  预览   ",font=(FONT[0],-15))
        meta=label(f,"",textvariable=self.meta_txt,style="Hint.TLabel",cursor="hand2")
        meta.pack_forget()
        meta.bind("<Button-1>",lambda e:self.material_info())
        button(f,"",self.toggle_focus,"fit","right")
        self.grid_btn=button(f,"",self.toggle_checker,"grid","right")
        self.guides=tk.BooleanVar(self,value=False)
        ttk.Checkbutton(f,text="参考线",variable=self.guides,command=self.refresh_preview).pack(side="right")
        self.loop_btn=ttk.Checkbutton(f,text=" 循环本句",variable=self.loop_line,
                                     command=self.change_loop,style="Custom.TCheckbutton")
        self.loop_btn.pack(side="right",padx=7)
        cb=ttk.Combobox(f,width=5,values=["适应","50%","100%","150%"],state="readonly",
                        textvariable=self.zoom_view)
        cb.pack(side="right",padx=4)
        meta.pack(side="left",fill="x",expand=True)
        cb.bind("<<ComboboxSelected>>",lambda e:self.resize_monitor())
        divider(self.stage)
        context=row(self.stage,11,(2,1),side="bottom")
        self.preview_context=tk.StringVar()
        self.preview_context_label=label(context,"",textvariable=self.preview_context,style="Hint.TLabel")
        self.preview_locate=ttk.Button(context,text="定位本句",style="Ghost.TButton",command=self.locate_cue)
        f=row(self.stage,9,7,side="bottom")
        self.clock=tk.StringVar()
        clock=label(f,"",textvariable=self.clock,foreground=P.ACCENT,font=MONO)
        self.sound_btn=button(f,"",self.toggle_mute,"sound","right")
        controls=ttk.Frame(f)
        def layout(e):
            controls.place(relx=.5 if e.width>540 else .62,rely=.5,anchor="center")
            clock.configure(font=("Consolas",-14 if e.width>540 else -11))
        f.bind("<Configure>",layout)
        for name,cmd in (("prev",lambda:self.step(-1)),("back",lambda:self.step_frame(-1)),
                         ("play",self.preview_toggle),("forward",lambda:self.step_frame(1)),
                         ("next",lambda:self.step(1))):
            b=button(controls,"",cmd,name)
            if name=="play":
                self.btn_playprev=b
        self.preview=tk.Label(self.stage,bg=P.INK,bd=0,highlightthickness=0,width=1,height=1,takefocus=True)
        self.preview.pack(fill="both",expand=True,padx=4)
        self.preview.bind("<Button-1>",self.drag_begin)
        self.preview.bind("<B1-Motion>",self.drag_move)
        self.preview.bind("<ButtonRelease-1>",self.drag_end)
        self.preview.bind("<Double-Button-1>",self.edit_preview_text)
        self.preview.bind("<Motion>",self.preview_pointer)
        for key,dx,dy in (("Left",-1,0),("Right",1,0),("Up",0,-1),("Down",0,1)):
            self.preview.bind(f"<{key}>",lambda e,x=dx,y=dy:self.nudge_preview(x,y))
            self.preview.bind(f"<Shift-{key}>",lambda e,x=dx,y=dy:self.nudge_preview(x*10,y*10))
        self._box=None
        self._tiles=None

    def material_info(self):
        win=tk.Toplevel(self)
        win.title("视频素材")
        win.configure(bg=P.BG)
        win.transient(self)
        label(row(win,16,12),"",textvariable=self.meta_txt)
        entry=ttk.Entry(win,width=62)
        entry.insert(0,self.video.get() or getattr(self,"_missing_video_path",""))
        entry.pack(padx=16,fill="x")
        def load():
            import os
            path=entry.get().strip().strip('"')
            if os.path.isfile(path):
                if self.load_video(path):
                    win.destroy()
            else:
                self.api.messagebox.showwarning("找不到视频","请检查素材路径",parent=win)
        r=row(win,16,12)
        button(r,"载入",load,side="right",primary=True)
        button(r,"浏览",lambda:(win.destroy(),self.pick_video()),side="right")
        entry.bind("<Return>",lambda e:load())
        win.bind("<Escape>",lambda e:win.destroy())

    def toggle_focus(self):
        if self.focus_view:
            self.vpane.add(self.tracks,weight=1)
            self.body.insert(0,self.left,weight=1)
            self.body.add(self.right,weight=1)
            self.update_idletasks()
            a,b,c=self._layout
            self.vpane.sashpos(0,a)
            self.body.sashpos(0,b)
            self.body.sashpos(1,c)
        else:
            self._layout=self.vpane.sashpos(0),self.body.sashpos(0),self.body.sashpos(1)
            self.vpane.forget(self.tracks)
            self.body.forget(self.left)
            self.body.forget(self.right)
        self.focus_view=not self.focus_view
        self.resize_monitor()

    def toggle_checker(self):
        self.checker=not self.checker
        self.grid_btn.configure(style="TButton" if self.checker else "Ghost.TButton")
        self.refresh_preview()

    def toggle_mute(self):
        playing=self._pv_playing
        if playing:
            self.preview_stop()
        self.muted=not self.muted
        self.sound_btn.configure(image=self.icons["mute" if self.muted else "sound"])
        if playing:
            self.preview_toggle()

    def resize_monitor(self):
        if self._pv_playing:
            self.preview_stop()
        self._on_resize()

    def display_size(self):
        w,h=self.info["w"],self.info["h"]
        z=self.zoom_view.get()
        scale=min(self.preview.winfo_width()/w,self.preview.winfo_height()/h) if z=="适应" else float(z[:-1])/100
        scale=min(scale,4096/max(w,h))  # 仅限制预览缓冲区
        return max(2,int(w*scale)),max(2,int(h*scale))

    def display_frame(self,bg,overlay,selected=None,foreground=None):
        size=self.display_size()
        if self.checker:
            if self._tiles is None or self._tiles.size!=size:
                a=Image.new("RGB",(24,24),"#393a42")
                a.paste("#52535b",(0,0,12,12))
                a.paste("#52535b",(12,12,24,24))
                while a.width<size[0] or a.height<size[1]:
                    w,h=a.size
                    b=Image.new("RGB",(w*2,h*2))
                    for x in (0,w):
                        for y in (0,h):
                            b.paste(a,(x,y))
                    a=b
                self._tiles=a.crop((0,0,*size))
            base=self._tiles.copy()
        elif bg is not None:
            base=bg.convert("RGB").resize(size,Image.Resampling.BILINEAR if self._pv_playing else Image.LANCZOS)
        else:
            base=Image.new("RGB",size,"#20232e")
        ink=overlay.resize(size,Image.Resampling.BILINEAR if self._pv_playing else Image.LANCZOS)
        active = selected.resize(size,Image.LANCZOS) if selected is not None else None
        top = foreground.resize(size,Image.LANCZOS) if foreground is not None else None
        self._box=active.getbbox() if active is not None else None
        base=Image.alpha_composite(base.convert("RGBA"),ink)
        if not self._pv_playing:
            self._layers=base,active
            self._foreground=top
        merged = Image.alpha_composite(base,active) if active is not None else base.copy()
        if top is not None:
            merged.alpha_composite(top)
        self.put_image(self.draw_monitor_guides(merged,self._box).convert("RGB"))

    def draw_monitor_guides(self,image,box):
        pen = ImageDraw.Draw(image)
        w,h = image.size
        if self.guides.get() and not self._pv_playing:
            safe = max(1,int(min(w,h)*.055))
            pen.rectangle((safe,safe,w-safe-1,h-safe-1),outline="#86a6b5")
            pen.line((w//2,safe,w//2,h-safe),fill="#698594")
            pen.line((safe,h//2,w-safe,h//2),fill="#698594")
        if box and self.cue_scope and not self.preview_shared():
            l,t,r,b = box
            pen.rectangle(box,outline=P.ACCENT)
            for x,y in ((l,t),(r,t),(l,b),(r,b)):
                pen.rectangle((x-3,y-3,x+3,y+3),fill=P.ACCENT)
        return image

    def put_image(self,im):
        self._photo=ImageTk.PhotoImage(im,master=self)
        self.preview.configure(image=self._photo,text="")

    def hit(self,e):
        if self._pv_playing or not self._box or self.beat_mode or self.preview_shared() or not self.segs:
            return False
        x,y=self.monitor_point(e)
        l,t,r,b=self._box
        return l-6<=x<=r+6 and t-6<=y<=b+6

    def monitor_point(self,e):
        w,h=self._layers[0].size
        return e.x-(self.preview.winfo_width()-w)/2,e.y-(self.preview.winfo_height()-h)/2

    def preview_corner(self,e):
        if not self.cue_scope:
            return False
        x,y = self.monitor_point(e)
        l,t,r,b = self._box
        return min(abs(x-l),abs(x-r))<=7 and min(abs(y-t),abs(y-b))<=7

    def preview_pointer(self,e):
        cursor = ""
        if self.hit(e):
            cursor = "sizing" if self.preview_corner(e) else "fleur"
        self.preview.configure(cursor=cursor)

    def preview_cue(self):
        if len(self.selected_lines)!=1:
            return None
        if 0<=self.cur_idx<len(self.segs) and self.segs[self.cur_idx]["_line"] in self.selected_lines:
            return self.segs[self.cur_idx]
        return next((s for s in self.segs if s["_line"] in self.selected_lines),None)

    def preview_shared(self):
        return self.cue_scope and bool(self.cue_panel.shared)

    def update_preview_context(self,t):
        cue = self.preview_cue()
        outside = cue is not None and not cue["t0"]<=t<cue["t0"]+cue["dur"]
        if self.preview_shared():
            hint = "共享样式 · 预览仅查看"
        elif outside:
            hint = "当前画面不含所选字幕"
        elif cue is not None:
            hint = f"第 {cue['_line']} 行 · 本句预览"
        elif len(self.selected_lines)>1:
            hint = f"已选 {len(self.selected_lines)} 句"
        else:
            hint = "未选中已定时字幕"
        if self.preview_context.get()!=hint:
            self.preview_context.set(hint)
        if outside and not self.preview_locate.winfo_manager():
            self.preview_locate.pack(side="right")
        elif not outside:
            self.preview_locate.pack_forget()

    def drag_begin(self,e):
        if self.hit(e):
            sg=self.preview_cue()
            if sg is None:
                return
            p=self.api.prepare_segment(sg,self.style.get(),self.params())["params"]
            self.preview.focus_set()
            self._drag=e.x,e.y,p["x"],p["y"],sg["_line"]
            self._drag_scale=(self._box,p["size"],90 if p.get("motion")=="大字" else 400) if self.preview_corner(e) else None

    def preview_scale(self,e):
        box,size,limit = self._drag_scale
        l,t,r,b = box
        ox = self._drag[0]-(self.preview.winfo_width()-self._layers[0].width)/2
        oy = self._drag[1]-(self.preview.winfo_height()-self._layers[0].height)/2
        x,y = self.monitor_point(e)
        cx,cy = (l+r)/2,(t+b)/2
        ratio = math.hypot(x-cx,y-cy)/max(1,math.hypot(ox-cx,oy-cy))
        return max(8,min(limit,round(size*ratio)))

    def drag_move(self,e):
        if self._drag:
            x,y,_,_,_=self._drag
            base,ink=self._layers
            out=base.copy()
            if self._drag_scale:
                box,old,_ = self._drag_scale
                l,t,r,b = box
                ratio = self.preview_scale(e)/old
                crop = ink.crop(box).resize((max(1,round((r-l)*ratio)),max(1,round((b-t)*ratio))),Image.LANCZOS)
                xx,yy = (l+r-crop.width)//2,(t+b-crop.height)//2
                out.alpha_composite(crop,(xx,yy))
                box = (xx,yy,xx+crop.width,yy+crop.height)
            else:
                dx,dy = e.x-x,e.y-y
                out.alpha_composite(ink,(dx,dy))
                l,t,r,b = self._box
                box = (l+dx,t+dy,r+dx,b+dy)
            if self._foreground is not None:
                out.alpha_composite(self._foreground)
            self.put_image(self.draw_monitor_guides(out,box).convert("RGB"))

    def drag_end(self,e):
        if self._drag:
            x,y,px,py,line=self._drag
            size = self.preview_scale(e) if self._drag_scale else None
            self._drag=None
            self._drag_scale=None
            if self.selected_lines!={line} or self._pv_playing or self.preview_shared() or abs(e.x-x)+abs(e.y-y)<3:
                self.refresh_preview()
                return
            if size is not None:
                self.apply_cue_style(fields={"size":str(size)},lines=[line])
                return
            w,h=self._layers[0].size
            if self.cue_scope:
                position = {key:f"{min(1,max(0,v)):.4f}" for key,v in
                            (("pos_x",px+(e.x-x)/w),("pos_y",py+(e.y-y)/h))}
                self.apply_cue_style(fields=position,lines=[line])
                return
            for key,v in (("x",px+(e.x-x)/w),("y",py+(e.y-y)/h)):
                self.line_fields[key].set(f"{min(1,max(0,v)):.4f}")
            self.apply_line()

    def nudge_preview(self,dx,dy):
        cue = self.preview_cue()
        if cue and self._box and not self._pv_playing and not self.beat_mode and not self.preview_shared():
            p = self.api.prepare_segment(cue,self.style.get(),self.params())["params"]
            values = {"pos_x":p["x"]+dx/self.info["w"],"pos_y":p["y"]+dy/self.info["h"]}
            self.apply_cue_style(fields={k:f"{max(0,min(1,v)):.6f}" for k,v in values.items()})
        return "break"

    def edit_preview_text(self,event):
        if not self.hit(event):
            return "break"
        self._drag = None
        cue = self.preview_cue()
        row = next(r for r in self.rows if r["line"]==cue["_line"])
        value = simpledialog.askstring("编辑本句","字幕文字",initialvalue=row["text"],parent=self)
        if value and value.strip() and value!=row["text"]:
            self.commit_edit()
            data = self.cue_data()
            self.set_line_time(row["line"],row["t0"],value.strip().replace("\n","\\n"),row["suffix"])
            self.finish_cue_timing(data,{row["line"]},row["line"])
        return "break"

    gallery=None

    def show_gallery(self, lines=None):
        if self.beat_mode:
            self.status.set("请先结束点拍")
            return
        if self.gallery is not None:
            self.gallery.lift()
            return self.gallery
        self.pause_for_edit()
        if lines is None and self.cue_scope:
            lines = tuple(self.selected_lines)
        if lines is not None and not lines:
            self.status.set("请先选中要套用风格的字幕")
            return
        self.gallery=Gallery(self,lines)
        return self.gallery

    def change_layout(self,event=None):
        name=self.layout_choice.get()
        self.vertical.set(name=="竖排")
        self.arrangement.set("横排" if name=="竖排" else name)
        self.multiline.set(True)
        self.finish_edit()

    def _pen_cards(self,parent):
        """用本地实际字形生成三张小样。点击整组替换笔迹，保留项目排版。"""
        import os
        f=self.pen_panel=row(parent,gap=(0,5))
        self.pen_cards={}
        font=self.api.R.resolve_font(os.path.join(self.api.FONT_DIR,"ShokakiSarari.ttf"))
        ctx=self.api.R.Ctx(224,104,25,font)
        for name,pen in self.api.PENS.items():
            example=Image.new("RGBA",(224,104))
            params=dict(self.api.HAND_STYLES[pen["hand_style"]],font=font,size=49,y=.52,
                        gap=float(pen["spacing"])/100,shear=float(pen["slant"])/100,
                        cross_join=pen["cross_join"],glow=False,dry=pen["texture"]=="干笔",
                        **self.api.THICKNESS[pen["thickness"]])
            self.api.R.style_D(example,2.,0.,3.,"あの夏",params,ctx)
            bounds=example.getbbox()
            if bounds:
                example=example.crop(bounds)
            example.thumbnail((76,32),Image.LANCZOS)
            tile=Image.new("RGBA",(76,36))
            tile.alpha_composite(example,((76-example.width)//2,(36-example.height)//2))
            thumb=ImageTk.PhotoImage(tile,master=self)
            card=tk.Button(f,text=name,image=thumb,compound="top",command=lambda n=name:self.apply_pen(n),
                           relief="flat",bg=P.CARD_HI,fg=P.FG,activebackground=P.ACCENT_D,
                           activeforeground=P.FG,cursor="hand2",font=(FONT[0],-13),bd=0,pady=3)
            card.photo=thumb
            card.pack(side="left",expand=True,fill="x",padx=2)
            self.pen_cards[name]=card
        def update(*_):
            for name,card in self.pen_cards.items():
                pen=self.api.PENS[name]
                match=(self.style.get()=="D" and self.collection.get()!="月光 Live"
                       and self.font_label.get()==self.api.HAND_FONT
                       and self.write_on.get() and self.natural.get()
                       and all(getattr(self,key).get()==value for key,value in pen.items()))
                card.configure(bg=SELECT if match else P.CARD_HI,fg=P.ACCENT if match else P.FG)
        for key in (*next(iter(self.api.PENS.values())),"style","collection","font_label","write_on","natural"):
            getattr(self,key).trace_add("write",update)
        update()

    def _settings(self):
        from cue_inspector import CueInspector
        def select_tab(i):
            if hasattr(self,"cue_panel"):
                self.cue_panel.flush()
            self.cue_scope = bool(i)
            panels[i].tkraise()
            if hasattr(self,"cue_panel"):
                self.refresh_preview()
        f,self.settings_tab=self._tabs(self.right,["工程样式","本句"],select_tab)
        self.logframe=ttk.Frame(self.right)
        self.logbox=self.api.DarkText(self.logframe,width=1,height=3,wrap="char",bg=P.INK,fg=P.FG_DIM,
                                      font=MONO,relief="flat",padx=8,pady=5,state="disabled")
        self.logbox.pack(expand=True,fill="both")
        self.log_visible=False
        self.inside=ttk.Frame(self.right)
        self.inside.pack(fill="both",expand=True)
        self.inside.columnconfigure(0,weight=1)
        self.inside.rowconfigure(0,weight=1)
        panels=[ttk.Frame(self.inside) for _ in range(2)]
        for panel in panels:
            panel.grid(row=0,column=0,sticky="nsew")
        self.settings_tab(0)
        # 原文的行尾标记仍由旧的编辑命令读取和写回。
        self.line_style=tk.StringVar(value="跟随全局")
        self.line_fields={key:tk.StringVar() for key in ("x","y","size")}
        cue_canvas = tk.Canvas(panels[1],bg=P.CARD,highlightthickness=0,width=1,height=1)
        cue_scroll = ttk.Scrollbar(panels[1],command=cue_canvas.yview)
        cue_scroll.pack(side="right",fill="y")
        cue_canvas.pack(fill="both",expand=True)
        cue_canvas.configure(yscrollcommand=cue_scroll.set,yscrollincrement=18)
        self.cue_panel = CueInspector(cue_canvas,self)
        panel_window = cue_canvas.create_window(0,0,window=self.cue_panel,anchor="nw")
        self.cue_panel.bind("<Configure>",lambda e:cue_canvas.configure(scrollregion=cue_canvas.bbox("all")))
        cue_canvas.bind("<Configure>",lambda e:cue_canvas.itemconfigure(panel_window,width=e.width))
        def bind_cue_scroll(widget):
            if not isinstance(widget,ttk.Combobox):
                widget.bind("<MouseWheel>",lambda e:cue_canvas.yview_scroll(-int(e.delta/120),"units"))
            for child in widget.winfo_children():
                bind_cue_scroll(child)
        bind_cue_scroll(cue_canvas)
        c=self.inspector=tk.Canvas(panels[0],bg=P.CARD,highlightthickness=0,width=1,height=1)
        sb=ttk.Scrollbar(panels[0],command=c.yview)
        sb.pack(side="right",fill="y")
        c.pack(expand=True,fill="both")
        c.configure(yscrollcommand=sb.set,yscrollincrement=18)
        sf=ttk.Frame(c,padding=(16,9,9,12))
        window=c.create_window(0,0,window=sf,anchor="nw")
        sf.bind("<Configure>",lambda e:c.configure(scrollregion=c.bbox("all")))
        c.bind("<Configure>",lambda e:c.itemconfigure(window,width=e.width))
        def roll(e):
            if str(e.widget).startswith(str(c)+".") or e.widget==c:
                c.yview_scroll(-int(e.delta/40),"units")
        c.bind("<MouseWheel>",roll)
        def route_scroll(widget):
            for child in widget.winfo_children():
                child.bind("<MouseWheel>",lambda e:(roll(e),"break")[1])
                route_scroll(child)
        def field(name,width=6,parent=sf):
            f=row(parent,gap=6)
            label(f,name,width=width)
            return f
        def spin(f,var,low=0,high=60,inc=.05):
            ttk.Spinbox(f,textvariable=var,from_=low,to=high,increment=inc,width=5,
                        format="%.2f" if inc<1 else "%.0f").pack(side="left",fill="x",expand=True)
        def switch(f,name,var,side="right"):
            b=button(f,name,lambda:var.set(not var.get()),side=side,padding=(4,4))
            def paint(*_):
                b.configure(image=self.icons["on" if var.get() else "off"],compound="right")
            var.trace_add("write",paint)
            paint()
        def swatch(f,hexcolor,cmd):
            box=tk.Frame(f,bg=P.CARD_HI,highlightthickness=1,highlightbackground="#50515e")
            box.pack(side="left",padx=4)
            b=tk.Button(box,bg=hexcolor,width=2,font=(FONT[0],-10),relief="flat",
                        bd=0,pady=1,padx=1,cursor="hand2",command=cmd)
            b.pack(side="left",padx=6,pady=4)
            arrow=tk.Label(box,image=self.icons["down"],bg=P.CARD_HI,cursor="hand2",bd=0)
            arrow.pack(side="left",padx=(1,4))
            arrow.bind("<Button-1>",lambda e:cmd())
            return b
        library=row(sf,gap=(0,7))
        self.family_label=label(library,"",font=(FONT[0],-15,"bold"),foreground=P.ACCENT)
        self.library_btn=button(library,"风格库   Ctrl+G",self.show_gallery,"grid","right")
        self._pen_cards(sf)
        live_panel=self.live_panel=ttk.Frame(sf)
        selectors=row(live_panel,gap=3)
        label(selectors,"全局风格",width=9)
        self.live_buttons={}
        for part,name in style_bank.LIVE_CARDS.items():
            b=tk.Button(selectors,text=part,command=lambda n=name:self.apply_collection(n),
                        font=(FONT[0],-14,"bold"),relief="flat",bd=0,pady=5,cursor="hand2",
                        activebackground=P.ACCENT_D,activeforeground=P.FG)
            b.pack(side="left",fill="x",expand=True,padx=2)
            self.live_buttons[part]=b
        verse=self.verse_panel=ttk.Frame(live_panel)
        chorus=self.chorus_panel=ttk.Frame(live_panel)
        def number_row(parent,caption,var,low,high,step):
            f=field(caption,14,parent)
            spin(f,var,low,high,step)
            return f
        def choice_row(parent,caption,var,choices):
            f=field(caption,10,parent)
            ttk.Combobox(f,textvariable=var,values=choices,width=8,state="readonly").pack(side="left",fill="x",expand=True)
        number_row(verse,"打字时长   秒",self.enter_dur,0,60,.05)
        number_row(verse,"整句最短停留   秒",self.hold_time,0,60,.05)
        number_row(verse,"退格时长   秒",self.exit_dur,0,60,.05)
        number_row(verse,"光标粗细   %",self.cursor_width,0,25,1)
        number_row(verse,"闪烁频率   Hz",self.blink_hz,0,5,.1)
        ttk.Label(verse,text="光标粗细为 0 时隐藏，频率为 0 时常亮。短句自动压缩打字和退格时长。",
                  style="Hint.TLabel",wraplength=240).pack(anchor="w",pady=3)
        choice_row(chorus,"切字模式",self.cut_mode,style_bank.CUT_MODES)
        interval=self.interval_row=number_row(chorus,"切字间隔   秒",self.cut_interval,.05,2,.05)
        beat=self.live_beat_row=ttk.Frame(chorus)
        button(beat,"点拍本句",self.beat_current_chorus,"beat",primary=True)
        label(beat,"  空格逐字打点",style="Hint.TLabel")
        mode_note=tk.StringVar()
        hint=ttk.Label(chorus,textvariable=mode_note,style="Hint.TLabel",wraplength=240)
        hint.pack(fill="x",pady=3)
        choice_row(chorus,"切换动效",self.cut_fx,style_bank.CUT_EFFECTS)
        effect_time=self.effect_time_row=number_row(chorus,"动效时长   秒",self.cut_duration,0,.5,.01)
        glow_power=number_row(chorus,"发光强度   %",self.glow_strength,0,100,1)
        glow_radius=number_row(chorus,"发光范围   %",self.glow_range,0,100,1)
        divider(live_panel,8)
        def show_live(*_):
            section=style_bank.LIVE_SECTIONS.get(self.collection.get()) if self.style.get()=="M" else None
            if not section:
                live_panel.pack_forget()
                return
            live_panel.pack(fill="x",after=library)
            for part,panel in (("主歌",verse),("副歌",chorus)):
                active=section==part
                self.live_buttons[part].configure(bg=SELECT if active else P.CARD_HI,
                                                   fg=P.ACCENT if active else P.FG_DIM)
                if active:
                    panel.pack(fill="x",after=selectors,pady=(3,0))
                else:
                    panel.pack_forget()
            mode=self.cut_mode.get()
            mode_note.set({"固定间隔":"短句自动加快，最后一个字保留到句尾。",
                           "逐字打点":"按空格依次记录各字，退格撤回，Esc 结束。未打点部分均分剩余时间。"
                           }.get(mode,"按句长均分，空格与换行不占拍。字号为画面短边的百分比。"))
            for widget,show,before in ((interval,mode=="固定间隔",hint),(beat,mode=="逐字打点",hint),
                                       (effect_time,self.cut_fx.get()!="硬切",glow_power)):
                if show:
                    widget.pack(fill="x",before=before,pady=5)
                else:
                    widget.pack_forget()
            for f in (glow_power,glow_radius):
                f.winfo_children()[-1].configure(state="normal" if self.texture.get()=="柔光" else "disabled")
        for var in (self.style,self.collection,self.cut_mode,self.cut_fx,self.texture):
            var.trace_add("write",show_live)
        show_live()
        self.compat=ttk.Frame(sf)
        label(self.compat,"旧工程  ",style="Hint.TLabel")
        label(self.compat,"",textvariable=self.style_label)
        self.legacy_color=swatch(self.compat,"#c8102e",self.pick_color)
        switch(self.compat,"线  ",self.rule)
        anchor=library
        font_caption=tk.StringVar(value="字体")
        def legacy(*_):
            code=self.style.get()
            title="手写" if code=="D" else self.collection.get() or "自定义"
            live=code=="D" and self.collection.get()=="月光 Live"
            if live:
                title="月光 Live"
            font_caption.set("补字字体" if live else "字体")
            self.family_label.configure(text=title if code in ("D","M") else "兼容模式")
            if code=="D":
                self.pen_panel.pack(fill="x",after=library,pady=(0,5))
            else:
                self.pen_panel.pack_forget()
            if code in ("D","M"):
                self.compat.pack_forget()
            else:
                self.compat.pack(fill="x",before=anchor,pady=5)
        self.style.trace_add("write",legacy)
        self.collection.trace_add("write",legacy)
        legacy()
        font_row=row(sf,gap=6)
        label(font_row,"",textvariable=font_caption,width=6)
        self.font_combo=cb=ttk.Combobox(font_row,values=[s for s,fn in self.api.FONT_CHOICES],
                        textvariable=self.font_label,width=9,state="readonly")
        cb.pack(fill="x",expand=True)
        for event in ("<Button-1>","<Down>","<space>","<Alt-Down>"):
            cb.bind(event,self.font_popup)
        cb.bind("<<ComboboxSelected>>",lambda e:self.refresh_preview())
        f=field("字号")
        spin(f,self.size,8,400,1)
        size_input=f.winfo_children()[-1]
        size_unit=tk.StringVar(value="  px     颜色 ")
        label(f,"",textvariable=size_unit)
        self.ink_btn=swatch(f,"#ffffff",self.pick_ink)
        self.weights=Segments(field("粗细"),self.thickness,self.api.THICKNESS)
        divider(sf,10)
        self.layout_choice=tk.StringVar(value="横排")
        layout_row=field("排版")
        self.layout_picker=Segments(layout_row,self.layout_choice,style_bank.LAYOUTS)
        self.layout_choice.trace_add("write",lambda *_:self.change_layout() if not self.sync_layout else None)
        self.sync_layout=False
        def sync(*_):
            self.sync_layout=True
            try:
                self.layout_choice.set("竖排" if self.vertical.get() else self.arrangement.get())
            finally:
                self.sync_layout=False
        self.vertical.trace_add("write",sync)
        self.arrangement.trace_add("write",sync)
        tilted=ttk.Frame(sf)
        label(tilted,"角度 °",width=7)
        spin(tilted,self.angle,-45,45,1)
        motion_row=field("入场")
        self.motion_combo=ttk.Combobox(motion_row,values=style_bank.MOTIONS,textvariable=self.motion,
                                      state="readonly",width=5)
        self.motion_combo.pack(side="left",expand=True,fill="x")
        def motion_selected(_):
            self.write_on.set(True)
            if self.motion.get()=="大字" and self.out_motion.get()=="退格":
                self.out_motion.set("切出")
        self.motion_combo.bind("<<ComboboxSelected>>",motion_selected)
        label(motion_row,"    退场  ")
        self.exit_combo=ttk.Combobox(motion_row,values=style_bank.EXITS,textvariable=self.out_motion,
                                    state="readonly",width=5)
        self.exit_combo.pack(side="left",expand=True,fill="x")
        hand=self.hand_controls=ttk.Frame(sf)
        self.hands=Segments(field("手写幅度",9,hand),self.hand_style,self.api.HAND_STYLES)
        self.join_row=row(hand,gap=1)
        switch(self.join_row,"跨字连笔   ",self.cross_join)
        progressive=ttk.Frame(self.join_row)
        switch(progressive,"逐笔   ",self.write_on,"left")
        rhythm=ttk.Frame(sf)
        label(rhythm,"自然运笔")
        switch(rhythm,"",self.natural)
        surface=field("质感")
        Segments(surface,self.texture,style_bank.TEXTURES)
        edge_row=f=field("边缘")
        self.color_btn=swatch(f,self.shade.get(),self.pick_shade)
        self.shade.trace_add("write",lambda *_:self.color_btn.configure(bg=self.shade.get()))
        Segments(f,self.edge,("无","柔影","描边"))
        timing_row=f=field("入场 秒",7)
        spin(f,self.enter_dur)
        self.enter_input=f.winfo_children()[-1]
        label(f,"    退场   ")
        spin(f,self.exit_dur)
        self.exit_input=f.winfo_children()[-1]
        live_hint=tk.StringVar()
        live_note=ttk.Label(sf,textvariable=live_hint,style="Hint.TLabel",wraplength=245)
        def adapt(*_):
            is_hand=self.style.get()=="D"
            is_new=self.style.get() in ("D","M")
            writing=self.motion.get()=="书写"
            big=self.motion.get()=="大字"
            dedicated=self.style.get()=="M" and self.collection.get() in style_bank.LIVE_SECTIONS
            size_unit.set("  %     颜色 " if big else "  px     颜色 ")
            size_input.configure(to=90 if big else 400)
            self.exit_combo.configure(values=style_bank.EXITS[:-1] if big or is_hand else style_bank.EXITS)
            self.motion_combo.configure(values=style_bank.MOTIONS if is_hand else style_bank.MOTIONS+style_bank.LIVE_MOTIONS)
            if dedicated and self.motion.get() in style_bank.LIVE_MOTIONS:
                live_note.pack_forget()
                motion_row.pack_forget()
                timing_row.pack_forget()
            else:
                if not motion_row.winfo_manager():
                    motion_row.pack(fill="x",before=surface,pady=6)
                    timing_row.pack(fill="x",after=edge_row,pady=6)
            if not dedicated and self.motion.get() in style_bank.LIVE_MOTIONS:
                live_hint.set("字号按画面短边百分比计算。入场 0 按整句均分，每次显示一个字。" if big else
                              "入场控制打字时长，退场选「退格」可逐字删除。用 \\n 分行。")
                live_note.pack(fill="x",after=motion_row,pady=3)
            else:
                live_note.pack_forget()
            if big and dedicated:
                layout_row.pack_forget()
            elif not layout_row.winfo_manager():
                layout_row.pack(fill="x",before=motion_row if motion_row.winfo_manager() else surface,pady=6)
            if self.arrangement.get()=="斜排" and not self.vertical.get() and not big:
                tilted.pack(fill="x",after=layout_row,pady=4)
            else:
                tilted.pack_forget()
            if is_hand:
                hand.pack(fill="x",before=surface)
            else:
                hand.pack_forget()
            if is_hand and writing:
                progressive.pack(side="left")
            else:
                progressive.pack_forget()
            enabled=not is_hand or self.write_on.get()
            if is_new and writing and enabled:
                rhythm.pack(fill="x",before=surface,pady=3)
            else:
                rhythm.pack_forget()
            self.enter_input.configure(state="disabled" if not is_new or self.motion.get()=="静态"
                                      or (writing and not enabled) else "normal")
            self.exit_input.configure(state="disabled" if is_new and self.out_motion.get()=="切出" else "normal")
            for combo in (self.motion_combo,self.exit_combo):
                combo.configure(state="readonly" if is_new else "disabled")
        for var in (self.arrangement,self.vertical,self.style,self.collection,self.write_on,self.motion,self.out_motion):
            var.trace_add("write",adapt)
        adapt()
        f=field("强调词",7)
        self.keyword_entry=ttk.Entry(f,textvariable=self.keyword,width=6)
        self.keyword_entry.pack(side="left",fill="x",expand=True)
        self.accent_btn=swatch(f,"#c8102e",self.pick_color)
        divider(sf,10)
        details=self.position_frame=ttk.Frame(sf)
        def fold():
            if details.winfo_manager():
                details.pack_forget()
                reveal.configure(image=self.icons["right"])
            else:
                details.pack(fill="x",after=heading)
                reveal.configure(image=self.icons["down"])
        self.fold_position=fold
        heading=row(sf)
        reveal=button(heading,"位置与排版",fold,"down")
        details.pack(fill="x")
        f=field("纵向",parent=details)
        self.y_scale=ttk.Scale(f,from_=0.,to=1.,orient="horizontal",length=60,value=.83,command=self._y_slide)
        self.y_scale.pack(side="left",expand=True,fill="x")
        entry=ttk.Entry(f,textvariable=self.pos_y,width=6)
        entry.pack(side="right",padx=(8,0))
        for event in ("<Return>","<FocusOut>"):
            entry.bind(event,lambda e:self._y_typed())
        f=field("横向",parent=details)
        spin(f,self.pos_x,0,1,.01)
        label(f,"   行距 %  ")
        spin(f,self.leading,100,220,1)
        f=field("字距 %",7,details)
        spin(f,self.spacing,0,35,.5)
        label(f,"   倾斜 %  ")
        spin(f,self.slant,-30,30,1)
        f=field("不透明度 %",12,details)
        spin(f,self.opacity,0,100,1)
        switch(field("日文缺字转假名",15,details),"",self.kana)
        f=field("重叠 (秒)",8,details)
        spin(f,self.overlap)
        label(f,"    每字   ")
        spin(f,self.write_dur,.05)
        ttk.Label(details,text="书写入场设为 0 时按每字秒数计时。",style="Hint.TLabel",
                  wraplength=248).pack(anchor="w")
        divider(sf,10)
        f=field("预设")
        self.preset_combo=ttk.Combobox(f,textvariable=self.preset_name,width=6)
        self.preset_combo.pack(side="left",expand=True,fill="x")
        self.preset_combo.bind("<<ComboboxSelected>>",lambda e:self.apply_preset())
        button(f,"存为预设",self.save_preset)
        button(f,"管理",self.manage_style_presets)
        route_scroll(c)

    def refresh_cue_panel(self):
        if hasattr(self,"cue_panel"):
            rows = [r for r in self.api.scan_lyric_lines(self.lyric.get("1.0","end-1c"))
                    if r["line"] in self.selected_lines]
            self.cue_panel.display(rows,self.cue_data())

    def _toggle_log(self):
        if self.log_visible:
            self.logframe.pack_forget()
        else:
            self.logframe.pack(side="bottom",fill="x",before=self.inside)
        self.log_visible=not self.log_visible

    def _export_dialog(self):
        win=self.export_win=tk.Toplevel(self)
        win.withdraw()
        win.title("导出字幕")
        win.configure(bg=P.BG)
        win.protocol("WM_DELETE_WINDOW",win.withdraw)
        win.bind("<Escape>",lambda e:win.withdraw())
        win.transient(self)
        win.resizable(False,False)
        f=ttk.Frame(win,padding=24)
        f.pack(expand=True,fill="both")
        label(row(f),"导出字幕",style="Brand.TLabel")
        scope=ttk.Frame(f,style="ExportScope.TFrame",padding=(12,8))
        scope.pack(fill="x",pady=(9,6))
        ttk.Label(scope,text="导出范围",style="ExportScope.TLabel").pack(anchor="w")
        self.export_summary=tk.StringVar(self)
        ttk.Label(scope,textvariable=self.export_summary,style="ExportSummary.TLabel").pack(anchor="w",pady=(4,2))
        r=ttk.Frame(scope,style="ExportScope.TFrame")
        r.pack(fill="x")
        self.range_export_check=ttk.Checkbutton(r,text="只导出所选区间",variable=self.export_region,
                                               command=self.update_export_scope,style="ExportScope.TCheckbutton")
        self.range_export_check.pack(side="left")
        self.update_range_label()
        for name,var in (("输出目录",self.out_dir),("文件名",self.name)):
            r=row(f,gap=9)
            label(r,name,width=9)
            ttk.Entry(r,textvariable=var,width=36).pack(side="left",expand=True,fill="x")
            if var is self.out_dir:
                button(r,"浏览",self.pick_out)
        for title,options in [
            ("透明图层",[("ProRes 4444",self.fmt_prores),("VP9 WebM",self.fmt_webm),("PNG 序列",self.fmt_png)]),
            ("烧录成片",[("H.264 MP4",self.fmt_preview),("ProRes 422",self.fmt_burned)])]:
            r=row(f,gap=7)
            label(r,title,width=9)
            for name,v in options:
                ttk.Checkbutton(r,text=" "+name,variable=v,style="Custom.TCheckbutton").pack(side="left",padx=5)
        ttk.Label(f,text="部分播放器会忽略透明度，导致文字看起来过粗。\n请在剪辑软件中叠加透明层检查，或另选 H.264 成片预览。",
                  style="Hint.TLabel").pack(anchor="w",pady=12)
        self.pbar=ttk.Progressbar(f,mode="determinate",maximum=100)
        self.pbar.pack(fill="x",pady=6)
        self.pbar_txt=ttk.Label(f,text="",style="Mono.TLabel")
        self.pbar_txt.pack(anchor="w")
        r=row(f,gap=6)
        button(r,"出片检查",lambda:self.show_preflight(self.export_region.get()))
        button(r,"打开输出目录",self.open_out)
        self.btn_go=button(r,"开始导出",self.start,side="right",primary=True)
        self.btn_stop=button(r,"取消",self.stop,side="right",state="disabled")
        self.update_export_scope()

    def update_export_scope(self):
        if not hasattr(self,"btn_go"):
            return
        if self._running:
            self.range_export_check.configure(state="disabled")
            return
        self.range_export_check.configure(state="normal" if self.range_bounds() else "disabled")
        bounds = self.export_bounds(True) if self.export_region.get() else None
        start,end = bounds or self.export_bounds()
        count = max(1,round((end-start)*self.info["fps"]))
        title = "导出区间" if bounds else "导出整首"
        fmt = self.api.fmt_mmss
        self.export_summary.set(f"{title}  ·  {fmt(start)} – {fmt(end)}  ·  {end-start:.2f} 秒  ·  {count} 帧")
        self.btn_go.configure(text=title)

    def show_export(self,*,region=False):
        win=self.export_win
        if not self._running:
            self._reparse()
            self.export_region.set(bool(region and self.range_bounds()))
            self.update_export_scope()
        win.update_idletasks()
        x=self.winfo_rootx()+(self.winfo_width()-win.winfo_reqwidth())//2
        y=self.winfo_rooty()+(self.winfo_height()-win.winfo_reqheight())//2
        win.geometry(f"+{x}+{y}")
        win.deiconify()
        win.lift()
