"""本地风格库。卡片只渲染临时参数，选中时才写入撤销历史。"""
import time
import tkinter as tk
from tkinter import ttk

import numpy as np
from PIL import Image, ImageTk
import style_bank
from theme import Palette as P


def sample(app,name):
    family = "手写" if name in app.api.PENS else name
    patch = style_bank.patch(family,app.api)
    if name in app.api.PENS:
        patch.update(app.api.PENS[name])
    state = app.style_state()
    section=style_bank.LIVE_SECTIONS.get(family)
    if section:
        patch=app.live_profiles(state).get(section,patch)
    state.update(patch)
    state.update(pos_x="0.5",pos_y="0.5",size=patch.get("size","74" if family!="极简" else "49"),
                 keyword="呼吸" if family=="设计排版" else "")
    if state["motion"]=="打字":
        state["size"]="74"
    params = style_bank.render_params(state,app.api)
    text = style_bank.CARDS[family][0]
    seg = dict(text=text,style=state["style"],params=params,t0=0.,
               dur=params["enter_dur"]+1.05+params["exit_dur"])
    if params.get("motion")=="大字":
        seg["dur"]=1.6
    return seg


def preset_sample(app,preset,text=None):
    """按已保存的参数为预设绘制样张。"""
    width,height = 288,162
    params = style_bank.render_params(preset,app.api)
    source = app.info["w"],app.info["h"]
    quote = (text or "光の行方").replace("\\n","\n")[:28]
    segment = dict(text=quote,style=preset["style"],t0=0.,dur=4.)
    resolved = app.api.prepare_segment(segment,preset["style"],params,width/max(1,source[0]),
                                       preset["kana"],source)
    font = app.api.R.resolve_font(params.get("font"))
    context = app.api.R.Ctx(width,height,25,font)
    t = .55 if params.get("motion")=="大字" else min(2.75,max(.7,params["enter_dur"]+.15))
    if params.get("motion")=="打字":
        t = app.api.R.typing_times(segment["dur"],params)[0]+.1
    image = Image.new("RGBA",(width,height))
    app.api.R.draw_segment(image,t,resolved,context)
    return image


