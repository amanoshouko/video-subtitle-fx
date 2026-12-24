"""字幕工具的编辑命令、工程、样式预设和字体菜单。"""
import json
import math
import os
import tempfile
import uuid
from collections import Counter
from copy import deepcopy
from difflib import SequenceMatcher
from music_sync import validate_music
import style_bank
import tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog, messagebox

from PIL import Image, ImageDraw, ImageFont, ImageTk

# 无这些字段的工程使用原来的匀速、白色光晕和无衬底效果。
OLD_PEN = dict(natural=False,texture="柔光",edge="无",shade="#0e121d",
               spacing="1.5",slant="12",opacity="94")
STYLE_KEYS = ("style", "font_label", "size", "pos_x", "pos_y", "vertical",
              "hand_style", "cross_join", "thickness", "rule", "kana", "write_on",
              "write_dur", "enter_dur", "exit_dur", "overlap", *OLD_PEN, *style_bank.DEFAULTS)
TIMING_KEYS = ("offset", "lead")
OUTPUT_KEYS = ("name", "out_dir", "fmt_prores", "fmt_webm", "fmt_png",
               "fmt_preview", "fmt_burned")


def write_json(path, data):
    """同目录落临时文件，完整写入后才替换旧工程。"""
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class EditorMixin:
    def init_editor(self, folder, fonts, styles, split_suffix):
        self.fonts = fonts
        self.styles = dict(styles)
        self.split_suffix = split_suffix
        self.root_dir = Path(folder)
        self.preset_path = self.root_dir / "presets.json"
        self.project_path = None
        self._history_job = None
        self._restoring = False
        self._undo, self._redo = [], []
        self._live_profiles = {}
        self._cue_data = {}
        self._cue_text = self.lyric.get("1.0","end-1c")
        self._cue_mark_lines = set()
        self._cue_mark_text = self._cue_text
        self.selected_lines = set()
        self._history_selection = set()
        self._last = self.snapshot()
        self._saved = self.project_data()
        self._cursor = "1.0"
        self._font_images = {}
        self._menu = None
        self._line = 1
        self.lyric.mark_set("insert", "1.0")
        self.read_line()
        self.lyric.edit_modified(False)
        self.lyric.text.bind("<<Modified>>", self.text_changed)
        self.lyric.text.bind("<ButtonRelease-1>", self.read_line, add="+")
        for key in STYLE_KEYS + TIMING_KEYS:
            getattr(self, key).trace_add("write", self.schedule_edit)
        try:
            self.preset_combo.configure(values=list(self.read_presets()))
        except (ValueError, OSError, TypeError) as e:
            self.log(f"读取预设失败 · {e}")
        bindings = {"<Control-z>": self.undo, "<Control-y>": self.redo,
                    "<Control-s>": self.save_project, "<Control-o>": self.open_project,
                    "<Control-Shift-S>": lambda:self.save_project(True),
                    "<Control-g>": self.show_gallery, "<F1>": self.show_help, "<F5>": self.preview_toggle,
                    "<Alt-Up>":lambda:self.step(-1), "<Alt-Down>":lambda:self.step(1)}
        for key, action in bindings.items():
            def run(event, fn=action):
                fn()
                return "break"
            self.bind(key, run)
            self.lyric.text.bind(key, run)

    def read_line(self, event=None):
        self._line = int(self.lyric.index("insert").split(".")[0])
        if self._line not in self.selected_lines or event is not None:
            self.selected_lines = {self._line}
        if self.lyric.get("1.0","end-1c") == self._last["lyrics"]:
            self._cursor = self.lyric.index("insert")
        line = self.lyric.get(f"{self._line}.0", f"{self._line}.end")
        _,_,style,params,_ = self.split_suffix(line)
        self.line_style.set(style or "跟随全局")
        self.draw_rows(True)
        for k,v in self.line_fields.items():
            v.set(str(params.get(k,"")))
        self.refresh_cue_panel()

    def track_cue_lines(self, text):
        # Gravity keeps the anchors around the original lyric if an identical
        # line is inserted at either boundary.
        lines = set(self._cue_data)
        if text==self._cue_mark_text and lines==self._cue_mark_lines:
            return
        for line in self._cue_mark_lines-lines:
            self.lyric.mark_unset(f"cue_start_{line}",f"cue_end_{line}")
        for line in lines:
            for edge,index,gravity in (("start","0","right"),("end","end","left")):
                name = f"cue_{edge}_{line}"
                self.lyric.mark_set(name,f"{line}.{index}")
                self.lyric.mark_gravity(name,gravity)
        self._cue_mark_lines = lines
        self._cue_mark_text = text

    def cue_data(self):
        text = self.lyric.get("1.0","end-1c")
        if text != self._cue_text and self._cue_data:
            old, new = self._cue_text.split("\n"), text.split("\n")
            remapped = {}
            claimed = set()
            anchored = {}
            for line in self._cue_data.keys() & self._cue_mark_lines:
                start = self.lyric.index(f"cue_start_{line}")
                end = self.lyric.index(f"cue_end_{line}")
                target = start.split(".")[0]
                if (target==end.split(".")[0] and self.lyric.compare(start,"<",end)
                        and self.api.scan_lyric_lines(new[int(target)-1])):
                    anchored.setdefault(target,[]).append(line)
                    claimed.add(line)
            for target,lines in anchored.items():
                if len(lines)==1:
                    remapped[target] = self._cue_data[lines[0]]
            old_times = [self.api.match_time(line)[0] for line in old]
            new_times = [self.api.match_time(line)[0] for line in new]
            old_counts, new_counts = Counter(old_times), Counter(new_times)
            old_lines, new_lines = Counter(old), Counter(new)
            for op, a, b, c, d in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
                if op == "equal" or (op == "replace" and b-a == d-c == 1):
                    pairs = zip(range(a,b),range(c,d))
                else:
                    # 批量改歌词时，用未发生变化的唯一时间戳识别原句。
                    by_time = {new_times[i]:i for i in range(c,d)
                               if new_times[i] is not None and new_counts[new_times[i]]==1}
                    pairs = ((i,by_time[old_times[i]]) for i in range(a,b)
                             if old_counts[old_times[i]]==1 and old_times[i] in by_time)
                for source, target in pairs:
                    source_key,target_key = str(source+1),str(target+1)
                    ambiguous = op=="equal" and (old_lines[old[source]]>1 or new_lines[new[target]]>1)
                    if (source_key in self._cue_data and source_key not in claimed and target_key not in remapped
                            and not ambiguous and self.api.scan_lyric_lines(new[target])):
                        remapped[target_key] = self._cue_data[source_key]
            lost = len(self._cue_data)-len(remapped)
            self._cue_data = remapped
            if lost:
                self.log(f"原文编辑后有 {lost} 句的逐句设置无法匹配。可撤销后使用逐句列表编辑。")
        self._cue_text = text
        self.track_cue_lines(text)
        return self._cue_data

    def cue_style(self, row, data=None, base=None, profiles=None):
        if data is None:
            data = self.cue_data().get(str(row["line"]), {})
        if base is None:
            base = self.style_state()
        if profiles is None:
            profiles = self.live_profiles(base)
        card = style_bank.card_name(data)
        legacy = row.get("style")
        section = style_bank.LIVE_SECTIONS.get(card) if card else legacy if legacy in style_bank.LIVE_CARDS else None
        result = dict(base)
        if section:
            result.update(profiles.get(section) or style_bank.patch(style_bank.LIVE_CARDS[section],self.api))
        elif card:
            family = "手写" if card in self.api.PENS else card
            result.update(style_bank.patch(family,self.api))
            result.update(self.api.PENS.get(card, {}))
        elif legacy:
            result["style"] = legacy
        for short, key in (("x","pos_x"),("y","pos_y"),("size","size")):
            if short in row["params"]:
                result[key] = str(row["params"][short])
        result.update(data.get("fields",{}))
        return result

    def identify_cue(self,data,line):
        item = data.setdefault(str(line),{})
        if "id" not in item:
            item["id"] = uuid.uuid4().hex
        return item

    def apply_cue_style(self, card=None, fields=None, *, reset=False, reset_key=None, lock=False,
                        lines=None, per_line=None, preset_name=None):
        if self.beat_mode:
            return
        lines = self.selected_lines if lines is None else set(lines)
        rows = [r for r in self.api.scan_lyric_lines(self.lyric.get("1.0","end-1c")) if r["line"] in lines]
        if not rows:
            return
        self.pause_for_edit()
        self.commit_edit()
        data = self.cue_data()
        for r in rows:
            key = str(r["line"])
            item = deepcopy(data.get(key, {}))
            if card is not None:
                item.pop("preset_name",None)
                old_card = style_bank.card_name(item) or ""
                saved = item.setdefault("variants", {})
                old_fields = item.pop("fields", {})
                saved[style_bank.CARD_IDS.get(old_card,old_card)] = old_fields
                kept = {k:v for k,v in old_fields.items() if k in ("pos_x","pos_y")}
                kept.update(saved.get(style_bank.CARD_IDS.get(card,card),saved.get(card,{})))
                if card:
                    item["card"] = card
                    item["card_id"] = style_bank.CARD_IDS[card]
                else:
                    item.pop("card",None)
                    item.pop("card_id",None)
                    if r["style"]:
                        line = r["line"]
                        raw = self.lyric.get(f"{line}.0",f"{line}.end")
                        body,_,_,params,_ = self.split_suffix(raw)
                        suffix = self.api.beat_suffix(params.get("beats",[]))
                        suffix += "".join(f" @{k}={params[k]}" for k in ("x","y","size") if k in params)
                        self.lyric.replace(f"{line}.0",f"{line}.end",body+suffix)
                item["fields"] = kept
            if reset:
                item.pop("fields",None)
                item.pop("variants",None)
                item.pop("preset_name",None)
            if reset_key and "fields" in item:
                item["fields"].pop(reset_key,None)
                if not item["fields"]:
                    item.pop("fields")
            if lock:
                state = self.cue_style(r,item)
                item["fields"] = {k:state[k] for k in STYLE_KEYS+("ink","accent") if k!="overlap"}
            if fields:
                item.setdefault("fields",{}).update(fields)
            if per_line and r["line"] in per_line:
                item.setdefault("fields",{}).update(per_line[r["line"]])
            if preset_name is not None:
                if preset_name:
                    item["preset_name"] = preset_name
                else:
                    item.pop("preset_name",None)
            if item:
                data[key] = item
                self.identify_cue(data,key)
            else:
                data.pop(key,None)
        self._cue_text = self.lyric.get("1.0","end-1c")
        self.commit_edit()
        self.redraw_editor()

    def apply_cue_preset(self, preset, *, name=None, lines=None):
        fields = {k:preset[k] for k in STYLE_KEYS+("ink","accent") if k!="overlap"}
        self.apply_cue_style(fields=fields,lines=lines,preset_name=name or "")

    def selected_cue_fields(self, style, groups, lines):
        rows = self.api.scan_lyric_lines(self.lyric.get("1.0","end-1c"))
        changes, skipped = {}, {}
        base = self.style_state()
        profiles = self.live_profiles(base)
        data = self.cue_data()
        for row in rows:
            line = row["line"]
            if line not in lines:
                continue
            current = self.cue_style(row,data.get(str(line),{}),base,profiles)
            fields, unavailable = style_bank.selected_style_fields(style,current,groups)
            if unavailable:
                skipped[line] = unavailable
            changed = {k:v for k,v in fields.items() if v!=current[k]}
            if changed:
                changes[line] = changed
        return changes,skipped

    def apply_cue_components(self, style, groups, lines):
        changes,skipped = self.selected_cue_fields(style,groups,lines)
        if changes:
            self.apply_cue_style(per_line=changes,lines=changes.keys())
        self.status.set(f"已更新 {len(changes)} 句" +
                        (f"，{len(skipped)} 句有不适用的参数" if skipped else ""))
        return changes,skipped

    def copy_cue_style(self):
        self.cue_panel.flush()
        rows = self.api.scan_lyric_lines(self.lyric.get("1.0","end-1c"))
        selected = [r for r in rows if r["line"] in self.selected_lines]
        if len(selected)==1:
            self._copied_cue_style = deepcopy(self.cue_style(selected[0]))
            self.status.set("已复制本句样式")

    def paste_cue_style(self):
        if getattr(self,"_copied_cue_style",None):
            self.apply_cue_preset(self._copied_cue_style)

    def paste_cue_style_parts(self, style=None, lines=None):
        from style_presets import StylePartsDialog
        self.cue_panel.flush()
        if not self.beat_mode:
            selected = tuple(self.selected_lines) if lines is None else tuple(lines)
            source = getattr(self,"_copied_cue_style",None) if style is None else style
            if selected and source:
                return StylePartsDialog(self,source,selected)

    def manage_style_presets(self, lines=None):
        from style_presets import StylePresetDialog
        if self.beat_mode:
            return
        self.cue_panel.flush()
        try:
            presets = self.read_presets()
        except (OSError,ValueError,TypeError) as error:
            messagebox.showerror("预设未载入",str(error),parent=self)
            return
        return StylePresetDialog(self,presets,lines)

    def edit_shared_profile(self, section, fields):
        if self.beat_mode:
            return
        self.commit_edit()
        state = self.snapshot()
        profile = dict(state["live_profiles"].get(section) or
                       {**self.style_state(),**style_bank.patch(style_bank.LIVE_CARDS[section],self.api)})
        profile.update(fields)
        state["live_profiles"][section] = profile
        if state["params"]["collection"] == style_bank.LIVE_CARDS[section]:
            state["params"].update(profile)
        self.restore_preset(state)

    def apply_line(self):
        if self.beat_mode:
            return
        line = self.lyric.get(f"{self._line}.0", f"{self._line}.end")
        body,_,_,params,_ = self.split_suffix(line)
        style = self.line_style.get()
        if not body or body.startswith("#"):
            self.status.set("请先在歌词中选中要调整的一行")
            return
        suffix = "" if style=="跟随全局" else " @"+style
        if "beats" in params:
            suffix += self.api.beat_suffix(params["beats"])
        for key, var in self.line_fields.items():
            raw = var.get().strip()
            if raw:
                try:
                    value = int(raw) if key == "size" else float(raw)
                    big=style=="副歌" or (style=="跟随全局" and self.motion.get()=="大字")
                    lo, hi = (8,90 if big else 400) if key == "size" else (0,1)
                    if not lo <= value <= hi:
                        raise ValueError
                except (ValueError, OverflowError):
                    messagebox.showwarning("本行参数", "横向和纵向填 0~1，字号填 8~90%（副歌）或 8~400 px")
                    return
                suffix += f" @{key}={value}"
        self.commit_edit()
        self.lyric.replace(f"{self._line}.0", f"{self._line}.end", body+suffix)
        self.lyric.mark_set("insert", f"{self._line}.0")
        self.commit_edit()
        self.redraw_editor()

    def live_profiles(self,params):
        # 只替换当前这套，历史记录中的另一套也不能被后续编辑改写。
        profiles=dict(self._live_profiles)
        section=style_bank.LIVE_SECTIONS.get(params["collection"])
        if section and params["style"]=="M":
            profiles[section]={k:params[k] for k in STYLE_KEYS+("ink","accent")}
        return profiles

    def snapshot(self):
        params = {k:getattr(self,k).get() for k in STYLE_KEYS + TIMING_KEYS}
        params.update(ink=list(self.ink), accent=list(self.accent))
        state = {"lyrics":self.lyric.get("1.0","end-1c"), "params":params,
                 "live_profiles":self.live_profiles(params)}
        if self.cue_data():
            state["cues"] = deepcopy(self._cue_data)
        music = self.music_snapshot()
        if music:
            state["music"] = music
        return state

    def text_changed(self, event):
        if self.lyric.edit_modified():
            self.lyric.edit_modified(False)
            if not self.beat_mode:
                self.schedule_edit()

    def schedule_edit(self, *_):
        if self._restoring:
            return
        if self._history_job:
            self.after_cancel(self._history_job)
        self._history_job = self.after(360,self.finish_edit)

    def finish_edit(self):
        self._history_job = None
        text_changed = self.lyric.get("1.0","end-1c") != self._last["lyrics"]
        changed = self.commit_edit()
        if changed and not self.beat_mode:
            self.redraw_editor(update_line=text_changed)
            if not text_changed:
                self.refresh_cue_panel()

    def commit_edit(self):
        cur = self.snapshot()
        changed = cur != self._last
        if changed:
            self._undo.append((self._last, self._cursor, set(self._history_selection)))
            del self._undo[:-80]
            self._redo.clear()
            self._last = cur
        self._cursor = self.lyric.index("insert")
        self._history_selection = set(self.selected_lines)
        return changed

    def redraw_editor(self, update_line=True):
        self._reparse()
        if update_line:
            self.read_line()
        for i, s in enumerate(self.segs):
            if s["_line"] == self._line:
                self.cur_idx = i
                break
        if not self._pv_playing:
            self.refresh_preview()

    def validate_settings(self, params, keys):
        if not isinstance(params, dict):
            raise ValueError("缺少参数表")
        if "motion" in keys:
            for key,default in style_bank.DEFAULTS.items():
                params.setdefault(key,default)
        if "natural" in keys:
            for field,value in OLD_PEN.items():
                params.setdefault(field,value)
        if "cross_join" in keys:
            params.setdefault("cross_join",False)  # 旧工程与预设保留原来的字距和断笔。
        for key in keys:
            if type(params.get(key)) != type(getattr(self,key).get()):
                raise ValueError(f"参数缺失或格式不对 · {key}")
        if "style" in keys:
            if params["cut_mode"] not in style_bank.CUT_MODES or params["cut_fx"] not in style_bank.CUT_EFFECTS:
                raise ValueError("未知的副歌切字模式或动效")
            if (params["motion"] not in style_bank.MOTIONS+style_bank.LIVE_MOTIONS or params["out_motion"] not in style_bank.EXITS
                    or params["arrangement"] not in ("横排","斜排","自由")):
                raise ValueError("未知的动画或排版选项")
            if params["edge"] not in ("无","柔影","描边") or params["texture"] not in style_bank.TEXTURES:
                raise ValueError("未知的笔迹效果")
            shade=params["shade"]
            if len(shade)!=7 or shade[0]!="#" or any(c not in "0123456789abcdefABCDEF" for c in shade[1:]):
                raise ValueError("描边色格式应为 #RRGGBB")
            if params["style"] not in self.styles:
                raise ValueError("未知样式")
            for k in ("ink","accent"):
                rgb = params.get(k)
                if not isinstance(rgb,list) or len(rgb)!=3 or any(
                        type(v)!=int or not 0<=v<=255 for v in rgb):
                    raise ValueError("颜色应为三个 RGB 数值")

    def validate_profiles(self,state):
        profiles=state.get("live_profiles",{})
        if not isinstance(profiles,dict):
            raise ValueError("盗作 Live 参数表格式不正确")
        for section,profile in profiles.items():
            self.validate_settings(profile,STYLE_KEYS)
            if (section not in style_bank.LIVE_CARDS or profile["style"]!="M"
                    or profile["collection"]!=style_bank.LIVE_CARDS[section]):
                raise ValueError("盗作 Live 主副歌参数不匹配")

    def restore(self, state, cursor="1.0", selection=None):
        self._restoring = True
        try:
            p = state["params"]
            self._live_profiles = dict(state.get("live_profiles",{}))
            for k in STYLE_KEYS + TIMING_KEYS:
                getattr(self,k).set(p[k])
            self.style_label.set(self.styles[p["style"]])
            if self.font_label.get() not in dict(self.fonts):
                self.log("缺少字体 · "+self.font_label.get()+"，请补回文件或手动选择字体")
            self.ink, self.accent = tuple(p["ink"]), tuple(p["accent"])
            self.ink_btn.configure(bg="#%02x%02x%02x"%self.ink)
            self.legacy_color.configure(bg="#%02x%02x%02x"%self.accent)
            self.accent_btn.configure(bg="#%02x%02x%02x"%self.accent)
            try:
                self.y_scale.set(max(0,min(1,float(p["pos_y"]))))
                self.pos_y.set(p["pos_y"])
            except ValueError:
                pass
            if self.lyric.get("1.0","end-1c") != state["lyrics"]:
                self.lyric.replace("1.0","end-1c",state["lyrics"])
            self.lyric.mark_set("insert",cursor)
            self.lyric.see("insert")
            self._cue_data = deepcopy(state.get("cues",{}))
            self._cue_text = state["lyrics"]
            self.restore_music(state.get("music",{}))
            self.selected_lines = {int(cursor.split(".")[0])} if selection is None else set(selection)
            self._history_selection = set(self.selected_lines)
            self._last = self.snapshot()
            self._cursor = self.lyric.index("insert")
        finally:
            self._restoring = False
        self.redraw_editor()

    def history(self, src, dest):
        if self.beat_mode:
            self.status.set("点拍中按 Backspace 退一句")
            return
        self.cue_panel.flush()
        self.commit_edit()
        if src:
            dest.append((self._last,self._cursor,set(self.selected_lines)))
            self.restore(*src.pop())

    def undo(self):
        self.history(self._undo,self._redo)

    def redo(self):
        self.history(self._redo,self._undo)

    def project_data(self):
        state = self.snapshot()
        version = "subtitle-studio/2" if "cues" in state or "music" in state else "subtitle-studio/1"
        # Keep the saved link even while the media is offline. self.video
        # remains empty until a real video has been successfully loaded.
        video = self.video.get() or getattr(self,"_missing_video_path","")
        return dict(state, format=version, video=video,
                    output={k:getattr(self,k).get() for k in OUTPUT_KEYS})

    def save_project(self, save_as=False):
        self.cue_panel.flush()
        path = None if save_as else self.project_path
        if not path:
            path = filedialog.asksaveasfilename(title="保存工程", defaultextension=".json",
                                              filetypes=[("字幕工程","*.json")])
        if not path:
            return False
        try:
            self.commit_edit()
            data = self.project_data()
            write_json(path,data)
        except (ValueError,OSError) as e:
            messagebox.showerror("工程未保存",str(e))
            return False
        self.project_path, self._saved = path, data
        self.clear_recovery()
        self.project_title.set(Path(path).name)
        self.title(f"{Path(path).stem}  ·  字幕工具")
        self.status.set(f"已保存 {Path(path).name}")
        return True

    def can_leave(self):
        self.cue_panel.flush()
        if self.project_data() == self._saved:
            return True
        choice = messagebox.askyesnocancel("工程尚未保存","保存当前修改吗？")
        return choice is False or (choice is True and self.save_project())

    def init_recovery(self):
        self.recovery_dir = self.root_dir/"saves"/"recovery"
        self.recovery_file = self.recovery_dir/f"{os.getpid()}-{uuid.uuid4().hex}.json"
        self._recovery_state = None
        self.after(600,self.offer_recovery)
        self.after(12000,self.recovery_tick)

    def clear_recovery(self):
        if hasattr(self,"recovery_file"):
            try:
                self.recovery_file.unlink(missing_ok=True)
                self._recovery_state = None
            except OSError as e:
                self.log(f"无法清除恢复快照 · {e}")

    def save_recovery(self):
        data = self.project_data()
        if data==self._saved or (data==self._recovery_state and self.recovery_file.is_file()):
            return
        self.recovery_file.parent.mkdir(parents=True,exist_ok=True)
        write_json(self.recovery_file,{"original":self.project_path,"project":data})
        self._recovery_state = data

    def recovery_tick(self):
        try:
            if not self.beat_mode:
                if self.project_data()==self._saved:
                    if self._recovery_state is not None:
                        self.clear_recovery()
                else:
                    self.save_recovery()
        except (OSError,ValueError) as e:
            self.log(f"恢复快照保存失败 · {e}")
        finally:
            self.after(12000,self.recovery_tick)

    def recovery_owner_running(self,path):
        # 只有确认进程不存在才允许恢复或清理。异常文件名不能作为删除依据。
        owner = path.name.split("-",1)[0]
        if not (1 <= len(owner) <= 10 and owner.isascii() and owner.isdecimal()) or owner.startswith("0"):
            return True
        pid = int(owner)
        if pid > 0xffffffff:
            return True
        if os.name=="nt":
            import ctypes
            handle = ctypes.windll.kernel32.OpenProcess(0x1000,False,pid)
            if not handle:
                return ctypes.windll.kernel32.GetLastError()!=87  # ERROR_INVALID_PARAMETER：PID 不存在
            try:
                code = ctypes.c_ulong()
                return (not ctypes.windll.kernel32.GetExitCodeProcess(handle,ctypes.byref(code))
                        or code.value==259)
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        try:
            os.kill(pid,0)
        except ProcessLookupError:
            return False
        except OverflowError:
            # Windows DWORD 可超出 POSIX pid_t 的正数范围，不可能是本机进程。
            return False
        except OSError:
            # 无权限或其他探测失败，保留原文件。
            return True
        return True

    def offer_recovery(self):
        if self.project_data()!=self._saved or self.project_path:
            return
        try:
            candidates = [p for p in self.recovery_dir.glob("[0-9]*-*.json")
                          if p.name.split("-",1)[0].isdecimal() and not self.recovery_owner_running(p)]
            for path in sorted(candidates,key=lambda p:p.stat().st_mtime,reverse=True):
                try:
                    saved = json.loads(path.read_text("utf-8"))
                    original = saved["original"]
                    if original is not None and not isinstance(original,str):
                        raise ValueError("恢复工程路径无效")
                    data = saved["project"]
                    self.validate_project(data)
                except (KeyError,ValueError,TypeError) as e:
                    self.log(f"跳过损坏的恢复快照 · {e}")
                    continue
                name = Path(original).name if original else "未命名工程"
                choice = messagebox.askyesnocancel("恢复未保存的工程",
                    f"发现「{name}」的自动恢复快照。\n是：恢复　否：丢弃　取消：留到下次",parent=self)
                if choice is True:
                    self.load_project(data,original)
                    self._saved = None
                    self.project_title.set(name+" · 已恢复")
                    self.save_recovery()
                    path.unlink(missing_ok=True)
                elif choice is False:
                    path.unlink(missing_ok=True)
                break
        except OSError as e:
            self.log(f"无法读取恢复快照 · {e}")

    def validate_project(self,data):
        if (not isinstance(data,dict) or data.get("format") not in ("subtitle-studio/1","subtitle-studio/2")
                or not isinstance(data.get("lyrics"),str) or not isinstance(data.get("video"),str)):
            raise ValueError("请选择由「保存工程」生成的 JSON")
        self.validate_settings(data.get("params"), STYLE_KEYS+TIMING_KEYS)
        self.validate_profiles(data)
        self.validate_cue_data(data)
        validate_music(data.get("music",{}))
        self.validate_settings(data.get("output"), OUTPUT_KEYS)

    def open_project(self):
        if self._running or self.beat_mode:
            self.status.set("请先结束出片或点拍")
            return
        path = filedialog.askopenfilename(title="打开工程", filetypes=[("字幕工程","*.json")])
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text("utf-8-sig"))
            self.validate_project(data)
        except (ValueError,OSError,TypeError) as e:
            messagebox.showerror("工程未打开",str(e))
            return
        if not self.can_leave():
            return
        self.clear_recovery()
        self.load_project(data,path)

    def load_project(self,data,path):
        self.preview_stop()
        self.loop_region.set(False)
        self.export_region.set(False)
        if self.audio_open:
            self.beat_end()
        self._pv_paused_at = None
        self._sync_play_btn()
        self._invalidate_still()
        self.stop_wave()
        self.start_sec=0.
        self.filter.set("")
        video = data["video"]
        self.cur_idx = 0
        self._missing_video_path = ""
        exists = bool(video and os.path.isfile(video))
        missing = not (exists and self.load_video(video))
        if missing:
            self._discard_audio()
            self.video.set("")
            self.info = dict(w=1920,h=1080,fps=25.,dur=0.)
            self._missing_video_path = video
            self.meta_txt.set(("素材无法读取，请重新选择" if exists else
                               "素材丢失，请重新选择") if video else "未选视频")
            if video:
                self.log(("无法读取视频 · " if exists else "找不到视频 · ")+video)
            self.update_range_label()
        for k in OUTPUT_KEYS:
            getattr(self,k).set(data["output"][k])
        self.restore(data)
        if self.segs:
            self.lyric.mark_set("insert", f'{self.segs[0]["_line"]}.0')
            self.read_line()
            self._tl_redraw()
        self.project_path, self._saved = path, self.project_data()
        self.project_title.set(Path(path).name if path else "未命名工程")
        self.title(f"{Path(path).stem}  ·  字幕工具" if path else "字幕工具")
        self._undo.clear()
        self._redo.clear()
        if missing and video:
            self.status.set("素材暂不可用，原路径已保留；请重新选择视频")

    def validate_cue_data(self, data):
        cues = data.get("cues",{})
        if not isinstance(cues,dict):
            raise ValueError("本句设置格式不正确")
        count = len(data["lyrics"].split("\n"))
        ids = set()
        for line, item in cues.items():
            if not line.isdecimal() or not 1 <= int(line) <= count or not isinstance(item,dict):
                raise ValueError("本句设置没有对应歌词")
            if "id" in item:
                cue_id = item["id"]
                if (not isinstance(cue_id,str) or len(cue_id)!=32
                        or any(c not in "0123456789abcdef" for c in cue_id) or cue_id in ids):
                    raise ValueError("字幕标识无效或重复")
                ids.add(cue_id)
            if ("card" in item or "card_id" in item) and style_bank.card_name(item) not in (*style_bank.CARDS,*self.api.PENS):
                raise ValueError("未知的本句风格")
            if "preset_name" in item and not isinstance(item["preset_name"],str):
                raise ValueError("本句预设名称无效")
            if "duration" in item:
                value = item["duration"]
                if type(value) not in (int,float) or not math.isfinite(value) or value <= 0:
                    raise ValueError("本句时长无效")
            variants = item.get("variants",{})
            if not isinstance(variants,dict):
                raise ValueError("本句风格设置无效")
            for fields in (item.get("fields",{}), *variants.values()):
                if not isinstance(fields,dict) or fields.keys()-set(STYLE_KEYS+("ink","accent")):
                    raise ValueError("本句参数无效")
                self.validate_settings({**data["params"],**fields},STYLE_KEYS)

    def read_presets(self):
        if not self.preset_path.exists():
            return {}
        data = json.loads(self.preset_path.read_text("utf-8-sig"))
        if not isinstance(data,dict):
            raise ValueError("预设文件格式错误")
        for p in data.values():
            self.validate_settings(p,STYLE_KEYS)
            self.validate_profiles(p)
        return data

    def write_presets(self, data):
        write_json(self.preset_path,data)
        self.preset_combo.configure(values=list(data))

    def current_style_preset(self, lines=None):
        if lines is None:
            state = self.snapshot()
            preset = {k:state["params"][k] for k in STYLE_KEYS+("ink","accent")}
            if state["live_profiles"]:
                preset["live_profiles"] = state["live_profiles"]
            return preset
        targets = set(lines)
        rows = [r for r in self.api.scan_lyric_lines(self.lyric.get("1.0","end-1c")) if r["line"] in targets]
        if len(rows)!=1:
            return None
        state = self.cue_style(rows[0])
        return {k:state[k] for k in STYLE_KEYS+("ink","accent")}

    def save_preset(self):
        name = self.preset_name.get().strip()
        if not name:
            self.status.set("请在预设下拉框中输入名称")
            self.preset_combo.focus_set()
            return
        try:
            data = self.read_presets()
            if name in data and not messagebox.askyesno("覆盖预设", f"更新「{name}」？"):
                return
            data[name] = self.current_style_preset()
            self.write_presets(data)
            self.status.set("已存预设 · "+name)
        except (ValueError,OSError,TypeError) as e:
            messagebox.showerror("预设未保存",str(e))

    def apply_collection(self,name):
        if self.beat_mode:
            self.status.set("请先结束点拍")
            return
        self.commit_edit()
        state=self.snapshot()
        family="手写" if name in self.api.PENS else name
        section=style_bank.LIVE_SECTIONS.get(family)
        saved=state["live_profiles"].get(section)
        state["params"].update(saved or style_bank.patch(family,self.api))
        if name in self.api.PENS:
            state["params"].update(self.api.PENS[name])
        self.restore_preset(state)
        self.inspector.yview_moveto(0)
        self.settings_tab(0)
        note="已恢复本工程的"+section+"设置" if saved else "可在「本句」指定主歌或副歌" if section else "保留原文、位置和字号"
        self.status.set("已套用「"+name+"」 · "+note)

    def apply_pen(self,name):
        if self.beat_mode:
            return
        self.commit_edit()
        state=self.snapshot()
        state["params"].update(self.api.PENS[name],style="D",font_label=self.api.HAND_FONT,
                               natural=True,write_on=True,motion="书写",collection="手写")
        self.restore_preset(state)

    def apply_preset(self):
        try:
            p = self.read_presets()[self.preset_name.get().strip()]
        except (ValueError,OSError,TypeError,KeyError) as e:
            messagebox.showerror("预设未载入",str(e))
            return
        self.apply_project_preset(p)

    def apply_project_preset(self,p):
        if self.beat_mode:
            return
        self.commit_edit()
        state = self.snapshot()
        state["params"].update({k:p[k] for k in STYLE_KEYS+("ink","accent")})
        state["live_profiles"].update(p.get("live_profiles",{}))
        self.restore_preset(state)

    def restore_preset(self,state):
        if state != self._last:
            self._undo.append((self._last,self._cursor,set(self.selected_lines)))
            del self._undo[:-80]
            self._redo.clear()
            self.restore(state,self._cursor)

    def font_image(self, fn):
        fn = fn or "NotoSerifSC-VF.ttf"
        if fn not in self._font_images:
            img = Image.new("RGBA",(145,38))
            font = ImageFont.truetype(str(self.root_dir/"assets"/"fonts"/fn),26)
            ImageDraw.Draw(img).text((72,19),"あのひかり",fill=self._P.FG,font=font,anchor="mm")
            self._font_images[fn] = ImageTk.PhotoImage(img,master=self)
        return self._font_images[fn]

    def font_popup(self, event=None):
        if self._menu and self._menu.winfo_exists():
            self._menu.destroy()
            return "break"
        p = self._P
        cb = self.font_combo
        win = self._menu = tk.Toplevel(self)
        win.withdraw()
        win.overrideredirect(True)
        win.transient(self)
        style = ttk.Style(self)
        style.configure("Fonts.Treeview",rowheight=43,background=p.CARD_HI,
                        fieldbackground=p.CARD_HI,foreground=p.FG,borderwidth=0)
        style.map("Fonts.Treeview",background=[("selected",p.ACCENT_D)],
                  foreground=[("selected",p.FG)])
        tree = ttk.Treeview(win, show="tree", selectmode="browse",
                            style="Fonts.Treeview", height=7)
        tree.column("#0",width=375)
        if self.segs:
            tree.configure(columns=("coverage",))
            tree.column("coverage",width=100,anchor="center")
            text = self.segs[min(max(0,self.cur_idx),len(self.segs)-1)]["text"]
            kana = self.kana.get()
            moonlight = self.params().get("moonlight",False)
            def assess(index=0):
                if not win.winfo_exists() or index>=len(self.fonts):
                    return
                path=style_bank.font_path(self.fonts[index][0],self.api)
                note="文件缺失"
                if path:
                    _,readings,missing=self.api._font_text(text,path,kana,moonlight)
                    note=f"本句缺 {len(missing)} 字" if missing else "需转假名" if readings else "本句齐全"
                tree.set(str(index),"coverage",note)
                self.after(5,assess,index+1)
            self.after(5,assess)
        bar = ttk.Scrollbar(win,command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        tree.pack(side="left",expand=True,fill="both")
        bar.pack(side="right",fill="y")
        for i,(name,fn) in enumerate(self.fonts):
            try:
                thumb = self.font_image(fn)
            except OSError:
                thumb = ""
            tree.insert("","end",iid=str(i),image=thumb,text="   "+name)
        selected = str(max(0,cb.current()))
        tree.selection_set(selected)
        tree.focus(selected)
        win.update_idletasks()
        w,h = win.winfo_reqwidth(),win.winfo_reqheight()
        x = cb.winfo_rootx()+cb.winfo_width()-w
        y = cb.winfo_rooty()+cb.winfo_height()
        if y+h > self.winfo_screenheight():
            y = cb.winfo_rooty()-h
        win.geometry(f"{w}x{h}+{x}+{y}")
        def pick(e):
            item = tree.identify_row(e.y) if e.keysym != "Return" else tree.focus()
            if item:
                cb.current(int(item))
                win.destroy()
                self.refresh_preview()
        tree.bind("<ButtonRelease-1>",pick)
        tree.bind("<Return>",pick)
        win.bind("<Escape>",lambda e:win.destroy())
        win.bind("<FocusOut>",lambda e:win.after_idle(
            lambda:win.destroy() if win.winfo_exists() and win.focus_displayof() not in (tree,bar) else None))
        win.deiconify()
        tree.focus_set()
        tree.see(selected)
        return "break"

    def show_help(self):
        win = tk.Toplevel(self)
        win.title("字幕工具 · 帮助与快捷键")
        win.transient(self)
        win.configure(bg=self._P.BG)
        win.bind("<Escape>",lambda e:win.destroy())
        for title,body in [
            ("工程与编辑", "Ctrl+O  打开工程      Ctrl+S  保存      Ctrl+Shift+S  另存为\n"
             "Ctrl+Z / Ctrl+Y  撤销与重做歌词和样式      F1  帮助\n"
             "F5  播放或暂停      Alt+↑ / ↓  上句或下句"),
            ("工作台", "双击逐句列表进入原文。Ctrl+F 查找，Ctrl+E 导出，F11 专注预览。\n"
             "在画面上拖动本句。时间轴点击定位，拖动色块改起点，滚轮平移，Ctrl+滚轮缩放。\n"
             "分割按播放头比例拆字，吸附靠近播放头或声音起点。自动对齐仅找本句附近的声音突增。"),
            ("风格库", "Ctrl+G 选择风格，悬停看动画。套用后可改字体、排版、入场、退场和质感。\n"
             "强调词填写要变色的原文片段。自由排版会错开各行，字面 \\n 指定换行。\n"
             "盗作 Live 可在「本句」选主歌或副歌，也可在行尾写 @主歌 或 @副歌。\n"
             "主副歌分别保存参数。副歌选「逐字打点」后点「点拍本句」，空格定字、退格撤回、Esc 结束。"),
            ("缺字", "字体菜单会检查本句。日文缺字默认转成同字体的假名，原歌词保持不变。\n"
             "中文歌词建议整句选择霞鹜文楷、思源宋体或 Noto Sans SC，关闭日文缺字转假名。"),
            ("手写", "日记、夏日、情绪只替换笔迹和字体。自然运笔按笔程调速，干笔在小字时自动弱化。\n"
             "浅色背景上可开启柔影或描边。勾选「循环本句」后播放，反复检查这一句。"),
            ("一行一句", "[00:12.40] だから僕は音楽を辞めた @x=0.6 @y=0.4 @size=96\n"
             "时间也可写 00:12.40 或 12.4 加空格。# 开头为注释，\\n 强制换行。\n"
             "点歌词行，在右侧「本句」填位置和字号，留空继承全局。\n"
             "横向从左到右，纵向从上到下，均填 0~1。竖排从右向左分列。"),
            ("点拍与偏移", "选视频后，点左下「点拍」并开始点拍。空格打点，Backspace 退一句，Esc 结束。\n"
             "提前量用来抵消反应时间。整体偏移对所有打点生效，填 0 复原。\n"
             "两句之间按重叠秒数衔接，末句默认持续 2.8 秒。"),
            ("样式与导出", "跨字连笔会挑选顺笔的相邻字。取消勾选可单独关闭字间牵丝。\n"
             "预设框输入名称后点「存为预设」，下拉选择即可套用。\n"
             "默认输出 ProRes 4444 透明层。可选 PNG 序列，成片选项会把字幕烧进视频。")]:
            ttk.Label(win,text=title,style="Brand.TLabel").pack(anchor="w",padx=22,pady=(14,5))
            ttk.Label(win,text=body,justify="left",wraplength=580).pack(anchor="w",padx=22)
        ttk.Button(win,text="关闭",command=win.destroy).pack(anchor="e",padx=22,pady=14)
        return win
