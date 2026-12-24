"""字幕排版、逐字动效及整句墨散。所有位置和随机序列均由本句内容决定。"""
from functools import lru_cache
import math
import zlib

import numpy as np
from PIL import Image, ImageDraw


def highlight(text, word):
    """返回需要强调的字符索引，不能跨显式换行匹配。"""
    word = word.strip()
    if not word:
        return frozenset()
    active = set()
    base = 0
    for line in text.split("\n"):
        start = line.find(word)
        while start >= 0:
            active.update(range(base+start, base+start+len(word)))
            start = line.find(word, start+len(word))
        base += len(line)
    return frozenset(active)


def layout(chars, text, advances, size, params, ctx):
    """固定字面后一次性缩放和钳制整块。斜排旋转基线，自由排版错开各行。"""
    mode = params.get("layout","横排")
    limits = max(1,ctx.w-2*ctx.margin-56), max(1,ctx.h-2*ctx.margin-56)
    width = min(limits[0],ctx.w*params.get("max_width",.84))
    radians = math.radians(params.get("angle",-12)) if mode=="斜排" else 0.
    sine, cosine = math.sin(radians), math.cos(radians)
    free = mode=="自由"
    typing = mode=="横排" and params.get("motion")=="打字"
    lines = []
    start = 0
    for line in text.split("\n"):
        end = start+len(line)
        n = 2 if free and len(line)>=4 and "\n" not in text else 1
        if typing:
            # 保持舞台上的整行，缩小预览或改用 720p 时避免把两行拆成四行。
            n = max(1,math.ceil(len(line)/18))
        elif mode=="横排" and sum(advances[start:end])>width*1.32:
            n = min(4,len(line),math.ceil(sum(advances[start:end])/width))
        for j in range(n):
            lines.append(range(start+round(j*len(line)/n),start+round((j+1)*len(line)/n)))
        start = end
    line_height = max(c["size"] for c in chars)*params.get("leading",1.23)
    # 主歌以最长行的左边缘为共同起点，留出末尾光标的空间。
    inset = size*.14 if typing else 0.
    cells = []
    for line_no,indices in enumerate(lines):
        x = 0. if typing else -.5*sum(advances[i] for i in indices)
        y = (line_no-(len(lines)-1)/2)*line_height
        if free and len(lines)>1:
            x += ((line_no%2)-.5)*size*1.6
        for i in indices:
            cx = x+advances[i]/2
            cy = y
            if free:
                cy += math.sin(i*1.75)*size*.09
            cells.append((cx*cosine-cy*sine, cy*cosine+cx*sine))
            x += advances[i]
    x0 = min(x-advances[i]/2 for i,(x,y) in enumerate(cells))
    x1 = max(x+advances[i]/2 for i,(x,y) in enumerate(cells))+inset
    y0 = min(y-.7*chars[i]["size"] for i,(x,y) in enumerate(cells))
    y1 = max(y+.7*chars[i]["size"] for i,(x,y) in enumerate(cells))
    ratio = min(1.,width/max(1,x1-x0),limits[1]/max(1,y1-y0))
    def origin(value,limit,low,high):
        edge = min(limit/2,ctx.margin+28+(high-low)*ratio/2)
        return min(limit-edge,max(edge,limit*value))-(low+high)*ratio/2
    left = origin(params.get("x",.5),ctx.w,x0,x1)
    top = origin(params.get("y",.75),ctx.h,y0,y1)
    return ratio, [(left+x*ratio,top+y*ratio) for x,y in cells]


def motion(name,elapsed,seconds,i,count,px,vertical):
    """返回逐字的透明度、偏移和缩放；结束时严格回到最终字面。"""
    if seconds<=0 or name in ("静态","光尘"):
        return 1.,0.,0.,1.
    progress = elapsed/seconds
    if name in ("逐字","弹入") and count>1:
        window = min(.58,max(.13,1.7/count))
        progress = (progress-i*(1-window)/(count-1))/window
    if progress>=1:
        return 1.,0.,0.,1.
    if progress<=0:
        return 0.,0.,0.,1.
    eased = 1-(1-progress)**3
    offset = (1-eased)*px*{"滑入":.69,"逐字":.12,"弹入":.26}.get(name,0.)
    scale = 1.
    if name=="弹入":
        q = progress-1
        scale = 1+.52*(3.5*q**3+2.5*q**2)
    return eased, -offset if vertical else 0., 0. if vertical else offset, scale