class Gallery(tk.Toplevel):
    def __init__(self,app,lines=None):
        super().__init__(app)
        self.withdraw()
        self.app=app
        self.lines = lines
        self.title("风格库 · 工程样式" if lines is None else f"风格库 · 所选 {len(lines)} 句")
        self.transient(app)
        self.configure(bg=P.BG)
        self.resizable(False,False)
        self.bind("<Escape>",lambda e:self.destroy())
        self.protocol("WM_DELETE_WINDOW",self.destroy)
        self.job=None
        self.active=None
        self.selected=None
        self.cards={}
        self.tw=min(268,max(180,(app.winfo_screenwidth()-90)//3))
        rows=(len(app.api.PENS)+len(style_bank.CARDS)+1)//3
        self.th=min(126,max(48,(app.winfo_screenheight()-178)//rows-51))
        top=tk.Frame(self,bg=P.BG)
        top.pack(fill="x",padx=21,pady=(16,12))
        titles=tk.Frame(top,bg=P.BG)
        titles.pack(side="left",fill="x",expand=True)
        tk.Label(titles,text="风格库",font=("Microsoft YaHei UI",-21,"bold"),bg=P.BG,fg=P.FG).pack(anchor="w")
        self.target_label = tk.Label(titles,text=self.target_caption(),font=("Microsoft YaHei UI",-13),
                                     bg=P.BG,fg=P.FG_DIM,wraplength=3*self.tw-200,justify="left")
        self.target_label.pack(anchor="w")
        tk.Button(top,text="我的预设",command=self.show_presets,bg=P.CARD_HI,fg=P.FG,
                  activebackground=P.ACCENT_D,activeforeground=P.FG,relief="flat",padx=12).pack(side="right")
        grid=tk.Frame(self,bg=P.BG)
        grid.pack(padx=16)
        for i,name in enumerate([*app.api.PENS,*list(style_bank.CARDS)[1:]]):
            self.make_card(grid,i,name)
        footer=ttk.Frame(self)
        footer.pack(padx=21,pady=(8,12),fill="x")
        self.selection_text=tk.StringVar(self,value="选择一个风格")
        ttk.Label(footer,textvariable=self.selection_text,style="Hint.TLabel").pack(side="left")
        self.apply_btn=ttk.Button(footer,text="套用风格",style="Accent.TButton",state="disabled",
                                  command=self.apply_selected)
        self.apply_btn.pack(side="right")
        self.update_idletasks()
        x=app.winfo_rootx()+(app.winfo_width()-self.winfo_reqwidth())//2
        y=app.winfo_rooty()+(app.winfo_height()-self.winfo_reqheight())//2
        self.geometry(f"+{x}+{y}")
        self.deiconify()
        if lines is not None:
            self.grab_set()

    def target_caption(self):
        if self.lines is None:
            return "套用范围 · 工程样式"
        if len(self.lines)==1:
            line = self.lines[0]
            row = next((r for r in self.app.rows if r["line"]==line),None)
            if row is not None:
                text = row["text"].replace("\\n"," ").replace("\n"," ").strip()
                return f"套用范围 · 第 {line} 行 · {text[:30]}"
        return f"套用范围 · 所选 {len(self.lines)} 句"

    def make_card(self,parent,index,name):
        api=self.app.api
        family="手写" if name in api.PENS else name
        _,desc,light,dark,*_=style_bank.CARDS[family]
        if family=="手写":
            light,dark,desc={
                "日记":("#4b4142","#26212b","月光  /  细长细笔"),
                "夏日":("#304d5f","#162530","自然  /  连笔"),
                "情绪":("#4c3740","#231c26","张扬  /  干笔"),
            }[name]
        # 渐变仅衬托图库里的透明小样，不进入字幕层。
        y,x=np.mgrid[-1:1:complex(0,self.th),-1:1:complex(0,self.tw)]
        shade=np.exp(-((x+.54)**2*.74+(y+.75)**2*.42))[:,:,None]
        rgb=lambda h:np.array(list(bytes.fromhex(h[1:])),float)
        bg=Image.fromarray((rgb(light)*shade+rgb(dark)*(1-shade)).astype(np.uint8))
        seg=sample(self.app,name)
        ctx=api.R.Ctx(self.tw*3,self.th*3,25,api.R.resolve_font(seg["params"].get("font")))
        def frame(t):
            overlay=Image.new("RGBA",(ctx.w,ctx.h))
            api.R.draw_segment(overlay,t,seg,ctx)
            im=bg.copy()
            ink=overlay.resize(im.size,Image.LANCZOS)
            im.paste(ink,(0,0),ink)
            return ImageTk.PhotoImage(im,master=self)
        at=seg["params"]["enter_dur"]+.18
        if family=="氛围":
            at=seg["params"]["enter_dur"]*.66
        card=tk.Frame(parent,bg=P.CARD_HI,highlightthickness=1,highlightbackground=P.BORDER,cursor="hand2")
        card.grid(row=index//3,column=index%3,padx=5,pady=5)
        canvas=tk.Canvas(card,width=self.tw,height=self.th+39,bg=P.CARD_HI,highlightthickness=0,
                         takefocus=True,bd=0,cursor="hand2")
        canvas.pack()
        canvas.still=frame(at)
        canvas.create_image(0,0,anchor="nw",image=canvas.still,tags="sample")
        canvas.create_text(11,self.th+19,anchor="w",text=name,font=("Microsoft YaHei UI",-14,"bold"),fill=P.FG)
        canvas.create_text(self.tw-10,self.th+19,anchor="e",text=desc,font=("Microsoft YaHei UI",-12),fill=P.FG_DIM)
        canvas.bind("<Enter>",lambda e:self.play(name))
        canvas.bind("<Leave>",lambda e:self.stop())
        canvas.bind("<Button-1>",lambda e:self.select(name))
        canvas.bind("<Double-Button-1>",lambda e:self.choose(name))
        canvas.bind("<Return>",lambda e:self.apply_or_select(name))
        canvas.bind("<space>",lambda e:self.select(name))
        canvas.bind("<FocusIn>",lambda e:self.play(name))
        canvas.bind("<FocusOut>",lambda e:self.stop())
        self.cards[name]=(canvas,frame,seg)

    def select(self,name):
        old = self.selected
        self.selected = name
        if old and old!=name and old!=self.active:
            self.cards[old][0].master.configure(highlightbackground=P.BORDER)
        self.cards[name][0].master.configure(highlightbackground=P.ACCENT)
        self.selection_text.set(name)
        self.apply_btn.configure(text="套用「"+name+"」",state="normal")

    def apply_or_select(self,name):
        if self.selected==name:
            self.apply_selected()
        else:
            self.select(name)
        return "break"

    def apply_selected(self):
        if self.selected:
            self.choose(self.selected)

    def play(self,name):
        self.stop()
        self.active=name
        canvas,frame,seg=self.cards[name]
        canvas.master.configure(highlightbackground=P.ACCENT)
        start=time.monotonic()
        def tick():
            t=(time.monotonic()-start)%(seg["dur"]+.18)
            canvas.current=frame(min(t,seg["dur"]))
            canvas.itemconfigure("sample",image=canvas.current)
            self.job=self.after(55,tick)
        tick()

    def stop(self):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job=None
        if self.active is not None:
            c=self.cards[self.active][0]
            c.itemconfigure("sample",image=c.still)
            c.master.configure(highlightbackground=P.ACCENT if self.active==self.selected else P.BORDER)
            self.active=None

    def choose(self,name):
        if self.lines is None:
            self.app.apply_collection(name)
        else:
            self.app.apply_cue_style(card=name,lines=self.lines)
        self.destroy()

    def show_presets(self):
        self.destroy()
        self.app.manage_style_presets(self.lines)

    def destroy(self):
        self.stop()
        self.app.gallery=None
        super().destroy()
