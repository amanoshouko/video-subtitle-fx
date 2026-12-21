"""月光 Live 的独立手写字库。以 96 px 为单位，正 y 方向朝下。"""
from functools import lru_cache
import math
from pathlib import Path
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import composition
import stroke


# 补绘常用字。每笔一组控制点，坐标系与 KanjiVG 相同，允许出格。
EXTRA = {
    "音": [
        [(51, 3), (54, 13)], [(22, 29), (43, 24), (81, 19)],
        [(34, 30), (38, 42)], [(71, 20), (57, 43)],
        [(-15, 61), (22, 50), (67, 42), (107, 40)],
        [(36, 56), (34, 99)], [(35, 59), (64, 52), (75, 52), (72, 90)],
        [(36, 76), (52, 70), (69, 67)], [(35, 97), (71, 89)]],
    "楽": [
        [(56, 0), (43, 17)], [(39, 17), (38, 51)],
        [(38, 21), (61, 12), (68, 13), (64, 42), (40, 51)],
        [(40, 34), (60, 28)], [(12, 21), (22, 30)], [(7, 55), (26, 39)],
        [(96, 12), (75, 31)], [(78, 35), (97, 46)],
        [(-6, 77), (27, 68), (70, 59), (101, 58)],
        [(55, 50), (51, 97), (52, 123)], [(49, 65), (17, 101), (-14, 127)],
        [(61, 65), (77, 79), (95, 87), (130, 90)]],
    "辞": [
        [(44, 7), (33, 16), (10, 29)], [(-3, 51), (17, 43), (46, 34)],
        [(29, 18), (25, 62)], [(15, 64), (16, 91)],
        [(14, 67), (41, 56), (38, 79)], [(16, 88), (39, 79)],
        [(76, 2), (80, 13)], [(52, 31), (66, 25), (101, 17)],
        [(61, 32), (67, 42)], [(92, 23), (83, 45)],
        [(48, 54), (66, 49), (112, 42)], [(50, 77), (79, 68), (99, 66)],
        [(78, 46), (75, 80), (74, 121), (77, 136)]],
    "あ": [
        [(13, 39), (56, 29), (75, 24)], [(51, 4), (43, 30), (40, 63), (46, 82)],
        [(70, 37), (53, 62), (27, 83), (15, 89), (12, 85), (16, 75),
         (29, 61), (49, 49), (71, 46), (85, 50), (91, 59), (87, 74), (72, 91)]],
    "て": [[(-16, 43), (26, 31), (68, 23), (90, 22), (71, 26), (54, 39),
           (40, 59), (38, 77), (49, 87), (73, 91)]],
    "っ": [[(22, 56), (44, 46), (64, 42), (74, 46), (73, 56), (62, 68), (39, 84)]],
    "と": [[(26, -20), (25, 9), (30, 42), (41, 60)],
           [(68, 37), (55, 43), (38, 62), (32, 78), (38, 85), (54, 86), (81, 76)]],
    "考": [
        [(14, 27), (51, 21), (63, 20)], [(43, -2), (43, 39)],
        [(-8, 56), (28, 46), (66, 39), (104, 38)],
        [(82, 7), (72, 21), (43, 49), (4, 80), (-9, 87)],
        [(47, 59), (73, 52), (86, 52)],
        [(46, 58), (36, 75), (72, 68), (70, 79), (57, 101), (49, 104), (42, 99)]],
    "青": [
        [(22, 19), (55, 15), (83, 14)], [(29, 34), (77, 27)],
        [(53, -5), (51, 47)], [(-8, 58), (36, 48), (92, 43), (112, 44)],
        [(34, 54), (29, 114)], [(32, 62), (57, 55), (76, 54), (74, 91), (69, 107), (60, 98)],
        [(35, 75), (69, 67)], [(33, 89), (70, 81)]],
    "空": [
        [(50, 0), (55, 12)], [(15, 21), (12, 41)],
        [(13, 29), (39, 23), (97, 16), (84, 33)],
        [(40, 33), (29, 47), (4, 62)], [(63, 31), (63, 46), (71, 50), (88, 49), (99, 40)],
        [(26, 68), (50, 61), (84, 59)], [(57, 61), (48, 90)],
        [(-16, 107), (27, 94), (60, 88), (98, 86), (110, 89)]],
    "風": [
        [(26, 14), (23, 52), (15, 82), (-14, 127)],
        [(24, 19), (55, 10), (86, 7), (82, 50), (86, 78), (97, 99), (107, 101), (111, 84)],
        [(69, 24), (56, 30), (34, 36)], [(34, 46), (35, 66)],
        [(34, 48), (68, 41), (66, 58)], [(35, 65), (68, 59)],
        [(54, 33), (51, 80)], [(24, 91), (70, 75)], [(62, 68), (73, 88)]],
}


