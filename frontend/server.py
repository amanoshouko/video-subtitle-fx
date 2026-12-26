"""v0.7 isolated local workbench prototype; existing v0.6.2 engine is unchanged."""
from __future__ import annotations
import argparse
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import math
import mimetypes
import os
import subprocess
from pathlib import Path
import re
import sys
import tempfile
import threading
import uuid
import shutil
import zipfile
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
import gui as G
from editor import write_json, EditorMixin
import gallery
import compat as C
import timeline
import style_bank as S
from PIL import Image

DIST = Path(os.environ.get("SUBFX_V07_DIST") or HERE/"dist")
LOCK = threading.RLock()
NAMES = [*G.PENS, *list(S.CARDS)[1:]]
DEMO = dict(width=1280, height=720, fps=25, duration=8, cues=[
    dict(id="a", start=.25, end=2.55, text="静かな朝", card="夏日", size=76, x=.5, y=.75, opacity=94),
    dict(id="b", start=2.8, end=5.15, text="風を追いかけて", card="电影", size=65, x=.5, y=.77, opacity=100),
    dict(id="c", start=5.4, end=7.7, text="光の向こうへ", card="日记", size=72, x=.5, y=.77, opacity=94),
])

def base_state():
    state = dict(S.patch("手写", G), size="96", pos_x="0.5", pos_y="0.83",
                 keyword="", rule=False, write_dur=".38", kana=True)
    return state

def style_state(cue):
    name = cue["card"]
    state = base_state()
    state.update(S.patch("手写" if name in G.PENS else name, G))
    if name in G.PENS:
        state.update(G.PENS[name])
    state.update(size=str(cue["size"]), pos_x=str(cue["x"]), pos_y=str(cue["y"]),
                 opacity=str(cue["opacity"]), keyword="", rule=False, kana=cue.get("kana", True))
    if cue.get("color"):
        state["ink"] = list(bytes.fromhex(cue["color"][1:]))
    return state

def checked_number(v, lo, hi):
    if isinstance(v, bool):
        raise ValueError("Invalid numeric value")
    v = float(v)
    if not math.isfinite(v) or not lo <= v <= hi:
        raise ValueError(f"Numeric value outside {lo}–{hi}")
    return v

def checked_project(data):
    w = int(checked_number(data["width"], 64, 4096))
    h = int(checked_number(data["height"], 64, 4096))
    fps = checked_number(data["fps"], 1, 120)
    dur = checked_number(data["duration"], .04, 12 * 3600)
    rows = data["cues"]
    if not isinstance(rows, list) or len(rows) > 2000:
        raise ValueError("Invalid subtitle list")
    clean = []
    for row in rows:
        card = row["card"]
        if card not in NAMES and not row.get("settings"):
            raise ValueError("Unknown style")
        text = row["text"]
        if not isinstance(text, str) or len(text) > 3000:
            raise ValueError("Subtitle text too long")
        start = checked_number(row["start"], -12*3600, dur)
        end = checked_number(row["end"], start+.001, dur)
        color = row.get("color")
        if color is not None and not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ValueError("Invalid color")
        clean.append(dict(id=row.get("id",""),start=start, end=end, text=text, card=card,
                          size=checked_number(row["size"], 8, 400),
                          x=checked_number(row["x"], 0, 1), y=checked_number(row["y"], 0, 1),
                          opacity=checked_number(row["opacity"], 0, 100),
                          color=color, kana=bool(row.get("kana", True)), settings=row.get("settings"), beats=row.get("beats",[])))
    return dict(width=w, height=h, fps=fps, duration=dur, cues=clean)

def segments(project):
    result = []
    for cue in project["cues"]:
        state = C.cue_state(cue)
        params = S.render_params(state, G)
        result.append(dict(cue_id=cue.get("id",""),text=cue["text"], t0=cue["start"], dur=cue["end"]-cue["start"],
                           style=state["style"], params={"beats":cue.get("beats",[])}, visual=params,
                           visual_style=state["style"], visual_kana=state["kana"]))
    return result

@lru_cache(maxsize=12)
def ctx(w, h, fps, font):
    return G.R.Ctx(w, h, fps, G.R.resolve_font(font))

def png(image):
    buf = BytesIO()
    image.save(buf, format="PNG", compress_level=1)
    return buf.getvalue()

@lru_cache(maxsize=12)
def card_sample(name):
    fake = SimpleNamespace(api=G, style_state=base_state, live_profiles=lambda state: {})
    return gallery.sample(fake, name)

@lru_cache(maxsize=160)
def draw_card(name, frame):
    with LOCK:
        seg = card_sample(name)
        t = min(frame / 18, seg["dur"])
        im = Image.new("RGBA", (576, 324))
        G.R.draw_segment(im, t, seg, ctx(576, 324, 25, seg["params"].get("font")))
        return png(im.resize((288, 162), Image.Resampling.LANCZOS))

