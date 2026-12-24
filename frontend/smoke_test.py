"""Run against the built v0.7 prototype with the embedded Python."""
import io
import base64
import copy
import time
import zipfile
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import urllib.request
from PIL import Image
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import server as S

def main():
    app = S.ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
    thread = threading.Thread(target=app.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{app.server_port}"
    def request(path, body=None):
        if body is None:
            return urllib.request.urlopen(url+path, timeout=60).read()
        req = urllib.request.Request(url+path, data=json.dumps(body).encode(),
                                     headers={"Content-Type":"application/json"}, method="POST")
        return urllib.request.urlopen(req, timeout=120).read()
    try:
        info=json.loads(request("/api/init"))
        assert len(info["styles"])==12
        for s in info["styles"]:
            still=S.draw_card(s["name"],s["still"])
            with Image.open(io.BytesIO(still)) as img:
                assert img.mode=="RGBA" and img.size==(288,162)
        assert S.draw_card("夏日",5)!=S.draw_card("夏日",24)
        assert S.draw_card("氛围",5)!=S.draw_card("氛围",24)
        print("12 real style previews; animated frames differ")
        p=dict(width=320,height=180,fps=25,duration=2,cues=[
            dict(id="test",start=0,end=2,text="風の空",card="夏日",size=32,x=.5,y=.6,opacity=100)])
        with Image.open(io.BytesIO(request("/api/frame",{"project":p,"time":1.5}))) as im:
            assert im.mode=="RGBA" and im.size==(320,180) and im.getchannel("A").getextrema()==(0,255)
        print("Real preview RGBA (0,255)")
        data=request("/api/export",{"project":p})
        with tempfile.TemporaryDirectory(prefix="subfx-v07-api-test-") as td:
            path=Path(td)/"test_layer_4444.mov"
            path.write_bytes(data)
            ff=S.ROOT/"ffmpeg.exe"
            meta=subprocess.run([str(ff),"-hide_banner","-i",str(path)],capture_output=True,text=True,errors="replace").stderr
            assert "prores (4444)" in meta and "yuva" in meta
            raw=subprocess.run([str(ff),"-hide_banner","-loglevel","error","-ss","1.5","-i",str(path),"-frames:v","1","-f","rawvideo","-pix_fmt","rgba","-"],capture_output=True,check=True).stdout
            image=Image.frombytes("RGBA",(320,180),raw)
            assert image.getchannel("A").getextrema()==(0,255)
        assert not Path(td).exists()
        print("Real ProRes 4444 output, decoded alpha (0,255), temporary output cleaned")

        # Native TXT parsing, saved project schema and round-trip preserve original raw text, offsets, style, and beat metadata.
        native=S.C.defaults()
        native["lyrics"]="# notes\n[00:00.250] 朝の光 @拍=0.25,0.6\n[00:02.50] 風 @D @x=.4\n未点拍\n"
        native["video"]="F:/test/missing-source.mp4"
        native["params"]["offset"]="0.10"
        native["params"]["lead"]="0"
        native["music"]={"markers":[{"time":0.25,"label":"测试"}],"range":[.2,2.]}
        native["format"]="subtitle-studio/2"
        native["cues"]={"2":{"id":"a"*32,"duration":1.5,"fields":{"rotation":"15","edge":"柔影","opacity":"78"}}}
        opened=json.loads(request("/api/project/open",{"data":native}))
        assert opened["untimed"]==1 and len(opened["cues"])==2 and opened["videoPath"]==native["video"]
        first=opened["cues"][0]
        assert first["start"]==.35 and first["beats"]==[.25,.6] and first["settings"]["rotation"]=="15"
        unchanged=json.loads(request("/api/project/save",{"project":opened}))
        assert unchanged==native,(unchanged,native)
        first["text"]="新文本";first["start"]=.55;first["end"]=1.7;first["settings"]["rotation"]="-18"
        first["inherits"]=[k for k in first["inherits"] if k!="rotation"]
        saved=json.loads(request("/api/project/save",{"project":opened}))
        assert saved["video"]==native["video"] and saved["music"]==native["music"] and "未点拍" in saved["lyrics"]
        edited=json.loads(request("/api/project/open",{"data":saved}))
        assert edited["cues"][0]["text"]=="新文本" and edited["cues"][0]["settings"]["rotation"]=="-18"
        assert edited["cues"][0]["beats"]==[.25,.6] and abs(edited["cues"][0]["start"]-.55)<1e-6
        raw="第一句\n第二句\n# 注释\n第三句".encode("utf-8-sig")
        converted=json.loads(request("/api/txt",{"data":base64.b64encode(raw).decode(),"auto":True,"interval":2.8}))
        assert len(converted["cues"])==3 and converted["untimed"]==0
        assert [c["start"] for c in converted["cues"]]==[0.,2.8,5.6]
        raw="[00:00.5] 文本\n[00:03] 下一句".encode("utf-16")
        timed=json.loads(request("/api/txt",{"data":base64.b64encode(raw).decode(),"auto":False}))
        assert timed["encoding"]=="utf-16" and [c["start"] for c in timed["cues"]]==[.5,3.]
        assert len(info["schema"])==5 and sum(len(fs) for group,fs in info["schema"])>=30
        print("Native JSON unchanged round-trip + edited compat, video link, beats, music marker, UTF-8 BOM/UTF-16 TXT, auto times, full parameter schema")

        # Untimed lyric row can be assigned from the live playback position, preserving original notes.
        tapped=json.loads(request("/api/project/tap",{"project":edited,"time":3.5}))
        assert tapped["untimed"]==0 and any(c["text"]=="未点拍" and abs(c["start"]-3.5)<.001 for c in tapped["cues"])
        print("Untimed row timestamped at playback position, native source preserved")

        # New async production path, PNG + ProRes output, streamed download with cleanup; short test uses real engine.
        result=json.loads(request("/api/export/start",{"project":p,"name":"test","formats":["prores","png"],"start":0,"end":1}))
        job=result["id"];folder=Path(S.JOBS[job]["folder"])
        deadline=time.monotonic()+60
        while time.monotonic()<deadline:
            progress=json.loads(request("/api/export/status?id="+job))
            if progress["status"]!="running":break
            time.sleep(.2)
        assert progress["status"]=="ready",progress
        output=request("/api/export/download?id="+job)
        with zipfile.ZipFile(io.BytesIO(output)) as z:
            names=z.namelist()
            assert any(x.endswith("_layer_4444.mov") for x in names)
            assert len([x for x in names if x.endswith(".png")])==25
        deadline=time.monotonic()+5
        while folder.exists() and time.monotonic()<deadline:time.sleep(.1)
        assert not folder.exists()
        print("Async export: real ProRes + 25 PNG frames, streamed ZIP, cleanup complete")

        # Register only a generated test video, mimicking the local picker output.
        with tempfile.TemporaryDirectory(prefix="subfx-v07-media-test-") as td:
            media=Path(td)/"clip.mp4"
            subprocess.run([str(S.ROOT/"ffmpeg.exe"),"-y","-loglevel","error","-f","lavfi","-i","color=black:s=320x180:r=25:d=2",
                            "-f","lavfi","-i","anullsrc=r=8000:cl=mono","-t","2","-c:v","libx264","-c:a","aac",str(media)],check=True,capture_output=True)
            token="test-media"
            meta=S.G.probe_video(media)
            S.MEDIA[token]={"path":str(media),"info":meta,"cancel":threading.Event()}
            req=urllib.request.Request(url+"/api/media/file?token="+token,headers={"Range":"bytes=0-31"})
            with urllib.request.urlopen(req) as response:
                assert response.status==206 and response.read()==media.read_bytes()[:32]
            waveform=json.loads(request("/api/media/wave?token="+token))
            assert len(waveform["wave"])>=190 and max(waveform["wave"])==0 and not waveform["onsets"]
            result=json.loads(request("/api/export/start",{"project":p,"name":"full_formats","formats":["webm","preview","burned_mov"],"start":0,"end":1,"mediaToken":token}))
            job=result["id"];folder=Path(S.JOBS[job]["folder"]);deadline=time.monotonic()+60
            while time.monotonic()<deadline:
                progress=json.loads(request("/api/export/status?id="+job))
                if progress["status"]!="running":break
                time.sleep(.2)
            assert progress["status"]=="ready",progress
            with zipfile.ZipFile(io.BytesIO(request("/api/export/download?id="+job))) as z:
                names=z.namelist()
                assert any(n.endswith("_layer_vp9.webm") for n in names) and any(n.endswith("_preview.mp4") for n in names) and any(n.endswith("_burned.mov") for n in names)
            deadline=time.monotonic()+5
            while folder.exists() and time.monotonic()<deadline:time.sleep(.1)
            assert not folder.exists()
            S.MEDIA.pop(token)
        print("Native media byte ranges, FFmpeg waveform, VP9/preview/burned outputs passed")
        result=json.loads(request("/api/export/start",{"project":p,"name":"cancel","formats":["prores"],"start":0,"end":2}))
        job=result["id"];folder=Path(S.JOBS[job]["folder"])
        request("/api/export/cancel",{"id":job})
        deadline=time.monotonic()+10
        while time.monotonic()<deadline and folder.exists():time.sleep(.1)
        assert not folder.exists() and S.JOBS[job]["status"]=="cancelled"
        print("Async cancel cleaned its private output folder")

        # Validate raw editing and selective style adaptation use the legacy engine.
        raw_project=json.loads(request("/api/project/raw",{"project":edited,"lyrics":saved["lyrics"].replace("新文本","原文修改")}))
        assert any(c["text"]=="原文修改" and c["settings"]["rotation"]=="-18" for c in raw_project["cues"])
        state=S.C.default_state();other=copy.deepcopy(state);other["size"]="111";other["rotation"]="24"
        parts=json.loads(request("/api/style/parts",{"source":other,"targets":[state],"groups":["位置与排版"]}))
        assert parts[0]["fields"]["rotation"]=="24" and "size" not in parts[0]["fields"]
        issues=json.loads(request("/api/preflight",{"project":p,"sample":True,"start":0,"end":2}))
        assert isinstance(issues,list)
        with tempfile.TemporaryDirectory(prefix="subfx-v07-recovery-test-") as td:
            real=S.RECOVERY_DIR;S.RECOVERY_DIR=Path(td)
            try:
                request("/api/recovery/save",{"project":edited,"name":"测试恢复"})
                recovery=Path(td)/S.RECOVERY_FILE
                assert recovery.is_file()
                assert json.loads(recovery.read_text("utf-8"))["project"]["lyrics"]==saved["lyrics"]
                request("/api/recovery/clear",{})
                assert not recovery.exists()
                # Check native recovery candidate listing uses a known invalid PID, not current instance.
                fake=Path(td)/("4294967295-"+"a"*32+".json")
                fake.write_text(json.dumps({"name":"恢复测试","project":saved},ensure_ascii=False),"utf-8")
                candidates=json.loads(request("/api/recovery"))
                assert candidates and candidates[0]["id"]==fake.name
                restored=json.loads(request("/api/recovery/restore",{"id":fake.name}))
                assert restored["cues"][0]["text"]=="新文本" and not fake.exists()
                request("/api/recovery/clear",{})
            finally:S.RECOVERY_DIR=real
        print("Raw edit mappings, legacy selective style fields, sampled preflight, atomic recovery save/restore/clear")
        with tempfile.TemporaryDirectory(prefix="subfx-v07-direct-test-") as td:
            S.DESTINATIONS["test-output"]=td
            plan=json.loads(request("/api/output/plan",{"token":"test-output","name":"direct","formats":["prores"]}))
            assert not plan["existing"]
            result=json.loads(request("/api/export/start",{"project":p,"name":"direct","formats":["prores"],"start":0,"end":1,"planToken":plan["token"]}))
            job=result["id"];deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                progress=json.loads(request("/api/export/status?id="+job))
                if progress["status"]!="running":break
                time.sleep(.2)
            assert progress["status"]=="saved" and (Path(td)/"direct_layer_4444.mov").is_file(),progress
            old=(Path(td)/"direct_layer_4444.mov").read_bytes()
            plan=json.loads(request("/api/output/plan",{"token":"test-output","name":"direct","formats":["prores"]}))
            assert plan["existing"]
            # The stable render job must reject changed output after confirmation.
            (Path(td)/"direct_layer_4444.mov").write_bytes(b"externally changed")
            result=json.loads(request("/api/export/start",{"project":p,"name":"direct","formats":["prores"],"start":0,"end":1,"planToken":plan["token"]}))
            job=result["id"];deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                progress=json.loads(request("/api/export/status?id="+job))
                if progress["status"]!="running":break
                time.sleep(.2)
            assert progress["status"]=="error" and (Path(td)/"direct_layer_4444.mov").read_bytes()==b"externally changed"
            S.DESTINATIONS.pop("test-output")
        print("Native output directory: direct ProRes save, unchanged-overwrite snapshot gate and external edit protection")

        assert info["styleDefaults"]["盗作 Live · 副歌"]["size"]=="72"
        assert info["styleDefaults"]["盗作 Live · 主歌"]["pos_y"]=="0.5"
        from urllib.parse import quote
        sample=request("/api/font-sample?label="+quote(info["defaults"]["font_label"]))
        with Image.open(io.BytesIO(sample)) as image:assert image.mode=="RGBA" and image.size==(360,96)
        req=urllib.request.Request(url+"/api/frame",data=json.dumps({"project":p,"time":1.5,"selected":"test"}).encode(),
                                   headers={"Content-Type":"application/json"},method="POST")
        with urllib.request.urlopen(req) as response:
            bounds=json.loads(response.headers["X-Subtitle-Bounds"])
            assert bounds and len(bounds)==4 and 0<=bounds[0]<bounds[2]<=1 and 0<=bounds[1]<bounds[3]<=1
            response.read()
        with tempfile.TemporaryDirectory(prefix="subfx-v07-presets-test-") as td:
            real=S.PRESET_PATH;S.PRESET_PATH=Path(td)/"presets.json"
            try:
                assert json.loads(request("/api/presets"))=={}
                state=S.C.card_defaults("盗作 Live · 主歌")
                data=json.loads(request("/api/presets/edit",{"op":"save","name":"测试","preset":state}))
                assert data["测试"]["motion"]=="打字"
                data=json.loads(request("/api/presets/edit",{"op":"rename","name":"测试","target":"测试2"}))
                assert "测试2" in data and "测试" not in data
                data=json.loads(request("/api/presets/edit",{"op":"delete","name":"测试2"}))
                assert not data
            finally:S.PRESET_PATH=real
        print("Exact Live defaults, true font sample, rendered alpha selection bounds, isolated existing-format preset CRUD")

        long=dict(width=160,height=90,fps=10,duration=61,cues=[
            dict(id="long",start=0,end=2,text="光",card="夏日",size=16,x=.5,y=.6,opacity=100),
            dict(id="long2",start=58,end=61,text="空",card="映画" if "映画" in S.NAMES else "电影",size=16,x=.5,y=.6,opacity=100)])
        result=json.loads(request("/api/export/start",{"project":long,"name":"long","formats":["prores"],"start":0,"end":61}))
        job=result["id"];deadline=time.monotonic()+90
        while time.monotonic()<deadline:
            progress=json.loads(request("/api/export/status?id="+job))
            if progress["status"]!="running":break
            time.sleep(.2)
        assert progress["status"]=="ready" and progress["total"]==610,progress
        with tempfile.TemporaryDirectory(prefix="subfx-long-check-") as td:
            path=Path(td)/"long.mov";path.write_bytes(request("/api/export/download?id="+job))
            meta=subprocess.run([str(S.ROOT/"ffmpeg.exe"),"-hide_banner","-i",str(path),"-map","0:v:0","-f","null","-","-progress","pipe:1"],
                                capture_output=True,text=True,errors="replace",timeout=20)
            assert meta.returncode==0 and "frame=610" in meta.stdout,meta.stdout
        with tempfile.TemporaryDirectory(prefix="subfx-orphan-check-") as td:
            root=Path(td)
            stale=root/"subfx-v07-proxy-4294967295-test";stale.mkdir();(stale/"preview.mp4").write_bytes(b"test")
            keep=root/"subfx-v07-proxy-not-an-owner";keep.mkdir()
            S.clean_orphan_temp(root)
            assert not stale.exists() and keep.is_dir()
        print("Real 61-second/610-frame transparent render, decoded exact frame count; orphan cleanup only matches verified dead owner")
        assert S.ffmpeg_proxy_sync_flags("  -vsync number video sync method")==["-vsync","vfr"]
        assert S.ffmpeg_proxy_sync_flags("  -fps_mode[:<stream_spec>] set framerate mode")==["-fps_mode","vfr"]
        assert S.proxy_sync_args(str(S.ROOT/"ffmpeg.exe"))[0] in ("-vsync","-fps_mode")
        print("Proxy frame synchronization option verified for old and new FFmpeg help formats")






    finally:
        S.clean_jobs()
        app.shutdown()
        app.server_close()
        thread.join(timeout=5)

if __name__=="__main__":
    main()