@lru_cache(maxsize=1)
def _atlas():
    # 每字两张灰度图，分别记录覆盖率和笔尖到达时间。字面重叠时仍能独立取字。
    path = Path(__file__).resolve().parents[1] / "assets" / "moonlight.npz"
    sequences = {}
    glyphs = {}
    with np.load(path, allow_pickle=False) as data:
        for i, (row, code, center, left, top) in enumerate(data["metrics"].tolist()):
            glyphs[i] = (data[str(i)], left, top)
            sequences.setdefault(row, []).append((chr(code), i, center))
    return glyphs, list(sequences.values())


@lru_cache(maxsize=2048)
def has_glyph(ch):
    return (any(char == ch for row in _atlas()[1] for char, _, _ in row)
            or ch in EXTRA or bool(stroke.kv_strokes(ch)))


def _match(line):
    """优先保留最长相邻笔迹的异体字和原有进位。空格已有实际留白时只算一次。"""
    _, sequences = _atlas()
    compact = "".join(line.split())
    cursor = 0
    matches = []
    while cursor < len(compact):
        best = []
        for row in sequences:
            for start, (ch, _, _) in enumerate(row):
                if ch != compact[cursor]:
                    continue
                run = []
                for item, wanted in zip(row[start:], compact[cursor:]):
                    if item[0] != wanted:
                        break
                    run.append(item)
                if len(run) > len(best):
                    best = run
        if best:
            for j, (_, index, center) in enumerate(best):
                advance = center-best[j-1][2] if j else None
                matches.append((index, advance))
            cursor += len(best)
        else:
            matches.append((compact[cursor], None))
            cursor += 1
    it = iter(matches)
    return [next(it) if not ch.isspace() else (None, None) for ch in line]


def _pen_paths(ch, paths):
    """让未采样的字也采用偏右上行的横画、轻细的长撇和圆钝起笔。"""
    rng = random.Random(ch)
    kana = "ぁ" <= ch <= "ヺ"
    sx = rng.uniform(.83, .98) if kana else rng.uniform(.9, 1.07)
    sy = rng.uniform(.65, .82) if kana else rng.uniform(.91, 1.08)
    if ch in EXTRA:
        sx = sy = 1.
    slant = rng.uniform(.06, .19)
    paths = [np.array(p, float) for p in paths]
    if ch not in EXTRA and not kana and paths:
        # 只延伸笔尖已到达字底的收笔，长撇由左下方出锋。
        sweep = max(paths, key=lambda p: p[0,0]-p[-1,0] + p[-1,1])
        dx, dy = sweep[-1]-sweep[0]
        if sweep[-1,1] > 78 and dx < -16 and dy > 21:
            sweep[-1] += [-rng.uniform(22, 47), rng.uniform(32, 65)]
    for path in paths:
        x, y = (path-54).T
        points = np.column_stack((x*sx-y*slant, y*sy-x*.115))
        if ch not in EXTRA:
            points[:,0] += 1.6*np.sin(y*.076+x*.021)
            points[:,1] += 1.4*np.cos(x*.064-y*.029)
        points += [rng.uniform(-2, 2), rng.uniform(-1, 2) + (8 if kana else 0)]
        # 保留折角，在稀疏控制点间做两轮切角细分。
        for _ in range(2):
            delta = np.diff(points, axis=0)
            pairs = np.stack((points[:-1]+.17*delta, points[1:]-.17*delta), axis=1)
            points = np.vstack((points[0], pairs.reshape(-1,2), points[-1]))
        yield points