@lru_cache(maxsize=48)
def grain(shape,seed):
    rng = np.random.default_rng(seed)
    return rng.integers(184,256,size=shape,dtype=np.uint8)


def grain_layer(layer,text,origin=(0,0)):
    box = layer.getbbox()
    if box:
        x,y,r,b = box
        alpha = np.asarray(layer.getchannel("A").crop(box),np.uint16)
        # 固定在画布坐标上，逐笔显露时已写的部分不跳动。
        noise = grain((257,257),zlib.crc32(text.encode()))
        field = noise[(np.arange(y,b)[:,None]+origin[1])%257,(np.arange(x,r)+origin[0])%257]
        tile = layer.crop(box)
        tile.putalpha(Image.fromarray((alpha*field//255).astype(np.uint8)))
        layer.paste(tile,(x,y))


@lru_cache(maxsize=32)
def _particles(seed,count):
    return np.random.default_rng(seed).random((6,count))


def dust(layer, text, p, size, margin, leaving=False, origin=(0,0), frame_size=None):
    """沿相同轨迹聚拢或消散，p 为实体字的完成度。仅处理本句。"""
    bounds = layer.getbbox()
    if not bounds or p>=1:
        return
    if p<=0:
        layer.paste((0,0,0,0),bounds)
        return
    x0,y0,r,b = bounds
    ink = layer.crop(bounds)
    pixels = np.asarray(ink)
    ys,xs = np.nonzero(pixels[:,:,3]>6)
    if len(xs)==0:
        return
    seed = zlib.crc32(text.encode("utf8"))
    count = min(1200, max(100,len(text)*64), len(xs))
    choose,angle,reach,rate,drift,radius = _particles(seed,count)
    index = (choose*len(xs)).astype(int)
    x,y = xs[index],ys[index]
    rgba = pixels[y,x]
    separation = np.clip((1.-p)*(1.2+rate*.6)-.12,0.,1.)
    if leaving:
        dx = (.35+reach)*separation*size*1.5
        dy = (-1.1+angle*1.35)*separation*size
    else:
        dx = np.cos(angle*math.tau)*(.5+reach)*size*2.1*separation
        dy = np.sin(angle*math.tau)*(.6+reach)*size*separation
    dx += np.sin((drift+separation)*math.tau)*separation*size*.25
    fade = np.clip((p-.25)/.68,0.,1.)
    fade = fade*fade*(3.-2.*fade)
    if leaving:
        # 从左到右散去，保留墨迹原有的透明边缘。
        ramp = np.clip((p*1.55-1+np.linspace(0,.55,ink.width))/.55,0.,1.)
        ink.putalpha(Image.fromarray((pixels[:,:,3]*ramp).astype(np.uint8)))
    else:
        ink.putalpha(ink.getchannel("A").point(lambda a:a*fade))
    layer.paste(ink,(x0,y0))
    pen = ImageDraw.Draw(layer)
    strength = math.sin(math.pi*p)**1.3
    ox,oy = origin
    width,height = frame_size or layer.size
    for k in range(count):
        cx,cy = ox+x0+x[k]+dx[k],oy+y0+y[k]+dy[k]
        rad = max(.45,size*(.006+.014*radius[k]))
        if not (margin+rad<cx<width-margin-rad and margin+rad<cy<height-margin-rad):
            continue
        a = int(rgba[k,3]*strength*(.45+.55*rate[k]))
        if a<2 or layer.getpixel((int(cx)-ox,int(cy)-oy))[3]>=a:
            continue
        color = tuple(int(c) for c in rgba[k,:3])+(a,)
        # Pillow truncates ellipse coordinates. Do that in frame coordinates
        # before subtracting the ROI offset, preserving the original raster.
        pen.ellipse((int(cx-rad)-ox,int(cy-rad)-oy,int(cx+rad)-ox,int(cy+rad)-oy),fill=color)
