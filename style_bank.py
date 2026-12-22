"""风格库。模板和用户预设使用相同字段，缩略图与导出共用一次参数转换。"""
import math
import os

LIVE_DEFAULTS = dict(hold_time="0.32", cursor_width="10", blink_hz="1.09",
                     cut_mode="整句均分", cut_interval="0.25", cut_fx="硬切",
                     cut_duration="0.12", glow_strength="48", glow_range="40")
CUT_MODES = ("整句均分","固定间隔","逐字打点")
CUT_EFFECTS = ("硬切","闪现","淡入","冲击放大")
DEFAULTS = dict(arrangement="横排", angle="-12", rotation="0", leading="123", motion="书写",
                out_motion="淡出", keyword="", collection="", multiline=False, **LIVE_DEFAULTS)
LAYOUTS = ("横排","竖排","斜排","自由")
MOTIONS = ("静态","淡入","逐字","书写","滑入","弹入","光尘")
LIVE_MOTIONS = ("打字","大字")
EXITS = ("淡出","墨散","切出","退格")
LIVE_CARDS = {"主歌":"盗作 Live · 主歌", "副歌":"盗作 Live · 副歌"}
LIVE_SECTIONS = {name:section for section,name in LIVE_CARDS.items()}
TEXTURES = ("清墨","干笔","柔光","颗粒")

# 选择性粘贴使用界面字段，沿用现有预设文件和工程参数。
STYLE_GROUPS = {
    "字体与字形": ("font_label","size","thickness","spacing","kana"),
    "位置与排版": ("pos_x","pos_y","rotation","vertical","arrangement","angle","slant","leading","multiline"),
    "颜色与边缘": ("ink","accent","opacity","edge","shade"),
    "入场与退场": ("motion","out_motion","enter_dur","exit_dur","hold_time","cursor_width",
                  "blink_hz","cut_mode","cut_interval","cut_fx","cut_duration"),
    "笔迹与质感": ("texture","hand_style","write_on","natural","cross_join","write_dur",
                  "glow_strength","glow_range"),
}


def is_moonlight(state):
    return state["style"]=="D" and state.get("collection")=="月光 Live"


def motion_choices(state):
    if is_moonlight(state) or state["style"] not in ("D","M"):
        return ()
    return MOTIONS + (LIVE_MOTIONS if state["style"]=="M" else ())


def exit_choices(state):
    if state["style"] not in ("D","M"):
        return ()
    if state["motion"]=="大字":
        return ("切出",)
    return EXITS if state["motion"]=="打字" else EXITS[:-1]


def selected_style_fields(source,target,groups):
    """将模板字段合到目标的风格能力和字号单位中。"""
    fields = {key:source[key] for name in groups for key in STYLE_GROUPS[name]}
    skipped = set()

    def omit(*keys):
        for key in keys:
            if key in fields:
                del fields[key]
                skipped.add(key)

    if "motion" in fields:
        motion = fields["motion"]
        crosses_size_units = (motion=="大字")!=(target["motion"]=="大字")
        if target["style"] not in ("D","M"):
            omit(*STYLE_GROUPS["入场与退场"])
        elif is_moonlight(target):
            if is_moonlight(source):
                omit("motion","out_motion")
            else:
                omit(*STYLE_GROUPS["入场与退场"])
        elif motion not in motion_choices(target) or crosses_size_units and "size" not in fields:
            omit(*STYLE_GROUPS["入场与退场"])
    resulting = {**target,**fields}
    motion = resulting["motion"]
    if "out_motion" in fields and fields["out_motion"] not in exit_choices(resulting):
        omit("out_motion")
    if "motion" in fields and resulting["out_motion"] not in exit_choices(resulting):
        fields["out_motion"] = "切出" if motion=="大字" else "淡出"
    if (source["motion"]=="大字")!=(motion=="大字"):
        omit("size")
    if motion!="打字" or source["motion"]!="打字":
        omit("hold_time","cursor_width","blink_hz")
    if motion!="大字" or source["motion"]!="大字":
        omit("cut_mode","cut_interval","cut_fx","cut_duration","glow_strength","glow_range")
    if resulting["style"]!="D":
        omit("hand_style","write_on","natural","cross_join")
    if motion!="书写" or source["motion"]!="书写":
        omit("write_dur")
    if motion=="大字":
        omit("vertical","arrangement","angle","slant","leading","multiline","spacing")
    return fields,skipped