@lru_cache(maxsize=384)
def _glyph(key, font):
    if isinstance(key, int):
        return _atlas()[0][key]
    paths = EXTRA.get(key) or stroke.kv_strokes(key)
    paths = [path for path in paths or () if len(path)>1]
    if not paths:
        fallback = stroke.progress_map(font, key, 96, 420, 0, False)
        if fallback is None:
            return None
        _, times, gray, _ = fallback
        return (gray, times), -gray.shape[1]//2, -gray.shape[0]//2
    strokes = list(_pen_paths(key, paths))
    points = np.vstack(strokes)
    origin = np.floor(points.min(0)).astype(int)-10
    size = np.ceil(points.max(0)).astype(int)-origin+10
    scale = 3
    mask = Image.new("L", tuple(size*scale))
    clock = Image.new("L", tuple(size), 255)
    pen, timer = ImageDraw.Draw(mask), ImageDraw.Draw(clock)
    samples = []
    elapsed = 0.
    for path in strokes:
        distances = np.linalg.norm(np.diff(path,axis=0),axis=1)
        arc = np.r_[0., distances.cumsum()]
        length = arc[-1]
        if length < .1:
            continue
        steps = np.linspace(0, length, math.ceil(length*1.45)+1)
        x,y = [np.interp(steps, arc, component) for component in (path-origin).T]
        pressure = np.interp(steps/length,[0,.09,.33,.8,1],[6.2,5.2,3.8,3.,4.5])
        if length>70:
            pressure *= np.linspace(1,.58,len(steps))
        for px,py,w,travel in zip(x,y,pressure,steps):
            r = w*scale/2
            pen.ellipse((px*scale-r,py*scale-r,px*scale+r,py*scale+r),fill=255)
            samples.append((px,py,elapsed+travel))
        elapsed += length+10
    # 交点归先到达的笔，避免已写出的横画在写竖画前留出缺口。
    for x,y,t in reversed(samples):
        timer.ellipse((x-6,y-6,x+6,y+6),fill=round(249*t/elapsed))
    mask = mask.resize(tuple(size),Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(1.08))
    return (np.asarray(mask), np.asarray(clock)), *origin.tolist()


@lru_cache(maxsize=384)
def _metrics(key, font):
    glyph = _glyph(key, font)
    if glyph is None:
        return -32,32
    (gray,_),left,top = glyph
    # 用主体部分的墨量计算字距，撇捺可以伸入相邻字的留白。
    ink = gray[max(0,-45-top):max(1,51-top)].sum(axis=0).cumsum()
    if not len(ink) or not ink[-1]:
        return -32,32
    a,b = np.searchsorted(ink, ink[-1]*np.array([.018,.982]))
    return int(a+left), int(b+left)


