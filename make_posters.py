#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
海报画报生成器（每日 / 每周）
--------------------------------
只读取仓库内的真实数据，不联网、不调用模型：
  - 每日版：data.json（最新一期日报 + 四个板块）
  - 每周版：archive/YYYY-MM-DD.json（最近一个完整自然周，周一至周日）

输出：
  posters/daily/YYYY-MM-DD/01-cover.png
  posters/daily/YYYY-MM-DD/02-highlights.png
  posters/daily/YYYY-MM-DD/03-market.png
  posters/daily/YYYY-MM-DD/meta.json
  posters/weekly/YYYY-Www/01-cover.png
  posters/weekly/YYYY-Www/02-highlights.png
  posters/weekly/YYYY-Www/03-market.png
  posters/weekly/YYYY-Www/meta.json
  posters/manifest.json / posters/manifest.js

依赖：Pillow；中文字体（Ubuntu 安装 fonts-noto-cjk）。
    python make_posters.py --all
    python make_posters.py --daily
    python make_posters.py --weekly --date 2026-11-23
"""

import argparse
import json
import math
import os
import random
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

try:
    from PIL import Image, ImageDraw, ImageFont, ImageFilter
except ImportError:  # pragma: no cover
    print("缺少 Pillow：请先执行 pip install Pillow", file=sys.stderr)
    raise

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_JSON = os.path.join(BASE_DIR, "data.json")
ARCHIVE_DIR = os.path.join(BASE_DIR, "archive")
POSTER_DIR = os.path.join(BASE_DIR, "posters")

W = 1080
M = 82
CST = timezone(timedelta(hours=8))

# ---------------------------------------------------------------- 配色 ----
PAPER = (247, 244, 236)
PAPER_2 = (242, 237, 226)
NAVY = (11, 35, 64)
NAVY_2 = (22, 52, 88)
GOLD = (188, 150, 83)
GOLD_L = (214, 186, 132)
GOLD_PALE = (236, 224, 201)
INK = (41, 45, 52)
INK_2 = (92, 97, 105)
INK_3 = (140, 144, 151)
WHITE = (255, 255, 255)
GREEN = (47, 107, 79)
RED = (165, 58, 46)
GRAY = (120, 124, 130)

BOARD_NAMES = {"domestic": "国内新闻", "overseas": "海外新闻", "bigtech": "大厂重点"}
DIR_COLOR = {"利好": GREEN, "利空": RED, "中性": GRAY, "暂无": GRAY}


# ---------------------------------------------------------------- 字体 ----
FONT_CANDIDATES = {
    "serif_bold": [
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.otf",
        "/System/Library/Fonts/Supplemental/Songti.ttc",
        "C:/Windows/Fonts/simsun.ttc",
        "assets/fonts/NotoSerifCJK-Bold.ttc",
    ],
    "serif": [
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.otf",
        "/System/Library/Fonts/Supplemental/Songti.ttc",
        "C:/Windows/Fonts/simsun.ttc",
        "assets/fonts/NotoSerifCJK-Regular.ttc",
    ],
    "sans_bold": [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.otf",
        "/System/Library/Fonts/PingFang.ttc",
        "C:/Windows/Fonts/msyhbd.ttc",
        "assets/fonts/NotoSansCJK-Bold.ttc",
    ],
    "sans": [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.otf",
        "/System/Library/Fonts/PingFang.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "assets/fonts/NotoSansCJK-Regular.ttc",
    ],
}
_FONT_CACHE = {}
_FONT_PATH = {}
_FONT_FALLBACK = {"serif_bold": "sans_bold", "serif": "sans",
                  "sans_bold": "serif_bold", "sans": "serif"}


def _find_font(kind, _seen=None):
    if kind in _FONT_PATH:
        return _FONT_PATH[kind]
    for p in FONT_CANDIDATES[kind]:
        path = p if os.path.isabs(p) else os.path.join(BASE_DIR, p)
        if os.path.exists(path):
            _FONT_PATH[kind] = path
            return path
    _seen = _seen or set()
    _seen.add(kind)
    fb = _FONT_FALLBACK.get(kind)
    if fb and fb not in _seen:
        return _find_font(fb, _seen)
    raise FileNotFoundError(
        "未找到中文字体。请安装 fonts-noto-cjk，或把 Noto CJK 字体放到 assets/fonts/。"
    )


def _load_font(path, size):
    """TTC 里优先选简体中文（SC/GB）字面，避免落到日文字形。"""
    first = None
    for idx in range(8):
        try:
            f = ImageFont.truetype(path, size, index=idx)
        except Exception:  # noqa: BLE001
            break
        if first is None:
            first = f
        try:
            name = " ".join(f.getname())
        except Exception:  # noqa: BLE001
            name = ""
        if re.search(r"\b(SC|GB|CN)\b|Simplified|YaHei|Songti", name, re.I):
            return f
    return first or ImageFont.truetype(path, size)


def font(kind, size):
    key = (kind, size)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    path = _find_font(kind)
    f = _load_font(path, size)
    _FONT_CACHE[key] = f
    return f


# ---------------------------------------------------------------- 文本 ----
_TOKEN_RE = re.compile(r"[A-Za-z0-9]+[A-Za-z0-9\.\-_/%:+,]*|\s+|.", re.S)


def text_w(draw, s, f):
    if not s:
        return 0
    return draw.textlength(s, font=f)


def wrap(draw, s, f, max_w, max_lines=None):
    """中英混排换行：中文按字断行，英文按词断行。"""
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    if not s:
        return []
    lines, cur = [], ""
    for tok in _TOKEN_RE.findall(s):
        if tok.isspace():
            if cur and not cur.endswith(" "):
                cur += " "
            continue
        cand = cur + tok
        if text_w(draw, cand.rstrip(), f) <= max_w or not cur.strip():
            cur = cand
        else:
            lines.append(cur.rstrip())
            cur = tok
            if max_lines and len(lines) >= max_lines:
                break
    if cur.strip() and (not max_lines or len(lines) < max_lines):
        lines.append(cur.rstrip())
    if max_lines and len(lines) > max_lines:
        lines = lines[:max_lines]
    return lines


def ellipsis(draw, s, f, max_w):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    if text_w(draw, s, f) <= max_w:
        return s
    out = ""
    for ch in s:
        if text_w(draw, out + ch + "…", f) > max_w:
            break
        out += ch
    return (out or s[:1]) + "…"


def draw_lines(draw, xy, lines, f, fill, lh=None, anchor="la"):
    x, y = xy
    lh = lh or int(f.size * 1.55)
    for line in lines:
        draw.text((x, y), line, font=f, fill=fill, anchor=anchor)
        y += lh
    return y


def draw_spaced(draw, xy, s, f, fill, spacing=3, anchor="la"):
    """英文小标题的加字距效果（支持左对齐 la / 居中 ma）。"""
    x, y = xy
    total = sum(text_w(draw, ch, f) for ch in s) + spacing * max(0, len(s) - 1)
    if anchor.endswith("a") and anchor.startswith("m"):
        x -= total / 2
        anchor = "la"
    for ch in s:
        draw.text((x, y), ch, font=f, fill=fill, anchor=anchor)
        x += text_w(draw, ch, f) + spacing


# ---------------------------------------------------------------- 图形 ----
def rounded(draw, box, r, fill=None, outline=None, width=1):
    draw.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=width)


def hline(draw, x1, x2, y, color=GOLD_PALE, width=2):
    draw.line((x1, y, x2, y), fill=color, width=width)


def diamond(draw, cx, cy, r, fill=GOLD):
    draw.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=fill)


def make_bg(w, h, seed):
    """米白纸面 + 淡金/淡蓝科技点阵与弧线。"""
    base = Image.new("RGB", (w, h), PAPER)
    d = ImageDraw.Draw(base)
    # 竖向柔和渐变
    for y in range(h):
        t = y / max(1, h - 1)
        c = tuple(int(PAPER[i] * (1 - t) + PAPER_2[i] * t) for i in range(3))
        d.line((0, y, w, y), fill=c)
    rnd = random.Random(seed)
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    # 点阵
    for _ in range(max(40, w * h // 26000)):
        x = rnd.randint(0, w)
        y = rnd.randint(0, h)
        r = rnd.choice([1, 1, 1, 2, 2, 3])
        col = GOLD if rnd.random() < 0.62 else NAVY
        a = rnd.randint(12, 34)
        od.ellipse((x - r, y - r, x + r, y + r), fill=col + (a,))
    # 细弧线
    for i in range(5):
        cx = rnd.choice([-60, w + 60, rnd.randint(0, w)])
        cy = rnd.randint(0, h)
        rad = rnd.randint(140, 420)
        box = (cx - rad, cy - rad, cx + rad, cy + rad)
        od.arc(box, rnd.randint(0, 90), rnd.randint(180, 330),
               fill=GOLD + (rnd.randint(12, 24),), width=1)
    # 连接线
    pts = [(rnd.randint(0, w), rnd.randint(0, h)) for _ in range(14)]
    for i, p in enumerate(pts[:-1]):
        if rnd.random() < 0.45:
            od.line((p[0], p[1], pts[i + 1][0], pts[i + 1][1]),
                    fill=GOLD + (16,), width=1)
    base = Image.alpha_composite(base.convert("RGBA"), overlay)
    return base.convert("RGB")


def robot_head(draw, cx, cy, s=1.0):
    """线描机器人头像，作为封面主视觉。"""
    navy = NAVY
    # 光环
    for r, a in [(170, 40), (205, 26), (242, 16)]:
        draw.ellipse((cx - r * s, cy - r * s, cx + r * s, cy + r * s),
                     outline=GOLD + (a,), width=2)
    # 天线
    draw.line((cx, cy - 120 * s, cx, cy - 165 * s), fill=navy, width=4)
    draw.ellipse((cx - 8 * s, cy - 177 * s, cx + 8 * s, cy - 161 * s), fill=GOLD)
    # 耳朵
    rounded(draw, (cx - 136 * s, cy - 34 * s, cx - 110 * s, cy + 34 * s), 10 * s,
            fill=NAVY, outline=None)
    rounded(draw, (cx + 110 * s, cy - 34 * s, cx + 136 * s, cy + 34 * s), 10 * s,
            fill=NAVY, outline=None)
    # 头部
    rounded(draw, (cx - 112 * s, cy - 118 * s, cx + 112 * s, cy + 104 * s), 52 * s,
            fill=(255, 255, 255), outline=navy, width=max(3, int(5 * s)))
    # 面屏
    rounded(draw, (cx - 86 * s, cy - 70 * s, cx + 86 * s, cy + 30 * s), 34 * s,
            fill=NAVY, outline=GOLD, width=max(2, int(2 * s)))
    # 眼睛
    draw.ellipse((cx - 50 * s, cy - 34 * s, cx - 22 * s, cy - 6 * s), fill=GOLD_L)
    draw.ellipse((cx + 22 * s, cy - 34 * s, cx + 50 * s, cy - 6 * s), fill=GOLD_L)
    # 嘴部栅格
    for i in range(3):
        x = cx - 28 * s + i * 28 * s
        draw.line((x, cy + 54 * s, x, cy + 78 * s), fill=GOLD, width=max(2, int(2 * s)))
    # 肩膀
    draw.arc((cx - 190 * s, cy + 110 * s, cx + 190 * s, cy + 430 * s),
             200, 340, fill=navy, width=max(3, int(3 * s)))
    # 电路点
    for dx, dy in [(-210, -10), (210, -10), (-185, 70), (185, 70)]:
        draw.line((cx + dx * s, cy + dy * s, cx + dx * 0.8 * s, cy + dy * s),
                  fill=GOLD, width=2)
        draw.ellipse((cx + dx * s - 3, cy + dy * s - 3,
                      cx + dx * s + 3, cy + dy * s + 3), fill=GOLD)


# ---------------------------------------------------------------- 数据 ----
def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_archive(date):
    path = os.path.join(ARCHIVE_DIR, f"{date}.json")
    if os.path.exists(path):
        return load_json(path)
    return None


def archive_dates():
    if not os.path.isdir(ARCHIVE_DIR):
        return []
    out = []
    for name in os.listdir(ARCHIVE_DIR):
        m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\.json", name)
        if m:
            out.append(m.group(1))
    return sorted(out)


def parse_date(s):
    return datetime.strptime(s[:10], "%Y-%m-%d").date()


def board_count(snap, key):
    try:
        return len(snap["boards"][key]["items"])
    except Exception:  # noqa: BLE001
        return 0


def all_board_items(snap):
    items = []
    for k in ["domestic", "overseas", "bigtech"]:
        items.extend((snap.get("boards", {}).get(k, {}) or {}).get("items", []) or [])
    return items


def norm_key(s):
    return re.sub(r"[\s\W_]+", "", str(s or ""))[:22]


def source_of(item):
    links = item.get("links") or []
    if links:
        return links[0].get("source") or ""
    return item.get("source") or ""


def dedupe_events(items):
    seen, out = set(), []
    for it in items:
        key = norm_key(it.get("event") or it.get("text") or it.get("title"))
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def _bigrams(s):
    s = re.sub(r"[\s\W_]+", "", str(s or ""))
    return {s[i:i + 2] for i in range(max(0, len(s) - 1))}


def title_sim(a, b):
    ua, ub = _bigrams(a), _bigrams(b)
    if not ua or not ub:
        return 0.0
    return len(ua & ub) / len(ua | ub)


def dedupe_similar(items, threshold=0.36):
    """按标题二元组相似度合并同一事件的不同写法，避免周报里重复刷屏。"""
    kept = []
    for it in items:
        title = it.get("event") or it.get("title") or it.get("text") or ""
        if len(re.sub(r"[\s\W_]+", "", title)) < 6:
            kept.append(it)
            continue
        if any(title_sim(title, k.get("event") or k.get("title") or k.get("text") or "") >= threshold
               for k in kept):
            continue
        kept.append(it)
    return kept


def week_bounds(day):
    """返回最近一个完整自然周（周一至周日）。"""
    if day.weekday() == 6:  # 周日当天视为本周完整
        end = day
    else:
        end = day - timedelta(days=day.weekday() + 1)
    return end - timedelta(days=6), end


def fmt_md(d):
    return d.strftime("%m.%d").replace("0", "", 1) if d.month < 10 else d.strftime("%m.%d")


def cn_date_label(d):
    return f"{d.year}年{d.month}月{d.day}日"


# ---------------------------------------------------------------- 组件 ----
class Canvas:
    def __init__(self, height, seed, poster=True):
        self.w = W
        self.h = height
        self.img = make_bg(W, height, seed)
        self.draw = ImageDraw.Draw(self.img, "RGBA")
        self.poster = poster
        self.margin = M

    def crop(self):
        return self.img.crop((0, 0, W, self.h))

    def header(self, kicker, right, y=66):
        d = self.draw
        d.text((M, y), kicker, font=font("sans_bold", 20), fill=GOLD, anchor="la")
        right_w = text_w(d, right, font("sans", 19))
        d.text((W - M - right_w, y + 1), right, font=font("sans", 19), fill=INK_3, anchor="la")
        hline(d, M, W - M, y + 43, GOLD_L, 2)
        diamond(d, W / 2, y + 43, 4, GOLD)
        return y + 74

    def title_block(self, title, en, sub=None, y=None):
        d = self.draw
        y = y or 170
        d.text((W / 2, y), title, font=font("serif_bold", 86), fill=NAVY, anchor="ma")
        draw_spaced(d, (W / 2 - 0, y + 116), en, font("sans", 18), GOLD, 5, "ma")
        if sub:
            d.text((W / 2, y + 154), sub, font=font("sans", 22), fill=INK_2, anchor="ma")
        return y

    def section(self, y, cn, en, num=None):
        d = self.draw
        diamond(d, M + 7, y + 17, 7, GOLD)
        x = M + 27
        if num:
            d.text((x, y), num, font=font("serif_bold", 30), fill=GOLD, anchor="la")
            x += text_w(d, num, font("serif_bold", 30)) + 16
        d.text((x, y - 2), cn, font=font("serif_bold", 34), fill=NAVY, anchor="la")
        tw = text_w(d, en, font("sans", 15))
        d.text((W - M - tw, y + 12), en, font=font("sans", 15), fill=INK_3, anchor="la")
        hline(d, M, W - M, y + 54, GOLD_PALE, 2)
        return y + 74

    def footer(self, y, lines, brand="国联民生研究所 · 汽车组"):
        d = self.draw
        hline(d, M, W - M, y, GOLD_L, 2)
        diamond(d, W / 2, y, 4, GOLD)
        yy = y + 18
        for i, line in enumerate(lines):
            f = font("sans", 18 if i < len(lines) - 1 else 16)
            c = INK_3 if i < len(lines) - 1 else INK_3
            d.text((W / 2, yy), line, font=f, fill=c, anchor="ma")
            yy += 30
        d.text((W / 2, yy + 6), brand, font=font("sans", 16), fill=GOLD, anchor="ma")
        return yy + 44



# ============================================================= 科技风周报主题 ===
TECH_BG_TOP = (5, 12, 28)
TECH_BG_BOT = (9, 28, 56)
TECH_CYAN = (34, 224, 255)
TECH_CYAN_D = (18, 140, 180)
TECH_BLUE = (52, 124, 255)
TECH_GOLD = (255, 196, 92)
TECH_TEXT = (234, 246, 255)
TECH_MUTED = (150, 178, 206)
TECH_DIM = (96, 128, 162)
TECH_CARD = (12, 32, 60)
TECH_CARD_L = (18, 44, 78)
TECH_LINE = (30, 96, 150)


def make_bg_tech(w, h, seed):
    """深空蓝渐变 + 透视网格 + 光点 + 弧线，作为科技风海报底图。"""
    base = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(base, "RGBA")
    for y in range(h):
        t = y / max(1, h - 1)
        c = tuple(int(TECH_BG_TOP[i] * (1 - t) + TECH_BG_BOT[i] * t) for i in range(3)) + (255,)
        d.line((0, y, w, y), fill=c)
    rnd = random.Random(seed)
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov, "RGBA")
    horizon = int(h * 0.16)
    for i in range(1, 17):
        yy = horizon + (h - horizon) * (i / 17.0) ** 1.7
        od.line((0, yy, w, yy), fill=TECH_CYAN + (16,), width=1)
    cx = w // 2
    for i in range(-10, 11):
        xb = cx + i * (w // 9)
        od.line((cx + i * 16, horizon, xb, h), fill=TECH_CYAN + (12,), width=1)
    for _ in range(max(70, w * h // 16000)):
        x = rnd.randint(0, w); y = rnd.randint(0, h)
        r = rnd.choice([1, 1, 1, 2])
        a = rnd.randint(28, 110)
        col = TECH_CYAN if rnd.random() < 0.72 else TECH_GOLD
        od.ellipse((x - r, y - r, x + r, y + r), fill=col + (a,))
    for _ in range(3):
        rad = rnd.randint(280, 620)
        ccx = rnd.choice([-120, w + 120])
        ccy = rnd.randint(int(h * 0.2), int(h * 0.8))
        od.arc((ccx - rad, ccy - rad, ccx + rad, ccy + rad),
               rnd.randint(200, 280), rnd.randint(300, 360),
               fill=TECH_CYAN + (22,), width=2)
    return Image.alpha_composite(base, ov)


def tech_glow_text(canvas, xy, text, f, color, anchor="la", blur=14, strength=130):
    g = Image.new("RGBA", canvas.img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(g, "RGBA")
    gd.text(xy, text, font=f, fill=color + (strength,), anchor=anchor)
    canvas.img = Image.alpha_composite(canvas.img, g.filter(ImageFilter.GaussianBlur(blur)))
    canvas.draw = ImageDraw.Draw(canvas.img, "RGBA")


def tech_diamond(draw, cx, cy, r, fill=TECH_CYAN):
    draw.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=fill)


def tech_bar(draw, x, y, w, h, ratio, color=TECH_CYAN):
    rounded(draw, (x, y, x + w, y + h), h / 2,
            fill=TECH_CARD_L + (255,), outline=TECH_LINE + (160,), width=1)
    fw = max(10, int(w * max(0.0, min(1.0, ratio))))
    if fw > 4:
        rounded(draw, (x, y, x + fw, y + h), h / 2, fill=color + (230,))


class TechCanvas:
    def __init__(self, height, seed):
        self.w = W
        self.h = height
        self.img = make_bg_tech(W, height, seed)
        self.draw = ImageDraw.Draw(self.img, "RGBA")
        self.margin = M

    def crop(self):
        return self.img.convert("RGB").crop((0, 0, W, self.h))

    def glow_line(self, y, color=TECH_CYAN, width=3, strength=85, x1=None, x2=None):
        x1 = M if x1 is None else x1
        x2 = W - M if x2 is None else x2
        g = Image.new("RGBA", self.img.size, (0, 0, 0, 0))
        gd = ImageDraw.Draw(g, "RGBA")
        gd.line((x1, y, x2, y), fill=color + (strength,), width=width + 4)
        self.img = Image.alpha_composite(self.img, g.filter(ImageFilter.GaussianBlur(7)))
        self.draw = ImageDraw.Draw(self.img, "RGBA")

    def header(self, kicker, right, y=64):
        d = self.draw
        d.text((M, y), kicker, font=font("sans_bold", 20), fill=TECH_CYAN, anchor="la")
        rw = text_w(d, right, font("sans", 19))
        d.text((W - M - rw, y + 1), right, font=font("sans", 19), fill=TECH_MUTED, anchor="la")
        self.glow_line(y + 42, TECH_CYAN_D, 3, 110)
        d = self.draw
        d.line((M, y + 42, W - M, y + 42), fill=TECH_CYAN + (150,), width=2)
        tech_diamond(d, W / 2, y + 42, 5, TECH_CYAN)
        return y + 72

    def section(self, y, cn, en):
        d = self.draw
        tech_diamond(d, M + 8, y + 16, 7, TECH_CYAN)
        d.text((M + 28, y - 2), cn, font=font("sans_bold", 32), fill=TECH_TEXT, anchor="la")
        tw = text_w(d, en, font("sans", 15))
        d.text((W - M - tw, y + 12), en, font=font("sans", 15), fill=TECH_DIM, anchor="la")
        self.glow_line(y + 52, TECH_CYAN_D, 2, 70)
        d = self.draw
        d.line((M, y + 52, W - M, y + 52), fill=TECH_LINE + (180,), width=2)
        return y + 72

    def footer(self, y, lines, brand="国联民生研究所 · 汽车组"):
        d = self.draw
        self.glow_line(y, TECH_CYAN_D, 2, 60)
        d = self.draw
        d.line((M, y, W - M, y), fill=TECH_LINE + (160,), width=2)
        yy = y + 18
        for line in lines:
            d.text((W / 2, yy), line, font=font("sans", 17), fill=TECH_DIM, anchor="ma")
            yy += 28
        d.text((W / 2, yy + 4), brand, font=font("sans", 16), fill=TECH_CYAN, anchor="ma")
        return yy + 40


def chip(draw, x, y, text, fg, bg, border, fs=18, padx=12, h=32):
    f = font("sans_bold", fs)
    w = text_w(draw, text, f) + padx * 2
    rounded(draw, (x, y, x + w, y + h), h / 2, fill=bg, outline=border, width=1)
    draw.text((x + padx, y + h / 2), text, font=f, fill=fg, anchor="la" if False else "lm")
    return w


def bar(draw, x, y, w, h, ratio, label, value, color=NAVY):
    rounded(draw, (x, y, x + w, y + h), h / 2, fill=(232, 225, 211))
    fw = max(8, int(w * max(0.0, min(1.0, ratio))))
    if fw > 4:
        rounded(draw, (x, y, x + fw, y + h), h / 2, fill=color)


def save_png(im, path, quantize=True):
    """平色海报用 256 色压缩；科技风含渐变与照片，走真彩保留质感。"""
    if quantize:
        im.convert("RGB").quantize(colors=256, method=Image.MEDIANCUT,
                                   dither=Image.NONE).save(path, "PNG", optimize=True)
    else:
        im.convert("RGB").save(path, "PNG", optimize=True)


# ---------------------------------------------------------------- 每日版 ----
def daily_assets(payload):
    rep = payload.get("report") or {}
    date = rep.get("date") or (payload.get("generated_at") or "")[:10]
    issue = rep.get("issue_no") or "—"
    date_label = rep.get("date_label") or date
    mainline = rep.get("mainline") or "暂无主线判断"
    top = dedupe_events(rep.get("top_news") or [])
    changes = dedupe_events(rep.get("key_changes") or [])
    signals = rep.get("signals") or []
    judgement = rep.get("judgement") or {}
    listed = rep.get("listed_companies") or []
    counts = {k: board_count(payload, k) for k in BOARD_NAMES}
    seg = Counter()
    for it in all_board_items(payload):
        name = it.get("segment") or "其他"
        if name != "其他":
            seg[name] += 1
    return {
        "date": date, "issue": issue, "date_label": date_label,
        "mainline": mainline, "top": top, "changes": changes,
        "signals": signals, "judgement": judgement, "listed": listed,
        "counts": counts, "segments": seg.most_common(8),
        "generated": payload.get("generated_label") or rep.get("generated_label") or "",
        "mode": rep.get("mode") or "",
        "stats": rep.get("stats") or {},
    }


def highlights(a, n=4):
    out = []
    for it in a["top"]:
        out.append({"title": it.get("event") or "", "text": it.get("impact") or it.get("detail") or "",
                    "meta": source_of(it), "date": (it.get("published") or "")[:10]})
    for it in a["changes"]:
        out.append({"title": it.get("text") or "", "text": "", "meta": "", "date": it.get("date") or ""})
    for it in a["signals"]:
        out.append({"title": it.get("text") or "", "text": it.get("tag") or "", "meta": "", "date": it.get("date") or ""})
    return dedupe_similar(out)[:n]


def daily_cover(a):
    H = 1640
    c = Canvas(H, seed=a["date"] or "daily")
    d = c.draw
    y = c.header("国联民生研究所 · 汽车组", "DAILY INSIGHT")
    # 标题
    d.text((W / 2, 168), "机器人产业日报", font=font("serif_bold", 96), fill=NAVY, anchor="ma")
    draw_spaced(d, (W / 2 - 0, 292), "ROBOTICS INDUSTRY DAILY", font("sans", 18), GOLD, 5, "ma")
    # 日期胶囊
    pill = f"{a['date'].replace('-', '.')}  {a['date_label'].split()[-1] if ' ' in a['date_label'] else ''}  ·  第 {a['issue']} 期"
    f = font("serif_bold", 30)
    pw = text_w(d, pill, f) + 56
    rounded(d, (W / 2 - pw / 2, 340, W / 2 + pw / 2, 396), 28,
            fill=None, outline=GOLD_L, width=2)
    d.text((W / 2, 368), pill, font=f, fill=NAVY_2, anchor="mm")
    # 机器人主视觉
    robot_head(d, W / 2, 642, 1.0)
    # 今日主线
    yd = 900
    diamond(d, M + 7, yd + 12, 6, GOLD)
    d.text((M + 24, yd), "今日主线", font=font("serif_bold", 30), fill=NAVY, anchor="la")
    d.text((W - M, yd + 9), "TODAY'S THESIS", font=font("sans", 14), fill=INK_3, anchor="ra")
    hline(d, M, W - M, yd + 46, GOLD_PALE, 2)
    body = wrap(d, a["mainline"], font("sans", 25), W - M * 2 - 26, max_lines=3)
    draw_lines(d, (M + 18, yd + 66), body, font("sans", 25), INK, 42)
    # 本期看点
    yk = 1112
    diamond(d, M + 7, yk + 12, 6, GOLD)
    d.text((M + 24, yk), "本期看点", font=font("serif_bold", 30), fill=NAVY, anchor="la")
    d.text((W - M, yk + 9), "HIGHLIGHTS", font=font("sans", 14), fill=INK_3, anchor="ra")
    hline(d, M, W - M, yk + 46, GOLD_PALE, 2)
    rows = highlights(a, 4)
    yy = yk + 62
    for i, it in enumerate(rows):
        num = f"{i + 1:02d}"
        d.text((M, yy), num, font=font("serif_bold", 30), fill=GOLD, anchor="la")
        d.text((M + 66, yy + 1), ellipsis(d, it["title"], font("sans_bold", 23), W - M * 2 - 190),
               font=font("sans_bold", 23), fill=INK, anchor="la")
        if it.get("meta"):
            mt = ellipsis(d, str(it["meta"]), font("sans", 16), 128)
            d.text((W - M, yy + 7), mt, font=font("sans", 16), fill=INK_3, anchor="ra")
        yy += 62
        if i < len(rows) - 1:
            hline(d, M + 66, W - M, yy - 18, (238, 232, 221), 1)
    c.footer(1490, [
        f"统计截至 {a['generated'] or a['date']} · 数据来自公开新闻与已认证公众号白名单",
        "本资料仅供交流参考，不构成投资建议",
    ])
    return c.crop()


def daily_highlights(a):
    c = Canvas(2600, seed=(a["date"] or "") + "h")
    d = c.draw
    y = c.header("ROBOTICS DAILY · 今日看点", a["date"].replace("-", "."))
    d.text((M, y + 8), "今日看点", font=font("serif_bold", 68), fill=NAVY, anchor="la")
    d.text((W - M, y + 40), "DAILY HIGHLIGHTS", font=font("sans", 16), fill=GOLD, anchor="ra")
    hline(d, M, W - M, y + 100, GOLD_L, 2)
    y += 136
    # 主线卡片
    fm = font("sans", 25)
    lines = wrap(d, a["mainline"], fm, W - M * 2 - 56)
    box_h = 76 + len(lines) * 40 + 34
    rounded(d, (M, y, W - M, y + box_h), 16, fill=(255, 253, 247), outline=GOLD_PALE, width=2)
    d.rectangle((M, y + 18, M + 5, y + box_h - 18), fill=GOLD)
    d.text((M + 30, y + 20), "今日主线", font=font("sans_bold", 19), fill=GOLD, anchor="la")
    draw_lines(d, (M + 30, y + 66), lines, fm, INK, 40)
    y += box_h + 44
    # 重点新闻
    y = c.section(y, "重点新闻", "TOP STORIES")
    items = a["top"][:5]
    if not items:
        d.text((M, y + 10), "暂无重点新闻", font=font("sans", 24), fill=INK_3, anchor="la")
        y += 70
    for i, it in enumerate(items):
        title = it.get("event") or ""
        impact = it.get("impact") or ""
        src = source_of(it)
        tf = font("sans_bold", 29)
        tlines = wrap(d, title, tf, W - M * 2 - 108, max_lines=3)
        imf = font("sans", 22)
        ilines = wrap(d, impact, imf, W - M * 2 - 108, max_lines=3) if impact else []
        ch = 32 + len(tlines) * 44 + (len(ilines) * 34 + 16 if ilines else 0) + 44
        rounded(d, (M, y, W - M, y + ch), 14, fill=WHITE, outline=(235, 228, 215), width=1)
        d.text((M + 28, y + 24), f"{i + 1:02d}", font=font("serif_bold", 40), fill=GOLD, anchor="la")
        yy = y + 26
        for line in tlines:
            d.text((M + 100, yy), line, font=tf, fill=INK, anchor="la")
            yy += 44
        if ilines:
            yy += 8
            for line in ilines:
                d.text((M + 100, yy), line, font=imf, fill=INK_2, anchor="la")
                yy += 34
        meta = " · ".join([x for x in [BOARD_NAMES.get(it.get("board"), ""), src] if x])
        if it.get("level") == "cross":
            meta += f" · 多家印证 {it.get('count') or ''} 家"
        d.text((W - M - 22, y + ch - 30), ellipsis(d, meta, font("sans", 16), 420),
               font=font("sans", 16), fill=INK_3, anchor="ra")
        y += ch + 18
    # 关键变化
    y += 12
    y = c.section(y, "关键变化", "KEY CHANGES")
    changes = a["changes"][:6]
    if not changes:
        d.text((M, y + 10), "暂无关键变化", font=font("sans", 24), fill=INK_3, anchor="la")
        y += 60
    for it in changes:
        date = str(it.get("date") or "")[5:]
        d.text((M, y + 2), date, font=font("sans_bold", 18), fill=GOLD, anchor="la")
        tp = wrap(d, it.get("text") or "", font("sans", 23), W - M * 2 - 96, max_lines=2)
        yy = y
        for line in tp:
            d.text((M + 96, yy), line, font=font("sans", 23), fill=INK, anchor="la")
            yy += 36
        y = max(y + 40, yy) + 16
        hline(d, M, W - M, y - 8, (238, 232, 221), 1)
    y += 8
    # 信号
    y = c.section(y, "值得跟踪", "SIGNALS")
    sigs = a["signals"][:5]
    if not sigs:
        d.text((M, y + 8), "暂无可量化的跟踪信号，继续观察订单、量产与政策进展。",
               font=font("sans", 22), fill=INK_2, anchor="la")
        y += 60
    for it in sigs:
        tag = it.get("tag") or "信号"
        tw = chip(d, M, y, tag, GOLD, (250, 245, 233), GOLD_L, 17, 12, 30)
        tp = wrap(d, it.get("text") or "", font("sans", 22), W - M * 2 - tw - 24, max_lines=2)
        yy = y + 1
        for line in tp:
            d.text((M + tw + 18, yy), line, font=font("sans", 22), fill=INK, anchor="la")
            yy += 33
        y = max(y + 34, yy) + 18
    y += 6
    y = c.footer(y + 10, [
        f"统计截至 {a['generated'] or a['date']} · 重点与信号均取自本轮真实条目",
        "本资料仅供交流参考，不构成投资建议",
    ])
    c.h = min(c.h, y + 20)
    return c.crop()


def daily_market(a):
    c = Canvas(2600, seed=(a["date"] or "") + "m")
    d = c.draw
    y = c.header("ROBOTICS DAILY · 市场映射", a["date"].replace("-", "."))
    d.text((M, y + 8), "板块与产业链", font=font("serif_bold", 68), fill=NAVY, anchor="la")
    d.text((W - M, y + 40), "MARKET MAP", font=font("sans", 16), fill=GOLD, anchor="ra")
    hline(d, M, W - M, y + 100, GOLD_L, 2)
    y += 140
    # 板块分布
    y = c.section(y, "板块分布", "BY BOARD")
    total = max(1, sum(a["counts"].values()))
    for k, name in BOARD_NAMES.items():
        v = a["counts"].get(k, 0)
        d.text((M, y + 2), name, font=font("sans_bold", 22), fill=NAVY, anchor="la")
        d.text((W - M, y + 2), f"{v} 条", font=font("sans_bold", 22), fill=INK_2, anchor="ra")
        bar(d, M, y + 40, W - M * 2, 20, v / total, name, v)
        y += 82
    y += 10
    # 产业链环节
    y = c.section(y, "产业链环节", "VALUE CHAIN")
    segs = a["segments"] or [("暂无环节标注", 0)]
    mx = max(1, max(v for _, v in segs))
    for name, v in segs[:8]:
        d.text((M, y + 1), name, font=font("sans", 21), fill=INK, anchor="la")
        d.text((W - M, y + 1), str(v), font=font("sans_bold", 20), fill=GOLD, anchor="ra")
        bar(d, M, y + 36, W - M * 2, 14, v / mx, name, v, NAVY_2)
        y += 66
    y += 8
    # 利好利空
    y = c.section(y, "方向判断", "DIRECTION")
    jsum = (a["judgement"] or {}).get("summary") or "暂无明确方向性信号。"
    lines = wrap(d, jsum, font("sans", 23), W - M * 2 - 40)
    box_h = len(lines) * 36 + 40
    rounded(d, (M, y, W - M, y + box_h), 14, fill=(255, 253, 247), outline=GOLD_PALE, width=2)
    draw_lines(d, (M + 20, y + 20), lines, font("sans", 23), INK, 36)
    y += box_h + 16
    for it in (a["judgement"] or {}).get("items", [])[:5]:
        direction = it.get("direction") or "中性"
        col = DIR_COLOR.get(direction, GRAY)
        cw = chip(d, M, y + 2, direction, WHITE, col, col, 17, 12, 30)
        d.text((M + cw + 14, y + 4), f"· {it.get('segment') or ''}",
               font=font("sans_bold", 21), fill=NAVY, anchor="la")
        lg = wrap(d, it.get("logic") or "", font("sans", 20), W - M * 2 - 30, max_lines=2)
        yy = y + 42
        for line in lg:
            d.text((M + 2, yy), line, font=font("sans", 20), fill=INK_2, anchor="la")
            yy += 31
        y = yy + 12
    y += 10
    # 上市公司
    y = c.section(y, "受影响上市公司", "LISTED COMPANIES")
    comps = a["listed"][:8]
    if not comps:
        d.text((M, y + 8), "暂无匹配到白名单内的上市公司。", font=font("sans", 22), fill=INK_3, anchor="la")
        y += 60
    colw = (W - M * 2 - 18) // 2
    for i, co in enumerate(comps):
        col = i % 2
        row = i // 2
        x = M + col * (colw + 18)
        yy = y + row * 104
        rounded(d, (x, yy, x + colw, yy + 92), 12, fill=WHITE, outline=(235, 228, 215), width=1)
        d.text((x + 18, yy + 14), ellipsis(d, co.get("name") or "", font("sans_bold", 25), colw - 90),
               font=font("sans_bold", 25), fill=NAVY, anchor="la")
        d.text((x + 18, yy + 50), str(co.get("code") or ""), font=font("sans", 16), fill=INK_3, anchor="la")
        d.text((x + 18, yy + 72), str(co.get("segment") or ""), font=font("sans", 15), fill=GOLD, anchor="la")
        dr = co.get("direction") or "中性"
        chip(d, x + colw - 72, yy + 12, dr, WHITE, DIR_COLOR.get(dr, GRAY), DIR_COLOR.get(dr, GRAY), 15, 10, 26)
    if comps:
        y += ((len(comps) + 1) // 2) * 104 + 4
    y = c.footer(y + 16, [
        f"数据截至 {a['generated'] or a['date']} · 公司来自已核验白名单",
        "方向与影响程度为公开新闻研判，不构成投资建议",
    ])
    c.h = min(c.h, y + 20)
    return c.crop()


def build_daily(payload, out_root):
    a = daily_assets(payload)
    date = a["date"]
    if not date:
        raise ValueError("data.json 缺少 report.date，无法生成每日海报")
    out_dir = os.path.join(out_root, "daily", date)
    os.makedirs(out_dir, exist_ok=True)
    imgs = [
        ("01-cover.png", "封面 · 今日主线与看点", daily_cover(a)),
        ("02-highlights.png", "看点 · 重点新闻与关键变化", daily_highlights(a)),
        ("03-market.png", "数据 · 板块、产业链与上市公司", daily_market(a)),
    ]
    files = []
    for name, title, im in imgs:
        save_png(im, os.path.join(out_dir, name), quantize=False)
        files.append({"file": f"daily/{date}/{name}", "title": title, "kind": "daily"})
    meta = {
        "kind": "daily", "date": date, "key": date,
        "label": f"{a['date_label']} · 第 {a['issue']} 期",
        "range": date, "summary": a["mainline"],
        "counts": a["counts"], "issue_no": a["issue"],
        "generated_at": datetime.now(CST).isoformat(timespec="seconds"),
        "images": files,
    }
    with open(os.path.join(out_dir, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print(f"      每日海报：{out_dir}（3 张）")
    return meta


# ---------------------------------------------------------------- 每周版 ----
def collect_week(week_end):
    start = week_end - timedelta(days=6)
    snaps, events, listed, seg, counts, per_day, mains = [], [], {}, Counter(), Counter(), [], []
    for ds in archive_dates():
        day = parse_date(ds)
        if not (start <= day <= week_end):
            continue
        snap = load_archive(ds)
        if not snap:
            continue
        snaps.append((day, snap))
        rep = snap.get("report") or {}
        if rep.get("mainline"):
            mains.append((day, rep["mainline"]))
        for it in rep.get("top_news") or []:
            events.append({
                "date": (it.get("published") or ds)[:10],
                "event": it.get("event") or "",
                "impact": it.get("impact") or it.get("detail") or "",
                "source": source_of(it), "level": it.get("level") or "",
                "count": it.get("count") or 1,
            })
        for it in rep.get("key_changes") or []:
            events.append({
                "date": it.get("date") or ds, "event": it.get("text") or "",
                "impact": "", "source": "", "level": it.get("level") or "",
                "count": it.get("count") or 1,
            })
        for it in rep.get("listed_companies") or []:
            code = it.get("code") or it.get("name") or ""
            if code and code not in listed:
                listed[code] = it
        for k in BOARD_NAMES:
            v = board_count(snap, k)
            counts[k] += v
        per_day.append((ds, sum(board_count(snap, k) for k in BOARD_NAMES)))
        for it in all_board_items(snap):
            name = it.get("segment") or "其他"
            if name != "其他":
                seg[name] += 1
    events = dedupe_similar(dedupe_events(events))
    events.sort(key=lambda e: e.get("date") or "", reverse=True)
    iso = start.isocalendar()
    key = f"{iso[0]}-W{iso[1]:02d}"
    return {
        "key": key, "start": start, "end": week_end, "snaps": snaps,
        "events": events, "listed": list(listed.values()),
        "segments": seg.most_common(8), "counts": counts,
        "per_day": per_day, "mains": mains,
    }


def weekly_cover(w):
    H = 2080
    c = TechCanvas(H, seed=w["key"])
    d = c.draw
    c.header("国联民生研究所 · 汽车组", "WEEKLY INSIGHT")
    d = c.draw
    title = "机器人产业周报"
    tf = font("sans_bold", 94)
    tech_glow_text(c, (W / 2, 172), title, tf, TECH_CYAN, anchor="ma", blur=10, strength=90)
    d = c.draw
    d.text((W / 2, 172), title, font=tf, fill=TECH_TEXT, anchor="ma")
    draw_spaced(d, (W / 2, 296), "ROBOTICS WEEKLY", font("sans", 18), TECH_TEXT, 8, "ma")
    rng = f"{w['start'].strftime('%Y.%m.%d')} — {w['end'].strftime('%m.%d')}  ·  第 {int(w['key'][-2:])} 周"
    rf = font("sans_bold", 27)
    pw = text_w(d, rng, rf) + 64
    rounded(d, (W / 2 - pw / 2, 322, W / 2 + pw / 2, 384), 31,
            fill=TECH_CARD + (210,), outline=TECH_CYAN + (190,), width=2)
    d.text((W / 2, 353), rng, font=rf, fill=TECH_CYAN, anchor="mm")

    hero = os.path.join(BASE_DIR, "assets", "robot_hero.png")
    if os.path.exists(hero):
        him = Image.open(hero).convert("RGBA")
        iw = 660
        ih = int(him.height * iw / him.width)
        him = him.resize((iw, ih), Image.LANCZOS)
        hx = (W - iw) // 2
        hy = 410
        layer = Image.new("RGBA", c.img.size, (0, 0, 0, 0))
        layer.alpha_composite(him, (hx, hy))
        c.img = Image.alpha_composite(c.img, layer)
        c.draw = ImageDraw.Draw(c.img, "RGBA")
        d = c.draw
        d.rectangle((hx, hy, hx + iw, hy + ih), outline=TECH_CYAN + (70,), width=2)
        d.text((W - M, hy + ih - 26), "EMBODIED AI", font=font("sans", 15),
               fill=TECH_CYAN + (200,), anchor="ra")

    yd = 1360
    tech_diamond(d, M + 8, yd + 14, 7, TECH_CYAN)
    d.text((M + 28, yd - 2), "本周焦点", font=font("sans_bold", 32), fill=TECH_TEXT, anchor="la")
    d.text((W - M, yd + 10), "WEEKLY FOCUS", font=font("sans", 14), fill=TECH_DIM, anchor="ra")
    c.glow_line(yd + 52, TECH_CYAN_D, 2, 70)
    d = c.draw
    d.line((M, yd + 52, W - M, yd + 52), fill=TECH_LINE + (180,), width=2)
    focus = w["events"][0]["event"] if w["events"] else "本周暂无重点事件"
    body = wrap(d, focus, font("sans", 27), W - M * 2 - 40, max_lines=2)
    fh = 44 + len(body) * 42 + 20
    rounded(d, (M, yd + 70, W - M, yd + 70 + fh), 14,
            fill=TECH_CARD + (190,), outline=TECH_LINE + (150,), width=1)
    d.rectangle((M, yd + 84, M + 6, yd + 70 + fh - 14), fill=TECH_CYAN)
    draw_lines(d, (M + 28, yd + 70 + 24), body, font("sans", 27), TECH_TEXT, 42)

    yk = yd + 70 + fh + 52
    tech_diamond(d, M + 8, yk + 14, 7, TECH_CYAN)
    d.text((M + 28, yk - 2), "本周看点", font=font("sans_bold", 32), fill=TECH_TEXT, anchor="la")
    d.text((W - M, yk + 10), "TOP 4", font=font("sans", 14), fill=TECH_DIM, anchor="ra")
    c.glow_line(yk + 52, TECH_CYAN_D, 2, 70)
    d = c.draw
    d.line((M, yk + 52, W - M, yk + 52), fill=TECH_LINE + (180,), width=2)
    yy = yk + 72
    for i, it in enumerate(w["events"][:4]):
        if i % 2 == 0:
            rounded(d, (M - 8, yy - 8, W - M + 8, yy + 54), 10, fill=TECH_CARD + (90,))
        d.text((M + 8, yy), f"{i + 1:02d}", font=font("sans_bold", 30), fill=TECH_CYAN, anchor="la")
        d.text((M + 78, yy + 2),
               ellipsis(d, it["event"], font("sans_bold", 23), W - M * 2 - 170),
               font=font("sans_bold", 23), fill=TECH_TEXT, anchor="la")
        d.text((W - M - 6, yy + 8), it.get("date", "")[5:], font=font("sans", 16),
               fill=TECH_MUTED, anchor="ra")
        yy += 62
    c.footer(H - 92, [
        f"统计区间 {w['start'].strftime('%Y.%m.%d')} — {w['end'].strftime('%Y.%m.%d')} · 覆盖 {len(w['snaps'])} 期日报",
        "本资料仅供交流参考，不构成投资建议",
    ])
    return c.crop()


def weekly_highlights(w):
    c = TechCanvas(2900, seed=w["key"] + "h")
    d = c.draw
    y = c.header("ROBOTICS WEEKLY · 一周要闻",
                 f"{w['start'].strftime('%m.%d')}—{w['end'].strftime('%m.%d')}")
    d = c.draw
    d.text((M, y + 8), "一周要闻", font=font("sans_bold", 66), fill=TECH_TEXT, anchor="la")
    d.text((W - M, y + 40), "WEEKLY BRIEF", font=font("sans", 16), fill=TECH_CYAN, anchor="ra")
    c.glow_line(y + 100, TECH_CYAN_D, 2, 60)
    d = c.draw
    d.line((M, y + 100, W - M, y + 100), fill=TECH_LINE + (180,), width=2)
    y += 136
    mainline = w["mains"][-1][1] if w["mains"] else "本周暂无主线判断"
    lines = wrap(d, mainline, font("sans", 25), W - M * 2 - 56)
    bh = 76 + len(lines) * 40 + 34
    rounded(d, (M, y, W - M, y + bh), 16, fill=TECH_CARD + (210,),
            outline=TECH_LINE + (170,), width=1)
    d.rectangle((M, y + 18, M + 6, y + bh - 18), fill=TECH_CYAN)
    d.text((M + 30, y + 20), "本周主线", font=font("sans_bold", 19), fill=TECH_CYAN, anchor="la")
    draw_lines(d, (M + 30, y + 66), lines, font("sans", 25), TECH_TEXT, 40)
    y += bh + 44
    y = c.section(y, "本周要闻", "TOP EVENTS")
    d = c.draw
    events = w["events"][:7]
    if not events:
        d.text((M, y + 8), "本周暂无入库要闻。", font=font("sans", 24), fill=TECH_MUTED, anchor="la")
        y += 60
    for i, it in enumerate(events):
        tf = font("sans_bold", 27)
        tlines = wrap(d, it["event"], tf, W - M * 2 - 108, max_lines=3)
        imf = font("sans", 21)
        ilines = wrap(d, it.get("impact") or "", imf, W - M * 2 - 108, max_lines=2)
        ch = 30 + len(tlines) * 40 + (len(ilines) * 32 + 12 if ilines else 0) + 38
        rounded(d, (M, y, W - M, y + ch), 14, fill=TECH_CARD + (175,),
                outline=TECH_LINE + (150,), width=1)
        d.rectangle((M, y + 14, M + 4, y + ch - 14), fill=TECH_CYAN + (200,))
        d.text((M + 26, y + 20), f"{i + 1:02d}", font=font("sans_bold", 36), fill=TECH_CYAN, anchor="la")
        yy = y + 22
        for line in tlines:
            d.text((M + 96, yy), line, font=tf, fill=TECH_TEXT, anchor="la")
            yy += 40
        if ilines:
            yy += 6
            for line in ilines:
                d.text((M + 96, yy), line, font=imf, fill=TECH_MUTED, anchor="la")
                yy += 32
        meta = " · ".join([x for x in [it.get("date", "")[5:], it.get("source") or ""] if x])
        if it.get("level") == "cross":
            meta += f" · 多家印证 {it.get('count') or ''} 家"
        d.text((W - M - 20, y + ch - 28), ellipsis(d, meta, font("sans", 16), 460),
               font=font("sans", 16), fill=TECH_DIM, anchor="ra")
        y += ch + 16
    y += 8
    c.footer(y + 10, [
        f"统计区间 {w['start'].strftime('%Y.%m.%d')} — {w['end'].strftime('%Y.%m.%d')} · 覆盖 {len(w['snaps'])} 期日报",
        "本资料仅供交流参考，不构成投资建议",
    ])
    c.h = min(c.h, y + 20)
    return c.crop()


def weekly_market(w):
    c = TechCanvas(2900, seed=w["key"] + "m")
    d = c.draw
    y = c.header("ROBOTICS WEEKLY · 本周数据",
                 f"{w['start'].strftime('%m.%d')}—{w['end'].strftime('%m.%d')}")
    d = c.draw
    d.text((M, y + 8), "本周数据", font=font("sans_bold", 66), fill=TECH_TEXT, anchor="la")
    d.text((W - M, y + 40), "WEEKLY DATA", font=font("sans", 16), fill=TECH_CYAN, anchor="ra")
    c.glow_line(y + 100, TECH_CYAN_D, 2, 60)
    d = c.draw
    d.line((M, y + 100, W - M, y + 100), fill=TECH_LINE + (180,), width=2)
    y += 140

    y = c.section(y, "每日入库", "DAILY VOLUME")
    d = c.draw
    days = w["per_day"]
    if days:
        mx = max(1, max(v for _, v in days))
        n = len(days)
        gap = 18
        bw = int((W - M * 2 - gap * (n - 1)) / n)
        base = y + 180
        for i, (ds, v) in enumerate(days):
            x = M + i * (bw + gap)
            hh = int(150 * v / mx)
            rounded(d, (x, base - hh, x + bw, base), 8, fill=TECH_CYAN + (210,))
            d.line((x + 2, base - hh, x + bw - 2, base - hh), fill=TECH_TEXT + (220,), width=3)
            d.text((x + bw / 2, base + 12), ds[5:].replace("-", "/"),
                   font=font("sans", 16), fill=TECH_MUTED, anchor="ma")
            d.text((x + bw / 2, base - hh - 34), str(v),
                   font=font("sans_bold", 19), fill=TECH_TEXT, anchor="ma")
        y = base + 56

    y = c.section(y, "板块累计", "BY BOARD")
    d = c.draw
    total = max(1, sum(w["counts"].values()))
    for k, name in BOARD_NAMES.items():
        v = w["counts"].get(k, 0)
        d.text((M, y + 2), name, font=font("sans_bold", 22), fill=TECH_TEXT, anchor="la")
        d.text((W - M, y + 2), f"{v} 条", font=font("sans_bold", 22), fill=TECH_CYAN, anchor="ra")
        tech_bar(d, M, y + 40, W - M * 2, 20, v / total, TECH_CYAN)
        y += 82
    y += 10

    y = c.section(y, "产业链环节", "VALUE CHAIN")
    d = c.draw
    segs = w["segments"] or [("暂无环节标注", 0)]
    mx = max(1, max(v for _, v in segs))
    for name, v in segs[:8]:
        d.text((M, y + 1), name, font=font("sans", 21), fill=TECH_TEXT, anchor="la")
        d.text((W - M, y + 1), str(v), font=font("sans_bold", 20), fill=TECH_CYAN, anchor="ra")
        tech_bar(d, M, y + 36, W - M * 2, 14, v / mx, TECH_BLUE)
        y += 66
    y += 8

    y = c.section(y, "本周公司", "COMPANIES")
    d = c.draw
    comps = w["listed"][:10]
    if not comps:
        d.text((M, y + 8), "本周暂无可核验的上市公司映射。", font=font("sans", 22), fill=TECH_MUTED, anchor="la")
        y += 60
    colw = (W - M * 2 - 18) // 2
    for i, co in enumerate(comps):
        col = i % 2
        row = i // 2
        x = M + col * (colw + 18)
        yy = y + row * 104
        rounded(d, (x, yy, x + colw, yy + 92), 12, fill=TECH_CARD + (190,),
                outline=TECH_LINE + (150,), width=1)
        d.text((x + 18, yy + 14),
               ellipsis(d, co.get("name") or "", font("sans_bold", 25), colw - 90),
               font=font("sans_bold", 25), fill=TECH_TEXT, anchor="la")
        d.text((x + 18, yy + 50), str(co.get("code") or ""), font=font("sans", 16), fill=TECH_MUTED, anchor="la")
        d.text((x + 18, yy + 72), str(co.get("segment") or ""), font=font("sans", 15), fill=TECH_CYAN, anchor="la")
        dr = co.get("direction") or "中性"
        chip(d, x + colw - 72, yy + 12, dr, WHITE, DIR_COLOR.get(dr, GRAY), DIR_COLOR.get(dr, GRAY), 15, 10, 26)
    if comps:
        y += ((len(comps) + 1) // 2) * 104 + 4
    c.footer(y + 16, [
        f"统计区间 {w['start'].strftime('%Y.%m.%d')} — {w['end'].strftime('%Y.%m.%d')}",
        "本资料仅供交流参考，不构成投资建议",
    ])
    c.h = min(c.h, y + 20)
    return c.crop()


def build_weekly(week_end, out_root):
    w = collect_week(week_end)
    if not w["snaps"]:
        print(f"      每周海报：{w['start']} — {w['end']} 无归档数据，跳过")
        return None
    out_dir = os.path.join(out_root, "weekly", w["key"])
    os.makedirs(out_dir, exist_ok=True)
    imgs = [
        ("01-cover.png", "封面 · 本周焦点与看点", weekly_cover(w)),
        ("02-highlights.png", "要闻 · 本周主线与重点事件", weekly_highlights(w)),
        ("03-market.png", "数据 · 每日入库与产业链", weekly_market(w)),
    ]
    files = []
    for name, title, im in imgs:
        save_png(im, os.path.join(out_dir, name), quantize=False)
        files.append({"file": f"weekly/{w['key']}/{name}", "title": title, "kind": "weekly"})
    rng = f"{w['start'].strftime('%Y.%m.%d')} — {w['end'].strftime('%Y.%m.%d')}"
    focus = w["events"][0]["event"] if w["events"] else "本周暂无重点事件"
    meta = {
        "kind": "weekly", "date": w["end"].isoformat(), "key": w["key"],
        "label": f"{w['start'].strftime('%Y年%m月%d日')} — {w['end'].strftime('%m月%d日')} · 第 {int(w['key'][-2:])} 周",
        "range": rng, "summary": focus, "counts": dict(w["counts"]),
        "generated_at": datetime.now(CST).isoformat(timespec="seconds"),
        "images": files,
    }
    with open(os.path.join(out_dir, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print(f"      每周海报：{out_dir}（3 张，覆盖 {len(w['snaps'])} 期）")
    return meta


# ---------------------------------------------------------------- 索引 ----
def rebuild_manifest(out_root):
    items = {"daily": [], "weekly": []}
    for kind in ["daily", "weekly"]:
        root = os.path.join(out_root, kind)
        if not os.path.isdir(root):
            continue
        for name in sorted(os.listdir(root), reverse=True):
            mp = os.path.join(root, name, "meta.json")
            if os.path.exists(mp):
                try:
                    items[kind].append(load_json(mp))
                except Exception:  # noqa: BLE001
                    pass
    manifest = {
        "generated_at": datetime.now(CST).isoformat(timespec="seconds"),
        "latest_daily": items["daily"][0]["key"] if items["daily"] else "",
        "latest_weekly": items["weekly"][0]["key"] if items["weekly"] else "",
        "daily": items["daily"],
        "weekly": items["weekly"],
    }
    os.makedirs(out_root, exist_ok=True)
    with open(os.path.join(out_root, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    with open(os.path.join(out_root, "manifest.js"), "w", encoding="utf-8") as f:
        f.write("window.ROBOT_POSTERS = ")
        json.dump(manifest, f, ensure_ascii=False)
        f.write(";\n")
    return manifest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="生成每日 + 每周")
    ap.add_argument("--daily", action="store_true", help="生成每日海报")
    ap.add_argument("--weekly", action="store_true", help="生成每周海报")
    ap.add_argument("--date", default=None, help="以指定日期为准（YYYY-MM-DD），默认最新 data.json")
    ap.add_argument("--out", default=POSTER_DIR, help="输出目录（默认 posters/）")
    args = ap.parse_args()
    if not (args.all or args.daily or args.weekly):
        args.all = True

    payload = load_json(DATA_JSON)
    rep_date = args.date or (payload.get("report") or {}).get("date") \
        or (payload.get("generated_at") or "")[:10]
    if not rep_date:
        raise SystemExit("data.json 缺少日期，无法生成海报")
    day = parse_date(rep_date)
    print(f"[海报] 基准日期 {day}，输出 {args.out}", flush=True)

    if args.all or args.daily:
        build_daily(payload, args.out)
    if args.all or args.weekly:
        end = day if day.weekday() == 6 else day - timedelta(days=day.weekday() + 1)
        # 指定日期时按该日期所在完整周；否则取最近一个完整自然周
        build_weekly(end, args.out)
    manifest = rebuild_manifest(args.out)
    print(f"[海报] 完成：每日 {len(manifest['daily'])} 期，每周 {len(manifest['weekly'])} 期", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print(f"[海报] 生成失败：{type(e).__name__}: {e}", file=sys.stderr)
        raise