def preview_frame(project, t, selected=None):
    w, h = project["width"], project["height"]
    scale = min(1., 800/w, 540/h)
    pw, ph = max(1, round(w*scale)), max(1, round(h*scale))
    image = Image.new("RGBA", (pw, ph))
    bounds=None
    with LOCK:
        for seg in segments(project):
            if seg["t0"] <= t < seg["t0"]+seg["dur"]:
                resolved = G.prepare_segment(seg, seg["style"], seg["params"], scale,
                                             seg["visual_kana"], (w,h))
                context=ctx(pw,ph,project["fps"],seg["visual"].get("font"))
                G.R.draw_segment(image,t,resolved,context)
                if selected and seg.get("cue_id")==selected:
                    layer=Image.new("RGBA",(pw,ph))
                    G.R.draw_segment(layer,t,resolved,context)
                    box=layer.getchannel("A").point(lambda v:255 if v>8 else 0).getbbox()
                    if box:bounds=[box[0]/pw,box[1]/ph,box[2]/pw,box[3]/ph]
    return (png(image),bounds) if selected is not None else png(image)

def catalog():
    entries = []
    for name in NAMES:
        family = "手写" if name in G.PENS else name
        attrs = S.CARDS[family]
        seg = card_sample(name)
        category = "手写" if family in ("手写","月光 Live") else ("Live" if family in S.LIVE_SECTIONS else "排版动效")
        desc, light, dark = attrs[1], attrs[2], attrs[3]
        if name in G.PENS:
            light,dark,desc = {
                "日记":("#4b4142","#26212b","月光 / 细长细笔"),
                "夏日":("#304d5f","#162530","自然 / 连笔"),
                "情绪":("#4c3740","#231c26","张扬 / 干笔"),
            }[name]
        entries.append(dict(name=name, text=attrs[0], description=desc, light=light,
                            dark=dark, duration=seg["dur"], still=round(min(seg["dur"]-.05,seg["params"]["enter_dur"]+.18)*18),
                            category=category))
    return entries

JOBS={}
CANCELLED_STARTS=set()
JOBS_LOCK=threading.RLock()
MEDIA={}
MEDIA_LOCK=threading.RLock()
RETIRED_MEDIA=[]
RECOVERY_DIR=Path(os.environ.get("SUBFX_V07_RECOVERY_DIR") or (Path(os.environ.get("LOCALAPPDATA",tempfile.gettempdir()))/"SubtitleFX-v07"/"recovery"))
PRESET_PATH=Path(os.environ.get("SUBFX_V07_PRESET_PATH") or ROOT/"presets.json")
RECOVERY_FILE=f"{os.getpid()}-{uuid.uuid4().hex}.json"
DESTINATIONS={}
EXPORT_PLANS={}

def recovery_candidates():
    found=[]
    if not RECOVERY_DIR.exists():return found
    for p in RECOVERY_DIR.glob("[0-9]*-*.json"):
        if not re.fullmatch(r"[0-9]+-[0-9a-f]{32}\.json",p.name):continue
        if EditorMixin.recovery_owner_running(None,p):continue
        try:
            body=json.loads(p.read_text("utf-8"))
            C.V.validate_project(body["project"])
            found.append({"id":p.name,"name":body.get("name","未命名工程"),"modified":p.stat().st_mtime})
        except (OSError,ValueError,TypeError,KeyError):continue
    return sorted(found,key=lambda v:v["modified"],reverse=True)

def preflight(project,raw,sample=False,start=0,end=None):
    end=project["duration"] if end is None else end
    issues=[]
    for problem in raw.get("warnings",[]):
        issues.append({"id":"","time":None,"kind":"歌词与参数","message":str(problem)})
    selected=segments(project)
    active=[]
    for cue,seg in sorted(zip(raw["cues"],selected),key=lambda pair:pair[1]["t0"]):
        t=seg["t0"];finish=t+seg["dur"]
        if finish<=start or t>=end:
            issues.append({"id":cue.get("id"),"time":max(0,t),"kind":"时间范围","message":"字幕全部在导出区间外"})
            continue
        if t<start or finish>end+.001:issues.append({"id":cue.get("id"),"time":max(start,t),"kind":"时间范围","message":"字幕跨越区间边界"})
        resolved=G.prepare_segment(seg,seg["style"],seg["visual"],kana=seg["visual_kana"])
        params=resolved["params"]
        def issue(kind,msg,stamp=max(0,t)):
            issues.append({"id":cue.get("id"),"time":stamp,"kind":kind,"message":msg})
        if not params.get("font"):issue("字体","找不到所选字体")
        if resolved.get("missing"):issue("字体缺字",resolved["missing"])
        beats=params.get("beats",[])
        if beats and (beats[-1]>=seg["dur"] or any(a>=b for a,b in zip([0]+beats,beats))):issue("逐字拍点","拍点超出本句或顺序无效")
        if params.get("motion")=="大字" and params.get("cut_mode")=="逐字打点":
            expected=max(0,sum(not c.isspace() for c in resolved["text"])-1)
            if len(beats)!=expected:issue("逐字拍点",f"当前 {len(beats)} 个拍点，应有 {expected} 个")
        live=params.get("motion") in S.LIVE_MOTIONS
        active=[a for a in active if a[0]>t+.001]
        if any(a[1] or live for a in active):issue("Live 字幕重叠","与上句同时显示")
        active.append((finish,live))
        if sample and min(finish,end)>max(start,t):
            context=ctx(project["width"],project["height"],project["fps"],params.get("font"))
            boxes=[]
            for phase in (.25,.55,.82):
                stamp=max(start,t)+(min(finish,end)-max(start,t))*phase
                image=Image.new("RGBA",(context.w,context.h))
                G.R.draw_segment(image,stamp,resolved,context)
                box=image.getchannel("A").point(lambda v:255 if v>8 else 0).getbbox()
                if box:boxes.append((stamp,box))
            if not boxes:issue("画面抽查","三个抽查帧均无字幕像素")
            else:
                for stamp,(x0,y0,x1,y1) in boxes:
                    if min(x0,y0,context.w-x1,context.h-y1)<context.margin:
                        issue("画面抽查","字幕墨迹越过安全边距",stamp);break
    return issues

