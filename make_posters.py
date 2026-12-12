#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
科技画报生成器（每日 / 每周，五页一套）
--------------------------------
只读取仓库内的真实数据，不联网、不调用模型：
  - 每日版：data.json（最新一期日报 + 四个板块）
  - 每周版：archive/YYYY-MM-DD.json（最近一个完整自然周，周一至周日）

输出：
  posters/daily/YYYY-MM-DD/01-cover.png … 05-market.png / meta.json
  posters/weekly/YYYY-Www/01-cover.png … 05-market.png / meta.json
  posters/manifest.json / posters/manifest.js

视觉：白底科技网格 + 品牌蓝/电光青/红色强调；封面使用 assets/robot_hero_light.png
（宇树 H2-X 真实素材）。字体优先微软雅黑，缺失时降级 Noto Sans CJK。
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
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/msyhbd.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.otf",
        "assets/fonts/msyhbd.ttc",
        "assets/fonts/NotoSansCJK-Bold.ttc",
    ],
    "serif": [
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/msyh.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.otf",
        "assets/fonts/msyh.ttc",
        "assets/fonts/NotoSansCJK-Regular.ttc",
    ],
    "sans_bold": [
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/msyhbd.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.otf",
        "assets/fonts/msyhbd.ttc",
        "assets/fonts/NotoSansCJK-Bold.ttc",
    ],
    "sans": [
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/msyh.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.otf",
        "assets/fonts/msyh.ttc",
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



# ========================================================= 研报风周报主题 ===
# 版式参考：券商「物理AI周报」——浅色纸面 + 深海军蓝衬线标题 + 金色点缀 + 编号看点卡片。
# 不展示任何“入库 X 条 / 通道 X/N”等计数：抓取覆盖有限，这类数字不可当作全网统计。
PAPER_W = (255, 255, 255)
PAPER_W2 = (245, 250, 255)
NAVY_R = (9, 22, 40)
NAVY_R2 = (17, 46, 82)
GOLD_R = (0, 122, 204)
GOLD_RL = (184, 216, 242)
INK_R = (18, 28, 42)
INK_R2 = (70, 86, 105)
INK_R3 = (132, 146, 162)
BLUE_R = (0, 158, 226)
PALE_BLUE = (232, 244, 255)
PALE_GOLD = (232, 244, 255)
LINE_R = (219, 231, 244)
WHITE_R = (255, 255, 255)
ACCENT_R = (216, 58, 44)


def make_bg_paper(w, h, seed):
    """白色科技底：极细蓝色网格 + 冷光晕 + 稀疏像素点，保持简洁留白。"""
    base = Image.new("RGBA", (w, h), PAPER_W + (255,))
    d = ImageDraw.Draw(base, "RGBA")
    for y in range(h):
        t = y / max(1, h - 1)
        c = tuple(int(PAPER_W[i] * (1 - t) + PAPER_W2[i] * t) for i in range(3)) + (255,)
        d.line((0, y, w, y), fill=c)
    # 科技网格
    step = 36
    for x in range(0, w + step, step):
        d.line((x, 0, x, h), fill=(231, 240, 250, 150), width=1)
    for y in range(0, h + step, step):
        d.line((0, y, w, y), fill=(231, 240, 250, 150), width=1)
    rnd = random.Random(seed)
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov, "RGBA")
    for cx, cy, col in [(int(w * 0.86), int(h * 0.12), BLUE_R),
                        (int(w * 0.08), int(h * 0.2), GOLD_R),
                        (int(w * 0.9), int(h * 0.8), BLUE_R)]:
        for r in range(220, 30, -24):
            od.ellipse((cx - r, cy - r, cx + r, cy + r), fill=col + (3,))
    for _ in range(max(40, w * h // 32000)):
        x = rnd.randint(0, w); y = rnd.randint(0, h)
        r = rnd.choice([1, 1, 2])
        col = GOLD_R if rnd.random() < 0.6 else BLUE_R
        od.ellipse((x - r, y - r, x + r, y + r), fill=col + (rnd.randint(10, 26),))
    return Image.alpha_composite(base, ov)


def gold_line(draw, x1, x2, y, color=GOLD_RL, width=2):
    draw.line((x1, y, x2, y), fill=color, width=width)


def rchip(draw, x, y, text, fg, bg, border, fs=18, padx=12, h=32):
    f = font("sans_bold", fs)
    w = text_w(draw, text, f) + padx * 2
    rounded(draw, (x, y, x + w, y + h), h / 2, fill=bg, outline=border, width=1)
    draw.text((x + padx, y + h / 2), text, font=f, fill=fg, anchor="lm")
    return w


class PaperCanvas:
    def __init__(self, height, seed):
        self.w = W
        self.h = height
        self.img = make_bg_paper(W, height, seed)
        self.draw = ImageDraw.Draw(self.img, "RGBA")
        self.margin = M

    def crop(self):
        return self.img.convert("RGB").crop((0, 0, W, self.h))

    def header(self, kicker, right, y=64):
        d = self.draw
        d.text((M, y), kicker, font=font("sans_bold", 20), fill=NAVY_R, anchor="la")
        rw = text_w(d, right, font("sans", 18))
        d.text((W - M - rw, y + 1), right, font=font("sans", 18), fill=GOLD_R, anchor="la")
        gold_line(d, M, W - M, y + 42, NAVY_R, 2)
        gold_line(d, M, W / 2 - 10, y + 45, GOLD_R, 2)
        diamond(d, W / 2, y + 43, 4, GOLD_R)
        return y + 72

    def section(self, y, cn, en, num=None):
        d = self.draw
        diamond(d, M + 7, y + 16, 7, GOLD_R)
        x = M + 26
        if num:
            d.text((x, y), num, font=font("serif_bold", 28), fill=GOLD_R, anchor="la")
            x += text_w(d, num, font("serif_bold", 28)) + 14
        d.text((x, y - 2), cn, font=font("serif_bold", 32), fill=NAVY_R, anchor="la")
        tw = text_w(d, en, font("sans", 14))
        d.text((W - M - tw, y + 12), en, font=font("sans", 14), fill=INK_R3, anchor="la")
        gold_line(d, M, W - M, y + 52, GOLD_RL, 2)
        return y + 72

    def footer(self, y, lines, brand="国联民生研究所 · 汽车组"):
        d = self.draw
        gold_line(d, M, W - M, y, NAVY_R, 2)
        gold_line(d, M, W / 2 - 10, y + 3, GOLD_R, 2)
        diamond(d, W / 2, y, 4, GOLD_R)
        yy = y + 18
        for i, line in enumerate(lines):
            d.text((W / 2, yy), line, font=font("sans", 17 if i < len(lines) - 1 else 15),
                   fill=INK_R3, anchor="ma")
            yy += 28
        d.text((W / 2, yy + 4), brand, font=font("sans", 16), fill=GOLD_R, anchor="ma")
        return yy + 42


def save_png(im, path, quantize=True):
    """平色海报用 256 色压缩；含渐变与照片的周报走真彩保留质感。"""
    if quantize:
        im.convert("RGB").quantize(colors=256, method=Image.MEDIANCUT,
                                   dither=Image.NONE).save(path, "PNG", optimize=True)
    else:
        im.convert("RGB").save(path, "PNG", optimize=True)


# ---------------------------------------------------------------- 每周版 ----
def backfill_event_sources(events, snaps, threshold=0.18):
    """给缺来源的要点回溯原始条目：按标题相似度在同周归档里找回署名与链接。

    只补 source/url，不改写标题与结论；找不到就保持空值，由版面显式标注，
    绝不用「综合报道」之类含糊说法替代真实来源。
    """
    pool = []
    for _day, snap in snaps:
        for it in all_board_items(snap):
            title = (it.get("title") or "").strip()
            src = (it.get("source") or "").strip()
            if title and src:
                pool.append((title, src, it.get("url") or ""))
    if not pool:
        return
    for ev in events:
        if ev.get("source"):
            continue
        title = ev.get("event") or ""
        if len(re.sub(r"[\s\W_]+", "", title)) < 6:
            continue
        best, best_sim = None, threshold
        for cand_title, cand_src, cand_url in pool:
            sim = title_sim(title, cand_title)
            if sim >= best_sim:
                best, best_sim = (cand_src, cand_url), sim
        if best:
            ev["source"] = best[0]
            ev["source_backfilled"] = True
            if not ev.get("links"):
                ev["links"] = [{"source": best[0], "url": best[1], "title": title}]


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
                "links": it.get("links") or [],
            })
        for it in rep.get("key_changes") or []:
            # key_changes 同样带 links，此前把 source 写成空串导致来源丢失；
            # 这里统一走 source_of，缺来源时下游还会按标题回溯回填。
            events.append({
                "date": it.get("date") or ds, "event": it.get("text") or "",
                "impact": "", "source": source_of(it), "level": it.get("level") or "",
                "count": it.get("count") or 1,
                "links": it.get("links") or [],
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
    backfill_event_sources(events, snaps)
    iso = start.isocalendar()
    key = f"{iso[0]}-W{iso[1]:02d}"
    return {
        "key": key, "start": start, "end": week_end, "snaps": snaps,
        "events": events, "listed": list(listed.values()),
        "segments": seg.most_common(8), "counts": counts,
        "per_day": per_day, "mains": mains,
        "signals": ((snaps[-1][1].get("report") or {}).get("signals") or []) if snaps else [],
        "judgement": ((snaps[-1][1].get("report") or {}).get("judgement") or {}) if snaps else {},
    }


# ---------------------------------------------------------------- 每日版 ----
def collect_day(payload):
    """把最新一期日报整理成与周报同构的五页素材，供每日画报复用。"""
    rep = payload.get("report") or {}
    ds = rep.get("date") or (payload.get("generated_at") or "")[:10]
    day = parse_date(ds)
    events, listed, seg, counts = [], {}, Counter(), Counter()
    for it in rep.get("top_news") or []:
        events.append({
            "date": (it.get("published") or ds)[:10],
            "event": it.get("event") or "",
            "impact": it.get("impact") or it.get("detail") or "",
            "source": source_of(it), "level": it.get("level") or "",
            "count": it.get("count") or 1,
            "links": it.get("links") or [],
        })
    for it in rep.get("key_changes") or []:
        events.append({
            "date": it.get("date") or ds, "event": it.get("text") or "",
            "impact": "", "source": source_of(it), "level": it.get("level") or "",
            "count": it.get("count") or 1,
            "links": it.get("links") or [],
        })
    for it in rep.get("listed_companies") or []:
        code = it.get("code") or it.get("name") or ""
        if code and code not in listed:
            listed[code] = it
    for k in BOARD_NAMES:
        counts[k] = board_count(payload, k)
    for it in all_board_items(payload):
        name = it.get("segment") or "其他"
        if name != "其他":
            seg[name] += 1
    events = dedupe_similar(dedupe_events(events))
    # 中文标题优先，保证封面看点对机构客户可读；英文原文保留在技术/供应链页。
    events.sort(key=lambda e: (any("\u4e00" <= ch <= "\u9fff" for ch in (e.get("event") or "")),
                               e.get("date") or ""), reverse=True)
    backfill_event_sources(events, [(day, payload)])
    return {
        "key": ds, "start": day, "end": day, "snaps": [(day, payload)],
        "events": events, "listed": list(listed.values()),
        "segments": seg.most_common(8), "counts": counts,
        "per_day": [(ds, sum(counts.values()))],
        "mains": [(day, rep.get("mainline") or "")],
        "signals": rep.get("signals") or [],
        "judgement": rep.get("judgement") or {},
        "is_daily": True, "issue_no": rep.get("issue_no", ""),
    }


# ---------------------------------------------------------------- 周报新闻分类 ----
NEWS_RULES = {
    "policy": ["政策", "工信部", "科技部", "国务院", "发改委", "标准", "监管", "立法",
               "谈判", "公示", "典型应用", "农业领域", "规划", "方案", "伦理", "安全规范"],
    "capital": ["融资", "投资", "上市", "IPO", "登陆", "第一股", "上市辅导", "股价", "业绩",
                "财报", "营收", "利润", "中标", "招标", "基金", "银行", "贷款", "估值",
                "股份", "注册资本", "入股", "合资", "ETF", "股息", "涨停", "跌停", "分拆", "收购"],
    "tech": ["模型", "算法", "数据集", "论文", "训练", "推理", "VLA", "世界模型", "仿真",
             "视觉语言", "动作模型", "神经网络", "强化学习", "模仿学习", "基础模型",
             "大脑", "小脑", "泛化", "榜单", "控制率", "具身智能", "GR00T", "OpenAI",
             "昇腾", "算力", "Gemini Robotics", "DeepMind", "CoRL", "Isaac", "Astra"],
    "supply": ["减速器", "丝杠", "执行器", "关节", "电机", "传感器", "激光雷达", "灵巧手",
               "电池", "驱动", "材料", "供应链", "零部件", "轴承", "编码器", "控制器",
               "散热", "结构件", "外壳", "谐波", "行星滚柱", "热管理", "动力", "线束",
               "芯片", "半导体", "伺服", "传动"],
    "application": ["应用", "场景", "汽车", "3C", "手机", "电子", "仓储", "物流", "家庭",
                    "医疗", "养老", "教育", "安防", "巡检", "清洁", "康养", "商业服务",
                    "工业", "晶圆厂", "产线", "工厂", "农业", "粮储", "演唱会", "娱乐",
                    "半导体", "进厂", "上岗", "家务"],
    "company": ["人形", "四足", "机器狗", "机器人", "具身", "整机", "发布", "交付", "量产",
                "订单", "落地", "上车", "家用", "展示", "演示", "跑步", "行走", "产品",
                "合作", "战略"],
}

NEWS_LABELS = {
    "company": "整机与商业化",
    "application": "行业应用与场景",
    "tech": "具身技术与模型",
    "supply": "零部件与供应链",
    "policy": "政策与标准",
    "capital": "投融资与资本市场",
}

NEWS_AUTHORITY = {
    "财联社", "第一财经", "每日经济新闻", "界面新闻", "澎湃新闻", "新浪财经", "腾讯网",
    "网易科技", "IT之家", "电子工程专辑", "盖世汽车", "智东西", "雷峰网", "机器之心",
    "量子位", "钛媒体", "证券时报", "中国新闻网", "人民网", "新华网", "科技日报",
    "北京商报", "经济观察网", "格隆汇", "快科技", "OFweek机器人网",
}

NEWS_NOISE = [
    "成交额", "人气排名", "融资买入", "融资融券余额", "溢折价", "穿搭", "热议", "翻红",
    "跌超", "涨超", "震荡回升", "局部异动", "直线涨停", "机器人ETF", "行业周报",
    "周报(", "周报（", "股价异动", "龙虎榜",
]


def _news_category(title, summary):
    """标题权重高于摘要；同分时按政策、技术、供应链、应用、公司顺序取舍。"""
    title_l = (title or "").lower()
    summary_l = (summary or "").lower()
    # 明确政府/标准/监管表述优先进入政策栏目，避免被摘要中的融资词带走。
    policy_strong = ["工信部", "科技部", "国务院", "发改委", "政策", "标准", "监管", "立法",
                     "反倾销", "征求意见", "安全规范", "伦理", "行动方案", "典型应用场景"]
    if any(x in title_l for x in policy_strong):
        return "policy"
    scores = {}
    for key, words in NEWS_RULES.items():
        scores[key] = sum(3 if w.lower() in title_l else (1 if w.lower() in summary_l else 0)
                          for w in words)
    order = ["policy", "capital", "tech", "supply", "application", "company"]
    best = max(order, key=lambda k: scores[k])
    return best if scores[best] >= 3 else "company"


def _news_score(it):
    src = it.get("source") or ""
    return ((int(it.get("verify") or 1) * 5)
            + (4 if it.get("board") == "bigtech" else 0)
            + (3 if src in NEWS_AUTHORITY else 0)
            + (1 if it.get("lang") == "zh" else 0)
            + min(len(it.get("title") or ""), 40) / 100)


def collect_week_news(w):
    """从整周归档原始新闻中抽取分类素材；只读真实字段，不做内容生成。"""
    raw, seen = [], set()
    for day, snap in w["snaps"]:
        for it in all_board_items(snap):
            if it.get("is_placeholder"):
                continue
            title = (it.get("title") or "").strip()
            if not title:
                continue
            pub = (it.get("published") or str(day))[:10]
            if not w.get("is_daily") and not (str(w["start"]) <= pub <= str(w["end"])):
                continue
            # 周报以中文正文为主；每日版允许技术/供应链/政策资本页使用英文原文，
            # 避免中文稿不足时整页空白，同时在卡片上标注「英文原文」。
            is_zh = any("\u4e00" <= ch <= "\u9fff" for ch in title)
            if not is_zh and not w.get("is_daily"):
                continue
            key = norm_key(title)
            if not key or key in seen:
                continue
            seen.add(key)
            raw.append({
                "title": title,
                "summary": (it.get("summary") or "").strip(),
                "source": it.get("source") or "",
                "date": pub,
                "board": it.get("board") or "",
                "verify": (it.get("verify") or {}).get("count") or 1,
                "url": it.get("url") or "",
                "lang": "zh" if is_zh else "en",
            })
    # 合入日报提炼事件，防止原始列表里遗漏重点事件。
    for ev in w["events"]:
        title = (ev.get("event") or "").strip()
        key = norm_key(title)
        ev_date = (ev.get("date") or "")[:10]
        if not title or not key or key in seen:
            continue
        is_zh = any("\u4e00" <= ch <= "\u9fff" for ch in title)
        if not is_zh and not w.get("is_daily"):
            continue
        if ev_date and not w.get("is_daily") and not (str(w["start"]) <= ev_date <= str(w["end"])):
            continue
        seen.add(key)
        raw.append({
            "title": title, "summary": (ev.get("impact") or "").strip(),
            "source": ev.get("source") or "", "date": ev.get("date") or str(w["end"]),
            "board": "domestic", "verify": ev.get("count") or 1,
            "url": ((ev.get("links") or [{}])[0].get("url") or ""),
            "lang": "zh" if is_zh else "en",
        })
    # 先修复被截断的标题，再做相似度去重，避免断尾标题抢先占位。
    raw = _repair_truncated_titles(raw)
    raw = dedupe_similar(raw, threshold=0.22)
    clean = []
    for it in raw:
        if any(x.lower() in it["title"].lower() for x in NEWS_NOISE):
            continue
        it["category"] = _news_category(it["title"], it["summary"])
        clean.append(it)
    grouped = {k: [] for k in NEWS_LABELS}
    for it in sorted(clean, key=_news_score, reverse=True):
        grouped[it["category"]].append(it)
    # 每个栏目控制来源多样性，避免同一事件的不同转载挤满版面。
    limits = {"company": 12, "application": 8, "tech": 12, "supply": 8,
              "policy": 8, "capital": 12}
    selected = {}
    selected_all = []
    for key, limit in limits.items():
        picked, source_count = [], Counter()
        for it in grouped[key]:
            if key in ("company", "application") and it.get("lang") != "zh":
                continue
            src = it["source"] or "未知来源"
            if source_count[src] >= 2:
                continue
            # 跨栏目再去重一次，防止同一事件同时出现在“公司动态”和“场景应用”。
            if any(title_sim(it["title"], prev["title"]) >= 0.20 for prev in selected_all):
                continue
            picked.append(it)
            selected_all.append(it)
            source_count[src] += 1
            if len(picked) >= limit:
                break
        selected[key] = picked
    return selected


def weekly_cover(w):
    daily = bool(w.get("is_daily"))
    H = 2200
    c = PaperCanvas(H, seed=w["key"])
    d = c.draw
    c.header("国联民生证券研究所 · 汽车组", "ROBOTICS TECH BRIEF")
    title = "机器人产业科技画报" if daily else "机器人产业周报"
    d.text((W / 2, 168), title, font=font("serif_bold", 92), fill=NAVY_R, anchor="ma")
    draw_spaced(d, (W / 2, 288), "ROBOTICS TECH BRIEF · " + ("DAILY" if daily else "WEEKLY"),
                font("sans", 17), GOLD_R, 7, "ma")
    if daily:
        rng = f"{w['start'].strftime('%Y.%m.%d')}  ·  第 {w.get('issue_no', '')} 期"
    else:
        rng = f"{w['start'].strftime('%Y.%m.%d')} — {w['end'].strftime('%m.%d')}  ·  第 {int(w['key'][-2:])} 周"
    f = font("serif_bold", 27)
    pw = text_w(d, rng, f) + 58
    rounded(d, (W / 2 - pw / 2, 328, W / 2 + pw / 2, 386), 29,
            fill=PALE_BLUE, outline=GOLD_RL, width=2)
    d.text((W / 2, 357), rng, font=f, fill=NAVY_R2, anchor="mm")
    # 主视觉：仓库内宇树 H2-X 真实素材（浅色底适配版），不绘制虚构机器人。
    hero = os.path.join(BASE_DIR, "assets", "robot_hero_light.png")
    if os.path.exists(hero):
        # 冷色科技光环
        ring = Image.new("RGBA", c.img.size, (0, 0, 0, 0))
        rd = ImageDraw.Draw(ring, "RGBA")
        cy = 760
        for r in range(430, 300, -18):
            rd.ellipse((W / 2 - r, cy - r, W / 2 + r, cy + r),
                       outline=BLUE_R + (8,), width=2)
        c.img = Image.alpha_composite(c.img, ring)
        c.draw = ImageDraw.Draw(c.img, "RGBA")
        d = c.draw
        him = Image.open(hero).convert("RGBA")
        ih = 780
        iw = int(him.width * ih / him.height)
        him = him.resize((iw, ih), Image.LANCZOS)
        hx = (W - iw) // 2
        hy = 410
        layer = Image.new("RGBA", c.img.size, (0, 0, 0, 0))
        layer.alpha_composite(him, (hx, hy))
        c.img = Image.alpha_composite(c.img, layer)
        c.draw = ImageDraw.Draw(c.img, "RGBA")
        d = c.draw
        d.text((W - M, hy + ih - 4), "主视觉：宇树 H2-X（仓库真实素材）",
               font=font("sans", 13), fill=INK_R3, anchor="ra")
    # 核心观点
    yd = 1210
    diamond(d, M + 7, yd + 13, 6, GOLD_R)
    d.text((M + 24, yd), "今日核心观点" if daily else "本周核心观点",
           font=font("serif_bold", 30), fill=NAVY_R, anchor="la")
    d.text((W - M, yd + 10), "CORE VIEW", font=font("sans", 13), fill=INK_R3, anchor="ra")
    gold_line(d, M, W - M, yd + 46, GOLD_RL, 2)
    mainline = w["mains"][-1][1] if w["mains"] else ("当日暂无核心观点" if daily else "本周暂无核心观点")
    mainline = _clean_mainline(mainline)
    body = wrap(d, mainline, font("sans", 25), W - M * 2 - 40, max_lines=3)
    bh = 40 + len(body) * 40 + 16
    rounded(d, (M, yd + 62, W - M, yd + 62 + bh), 14, fill=WHITE_R, outline=LINE_R, width=2)
    d.rectangle((M, yd + 76, M + 5, yd + 62 + bh - 14), fill=ACCENT_R)
    draw_lines(d, (M + 26, yd + 62 + 22), body, font("sans", 25), INK_R, 40)
    # 四大看点
    yk = yd + 62 + bh + 46
    d.text((M + 24, yk), "今日四大看点" if daily else "本周四大看点",
           font=font("serif_bold", 28), fill=NAVY_R, anchor="la")
    d.text((W - M, yk + 8), "TOP 4", font=font("sans", 13), fill=GOLD_R, anchor="ra")
    gold_line(d, M, W - M, yk + 44, GOLD_RL, 2)
    yy = yk + 60
    tf = font("sans_bold", 21)
    for i, it in enumerate(w["events"][:4]):
        tlines = wrap(d, it["event"], tf, W - M * 2 - 186, max_lines=2)
        ch = 14 + len(tlines) * 30 + 30
        rounded(d, (M, yy, W - M, yy + ch), 12,
                fill=WHITE_R if i % 2 == 0 else (246, 250, 255), outline=LINE_R, width=1)
        d.text((M + 18, yy + 8), f"{i + 1:02d}", font=font("serif_bold", 30), fill=GOLD_R, anchor="la")
        ly = yy + 12
        for line in tlines:
            d.text((M + 80, ly), line, font=tf, fill=NAVY_R, anchor="la")
            ly += 30
        meta = " · ".join([x for x in [it.get("date", "")[5:], it.get("source") or ""] if x])
        if meta:
            d.text((W - M - 16, yy + ch - 22), ellipsis(d, meta, font("sans", 14), 460),
                   font=font("sans", 14), fill=INK_R3, anchor="ra")
        yy += ch + 10
    d.text((M, yy + 8), "五页一套：封面 / 公司场景 / 技术供应链 / 政策资本 / 产业映射；来源随条标注，原文可在日报页回溯。",
           font=font("sans", 14), fill=INK_R3, anchor="la")
    d.text((W - M, yy + 8), "05 PAGES", font=font("sans_bold", 13), fill=GOLD_R, anchor="ra")
    c.h = int(yy + 46)
    return c.crop()


NEWS_COLORS = {"company": GOLD_R, "application": GREEN, "tech": BLUE_R,
              "supply": GOLD_R, "policy": NAVY_R2, "capital": RED}


def _clean_mainline(text):
    """清掉抓取标题被截断后留下的英文残片，避免画报封面出现半句英文。"""
    s = str(text or "")
    s = re.sub(r"「[^」]{0,120}(?:…|\.\.\.)[^」]*」", "「人形机器人新品与量产进展」", s)
    return s


def _news_digest(text, limit=160):
    """按句末标点收尾，避免把一句话截在半截；确实需要裁剪时明确标「节选」。"""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    s = re.sub(r"建议结合原文核对细节[。.]?", "", s)
    s = re.split(r"图片来源|本文来源|文章来源|原文链接|appeared first", s, flags=re.I)[0].strip()
    # 版权/转载声明与征订信息不是正文，切掉。
    s = re.split(r"未经.{0,20}授权|严禁转载|如需转载[^。！？]{0,30}|转载请联系|"
                 r"版权归.{0,12}所有|点击(阅读原文|查看详情)|扫描二维码|关注我们",
                 s, flags=re.I)[0].strip()
    s = re.sub(r"^每经\s*AI\s*快讯[，,]\s*", "", s)
    s = re.sub(r"^每经\s*\d{1,2}\s*月\s*\d{1,2}\s*日(电|讯)[，,]\s*", "", s)
    s = s.rstrip("…，,、；;：: ")
    s = re.sub(r"[\s。，,；;]*(阅读全文|查看全文|全文完|未完待续|点击关注|扫码关注)\s*$", "", s)
    s = re.sub(r"[\s。，,；;]*(全文约?\d+字[^。]{0,20})\s*$", "", s)
    if len(s) <= limit:
        return s
    kept = ""
    for part in re.split(r"(?<=[。！？!?])", s):
        if len(kept) + len(part) <= limit:
            kept += part
        else:
            break
    if len(kept) >= limit * 0.5:
        return kept.strip()
    cut = s[:limit]
    pos = max(cut.rfind("，"), cut.rfind("；"), cut.rfind("、"))
    if pos > limit * 0.5:
        return cut[:pos + 1].rstrip("，；、 ") + "…（节选）"
    return cut.rstrip("，。；、 ") + "…（节选）"


def _clean_title(text):
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    # 标题开头的电头（“财联社11月19日电，”）对读者没有信息量，去掉但不动事实。
    s = re.sub(r"^[\u4e00-\u9fa5A-Za-z]{2,12}\d{1,2}月\d{1,2}日电[，,：:]\s*", "", s)
    s = re.sub(r"^(本报讯|快讯|独家)[，,：:丨|]\s*", "", s)
    # 清掉抓取源末尾常带的悬空分隔符与省略号，避免出现“主打 ...”“丨...”这类断尾。
    s = re.sub(r"[\s丨|·,，、]*\.{3,}\s*$", "", s)
    s = re.sub(r"[\s丨|·,，、]*…+\s*$", "", s)
    s = re.sub(r"\s+([，,、；;：:！!？?])", r"\1", s)   # 标点前多余空格
    s = s.rstrip("。；，、 ")
    # 中英混排时数字/英文与汉字之间补空格（“5项”→“5 项”），仅影响版式不改事实。
    s = re.sub(r"(?<=[\u4e00-\u9fa5])(?=[A-Za-z0-9])", " ", s)
    s = re.sub(r"(?<=[A-Za-z0-9%])(?=[\u4e00-\u9fa5])", " ", s)
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip()


def _is_truncated_title(text):
    t = str(text or "").strip()
    return bool(re.search(r"(\.{3,}|…)\s*$", t)) or t.endswith("丨")


_DANGLING_TAIL = (
    "主打", "启动", "登陆", "完成", "训练", "落地", "进入", "上市", "增长", "下滑",
    "亮相", "发布", "推出", "实现", "拓展", "布局", "正式", "首次", "计划", "即将",
    "将", "能", "及", "和", "与", "或", "在", "为", "的", "了", "是", "有", "对",
    "从", "到", "占", "达", "超", "破", "并", "而", "以", "把", "被", "让", "使", "称",
)


def _drop_dangling_fragment(title):
    """截断标题末尾常只剩半截词（如“… 主打”“…股份将”），逐层剥掉使其语义完整。

    先剥尾词；若尾段仍是短小的半句，再退到上一个分隔符，让标题停在完整分句上。
    """
    s = (title or "").strip()
    for _ in range(6):
        before = s
        s = s.rstrip("，,、；;：:·| 　")
        for w in _DANGLING_TAIL:
            if s.endswith(w) and len(s) > len(w) + 6:
                s = s[: -len(w)]
                break
        if s == before:
            break
    s = s.rstrip("，,、；;：:·| 　")
    # 尾段过短说明这一分句没写完，退到上一个分隔符。
    for _ in range(4):
        marks = [m.end() for m in re.finditer(r"[，,、；;：:]", s)]
        if not marks:
            break
        tail = s[marks[-1]:].strip()
        if len(tail) >= 12 and not any(tail.endswith(w) for w in _DANGLING_TAIL):
            break
        s = s[:marks[-1] - 1].rstrip("，,、；;：:·| 　")
    return s if len(s) >= 8 else (title or "")


def _repair_truncated_titles(raw):
    """抓取源会截断长标题；用同一事件在别处的完整标题替换，找不到则收紧到完整分句。"""
    pool = [(it["title"], it["source"], it["date"]) for it in raw]
    for it in raw:
        if not _is_truncated_title(it["title"]):
            continue
        base = _clean_title(it["title"])
        best, best_sim = None, 0.45
        for cand_title, cand_src, cand_date in pool:
            if _is_truncated_title(cand_title):
                continue
            if len(cand_title) <= len(base):
                continue
            sim = title_sim(base, cand_title)
            if sim >= best_sim:
                best, best_sim = (cand_title, cand_src, cand_date), sim
        if best:
            it["title"] = best[0]
            if not (it.get("source") or "").strip():
                it["source"] = best[1]
        else:
            it["title"] = _drop_dangling_fragment(base)
    return raw


def _strip_leading_index(text):
    """摘要开头的列表序号、电头署名与“导语/摘要”标签，单独成段时读起来像被截了开头。"""
    s = str(text or "").strip()
    s = re.sub(r"^[①②③④⑤⑥⑦⑧⑨⑩]\s*", "", s)
    s = re.sub(r"^\d{1,2}[、.．)）]\s*", "", s)
    s = re.sub(r"^【[^】]{2,20}(记者|通讯员|报道|编译)[^】]{0,12}】\s*", "", s)
    s = re.sub(r"^(本报讯|据[^，,。]{2,12}报道)[，,：:]\s*", "", s)
    s = re.sub(r"^(导语|摘要|编者按|划重点|核心要点)\s*[：:]\s*", "", s)
    return s


def _wrap_marked(draw, text, f, max_w, max_lines):
    """限制行数的换行；被截断时补省略号，避免句子无声断在中间。"""
    lines = wrap(draw, text, f, max_w, max_lines=max_lines)
    if not lines:
        return lines
    shown = "".join(lines).replace(" ", "")
    full = re.sub(r"\s+", "", str(text or ""))
    if len(shown) < len(full) - 2:
        last = lines[-1].rstrip("，,、；;：: “\"'（( ")
        lines[-1] = last + "…"
    return lines


def _draw_news_card(c, y, it, idx, category):
    d = c.draw
    tf = font("sans_bold", 22)
    bf = font("sans", 17)
    # 标题完整展示：清掉断尾标点，不做长度截断。
    title = _clean_title(it.get("title"))
    body_raw = _news_digest(_strip_leading_index(it.get("summary")), 160)
    # 摘要若只是标题的复述（转载页常见），直接省略，避免同义重复占版面。
    if body_raw and title_sim(title, body_raw) >= 0.55:
        body_raw = ""
    tlines = _wrap_marked(d, title, tf, W - M * 2 - 112, 3)
    blines = _wrap_marked(d, body_raw, bf, W - M * 2 - 112, 3) if body_raw else []
    ch = 16 + len(tlines) * 31 + (6 + len(blines) * 26 if blines else 0) + 30
    rounded(d, (M, y, W - M, y + ch), 11, fill=WHITE_R, outline=LINE_R, width=1)

    d.rectangle((M, y + 10, M + 4, y + ch - 10), fill=NEWS_COLORS.get(category, GOLD_R))
    d.text((M + 20, y + 14), f"{idx:02d}", font=font("serif_bold", 28),
           fill=NEWS_COLORS.get(category, GOLD_R), anchor="la")
    yy = y + 16
    for line in tlines:
        d.text((M + 82, yy), line, font=tf, fill=NAVY_R, anchor="la")
        yy += 31
    if blines:
        yy += 6
        for line in blines:
            d.text((M + 82, yy), line, font=bf, fill=INK_R2, anchor="la")
            yy += 26
    src = (it.get("source") or "").strip()
    meta = " · ".join([x for x in [it.get("date", "")[5:], src or "待核来源"] if x])
    if it.get("lang") == "en":
        meta += " · 英文原文"
    if int(it.get("verify") or 1) > 1:
        meta += " · 多家印证"
    d.text((W - M - 16, y + ch - 24), ellipsis(d, meta, font("sans", 14), 560),
           font=font("sans", 14), fill=INK_R3, anchor="ra")
    return y + ch + 12


def _weekly_news_page(w, title, en, section_keys, seed, with_mainline=False):
    c = PaperCanvas(8000, seed=w["key"] + seed)
    d = c.draw
    daily = bool(w.get("is_daily"))
    right = w["start"].strftime('%m.%d') if daily else f"{w['start'].strftime('%m.%d')}—{w['end'].strftime('%m.%d')}"
    y = c.header("ROBOTICS TECH BRIEF · 分类新闻", right)
    d.text((M, y + 8), title, font=font("serif_bold", 58), fill=NAVY_R, anchor="la")
    d.text((W - M, y + 36), en, font=font("sans", 15), fill=GOLD_R, anchor="ra")
    gold_line(d, M, W - M, y + 92, GOLD_RL, 2)
    y += 124
    if with_mainline:
        mainline = w["mains"][-1][1] if w["mains"] else ("当日主线仍在演化，建议结合分类新闻持续跟踪。" if daily else "本周主线仍在演化，建议结合后续分类新闻持续跟踪。")
        mainline = _clean_mainline(mainline)
        lines = wrap(d, _news_digest(mainline, 220), font("sans", 22), W - M * 2 - 56, max_lines=3)
        bh = 54 + len(lines) * 34 + 22
        rounded(d, (M, y, W - M, y + bh), 13, fill=WHITE_R, outline=GOLD_RL, width=2)
        d.rectangle((M, y + 14, M + 5, y + bh - 14), fill=ACCENT_R)
        d.text((M + 26, y + 16), "当日主线" if daily else "本周主线", font=font("sans_bold", 18), fill=GOLD_R, anchor="la")
        draw_lines(d, (M + 26, y + 52), lines, font("sans", 22), INK_R, 34)
        y += bh + 34
    news = collect_week_news(w)
    for sec_i, key in enumerate(section_keys):
        y = c.section(y, NEWS_LABELS[key], key.upper(), num=f"{sec_i + 1:02d}")
        items = news.get(key) or []
        if not items:
            d.text((M + 12, y + 6), "当日归档中暂无该类新闻，不作补写。" if daily else "本周归档中暂无该类新闻，不作补写。",
                   font=font("sans", 20), fill=INK_R3, anchor="la")
            y += 58
            continue
        for i, it in enumerate(items, 1):
            y = _draw_news_card(c, y, it, i, key)
        y += 18
    fe = c.footer(y + 12, [
        f"统计区间 {w['start'].strftime('%Y.%m.%d')}" if daily else f"统计区间 {w['start'].strftime('%Y.%m.%d')} — {w['end'].strftime('%Y.%m.%d')}",
        "正文为归档新闻的凝练摘录；来源与日期随条标注，原文链接可在日报页回溯。",
        "抓取覆盖有限，本刊不对信息完整性作保证；不构成投资建议",
    ])
    c.h = fe + 6
    return c.crop()


def weekly_companies(w):
    return _weekly_news_page(w, "公司动态与场景落地", "COMPANIES & DEPLOYMENT",
                             ["company", "application"], "c", with_mainline=True)


def weekly_technology(w):
    return _weekly_news_page(w, "技术进展与供应链", "TECHNOLOGY & SUPPLY CHAIN",
                             ["tech", "supply"], "t")


def _policy_signal_page(w):
    daily = bool(w.get("is_daily"))
    c = PaperCanvas(2600, seed=w["key"] + "p2")
    d = c.draw
    right = w["start"].strftime('%m.%d') if daily else f"{w['start'].strftime('%m.%d')}—{w['end'].strftime('%m.%d')}"
    y = c.header("ROBOTICS TECH BRIEF · 政策与资本", right)
    d.text((M, y + 8), "政策标准与资本市场", font=font("serif_bold", 58), fill=NAVY_R, anchor="la")
    d.text((W - M, y + 36), "POLICY & CAPITAL", font=font("sans", 15), fill=GOLD_R, anchor="ra")
    gold_line(d, M, W - M, y + 92, GOLD_RL, 2)
    y += 124
    note = ("本期归档暂无新增政策/资本新闻；以下为公开信息中的跟踪信号，未作补写。"
            if daily else "本周归档暂无新增政策/资本新闻；以下为本期跟踪信号，未作补写。")
    lines = wrap(d, note, font("sans", 21), W - M * 2 - 48, max_lines=2)
    bh = 30 + len(lines) * 32
    rounded(d, (M, y, W - M, y + bh), 12, fill=(246, 250, 255), outline=LINE_R, width=1)
    d.rectangle((M, y + 12, M + 4, y + bh - 12), fill=ACCENT_R)
    draw_lines(d, (M + 22, y + 16), lines, font("sans", 21), INK_R2, 32)
    y += bh + 34
    y = c.section(y, "政策与资本信号", "SIGNALS")
    raw_signals = w.get("signals") or []
    keywords = ["融资", "上市", "IPO", "并购", "收购", "投资", "基金", "订单", "中标",
                "量产", "交付", "政策", "标准", "监管", "补贴", "估值", "营收", "财报",
                "million", "funding", "raises", "acquires", "investment", "policy",
                "order", "delivery", "ipo"]
    signals = [s for s in raw_signals
               if any(k.lower() in str(s.get("text") or "").lower()
                      for k in keywords)][:6]
    if not signals:
        d.text((M + 12, y + 6), "本期暂无政策/资本信号。", font=font("sans", 20), fill=INK_R3, anchor="la")
        y += 58
    for i, s in enumerate(signals, 1):
        tag = str(s.get("tag") or "信号")
        text = str(s.get("text") or "")
        tlines = wrap(d, text, font("sans_bold", 20), W - M * 2 - 190, max_lines=2)
        ch = 18 + len(tlines) * 30 + 34
        rounded(d, (M, y, W - M, y + ch), 11, fill=WHITE_R, outline=LINE_R, width=1)
        rchip(d, M + 16, y + 14, tag, WHITE_R, PALE_BLUE, GOLD_RL, 14, 9, 24)
        ly = y + 14
        for ln in tlines:
            d.text((M + 150, ly), ln, font=font("sans_bold", 20), fill=NAVY_R, anchor="la")
            ly += 30
        src = " · ".join([x for x in [str(s.get("published") or "")[5:10], str(s.get("source") or "")] if x])
        if src:
            d.text((W - M - 16, y + ch - 22), ellipsis(d, src, font("sans", 14), 520),
                   font=font("sans", 14), fill=INK_R3, anchor="ra")
        y += ch + 12
    jitems = ((w.get("judgement") or {}).get("items") or [])[:3]
    if jitems:
        y = c.section(y + 4, "本期产业判断", "VIEW")
        for j in jitems:
            direction = str(j.get("direction") or "中性")
            seg_name = str(j.get("segment") or "")
            logic = str(j.get("logic") or "")
            lines = wrap(d, logic, font("sans", 19), W - M * 2 - 48, max_lines=3)
            ch = 56 + len(lines) * 30 + 20
            rounded(d, (M, y, W - M, y + ch), 11, fill=(250, 253, 255), outline=LINE_R, width=1)
            rchip(d, M + 16, y + 12, direction, WHITE_R, DIR_COLOR.get(direction, GRAY),
                  DIR_COLOR.get(direction, GRAY), 14, 9, 24)
            d.text((M + 100, y + 14), ellipsis(d, seg_name, font("sans_bold", 18), 260),
                   font=font("sans_bold", 18), fill=NAVY_R, anchor="la")
            draw_lines(d, (M + 24, y + 50), lines, font("sans", 19), INK_R2, 30)
            y += ch + 10
    fe = c.footer(y + 10, [
        f"统计区间 {w['start'].strftime('%Y.%m.%d')}" if daily else f"统计区间 {w['start'].strftime('%Y.%m.%d')} — {w['end'].strftime('%Y.%m.%d')}",
        "信号来自公开报道与公告，未新增推断；不构成投资建议",
    ])
    c.h = fe + 6
    return c.crop()


def weekly_policy(w):
    news = collect_week_news(w)
    if news.get("policy") or news.get("capital"):
        return _weekly_news_page(w, "政策标准与资本市场", "POLICY & CAPITAL",
                                 ["policy", "capital"], "p")
    return _policy_signal_page(w)


def weekly_market(w):
    c = PaperCanvas(2500, seed=w["key"] + "m")
    d = c.draw
    daily = bool(w.get("is_daily"))
    right = w["start"].strftime('%m.%d') if daily else f"{w['start'].strftime('%m.%d')}—{w['end'].strftime('%m.%d')}"
    y = c.header("ROBOTICS TECH BRIEF · 技术与产业", right)
    d.text((M, y + 8), "技术动态与产业链", font=font("serif_bold", 62), fill=NAVY_R, anchor="la")
    d.text((W - M, y + 38), "TECH & VALUE CHAIN", font=font("sans", 15), fill=GOLD_R, anchor="ra")
    gold_line(d, M, W - M, y + 96, GOLD_RL, 2)
    y += 132

    # 技术/环节分布（定性：存在的环节标签，不标条数）
    y = c.section(y, "产业链环节", "VALUE CHAIN")
    segs = w["segments"] or []
    if segs:
        names = [n for n, _ in segs[:8]]
        colw = (W - M * 2 - 16) // 2
        for i, name in enumerate(names):
            col = i % 2; row = i // 2
            x = M + col * (colw + 16)
            yy = y + row * 64
            rounded(d, (x, yy, x + colw, yy + 52), 10, fill=WHITE_R, outline=LINE_R, width=1)
            diamond(d, x + 20, yy + 26, 5, GOLD_R)
            d.text((x + 40, yy + 16), ellipsis(d, name, font("sans_bold", 21), colw - 60),
                   font=font("sans_bold", 21), fill=NAVY_R, anchor="la")
        y += ((len(names) + 1) // 2) * 64 + 16
    else:
        d.text((M, y + 8), "当日暂无环节标注。" if daily else "本周暂无环节标注。", font=font("sans", 20), fill=INK_R3, anchor="la")
        y += 60

    # 公司映射（定性，不标数量）
    y = c.section(y, "当日公司映射" if daily else "本周公司映射", "COMPANIES")
    comps = w["listed"][:10]
    if not comps:
        d.text((M, y + 8), "当日暂无可核验的上市公司映射。" if daily else "本周暂无可核验的上市公司映射。", font=font("sans", 20), fill=INK_R3, anchor="la")
        y += 60
    colw = (W - M * 2 - 16) // 2
    for i, co in enumerate(comps):
        col = i % 2; row = i // 2
        x = M + col * (colw + 16)
        yy = y + row * 92
        rounded(d, (x, yy, x + colw, yy + 80), 10, fill=WHITE_R, outline=LINE_R, width=1)
        d.text((x + 16, yy + 12), ellipsis(d, co.get("name") or "", font("sans_bold", 23), colw - 84),
               font=font("sans_bold", 23), fill=NAVY_R, anchor="la")
        d.text((x + 16, yy + 44), str(co.get("code") or ""), font=font("sans", 15), fill=INK_R3, anchor="la")
        d.text((x + 16, yy + 64), str(co.get("segment") or ""), font=font("sans", 14), fill=GOLD_R, anchor="la")
        dr = co.get("direction") or "中性"
        rchip(d, x + colw - 76, yy + 10, dr, WHITE_R, DIR_COLOR.get(dr, GRAY), DIR_COLOR.get(dr, GRAY), 14, 9, 24)
    if comps:
        y += ((len(comps) + 1) // 2) * 92 + 10

    # 来源与方法说明
    y = c.section(y + 6, "资料来源与口径", "SOURCES & METHOD")
    notes = [
        "公开 RSS / 新闻检索：量子位、雷峰网、机器之心、智东西、IT之家、The Robot Report 等。",
        "大厂官方博客：OpenAI、NVIDIA、Google DeepMind、Meta、Boston Dynamics 等。",
        "微信公众号白名单：机器人本体/零部件公司、产业媒体、科研机构官方认证号。",
        "技术榜单（如有）：以公开榜单及其方法学页面为准，非官方发布会明确标注。",
        "说明：抓取覆盖有限，本刊不对信息完整性作保证；每条均标注来源与日期，可回溯核验。",
    ]
    for line in notes:
        lns = wrap(d, line, font("sans", 19), W - M * 2 - 20)
        for ln in lns:
            d.text((M + 12, y + 6), ln, font=font("sans", 19), fill=INK_R2, anchor="la")
            y += 30
        y += 8
    fe = c.footer(y + 16, [
        f"统计区间 {w['start'].strftime('%Y.%m.%d')}" if daily else f"统计区间 {w['start'].strftime('%Y.%m.%d')} — {w['end'].strftime('%Y.%m.%d')}",
        "自有整理与判断均为公开信息归纳，不构成投资建议",
    ])
    c.h = fe + 6
    return c.crop()


def build_daily(payload, out_root):
    w = collect_day(payload)
    out_dir = os.path.join(out_root, "daily", w["key"])
    if os.path.isdir(out_dir):
        for f in os.listdir(out_dir):
            fp = os.path.join(out_dir, f)
            if os.path.isfile(fp):
                os.remove(fp)
    os.makedirs(out_dir, exist_ok=True)
    imgs = [
        ("01-cover.png", "封面 · 今日焦点与看点", weekly_cover(w)),
        ("02-companies.png", "公司动态 · 整机商业化与场景落地", weekly_companies(w)),
        ("03-technology.png", "技术进展 · 具身模型与供应链", weekly_technology(w)),
        ("04-policy.png", "政策资本 · 标准规范与投融资", weekly_policy(w)),
        ("05-market.png", "产业映射 · 产业链与公司", weekly_market(w)),
    ]
    files = []
    for name, title, im in imgs:
        save_png(im, os.path.join(out_dir, name), quantize=False)
        files.append({"file": f"daily/{w['key']}/{name}", "title": title, "kind": "daily",
                      "w": im.width, "h": im.height})
    focus = w["events"][0]["event"] if w["events"] else "当日暂无重点事件"
    label = w["start"].strftime("%Y年%m月%d日")
    if w.get("issue_no"):
        label += f" · 第 {w['issue_no']} 期"
    meta = {
        "kind": "daily", "date": w["key"], "key": w["key"],
        "label": label, "range": w["start"].strftime("%Y.%m.%d"), "summary": focus,
        "generated_at": datetime.now(CST).isoformat(timespec="seconds"),
        "images": files,
    }
    with open(os.path.join(out_dir, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print(f"      每日海报：{out_dir}（{len(imgs)} 张）")
    return meta


def build_weekly(week_end, out_root):
    w = collect_week(week_end)
    if not w["snaps"]:
        print(f"      每周海报：{w['start']} — {w['end']} 无归档数据，跳过")
        return None
    out_dir = os.path.join(out_root, "weekly", w["key"])
    if os.path.isdir(out_dir):
        for f in os.listdir(out_dir):
            fp = os.path.join(out_dir, f)
            if os.path.isfile(fp):
                os.remove(fp)
    os.makedirs(out_dir, exist_ok=True)
    imgs = [
        ("01-cover.png", "封面 · 本周焦点与看点", weekly_cover(w)),
        ("02-companies.png", "公司动态 · 整机商业化与场景落地", weekly_companies(w)),
        ("03-technology.png", "技术进展 · 具身模型与供应链", weekly_technology(w)),
        ("04-policy.png", "政策资本 · 标准规范与投融资", weekly_policy(w)),
        ("05-market.png", "产业映射 · 产业链与公司", weekly_market(w)),
    ]
    files = []
    for name, title, im in imgs:
        save_png(im, os.path.join(out_dir, name), quantize=False)
        files.append({"file": f"weekly/{w['key']}/{name}", "title": title, "kind": "weekly",
                      "w": im.width, "h": im.height})
    rng = f"{w['start'].strftime('%Y.%m.%d')} — {w['end'].strftime('%Y.%m.%d')}"
    focus = w["events"][0]["event"] if w["events"] else "本周暂无重点事件"
    meta = {
        "kind": "weekly", "date": w["end"].isoformat(), "key": w["key"],
        "label": f"{w['start'].strftime('%Y年%m月%d日')} — {w['end'].strftime('%m月%d日')} · 第 {int(w['key'][-2:])} 周",
        "range": rng, "summary": focus,
        "generated_at": datetime.now(CST).isoformat(timespec="seconds"),
        "images": files,
    }
    with open(os.path.join(out_dir, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print(f"      每周海报：{out_dir}（{len(imgs)} 张）")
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
    if args.date and (args.all or args.daily):
        archived = load_archive(args.date)
        if not archived:
            raise SystemExit(f"archive/{args.date}.json 不存在，无法生成该日海报")
        payload = archived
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
