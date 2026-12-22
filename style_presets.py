"""个人预设管理与按属性粘贴。"""
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from PIL import Image, ImageTk

import style_bank


class StylePartsDialog(tk.Toplevel):
    def __init__(self, app, source, lines):
        super().__init__(app)
        self.app, self.source, self.lines = app, source, set(lines)
        self.title(f"选择性粘贴 · {len(self.lines)} 句")
        self.transient(app)
        self.resizable(False,False)
        body = ttk.Frame(self,padding=16)
        body.pack(fill="both",expand=True)
        self.groups = {}
        for name in style_bank.STYLE_GROUPS:
            enabled = self.groups[name] = tk.BooleanVar(self,value=False)
            ttk.Checkbutton(body,text=name,variable=enabled,command=self.update_summary).pack(anchor="w",pady=3)
        self.summary = ttk.Label(body,wraplength=310)
        self.summary.pack(fill="x",pady=(12,8))
        actions = ttk.Frame(body)
        actions.pack(fill="x")
        ttk.Button(actions,text="取消",command=self.destroy).pack(side="right")
        self.apply_button = ttk.Button(actions,text="粘贴所选属性",command=self.apply)
        self.apply_button.pack(side="right",padx=6)
        self.bind("<Escape>",lambda event:self.destroy())
        self.update_summary()
        self.grab_set()

    def selected_groups(self):
        return [name for name,var in self.groups.items() if var.get()]

    def update_summary(self):
        changes,skipped = self.app.selected_cue_fields(self.source,self.selected_groups(),self.lines)
        if not self.selected_groups():
            text = "选择要粘贴的属性。"
        else:
            text = f"将更新 {len(changes)} 句。"
            if skipped:
                examples = "、".join(str(line) for line in sorted(skipped)[:4])
                text += f"第 {examples} 行等共 {len(skipped)} 句含不适用的字段，将保留这些字段原有设置。"
        self.summary.configure(text=text)
        self.apply_button.configure(state="normal" if changes else "disabled")

    def apply(self):
        self.app.apply_cue_components(self.source,self.selected_groups(),self.lines)
        self.destroy()