def export_worker(job,project,formats,video,start,end,name,plan=None):
    try:
        with tempfile.TemporaryDirectory(prefix=f"subfx-v07-delivery-{os.getpid()}-") as folder:
            destination=Path(job["folder"])
            opts=dict(video=video,segs=segments(project),w=project["width"],h=project["height"],
                      fps=project["fps"],start=start,end=end,style="D",params={},font=G.R.resolve_font(),
                      out_dir=plan["folder"] if plan else folder,name=name,formats=formats)
            if plan:opts["output_snapshot"]=plan["snapshot"]
            def progress(done,total):
                job.update(done=done,total=total)
            def log(message):
                job["log"]=str(message)[-400:]
            with LOCK:
                result=G.render_job(opts,on_log=log,on_progress=progress,should_cancel=job["cancel"].is_set)
            if not result:
                job["status"]="cancelled";return
            if plan:
                # A committed direct export cannot be described as cancelled.
                job.update(status="saved",outputs=[str(v) for v in result.values()])
                return
            if job["cancel"].is_set():
                job["status"]="cancelled";return
            files=[Path(v) for v in result.values()]
            if len(files)==1 and files[0].is_file():
                target=destination/files[0].name;shutil.move(str(files[0]),target)
            else:
                target=destination/(name+".zip")
                with zipfile.ZipFile(target,"w",compression=zipfile.ZIP_STORED) as archive:
                    for path in files:
                        if path.is_dir():
                            for frame in sorted(path.glob("sub_*.png")):
                                if job["cancel"].is_set():raise InterruptedError("已取消")
                                archive.write(frame,path.name+"/"+frame.name)
                        else:archive.write(path,path.name)
            with JOBS_LOCK:
                if job["cancel"].is_set():job["status"]="cancelled"
                else:job.update(path=target,status="ready")
    except Exception as exc:
        job.update(status="cancelled" if job["cancel"].is_set() else "error",error=str(exc))
    finally:
        if job["status"]!="ready":
            shutil.rmtree(job["folder"],ignore_errors=True)

def cleanup_proxy(entry):
    folder=entry.get("proxy_folder")
    if not folder:return
    root=Path(tempfile.gettempdir()).resolve(); path=Path(folder).resolve()
    if path.parent==root and path.name.startswith("subfx-v07-proxy-"):
        shutil.rmtree(path,ignore_errors=True)

def ffmpeg_proxy_sync_flags(help_text):
    # New FFmpeg removed the deprecated global -vsync switch.
    if re.search(r"(?m)^\s*-fps_mode(?:\s|\[)",help_text):
        return ["-fps_mode","vfr"]
    if re.search(r"(?m)^\s*-vsync(?:\s|\[)",help_text):
        return ["-vsync","vfr"]
    raise RuntimeError("FFmpeg 不支持可变帧率预览选项")

@lru_cache(maxsize=4)
def proxy_sync_args(ffmpeg):
    info=subprocess.run([ffmpeg,"-hide_banner","-h","full"],capture_output=True,
                        text=True,errors="replace",timeout=12,creationflags=G.CREATE_NO_WINDOW)
    return ffmpeg_proxy_sync_flags(info.stdout+"\n"+info.stderr)

