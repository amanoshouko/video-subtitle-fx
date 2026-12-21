# -*- coding: utf-8 -*-
"""
Kana fallback for Japanese fonts with thin kanji coverage.

Free handwriting fonts often ship an incomplete glyph set: the character is in
the cmap but its outline is empty, so it renders as *nothing at all* (not even a
tofu box). That silently eats characters, which is worse than showing a box —
you only notice after watching the video.

So coverage is decided by actually rendering the character and checking for ink,
not by trusting the cmap.

  python kana_fallback.py --font X.ttf --text "僕は音楽を辞めた"
  python kana_fallback.py --font X.ttf --config subs.json --check-only
  python kana_fallback.py --font X.ttf --config subs.json --write subs_kana.json

Needs pykakasi for readings (kanji -> hiragana).
"""
import argparse
import json
import os
import re
import sys

from PIL import ImageFont

try:
    import pykakasi
    _KAKASI = pykakasi.kakasi()
except Exception:
    _KAKASI = None

_PROBE = 64
_cache = {}


# 用一个几乎不可能被收录的码位取「缺字方框」的位图指纹。
# 只判断“有没有墨迹”不够：缺字时画出的方框也有墨迹。
_TOFU_CP = "\u0378"


_font_cache = {}


def _get_font(font_path):
    """Pillow 12 起 truetype 不再自带缓存，每次要 1.37 ms。
    这里按路径缓存一份，逐字体检时能省下成倍的时间。"""
    f = _font_cache.get(font_path)
    if f is None:
        f = ImageFont.truetype(font_path, _PROBE)
        _font_cache[font_path] = f
    return f


def _mask_bytes(font_path, ch):
    f = _get_font(font_path)
    m = f.getmask(ch)
    return (m.size, bytes(m))


def _tofu_sig(font_path):
    key = (font_path, "__tofu__")
    if key not in _cache:
        try:
            _cache[key] = _mask_bytes(font_path, _TOFU_CP)
        except Exception:
            _cache[key] = None
    return _cache[key]


def _has_ink(font_path, ch):
    """确认这个字在该字体里能真正画出来。

    三种失败形态：
      1. 没收录 -> 画成「豆腐」方框
      2. 有码位但轮廓空 -> 什么都不画（しょかき免费版就是这样，静默吞字）
      3. 画出来与豆腐块位图一致 -> 当缺字处理
    """
    key = (font_path, ch)
    if key in _cache:
        return _cache[key]
    if ch in " \u3000\n\t":
        _cache[key] = True
        return True
    try:
        sig = _mask_bytes(font_path, ch)
        tofu = _tofu_sig(font_path)
        if sig[1] == b"" or (tofu is not None and sig == tofu):
            ok = False
        else:
            ok = _get_font(font_path).getmask(ch).getbbox() is not None
    except Exception:
        ok = False
    _cache[key] = ok
    return ok


def coverage(font_path, text, extra=None):
    """返回 (有字形的字符集合, 缺字的字符列表)。"""
    ok, miss = set(), []
    for ch in text:
        if (extra and extra(ch)) or _has_ink(font_path, ch):
            ok.add(ch)
        elif ch not in miss:
            miss.append(ch)
    return ok, miss


# 不把标点、换行和扩展字符交给分词器。部分版本遇到这些字符会重复前词或丢字。
_JAPANESE = re.compile(r"([一-鿿々ぁ-ゖァ-ヺー]+)")


def convert(text, font_path, extra=None):
    """仅将含缺字的词换成同字体可画出的平假名，无法确认时原样保留。"""
    ok, miss = coverage(font_path, text, extra)
    if not miss:
        return text, []
    if _KAKASI is None:
        return text, [{"orig": c, "kana": None} for c in miss]

    out, report = [], []
    for part in _JAPANESE.split(text):
        if not part or all(c in ok for c in part):
            out.append(part)
            continue
        words = _KAKASI.convert(part) if _JAPANESE.fullmatch(part) else []
        if "".join(w["orig"] for w in words) != part:
            out.append(part)
            report.extend({"orig": c, "kana": None} for c in part if c not in ok)
            continue
        for word in words:
            orig, hira = word["orig"], word["hira"]
            if all(c in ok for c in orig):
                out.append(orig)
                continue
            if not (re.fullmatch(r"[ぁ-ゖー]+", hira) and not coverage(font_path,hira,extra)[1]):
                hira = None
            out.append(hira or orig)
            report.append({"orig": orig, "kana": hira})
    return "".join(out), report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--font", required=True)
    ap.add_argument("--text")
    ap.add_argument("--config")
    ap.add_argument("--write")
    ap.add_argument("--check-only", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(args.font):
        print(f"找不到字体 {args.font}", file=sys.stderr)
        return 2

    if args.text:
        ok, miss = coverage(args.font, args.text)
        if args.check_only:
            print(f"缺字 {len(miss)} 个：{''.join(miss) or '无'}")
            return 0
        new, rep = convert(args.text, args.font)
        print(f"原文：{args.text}")
        print(f"转换：{new}")
        for r in rep:
            print(f"  {r['orig']} -> {r['kana'] or '（假名也缺）'}")
        return 0

    if args.config:
        cfg = json.load(open(args.config, encoding="utf-8"))
        total = 0
        for seg in cfg.get("segments", []):
            new, rep = convert(seg["text"], args.font)
            if rep:
                print(f"[{seg.get('t0')}] {seg['text']}\n      -> {new}")
                for r in rep:
                    print(f"        {r['orig']} -> {r['kana'] or '（假名也缺）'}")
                total += len(rep)
                if not args.check_only:
                    seg["text"] = new
        print(f"共替换 {total} 处")
        if args.write and not args.check_only:
            json.dump(cfg, open(args.write, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
            print(f"写入 {args.write}")
        return 0

    print("需要 --text 或 --config", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
