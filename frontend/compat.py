"""Native project compatibility for the Spectrum workbench, no Tk window or user-file writes."""
from copy import deepcopy
from types import SimpleNamespace
import base64
import math
import uuid
from collections import Counter
from difflib import SequenceMatcher
import gui as G
import style_bank as S
from editor import EditorMixin, STYLE_KEYS, TIMING_KEYS, OUTPUT_KEYS

def default_state():
    return dict(S.patch("手写",G), size="96", pos_x="0.5", pos_y="0.83", keyword="",
                rule=True, write_dur="0.38", kana=True, overlap="0.12", offset="0", lead="0.15",
                accent=[200,16,46])

def defaults():
    return dict(format="subtitle-studio/1", lyrics="", video="", params=default_state(),
                live_profiles={}, output=dict(name="subs",out_dir="",fmt_prores=True,
                    fmt_webm=False,fmt_png=False,fmt_preview=False,fmt_burned=False))

class Validator:
    api=G
    styles=dict(G.STYLE_LABELS)
    validate_settings=EditorMixin.validate_settings
    validate_profiles=EditorMixin.validate_profiles
    validate_cue_data=EditorMixin.validate_cue_data
    validate_project=EditorMixin.validate_project
    cue_style=EditorMixin.cue_style
    def __init__(self):
        for k,v in {**default_state(),**defaults()["output"]}.items():
            setattr(self,k,SimpleNamespace(get=lambda v=v:v))
V=Validator()
FIELDS=set(STYLE_KEYS)|{"ink","accent"}

def state_for(row,item,base,profiles):
    if S.card_name(item) or item.get("fields"):
        return V.cue_style(row,item,base,profiles)
    state=dict(base)
    code=row.get("style")
    if code in S.LIVE_CARDS:
        state.update(profiles.get(code) or dict(S.patch(S.LIVE_CARDS[code],G),keyword="",rule=False,write_dur=".38"))
    elif code:
        state["style"]=code
        if code=="D" and base["style"]=="M":
            state["motion"]="书写"
            if state["out_motion"]=="退格":state["out_motion"]="淡出"
    for a,b in (("x","pos_x"),("y","pos_y"),("size","size")):
        if a in row["params"]:state[b]=str(row["params"][a])
    return state

def hex_color(rgb):return "#%02x%02x%02x"%tuple(rgb)

def native_import(data,width=1920,height=1080,fps=25):
    data=deepcopy(data)
    V.validate_project(data)
    base=data["params"]
    profiles=data.get("live_profiles",{})
    section=S.LIVE_SECTIONS.get(base.get("collection"))
    if section and base["style"]=="M":
        profiles={**profiles,section:{k:base[k] for k in FIELDS}}
    rows=G.scan_lyric_lines(data["lyrics"]); byline={}
    for row in rows:
        item=data.get("cues",{}).get(str(row["line"]),{})
        st=state_for(row,item,base,profiles)
        byline[row["line"]]=(row,item,st)
        if "duration" in item:row["duration"]=item["duration"]
        row.update(visual=S.render_params(st,G),visual_style=st["style"],visual_kana=st["kana"])
    offset=float(base["offset"] or 0)
    if not math.isfinite(offset):raise ValueError("整体偏移无效")
    segs,errors=G.parse_lyrics(data["lyrics"],overlap=float(base["overlap"] or .12),
                              offset=offset,project_rows=rows)
    result=[]
    for seg in segs:
        row,item,st=byline[seg["_line"]]
        start=seg["t0"];end=start+seg["dur"]
        name=S.card_name(item) or st.get("collection") or "手写"
        card=S.card_name(item)
        overrides=set(item.get("fields",{}))
        if card:
            family="手写" if card in G.PENS else card
            overrides.update(S.patch(family,G));overrides.update(G.PENS.get(card,{}))
        if row.get("style"):
            if row["style"] in S.LIVE_CARDS:overrides.update(S.patch(S.LIVE_CARDS[row["style"]],G))
            else:overrides.add("style")
        overrides.update(b for a,b in (("x","pos_x"),("y","pos_y"),("size","size")) if a in row["params"])
        inherited=sorted(FIELDS-overrides)
        shared=S.LIVE_SECTIONS.get(card) if card else row.get("style") if row.get("style") in S.LIVE_CARDS else None
        shared_overrides=set(item.get("fields",{})) | {b for a,b in (("x","pos_x"),("y","pos_y"),("size","size")) if a in row["params"]}
        visual=S.render_params(st,G)
        result.append(dict(id=item.get("id",uuid.uuid4().hex),line=seg["_line"],start=start,end=end,
                          text=seg["text"],card=name,size=visual["size"],x=visual["x"],
                          y=visual["y"],opacity=visual["opacity"]*100,color=hex_color(st["ink"]),
                          kana=st["kana"],settings=st,beats=row["params"].get("beats",[]),inherits=inherited,sharedSection=shared,sharedInherits=sorted(FIELDS-shared_overrides) if shared else [],variants=deepcopy(item.get("variants",{})),presetName=item.get("preset_name","")))
    duration=max(1.,max((c["end"] for c in result),default=0))
    return dict(width=width,height=height,fps=fps,duration=math.ceil(duration*fps)/fps,cues=result,
                native=data,baseline=deepcopy(result),globalSettings=deepcopy(base),profiles=deepcopy(profiles),
                warnings=errors,untimed=sum(r["t0"] is None for r in rows),untimedRows=[{"line":r["line"],"text":r["text"]} for r in rows if r["t0"] is None],videoPath=data["video"])