def make_proxy(entry):
    """Local playback proxy for codecs the browser cannot decode; original media remains the export input."""
    import time
    try:
        folder=tempfile.mkdtemp(prefix=f"subfx-v07-proxy-{os.getpid()}-")
        entry["proxy_folder"]=folder
        target=Path(folder)/"preview.mp4"
        ffmpeg=str(ROOT/"ffmpeg.exe")
        vf=G._square_fit_filter(min(1280,entry["info"]["w"]),min(720,entry["info"]["h"]))+",pad=ceil(iw/2)*2:ceil(ih/2)*2"
        cmd=[ffmpeg,"-nostdin","-hide_banner","-loglevel","error","-i",entry["path"],
             "-map","0:V:0","-map","0:a:0?","-sn","-dn","-vf",vf,"-c:v","libx264",
             "-preset","ultrafast","-crf","23","-pix_fmt","yuv420p",*proxy_sync_args(ffmpeg),
             "-c:a","aac","-af","aresample=async=1:first_pts=0","-t",str(entry["info"]["dur"]),
             "-movflags","+faststart","-y",str(target)]
        with tempfile.TemporaryFile() as error_log:
            proc=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=error_log,
                                  creationflags=G.CREATE_NO_WINDOW)
            try:
                while proc.poll() is None:
                    if entry["cancel"].wait(.1):
                        proc.kill();proc.wait();entry["proxy_status"]="cancelled";return
                if proc.returncode or not target.is_file():
                    error_log.seek(0);detail=error_log.read().decode("utf-8",errors="replace").strip()
                    entry["proxy_status"]="error";entry["proxy_error"]="FFmpeg 无法创建兼容预览："+detail[-350:]
                    return
            finally:
                if proc.poll() is None:proc.kill();proc.wait()
        if entry["cancel"].is_set():entry["proxy_status"]="cancelled";return
        entry["proxy_path"]=target;entry["proxy_status"]="ready"
    except Exception as exc:
        entry["proxy_status"]="error";entry["proxy_error"]=str(exc)
    finally:
        if entry.get("proxy_status")!="ready" or entry["cancel"].is_set():cleanup_proxy(entry)