# 固定标识、显示名、示例文案、说明、背景色、字体文件、覆盖参数。
TEMPLATES = {
    "handwriting": ("手写","あの夏へ","行书  /  自然运笔","#283b46","#15222c","ShokakiSarari.ttf",
             dict(style="D",motion="书写",enter_dur="1.8",spacing="1.5",slant="12",opacity="94")),
    "moonlight-live": ("月光 Live","君の目を見た","原迹逐笔","#0b1b25","#030a11","ShokakiSarari.ttf",
             dict(style="D",motion="书写",enter_dur="1.55",spacing="0",slant="0",
                  thickness="细",hand_style="月光",ink=[246,249,255],exit_dur="0.24")),
    "plagiarism-verse": (LIVE_CARDS["主歌"],"君は映画を\nずっと観ている","打字 / 退格","#493a9a","#140f44","NotoSansSC-VF.ttf",
             dict(motion="打字",out_motion="退格",enter_dur="2.2",exit_dur="0.55",
                  pos_x="0.5",pos_y="0.5",size="96",spacing="33",leading="168",
                  texture="柔光",ink=[255,249,251])),
    "plagiarism-chorus": (LIVE_CARDS["副歌"],"偽感","单字切换","#188375","#043337","NotoSansSC-VF.ttf",
             dict(motion="大字",out_motion="切出",enter_dur="0",exit_dur="0",
                  pos_x="0.5",pos_y="0.5",size="72",thickness="细",texture="柔光")),
    "cinema": ("电影","光の行方","宋体  /  柔影淡入","#503b35","#16151a",None,
             dict(thickness="细",spacing="21",edge="柔影",enter_dur="0.85",exit_dur="0.55",ink=[255,240,215])),
    "minimal": ("极简","夏の余白","细字  /  竖排逐字","#405e65","#1a3037","NotoSansSC-VF.ttf",
             dict(vertical=True,thickness="很细",motion="逐字",spacing="13",enter_dur="1.15")),
    "layout": ("设计排版","呼吸\nの跡","错落层次  /  滑入","#49334b","#25192e",None,
              dict(arrangement="自由",motion="滑入",thickness="粗",spacing="8",leading="130",
                   accent=[255,185,95],enter_dur="0.65")),
    "animated-type": ("动态文字","鳴り響け","斜排  /  逐字弹入","#543043","#201e31","NotoSansSC-VF.ttf",
             dict(arrangement="斜排",angle="-13",motion="弹入",thickness="正常",slant="12",spacing="6",
                  ink=[255,217,112],enter_dur="0.75",exit_dur="0.15")),
    "atmosphere": ("氛围","星の海","光尘聚字  /  墨散","#233660","#101530","LXGWWenKai-Regular.ttf",
             dict(motion="光尘",texture="柔光",out_motion="墨散",spacing="15",ink=[192,231,255],
                  enter_dur="1.35",exit_dur="0.85")),
    "standard": ("常规字幕","明日の話","清晰描边  /  静态","#43514b","#212825","NotoSansSC-VF.ttf",
              dict(motion="静态",thickness="正常",edge="描边",spacing="2",out_motion="切出")),
}

CARDS = {name:tuple(details) for name,*details in TEMPLATES.values()}
CARD_NAMES = {code:entry[0] for code,entry in TEMPLATES.items()}
CARD_NAMES.update({"pen-diary":"日记","pen-summer":"夏日","pen-emotion":"情绪"})
CARD_IDS = {name:code for code,name in CARD_NAMES.items()}


def card_name(entry):
    return CARD_NAMES.get(entry.get("card_id"),entry.get("card"))


