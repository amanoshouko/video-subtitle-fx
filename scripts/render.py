# -*- coding: utf-8 -*-
"""
Lyric subtitle FX renderer — outputs an RGBA PNG sequence for ffmpeg.

Design notes (read before editing):
- Everything is drawn on a fully transparent canvas. The deliverable is a
  standalone alpha layer, never a baked-in version of the user's footage.
- Text position is clamped into a safe area, so nothing ever bleeds off frame.
  Long lines auto-shrink and wrap, because real lyrics are not three characters.
- Style implementations share the same timeline contract:
  style_fn(canvas, t, t0, dur, text, params) where t0 <= t < t0 + dur.

Usage:
  python render.py --config subs.json [--out DIR] [--start S] [--end E]
"""
import argparse
import json
import math
import os
import random
import unicodedata
from functools import lru_cache
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stroke
import composition
import moonlight

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ---------------------------------------------------------------- font lookup
FONT_CANDIDATES = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)),
                 "..", "assets", "fonts", "NotoSerifSC-VF.ttf"),  # 随包带的最优先
    "C:/Windows/Fonts/NotoSerifSC-VF.ttf",   # 思源宋体可变字重，效果最好
    "C:/Windows/Fonts/NotoSerifSC-Bold.otf",
    "C:/Windows/Fonts/simsun.ttc",           # 宋体，兜底
    "C:/Windows/Fonts/msyh.ttc",             # 黑体
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
]


def resolve_font(explicit=None):
    if explicit:
        return explicit
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            return p
    raise SystemExit("找不到可用字体，请用 --font 指定一个支持中文的 TTF/OTF/TTC")