class Handler(BaseHTTPRequestHandler):
    server_version = "SubtitleFX-preview"
    def log_message(self,*args):
        pass
    def send(self, status, body, mime, headers=None):
        try:
            self.send_response(status)
            self.send_header("Content-Type",mime)
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Referrer-Policy","no-referrer")
            for key,value in (headers or {}).items():self.send_header(key,value)
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
            # Hover abort, navigation, and browser shutdown are normal.
            return
    def json(self,status,obj):
        self.send(status,json.dumps(obj,ensure_ascii=False).encode(),"application/json; charset=utf-8")
    def file_response(self,path,attachment=False):
        size=path.stat().st_size
        start,end=0,size-1
        range_header=self.headers.get("Range","")
        code=200
        if range_header and not attachment:
            match=re.fullmatch(r"bytes=(\d+)-(\d*)",range_header)
            if not match:return self.send(416,b"","application/octet-stream",{"Content-Range":f"bytes */{size}"})
            start=int(match[1]);end=min(size-1,int(match[2]) if match[2] else size-1)
            if start>end:return self.send(416,b"","application/octet-stream",{"Content-Range":f"bytes */{size}"})
            code=206
        self.send_response(code)
        self.send_header("Content-Type",mimetypes.guess_type(path)[0] or "application/octet-stream")
        self.send_header("Content-Length",str(end-start+1))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        if attachment:
            from urllib.parse import quote
            self.send_header("Content-Disposition","attachment; filename*=UTF-8''"+quote(path.name))
        else:self.send_header("Accept-Ranges","bytes")
        if code==206:self.send_header("Content-Range",f"bytes {start}-{end}/{size}")
        self.end_headers()
        with path.open("rb") as stream:
            stream.seek(start);remaining=end-start+1
            try:
                while remaining:
                    data=stream.read(min(1024*1024,remaining))
                    if not data:break
                    self.wfile.write(data);remaining-=len(data)
            except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):return False
        return remaining==0
    def allowed(self):
        host=self.headers.get("Host","")
        return host in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}")
    def do_GET(self):
        if not self.allowed():
            return self.json(403,{"error":"仅允许本机"})
        url=urlsplit(self.path)
        try:
            if url.path=="/api/init":
                return self.json(200,{"demo":DEMO,"styles":catalog(),"engine":"v0.6.2","preview_fps":18,"schema":C.parameter_schema(),"defaults":C.default_state(),"styleDefaults":{n:C.card_defaults(n) for n in NAMES},"stylePatches":{n:C.card_patch(n) for n in NAMES}})
            if url.path=="/api/font-sample":
                label=parse_qs(url.query).get("label",[""])[0]
                if label not in dict(G.FONT_CHOICES):raise ValueError("未知字体")
                state=C.default_state();state.update(S.patch("常规字幕",G))
                state.update(font_label=label,edge="无",size="45",pos_y=".5",opacity="100")
                cue=dict(id="font",start=0,end=2,text="夏日・風の光",card="常规字幕",
                         settings=state,size=45,x=.5,y=.5,opacity=100)
                project=dict(width=360,height=96,fps=25,duration=2,cues=[cue])
                return self.send(200,preview_frame(project,1),"image/png")
            if url.path=="/api/gallery":
                args=parse_qs(url.query)
                name=args["name"][0]
                frame=int(args["frame"][0])
                if name not in NAMES or not 0<=frame<=250:
                    raise ValueError("无效的风格")
                return self.send(200,draw_card(name,frame),"image/png")
            if url.path=="/api/media/wave":
                token=parse_qs(url.query).get("token",[""])[0]
                entry=MEDIA.get(token)
                if not entry:return self.json(404,{"error":"素材未关联"})
                if "wave" not in entry:
                    wave=timeline.peaks(str(ROOT/"ffmpeg.exe"),entry["path"],G.CREATE_NO_WINDOW,entry["cancel"])
                    if wave is None:return self.json(200,{"wave":[],"onsets":[],"step":.01})
                    n=max(1,math.ceil(len(wave)/24000))
                    display=[round(float(wave[i:i+n].max()),3) for i in range(0,len(wave),n)]
                    gains=wave[4:]-wave[:-4]
                    onsets=[round((i+4)/100,2) for i,v in enumerate(gains) if v>.08]
                    entry["wave"]={"wave":display,"onsets":onsets,"step":n/100}
                return self.json(200,entry["wave"])
            if url.path=="/api/media/proxy-status":
                token=parse_qs(url.query).get("token",[""])[0]
                entry=MEDIA.get(token)
                if not entry:return self.json(404,{"error":"素材未关联"})
                return self.json(200,{"status":entry.get("proxy_status","idle"),"error":entry.get("proxy_error","")})
            if url.path=="/api/media/still":
                q=parse_qs(url.query);entry=MEDIA.get(q.get("token",[""])[0])
                if not entry:return self.json(404,{"error":"素材未关联"})
                t=checked_number(q.get("time",[0])[0],0,entry["info"]["dur"])
                image=G.grab_frame(entry["path"],min(t,max(0,entry["info"]["dur"]-.001)),entry["cancel"])
                if image is None:return self.json(400,{"error":"未取得媒体帧"})
                return self.send(200,png(image),"image/png")
            if url.path=="/api/media/file":
                q=parse_qs(url.query);token=q.get("token",[""])[0]
                entry=MEDIA.get(token)
                if not entry:return self.json(404,{"error":"素材未关联"})
                if q.get("proxy",["0"])[0]=="1":
                    if entry.get("proxy_status")!="ready":return self.json(404,{"error":"代理尚未就绪"})
                    return self.file_response(entry["proxy_path"])
                return self.file_response(Path(entry["path"]))
            if url.path=="/api/export/status":
                key=parse_qs(url.query).get("id",[""])[0]
                with JOBS_LOCK:
                    job=JOBS.get(key)
                    if key in CANCELLED_STARTS:return self.json(200,{"status":"cancelled"})
                    if not job:return self.json(404,{"error":"任务不存在"})
                return self.json(200,{k:job.get(k) for k in ("status","done","total","log","error","name","outputs")})
            if url.path=="/api/export/download":
                key=parse_qs(url.query).get("id",[""])[0];job=JOBS.get(key)
                if not job or job["status"]!="ready":return self.json(404,{"error":"成片未就绪"})
                if self.file_response(job["path"],attachment=True):
                    job["status"]="downloaded"
                    shutil.rmtree(job["folder"],ignore_errors=True)
                return
            if url.path=="/api/recovery":
                return self.json(200,recovery_candidates())
            if url.path=="/api/presets":
                path=PRESET_PATH
                data=json.loads(path.read_text("utf-8-sig")) if path.exists() else {}
                for preset in data.values():C.V.validate_settings(preset,C.STYLE_KEYS);C.V.validate_profiles(preset)
                return self.json(200,data)
            if url.path=="/api/health":
                return self.json(200,{"ok":True,"engine":"v0.6.2"})
            path=(DIST / (url.path.lstrip("/") or "index.html")).resolve()
            if not path.is_relative_to(DIST.resolve()) or not path.is_file():
                return self.json(404,{"error":"找不到资源"})
            mime=mimetypes.guess_type(path)[0] or "application/octet-stream"
            if path.suffix==".js":
                mime="text/javascript"
            return self.send(200,path.read_bytes(),mime)
        except (ValueError,KeyError,TypeError) as exc:
            self.json(400,{"error":str(exc)})
        except Exception as exc:
            self.json(500,{"error":str(exc)})
    def do_POST(self):
        if not self.allowed() or self.headers.get("Origin","") not in ("",f"http://127.0.0.1:{self.server.server_port}",f"http://localhost:{self.server.server_port}"):
            return self.json(403,{"error":"仅允许本机工作台"})
        try:
            length=int(self.headers.get("Content-Length","0"))
            if length<=0 or length>12*1024*1024 or self.headers.get("Content-Type")!="application/json":
                raise ValueError("无效请求")
            payload=json.loads(self.rfile.read(length))
            if self.path=="/api/recovery/save":
                project=payload["project"];data=C.native_export(project)
                RECOVERY_DIR.mkdir(parents=True,exist_ok=True)
                write_json(RECOVERY_DIR/RECOVERY_FILE,{"name":payload.get("name","未命名工程"),"project":data,
                    "width":project["width"],"height":project["height"],"fps":project["fps"],"duration":project["duration"]})
                return self.json(200,{"ok":True})
            if self.path=="/api/recovery/clear":
                (RECOVERY_DIR/RECOVERY_FILE).unlink(missing_ok=True)
                return self.json(200,{"ok":True})
            if self.path=="/api/recovery/restore":
                key=payload["id"]
                if not any(c["id"]==key for c in recovery_candidates()):raise ValueError("恢复快照不再可用")
                path=RECOVERY_DIR/key
                if payload.get("discard"):
                    path.unlink();return self.json(200,{"ok":True})
                body=json.loads(path.read_text("utf-8"))
                result=C.native_import(body["project"],body.get("width",1920),body.get("height",1080),body.get("fps",25))
                result["duration"]=max(result["duration"],body.get("duration",0))
                write_json(RECOVERY_DIR/RECOVERY_FILE,body);path.unlink()
                return self.json(200,result)
            if self.path=="/api/preflight":
                project=checked_project(payload["project"])
                with LOCK:
                    issues=preflight(project,payload["project"],bool(payload.get("sample")),payload.get("start",0),payload.get("end"))
                return self.json(200,issues)
            if self.path=="/api/output/select":
                import tkinter as tk
                from tkinter import filedialog
                root=tk.Tk();root.withdraw();root.attributes("-topmost",True)
                try:folder=filedialog.askdirectory(parent=root,title="选择出片目录",mustexist=True)
                finally:root.destroy()
                if not folder:return self.json(200,{"cancelled":True})
                key=uuid.uuid4().hex;DESTINATIONS[key]=folder
                return self.json(200,{"token":key,"path":folder})
            if self.path=="/api/output/open":
                folder=DESTINATIONS.get(payload.get("token"))
                if not folder or not Path(folder).is_dir():raise ValueError("请先选择输出目录")
                if os.name=="nt":os.startfile(folder)
                else:subprocess.Popen(["xdg-open",folder])
                return self.json(200,{"ok":True})
            if self.path=="/api/output/plan":
                folder=DESTINATIONS.get(payload["token"])
                if not folder:raise ValueError("请重新选择输出目录")
                name=payload["name"].strip();fmts=payload["formats"]
                if not name or len(name)>60 or name in (".","..") or re.search('[\\\\/:*?"<>|]',name):raise ValueError("无效输出名称")
                if not fmts or set(fmts)-{"prores","webm","png","preview","burned_mov"}:raise ValueError("无效导出格式")
                paths=G._export_paths(folder,name,fmts);snapshot=G._export_snapshot(paths)
                token=uuid.uuid4().hex
                EXPORT_PLANS[token]={"folder":folder,"snapshot":snapshot,"name":name,"formats":fmts}
                existing=[str(v) for v in paths.values() if os.path.exists(v)]
                return self.json(200,{"token":token,"existing":existing})
            if self.path=="/api/media/proxy":
                entry=MEDIA.get(payload.get("token",""))
                if not entry:raise ValueError("素材未关联")
                with MEDIA_LOCK:
                    if entry.get("proxy_status") not in ("running","ready"):
                        entry["proxy_status"]="running";entry["proxy_error"]=""
                        worker=threading.Thread(target=make_proxy,args=(entry,),daemon=True)
                        entry["proxy_thread"]=worker;worker.start()
                return self.json(200,{"status":entry["proxy_status"]})
            if self.path in ("/api/media/select","/api/media/relink"):
                # File access is granted only by the local native file picker, never by a request path.
                if self.path=="/api/media/relink":
                    path=payload["path"]
                    # Only an explicitly confirmed local video path; never UNC or a general file read.
                    if not isinstance(path,str) or not os.path.isabs(path) or path.startswith(("\\\\","//")) or Path(path).suffix.lower() not in (".mp4",".mov",".mkv",".avi",".webm",".m4v",".ts",".mxf",".mpg",".wmv"):
                        raise ValueError("原素材不是可关联的本地视频，请重新选择")
                else:
                    import tkinter as tk
                    from tkinter import filedialog
                    root=tk.Tk();root.withdraw();root.attributes("-topmost",True)
                    try:
                        path=filedialog.askopenfilename(parent=root,title="选择本地视频素材",
                            filetypes=[("视频","*.mp4 *.mov *.mkv *.avi *.webm *.m4v"),("全部","*.*")])
                    finally:root.destroy()
                    if not path:return self.json(200,{"cancelled":True})
                info=G.probe_video(path)
                token=uuid.uuid4().hex
                with MEDIA_LOCK:
                    for previous in MEDIA.values():
                        previous["cancel"].set();RETIRED_MEDIA.append(previous)
                        if previous.get("proxy_status")!="running":cleanup_proxy(previous)
                    MEDIA.clear();MEDIA[token]={"path":path,"info":info,"cancel":threading.Event()}
                return self.json(200,{"token":token,"path":path,"name":Path(path).name,**info})
            if self.path=="/api/export/cancel":
                key=payload.get("id", "")
                if not isinstance(key,str) or not re.fullmatch(r"[0-9a-f]{32}",key):raise ValueError("无效导出任务 ID")
                with JOBS_LOCK:
                    job=JOBS.get(key)
                    if job and job["status"]=="running":job["cancel"].set()
                    elif job and job["status"]=="ready":
                        job["status"]="cancelled";shutil.rmtree(job["folder"],ignore_errors=True)
                    elif not job and payload.get("pending"):CANCELLED_STARTS.add(key)
                    elif not job and key not in CANCELLED_STARTS:return self.json(404,{"error":"任务不存在"})
                return self.json(200,{"ok":True})
            if self.path=="/api/project/raw":
                return self.json(200,C.replace_lyrics(payload["project"],payload["lyrics"]))
            if self.path=="/api/style/parts":
                source=payload["source"];C.V.validate_settings(source,C.STYLE_KEYS)
                result=[]
                for target in payload["targets"]:
                    C.V.validate_settings(target,C.STYLE_KEYS)
                    fields,skipped=S.selected_style_fields(source,target,payload["groups"])
                    result.append({"fields":fields,"skipped":list(skipped)})
                return self.json(200,result)
            if self.path=="/api/presets/edit":
                path=PRESET_PATH
                data=json.loads(path.read_text("utf-8-sig")) if path.exists() else {}
                for preset in data.values():C.V.validate_settings(preset,C.STYLE_KEYS);C.V.validate_profiles(preset)
                op=payload["op"];name=payload["name"].strip()
                if not name or len(name)>120:raise ValueError("预设名称无效")
                if op=="save":
                    if name in data and not payload.get("overwrite"):raise ValueError("同名预设已存在")
                    preset=payload["preset"];C.V.validate_settings(preset,C.STYLE_KEYS);C.V.validate_profiles(preset)
                    data[name]=preset
                elif op=="delete":data.pop(name)
                elif op=="rename":
                    target=payload["target"].strip()
                    if not target or len(target)>120 or target in data:raise ValueError("目标名称无效或已存在")
                    data[target]=data.pop(name)
                else:raise ValueError("未知操作")
                write_json(path,data)
                return self.json(200,data)
            if self.path=="/api/project/tap":
                current=payload["project"]
                native=C.native_export(current)
                rows=G.scan_lyric_lines(native["lyrics"])
                row=next((r for r in rows if r["t0"] is None),None)
                if not row:raise ValueError("没有待点拍行")
                t=checked_number(payload["time"],0,current["duration"])
                t=max(0,t-float(native["params"]["offset"] or 0)-float(native["params"]["lead"] or 0))
                lines=native["lyrics"].split("\n")
                m,sec=divmod(round(t*1000),60000)
                lines[row["line"]-1]=f"[{m:02d}:{sec/1000:06.3f}] "+lines[row["line"]-1]
                native["lyrics"]="\n".join(lines)
                new=C.native_import(native,current["width"],current["height"],current["fps"])
                new["tappedId"]=next(c["id"] for c in new["cues"] if c["line"]==row["line"])
                new["duration"]=max(current["duration"],new["duration"])
                return self.json(200,new)
            if self.path=="/api/project/open":
                return self.json(200,C.native_import(payload["data"]))
            if self.path=="/api/txt":
                return self.json(200,C.import_txt(payload["data"],payload.get("auto",False),payload.get("interval",2.8),payload.get("base")))
            if self.path=="/api/project/save":
                checked_project(payload["project"])
                return self.json(200,C.native_export(payload["project"]))
            project=checked_project(payload["project"])
            if self.path=="/api/frame":
                t=checked_number(payload["time"],0,project["duration"])
                selected=payload.get("selected")
                if selected:
                    body,bounds=preview_frame(project,t,selected)
                    return self.send(200,body,"image/png",{"X-Subtitle-Bounds":json.dumps(bounds)})
                return self.send(200,preview_frame(project,t),"image/png")
            if self.path=="/api/export/start":
                fmts=payload.get("formats",["prores"])
                if not isinstance(fmts,list) or not fmts or len(set(fmts))!=len(fmts) or set(fmts)-{"prores","webm","png","preview","burned_mov"}:
                    raise ValueError("请选择有效输出格式")
                name=payload.get("name","subs").strip()
                if not name or len(name)>60 or name in (".","..") or re.search(r'[\\\\/:*?"<>|]',name):
                    raise ValueError("无效输出名称")
                start=checked_number(payload.get("start",0),0,project["duration"])
                end=checked_number(payload.get("end",project["duration"]),start+.001,project["duration"])
                plan_token=payload.get("planToken")
                plan=EXPORT_PLANS.pop(plan_token,None) if plan_token else None
                if plan_token and (not plan or plan["name"]!=name or plan["formats"]!=fmts):raise ValueError("输出计划已失效，请重新确认")
                token=payload.get("mediaToken","")
                entry=MEDIA.get(token)
                video=entry["path"] if entry else ""
                if set(fmts)&{"preview","burned_mov"} and not video:
                    raise ValueError("带底片输出需要先关联本地视频")
                if entry and end>entry["info"]["dur"]+.001:
                    raise ValueError("导出范围超过视频时长")
                if not project["cues"]:raise ValueError("没有可渲染的字幕")
                # Match the user's explicit export request; the stable engine does transactional writes into a private folder.
                key=payload.get("id") or uuid.uuid4().hex
                if not isinstance(key,str) or not re.fullmatch(r"[0-9a-f]{32}",key):raise ValueError("无效导出任务 ID")
                with JOBS_LOCK:
                    if key in CANCELLED_STARTS:return self.json(200,{"id":key})
                    if key in JOBS:raise ValueError("导出任务 ID 已使用")
                    if any(j["status"] in ("running","ready") for j in JOBS.values()):
                        raise ValueError("已有导出，请先下载或取消")
                    dest=tempfile.mkdtemp(prefix=f"subfx-v07-result-{os.getpid()}-")
                    job=dict(status="running",done=0,total=max(1,round((end-start)*project["fps"])),
                             log="",name=name,folder=dest,cancel=threading.Event())
                    JOBS[key]=job
                threading.Thread(target=export_worker,args=(job,project,fmts,video,start,end,name,plan),daemon=True).start()
                return self.json(200,{"id":key})
            if self.path=="/api/export":
                # Prototype: explicit click exports a short, transparent real render.
                # No arbitrary paths or writes to the user's project; browser gets a download.
                if project["duration"]>15 or project["width"]*project["height"]*project["fps"]*project["duration"]>600_000_000:
                    raise ValueError("样机导出限15秒/6亿像素帧，请用稳定版导出长片")
                with tempfile.TemporaryDirectory(prefix=f"subfx-v07-export-{os.getpid()}-") as folder:
                    opts=dict(video="",segs=segments(project),w=project["width"],h=project["height"],
                              fps=project["fps"],start=0,end=project["duration"],
                              style="D",params={},font=G.R.resolve_font(),out_dir=folder,
                              name="subtitle-v07",formats=["prores"])
                    with LOCK:
                        result=G.render_job(opts)
                    body=Path(result["prores"]).read_bytes()
                return self.send(200,body,"video/quicktime",{"Content-Disposition":'attachment; filename="subtitle-v07_layer_4444.mov"'})
            return self.json(404,{"error":"找不到接口"})
        except (ValueError,KeyError,TypeError) as exc:
            self.json(400,{"error":str(exc)})
        except Exception as exc:
            self.json(500,{"error":str(exc)})