class StylePresetDialog(tk.Toplevel):
    def __init__(self, app, presets, lines=None):
        super().__init__(app)
        self.app, self.presets = app, presets
        self.lines = None if lines is None else tuple(lines)
        self.title("我的预设")
        self.transient(app)
        self.minsize(480,360)
        self.geometry("560x430")
        body = ttk.Frame(self,padding=12)
        body.pack(fill="both",expand=True)
        target = "工程样式" if lines is None else f"所选 {len(self.lines)} 句"
        ttk.Label(body,text=f"套用到 {target}").pack(anchor="w",pady=(0,8))
        content = ttk.Frame(body)
        content.pack(fill="both",expand=True)
        content.rowconfigure(0,weight=1)
        content.columnconfigure(0,weight=1)
        content.columnconfigure(2,weight=2)
        self.list = ttk.Treeview(content,show="tree",selectmode="browse",height=8)
        self.list.column("#0",width=145,minwidth=90)
        self.list.grid(row=0,column=0,sticky="nsew")
        scrollbar = ttk.Scrollbar(content,command=self.list.yview)
        scrollbar.grid(row=0,column=1,sticky="ns")
        self.list.configure(yscrollcommand=scrollbar.set)
        preview = ttk.Frame(content,padding=(10,0,0,0))
        preview.grid(row=0,column=2,sticky="nsew")
        self.image = ttk.Label(preview,anchor="center")
        self.image.pack(fill="x",pady=(0,7))
        self.info = ttk.Label(preview,wraplength=280,justify="left")
        self.info.pack(fill="x")
        actions = ttk.Frame(body)
        actions.pack(fill="x",pady=(10,0))
        self.buttons = {}
        for label,action in (("保存当前",self.save),("更新",self.update_preset),("重命名",self.rename),
                             ("删除",self.delete),("套用",self.apply),("选择性套用",self.apply_parts)):
            button = self.buttons[label] = ttk.Button(actions,text=label,command=action)
            button.pack(side="left",padx=(0,3))
        self.list.bind("<<TreeviewSelect>>",self.show_selection)
        self.list.bind("<Double-1>",lambda event:self.apply() if self.list.identify_row(event.y) else None)
        self.bind("<Escape>",lambda event:self.destroy())
        self.reload()
        self.grab_set()

    def selected_name(self):
        selection = self.list.selection()
        return self.list.item(selection[0],"text") if selection else None

    def reload(self,name=None):
        if self.list.get_children():
            self.list.delete(*self.list.get_children())
        for preset in self.presets:
            row = self.list.insert("","end",text=preset)
            if preset==name or not self.list.selection():
                self.list.selection_set(row)
                self.list.focus(row)
        self.show_selection()

    def show_selection(self,event=None):
        name = self.selected_name()
        can_save = self.lines is None or len(self.lines)==1
        self.buttons["保存当前"].configure(state="normal" if can_save else "disabled")
        for key in ("更新","重命名","删除","套用","选择性套用"):
            enabled = name and (key!="更新" or can_save) and (key!="选择性套用" or self.lines)
            self.buttons[key].configure(state="normal" if enabled else "disabled")
        if not name:
            self.image.configure(image="")
            self.info.configure(text="保存当前样式后，可在其他工程中再次使用。")
            return
        preset = self.presets[name]
        font, motion = preset["font_label"],preset["motion"]
        unit = "%" if motion=="大字" else " px"
        self.info.configure(text=f"{name}\n{font} · {preset['size']}{unit}\n{motion} / {preset['out_motion']}")
        self.preview(preset)

    def preview(self,preset):
        from gallery import preset_sample
        try:
            caption = next((r["text"] for r in self.app.rows if self.lines and r["line"] in self.lines),None)
            image = preset_sample(self.app,preset,caption)
        except (OSError,ValueError,TypeError) as error:
            self.image.configure(image="")
            self.info.configure(text=self.info.cget("text")+f"\n预览失败 · {error}")
            return
        bg = Image.new("RGB",image.size,"#25252d")
        bg.paste(image,(0,0),image)
        self.image.photo = ImageTk.PhotoImage(bg,master=self)
        self.image.configure(image=self.image.photo)

    def save(self):
        self.save_as(None)

    def update_preset(self):
        name = self.selected_name()
        if name and messagebox.askyesno("更新预设",f"用当前样式替换「{name}」？",parent=self):
            self.save_as(name)

    def save_as(self,name):
        preset = self.app.current_style_preset(self.lines)
        if preset is None:
            return
        replacing = name is not None
        if not replacing:
            name = self.ask_name()
        if not name:
            return
        try:
            data = self.app.read_presets()
            if not replacing and name in data:
                raise ValueError("这个预设名已存在")
            data[name] = preset
            self.commit(data,name)
        except (OSError,ValueError,TypeError) as error:
            self.show_error(error)

    def ask_name(self,original=""):
        result = simpledialog.askstring("预设名称","名称",initialvalue=original,parent=self)
        return result.strip() if result else ""

    def rename(self):
        old = self.selected_name()
        if not old:
            return
        name = self.ask_name(old)
        if not name or name==old:
            return
        try:
            data = self.app.read_presets()
            if name in data:
                raise ValueError("这个预设名已存在")
            self.commit({name if key==old else key:value for key,value in data.items()},name)
        except (OSError,ValueError,TypeError) as error:
            self.show_error(error)

    def delete(self):
        name = self.selected_name()
        if name and messagebox.askyesno("删除预设",f"删除预设「{name}」？",parent=self):
            try:
                data = self.app.read_presets()
                data.pop(name,None)
                self.commit(data)
            except (OSError,ValueError,TypeError) as error:
                self.show_error(error)

    def commit(self,data,selected=None):
        self.app.write_presets(data)
        self.presets = data
        self.reload(selected)

    def show_error(self,error):
        messagebox.showerror("预设操作失败",str(error),parent=self)

    def apply(self):
        name = self.selected_name()
        if name:
            preset = self.presets[name]
            if self.lines is None:
                self.app.apply_project_preset(preset)
            else:
                self.app.apply_cue_preset(preset,name=name,lines=self.lines)
            self.destroy()

    def apply_parts(self):
        name = self.selected_name()
        if name and self.lines:
            self.destroy()
            self.app.paste_cue_style_parts(self.presets[name],self.lines)