def read_text(encoded):
    raw=base64.b64decode(encoded,validate=True)
    if len(raw)>2*1024*1024:raise ValueError("文本文件过大")
    encs=("utf-16",) if raw.startswith((b"\xff\xfe",b"\xfe\xff")) else ("utf-8-sig","cp932","gbk","utf-16")
    for enc in encs:
        try:return raw.decode(enc),enc
        except UnicodeDecodeError:pass
    raise ValueError("无法识别文本编码")

def import_txt(encoded,auto=False,interval=2.8,base=None):
    raw,enc=read_text(encoded);data=defaults()
    if base:
        V.validate_settings(base,STYLE_KEYS+TIMING_KEYS);data["params"]=base
    raw=raw.replace("\r\n","\n").replace("\r","\n")
    if auto:
        if not .4<=float(interval)<=60:raise ValueError("自动分配间隔应为 .4–60 秒")
        rows=G.scan_lyric_lines(raw);lines=raw.split("\n");t=0.
        for r in rows:
            if r["t0"] is None:
                lines[r["line"]-1]=f"[{G.fmt_mmss(t)}] "+lines[r["line"]-1];t+=float(interval)
            else:t=r["t0"]+float(interval)
        raw="\n".join(lines)
    data["lyrics"]=raw
    result=native_import(data);result["encoding"]=enc
    return result

def card_patch(name):
    state=S.patch("手写" if name in G.PENS else name,G)
    state.update(G.PENS.get(name,{}))
    return state

def card_defaults(name):
    return {**default_state(),**card_patch(name)}

def cue_state(cue):
    state=deepcopy(cue.get("settings") or default_state())
    if not cue.get("settings"):
        name=cue["card"];state.update(S.patch("手写" if name in G.PENS else name,G))
        state.update(G.PENS.get(name,{}))
    state.update(size=str(cue["size"]),pos_x=str(cue["x"]),pos_y=str(cue["y"]),
                 opacity=str(cue["opacity"]),kana=cue.get("kana",True))
    if cue.get("color"):state["ink"]=list(bytes.fromhex(cue["color"][1:]))
    V.validate_settings(state,STYLE_KEYS)
    return state

def native_export(project):
    data=deepcopy(project.get("native") or defaults())
    base=deepcopy(project.get("globalSettings") or data["params"])
    offset=float(base["offset"] or 0)
    delta=offset-float(data["params"]["offset"] or 0)
    V.validate_settings(base,STYLE_KEYS+TIMING_KEYS);data["params"]=base
    if project.get("profiles") is not None:data["live_profiles"]=deepcopy(project["profiles"])
    data["video"]=project.get("videoPath",data["video"])
    old={c["id"]:c for c in project.get("baseline",[])}
    original={c["line"]:c for c in old.values() if c.get("line")}
    byline={c["line"]:c for c in project["cues"] if c.get("line") in original}
    existing=data.get("cues",{});lines=data["lyrics"].split("\n");result=[];items={}
    def append(cue,previous=None,raw=None,item=None):
        index=str(len(result)+1);item=deepcopy(item or {})
        # An offset-only edit must not rewrite raw timestamps, tags or beat notation.
        if (previous and raw is not None
                and abs(cue["start"]-previous["start"]-delta)<1e-8
                and abs(cue["end"]-previous["end"]-delta)<1e-8
                and dict(cue,start=previous["start"],end=previous["end"])==previous):
            result.append(raw)
            if item:items[index]=item
            return
        state=cue_state(cue)
        suffix=G.beat_suffix(cue.get("beats",[]))
        body=cue["text"].replace("\r","").replace("\n","\\n")
        millis=round((cue["start"]-offset)*1000)
        if millis<0:raise ValueError("原始时间不能为负，请检查整体偏移")
        m,sec=divmod(millis,60000)
        result.append(f"[{m:02d}:{sec/1000:06.3f}] {body}{suffix}")
        item.update(id=cue["id"].replace("-",""),duration=round(cue["end"]-cue["start"],6),
                    fields={key:state[key] for key in FIELDS if key not in cue.get("inherits",[]) and key not in cue.get("sharedInherits",[])})
        if cue.get("variants"):item["variants"]=deepcopy(cue["variants"])
        if cue.get("presetName"):item["preset_name"]=cue["presetName"]
        else:item.pop("preset_name",None)
        name=cue.get("card")
        if name in S.CARD_IDS and (cue.get("sharedSection") or item.get("card_id") or item.get("card") or "collection" not in cue.get("inherits",[])):item["card_id"]=S.CARD_IDS[name];item.pop("card",None)
        else:item.pop("card_id",None);item.pop("card",None)
        items[index]=item
    for line,raw in enumerate(lines,1):
        if line in original:
            if line in byline:append(byline[line],original[line],raw,existing.get(str(line)))
        elif raw or old or len(lines)>1:
            result.append(raw)
            if str(line) in existing:items[str(len(result))]=deepcopy(existing[str(line)])
    for cue in project["cues"]:
        if cue.get("line") not in original:append(cue)
    data["lyrics"]="\n".join(result)
    if items:data["cues"]=items;data["format"]="subtitle-studio/2"
    else:data.pop("cues",None)
    V.validate_project(data)
    return data