def clean_orphan_temp(temp_root=None):
    """Remove only this application's verified temporary directories whose owner process is gone."""
    root=Path(temp_root or tempfile.gettempdir()).resolve()
    for candidate in root.glob("subfx-v07-*"):
        match=re.fullmatch(r"subfx-v07-(?:proxy|delivery|result|export)-([0-9]+)-[a-zA-Z0-9_]+",candidate.name)
        if not match:continue
        try:
            if candidate.is_symlink() or candidate.resolve().parent!=root or not candidate.is_dir():continue
            attrs=getattr(candidate.lstat(),"st_file_attributes",0)
            if attrs&0x400:continue  # Never traverse a Windows reparse point.
            if EditorMixin.recovery_owner_running(None,Path(match[1]+"-check.json")):continue
            shutil.rmtree(candidate,ignore_errors=True)
        except OSError:continue

def clean_jobs():
    for entry in [*MEDIA.values(),*RETIRED_MEDIA]:entry['cancel'].set()
    for entry in [*MEDIA.values(),*RETIRED_MEDIA]:
        worker=entry.get("proxy_thread")
        if worker and worker.is_alive():worker.join(timeout=4)
        if not worker or not worker.is_alive():cleanup_proxy(entry)
    for job in JOBS.values():
        job["cancel"].set()
    import time
    deadline=time.monotonic()+8
    while any(j["status"]=="running" for j in JOBS.values()) and time.monotonic()<deadline:
        time.sleep(.1)
    for job in JOBS.values():
        if job["status"]!="running":shutil.rmtree(job["folder"],ignore_errors=True)