@lru_cache(maxsize=96)
def _layout(text, font, gap, leading, vertical, mode, angle, join, variation):
    lines = text.splitlines()
    if mode=="自由" and len(lines)==1 and len(text)>4 and not vertical:
        lines = [text[:len(text)//2], text[len(text)//2:]]
    slope = math.radians(angle if mode=="斜排" and not vertical else 0)
    result = []
    index = 0
    rng = random.Random(text)
    for row, line in enumerate(lines):
        items = []
        x = 0
        space = 0
        end = None
        for i,(key,advance) in enumerate(_match(line)):
            index += 1
            if key is None:
                space += 55
                continue
            left,right = _metrics(key,font)
            if end is not None:
                if vertical:
                    x += 159+space
                elif join and advance and (space==0 or advance>150):
                    x += advance
                else:
                    x += end-left+space+rng.uniform(14,24)
                x += gap*96
            amplitude = round(variation-1, 5) if isinstance(key,int) and not vertical else variation
            y = amplitude*(5*math.sin(i*.9)+rng.uniform(-3,3))
            items.append((index-1,key,x,y))
            space = 0
            end = right
        for idx,key,u,v in items:
            u -= x/2
            v += row*leading*174
            if vertical:
                cx,cy = -v,u
            else:
                if mode=="自由":
                    u += (row%2-.5)*125
                cx,cy = u*math.cos(slope),v+u*math.sin(slope)
            glyph = _glyph(key,font)
            if glyph:
                (_, _),left,top = glyph
                result.append((idx,key,cx+left,cy+top))
    return result


@lru_cache(maxsize=320)
def _tile(key,font,weight,shear,dry):
    (alpha,times),left,top = _glyph(key,font)
    mask = Image.fromarray(alpha)
    clock = Image.fromarray(times)
    if weight<420:
        mask = Image.blend(mask,mask.filter(ImageFilter.MinFilter(3)),.45)
    elif weight>420:
        radius = 5 if weight>800 else 3
        mask = Image.blend(mask,mask.filter(ImageFilter.MaxFilter(radius)),
                           {600:.48,800:.95,900:.83}.get(weight,.48))
        clock = clock.filter(ImageFilter.MinFilter(radius))
    if dry:
        rng = np.random.default_rng(321)
        mask = Image.fromarray((np.asarray(mask)*rng.uniform(.58,1,mask.size[::-1])).astype(np.uint8))
    pad = math.ceil(max(abs(top),abs(mask.height+top))*abs(shear))
    if pad:
        shape = mask.width+2*pad,mask.height
        affine = (1,shear,top*shear-pad,0,1,0)
        mask = mask.transform(shape,Image.Transform.AFFINE,affine,Image.Resampling.BICUBIC)
        clock = clock.transform(shape,Image.Transform.AFFINE,affine,fillcolor=255)
    return mask,np.asarray(clock),pad


def _layer(mask, clock, size, progress, color, opacity, glow):
    if progress<1:
        alpha = np.asarray(mask)*np.clip((progress*255-clock.astype(np.float32))/5,0,1)
        mask = Image.fromarray(alpha.astype(np.uint8))
    if glow:
        light = mask.filter(ImageFilter.GaussianBlur(3.2))
        mask = Image.blend(mask,light,.22)
    if mask.size!=size:
        mask = mask.resize(size, Image.Resampling.LANCZOS)
    if opacity<1:
        mask = mask.point(lambda v: v*opacity)
    layer = Image.new("RGBA",size,color)
    layer.putalpha(mask)
    return layer


def draw(canvas, elapsed, duration, text, p, ctx, schedule, ink):
    size = p.get("size",96)
    if "_source_geometry" in p:
        source_w,_,original = p["_source_geometry"]
        size = original*ctx.w/source_w
    font = p.get("font") or ctx.font_path
    vertical = p.get("vertical",False)
    variation = (p.get("scale_range",(.91,1.09))[1]-1)/.09
    items = _layout(text,font,p.get("gap",0),p.get("leading",1.23),vertical,
                    p.get("layout","横排"),p.get("angle",0),p.get("cross_join",True),variation)
    if not items:
        return
    tiles = []
    for i,key,x,y in items:
        identity = key,font,p.get("weight",420),p.get("shear",0),p.get("dry",False)
        mask,clock,pad = _tile(*identity)
        tiles.append((i,identity,mask,clock,x-pad,y))
    x0 = min(x for *_,x,y in tiles)
    y0 = min(y for *_,x,y in tiles)
    width = max(x+m.width for _,_,m,_,x,y in tiles)-x0
    height = max(y+m.height for _,_,m,_,x,y in tiles)-y0
    scale = min(size/96,(ctx.w-2*ctx.margin)/width,(ctx.h-2*ctx.margin)/height)
    def origin(center, limit, length):
        return max(ctx.margin,min(center*limit-length*scale/2,limit-ctx.margin-length*scale))
    # 只在整行的原点取整，避免半像素居中导致相邻字向相反方向舍入。
    left = round(origin(p.get("x",.5),ctx.w,width))
    top = round(origin(p.get("y",.83),ctx.h,height))
    marked = composition.highlight(text,p.get("keyword",""))
    count = len(text.replace("\n",""))
    entry = min(p.get("enter_dur") or count*p.get("write_dur",.38),duration*.8)
    motion = p.get("motion") or ("书写" if p.get("write_on",True) else "逐字")
    windows = schedule(text,(),0,entry) if motion=="书写" and p.get("natural",True) else None
    if not hasattr(ctx,"_moon_layers"):
        ctx._moon_layers = {}
    for i,identity,mask,clock,x,y in tiles:
        opacity = p.get("opacity",1.)
        progress = factor = 1.
        dx = dy = 0.
        if motion=="书写":
            start,span,_ = windows[i] if windows else (entry*i/count,entry/count,0)
            progress = min(1.,(elapsed-start)/max(.0001,span))
            if progress<=0:
                continue
        else:
            a,dx,dy,factor = composition.motion(motion,elapsed,entry,i,count,size,vertical)
            opacity *= a
        if opacity<=0:
            continue
        rgb = tuple(p.get("accent",(255,188,115))) if i in marked else ink[:3]
        w,h = max(1,round(mask.width*scale*factor)),max(1,round(mask.height*scale*factor))
        glow = p.get("glow",False)
        cache_key = identity,w,h,rgb,opacity,glow
        layer = ctx._moon_layers.get(cache_key) if progress==1 else None
        if layer is None:
            layer = _layer(mask,clock,(w,h),progress,rgb,opacity,glow)
            if progress==1 and factor==1 and opacity==p.get("opacity",1.):
                ctx._cache_put(ctx._moon_layers,cache_key,layer,192)
        px = left+(x-x0+mask.width/2)*scale+dx-w/2
        py = top+(y-y0+mask.height/2)*scale+dy-h/2
        canvas.alpha_composite(layer,(round(px),round(py)))