def patch(name,api):
    *_,font,changes = CARDS[name]
    label = next((s for s,path in api.FONT_CHOICES if path==font),api.FONT_NICK.get(font,font))
    params = dict(DEFAULTS)
    params.update(collection=name,style="M",font_label=label,vertical=False,hand_style="自然",
                  write_on=True,natural=True,cross_join=True,texture="清墨",edge="无",
                  shade="#0e121d",motion="淡入",enter_dur="0.5",exit_dur="0.35",
                  thickness="正常",slant="0",spacing="3",opacity="100",ink=[255,255,255],
                  accent=[255,188,115],multiline=True)
    params.update(changes)
    # 保留用户指定的强调词；示例文案不会写入工程。
    params.pop("keyword")
    return params


def font_path(label,api):
    for name,fn in api.FONT_CHOICES:
        if label==name:
            path=os.path.join(api.FONT_DIR,fn or "NotoSerifSC-VF.ttf")
            return path if os.path.isfile(path) else None


def live_params(section,api):
    """行尾独立风格也从同一张卡取值，避免继承全局的手写字体、斜排或淡出。"""
    state=patch(LIVE_CARDS[section],api)
    return render_params(dict(state,keyword="",rule=False,write_dur=".38"),api)


def render_params(state,api):
    def number(key,default,low,high):
        try:
            v = float(state.get(key,default))
            if math.isfinite(v):
                return min(high,max(low,v))
        except (ValueError,TypeError):
            pass
        return default
    style=state["style"]
    texture=state["texture"]
    params=dict(size=int(number("size",96 if style=="D" else 132,8,400)),
                x=number("pos_x",.5,0,1), y=number("pos_y",.83,0,1),
                vertical=state["vertical"],accent=tuple(state["accent"]),color=tuple(state["ink"]),
                rule=state["rule"],natural=state["natural"],glow=texture=="柔光",
                dry=texture=="干笔",grain=texture=="颗粒",
                gap=number("spacing",1.5,0,35)/100,shear=number("slant",12,-30,30)/100,
                opacity=number("opacity",94,0,100)/100,
                edge={"柔影":"shadow","描边":"outline"}.get(state["edge"],"none"),
                shade=tuple(bytes.fromhex(state["shade"][1:])),
                write_on=state["write_on"],cross_join=state["cross_join"],
                write_dur=number("write_dur",.38,.05,3600),
                enter_dur=number("enter_dur",0,0,3600),exit_dur=number("exit_dur",.35,0,3600),
                layout=state["arrangement"],angle=number("angle",-12,-45,45),
                leading=number("leading",123,100,220)/100,keyword=state["keyword"],
                out_motion=state["out_motion"],multiline=state["multiline"])
    rotation = number("rotation",0,-180,180)
    if rotation:
        params["rotation"] = rotation
    # 不给旧 B 斜排塞入组合排版的默认倾角。
    if style in ("A","B","C"):
        params.pop("angle")
    if style=="M" or (style=="D" and state["motion"]!="书写"):
        params["motion"]=state["motion"]
    if params.get("motion")=="打字":
        params.update(hold_time=number("hold_time",.32,0,60),
                      cursor_width=number("cursor_width",10,0,25)/100,
                      blink_hz=number("blink_hz",1.09,0,5))
    elif params.get("motion")=="大字":
        params.update(size=int(number("size",72,8,90)),cut_mode=state["cut_mode"],
                      cut_interval=number("cut_interval",.25,.05,2),cut_fx=state["cut_fx"],
                      cut_duration=number("cut_duration",.12,0,.5),
                      glow_strength=number("glow_strength",48,0,100)/100,
                      glow_range=number("glow_range",40,0,100)/100)
    params.update(api.THICKNESS.get(state["thickness"],api.THICKNESS["正常"]))
    params.update(api.HAND_STYLES.get(state["hand_style"],api.HAND_STYLES["自然"]))
    if style=="D" and state.get("collection")=="月光 Live":
        params["moonlight"]=True
    path=font_path(state["font_label"],api)
    if path:
        params["font"]=path
    return params