# -------------------------------------------------------------------- helpers
class Ctx:
    """Frame geometry + shared helpers, so styles stay short."""

    def __init__(self, w, h, fps, font_path, margin_ratio=0.055):
        self.w, self.h, self.fps = w, h, fps
        self.font_path = font_path
        self.margin = int(min(w, h) * margin_ratio)
        self._fonts = {}
        # A sentence is laid out repeatedly while its animation is rendered.
        # Keep these short-lived caches on the render context so they never
        # retain data between projects or font changes.
        self._layout_cache = {}
        self._text_layer_cache = {}
        self._static_layers = {}
        self._static_layer_bytes = 0
        self._static_layer_limit = 64 * 1024 * 1024

    @staticmethod
    def _cache_put(cache, key, value, limit):
        cache[key] = value
        if len(cache) > limit:
            cache.pop(next(iter(cache)))
        return value

    def font(self, size, weight=None, path=None):
        """带缓存的字体对象。

        Pillow 12 起 ImageFont.truetype 自己不再缓存，每次调用都要重新读一遍
        字体文件（实测 1.37 ms）。手写风格一帧要取三四十次字体，
        光这一项就吃掉四五十毫秒，所以这里自己缓存一份。
        """
        key = (path or self.font_path, int(size), weight)
        hit = self._fonts.get(key)
        if hit is not None:
            return hit
        f = ImageFont.truetype(key[0], max(1,key[1]))
        if weight is not None:
            try:
                f.set_variation_by_axes([weight])
            except (OSError, ValueError, AttributeError):
                f.static_weight = weight
        if len(self._fonts) > 256:
            self._fonts.clear()
        self._fonts[key] = f
        return f

    def clamp_pos(self, x, y, layer):
        """把图层左上角限制在安全区内，保证任何字号都不会画到画面外。"""
        x = max(self.margin, min(x, self.w - self.margin - layer.width))
        y = max(self.margin, min(y, self.h - self.margin - layer.height))
        return int(x), int(y)

    def paste(self, canvas, layer, cx, cy):
        x, y = self.clamp_pos(cx - layer.width / 2, cy - layer.height / 2, layer)
        canvas.alpha_composite(layer, (x, y))

    def fade(self, layer, alpha):
        if alpha >= 255:
            return layer
        out = layer.copy()
        out.putalpha(out.getchannel("A").point(lambda v: v * alpha // 255))
        return out

    # -- text layout -------------------------------------------------------
    def layout(self, text, size, weight, max_width_ratio=0.72, line_gap=1.06):
        """按最大宽度自动挑选字号并换行，返回 (font, lines, line_height)。

        字号递减按比例来。原来是每次减 4，用户把字号填成 9999 时要迭代两千多次，
        实测光这一项就要 2.8 秒；改成每次乘 0.92，同样的搜索只要二十几次。
        """
        key = (text, int(size), weight, float(max_width_ratio), float(line_gap))
        hit = self._layout_cache.get(key)
        if hit is not None:
            return hit

        max_w = self.w * max_width_ratio
        chosen = None
        s = max(1, int(size))
        minimum = min(s, 20)
        while s >= minimum:
            f = self.font(s, weight)
            lines = self._wrap(text, f, max_w)
            if all(self._line_w(f, ln) <= max_w for ln in lines):
                chosen = (f, lines, s)
                break
            nxt = int(s * 0.92)
            s = nxt if nxt < s - 2 else s - 3      # 保证一定往下走，不会死循环
        if chosen is None:
            f = self.font(minimum, weight)
            chosen = (f, self._wrap(text, f, max_w), minimum)
        f, lines, s = chosen
        lines = self._balance(lines)
        return self._cache_put(
            self._layout_cache, key, (f, lines, int(s * line_gap)), 256
        )

    BREAK_AFTER = "はがをにでともへの、。！？!? 　"

    def _balance(self, lines):
        """贪心折行常在末行留一个孤字，看起来像排版事故。行数定了就把字数均分；
        再把断点吸附到最近的助词/标点后面，避免把「音楽」这种词切成两半。"""
        if len(lines) < 2:
            return lines
        flat = "".join(lines)
        n = len(flat)
        cuts, prev = [], 0
        for k in range(1, len(lines)):
            target = round(n * k / len(lines))
            best, best_d = target, 99
            for d in range(0, 4):
                for cand in (target + d, target - d):
                    if prev + 2 <= cand <= n - 2 and flat[cand - 1] in self.BREAK_AFTER:
                        best, best_d = cand, d
                        break
                if best_d != 99:
                    break
            cuts.append(best)
            prev = best
        out, start = [], 0
        for c in cuts + [n]:
            out.append(flat[start:c])
            start = c
        return [ln for ln in out if ln]

    @staticmethod
    def _line_w(f, line):
        if not line:
            return 0
        b = f.getbbox(line)
        return b[2] - b[0]

    def _wrap(self, text, f, max_w):
        out = []
        for para in text.split("\n"):
            cur = ""
            for ch in para:
                trial = cur + ch
                if self._line_w(f, trial) > max_w and cur:
                    out.append(cur)
                    cur = ch
                else:
                    cur = trial
            out.append(cur)
        return out or [""]

    def text_layer(self, lines, font, line_h, color=(255, 255, 255, 255), align="center"):
        """把多行文字画成紧贴墨迹的 RGBA 图层。"""
        # Keep the font object in the key.  Using id(font) could theoretically
        # collide after the bounded font cache evicts an object.
        key = (font, tuple(lines), int(line_h), tuple(color), align)
        hit = self._text_layer_cache.get(key)
        if hit is not None:
            return hit
        pad = 24
        widths = [self._line_w(font, ln) for ln in lines]
        w = max(widths) + pad * 2
        h = line_h * len(lines) + pad * 2
        img = Image.new("RGBA", (int(w), int(h)), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        for i, ln in enumerate(lines):
            b = font.getbbox(ln)
            lw = b[2] - b[0]
            x = pad + (w - pad * 2 - lw) / 2 - b[0] if align == "center" else pad - b[0]
            y = pad + i * line_h - b[1]
            d.text((x, y), ln, font=font, fill=color)
        return self._cache_put(
            self._text_layer_cache, key, _static_weight(img, font, color), 512
        )


def _static_weight(img, font, color):
    """A/B/C 的静态字体没有字重轴。细档保护低覆盖率细线，粗档向外扩展。"""
    weight = getattr(font, "static_weight", 600)
    if weight == 600:
        return img
    alpha = img.getchannel("A")
    if weight < 600:
        factor = float(np.interp(weight, [250,420,600], [.69,.85,1]))
        alpha = alpha.point(lambda v: max(min(v,58), v*factor))
    else:
        amount = np.interp(weight, [600,800,900], [0,.80,1.7]) * np.clip(font.size/96,.55,1.6)
        while amount > 0:
            alpha = Image.blend(alpha, alpha.filter(ImageFilter.MaxFilter(3)), min(1.,amount))
            amount -= 1
    layer = Image.new("RGBA",img.size,color)
    layer.putalpha(alpha)
    return layer


def _center(value, extent, limit, margin):
    edge = min(limit / 2, margin + extent / 2)
    return max(edge, min(value, limit - edge))


def _columns(text, size, P, ctx, pitch=1.12):
    """每列从上往下，列从右往左。先排整块再限制中心，避免逐字在边缘堆叠。"""
    # 播放预览按源画布算每列字数，否则固定的字形留白会让低清预览提前换列。
    if "_source_geometry" in P:
        width, height, original_size = P["_source_geometry"]
        full = Ctx(width, height, ctx.fps, ctx.font_path)
        params = dict(P)
        del params["_source_geometry"]
        px, points = _columns(text, original_size, params, full, pitch)
        return max(1, round(px*ctx.w/width)), [(x*ctx.w/width,y*ctx.h/height) for x,y in points]
    w, h = ctx.w-2*ctx.margin-56, ctx.h-2*ctx.margin-56
    size = max(1, min(int(size), int(h/pitch)))
    while True:
        count = max(1, int(h/(size*pitch)))
        columns = []
        for line in text.splitlines():
            n = math.ceil(len(line)/count)
            for j in range(n):
                columns.append(line[j*len(line)//n:(j+1)*len(line)//n])
        step = size*pitch
        if len(columns)*step <= w or size <= 1:
            break
        size = max(1, int(size*.94))
    width = len(columns)*step
    height = max(map(len, columns), default=0)*step
    x = _center(P.get("x", .5)*ctx.w, width+56, ctx.w, ctx.margin)
    y = _center(P.get("y", .5)*ctx.h, height+56, ctx.h, ctx.margin)
    return size, [(x+width/2-(i+.5)*step, y-height/2+(j+.5)*step)
                  for i,col in enumerate(columns) for j in range(len(col))]


def _turn(ch):
    return -90 if ch in "ー―…〜～（）()「」『』【】《》〈〉［］—" else 0


def _punct(ch, x, y, size):
    if ch in "。、，．":
        return x+.29*size, y-.29*size
    return x,y


def _vertical_layer(text, P, ctx, size, weight, progress=None):
    size, cells = _columns(text, size, P, ctx)
    font = ctx.font(size, P.get("weight", weight))
    points = []
    for i, (ch, (x,y)) in enumerate(zip(text.replace("\n", ""), cells)):
        if ch.isspace():
            continue
        x,y = _punct(ch,x,y,size)
        color = _ink(P)
        opacity = 1.
        if progress is not None:
            opacity = ease_out(clamp01((progress - i*P.get("stagger",.16))/.42))
            x -= (1-opacity)*size*.42
            if i == len(cells)-1 and P.get("accent_last",True):
                color = tuple(P.get("accent",(200,16,46)))+(255,)
        if opacity <= 0:
            continue
        box = font.getbbox(ch)
        img = Image.new("RGBA", (box[2]-box[0]+8, box[3]-box[1]+8))
        ImageDraw.Draw(img).text((4-box[0],4-box[1]),ch,font=font,fill=color)
        img = _static_weight(img, font, color)
        if _turn(ch):
            img = img.transpose(Image.Transpose.ROTATE_270)
        points.append((ctx.fade(img, int(255*opacity)), x, y))
    x0, x1 = min(x for x,y in cells), max(x for x,y in cells)
    y0, y1 = min(y for x,y in cells), max(y for x,y in cells)
    cx, cy = (x0+x1)/2, (y0+y1)/2
    pad = 8 if "_source_geometry" in P else 24
    layer = Image.new("RGBA",(int(x1-x0+size*1.12)+pad*2,int(y1-y0+size*1.12)+pad*2))
    for img,x,y in points:
        layer.alpha_composite(img,(round(x-cx+(layer.width-img.width)/2),
                                   round(y-cy+(layer.height-img.height)/2)))
    return layer, cx, cy


def ease_out(p):
    return 1 - (1 - p) ** 3


def clamp01(x):
    return max(0.0, min(1.0, x))


# ------------------------------------------------------- style A: horizontal
def style_A(canvas, t, t0, dur, text, P, ctx):
    """极简横排：淡入 + 上浮 + 可选强调色细线。最通用，适合整曲铺底。"""
    p = clamp01((t - t0) / P.get("in", 0.55))
    a = int(255 * ease_out(p))
    if a <= 0:
        return
    size = P.get("size", 132)
    if P.get("vertical"):
        layer, cx, cy = _vertical_layer(text, P, ctx, size, 600)
        cy += (1-p)*P.get("rise",14)
        if P.get("rule", True):
            pad = 8 if "_source_geometry" in P else 24
            ImageDraw.Draw(layer).rectangle((layer.width-pad//2,pad,layer.width-pad//2+3,layer.height-pad),
                                             fill=tuple(P.get("accent",(200,16,46))))
        ctx.paste(canvas, ctx.fade(layer,a), cx, cy)
        return
    f, lines, line_h = ctx.layout(text, size, P.get("weight", 600))
    layer = ctx.text_layer(lines, f, line_h, color=_ink(P))
    rise = P.get("rise", 14) * p
    cy = P.get("y", 0.83) * ctx.h - rise
    cx = _center(P.get("x",.5)*ctx.w, layer.width, ctx.w, ctx.margin)
    ctx.paste(canvas, ctx.fade(layer, a), cx, cy)

    if P.get("rule", True):
        d = ImageDraw.Draw(canvas)
        accent = P.get("accent", (200, 16, 46))
        rw = layer.width * 0.78
        ry = cy + line_h * len(lines) / 2 + P.get("rule_gap", 18)
        ry = min(ry, ctx.h - ctx.margin - 4)
        ry = max(ry, ctx.margin)
        d.rectangle([cx - rw / 2, ry, cx + rw / 2, ry + 3],
                    fill=tuple(accent) + (int(a * 0.9),))


# ------------------------------------------------------- style B: along angle
def style_B(canvas, t, t0, dur, text, P, ctx):
    """斜排逐字滑入。形式感强但吃字符数：超过 7 个字就退回 A。"""
    flat = text.replace("\n", "")
    if not flat:
        return
    if P.get("vertical"):
        elapsed = (t-t0)*max(1, ((len(flat)-1)*P.get("stagger",.16)+.42)/max(.01,dur*.88))
        layer, cx, cy = _vertical_layer(text, P, ctx, P.get("size",124),700,elapsed)
        ctx.paste(canvas, layer, cx, cy)
        return
    if len(flat) > 7:
        return style_A(canvas, t, t0, dur, text, P, ctx)

    angle = P.get("angle", -16.0)
    rad = math.radians(angle)
    dx, dy = math.cos(rad), math.sin(rad)
    size = P.get("size", 124)
    f = ctx.font(size, P.get("weight", 700))
    step = P.get("step", int(size * 1.7))
    n = max(len(flat), 1)
    # 整排居中：把第一字之前留出整体一半宽度
    cx0 = _center(P.get("x",.5)*ctx.w, abs(dx)*step*(n-1)+size+48, ctx.w, ctx.margin) - dx * step * (n - 1) / 2
    cy0 = P.get("y", 0.80) * ctx.h - dy * step * (n - 1) / 2
    accent = P.get("accent", (200, 16, 46))

    for i, ch in enumerate(flat):
        p = clamp01((t - t0 - i * P.get("stagger", 0.16)) / 0.42)
        if p <= 0:
            continue
        e = ease_out(p)
        a = int(255 * e)
        layer = ctx.text_layer([ch], f, int(size * 1.06), color=_ink(P))
        off = (1 - e) * P.get("slide", 70)
        cx = cx0 + dx * step * i - dy * off
        cy = cy0 + dy * step * i + dx * off
        ctx.paste(canvas, ctx.fade(layer, a), cx, cy)

    if P.get("accent_last", True):
        p3 = clamp01((t - t0 - P.get("stagger", 0.16) * (n - 1)) / 0.42)
        if p3 > 0:
            a = int(255 * ease_out(p3))
            layer = ctx.text_layer([flat[-1]], f, int(size * 1.06), color=tuple(accent) + (255,))
            ctx.paste(canvas, ctx.fade(layer, a), cx0 + dx * step * (n - 1), cy0 + dy * step * (n - 1))


# --------------------------------------------------------- style C: particles
def style_C(canvas, t, t0, dur, text, P, ctx):
    """粒子聚字：环形粒子收拢成字形，然后实体字淡入、粒子退场。

    坑（踩过）：粒子如果不退场，会和实体字叠加成"重影"，字看起来脏。
    所以 tp 一旦开始，粒子层整体乘 (1 - ease_out(tp))。
    """
    size = P.get("size", 150)
    if P.get("vertical"):
        layer, cx, cy = _vertical_layer(text, P, ctx, size, 700)
    else:
        f, lines, line_h = ctx.layout(text, size, P.get("weight", 700))
        layer = ctx.text_layer(lines, f, line_h, color=_ink(P))
        cy = P.get("y", 0.80) * ctx.h
        cx = _center(P.get("x",.5)*ctx.w, layer.width, ctx.w, ctx.margin)

    mask = layer.getchannel("A")
    ys, xs = np.where(np.array(mask) > 160)
    if len(xs) == 0:
        return
    n = min(int(P.get("particles", 1100)), len(xs))
    idx = np.random.choice(len(xs), size=n, replace=False)
    tx = xs[idx] + (cx - layer.width / 2)
    ty = ys[idx] + (cy - layer.height / 2)

    p = clamp01((t - t0) / P.get("in", 0.95))
    e = ease_out(p)
    arr = Image.new("RGBA", (ctx.w, ctx.h), (0, 0, 0, 0))
    d = ImageDraw.Draw(arr)

    ang = np.random.uniform(0, 2 * np.pi, n)
    rad = np.random.uniform(P.get("spread_min", 260), P.get("spread_max", 620), n)
    sx = np.clip(cx + np.cos(ang) * rad, ctx.margin, ctx.w - ctx.margin)
    sy = np.clip(cy + np.sin(ang) * rad * 0.55, ctx.margin, ctx.h - ctx.margin)
    px = sx + (tx - sx) * e
    py = sy + (ty - sy) * e
    jit = np.random.uniform(0.82, 1.0, n)
    fade = np.clip(e * jit * 1.6, 0, 1)
    r = np.random.randint(2, 5, n)
    for i in range(n):
        a = int(235 * fade[i])
        d.ellipse([px[i] - r[i], py[i] - r[i], px[i] + r[i], py[i] + r[i]],
                  fill=(255, 255, 255, a))

    tp = clamp01((t - t0 - P.get("hold", 0.72)) / P.get("crisp", 0.38))
    if tp > 0:
        keep = 1 - ease_out(tp)
        arr = Image.fromarray((np.array(arr).astype(np.float32) * keep).astype(np.uint8))
        crisp = ctx.fade(layer, int(255 * ease_out(tp)))
        ctx.paste(arr, crisp, cx, cy)
    canvas.alpha_composite(arr)


# ------------------------------------------------------ style D: handwriting
class _HandPreview(Ctx):
    """保持原尺寸的笔端、分列与字距，只在贴图时缩小，避免预览改选字对。"""
    def paste(self, canvas, layer, cx, cy):
        x, y = self.clamp_pos(cx-layer.width/2, cy-layer.height/2, layer)
        sx, sy = canvas.width/self.w, canvas.height/self.h
        left, top = round(x*sx), round(y*sy)
        w = max(1, round((x+layer.width)*sx)-left)
        h = max(1, round((y+layer.height)*sy)-top)
        # 写完的图层在多帧间复用；保留原对象引用，避免 id 被回收后误用。
        if not hasattr(self,"_scaled"):
            self._scaled = {}
        key = (id(layer),w,h)
        if key not in self._scaled:
            if len(self._scaled)>=128:
                self._scaled.pop(next(iter(self._scaled)))
            self._scaled[key] = (layer,layer.resize((w,h),Image.Resampling.LANCZOS))
        canvas.alpha_composite(self._scaled[key][1], (left,top))


def _d_mask(font_path, ch, px, angle, shear, weight, bold, join, pc, dry=False):
    mask = stroke.glyph_layer(font_path, ch, px, pc, weight, bold, join, dry)
    if mask is None:
        return None
    mask = mask.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
    if shear:
        mask = mask.transform(mask.size, Image.Transform.AFFINE,
                              (1, shear, -shear*mask.height/2, 0, 1, 0),
                              resample=Image.Resampling.BICUBIC)
    return mask


def _pen_position(end, angle, shear, origin):
    rad = math.radians(angle)
    co, si = math.cos(rad), math.sin(rad)
    def transform(x,y):
        v = y*co-x*si
        return np.array([x*co+y*si-shear*v, v])
    return transform(*end[0])+origin, transform(*end[1])


def _candidate(left, right, vertical, em):
    """只允许顺着书写方向通过字间留白。检查实际曲线，避开两个字的其他笔画。"""
    axis = int(vertical)
    forward = np.array([0.,1.]) if vertical else np.array([1.,0.])
    a, outgoing = left[1]
    b, incoming = right[0]
    # 只收紧本对字距，不挤占相邻字，也不改变整句中心。
    clearance = right[3][axis] - left[3][axis+2]
    inset = int(max(0, min(.105*em, (clearance-.12*em)/2)))
    a = a + forward*inset
    b = b - forward*inset
    delta = b-a
    length = np.linalg.norm(delta)
    if delta[axis] < .105*em or length > .69*em or abs(delta[1-axis]) > .56*em:
        return
    direction = delta/length
    alignment = min(outgoing@direction, incoming@direction)
    if alignment < -.78 or outgoing[axis] < -.62 or incoming[axis] < -.65:
        return
    # 延续两端笔势，中段略向外回转；竖排与横排的惯性方向不同。
    sweep = np.array([-.09,0.]) if vertical else np.array([0.,.075])
    c1 = a + length*(outgoing*.32 + forward*.15 + sweep)
    c2 = b - length*(incoming*.16 + forward*.105 + sweep*.25)
    curve = tuple(tuple(map(float,v)) for v in (a,c1,c2,b))
    pts = np.array([a]+stroke._cbez(*curve,40))
    for glyph,move in ((left,inset),(right,-inset)):
        mask,origin = glyph[2]
        x,y = np.floor(pts-origin-forward*move).astype(int).T
        valid = (x>=0)&(x<mask.shape[1])&(y>=0)&(y<mask.shape[0])
        covered = np.zeros(len(pts),bool)
        covered[valid] = mask[y[valid],x[valid]]>52
        if glyph is right:
            covered = covered[::-1]
        if not covered[:2].any() or covered[9:].any():
            return
    score = length/em + .18*abs(delta[1-axis])/em - .095*alignment
    return score, curve, inset


@lru_cache(maxsize=96)
def _cross_plan(font_path, placements, breaks, vertical, shear, weight, bold, join,
                width, height, margin):
    """以整句为单位挑选少量顺笔的字对，避开强停顿和连串的等距线。"""
    glyphs = {}
    def glyph(i):
        if i not in glyphs:
            ch,px,angle,cx,cy = placements[i]
            ends = stroke.pen_ends(font_path,ch,px)
            if not ends:
                return None
            mask = _d_mask(font_path,ch,px,angle,shear,weight,bold,join,1.)
            # 和 Ctx.paste 对齐。贴边会改变笔端位置，宁可在边界提笔。
            x,y = int(cx-mask.width/2), int(cy-mask.height/2)
            if min(x,y,width-x-mask.width,height-y-mask.height)<margin:
                return None
            origin = np.array([x+mask.width/2,y+mask.height/2])
            head,tail = [_pen_position(e,angle,shear,origin) if e else None for e in ends]
            pixels = np.asarray(mask)
            bbox = mask.point(lambda v:255 if v>65 else 0).getbbox()
            if not bbox:
                return None
            glyphs[i] = (head,tail,(pixels,(x,y)),np.array(bbox)+[x,y,x,y])
        return glyphs[i]

    candidates = []
    for i,(first,second) in enumerate(zip(placements, placements[1:])):
        a,b = first[0],second[0]
        em = (first[1]+second[1])/2
        if (i in breaks or em<12 or not a.isalpha() or not b.isalpha()
                or not any("ぁ"<=c<="ヺ" for c in (a,b))
                or a in "っッんンを" or b in "っッゃゅょャュョ"
                or unicodedata.normalize("NFD",a)[-1] in "\u3099\u309a"):
            continue
        if vertical and second[4]<=first[4]:
            continue
        left, right = glyph(i),glyph(i+1)
        if not left or not right or not left[1] or not right[0]:
            continue
        pair = _candidate(left,right,vertical,em)
        if pair:
            score,curve,inset = pair
            candidates.append((score,i,curve,inset,em))
    chosen = {}
    for _,i,curve,inset,em in sorted(candidates):
        # 反复出现的词组不重复描同一种弧，同一行也不重复长距离回锋。
        pair = placements[i][0]+placements[i+1][0]
        if any(abs(i-j)<3 or pair==placements[j][0]+placements[j+1][0] for j in chosen):
            continue
        if score > (.63 if chosen else .79):
            break
        chosen[i] = (curve,inset,em)
        if len(chosen) >= max(1,round(len(placements)/5)):
            break
    return chosen


def _draw_hairline(canvas, ctx, plan, progress, ink, alpha, weight, shift):
    if progress<=0 or alpha<=0:
        return
    curve,_,em = plan
    x,y,mask = stroke.hairline(curve,em,weight,min(1.,round(progress,4)))
    layer = Image.new("RGBA",mask.size,ink)
    layer.putalpha(mask)
    ctx.paste(canvas,ctx.fade(layer,alpha),x+mask.width/2+shift,y+mask.height/2)


@lru_cache(maxsize=2048)
def _pen_cost(ch):
    """用真实笔顺的笔程和提笔次数估算相对耗时，极繁字压缩到可读的节奏。"""
    if ch.isspace():
        return .35
    if unicodedata.category(ch).startswith("P"):
        return .34
    paths = stroke.kv_strokes(ch)
    if not paths:
        return 1.34 if "\u3400" <= ch <= "\u9fff" else .90
    travel = sum(math.dist(a,b) for path in paths for a,b in zip(path,path[1:]))
    return min(1.96, .48 + .034*len(paths) + .041*math.sqrt(travel))


@lru_cache(maxsize=256)
def _pen_schedule(text, bridges, step, duration):
    """单笔尖时间表。牵丝两端固定，按笔程分摊两段牵丝之间的可用时间。"""
    flat = text.replace("\n","")
    count = len(flat)
    windows = [None]*count
    breaks = set()
    consumed = 0
    for line in text.split("\n")[:-1]:
        consumed += len(line)
        breaks.add(consumed-1)
    def pause(i):
        if i+1>=count:
            return 0.
        if i in breaks or flat[i] in "。！？!?…":
            return .58
        if flat[i] in "、,，.・":
            return .39
        if flat[i] in "はをがにとでへも" and "\u3400"<=flat[i+1]<="\u9fff":
            return .19
        return .045
    def distribute(first,stop,left,right):
        if first>=stop:
            return
        weights = [_pen_cost(flat[i])*(1.13 if i==count-1 else 1.) for i in range(first,stop)]
        rests = [pause(i) for i in range(first,stop)]
        scale = (right-left)/(sum(weights)+sum(rests))
        for i,(weight,rest) in enumerate(zip(weights,rests),first):
            windows[i] = left,weight*scale,0.
            left += (weight+rest)*scale

    # 连接笔沿用原有的相对落笔位置，保留桥段的长度，不另加停顿。
    cursor = 0
    left = 0.
    end = (count-1)*step+duration
    for i in bridges:
        span = step+duration
        start = i*step
        distribute(cursor,i,left,start)
        finish = (i+2)*step if i+2<count else end
        windows[i] = start,span*.43,span*.14
        windows[i+1] = start+span*.57,finish-start-span*.57,0.
        left,cursor = finish,i+2
    distribute(cursor,count,left,end)
    return tuple(windows)


def _type_mask(ctx, path, ch, px, weight, angle, shear, pc, dry, vertical):
    """印刷字保留真实字重和共同基线。书写只揭示原字形，不改最终轮廓。"""
    font = ctx.font(px,weight,path)
    x0,y0,x1,y1 = font.getbbox(ch)
    mid = font.getbbox("永")
    cy = (mid[1]+mid[3])/2
    half = math.ceil(max(1,cy-y0,y1-cy))+7
    pad = 7+math.ceil(half*abs(shear))
    mask = Image.new("L",(max(1,x1-x0)+2*pad,2*half))
    center = (y0+y1)/2 if vertical else cy
    ImageDraw.Draw(mask).text((pad-x0,round(half-center)),ch,fill=255,font=font)
    tile = Image.new("RGBA",mask.size,"white")
    tile.putalpha(mask)
    mask = _static_weight(tile,font,(255,255,255,255)).getchannel("A")
    if pc<1 or dry:
        data = stroke.progress_map(path,ch,px,weight,0,False)
        box = mask.getbbox()
        if data is not None and box:
            final = Image.fromarray(data[2])
            bounds = final.getbbox()
            if bounds:
                def fit(field):
                    return np.asarray(Image.fromarray(field).crop(bounds).resize(
                        (box[2]-box[0],box[3]-box[1]),Image.Resampling.NEAREST),np.float32)
                alpha = np.asarray(mask.crop(box),np.float32)
                if pc<1:
                    alpha *= np.clip((pc*254-fit(data[1]))/4,0.,1.)
                if dry:
                    alpha *= (fit(stroke.dry_ink(path,ch,px,weight,0,False))+1)/(fit(data[2])+1)
                mask.paste(Image.fromarray(alpha.astype(np.uint8)),box)
    if angle:
        mask = mask.rotate(angle,resample=Image.Resampling.BICUBIC,expand=True)
    if shear:
        mask = mask.transform(mask.size,Image.Transform.AFFINE,
                              (1,shear,-shear*mask.height/2,0,1,0),Image.Resampling.BICUBIC)
    return mask


def typing_times(dur,P):
    """短句也要留出整句可读的停顿，打字和退格不重叠。"""
    hold = min(dur*.85,max(0.,P.get("hold_time",.32)))
    enter = max(0.,float(P.get("enter_dur",0)))
    exit_time = max(0.,float(P.get("exit_dur",0)))
    if enter+exit_time>dur-hold:
        ratio=(dur-hold)/(enter+exit_time)
        enter*=ratio
        exit_time*=ratio
    return enter,exit_time


def solo_step(elapsed,dur,count,P):
    """返回当前字序、字内时间和可用时长。打点相对句首，移动整句后仍对拍。"""
    mode=P.get("cut_mode","整句均分")
    if mode=="逐字打点" and P.get("beats"):
        starts=[0.]
        for point in P["beats"][:count-1]:
            if not starts[-1]<point<dur:
                break
            starts.append(point)
        # 点拍未结束或句尾被裁短时，只均分尚未打点的剩余部分。
        remaining=count-len(starts)+1
        base=starts[-1]
        starts.extend(base+(dur-base)*i/remaining for i in range(1,remaining))
        index=sum(start<=elapsed+1e-8 for start in starts[1:])
        stop=starts[index+1] if index+1<count else dur
        return index,max(0.,elapsed-starts[index]),stop-starts[index]
    if mode=="固定间隔":
        step=min(dur/count,max(.05,P.get("cut_interval",.25)))
    else:
        step=min(dur,float(P.get("enter_dur") or dur))/count
    index=min(count-1,max(0,int(elapsed/step+1e-8)))
    return index,max(0.,elapsed-index*step),step if index<count-1 else dur-index*step


def _solo(canvas,elapsed,dur,text,P,ctx):
    # 空格、换行只用于分词，不占单字时间。按原文索引保留强调色。
    letters = [(i,ch) for i,ch in enumerate(text.replace("\n","")) if not ch.isspace()]
    if not letters:
        return
    index,age,slot=solo_step(elapsed,dur,len(letters),P)
    i,ch = letters[index]
    path = P.get("font") or ctx.font_path
    color = _ink(P)
    if i in composition.highlight(text,P.get("keyword","")):
        color = tuple(P.get("accent",(255,188,115)))+(255,)
    # 大字按短边百分比定字号。裁掉字体侧边距，让不同字面的中心保持在屏幕中心。
    side = min(ctx.w,ctx.h)
    px = max(1,round(side*min(.90,P.get("size",72)/100)))
    weight,shear = P.get("weight",420),P.get("shear",0.)
    strength=P.get("glow_strength",.48) if P.get("glow") else 0.
    spread=P.get("glow_range",.4)
    key = (path,ch,px,weight,shear,color,strength,spread,P.get("dry"),P.get("opacity"))
    if getattr(ctx,"_solo_key",None)!=key:
        mask = _type_mask(ctx,path,ch,px,weight,0,shear,1.,P.get("dry"),False)
        box = mask.getbbox()
        if not box:
            return
        mask = mask.crop(box)
        if strength and spread:
            radius = max(1,px*.03*spread)
            pad = math.ceil(3*radius)
            padded = Image.new("L",(mask.width+2*pad,mask.height+2*pad))
            padded.paste(mask,(pad,pad))
            halo = padded.filter(ImageFilter.GaussianBlur(radius)).point(lambda v:v*strength)
            halo.paste(255,mask=padded)
            mask = halo
        mask.thumbnail((max(1,ctx.w-2*ctx.margin),max(1,ctx.h-2*ctx.margin)),Image.Resampling.LANCZOS)
        layer = Image.new("RGBA",mask.size,color)
        layer.putalpha(mask.point(lambda v:v*P.get("opacity",1.)))
        ctx._solo_layer,ctx._solo_key = layer,key
    layer=ctx._solo_layer
    effect=P.get("cut_fx","硬切")
    length=min(slot*.8,P.get("cut_duration",.12))
    if effect!="硬切" and age<length:
        progress=age/length
        if effect=="淡入":
            layer=ctx.fade(layer,round(255*ease_out(progress)))
        elif effect=="冲击放大":
            scale=1-.32*(1-progress)**3+.12*math.sin(math.pi*progress)
            scale=min(scale,(ctx.w-2*ctx.margin)/layer.width,(ctx.h-2*ctx.margin)/layer.height)
            layer=layer.resize(tuple(max(1,round(dim*scale)) for dim in layer.size),Image.Resampling.BICUBIC)
        elif effect=="闪现":
            # 只闪字面，透明背景不铺白帧。
            flash=Image.new("RGBA",layer.size,"white")
            flash.putalpha(layer.getchannel("A").filter(ImageFilter.GaussianBlur(max(1,px*.02)))
                           .point(lambda v:min(255,v*2.4)))
            layer=Image.blend(layer,flash,(1-progress)**3)
    ctx.paste(canvas,layer,ctx.w*P.get("x",.5),ctx.h*P.get("y",.5))


def style_M(canvas,t,t0,dur,text,P,ctx):
    """印刷字与手写字共享排版、笔程和逐字动画。"""
    opts = dict(P,_typeset=True)
    opts.setdefault("font",ctx.font_path)
    opts.setdefault("glow",False)
    opts.setdefault("motion","淡入")
    opts.setdefault("shear",0.)
    opts.setdefault("arc",0.)
    if opts["motion"]=="大字":
        return _solo(canvas,t-t0,dur,text,opts,ctx)
    _composed_line(canvas,t,t0,dur,text,opts,ctx)


def style_D(canvas, t, t0, dur, text, P, ctx):
    """手写体：每个字独立随机旋转/大小/基线起伏。

    为什么不用普通字体的横排：印刷体的字距和基线完全均匀，一眼就是排版；
    真手写的特征是——字距不匀、每个字大小略不同、整行有轻微起伏、笔迹边缘不干净。
    这几件事都必须逐字处理，所以这里不用 ctx.text_layer。

    共用 stroke.py 的笔压图。write_on 控制逐笔或整字淡入。
    """
    if P.get("moonlight"):
        return moonlight.draw(canvas, t-t0, dur, text, P, ctx, _pen_schedule, _ink(P))
    _composed_line(canvas,t,t0,dur,text,P,ctx)


def _composed_line(canvas,t,t0,dur,text,P,ctx):
    here = os.path.dirname(os.path.abspath(__file__))
    font_path = P.get("font") or os.path.join(here, "..", "assets", "fonts", "ShokakiSarari.ttf")
    if not os.path.exists(font_path):
        font_path = ctx.font_path
    if "_source_geometry" in P:
        P = dict(P)
        w,h,P["size"] = P.pop("_source_geometry")
        source = getattr(ctx, "_hand_source", None)
        if source is None or (source.w,source.h)!=(w,h):
            source = ctx._hand_source = _HandPreview(w,h,ctx.fps,ctx.font_path)
        ctx = source
    size = max(1, P.get("size", 96))
    flat = text.replace(chr(10), "")
    if not flat:
        return
    typeset = P.get("_typeset",False)
    motion = P.get("motion","")
    marked = composition.highlight(text,P.get("keyword",""))
    rng = random.Random(text)

    n_ch = len(flat)
    srange = P.get("scale_range", (0.88, 1.12))
    rrange = P.get("rot_range", (-6.5, 6.5))
    amp_s = (srange[1] - srange[0]) * 0.5          # 大小波动幅度
    amp_r = (rrange[1] - rrange[0]) * 0.5          # 旋转抖动幅度
    mid_s = (srange[1] + srange[0]) * 0.5
    mid_r = (rrange[1] + rrange[0]) * 0.5

    # 三条不同周期的低频波，叠加起来没有明显规律，但相邻字是连贯的
    ph1, ph2, ph3 = (rng.uniform(0, 2 * math.pi) for _ in range(3))
    f1 = 2 * math.pi / max(2.0, n_ch * 0.55)       # 整行一个大起伏
    f2 = 2 * math.pi / max(1.6, n_ch * 0.28)
    f3 = 2 * math.pi / max(1.2, n_ch * 0.62)
    tilt = rng.uniform(-1, 1)                      # 这一行整体往哪边歪

    def drift(i):
        """-1..1 的平滑波动，相邻字之间不会突变。"""
        v = (0.55 * math.sin(f1 * i + ph1)
             + 0.30 * math.sin(f2 * i + ph2)
             + 0.15 * math.sin(f3 * i + ph3))
        return v

    # 真人写字时，一行里总有那么一两个字突然写得大些、张扬些。
    # 随机挑几个位置加重，比全行均匀抖动自然得多。
    emphasis = set()
    if n_ch >= 4:
        for _ in range(max(1, n_ch // 7)):
            emphasis.add(rng.randrange(n_ch))
    soft = set()                                    # 另挑几个写小的，制造对比
    if n_ch >= 6:
        for _ in range(max(1, n_ch // 10)):
            soft.add(rng.randrange(n_ch))

    chars = []
    for i, ch in enumerate(flat):
        w = drift(i)                                # 主波形 -1..1
        jitter = rng.uniform(-1, 1)                 # 独立抖动，权重压得很低
        prog = i / max(1, n_ch - 1)                 # 0..1 行内进度

        # 大小：主要靠主波动推，独立抖动只做点缀；再叠"越写越小"的趋势
        sc = mid_s + amp_s * (w * 0.78 + jitter * 0.22) - 0.03 * prog
        if i in emphasis:
            sc *= 1.10
        elif i in soft:
            sc *= 0.92
        # 旋转：整行主倾向 + 波形抖动。抖动给到 0.5，才有笔势感
        rot = mid_r + tilt * amp_r * 0.30 + amp_r * (w * 0.50 + jitter * 0.22)
        # 基线：波形主导，独立抖动给到 1.2%，免得太平
        dy = size * (w * 0.050 + jitter * 0.012)
        # 字距：跟着波形呼吸，范围控制在 0.78~1.28 倍
        gap = size * P.get("gap", 0.015) * (1.0 + w * 0.22 + jitter * 0.10)

        if typeset:
            sc,rot,dy,gap = 1.,0.,0.,size*P.get("gap",.015)
        if i in marked and not P.get("vertical"):
            sc *= 1.18
        if P.get("layout")=="自由" and not P.get("vertical"):
            sc *= (1.13,.92,1.,.94)[i%4]
        chars.append({
            "ch": ch,
            "size": size * sc,
            "rot": rot,
            "dy": dy,
            "gap": gap,
        })

    # ---- 逐笔书写参数
    use_stroke = motion=="书写" if motion else bool(P.get("write_on",False))
    n_ch = max(1, len(chars))
    # 入场时长按整句算（用户直觉："这句话用 1.2 秒写完"）。
    # 写了 enter_dur 就按它摊到每个字；没写才退回 write_dur（单字时长）。
    enter_dur = float(P.get("enter_dur", 0) or 0)
    if enter_dur > 0:
        # 同时最多两字在动，避免长句里十几个笔尖一起写。
        step = enter_dur / (n_ch + .23)
        write_dur = 1.23 * step
    else:
        write_dur = float(P.get("write_dur", 0.38))
        span = dur * float(P.get("write_span", 0.82))
        if n_ch > 1:
            step = min(write_dur * 1.5, max(0.015, (span - write_dur) / (n_ch - 1)))
        else:
            step = 0.0
    # 入场不能比句子本身还长
    if step * (n_ch - 1) + write_dur > dur * 0.92:
        k = dur * 0.92 / (step * (n_ch - 1) + write_dur)
        step *= k
        write_dur *= k

    vertical = P.get("vertical", False)
    if vertical:
        size_fit, cells = _columns(text, size, P, ctx, 1.24 + (P.get("gap",.015)-.015))
        mult = size_fit / size
    elif typeset or P.get("layout") in ("斜排","自由") or marked or ("\n" in text and P.get("multiline")):
        advances = [ctx.font(c["size"],P.get("weight",600) if typeset else None,font_path).getlength(c["ch"])+c["gap"]
                    for c in chars]
        mult,cells = composition.layout(chars,text,advances,size,P,ctx)
    else:
        # 按字面进位，旋转/留白/书写进度均不参与排版。
        advances = [ctx.font(max(1,c["size"]), None, font_path).getlength(c["ch"]) + c["gap"]
                    for c in chars]
        max_w = min(ctx.w * P.get("max_width", .72), ctx.w - 2*ctx.margin - 60)
        mult = min(1., max_w / max(1, sum(advances)), (ctx.h-2*ctx.margin-48)/(size*1.4))
        mult = max(.01, mult)
        total = sum(advances) * mult
        x = _center(P.get("x", .5)*ctx.w, total+52, ctx.w, ctx.margin) - total/2
        y = _center(P.get("y", .60)*ctx.h, size*1.4*mult+52, ctx.h, ctx.margin)
        cells = []
        for advance in advances:
            cells.append((x + advance*mult/2, y))
            x += advance*mult

    alpha_max = int(255 * P.get("opacity", .94))
    shift = math.sin(t * 2 * math.pi * .22) * float(P.get("drift", 0))
    shear = float(P.get("shear", .12))
    bold, weight = int(P.get("bold", 0)), P.get("weight", 600)
    ink, glow = _ink(P), bool(P.get("glow", True))
    join = P.get("join", True)
    placements = []
    for i, (c, (cx,cy)) in enumerate(zip(chars, cells)):
        ch, px = c["ch"], max(1, int(c["size"] * mult))
        wave = math.sin(i/max(len(chars)-1,1)*math.pi)*size*P.get("arc",.07)
        delta = (c["dy"] - wave)*mult
        if vertical:
            cx += delta
            cx, cy = _punct(ch, cx, cy, px)
        else:
            cy += delta
        angle = c["rot"] + (_turn(ch) if vertical else 0)
        placements.append((ch,px,angle,cx,cy))

    plan = {}
    if not typeset and P.get("cross_join", True) and len(placements)>1 and P.get("gap",.015)<.24:
        breaks = tuple(np.cumsum([len(line) for line in text.split("\n")[:-1]],dtype=int)-1) if "\n" in text else ()
        breaks += tuple(i for i in range(len(chars)-1)
                        if (i in marked)!=(i+1 in marked))
        plan = _cross_plan(font_path,tuple(placements),breaks,vertical,shear,weight,bold,
                           join,ctx.w,ctx.h,ctx.margin)
    schedule = None
    if use_stroke and P.get("natural",False):
        schedule = _pen_schedule(text,tuple(sorted(plan)),step,write_dur)
    dry = P.get("dry",False)
    main_ink = ink
    typing = motion=="打字"
    visible = n_ch
    if typing or P.get("out_motion")=="退格":
        elapsed = t-t0
        enter,erase = typing_times(dur,P)
        if typing and enter>0:
            visible = int(clamp01(elapsed/enter)*n_ch+1e-8)
        if P.get("out_motion")=="退格" and erase>0:
            # 每次退格后保留一小段纯光标，短句不必空等整个退场时长。
            step_out = erase/(n_ch+1)
            visible = min(visible,max(0,int((dur-elapsed)/step_out+1e-8)))
        if typing:
            # 在键入和删除时常亮，停顿时闪烁。回退到上一行时跟随上一行末字。
            held = elapsed-enter
            deleting = P.get("out_motion")=="退格" and elapsed>=dur-erase
            hz=P.get("blink_hz",1.09)
            cursor_width=P.get("cursor_width",.10)
            if cursor_width>0 and (held<0 or deleting or (held*hz)%1<.6):
                j=max(0,visible-1)
                _,px,_,cx,cy=placements[j]
                direction=1 if visible else -1
                if vertical:
                    cy+=direction*px*.56
                else:
                    cx+=direction*(advances[j]*mult/2+max(0.,px*.10-chars[j]["gap"]*mult/2))
                width,height=max(1,round(px*cursor_width)),max(2,round(px*.91))
                cursor=Image.new("RGBA",(width,height),ink[:3]+(alpha_max,))
                ctx.paste(canvas,cursor,cx,cy)
    for i, (ch,px,angle,cx,cy) in enumerate(placements):
        if i>=visible:
            break
        if ch.isspace():
            continue
        ink = tuple(P.get("accent",(245,186,113)))+(255,) if i in marked else main_ink
        a = alpha_max
        pair = i if i in plan else i-1 if i-1 in plan else None
        start, length = i*step, write_dur
        if pair is not None:
            move = plan[pair][1] * (1 if pair==i else -1)
            if vertical:
                cy += move
            else:
                cx += move
            # 两字共用原来的时间窗。前字写完再牵丝，牵丝落地才写后字。
            span = step + write_dur
            length = span*.43
            if pair != i:
                start = pair*step + span*.57
        if use_stroke:
            if schedule:
                start,length,bridge = schedule[i]
            pc = clamp01((t-t0-start)/length) if length>0 else 1.
            if schedule:
                # 落笔和离纸稍慢，中段行笔快。牵丝交接保持连续速度。
                if pair is None:
                    pc += .58*pc*(1.-pc)*(2.*pc-1.)
                elif pair==i:
                    pc -= .28*pc*(1.-pc)**2
                else:
                    pc += .28*pc**2*(1.-pc)
            if i in plan:
                length_link = bridge if schedule else span*.14
                f = (t-t0-start-length)/length_link if length_link>0 else 1.
                _draw_hairline(canvas,ctx,plan[i],f,ink,a,weight,shift)
        else:
            pc = 1.
            if motion and motion not in ("整字","打字"):
                progress,dx,dy,scale = composition.motion(motion,t-t0,min(enter_dur,dur*.92),
                                                          i,n_ch,px,vertical)
                a = round(alpha_max*progress)
                cx,cy,px = cx+dx,cy+dy,max(1,round(px*scale))
            elif not typing:
                p = clamp01((t - t0 - i * P.get("stagger", .038)) / P.get("char_in", .22))
                a = int(alpha_max * ease_out(p))
            if i-1 in plan and (not motion or a==alpha_max):
                _draw_hairline(canvas,ctx,plan[i-1],1.,ink,a,weight,shift)
        if pc <= 0 or not a:
            continue
        path = font_path
        key = (typeset, vertical, path, ch, px, angle, shear, weight, bold, join, ink, glow, dry, a,typing)
        packed = _D_DONE.get(key) if pc == 1 else None
        if packed is None:
            if typeset:
                mask = _type_mask(ctx,path,ch,px,weight,angle,shear,pc,dry,vertical)
            else:
                mask = _d_mask(path,ch,px,angle,shear,weight,bold,join,pc,dry)
            if mask is None:
                continue
            layer = Image.new("RGBA", mask.size, ink)
            layer.putalpha(mask)
            light = None
            if glow:
                light = layer.copy()
                radius=min(5.,max(1.,px*.06)) if typing else 3.2
                light.putalpha(mask.filter(ImageFilter.GaussianBlur(radius)))
                light = ctx.fade(light, int(a * (.55 if typing else .26)))
            packed = (light, ctx.fade(layer, a))
            if pc == 1 and a == alpha_max:
                if len(_D_DONE) >= 320:
                    _D_DONE.pop(next(iter(_D_DONE), None), None)
                _D_DONE[key] = packed

        for layer in packed:
            if layer is not None:
                ctx.paste(canvas, layer, cx + shift, cy)


_D_DONE = {}
_D_BLANK = {}  # 保留旧清缓存接口；未写到的字现在只占位，不画图。


STYLES = {"A": style_A, "B": style_B, "C": style_C, "D": style_D, "M": style_M}


def _ink(P):
    """字幕主体颜色，默认白。返回 (r,g,b,255)。"""
    c = P.get("color")
    if not c:
        return (255, 255, 255, 255)
    try:
        r, g, b = (int(v) for v in c[:3])
        return (max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)), 255)
    except Exception:
        return (255, 255, 255, 255)


def _edge_layer(ink,params):
    """先合并文字与细牵丝，再在墨迹下方加一层柔影或细描边。"""
    bounds = ink.getbbox()
    if not bounds:
        return ink
    unit = min(3.,max(.45,params.get("size",96)/96))
    pad = math.ceil(12*unit)
    x,y,r,b = bounds
    box = max(0,x-pad),max(0,y-pad),min(ink.width,r+pad),min(ink.height,b+pad)
    text = ink.crop(box)
    alpha = text.getchannel("A")
    shade = Image.new("RGBA",text.size,tuple(params.get("shade",(14,18,29)))+(0,))
    if params["edge"]=="shadow":
        # 从膨胀一小圈的掩码取影，细字也能在白色背景上辨认。
        soft = alpha.filter(ImageFilter.MaxFilter(1+2*max(1,round(unit*1.45))))
        soft = soft.filter(ImageFilter.GaussianBlur(2.1*unit)).point(lambda v:v*.73)
        offset = Image.new("L",text.size)
        offset.paste(soft,(0,max(1,round(unit))))
        shade.putalpha(offset)
    else:
        outer = alpha.filter(ImageFilter.MaxFilter(1+2*max(1,round(unit))))
        shade.putalpha(outer.filter(ImageFilter.GaussianBlur(.48*unit)).point(lambda v:v*.80))
    shade.alpha_composite(text)
    ink.paste(shade,box[:2])
    return ink


class _EffectRegion:
    """Collect D/M placements in frame coordinates and composite just their union.

    The nominal dimensions are intentionally those of the destination frame:
    normal and source-geometry preview contexts both compute placement from them.
    Only D/M use this adapter; other styles may draw directly on the image.
    """
    def __init__(self, size):
        self.size = size
        self.width, self.height = size
        self._placements = []
        self._bounds = None

    def alpha_composite(self, layer, dest=(0, 0)):
        x, y = dest
        box = (max(0, x), max(0, y),
               min(self.width, x + layer.width), min(self.height, y + layer.height))
        if box[0] >= box[2] or box[1] >= box[3]:
            return
        self._placements.append((layer, x, y))
        if self._bounds is None:
            self._bounds = box
        else:
            l, t, r, b = self._bounds
            self._bounds = (min(l, box[0]), min(t, box[1]),
                            max(r, box[2]), max(b, box[3]))

    def rasterize(self, padding):
        if self._bounds is None:
            return None, (0, 0)
        l, t, r, b = self._bounds
        l, t = max(0, l-padding), max(0, t-padding)
        r, b = min(self.width, r+padding), min(self.height, b+padding)
        tile = Image.new("RGBA", (r-l, b-t), (0, 0, 0, 0))
        for layer, x, y in self._placements:
            tile.alpha_composite(layer, (x-l, y-t))
        return tile, (l, t)


def draw_segment(canvas, t, seg, ctx):
    """按段渲染。句尾按 exit_dur 淡出，所有风格通用。

    exit_dur 不超过句长的一半，否则整句都在淡出，等于没显示。
    """
    # 纯空白 / 纯换行的文本各风格表现不一（有取 flat[-1] 的会 IndexError），
    # 统一在这里挡掉，省得每个 style 都写一遍保护
    if not str(seg.get("text") or "").strip():
        return
    P = seg.get("params", {}) or {}
    tail = seg["t0"] + seg["dur"] - t
    if tail<=1e-9 and P.get("motion") in ("打字","大字"):
        return
    ex = float(P.get("exit_dur", 0) or 0)
    ex = min(ex, seg["dur"] * 0.5)
    custom = seg["style"] in ("D","M")
    edge = custom and P.get("edge") in ("shadow","outline")
    entering = min(float(P.get("enter_dur",0) or 0),seg["dur"]*.92)
    dust = custom and P.get("motion")=="光尘" and 0<=t-seg["t0"]<entering
    grain = custom and P.get("grain")
    rotation = float(P.get("rotation",0) or 0)
    fading = ex > 0 and 0 <= tail < ex and not (custom and P.get("out_motion") in ("切出","退格"))
    if fading or edge or dust or grain or rotation:
        k = max(0.0, min(1.0, tail / ex)) if fading else 1.
        if k <= 0.0:
            return
        leaving_dust = fading and custom and P.get("out_motion")=="墨散"
        origin = (0, 0)
        if custom:
            region = _EffectRegion(canvas.size)
            STYLES[seg["style"]](region, t, seg["t0"], seg["dur"],
                                 seg["text"], P, ctx)
            # Include the full support of each filter/particle pass. Pad for
            # both dust passes if they overlap, so their order is unchanged.
            pad = 36 if edge else 0
            if dust or leaving_dust:
                pad += (int(bool(dust)) + int(bool(leaving_dust))) * (
                    math.ceil(4*abs(P.get("size", 96))) + 4)
            tmp, origin = region.rasterize(pad)
            if tmp is None:
                return
        else:
            tmp = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            STYLES[seg["style"]](tmp, t, seg["t0"], seg["dur"],
                                 seg["text"], P, ctx)
        if grain:
            composition.grain_layer(tmp,seg["text"],origin=origin)
        if dust:
            composition.dust(tmp,seg["text"],(t-seg["t0"])/entering,P.get("size",96),ctx.margin,
                             origin=origin,frame_size=canvas.size)
        if leaving_dust:
            composition.dust(tmp,seg["text"],k,P.get("size",96),ctx.margin,leaving=True,
                             origin=origin,frame_size=canvas.size)
            k=1.
        if edge:
            _edge_layer(tmp,P)
        if k < 1.0:
            tmp.putalpha(tmp.getchannel("A").point(lambda v: int(v * k)))
        if rotation:
            box = tmp.getchannel("A").getbbox()
            if box:
                left,top,right,bottom = box
                layer = tmp.crop(box).rotate(-rotation,Image.Resampling.BICUBIC,expand=True)
                layer.thumbnail((max(1,ctx.w-2*ctx.margin),max(1,ctx.h-2*ctx.margin)),Image.LANCZOS)
                ctx.paste(canvas,layer,origin[0]+(left+right)/2,origin[1]+(top+bottom)/2)
            return
        canvas.alpha_composite(tmp,origin)
        return
    # Once the entrance animation has finished, A/B/C produce the same layer
    # for every remaining frame.  Keep that completed layer for the duration
    # of this render context.  This is especially helpful for long holds and
    # avoids repeating font measurement and particle setup on every frame.
    static_at = None
    if seg["style"] == "A":
        static_at = float(P.get("in", .55) or 0)
    elif seg["style"] == "B":
        flat_len = len(str(seg.get("text") or "").replace("\n", ""))
        if P.get("vertical"):
            static_at = max(0., (flat_len - 1) * float(P.get("stagger", .16) or 0) + .42)
        elif flat_len > 7:
            static_at = float(P.get("in", .55) or 0)
        else:
            static_at = max(0., (flat_len - 1) * float(P.get("stagger", .16) or 0) + .42)
    elif seg["style"] == "C":
        static_at = (float(P.get("in", .95) or 0)
                     + float(P.get("hold", .72) or 0)
                     + float(P.get("crisp", .38) or 0))
    if static_at is not None and t - seg["t0"] >= static_at:
        # The context may now live across preview refreshes. Mutable or
        # recycled segment dicts must never retrieve an older rendered layer.
        key = (seg["style"], seg["text"], seg["t0"], seg["dur"], canvas.size,
               json.dumps(P, sort_keys=True, ensure_ascii=False))
        layer = ctx._static_layers.get(key)
        if layer is None:
            layer = Image.new("RGBA", (canvas.width, canvas.height), (0, 0, 0, 0))
            STYLES[seg["style"]](layer, t, seg["t0"], seg["dur"], seg["text"], P, ctx)
            layer_bytes = layer.width * layer.height * 4
            if layer_bytes <= ctx._static_layer_limit:
                while (ctx._static_layers and
                       ctx._static_layer_bytes + layer_bytes > ctx._static_layer_limit):
                    old_key = next(iter(ctx._static_layers))
                    old = ctx._static_layers.pop(old_key)
                    ctx._static_layer_bytes -= old.width * old.height * 4
                ctx._static_layers[key] = layer
                ctx._static_layer_bytes += layer_bytes
        canvas.alpha_composite(layer)
        return
    STYLES[seg["style"]](canvas, t, seg["t0"], seg["dur"],
                         seg["text"], P, ctx)


# ------------------------------------------------------------------- driver
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="subs.json")
    ap.add_argument("--out", default="frames")
    ap.add_argument("--start", type=float, default=None, help="覆盖 config 的起始秒")
    ap.add_argument("--end", type=float, default=None)
    ap.add_argument("--font", default=None)
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--fps", type=float, default=None)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    with open(args.config, encoding="utf-8") as fh:
        cfg = json.load(fh)

    fps = args.fps or cfg.get("fps", 25)
    start = args.start if args.start is not None else cfg.get("start", 0.0)
    end = args.end if args.end is not None else cfg.get("end", 5.0)
    ctx = Ctx(args.width, args.height, fps, resolve_font(args.font))

    random.seed(args.seed)
    np.random.seed(args.seed)

    os.makedirs(args.out, exist_ok=True)
    # 只删本工具生成的那种严格命名的帧（sub_0001.png），
    # 别把用户自己放进来的 sub_开头文件也顺手删了
    import re as _re
    for old in os.listdir(args.out):
        if _re.match(r"^sub_\d{4}\.png$", old):
            os.remove(os.path.join(args.out, old))

    total = int(round((end - start) * fps))
    segs = [s for s in cfg["segments"] if s["t0"] + s["dur"] > start and s["t0"] < end]

    # 字体缺汉字时按读音换成假名，避免出现方框。
    # 只在段落显式写了 kana_fallback 时才做，因为换字会改动歌词原文。
    for s in segs:
        P = s.get("params", {})
        if not P.get("kana_fallback"):
            continue
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import kana_fallback
        except Exception as e:
            print(f"[警告] 无法加载 kana_fallback（{e}），跳过假名降级", file=sys.stderr)
            continue
        default_font = (os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     "..", "assets", "fonts", "ShokakiSarari.ttf")
                        if s["style"]=="D" else ctx.font_path)
        fp = P.get("font") or default_font
        if not os.path.exists(fp):
            continue
        new_text, rep = kana_fallback.convert(s["text"], fp)
        if rep:
            print(f"[假名降级] {s['text']} -> {new_text}")
            s["text"] = new_text
            missing = "".join(kana_fallback.coverage(fp,new_text)[1])
            if missing:
                print(f"[警告] {s['t0']} 秒仍有缺字 · {missing}",file=sys.stderr)
    for s in segs:
        if s["style"] not in STYLES:
            raise SystemExit(f"未知样式 {s['style']}，可用：{list(STYLES)}")

    for i in range(total):
        t = start + i / fps
        canvas = Image.new("RGBA", (ctx.w, ctx.h), (0, 0, 0, 0))
        for s in segs:
            if s["t0"] <= t < s["t0"] + s["dur"]:
                draw_segment(canvas, t, s, ctx)
        canvas.save(os.path.join(args.out, f"sub_{i + 1:04d}.png"))

    print(f"rendered {total} frames ({start:.2f}-{end:.2f}s @ {fps}fps) -> {args.out}")
    if not os.path.exists(os.path.join(args.out, "sub_0001.png")):
        print("警告：没有生成任何帧", file=sys.stderr)


if __name__ == "__main__":
    main()
