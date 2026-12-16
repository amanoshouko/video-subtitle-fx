"""D 风格。用 KanjiVG 或轮廓给字形分配时间与笔压，保留字体本身的笔形。"""
from functools import lru_cache
import math
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

_font_cache = {}
_KANJIVG = None
_KV_PATH = None


def _kanjivg():
    """懒加载 KanjiVG 笔顺数据。缺文件就返回空字典，自动退回轮廓方式。"""
    global _KANJIVG, _KV_PATH
    if _KANJIVG is None:
        here = os.path.dirname(os.path.abspath(__file__))
        path = os.path.join(here, "..", "assets", "kanjivg.json.gz")
        _KV_PATH = path
        try:
            import gzip
            import json
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                _KANJIVG = json.load(fh)
        except Exception:
            _KANJIVG = {}
    return _KANJIVG


def kv_strokes(ch):
    """拿到某个字的笔顺点列（已按书写顺序）。没有就返回 None。"""
    data = _kanjivg()
    v = data.get("%04x" % ord(ch))
    if not v:
        return None
    return [[(float(x), float(y)) for x, y in stroke] for stroke in v]


_outline_cache = {}


def _font(path):
    hit = _font_cache.get(path)
    if hit is None:
        from fontTools.ttLib import TTFont
        hit = TTFont(path, fontNumber=0)
        _font_cache[path] = hit
    return hit


def _qbez(p0, p1, p2, n=10):
    return [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
             (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1])
            for t in (i / n for i in range(1, n + 1))]


def _cbez(p0, p1, p2, p3, n=14):
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        out.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                    u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return out


def outlines(font_path, ch):
    """返回 [(点, 点, ...), ...]，每个元素是一圈闭合轮廓的折线。"""
    key = (font_path, ch)
    if key in _outline_cache:
        return _outline_cache[key]
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    try:
        ttf = _font(font_path)
        cmap = ttf.getBestCmap()
        gname = cmap.get(ord(ch)) if cmap else None
        if not gname:
            _outline_cache[key] = []
            return []
        gs = ttf.getGlyphSet()
        pen = DecomposingRecordingPen(gs)
        gs[gname].draw(pen)
    except Exception:
        _outline_cache[key] = []
        return []

    out, cur, start = [], None, None
    for op, args in pen.value:
        if op == "moveTo":
            cur = [args[0]]
            start = args[0]
            out.append(cur)
        elif op == "lineTo":
            if cur is not None:
                cur.append(args[0])
        elif op == "qCurveTo":
            if cur is None:
                continue
            if len(args) == 2 and args[1] is not None:
                cur.extend(_qbez(cur[-1], args[0], args[1]))
            elif len(args) == 1:
                cur.append(args[0])
            else:
                # (ctrl, None) 这种闭合曲线写法，两个分支都不匹配，
                # 不补的话轮廓会缺一段，进度图跟着歪
                cur.append(start if start is not None else cur[0])
        elif op == "curveTo":
            if cur is not None:
                cur.extend(_cbez(cur[-1], args[0], args[1], args[2]))
        elif op == "closePath":
            if cur:
                cur.append(start)
            cur = None
    res = [c for c in out if len(c) > 2]
    _outline_cache[key] = res
    return res


def _paths(curves, box, kv):
    """KanjiVG 的 y 向下，字体轮廓的 y 向上。对齐实际墨迹，排除字面留白。"""
    xy = np.array([pt for c in curves for pt in c])
    lo, hi = xy.min(0), xy.max(0)
    origin = np.array(box[:2])
    span = np.array(box[2:]) - origin - 1
    paths = []
    for c in curves:
        points = (np.array(c) - lo) / np.maximum(hi - lo, 1)
        points[:, hi == lo] = .5
        if not kv:
            points[:, 1] = 1 - points[:, 1]
        paths.append(points * span + origin)
    return paths