def parameter_schema():
    return [
      ("字体与字形",[("style","底层样式","select",["A","B","C","D","M"]),("font_label","字体","select",[n for n,_ in G.FONT_CHOICES]),("thickness","粗细","select",list(G.THICKNESS)),("spacing","字距 %","number",0,35,.5)]),
      ("排版与颜色",[("vertical","竖排","bool"),("arrangement","排版","select",["横排","斜排","自由"]),("angle","排版倾角 °","number",-45,45,1),("rotation","整体旋转 °","number",-180,180,1),("slant","字形倾斜 %","number",-30,30,1),("leading","行距 %","number",100,220,1),("multiline","允许多行","bool"),("accent","强调色","color"),("keyword","强调词","text"),("edge","边缘","select",["无","柔影","描边"]),("shade","边缘颜色","hex"),("rule","装饰线","bool")]),
      ("入场与退场",[("motion","入场","select",list(S.MOTIONS+S.LIVE_MOTIONS)),("out_motion","退场","select",list(S.EXITS)),("enter_dur","入场 秒","number",0,60,.05),("exit_dur","退场 秒","number",0,60,.05)]),
      ("笔迹与质感",[("hand_style","手写幅度","select",list(G.HAND_STYLES)),("texture","质感","select",list(S.TEXTURES)),("write_on","逐笔","bool"),("natural","自然运笔","bool"),("cross_join","跨字连笔","bool"),("write_dur","单字书写 秒","number",.05,60,.05)]),
      ("Live 特效",[("hold_time","整句停留 秒","number",0,60,.05),("cursor_width","光标粗细 %","number",0,25,1),("blink_hz","闪烁 Hz","number",0,5,.1),("cut_mode","切字模式","select",list(S.CUT_MODES)),("cut_interval","切字间隔 秒","number",.05,2,.05),("cut_fx","切字动效","select",list(S.CUT_EFFECTS)),("cut_duration","动效秒","number",0,.5,.01),("glow_strength","发光强度 %","number",0,100,1),("glow_range","发光范围 %","number",0,100,1)]),
    ]


def replace_lyrics(project,raw):
    native=native_export(project)
    old=native["lyrics"].split("\n");new=raw.replace("\r\n","\n").replace("\r","\n").split("\n")
    old_times=[G.match_time(line)[0] for line in old];new_times=[G.match_time(line)[0] for line in new]
    oc,nc=Counter(old_times),Counter(new_times)
    old_counts,new_counts=Counter(old),Counter(new)
    kept={};items=native.get("cues",{})
    for op,a,b,c,d in SequenceMatcher(None,old,new,autojunk=False).get_opcodes():
        if op=="equal" or (op=="replace" and b-a==d-c==1):
            pairs=zip(range(a,b),range(c,d))
        else:
            by_time={new_times[i]:i for i in range(c,d) if new_times[i] is not None and nc[new_times[i]]==1}
            pairs=((i,by_time[old_times[i]]) for i in range(a,b) if oc[old_times[i]]==1 and old_times[i] in by_time)
        for i,j in pairs:
            key=str(i+1)
            if key in items and G.scan_lyric_lines(new[j]) and not (op=="equal" and (old_counts[old[i]]>1 or new_counts[new[j]]>1)):
                kept[str(j+1)]=items[key]
    native["lyrics"]="\n".join(new)
    if kept:native["cues"]=kept
    else:native.pop("cues",None)
    result=native_import(native,project["width"],project["height"],project["fps"])
    result["duration"]=max(project["duration"],result["duration"])
    result["unmatched"]=len(items)-len(kept)
    return result