def main():
    clean_orphan_temp()
    parser=argparse.ArgumentParser()
    parser.add_argument("--port",type=int,default=0)
    parser.add_argument("--no-open",action="store_true")
    parser.add_argument("--desktop",action="store_true",help="Open a private Edge app window, no browser toolbar")
    args=parser.parse_args()
    if not (DIST/"index.html").exists():
        raise SystemExit("请先在 frontend 运行 npm ci 和 npm run build")
    server=ThreadingHTTPServer(("127.0.0.1",args.port),Handler)
    url=f"http://127.0.0.1:{server.server_port}/"
    print(f"Spectrum workbench: {url}",flush=True)
    if args.desktop and not args.no_open and os.name == "nt":
        roots = [os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")]
        edge = next((Path(root)/"Microsoft"/"Edge"/"Application"/"msedge.exe" for root in roots
                     if root and (Path(root)/"Microsoft"/"Edge"/"Application"/"msedge.exe").is_file()), None)
        if edge:
            # A private profile avoids using or changing the user's normal browser session.
            # It also makes the process lifetime correspond to this workbench window.
            with tempfile.TemporaryDirectory(prefix="subfx-v07-window-") as profile:
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                proc = subprocess.Popen([str(edge), "--app="+url, "--user-data-dir="+profile,
                                         "--no-first-run", "--no-default-browser-check",
                                         "--disable-background-mode", "--disable-sync",
                                         "--window-size=1440,900"])
                try:
                    proc.wait()
                except KeyboardInterrupt:
                    proc.terminate()
                    proc.wait(timeout=10)
                finally:
                    server.shutdown()
                    server.server_close()
                    clean_jobs()
                    worker.join(timeout=3)
            return
    if not args.no_open:
        import webbrowser
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        clean_jobs()

if __name__=="__main__":
    main()