def _fields(paths, shape):
    """按弧长采样，像素跟随最近的笔尖。限制工作分辨率，避免大字分配巨型距离矩阵。"""
    height, width = shape
    scale = min(1., 128 / max(shape))
    samples, times, phases = [], [], []
    distance = 0
    for pts in paths:
        arc = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
        length = arc[-1]
        if not length:
            continue
        steps = np.linspace(0, length, max(3, int(length * scale) + 1))
        samples.append(np.column_stack([np.interp(steps, arc, v) for v in pts.T]))
        times.extend(distance + steps)
        phases.extend(steps / length)
        distance += length
    if not distance:
        return np.zeros(shape, np.uint8), np.ones(shape, np.float32)
    x, y = (np.vstack(samples).astype(np.float32) + .5).T * scale - .5
    w, h = round(width * scale), round(height * scale)
    # 分块计算，避免把每笔的包围矩形提前点亮。
    dx = (np.arange(w, dtype=np.float32)[:, None] - x) ** 2
    dy = (np.arange(h, dtype=np.float32)[:, None] - y) ** 2
    idx = np.vstack([(dy[j:j+8, None] + dx).argmin(2) for j in range(0, h, 8)])
    f = np.asarray(phases)[idx]
    # 落笔后按下、行笔提起、末段顿笔、最后 12% 出锋。
    pressure = np.interp(f, [0, .09, .28, .66, .86, .94, 1],
                            [.28, 1.38, 1.05, .30, 1.16, .56, 0])
    prog = np.rint(np.asarray(times)[idx] * (250 / distance)).astype(np.uint8)
    field = Image.fromarray(pressure.astype(np.float32))
    prog = Image.fromarray(prog).resize((width, height), Image.Resampling.NEAREST)
    field = field.resize((width, height), Image.Resampling.BILINEAR)
    # 只平滑压力场，笔画边缘仍由字体决定。
    soft = Image.fromarray((np.asarray(field) * 160).astype(np.uint8))
    soft = soft.filter(ImageFilter.GaussianBlur(max(.65, max(shape) * .008)))
    return np.array(prog), np.asarray(soft, np.float32) / 160


def _links(paths, gray, size):
    """只连近邻笔画，吸附到真实墨迹，避免脱离字形的浮线。"""
    ys, xs = np.nonzero(gray > 100)
    def snap(pt):
        d = (xs - pt[0]) ** 2 + (ys - pt[1]) ** 2
        i = d.argmin()
        if d[i] <= (.092 * size) ** 2:
            return np.array([xs[i], ys[i]], float)

    for prev, nxt in zip(paths, paths[1:]):
        if math.dist(prev[-1], nxt[0]) > size * .29:
            continue
        a, b = snap(prev[-1]), snap(nxt[0])
        if a is None or b is None:
            continue
        dx, dy = b - a
        if not size * .05 < math.hypot(dx, dy) < size * .255:
            continue
        control = (a + b) * .5 + np.array([dy, -dx]) * .27
        curve = [a] + _qbez(a, control, b, 20)
        gap = [gray[round(y), round(x)] < 45 for x, y in curve]
        if 5 <= sum(gap) and sum(v and not u for u, v in zip(gap, gap[1:])) == 1:
            yield curve


@lru_cache(maxsize=320)
def _base(font_path, ch, size):
    if size < 1 or ch.isspace():
        return None
    scale = 3 if size < 140 else 2
    try:
        font = ImageFont.truetype(font_path, size * scale)
        x0, y0, x1, y1 = font.getbbox(ch)
    except (OSError, ValueError):
        return None
    w, h = math.ceil((x1-x0)/scale)+48, math.ceil((y1-y0)/scale)+48
    img = Image.new("L", (w * scale, h * scale))
    ImageDraw.Draw(img).text((24*scale-x0, 24*scale-y0), ch, fill=255, font=font)
    gray = img.resize((w, h), Image.Resampling.BOX)
    box = gray.getbbox()
    if not box:
        return None
    kv = kv_strokes(ch)
    curves = kv or outlines(font_path, ch)
    paths = _paths(curves, box, bool(kv)) if curves else []
    arr = np.asarray(gray)
    links = []
    if kv and arr.max() > 100:
        links = list(_links(paths, arr, size))[:2]
    prog, pressure = _fields(paths, arr.shape)
    if kv:
        # 交叉处先写的笔画应连贯，不等下一笔经过才补齐交点。
        radius = max(1, min(4, round(size * .018)))
        prog = np.asarray(Image.fromarray(prog).filter(ImageFilter.MinFilter(2*radius+1)))
    return gray, prog, pressure, bool(kv), links


@lru_cache(maxsize=480)
def progress_map(font_path, ch, size, weight=600, bold=0, join=True):
    """返回墨迹掩码、书写进度、最终墨量和真笔顺标记。细档保留抗锯齿核心。"""
    data = _base(font_path, ch, int(size))
    if not data:
        return None
    gray, times, pressure, kv, links = data
    original = np.asarray(gray, np.float32)
    level = np.interp(weight or 600, [250, 420, 600, 800, 900], [0, 1, 2, 3, 4])
    if bold:
        level = np.clip(2 + bold, 0, 4)
    # 在相邻整数半径之间插值，负半径只收紧边缘，窄线不会被腐蚀掉。
    unit = np.clip(size / 96, .56, 3.5)
    radius = np.interp(level, range(5), [-.46, -.13, .26, .86, 1.57])
    radius = (radius + (pressure - .58) * (.45 + .14 * level)) * unit
    rng = np.random.default_rng(ord(ch) * 8191 + size)
    radius += rng.normal(0, .063 * min(1, unit), original.shape).astype(np.float32)
    floor = .9 if size <= 48 else .70
    ink = original * np.maximum(floor, 1 + np.minimum(radius, 0) * .54)
    # 抗锯齿边缘收窄，同时保护亚像素细线的中心。
    peak = gray.filter(ImageFilter.MaxFilter(3))
    ink *= 1 - np.clip(-radius, 0, 1) * (np.asarray(peak, np.float32) - original) / 420
    # 保护最薄处的连通性，包括 40px 下覆盖率不足半个像素的细线。
    ink = np.maximum(ink, np.minimum(original, 76 if size <= 48 else 56))
    prev = original
    for k in range(math.ceil(radius.max())):
        wider = np.asarray(peak, np.float32)
        ink += (wider - prev) * np.clip(radius - k, 0, 1)
        prev = wider
        if k + 1 < radius.max():
            peak = peak.filter(ImageFilter.MaxFilter(3))
    prog = times.copy()
    if join and links:
        for curve in links:
            mask = Image.new("L", (gray.width*4, gray.height*4))
            width = max(2, round((2.5 + .6 * level) * unit))
            ImageDraw.Draw(mask).line([(4*x+2, 4*y+2) for x,y in curve], 160, width=width, joint="curve")
            line = np.asarray(mask.resize(gray.size, Image.Resampling.BOX))
            y, x = np.nonzero(line > ink)
            a, b = curve[0], curve[-1]
            t0, t1 = (times[round(v), round(u)] for u,v in (a,b))
            f = np.hypot(x-a[0], y-a[1]) / math.dist(a, b)
            prog[y,x] = np.interp(f, [0, 1], [t0, max(t0,t1)])
            ink = np.maximum(ink, line)
    halo = Image.fromarray(ink.astype(np.uint8)).filter(ImageFilter.GaussianBlur(.78))
    ink = np.maximum(ink, np.asarray(halo) * .13).astype(np.uint8)
    prog[ink == 0] = 255
    return ink > 0, prog, ink, kv


@lru_cache(maxsize=96)
def dry_ink(font_path,ch,size,weight,bold,join):
    """用完整字形算笔画切向，顺着笔锋拉细纹。每帧只改变揭示区域。"""
    gray=progress_map(font_path,ch,size,weight,bold,join)[2]
    if size<52 or min(gray.shape)<3:
        return gray
    pressure=_base(font_path,ch,size)[2]
    # 邻域梯度的二阶矩决定局部方向，交叉处和无方向的墨块减弱纹理。
    gy,gx=np.gradient(gray.astype(np.float32)/255.)
    def blur(a):
        buf=Image.fromarray(np.clip(a*450+128,0,255).astype(np.uint8))
        return np.asarray(buf.filter(ImageFilter.GaussianBlur(max(1.2,size*.019))),np.float32)-128.
    u,v=blur(gx*gx-gy*gy),blur(2*gx*gy)
    direction=.5*np.arctan2(v,u)
    dy,dx=np.cos(direction),-np.sin(direction)
    rng=np.random.default_rng(ord(ch)*8191+size)
    h,w=gray.shape
    y,x=np.indices(gray.shape,dtype=np.float32)
    noise=rng.standard_normal(gray.shape,dtype=np.float32)
    fibers=np.zeros_like(noise)
    for t in range(-4,5):
        iy=np.clip(np.rint(y+t*dy).astype(int),0,h-1)
        ix=np.clip(np.rint(x+t*dx).astype(int),0,w-1)
        fibers+=noise[iy,ix]
    strength=np.clip(np.hypot(u,v)/22,0.,1.)*np.clip(1.35-pressure*.75,.22,1.)
    grain=.04*rng.random(gray.shape,dtype=np.float32)
    lift=np.clip(fibers/3-.35,0.,1.8)*strength*.24+grain
    return np.maximum(gray*(1.-lift),np.minimum(gray,85)).astype(np.uint8)


def glyph_layer(font_path, ch, size, p=1.0, weight=600, bold=0, join=True, dry=False):
    data = progress_map(font_path, ch, size, weight, bold, join)
    if data is None:
        return None
    prog, gray = data[1:3]
    if dry:
        gray=dry_ink(font_path,ch,size,weight,bold,join)
    if p >= 1:
        return Image.fromarray(gray)
    alpha = np.clip(p * 254 - prog.astype(np.float32), 0, 4) * .25
    return Image.fromarray((gray * alpha).astype(np.uint8))


def has_outline(font_path, ch):
    return bool(outlines(font_path, ch))


@lru_cache(maxsize=512)
def pen_ends(font_path, ch, size):
    """在最初和最后写到的真墨迹上找笔端，返回相对图层中心的坐标和运笔方向。"""
    kv = kv_strokes(ch)
    if not kv:
        return None
    data = _base(font_path, ch, size)
    if not data:
        return None
    gray, times = data[:2]
    paths = _paths(kv, gray.getbbox(), True)
    y, x = np.nonzero(np.asarray(gray) >= 94)
    if not len(x):
        return None
    t = times[y,x].astype(float)
    ends = []
    for last in (False, True):
        pts = paths[-1][::-1] if last else paths[0]
        # 取约一成字宽的弦，避免中心线末端量化产生的方向跳动。
        d = np.linalg.norm(pts-pts[0], axis=1)
        j = np.argmin(abs(d-size*.10))
        if d[j] < 1:
            return None
        tangent = (pts[j]-pts[0]) / d[j] * (-1 if last else 1)
        dist = np.hypot(x-pts[0,0], y-pts[0,1])
        delta = t.max()-t if last else t-t.min()
        i = np.argmin(dist + delta*size*.006)
        if dist[i] > size*.21 or delta[i] > 30:
            ends.append(None)
        else:
            ends.append(((x[i]+.5-gray.width/2, y[i]+.5-gray.height/2), tuple(tangent)))
    return tuple(ends)


@lru_cache(maxsize=384)
def hairline(curve, em, weight, progress=1.):
    """牵丝两端着纸，中间提锋。按弧长截取，短线低分辨率也有亚像素覆盖。"""
    a, c1, c2, b = curve
    pts = np.array([a] + _cbez(a,c1,c2,b,48))
    arc = np.r_[0., np.cumsum(np.linalg.norm(np.diff(pts,axis=0),axis=1))]
    reach = arc[-1]/em
    arc /= arc[-1]
    x0,y0 = np.floor(pts.min(0)-4).astype(int)
    w,h = np.ceil(pts.max(0)+5-[x0,y0]).astype(int)
    scale = 6
    img = Image.new("L", (w*scale,h*scale))
    draw = ImageDraw.Draw(img)
    width = max(.72, min(3.6, em/96 * np.interp(weight or 600,[250,600,900],[.84,1.22,1.92])))
    # 给已写过的线段固定几何，防止推进笔尖时整条线抖动。
    samples = max(8, int(reach*em*scale*1.2))
    f = np.arange(int(samples*progress)+1)/samples
    xx = (np.interp(f,arc,pts[:,0])-x0)*scale
    yy = (np.interp(f,arc,pts[:,1])-y0)*scale
    lift = np.clip((reach-.28)/.42,0.,1.)
    widths = np.interp(f,[0,.13,.41,.74,1],[1.62,1.02,.64-.16*lift,.7,1.13])
    opacity = np.interp(f,[0,.14,.46,.78,1],[220,172,126-68*lift,133,196])
    for x,y,r,o in zip(xx,yy,widths*width*scale/2,opacity):
        draw.ellipse((x-r,y-r,x+r,y+r),fill=int(o))
    return int(x0),int(y0),img.resize((w,h),Image.Resampling.BOX)
