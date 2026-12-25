#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
机器人行业资讯看板 · 数据抓取脚本
------------------------------------
用途：从公开 RSS / 新闻检索源抓取机器人相关资讯，按三个板块分类写入 data.json。
板块：domestic(国内新闻) / overseas(海外新闻) / bigtech(大厂重点) / jokes(近期段子，手动维护)

原则：
1) 只使用真实存在的公开来源，每条保留原文链接与发布时间；
2) 抓取失败的源会在 data.json 的 source_report 中如实标记，不给页面填假数据；
3) jokes 板块不由脚本生成，脚本每次运行会原样保留已有段子。

用法：
    python fetch_news.py                 # 抓取 + 翻译英文条目 + 写入 data.json / data.js
    python fetch_news.py --no-translate  # 不调用翻译，英文摘要保留原文
    python fetch_news.py --max 400       # 每个板块最多保留条数
"""

import argparse
import faulthandler
import gzip
import hashlib
import html
import json
import zlib
import os
import re
import socket
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_JSON = os.path.join(BASE_DIR, "data.json")
DATA_JS = os.path.join(BASE_DIR, "data.js")
CACHE_FILE = os.path.join(BASE_DIR, "translate_cache.json")
CONFIG_FILE = os.path.join(BASE_DIR, "config.json")
WECHAT_FILE = os.path.join(BASE_DIR, "wechat_sources.json")
CUSTOM_SOURCES_FILE = os.path.join(BASE_DIR, "custom_sources.json")
WECHAT_ARTICLES_FILE = os.path.join(BASE_DIR, "wechat_articles.json")
ARCHIVE_DIR = os.path.join(BASE_DIR, "archive")
LOG_FILE = os.path.join(BASE_DIR, "daemon.log")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
CST = timezone(timedelta(hours=8))

# 兜底：任何漏配 timeout 的 socket 都按 20 秒处理，避免个别源无限期挂起
socket.setdefaulttimeout(20)

# ---------------------------------------------------------------- 计时 ----
# 全流程分段计时：打印到日志，并写进 data.json 的 meta.timing，便于线上核对耗时分布
_ROUND_T0 = time.time()
_LAST_TICK = _ROUND_T0
TIMING = {}


def tick(label, verbose=True):
    """记录上一段到当前段的耗时（秒），用于定位真正的时间大头。"""
    global _LAST_TICK
    now = time.time()
    dur = now - _LAST_TICK
    _LAST_TICK = now
    TIMING[label] = round(TIMING.get(label, 0) + dur, 1)
    if verbose:
        print(f"[t {now - _ROUND_T0:6.1f}s] +{dur:5.1f}s  {label}", flush=True)
    return dur


def reset_timing():
    global _ROUND_T0, _LAST_TICK
    _ROUND_T0 = time.time()
    _LAST_TICK = _ROUND_T0
    TIMING.clear()

# ---------------------------------------------------------------- 关键词 ----
# 机器人相关词（标题级判定：命中即可视为在讲机器人）
ROBOT_ZH = ["机器人", "人形", "具身智能", "具身", "机械臂", "灵巧手", "四足", "机器狗",
            "外骨骼", "协作机器人", "工业机器人", "服务机器人", "减速器", "伺服",
            "丝杠", "电子皮肤", "遥操作", "VLA", "宇树", "优必选", "智元",
            "银河通用", "傅利叶", "众擎", "星动纪元", "逐际动力", "开普勒", "松延动力",
            "乐聚", "擎朗", "云深处", "无人机"]
ROBOT_EN = ["robot", "robots", "robotic", "robotics", "humanoid", "humanoids", "embodied",
            "manipulation", "manipulator", "quadruped", "locomotion", "exoskeleton",
            "boston dynamics", "optimus", "figure ai", "unitree", "agility robotics",
            "physical intelligence", "teleoperation", "actuator", "gripper",
            "drone", "drones", "uav"]

# 强相关词（摘要级判定：摘要里出现这些词才算真在讲机器人，
# 避免「某篇文章顺带提一句机器人」被算作机器人内容）
STRONG_ZH = ["人形机器人", "具身智能", "机器人本体", "灵巧手", "机械臂", "四足机器人",
             "机器狗", "减速器", "伺服", "谐波减速器", "关节模组", "电子皮肤", "遥操作",
             "外骨骼", "协作机器人", "工业机器人", "服务机器人", "机器人量产",
             "机器人供应链", "具身大脑"]
STRONG_EN = ["humanoid", "humanoids", "robotics", "robotic", "embodied", "manipulation",
             "manipulator", "quadruped", "locomotion", "exoskeleton", "teleoperation",
             "gripper", "actuator", "boston dynamics", "optimus", "figure ai", "unitree",
             "agility robotics", "physical intelligence", "1x technologies"]

# 「机器人大厂」集合：既有科技大厂，也有头部机器人公司
# 命中 + 机器人相关性，才归入「大厂重点」
ROBOT_COMPANIES = {
    "OpenAI": ["openai", "altman", "奥尔特曼"],
    "特斯拉": ["特斯拉", "tesla", "optimus", "擎天柱"],
    "英伟达": ["英伟达", "nvidia", "黄仁勋", "isaac", "groot"],
    "谷歌 DeepMind": ["deepmind", "gemini robotics", "谷歌", "google"],
    "Meta": ["meta", "facebook"],
    "宇树 Unitree": ["宇树", "unitree"],
    "优必选 UBTECH": ["优必选", "ubtech"],
    "智元 AgiBot": ["智元", "agibot"],
    "Figure": ["figure ai", "figure robotics", "figure 机器人", "figure"],
    "Boston Dynamics": ["boston dynamics", "波士顿动力"],
    "Agility": ["agility robotics", "agility"],
    "1X": ["1x technologies", "1x tech", "1x"],
    "Physical Intelligence": ["physical intelligence", "pi0", "π0"],
}

# 官方博客通道：公司名由来源决定，正文里不一定会再提一次
SOURCE_COMPANY = {"openai": "OpenAI", "nvidia": "英伟达", "deepmind": "谷歌 DeepMind"}

# ------------------------------------------------------------ 相关性闸门 ----
# 目标：只保留机器人/具身智能/核心零部件/产业链与政策资本；
# 挡掉手机与消费电子定价/发布会、纯数码评测、与机器人无关的汽车/芯片/数据中心新闻。
RELEVANCE_STRONG_ZH = [
    "人形机器人", "人形", "具身智能", "具身大模型", "具身大脑", "机器人本体",
    "机器人", "机械臂", "灵巧手", "四足机器人", "四足", "机器狗", "外骨骼",
    "协作机器人", "工业机器人", "服务机器人", "扫地机器人", "双足", "轮式机器人",
    "关节模组", "谐波减速器", "rv减速器", "行星减速器", "减速器", "行星滚柱丝杠",
    "滚柱丝杠", "丝杠", "无框力矩电机", "空心杯电机", "伺服电机", "伺服",
    "电子皮肤", "六维力传感器", "力矩传感器", "触觉传感器", "力觉传感器",
    "3d视觉", "机器视觉", "激光雷达", "vla", "遥操作", "运动控制",
    "机器人芯片", "机器人操作系统", "自主移动机器人", "amr", "agv",
    "无人机", "drone", "uav", "rover", "optimus", "擎天柱", "cyberone",
    "iros", "microrobot", "microrobots", "microbot", "microbots",
]
RELEVANCE_STRONG_EN = [
    "humanoid", "humanoids", "robot", "robots", "robotic", "robotics",
    "embodied ai", "embodied intelligence", "manipulation", "manipulator",
    "quadruped", "locomotion", "exoskeleton", "exosuit", "dexterous hand",
    "gripper", "actuator", "harmonic drive", "reducer", "ball screw",
    "servo motor", "tactile sensor", "force sensor", "lidar", "teleoperation",
    "physical ai", "vision-language-action", "vla", "amr", "agv", "drone", "uav", "rover",
]
RELEVANCE_EMBODIED = [
    "具身智能", "具身大模型", "具身大脑", "世界模型", "机器人基础模型",
    "物理ai", "物理智能", "端到端机器人", "机器人学习", "模仿学习", "sim2real",
    "视觉语言动作", "embodied ai", "embodied intelligence", "physical ai",
    "world model", "robot foundation model", "robot learning", "imitation learning",
    "vision-language-action",
]
RELEVANCE_CORE = [
    "谐波减速器", "rv减速器", "行星减速器", "减速器", "行星滚柱丝杠", "滚柱丝杠",
    "丝杠", "关节模组", "灵巧手", "伺服电机", "无框力矩电机", "空心杯电机",
    "电子皮肤", "六维力传感器", "力矩传感器", "触觉传感器", "力觉传感器",
    "编码器", "机器人芯片", "机器人操作系统", "harmonic drive", "reducer",
    "ball screw", "dexterous hand", "servo motor", "tactile sensor",
    "force sensor", "encoder",
]
RELEVANCE_NATIVE_COMPANIES = [
    "宇树", "unitree", "优必选", "ubtech", "智元", "agibot", "银河通用", "galbot",
    "傅利叶", "fourier", "众擎", "engineai", "星动纪元", "robotera", "逐际动力",
    "limx", "松延动力", "noetix", "乐聚", "leju", "擎朗", "keenon", "云深处",
    "deep robotics", "开普勒", "kepler", "figure ai", "figure robotics",
    "boston dynamics", "agility robotics", "1x technologies", "physical intelligence",
]
RELEVANCE_BIGTECH = [
    "特斯拉", "tesla", "英伟达", "nvidia", "谷歌", "google", "deepmind", "openai",
    "meta", "微软", "microsoft", "苹果", "apple", "小米", "xiaomi", "华为", "huawei",
    "三星", "samsung", "亚马逊", "amazon",
]
RELEVANCE_WEAK = [
    "ai", "人工智能", "大模型", "智能体", "算法", "芯片", "传感器", "电机",
    "自动化", "智能硬件", "artificial intelligence", "large language model", "llm",
    "agent", "algorithm", "chip", "sensor", "motor", "automation",
]
RELEVANCE_POLICY = [
    "政策", "标准", "规划", "补贴", "融资", "ipo", "上市", "定增", "并购", "收购",
    "基金", "估值", "订单", "量产", "产能", "交付", "产业链", "供应链", "国产替代",
    "policy", "standard", "funding", "raises", "acquisition", "merger", "valuation",
    "order", "mass production", "supply chain",
]
RELEVANCE_NEG_AUTO = [
    "车型", "suv", "轿车", "新车", "降价", "销量", "车主", "试驾", "续航", "充电桩",
    "汽车", "car", "cars", "sedan", "vehicle", "vehicles", "auto sales", "test drive",
]
RELEVANCE_NEG_CHIP = [
    "数据中心", "显卡", "gpu", "算力", "服务器", "光刻", "晶圆", "存储芯片",
    "内存", "cpu", "data center", "data centres", "semiconductor", "wafer",
    "server", "memory",
]
# 与机器人无关的航天/航空主题（标题级），避免航展、商业航天混入
RELEVANCE_NEG_OTHER = [
    "商业航天", "航天", "火箭", "卫星", "航展", "commercial space", "rocket",
    "satellite", "spacex", "nasa",
]
# 手机/消费电子硬性排除词（price/display/battery 等泛词不在此列，
# 避免把“GPU 定价”“机器人电池”这类产业新闻一起挡掉）
RELEVANCE_NEG_CONSUMER_HARD = [
    "手机", "智能手机", "iphone", "小米18", "红米", "荣耀", "oppo", "vivo", "一加",
    "真我", "华为mate", "mate系列", "定价", "起售价", "售价", "发布会", "评测",
    "开箱", "图赏", "耳机", "手表", "平板", "笔记本", "电视", "空调", "冰箱",
    "数码", "smartphone", "phone", "pixel", "galaxy", "pricing", "unboxing",
    "earbuds", "smartwatch", "tablet", "laptop",
]
# 汽车类保留场景：与机器人/自动驾驶/车载 AI/智能制造/供应链相关即可保留
RELEVANCE_AUTO_CONTEXT = [
    "自动驾驶", "无人驾驶", "智能驾驶", "辅助驾驶", "车规", "车载", "智能座舱",
    "智能制造", "汽车产线", "整车厂", "车企", "汽车工厂", "焊装", "涂装", "总装",
    "汽车零部件", "线控", "域控", "机器人", "具身", "人形", "机械臂", "工厂",
    "autonomous driving", "self-driving", "autopilot", "adas", "in-vehicle",
    "vehicle ai", "smart manufacturing", "automotive", "car factory", "auto factory",
    "factory", "factories", "supply chain", "manufacturing",
]
# 数据中心类保留场景：AI 算力、GPU/芯片、服务器、液冷、电力与算力基础设施
RELEVANCE_DC_CONTEXT = [
    "ai 算力", "ai算力", "算力", "gpu", "显卡", "芯片", "服务器", "液冷", "电力",
    "能源", "基础设施", "训练集群", "推理", "加速卡", "hbm", "光模块", "交换机",
    "机柜", "散热", "compute", "inference", "training cluster", "liquid cooling",
    "power", "infrastructure", "accelerator", "semiconductor", "grid",
    "power grid", "electricity",
]
# 纯财报/纯采购类数据中心新闻仍需排除
RELEVANCE_DC_FIN = [
    "财报", "营收", "净利润", "毛利率", "业绩", "股价", "市值", "财报电话会",
    "earnings", "revenue", "profit", "quarterly results", "fiscal",
]
RELEVANCE_DIGEST_RE = re.compile(
    r"(早报|晚报|午报|日报|周报|快讯|速览|一览|盘点|汇总|简报|roundup|digest|briefing|newsletter)",
    re.I)
# 非新闻内容：招聘、账号迁移、奖项/福利/直播预告等，一进板块就是噪声
RELEVANCE_NON_NEWS_RE = re.compile(
    r"(迁移通知|新号见|账号迁移|停止更新|诚聘|招聘|虚位以待|加入我们|投递简历|"
    r"喜提|荣誉刷屏|获奖名单|喜报|抽奖|福利|免费领|直播预告|预约直播|报名通道|"
    r"活动报名|扫码进群|粉丝群)", re.I)
RELEVANCE_DIGEST_SPLIT = re.compile(r"\s*[｜|/；;]\s*")

# ---------------------------------------------------------------- 抓取源 ----
def bing(query):
    # 注意：带 cc/setlang 参数时 Bing 会返回 HTML 反爬页，只保留最简参数
    q = urllib.parse.quote(query, safe="")
    return f"https://www.bing.com/news/search?q={q}&format=rss"

def gnews(query, hl="zh-CN", gl="CN", ceid="CN:zh-Hans"):
    q = urllib.parse.quote(query)
    return (f"https://news.google.com/rss/search?q={q}&hl={hl}&gl={gl}&ceid={ceid}")

SITE_CHANNEL = "Bing 定向检索"


def bsite(domain, query="机器人"):
    """Bing 新闻检索锁定单一站点域名（境外可执行，用于国内站直连被拦时兜底）。"""
    return bing(f"site:{domain} {query}")


def looks_like_xml(text):
    """粗判响应是不是 RSS/Atom；Bing 被限流时会 302 到首页 HTML。"""
    return bool(re.match(r"\s*(<\?xml|<rss|<feed|<!DOCTYPE\s+rss)", text or "", re.I))


def bing_gnews_url(src):
    """把 Bing 通道的查询原样翻译成 Google News RSS 地址（失败时兜底用）。"""
    if src.get("channel") == "bing_site":
        gq = f"site:{src.get('domain', '')} {src.get('query') or '机器人'} when:7d"
    else:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(src["url"]).query).get("q", [""])[0]
        gq = q if re.search(r"\bwhen:\d", q or "") else f"{q} when:3d"
    if src.get("lang") == "en":
        return gnews(gq, hl="en-US", gl="US", ceid="US:en")
    return gnews(gq, hl="zh-CN", gl="CN", ceid="CN:zh-Hans")


def site_channel(sid, origin, domain, query="机器人", board="domestic", lang="zh",
                 filt="zh_title"):
    """定向检索通道：展示署名仍用原站名，取数通道在 source_report / 条目里单独标注。"""
    return {"id": sid, "name": f"{SITE_CHANNEL} · {origin}", "board": board, "lang": lang,
            "url": bsite(domain, query), "filter": filt, "origin": origin,
            "domain": domain, "channel": "bing_site", "query": query}


SOURCES = [
    # ---- 国内新闻 ----
    {"id": "qbitai", "name": "量子位", "board": "domestic", "lang": "zh",
     "url": "https://www.qbitai.com/feed", "filter": "zh_title"},
    {"id": "leiphone", "name": "雷峰网", "board": "domestic", "lang": "zh",
     "url": "https://www.leiphone.com/feed", "filter": "zh_title"},
    {"id": "ithome", "name": "IT之家", "board": "domestic", "lang": "zh",
     "url": "https://www.ithome.com/rss/", "filter": "zh_title"},
    {"id": "tmtpost", "name": "钛媒体", "board": "domestic", "lang": "zh",
     "url": "https://www.tmtpost.com/rss", "filter": "zh_title"},
    {"id": "bing-cn-1", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("人形机器人"), "filter": "zh"},
    {"id": "bing-cn-2", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("机器人产业链"), "filter": "zh"},
    {"id": "bing-cn-3", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("具身智能"), "filter": "zh"},
    {"id": "bing-cn-4", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("优必选 机器人"), "filter": "zh"},
    {"id": "bing-cn-5", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("机器人 融资"), "filter": "zh"},
    {"id": "bing-cn-6", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("机器人 量产"), "filter": "zh"},
    {"id": "bing-cn-7", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("外骨骼 机器人"), "filter": "zh"},

    # ---- 海外新闻 ----
    {"id": "ieee", "name": "IEEE Spectrum Robotics", "board": "overseas", "lang": "en",
     "url": "https://spectrum.ieee.org/feeds/topic/robotics.rss", "filter": None},
    {"id": "techcrunch", "name": "TechCrunch Robotics", "board": "overseas", "lang": "en",
     "url": "https://techcrunch.com/category/robotics/feed/", "filter": None},
    {"id": "verge", "name": "The Verge", "board": "overseas", "lang": "en",
     "url": "https://www.theverge.com/rss/index.xml", "filter": "en_title"},
    {"id": "bing-en-1", "name": "Bing News", "board": "overseas", "lang": "en",
     "url": bing("humanoid robot"), "filter": "en"},
    {"id": "bing-en-2", "name": "Bing News", "board": "overseas", "lang": "en",
     "url": bing("Figure AI humanoid robot"), "filter": "en"},
    {"id": "bing-en-3", "name": "Bing News", "board": "overseas", "lang": "en",
     "url": bing("Boston Dynamics robot"), "filter": "en_title"},
    {"id": "bing-en-4", "name": "Bing News", "board": "overseas", "lang": "en",
     "url": bing("robotics startup funding"), "filter": "en"},
    {"id": "bing-en-5", "name": "Bing News", "board": "overseas", "lang": "en",
     "url": bing("robotics industry humanoid deployment"), "filter": "en"},
    {"id": "bing-en-6", "name": "Bing News", "board": "overseas", "lang": "en",
     "url": bing("Atlas robot Boston Dynamics"), "filter": "en_title"},
    {"id": "bing-en-7", "name": "Bing News", "board": "overseas", "lang": "en",
     "url": bing("robotics warehouse automation"), "filter": "en"},

    # ---- 大厂重点 ----
    {"id": "openai", "name": "OpenAI News", "board": "bigtech", "lang": "en",
     "url": "https://openai.com/news/rss.xml", "filter": "robot_only"},
    {"id": "nvidia", "name": "NVIDIA Blog", "board": "bigtech", "lang": "en",
     "url": "https://blogs.nvidia.com/feed/", "filter": "robot_only"},
    {"id": "deepmind", "name": "Google DeepMind Blog", "board": "bigtech", "lang": "en",
     "url": "https://deepmind.google/blog/rss.xml", "filter": "robot_only"},
    {"id": "bing-bt-1", "name": "Bing News", "board": "bigtech", "lang": "zh",
     "url": bing("OpenAI 机器人"), "filter": "robot_only"},
    {"id": "bing-bt-1b", "name": "Bing News", "board": "bigtech", "lang": "zh",
     "url": bing("OpenAI 具身智能"), "filter": "robot_only"},
    {"id": "bing-bt-2", "name": "Bing News", "board": "bigtech", "lang": "en",
     "url": bing("OpenAI robotics"), "filter": "robot_only"},
    {"id": "bing-bt-3", "name": "Bing News", "board": "bigtech", "lang": "zh",
     "url": bing("英伟达 机器人"), "filter": "robot_only"},
    {"id": "bing-bt-4", "name": "Bing News", "board": "bigtech", "lang": "zh",
     "url": bing("特斯拉 Optimus 人形机器人"), "filter": "robot_only"},
    {"id": "bing-bt-5", "name": "Bing News", "board": "bigtech", "lang": "en",
     "url": bing("Google DeepMind robotics"), "filter": "robot_only"},
    {"id": "bing-bt-6", "name": "Bing News", "board": "bigtech", "lang": "en",
     "url": bing("Meta robotics embodied AI"), "filter": "robot_only"},
    {"id": "bing-bt-7", "name": "Bing News", "board": "bigtech", "lang": "zh",
     "url": bing("OpenAI Figure 机器人"), "filter": "robot_only"},
    {"id": "bing-bt-8", "name": "Bing News", "board": "bigtech", "lang": "en",
     "url": bing("NVIDIA Isaac GR00T humanoid"), "filter": "robot_only"},
    # 头部机器人公司（新增通道）
    {"id": "bing-bt-9", "name": "Bing News", "board": "bigtech", "lang": "zh",
     "url": bing("宇树科技 Unitree"), "filter": "robot_only"},
    {"id": "bing-bt-10", "name": "Bing News", "board": "bigtech", "lang": "zh",
     "url": bing("优必选 人形机器人"), "filter": "robot_only"},
    {"id": "bing-bt-11", "name": "Bing News", "board": "bigtech", "lang": "zh",
     "url": bing("智元机器人 AgiBot"), "filter": "robot_only"},
    {"id": "bing-bt-12", "name": "Bing News", "board": "bigtech", "lang": "en",
     "url": bing("Figure AI humanoid"), "filter": "robot_only"},
    {"id": "bing-bt-13", "name": "Bing News", "board": "bigtech", "lang": "en",
     "url": bing("Boston Dynamics Atlas"), "filter": "robot_only"},
    {"id": "bing-bt-14", "name": "Bing News", "board": "bigtech", "lang": "en",
     "url": bing("Agility Robotics Digit"), "filter": "robot_only"},
    {"id": "bing-bt-15", "name": "Bing News", "board": "bigtech", "lang": "en",
     "url": bing("1X Technologies humanoid NEO"), "filter": "robot_only"},
    {"id": "bing-bt-16", "name": "Bing News", "board": "bigtech", "lang": "en",
     "url": bing("Physical Intelligence robot"), "filter": "robot_only"},

    # ---- 国内财经 / 科技媒体（新增） ----
    {"id": "36kr", "name": "36氪", "board": "domestic", "lang": "zh",
     "url": "https://36kr.com/feed", "filter": "zh_title"},
    {"id": "huxiu", "name": "虎嗅", "board": "domestic", "lang": "zh",
     "url": "https://www.huxiu.com/rss/0.xml", "filter": "zh_title"},
    {"id": "jiqizhixin", "name": "机器之心", "board": "domestic", "lang": "zh",
     "url": "https://www.jiqizhixin.com/rss", "filter": "zh_title"},
    {"id": "zhidx", "name": "智东西", "board": "domestic", "lang": "zh",
     "url": "https://zhidx.com/feed", "filter": "zh_title"},
    {"id": "ifanr", "name": "爱范儿", "board": "domestic", "lang": "zh",
     "url": "https://www.ifanr.com/feed", "filter": "zh_title"},
    {"id": "jiemian", "name": "界面新闻", "board": "domestic", "lang": "zh",
     "url": "https://a.jiemian.com/index.php?m=article&a=rss", "filter": "zh_title"},
    {"id": "sina-tech", "name": "新浪科技", "board": "domestic", "lang": "zh",
     "url": "http://rss.sina.com.cn/tech/rollnews.xml", "filter": "zh_title"},
    {"id": "robotchina", "name": "中国机器人网", "board": "domestic", "lang": "zh",
     "url": "https://www.robot-china.com/rss.xml", "filter": "zh_title"},
    {"id": "ofweek-robot", "name": "OFweek 机器人", "board": "domestic", "lang": "zh",
     "url": "https://robot.ofweek.com/rss.xml", "filter": "zh_title"},
    {"id": "bing-cn-8", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("机器人 政策"), "filter": "zh"},
    {"id": "bing-cn-9", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("人形机器人 量产"), "filter": "zh"},
    {"id": "bing-cn-10", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("机器人 订单 交付"), "filter": "zh"},
    {"id": "bing-cn-11", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("机器人 行业 研报"), "filter": "zh"},
    {"id": "bing-cn-12", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("机器人 上市公司"), "filter": "zh"},
    {"id": "bing-cn-13", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("中国机器人产业联盟"), "filter": "zh"},
    {"id": "bing-cn-14", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("具身智能 融资"), "filter": "zh"},

    # ---- 海外机器人垂直媒体（新增） ----
    {"id": "therobotreport", "name": "The Robot Report", "board": "overseas", "lang": "en",
     "url": "https://www.therobotreport.com/feed/", "filter": None},
    {"id": "robotics247", "name": "Robotics 24/7", "board": "overseas", "lang": "en",
     "url": "https://www.robotics247.com/rss", "filter": None},
    {"id": "robohub", "name": "Robohub", "board": "overseas", "lang": "en",
     "url": "https://robohub.org/feed/", "filter": None},
    {"id": "venturebeat", "name": "VentureBeat AI", "board": "overseas", "lang": "en",
     "url": "https://venturebeat.com/category/ai/feed/", "filter": "en_title"},
    {"id": "engadget", "name": "Engadget", "board": "overseas", "lang": "en",
     "url": "https://www.engadget.com/rss.xml", "filter": "en_title"},
    {"id": "wired-ai", "name": "WIRED AI", "board": "overseas", "lang": "en",
     "url": "https://www.wired.com/feed/tag/ai/latest/rss", "filter": "en_title"},
    {"id": "arstechnica", "name": "Ars Technica", "board": "overseas", "lang": "en",
     "url": "https://feeds.arstechnica.com/arstechnica/technology-lab", "filter": "en_title"},
    {"id": "bing-en-8", "name": "Bing News", "board": "overseas", "lang": "en",
     "url": bing("humanoid robot funding deployment"), "filter": "en"},
    {"id": "bing-en-9", "name": "Bing News", "board": "overseas", "lang": "en",
     "url": bing("dexterous robot hand manipulation"), "filter": "en"},
    {"id": "bing-en-10", "name": "Bing News", "board": "overseas", "lang": "en",
     "url": bing("warehouse robotics automation orders"), "filter": "en"},

    # ---- 大厂官方博客 / 新闻室（新增） ----
    {"id": "bostondynamics", "name": "Boston Dynamics Blog", "board": "bigtech", "lang": "en",
     "url": "https://bostondynamics.com/blog/feed/", "filter": "robot_only"},
    {"id": "metaai", "name": "Meta AI Blog", "board": "bigtech", "lang": "en",
     "url": "https://ai.meta.com/blog/rss/", "filter": "robot_only"},
    {"id": "googleai", "name": "Google AI Blog", "board": "bigtech", "lang": "en",
     "url": "https://blog.google/technology/ai/rss/", "filter": "robot_only"},
    {"id": "msr", "name": "Microsoft Research Blog", "board": "bigtech", "lang": "en",
     "url": "https://www.microsoft.com/en-us/research/feed/", "filter": "robot_only"},
    {"id": "amazonscience", "name": "Amazon Science", "board": "bigtech", "lang": "en",
     "url": "https://www.amazon.science/index.rss", "filter": "robot_only"},
    {"id": "appleml", "name": "Apple Machine Learning", "board": "bigtech", "lang": "en",
     "url": "https://machinelearning.apple.com/rss.xml", "filter": "robot_only"},

    # ---- 大厂/头部公司检索补充（新增） ----
    {"id": "bing-bt-17", "name": "Bing News", "board": "bigtech", "lang": "zh",
     "url": bing("宇树科技 上市"), "filter": "robot_only"},
    {"id": "bing-bt-18", "name": "Bing News", "board": "bigtech", "lang": "zh",
     "url": bing("智元机器人 量产"), "filter": "robot_only"},
    {"id": "bing-bt-19", "name": "Bing News", "board": "bigtech", "lang": "zh",
     "url": bing("特斯拉 Optimus 量产"), "filter": "robot_only"},
    {"id": "bing-bt-20", "name": "Bing News", "board": "bigtech", "lang": "en",
     "url": bing("Figure 03 humanoid"), "filter": "robot_only"},
    {"id": "bing-bt-21", "name": "Bing News", "board": "bigtech", "lang": "zh",
     "url": bing("1X NEO 家庭 机器人"), "filter": "robot_only"},

    # ---- 国内主流财经/科技站：Bing 定向检索（每站一条 site: 通道，展示用原站署名） ----
    site_channel("site-cls", "财联社", "cls.cn"),
    site_channel("site-stcn", "证券时报", "stcn.com"),
    site_channel("site-yicai", "第一财经", "yicai.com"),
    site_channel("site-nbd", "每日经济新闻", "nbd.com.cn"),
    site_channel("site-eeo", "经济观察网", "eeo.com.cn"),
    site_channel("site-36kr", "36氪", "36kr.com"),
    site_channel("site-huxiu", "虎嗅", "huxiu.com"),
    site_channel("site-jiqizhixin", "机器之心", "jiqizhixin.com", query="具身智能"),
    site_channel("site-qbitai", "量子位", "qbitai.com", query="具身智能"),
    site_channel("site-jiemian", "界面新闻", "jiemian.com"),
    site_channel("site-ithome", "IT之家", "ithome.com"),
    site_channel("site-tmtpost", "钛媒体", "tmtpost.com"),
    site_channel("site-zhidx", "智东西", "zhidx.com"),
    site_channel("site-ofweek", "OFweek机器人网", "ofweek.com"),
    site_channel("site-leiphone", "雷峰网", "leiphone.com"),
    site_channel("site-geekpark", "极客公园", "geekpark.net"),
    site_channel("site-ifanr", "爱范儿", "ifanr.com"),
    site_channel("site-gongkong", "中国工控网", "gongkong.com"),
    site_channel("site-sina-fin", "新浪财经", "finance.sina.com.cn"),
    site_channel("site-eastmoney", "东方财富", "eastmoney.com"),
    site_channel("site-netease", "网易科技", "163.com"),
    site_channel("site-qq", "腾讯新闻", "qq.com"),
    site_channel("site-sohu", "搜狐科技", "sohu.com"),

    {"id": "bing-cn-20", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("site:cninfo.com.cn 机器人 公告"), "filter": "zh"},
    {"id": "bing-cn-21", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("互动易 机器人 回复"), "filter": "zh"},
    {"id": "bing-cn-22", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("世界机器人大会 人形机器人"), "filter": "zh"},
    {"id": "bing-cn-23", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("世界人工智能大会 具身智能"), "filter": "zh"},
    {"id": "bing-cn-24", "name": "Bing 新闻检索", "board": "domestic", "lang": "zh",
     "url": bing("高工机器人 人形机器人"), "filter": "zh"},

    # ---- 海外宏观 / 科技 / 机器人垂直（新增，走检索通道） ----
    {"id": "bing-en-11", "name": "Bing News", "board": "overseas", "lang": "en",
     "url": bing("site:reuters.com humanoid robot"), "filter": "en"},
    {"id": "bing-en-12", "name": "Bing News", "board": "overseas", "lang": "en",
     "url": bing("site:bloomberg.com humanoid robotics"), "filter": "en"},
    {"id": "bing-en-13", "name": "Bing News", "board": "overseas", "lang": "en",
     "url": bing("site:techxplore.com robotics"), "filter": "en"},
    {"id": "bing-en-14", "name": "Bing News", "board": "overseas", "lang": "en",
     "url": bing("site:sciencedaily.com robotics"), "filter": "en"},
    {"id": "bing-en-15", "name": "Bing News", "board": "overseas", "lang": "en",
     "url": bing("site:theverge.com humanoid robot"), "filter": "en"},
    {"id": "bing-en-16", "name": "Bing News", "board": "overseas", "lang": "en",
     "url": bing("embodied AI robot foundation model"), "filter": "en"},

    # ---- 一手直连补充（新增，非检索通道） ----
    {"id": "techxplore-robotics", "name": "TechXplore Robotics", "board": "overseas", "lang": "en",
     "url": "https://techxplore.com/rss-feed/robotics-news/", "filter": None},
    {"id": "sciencedaily-robotics", "name": "ScienceDaily Robotics", "board": "overseas", "lang": "en",
     "url": "https://www.sciencedaily.com/rss/computers_math/robotics.xml", "filter": None},
    {"id": "ieee-ai", "name": "IEEE Spectrum AI", "board": "overseas", "lang": "en",
     "url": "https://spectrum.ieee.org/feeds/topic/artificial-intelligence.rss", "filter": "en_title"},
    {"id": "tc-ai", "name": "TechCrunch AI", "board": "overseas", "lang": "en",
     "url": "https://techcrunch.com/category/artificial-intelligence/feed/", "filter": "en_title"},
    {"id": "siliconangle-ai", "name": "SiliconANGLE AI", "board": "overseas", "lang": "en",
     "url": "https://siliconangle.com/category/ai/feed/", "filter": "en_title"},
    {"id": "samsung-news", "name": "Samsung Newsroom", "board": "bigtech", "lang": "en",
     "url": "https://news.samsung.com/global/feed", "filter": "robot_only"},
    {"id": "gongkong", "name": "中国工控网", "board": "domestic", "lang": "zh",
     "url": "http://www.gongkong.com/rss/news.xml", "filter": "zh_title"},
    {"id": "xinhua-tech", "name": "新华网科技", "board": "domestic", "lang": "zh",
     "url": "http://www.news.cn/tech/news_tech.xml", "filter": "zh_title"},
    {"id": "people-tech", "name": "人民网科技", "board": "domestic", "lang": "zh",
     "url": "http://www.people.com.cn/rss/it.xml", "filter": "zh_title"},
    {"id": "geekpark", "name": "极客公园", "board": "domestic", "lang": "zh",
     "url": "http://www.geekpark.net/rss", "filter": "zh_title"},
    {"id": "chinanews-fin", "name": "中国新闻网财经", "board": "domestic", "lang": "zh",
     "url": "https://www.chinanews.com.cn/rss/finance.xml", "filter": "zh_title"},

    # ---- 境外可访问的中文转载/聚合源（直连 RSS，非检索通道） ----
    # 这些站点本身即转载/聚合方，署名用其站名，并标 reprint 以区别于首发媒体。
    {"id": "cnbeta", "name": "cnBeta", "board": "domestic", "lang": "zh",
     "url": "https://www.cnbeta.com.tw/backend.php", "filter": "zh_title", "reprint": True},
    {"id": "technews", "name": "科技新报", "board": "domestic", "lang": "zh",
     "url": "https://technews.tw/feed/", "filter": "zh_title"},
    {"id": "ithome-tw", "name": "iThome 台湾", "board": "domestic", "lang": "zh",
     "url": "https://www.ithome.com.tw/rss", "filter": "zh_title"},
    {"id": "cna-tech", "name": "中央社科技", "board": "domestic", "lang": "zh",
     "url": "https://feeds.feedburner.com/rsscna/technology", "filter": "zh_title"},
    {"id": "udn-fin", "name": "联合报财经", "board": "domestic", "lang": "zh",
     "url": "https://udn.com/rssfeed/news/2/6649?ch=news", "filter": "zh_title"},
    {"id": "techorange", "name": "科技橘报", "board": "domestic", "lang": "zh",
     "url": "https://buzzorange.com/techorange/feed/", "filter": "zh_title"},

    # ---- 高可用极速扩充通道（Google News RSS 实时矩阵 + 学术/垂直直连，兜底 Bing 失效） ----
    {"id": "gnews-cn-1", "name": "Google News · 人形机器人", "board": "domestic", "lang": "zh",
     "url": gnews("人形机器人 when:3d"), "filter": "zh"},
    {"id": "gnews-cn-2", "name": "Google News · 具身智能", "board": "domestic", "lang": "zh",
     "url": gnews("具身智能 when:3d"), "filter": "zh"},
    {"id": "gnews-cn-3", "name": "Google News · 头部整机厂", "board": "domestic", "lang": "zh",
     "url": gnews("(宇树 OR 智元 OR 银河通用 OR 优必选 OR 傅利叶) 机器人 when:3d"), "filter": "zh"},
    {"id": "gnews-cn-4", "name": "Google News · 供应链与部件", "board": "domestic", "lang": "zh",
     "url": gnews("(灵巧手 OR 谐波减速器 OR 丝杠 OR 执行器) 机器人 when:3d"), "filter": "zh"},
    {"id": "gnews-cn-5", "name": "Google News · 量产融资订单", "board": "domestic", "lang": "zh",
     "url": gnews("机器人 (量产 OR 融资 OR 订单 OR 交付 OR 上市) when:3d"), "filter": "zh"},
    {"id": "gnews-cn-cls", "name": "Google News · 财联社定向", "board": "domestic", "lang": "zh",
     "url": gnews("site:cls.cn (机器人 OR 具身智能) when:3d"), "filter": "zh"},
    {"id": "gnews-cn-wx", "name": "Google News · 微信文章补位", "board": "domestic", "lang": "zh",
     "url": gnews("site:mp.weixin.qq.com (人形机器人 OR 具身智能) when:7d"), "filter": "zh"},
    {"id": "gnews-en-1", "name": "Google News · Humanoid Robot", "board": "overseas", "lang": "en",
     "url": gnews('"humanoid robot" when:3d', hl="en-US", gl="US", ceid="US:en"), "filter": "en"},
    {"id": "gnews-en-2", "name": "Google News · Embodied AI", "board": "overseas", "lang": "en",
     "url": gnews('"embodied AI" OR "dexterous hand" robot when:3d', hl="en-US", gl="US", ceid="US:en"), "filter": "en"},
    {"id": "gnews-bt-1", "name": "Google News · Tesla/Figure", "board": "bigtech", "lang": "en",
     "url": gnews('("Tesla Optimus" OR "Figure AI" OR "1X NEO") robot when:3d', hl="en-US", gl="US", ceid="US:en"), "filter": "robot_only"},
    {"id": "gnews-bt-2", "name": "Google News · BD/NVIDIA/DeepMind", "board": "bigtech", "lang": "en",
     "url": gnews('("Boston Dynamics" OR "NVIDIA Isaac" OR "GR00T" OR "DeepMind") robot when:3d', hl="en-US", gl="US", ceid="US:en"), "filter": "robot_only"},
    # ---- 权威行业媒体 / 产业链细分 / 国内外主机厂扩充（近 7 天高频高命中） ----
    {"id": "gnews-cn-ggrobot", "name": "Google News · 高工机器人/机器人大讲堂", "board": "domestic", "lang": "zh",
     "url": gnews('("高工机器人" OR "机器人大讲堂" OR "中国机器人网") (人形机器人 OR 具身智能 OR 机器人) when:7d'), "filter": "zh"},
    {"id": "gnews-cn-ai-media", "name": "Google News · 量子位/机器之心/智东西", "board": "domestic", "lang": "zh",
     "url": gnews('("量子位" OR "机器之心" OR "智东西" OR "雷峰网") (人形机器人 OR 具身智能 OR 灵巧手 OR 宇树 OR 智元) when:7d'), "filter": "zh"},
    {"id": "gnews-cn-fin-media", "name": "Google News · 财联社/一财/证券时报", "board": "domestic", "lang": "zh",
     "url": gnews('("财联社" OR "第一财经" OR "证券时报" OR "每日经济新闻") (人形机器人 OR 具身智能 OR 机器人量产 OR 机器人订单) when:7d'), "filter": "zh"},
    {"id": "gnews-cn-oem", "name": "Google News · 国产人形机器人主机厂", "board": "bigtech", "lang": "zh",
     "url": gnews('("宇树科技" OR "智元机器人" OR "优必选" OR "银河通用" OR "傅利叶" OR "众擎机器人" OR "乐聚机器人" OR "星动纪元") when:7d'), "filter": "robot_only"},
    {"id": "gnews-cn-supply-actuator", "name": "Google News · 灵巧手与执行器链", "board": "domestic", "lang": "zh",
     "url": gnews('(灵巧手 OR 腱绳 OR 空心杯电机 OR 无框力矩电机 OR 线性执行器) 机器人 when:7d'), "filter": "zh"},
    {"id": "gnews-cn-supply-reducer", "name": "Google News · 减速器与滚柱丝杠", "board": "domestic", "lang": "zh",
     "url": gnews('(谐波减速器 OR 行星滚柱丝杠 OR 绿的谐波 OR 双环传动 OR 北特科技 OR 贝斯特 OR 五洲新春) 机器人 when:7d'), "filter": "zh"},
    {"id": "gnews-cn-supply-sensor", "name": "Google News · 传感器与机器人芯片", "board": "domestic", "lang": "zh",
     "url": gnews('(六维力传感器 OR 触觉传感器 OR 电子皮肤 OR 柯力传感 OR 机器人芯片 OR 激光雷达) 机器人 when:7d'), "filter": "zh"},
    {"id": "gnews-cn-auto-robot", "name": "Google News · 车企跨界人形机器人", "board": "bigtech", "lang": "zh",
     "url": gnews('(小鹏 Iron OR 华为 具身智能 OR 小米 机器人 OR 比亚迪 机器人 OR 广汽 机器人 OR 奇瑞 机器人) when:7d'), "filter": "robot_only"},
    {"id": "gnews-cn-startups", "name": "Google News · 具身智能新锐与融资", "board": "domestic", "lang": "zh",
     "url": gnews('(逐际动力 OR 千寻智能 OR 它石智航 OR 松延动力 OR 灵心巧手 OR 自变量机器人 OR 智平方 OR 加速进化) when:7d'), "filter": "zh"},
    {"id": "gnews-cn-ashare", "name": "Google News · A股机器人订单与公告", "board": "domestic", "lang": "zh",
     "url": gnews('(三花智控 OR 拓普集团 OR 鸣志电器 OR 汇川技术 OR 兆威机电 OR 蓝思科技 OR 埃斯顿) 机器人 when:7d'), "filter": "zh"},
    {"id": "gnews-cn-vla", "name": "Google News · 具身大模型与世界模型", "board": "domestic", "lang": "zh",
     "url": gnews('(VLA 模型 OR 具身大模型 OR 世界模型 OR 空间智能) 机器人 when:7d'), "filter": "zh"},
    {"id": "gnews-cn-factory", "name": "Google News · 机器人进厂实训与交付", "board": "domestic", "lang": "zh",
     "url": gnews('(人形机器人 进厂 OR 产线 部署 OR 批量交付 OR 万台量产) when:7d'), "filter": "zh"},
    {"id": "mit-robotics", "name": "MIT News Robotics", "board": "overseas", "lang": "en",
     "url": "https://news.mit.edu/topic/mitrobotics-rss.xml", "filter": None},
    {"id": "gnews-en-optimus", "name": "Google News · Tesla Optimus", "board": "bigtech", "lang": "en",
     "url": gnews('("Tesla Optimus" OR "Optimus humanoid") when:7d', hl="en-US", gl="US", ceid="US:en"), "filter": "robot_only"},
    {"id": "gnews-en-humanoids", "name": "Google News · Figure / 1X / Agility / Apptronik", "board": "bigtech", "lang": "en",
     "url": gnews('("Figure AI" OR "1X Technologies" OR "Agility Robotics" OR "Apptronik" OR "Sanctuary AI") humanoid robot when:7d', hl="en-US", gl="US", ceid="US:en"), "filter": "robot_only"},
    {"id": "gnews-en-physical-ai", "name": "Google News · Physical Intelligence / Skild / NVIDIA GR00T", "board": "bigtech", "lang": "en",
     "url": gnews('("Physical Intelligence" OR "Skild AI" OR "NVIDIA GR00T" OR "Gemini Robotics") robot when:7d', hl="en-US", gl="US", ceid="US:en"), "filter": "robot_only"},
    {"id": "gnews-en-funding", "name": "Google News · Global Robotics Funding & M&A", "board": "overseas", "lang": "en",
     "url": gnews('(robotics startup raises OR humanoid robot funding OR robotics acquisition) when:7d', hl="en-US", gl="US", ceid="US:en"), "filter": "en"},
    {"id": "gnews-en-dexterous", "name": "Google News · Dexterous Hand & Tactile AI", "board": "overseas", "lang": "en",
     "url": gnews('("dexterous hand" OR "robotic manipulation" OR "tactile sensor" OR "VLA model") robotics when:7d', hl="en-US", gl="US", ceid="US:en"), "filter": "en"},
    {"id": "robotics-automation-news", "name": "Robotics & Automation News", "board": "overseas", "lang": "en",
     "url": "https://roboticsandautomationnews.com/feed/", "filter": None},
    {"id": "gnews-guolian-minsheng", "name": "国联民生证券 · 机器人研报与观点", "board": "domestic", "lang": "zh",
     "url": gnews('("国联民生" OR "国联民生证券" OR "汽车琰究") (机器人 OR 人形机器人 OR 具身智能 OR 灵巧手 OR 丝杠) when:30d'), "filter": None},
    {"id": "gnews-cn-24h-wire", "name": "Google News · 国内机器人48h快讯", "board": "domestic", "lang": "zh",
     "url": gnews('(人形机器人 OR 具身智能 OR 机器人量产) (发布 OR 签约 OR 融资 OR 中标 OR 定点 OR 送样) when:2d'), "filter": "zh"},
    {"id": "gnews-cn-fast-media", "name": "Google News · 华尔街见闻/界面/澎湃/钛媒体/晚点", "board": "domestic", "lang": "zh",
     "url": gnews('("华尔街见闻" OR "界面新闻" OR "澎湃新闻" OR "钛媒体" OR "晚点LatePost" OR "虎嗅") (人形机器人 OR 具身智能) when:7d'), "filter": "zh"},
    {"id": "gnews-cn-exchange", "name": "Google News · 东方财富/同花顺/互动易/公告", "board": "domestic", "lang": "zh",
     "url": gnews('("东方财富" OR "同花顺" OR "互动易" OR "巨潮资讯" OR "调研纪要") (人形机器人 OR 丝杠 OR 灵巧手 OR 减速器) when:7d'), "filter": "zh"},
    {"id": "gnews-cn-policy", "name": "Google News · 国家及地方具身智能政策", "board": "domestic", "lang": "zh",
     "url": gnews('(工信部 OR 发改委 OR 北京 OR 上海 OR 深圳 OR 浙江 OR 江苏) (人形机器人 OR 具身智能) (政策 OR 补贴 OR 基金 OR 产业园) when:7d'), "filter": "zh"},
    {"id": "gnews-en-48h-wire", "name": "Google News · Global Robotics 48h Wire", "board": "overseas", "lang": "en",
     "url": gnews('("humanoid robot" OR "embodied AI" OR "physical AI") (launch OR funding OR partnership OR production OR factory) when:2d', hl="en-US", gl="US", ceid="US:en"), "filter": "en"},
    {"id": "gnews-en-bigtech-ai", "name": "Google News · NVIDIA/DeepMind/OpenAI/Apple Robotics", "board": "bigtech", "lang": "en",
     "url": gnews('("NVIDIA" OR "Google DeepMind" OR "OpenAI" OR "Meta" OR "Apple") ("humanoid robot" OR "robotics" OR "embodied AI") when:7d', hl="en-US", gl="US", ceid="US:en"), "filter": "robot_only"},
    {"id": "gnews-en-asia-oem", "name": "Google News · Boston Dynamics/Hyundai/SoftBank/Toyota", "board": "bigtech", "lang": "en",
     "url": gnews('("Boston Dynamics" OR "Hyundai" OR "SoftBank Robotics" OR "Toyota Research" OR "Honda") (humanoid OR robotics) when:7d', hl="en-US", gl="US", ceid="US:en"), "filter": "robot_only"},
    {"id": "gnews-en-industrial-4", "name": "Google News · ABB/FANUC/KUKA/Yaskawa AI Robotics", "board": "overseas", "lang": "en",
     "url": gnews('("ABB Robotics" OR "FANUC" OR "KUKA" OR "Yaskawa" OR "Universal Robots") (AI OR humanoid OR embodied) when:7d', hl="en-US", gl="US", ceid="US:en"), "filter": "en"},
    {"id": "gnews-en-opensource-vla", "name": "Google News · LeRobot/Isaac/OpenVLA/World Model", "board": "overseas", "lang": "en",
     "url": gnews('("LeRobot" OR "Isaac Lab" OR "OpenVLA" OR "MuJoCo" OR "Genesis physics") robotics when:7d', hl="en-US", gl="US", ceid="US:en"), "filter": "en"},
    {"id": "techcrunch-robotics-rss", "name": "TechCrunch Robotics", "board": "overseas", "lang": "en",
     "url": "https://techcrunch.com/category/robotics/feed/", "filter": None},
    {"id": "ieee-spectrum-robotics-rss", "name": "IEEE Spectrum Robotics", "board": "overseas", "lang": "en",
     "url": "https://spectrum.ieee.org/feeds/topic/robotics.rss", "filter": None},
    {"id": "therobotreport-rss", "name": "The Robot Report", "board": "overseas", "lang": "en",
     "url": "https://www.therobotreport.com/feed/", "filter": None},
    {"id": "arxiv-cs-ro", "name": "arXiv cs.RO 机器人论文", "board": "overseas", "lang": "en",
     "url": "https://rss.arxiv.org/rss/cs.RO", "filter": "en_title"},
]

# ---------------------------------------------------------------- 工具 ----
def fetch(url, timeout=25, retries=1):
    last_err = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Accept": "application/rss+xml, application/xml, text/xml, */*",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Accept-Encoding": "gzip, deflate",
            })
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                enc = (resp.headers.get("Content-Encoding") or "").lower()
                if "gzip" in enc:
                    raw = gzip.decompress(raw)
                elif "deflate" in enc:
                    raw = zlib.decompress(raw, zlib.MAX_WBITS | 32)
                return raw.decode("utf-8", "ignore")
        except Exception as e:  # noqa: BLE001
            last_err = e
            if attempt < retries:
                time.sleep(1.2)
    raise last_err


def strip_html(text):
    if not text:
        return ""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = text.replace("\u00a0", " ").replace("\u3000", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def shorten(text, limit):
    text = strip_html(text)
    if len(text) <= limit:
        return text
    cut = text[:limit]
    # 尽量断在句末
    for sep in ["。", "！", "？", ". ", "；", "; "]:
        idx = cut.rfind(sep)
        if idx > limit * 0.55:
            return cut[: idx + len(sep)].strip()
    return cut.rstrip(" ,，、;；") + "…"


def parse_date(raw):
    if not raw:
        return None
    raw = raw.strip()
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:  # noqa: BLE001
        pass
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:  # noqa: BLE001
        return None


NS = {"dc": "http://purl.org/dc/elements/1.1/",
      "content": "http://purl.org/rss/1.0/modules/content/",
      "atom": "http://www.w3.org/2005/Atom",
      "media": "http://search.yahoo.com/mrss/"}


def nodes_text(node, paths):
    for path in paths:
        el = node.find(path, NS)
        if el is not None:
            txt = "".join(el.itertext()).strip()
            if txt:
                return txt
    return ""


def parse_feed(xml_text):
    """解析 RSS 2.0 / Atom，返回统一结构的条目列表。"""
    text = xml_text.strip().lstrip("\ufeff")
    # 部分源（如 cnBeta）会输出未转义的 &，直接解析会失败，先修补再解析
    text = re.sub(r"&(?!(?:#\d+|#x[0-9A-Fa-f]+|[A-Za-z][A-Za-z0-9]*);)", "&amp;", text)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    root = ET.fromstring(text)
    items = []
    entries = root.findall(".//item")
    is_atom = False
    if not entries:
        entries = root.findall(".//{http://www.w3.org/2005/Atom}entry")
        is_atom = True
    for node in entries:
        if is_atom:
            title = nodes_text(node, ["{http://www.w3.org/2005/Atom}title"])
            link_el = node.find("{http://www.w3.org/2005/Atom}link[@rel='alternate']", NS)
            if link_el is None:
                link_el = node.find("{http://www.w3.org/2005/Atom}link", NS)
            link = link_el.get("href", "") if link_el is not None else ""
            date_raw = nodes_text(node, ["{http://www.w3.org/2005/Atom}published",
                                         "{http://www.w3.org/2005/Atom}updated"])
            desc = nodes_text(node, ["{http://www.w3.org/2005/Atom}summary",
                                     "{http://www.w3.org/2005/Atom}content"])
            media_name = ""
        else:
            title = nodes_text(node, ["title"])
            link = nodes_text(node, ["link"]) or nodes_text(node, ["guid"])
            date_raw = nodes_text(node, ["pubDate", "dc:date", "atom:updated"])
            desc = nodes_text(node, ["description", "content:encoded"])
            # Bing RSS 带 <News:Source>原始媒体名；Google News RSS 带 <source>
            media_name = strip_html(nodes_text(node, ["{*}Source", "source"]))
        desc = strip_html(desc)
        items.append({
            "title": strip_html(title),
            "link": link.strip(),
            "published_raw": date_raw,
            "summary_raw": desc,
            "media": media_name,
        })
    return items


def clean_media(name):
    """Bing 偶尔返回媒体标识符（如 'cj'、'kucoin'），这类不作来源展示。"""
    m = re.sub(r"\s+", " ", name or "").strip()
    if not m or len(m) <= 2:
        return ""
    if m.lower() in {"cj", "molihua", "kucoin", "theaiinsider", "news.bjd", "msn"}:
        return ""
    return m


def unwrap_bing(link):
    """Bing RSS 的 link 是 apiclick 跳转，取出 url= 参数得到原文直链。"""
    if "bing.com/news/apiclick" not in link:
        return link
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(link).query)
    return qs.get("url", [link])[0]


def unwrap_gnews_title(title):
    """Google News 标题尾部带 ' - 媒体名'，去掉。"""
    return re.sub(r"\s+-\s+[^-]{2,40}$", "", title).strip()


def match_keywords(text, words):
    low = text.lower()
    return [w for w in words if w.lower() in low]


ASCII_ALIAS = re.compile(r"^[a-z0-9][a-z0-9 .+-]*$")


def alias_hit(low_text, alias):
    """英文别名按词边界匹配，避免 figure/metadata 之类的误命中。"""
    if ASCII_ALIAS.match(alias):
        return re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", low_text)
    return alias in low_text


def bigtech_hit(text):
    """返回命中的「机器人大厂」标准名（可能多个）。"""
    low = (text or "").lower()
    hits = []
    for name, keys in ROBOT_COMPANIES.items():
        if any(alias_hit(low, k) for k in keys):
            hits.append(name)
    return hits


def norm_title(t):
    t = t.lower()
    t = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", t)
    return t


# 与机器人无关的技术名词，先清掉再判定，避免 robots.txt / RPA 之类误命中
FALSE_POSITIVE = re.compile(
    r"robots\.txt|robotic process automation|robots meta|robotframework|robot framework",
    re.I)


def prep_text(text):
    return FALSE_POSITIVE.sub(" ", text or "")


def en_word_hit(low, term):
    """英文按词边界匹配，robotic 不会命中 robotics 之外的脏词。"""
    return re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", low) is not None


def is_robot_related(text, lang):
    low = prep_text(text).lower()
    if lang == "zh":
        return bool(match_keywords(low, ROBOT_ZH))
    return any(en_word_hit(low, w) for w in ROBOT_EN)


def is_robot_strong(text, lang):
    """摘要级强相关判定：必须是机器人本体/核心零部件/具身智能这类词。"""
    low = prep_text(text).lower()
    if lang == "zh":
        return bool(match_keywords(low, STRONG_ZH))
    return any(en_word_hit(low, w) for w in STRONG_EN)


# ------------------------------------------------------------ 信息核对 ----
# 同一事件在不同独立站点出现 → 已交叉印证；只有一家 → 单一来源未核实
CJK_CHAR = re.compile(r"[\u4e00-\u9fff]")
SIM_STOP = {"the", "a", "an", "and", "of", "for", "to", "in", "on", "with", "is",
            "are", "its", "it", "this", "that", "as", "at", "by", "from", "new",
            "says", "say", "will", "be", "has", "have", "after", "over", "into"}
VERIFY_THRESHOLD = 0.30      # 标题相似度阈值（经人工核对该站点数据集调校）
MAX_VERIFY_SOURCES = 5


def title_units(text):
    """标题指纹：中文取 2 字窗口，英文取词，用于判断是否同一事件。"""
    low = re.sub(r"[^\w\u4e00-\u9fff]+", " ", (text or "").lower())
    units = set()
    zh = "".join(CJK_CHAR.findall(low))
    for i in range(len(zh) - 1):
        units.add(zh[i:i + 2])
    for w in re.findall(r"[a-z0-9]+", low):
        if len(w) >= 2 and w not in SIM_STOP:
            units.add(w)
    return units


def title_sim(a, b):
    ua, ub = title_units(a), title_units(b)
    if not ua or not ub:
        return 0.0
    return len(ua & ub) / len(ua | ub)


def site_of(url):
    try:
        host = urllib.parse.urlparse(url or "").netloc.lower()
    except Exception:  # noqa: BLE001
        return ""
    return host[4:] if host.startswith("www.") else host


def host_matches(url, domain):
    """链接是否属于指定站点域名（用于定向检索结果的署名核验）。"""
    host = site_of(url)
    if not host or not domain:
        return False
    return host == domain or host.endswith("." + domain) or domain.endswith("." + host)


def event_clusters(records):
    """按标题指纹把同一事件的条目聚成一组（速览与信息核对共用同一套聚类口径）。"""
    groups = []
    for rec in sorted(records, key=lambda r: r["published"], reverse=True):
        key_text = rec["title"] + " " + (rec.get("title_original") or "")
        best, best_sim = None, 0.0
        for g in groups:
            sim = title_sim(key_text, g["key"])
            if sim > best_sim:
                best, best_sim = g, sim
        if best is not None and best_sim >= VERIFY_THRESHOLD:
            best["items"].append(rec)
        else:
            groups.append({"key": key_text, "items": [rec]})
    return groups


def attach_verification(records):
    """给每条资讯附上「信息核对」信息：同事件的其他独立来源与原文链接。

    说明：只统计真实抓到的条目，按站点域名判独立；没有第二家就如实标单一来源。
    """
    for g in event_clusters(records):
        sources, seen = [], set()
        for rec in sorted(g["items"], key=lambda r: r["published"]):
            host = site_of(rec["url"])
            if not host or host in seen:
                continue
            seen.add(host)
            name = rec["source"] or host
            if name in ("Bing 新闻检索", "Bing News"):
                name = host          # 检索通道没解析出媒体名时，用原站域名更可核对
            name = clean_source_name(name)
            sources.append({"name": name, "url": rec["url"],
                            "published": rec["published"], "host": host})
        sources = sources[:MAX_VERIFY_SOURCES]
        level = "cross" if len(sources) >= 2 else "single"
        for rec in g["items"]:
            own = site_of(rec["url"])
            ordered = ([s for s in sources if s["host"] == own]
                       + [s for s in sources if s["host"] != own])
            rec["verify"] = {"level": level, "count": len(sources),
                             "sources": ordered}


# ------------------------------------------------------------ 本轮速览 ----
# 规则式速览：事件聚类 → 打分（多家印证 / 时效 / 硬信息 / 本体与大厂）→ 3-6 条要点。
# 要点只从真实条目的标题与摘要派生，链接直接取自这些条目，不生成任何新事实。
HARD_ZH = ["量产", "量产线", "交付", "下线", "投产", "产线", "工厂", "出货",
           "订单", "签约", "中标", "融资", "轮融资", "亿元", "IPO", "上市",
           "财报", "营收", "发布", "首发", "开售", "预售", "落地", "试点",
           "扩产", "合作", "收购", "降价", "涨价"]
HARD_EN = ["mass production", "production line", "factory", "gigafactory",
           "deploy", "deployment", "rollout", "launch", "unveil", "funding",
           "raises", "raised", "series a", "series b", "series c", "ipo",
           "order", "orders", "shipping", "deliver", "delivery", "contract",
           "partnership", "acquisition", "acquire", "revenue", "earnings",
           "commercial"]
BODY_ZH = ["人形机器人", "机器人本体", "灵巧手", "四足机器人", "机器狗",
           "具身智能", "机械臂"]
BODY_EN = ["humanoid", "humanoids", "dexterous", "quadruped", "manipulation",
           "embodied"]

# 同一家大厂的同一类事件只留一条，避免速览被同一件事占满
TOPIC_GROUPS = {
    "ipo": ["ipo", "上市", "纳斯达克", "goes public", "publicly listed",
            "stock market", "listing"],
    "funding": ["融资", "funding", "raises", "raised", "series a", "series b", "series c"],
    "massprod": ["量产", "mass production", "production line", "下线", "交付",
                 "deliver", "deployment", "rollout", "出货", "订单", "产线"],
    "launch": ["发布", "launch", "unveil", "首发", "开售", "预售"],
    "earnings": ["财报", "营收", "revenue", "earnings", "亏损", "销量"],
    "policy": ["政策", "监管", "标准", "regulation", "standard"],
    "org": ["撤销", "解散", "裁员", "离职", "重组", "团队调整", "layoff", "restructur"],
}

SUMMARY_MAX_POINTS = 6
SUMMARY_LINK_LIMIT = 4
CANDIDATE_MAX = 16
TOP_MIN, TOP_MAX = 3, 5
# 日报时间窗口：覆盖近 3 天（72 小时）的新闻；当日条目置顶，其余按时间倒序
WINDOW_DAYS = 3
WINDOW_HOURS = WINDOW_DAYS * 24

# 日报「影响判断」的规则口径：按事件类型给出通用判断，不含任何未在原文出现的事实
IMPACT_BY_TOPIC = {
    "massprod": "量产/交付信号直接影响产业链订单预期，重点跟踪产能爬坡与实际出货节奏。",
    "funding": "融资进展反映一级市场对赛道的定价，关注资金投向与后续量产兑现。",
    "ipo": "资本化进程推进，短期影响板块关注度，后续跟踪募资用途与业绩披露。",
    "launch": "新品或新模型发布带来产品力对比窗口，关注性能参数与商业化落地进度。",
    "earnings": "经营数据影响盈利预期，留意收入结构、毛利率与订单能见度。",
    "policy": "政策口径变化可能影响行业准入、补贴与采购节奏，需持续跟踪细则。",
    "org": "组织与团队调整反映大厂在具身智能路线上的取舍，关注后续资源投入变化。",
}
IMPACT_FALLBACK = "产业动态更新，暂未形成明确业绩或订单信号。"

SIGNAL_ORDER = [("massprod", "量产/交付"), ("funding", "融资"), ("ipo", "上市/资本化"),
                ("policy", "政策"), ("earnings", "财报"), ("launch", "新品"),
                ("org", "组织调整")]
SIGNAL_LABEL = dict(SIGNAL_ORDER)

# 媒体标题里常见的栏目前缀（如「观察 | …」「重磅 | …」），日报正文里去掉
COLUMN_PREFIX = re.compile(r"^[\u4e00-\u9fff]{2,6}\s*[|｜]\s*")


def clean_headline(title):
    return COLUMN_PREFIX.sub("", (title or "").strip()).strip()


# 行情/盘面评论式措辞：这类内容是股价与盘面点评，不是新闻事件，
# 既不能进「新闻焦点」，也不该占用重点新闻与观点位。
MARKET_COMMENTARY_RE = re.compile(
    r"走势稳健|走势强劲|走势疲弱|震荡|盘整|拉升|跳水|涨停|跌停|涨幅|跌幅|大涨|大跌|"
    r"股价|市值|成交额|成交量|换手率|主力资金|北向资金|资金流入|资金流出|融资余额|"
    r"机构调研|板块异动|盘中|收盘|开盘|早盘|尾盘|午评|收评|早评|复盘|龙虎榜|K线|均线|"
    r"市场情绪|情绪回暖|情绪低迷|情绪修复|概念股|龙头股|题材股|估值修复|超跌反弹|"
    r"技术性回调|行情回顾|行情展望|行情研判", re.I)


def is_market_commentary(text):
    """判断是否为行情评论式表述（用来把这类内容挡在「新闻焦点」之外）。"""
    return bool(MARKET_COMMENTARY_RE.search(text or ""))


def clean_source_name(name):
    """把「澎湃新闻 on MSN」这类聚合站后缀去掉，保留原始媒体名。"""
    name = (name or "").strip()
    return re.sub(r"\s+on\s+MSN$", "", name, flags=re.I).strip()


# ------------------------------------------------------------ 产业链映射 ----
# 受影响中国上市公司白名单（代码已用东方财富行情接口逐个核验）。
# DeepSeek 只能从这里选公司，避免编造不存在的公司或凭印象写代码。
COMPANY_CHAIN = [
    # 上游零部件：减速器
    {"code": "688017", "name": "绿的谐波", "segment": "减速器", "biz": "谐波减速器", "confidence": "高"},
    {"code": "002472", "name": "双环传动", "segment": "减速器", "biz": "齿轮与减速器", "confidence": "高"},
    {"code": "002896", "name": "中大力德", "segment": "减速器", "biz": "减速器与电机", "confidence": "高"},
    {"code": "000837", "name": "秦川机床", "segment": "减速器", "biz": "机床与减速器", "confidence": "中"},
    {"code": "301368", "name": "丰立智能", "segment": "减速器", "biz": "精密齿轮", "confidence": "中"},
    {"code": "001306", "name": "夏厦精密", "segment": "减速器", "biz": "精密齿轮", "confidence": "中"},
    {"code": "002031", "name": "巨轮智能", "segment": "减速器", "biz": "轮胎模具与RV减速器", "confidence": "中"},
    {"code": "603915", "name": "国茂股份", "segment": "减速器", "biz": "减速机", "confidence": "中"},
    {"code": "301255", "name": "通力科技", "segment": "减速器", "biz": "减速机", "confidence": "中"},
    {"code": "002164", "name": "宁波东力", "segment": "减速器", "biz": "齿轮箱", "confidence": "中"},
    {"code": "002765", "name": "蓝黛科技", "segment": "减速器", "biz": "传动与减速器", "confidence": "中"},
    {"code": "603809", "name": "豪能股份", "segment": "减速器", "biz": "同步器与行星传动", "confidence": "中"},
    # 丝杠 / 线性执行器
    {"code": "603667", "name": "五洲新春", "segment": "丝杠", "biz": "轴承与丝杠", "confidence": "中"},
    {"code": "601100", "name": "恒立液压", "segment": "丝杠", "biz": "液压件与丝杠", "confidence": "中"},
    {"code": "300580", "name": "贝斯特", "segment": "丝杠", "biz": "精密零部件与丝杠", "confidence": "中"},
    {"code": "603009", "name": "北特科技", "segment": "丝杠", "biz": "汽车零部件与丝杠", "confidence": "中"},
    {"code": "920593", "name": "鼎智科技", "segment": "丝杠", "biz": "线性执行器与丝杠", "confidence": "高"},
    {"code": "300100", "name": "双林股份", "segment": "丝杠", "biz": "汽车零部件与滚柱丝杠", "confidence": "中"},
    {"code": "301261", "name": "恒工精密", "segment": "丝杠", "biz": "精密铸件与丝杠", "confidence": "中"},
    {"code": "300809", "name": "华辰装备", "segment": "丝杠", "biz": "磨床（丝杠加工设备）", "confidence": "中"},
    {"code": "688305", "name": "科德数控", "segment": "丝杠", "biz": "五轴机床", "confidence": "中"},
    {"code": "002520", "name": "日发精机", "segment": "丝杠", "biz": "机床与航空装备", "confidence": "中"},
    {"code": "002903", "name": "宇环数控", "segment": "丝杠", "biz": "磨床（丝杠加工）", "confidence": "中"},
    # 轴承
    {"code": "002046", "name": "国机精工", "segment": "轴承", "biz": "轴承与磨料磨具", "confidence": "中"},
    {"code": "300421", "name": "力星股份", "segment": "轴承", "biz": "精密滚子", "confidence": "中"},
    {"code": "002553", "name": "南方精工", "segment": "轴承", "biz": "滚针轴承", "confidence": "中"},
    {"code": "002633", "name": "申科股份", "segment": "轴承", "biz": "滑动轴承", "confidence": "中"},
    {"code": "301548", "name": "崇德科技", "segment": "轴承", "biz": "动压滑动轴承", "confidence": "中"},
    {"code": "300850", "name": "新强联", "segment": "轴承", "biz": "大型回转支承", "confidence": "中"},
    # 伺服 / 电机
    {"code": "300124", "name": "汇川技术", "segment": "伺服/电机", "biz": "伺服系统与控制器", "confidence": "高"},
    {"code": "002979", "name": "雷赛智能", "segment": "伺服/电机", "biz": "运动控制与伺服", "confidence": "高"},
    {"code": "688160", "name": "步科股份", "segment": "伺服/电机", "biz": "伺服系统与人机界面", "confidence": "中"},
    {"code": "300660", "name": "江苏雷利", "segment": "伺服/电机", "biz": "微特电机", "confidence": "中"},
    {"code": "603728", "name": "鸣志电器", "segment": "伺服/电机", "biz": "步进电机", "confidence": "高"},
    {"code": "688698", "name": "伟创电气", "segment": "伺服/电机", "biz": "变频器与伺服", "confidence": "中"},
    {"code": "600580", "name": "卧龙电驱", "segment": "伺服/电机", "biz": "电机与驱动", "confidence": "中"},
    {"code": "002249", "name": "大洋电机", "segment": "伺服/电机", "biz": "微特电机", "confidence": "中"},
    {"code": "002801", "name": "微光股份", "segment": "伺服/电机", "biz": "微电机", "confidence": "中"},
    {"code": "002892", "name": "科力尔", "segment": "伺服/电机", "biz": "伺服电机", "confidence": "中"},
    {"code": "603819", "name": "神力股份", "segment": "伺服/电机", "biz": "电机定转子", "confidence": "中"},
    {"code": "002196", "name": "方正电机", "segment": "伺服/电机", "biz": "微特电机", "confidence": "中"},
    {"code": "002576", "name": "通达动力", "segment": "伺服/电机", "biz": "电机铁芯", "confidence": "中"},
    {"code": "002334", "name": "英威腾", "segment": "伺服/电机", "biz": "变频器与伺服", "confidence": "中"},
    {"code": "300484", "name": "蓝海华腾", "segment": "伺服/电机", "biz": "伺服驱动器", "confidence": "中"},
    # 灵巧手 / 执行器
    {"code": "003021", "name": "兆威机电", "segment": "灵巧手", "biz": "微型传动系统", "confidence": "高"},
    {"code": "002050", "name": "三花智控", "segment": "执行器", "biz": "机电执行器与热管理", "confidence": "中"},
    {"code": "601689", "name": "拓普集团", "segment": "执行器", "biz": "汽车零部件与机器人执行器", "confidence": "中"},
    # 本体与整机（含直接竞争对手）
    {"code": "002747", "name": "埃斯顿", "segment": "本体", "biz": "工业机器人", "confidence": "高"},
    {"code": "300607", "name": "拓斯达", "segment": "本体", "biz": "工业机器人与自动化", "confidence": "高"},
    {"code": "688165", "name": "埃夫特-U", "segment": "本体", "biz": "工业机器人", "confidence": "高"},
    {"code": "002527", "name": "新时达", "segment": "本体", "biz": "机器人控制与整机", "confidence": "中"},
    {"code": "002698", "name": "博实股份", "segment": "本体", "biz": "工业机器人与智能装备", "confidence": "中"},
    {"code": "688218", "name": "江苏北人", "segment": "本体", "biz": "焊接机器人系统", "confidence": "中"},
    {"code": "688090", "name": "瑞松科技", "segment": "本体", "biz": "机器人系统集成", "confidence": "中"},
    {"code": "002403", "name": "爱仕达", "segment": "本体", "biz": "炊具与工业机器人", "confidence": "中"},
    {"code": "688169", "name": "石头科技", "segment": "本体", "biz": "扫地机器人", "confidence": "高"},
    {"code": "603486", "name": "科沃斯", "segment": "本体", "biz": "服务机器人", "confidence": "高"},
    {"code": "603666", "name": "亿嘉和", "segment": "本体", "biz": "电力巡检机器人", "confidence": "中"},
    {"code": "09880.HK", "name": "优必选", "segment": "本体", "biz": "人形机器人整机", "confidence": "高"},
    {"code": "02432.HK", "name": "越疆", "segment": "本体", "biz": "协作机器人", "confidence": "中"},
    {"code": "601608", "name": "中信重工", "segment": "本体", "biz": "特种机器人", "confidence": "中"},
    {"code": "002997", "name": "瑞鹄模具", "segment": "本体", "biz": "模具与机器人集成", "confidence": "中"},
    # 传感器
    {"code": "603662", "name": "柯力传感", "segment": "传感器", "biz": "力传感器", "confidence": "高"},
    {"code": "300007", "name": "汉威科技", "segment": "传感器", "biz": "传感器", "confidence": "中"},
    {"code": "688322", "name": "奥比中光-W", "segment": "传感器", "biz": "3D 视觉", "confidence": "高"},
    {"code": "300354", "name": "东华测试", "segment": "传感器", "biz": "测试仪器与力传感器", "confidence": "中"},
    {"code": "301413", "name": "安培龙", "segment": "传感器", "biz": "压力与温度传感器", "confidence": "中"},
    {"code": "688582", "name": "芯动联科", "segment": "传感器", "biz": "MEMS 惯性传感器", "confidence": "中"},
    {"code": "688052", "name": "纳芯微", "segment": "传感器", "biz": "传感与信号链芯片", "confidence": "中"},
    {"code": "300667", "name": "必创科技", "segment": "传感器", "biz": "MEMS 传感器", "confidence": "中"},
    {"code": "300503", "name": "昊志机电", "segment": "传感器", "biz": "六维力传感器与谐波减速器", "confidence": "中"},
    {"code": "688286", "name": "敏芯股份", "segment": "传感器", "biz": "MEMS 传感器", "confidence": "中"},
    {"code": "688002", "name": "睿创微纳", "segment": "传感器", "biz": "红外探测与传感", "confidence": "中"},
    {"code": "002414", "name": "高德红外", "segment": "传感器", "biz": "红外探测器与系统", "confidence": "中"},
    # 电子皮肤 / 柔性传感
    {"code": "605488", "name": "福莱新材", "segment": "电子皮肤", "biz": "柔性触觉传感器", "confidence": "中"},
    {"code": "300657", "name": "弘信电子", "segment": "电子皮肤", "biz": "柔性电子与传感器", "confidence": "中"},
    {"code": "603683", "name": "晶华新材", "segment": "电子皮肤", "biz": "柔性功能材料", "confidence": "中"},
    # 控制器
    {"code": "300161", "name": "华中数控", "segment": "控制器", "biz": "数控系统与控制器", "confidence": "中"},
    {"code": "603416", "name": "信捷电气", "segment": "控制器", "biz": "PLC 与伺服系统", "confidence": "中"},
    {"code": "688320", "name": "禾川科技", "segment": "控制器", "biz": "伺服与运动控制", "confidence": "中"},
    {"code": "002851", "name": "麦格米特", "segment": "控制器", "biz": "工控电源与驱动", "confidence": "中"},
    {"code": "301510", "name": "固高科技", "segment": "控制器", "biz": "运动控制", "confidence": "中"},
    {"code": "300508", "name": "维宏股份", "segment": "控制器", "biz": "运动控制", "confidence": "中"},
    {"code": "300353", "name": "东土科技", "segment": "控制器", "biz": "工业控制与总线", "confidence": "中"},
    # 机器视觉
    {"code": "688400", "name": "凌云光", "segment": "机器视觉", "biz": "机器视觉", "confidence": "高"},
    {"code": "688003", "name": "天准科技", "segment": "机器视觉", "biz": "机器视觉装备", "confidence": "高"},
    {"code": "688686", "name": "奥普特", "segment": "机器视觉", "biz": "机器视觉", "confidence": "高"},
    {"code": "300802", "name": "矩子科技", "segment": "机器视觉", "biz": "机器视觉", "confidence": "中"},
    {"code": "603297", "name": "永新光学", "segment": "机器视觉", "biz": "光学镜头与显微系统", "confidence": "中"},
    {"code": "300790", "name": "宇瞳光学", "segment": "机器视觉", "biz": "光学镜头", "confidence": "中"},
    {"code": "002338", "name": "奥普光电", "segment": "机器视觉", "biz": "光电测控与光学", "confidence": "中"},
    {"code": "600288", "name": "大恒科技", "segment": "机器视觉", "biz": "工业相机与视觉系统", "confidence": "中"},
    {"code": "688088", "name": "虹软科技", "segment": "机器视觉", "biz": "视觉算法", "confidence": "中"},
    {"code": "300691", "name": "联合光电", "segment": "机器视觉", "biz": "光学镜头", "confidence": "中"},
    {"code": "688307", "name": "中润光学", "segment": "机器视觉", "biz": "光学镜头", "confidence": "中"},
    {"code": "002362", "name": "汉王科技", "segment": "机器视觉", "biz": "视觉识别", "confidence": "中"},
    {"code": "688502", "name": "茂莱光学", "segment": "机器视觉", "biz": "精密光学元件", "confidence": "中"},
    {"code": "688010", "name": "福光股份", "segment": "机器视觉", "biz": "光学镜头", "confidence": "中"},
    {"code": "301421", "name": "波长光电", "segment": "机器视觉", "biz": "红外与激光光学", "confidence": "中"},
    # 软件 / 具身智能
    {"code": "300496", "name": "中科创达", "segment": "软件/具身智能", "biz": "操作系统与边缘 AI", "confidence": "中"},
    {"code": "002230", "name": "科大讯飞", "segment": "软件/具身智能", "biz": "人工智能与语音", "confidence": "中"},
    {"code": "09660.HK", "name": "地平线机器人-W", "segment": "软件/具身智能", "biz": "智驾与机器人芯片", "confidence": "中"},
    {"code": "603893", "name": "瑞芯微", "segment": "软件/具身智能", "biz": "边缘 AI 芯片", "confidence": "中"},
    {"code": "300458", "name": "全志科技", "segment": "软件/具身智能", "biz": "智能应用处理器", "confidence": "中"},
    {"code": "688018", "name": "乐鑫科技", "segment": "软件/具身智能", "biz": "IoT 芯片", "confidence": "中"},
    {"code": "688343", "name": "云天励飞-U", "segment": "软件/具身智能", "biz": "AI 视觉芯片", "confidence": "中"},
    {"code": "688327", "name": "云从科技-UW", "segment": "软件/具身智能", "biz": "人机协同算法", "confidence": "中"},
    # 结构件 / 精密制造
    {"code": "600933", "name": "爱柯迪", "segment": "结构件", "biz": "铝合金精密压铸", "confidence": "中"},
    {"code": "603305", "name": "旭升集团", "segment": "结构件", "biz": "铝压铸件", "confidence": "中"},
    {"code": "603348", "name": "文灿股份", "segment": "结构件", "biz": "铝压铸件", "confidence": "中"},
    {"code": "300953", "name": "震裕科技", "segment": "结构件", "biz": "精密结构件", "confidence": "中"},
    {"code": "300258", "name": "精锻科技", "segment": "结构件", "biz": "精密锻造", "confidence": "中"},
    {"code": "300718", "name": "长盛轴承", "segment": "轴承", "biz": "自润滑轴承", "confidence": "中"},
    {"code": "300115", "name": "长盈精密", "segment": "结构件", "biz": "精密结构件", "confidence": "中"},
    {"code": "002600", "name": "领益智造", "segment": "结构件", "biz": "精密功能件", "confidence": "中"},
    {"code": "002965", "name": "祥鑫科技", "segment": "结构件", "biz": "精密冲压结构件", "confidence": "中"},
    {"code": "301029", "name": "怡合达", "segment": "结构件", "biz": "FA 自动化零部件", "confidence": "中"},
    {"code": "300709", "name": "精研科技", "segment": "结构件", "biz": "MIM 精密结构件", "confidence": "中"},
    {"code": "688210", "name": "统联精密", "segment": "结构件", "biz": "MIM 精密结构件", "confidence": "中"},
    {"code": "603626", "name": "科森科技", "segment": "结构件", "biz": "精密结构件", "confidence": "中"},
    {"code": "002947", "name": "恒铭达", "segment": "结构件", "biz": "精密功能件", "confidence": "中"},
    # 连接器与线缆
    {"code": "002475", "name": "立讯精密", "segment": "连接器", "biz": "连接器与精密制造", "confidence": "中"},
    {"code": "688668", "name": "鼎通科技", "segment": "连接器", "biz": "高速连接器", "confidence": "中"},
    {"code": "688800", "name": "瑞可达", "segment": "连接器", "biz": "连接器", "confidence": "中"},
    {"code": "300679", "name": "电连技术", "segment": "连接器", "biz": "连接器", "confidence": "中"},
    {"code": "002897", "name": "意华股份", "segment": "连接器", "biz": "连接器", "confidence": "中"},
    # 上游材料
    {"code": "000970", "name": "中科三环", "segment": "材料", "biz": "钕铁硼永磁材料", "confidence": "中"},
    {"code": "600366", "name": "宁波韵升", "segment": "材料", "biz": "稀土永磁材料", "confidence": "中"},
    {"code": "300748", "name": "金力永磁", "segment": "材料", "biz": "高性能磁材", "confidence": "中"},
    {"code": "300224", "name": "正海磁材", "segment": "材料", "biz": "钕铁硼永磁", "confidence": "中"},
    {"code": "688077", "name": "大地熊", "segment": "材料", "biz": "钕铁硼永磁", "confidence": "中"},
    {"code": "000795", "name": "英洛华", "segment": "材料", "biz": "稀土永磁与电机", "confidence": "中"},
    {"code": "600206", "name": "有研新材", "segment": "材料", "biz": "稀有金属材料", "confidence": "中"},
    {"code": "600114", "name": "东睦股份", "segment": "材料", "biz": "粉末冶金", "confidence": "中"},
    {"code": "300328", "name": "宜安科技", "segment": "材料", "biz": "镁合金", "confidence": "中"},
    {"code": "300811", "name": "铂科新材", "segment": "材料", "biz": "金属软磁粉芯", "confidence": "中"},
    {"code": "002182", "name": "宝武镁业", "segment": "材料", "biz": "镁铝合金", "confidence": "中"},
    {"code": "688786", "name": "悦安新材", "segment": "材料", "biz": "金属粉末", "confidence": "中"},
    # 热管理
    {"code": "002126", "name": "银轮股份", "segment": "热管理", "biz": "热管理", "confidence": "中"},
    {"code": "002536", "name": "飞龙股份", "segment": "热管理", "biz": "热管理部件", "confidence": "中"},
    {"code": "002011", "name": "盾安环境", "segment": "热管理", "biz": "热管理部件", "confidence": "中"},
    # 下游应用与场景
    {"code": "600699", "name": "均胜电子", "segment": "应用场景", "biz": "汽车电子", "confidence": "中"},
    {"code": "002009", "name": "天奇股份", "segment": "应用场景", "biz": "汽车自动化装备", "confidence": "中"},
    {"code": "300486", "name": "东杰智能", "segment": "应用场景", "biz": "物流自动化系统", "confidence": "中"},
    {"code": "688360", "name": "德马科技", "segment": "应用场景", "biz": "物流输送装备", "confidence": "中"},
    {"code": "02590.HK", "name": "极智嘉-W", "segment": "应用场景", "biz": "仓储物流机器人", "confidence": "中"},
    {"code": "603960", "name": "克来机电", "segment": "应用场景", "biz": "汽车电子装备", "confidence": "中"},
    {"code": "300853", "name": "申昊科技", "segment": "应用场景", "biz": "电力巡检机器人", "confidence": "中"},
    {"code": "688290", "name": "景业智能", "segment": "应用场景", "biz": "核工业机器人", "confidence": "中"},
    {"code": "688557", "name": "兰剑智能", "segment": "应用场景", "biz": "物流机器人", "confidence": "中"},
    {"code": "688251", "name": "井松智能", "segment": "应用场景", "biz": "AGV/AMR", "confidence": "中"},
    {"code": "300276", "name": "三丰智能", "segment": "应用场景", "biz": "智能输送与 AGV", "confidence": "中"},
    {"code": "603611", "name": "诺力股份", "segment": "应用场景", "biz": "仓储物流装备", "confidence": "中"},
    {"code": "300532", "name": "今天国际", "segment": "应用场景", "biz": "智能物流系统", "confidence": "中"},
    {"code": "603066", "name": "音飞储存", "segment": "应用场景", "biz": "仓储货架与自动化", "confidence": "中"},
]

SEGMENT_ORDER = ["本体", "减速器", "伺服/电机", "丝杠", "轴承", "灵巧手", "执行器",
                 "传感器", "电子皮肤", "控制器", "机器视觉", "软件/具身智能",
                 "结构件", "连接器", "材料", "热管理", "应用场景"]
SEGMENT_MAP = {}
for _co in COMPANY_CHAIN:
    SEGMENT_MAP.setdefault(_co["segment"], []).append(_co)

SEGMENT_WORDS = {
    "本体": ["人形机器人", "机器人本体", "整机", "humanoid", "humanoids"],
    "减速器": ["减速器", "谐波", "RV", "行星减速", "gear"],
    "伺服/电机": ["伺服", "电机", "编码器", "驱动器", "actuator", "motor"],
    "丝杠": ["丝杠", "滚柱", "线性执行器", "行星滚柱", "ball screw"],
    "轴承": ["轴承", "滚子", "滚针", "自润滑"],
    "灵巧手": ["灵巧手", "灵巧", "dexterous", "末端执行器", "gripper"],
    "执行器": ["执行器", "关节模组", "机电执行器", "joint module"],
    "传感器": ["传感器", "力觉", "触觉", "六维力", "3D视觉", "视觉感知", "惯性", "sensor"],
    "电子皮肤": ["电子皮肤", "柔性传感", "柔性触觉", "electronic skin"],
    "控制器": ["控制器", "运动控制", "控制芯片", "controller"],
    "机器视觉": ["机器视觉", "视觉检测", "工业相机", "machine vision"],
    "软件/具身智能": ["具身智能", "大模型", "VLA", "世界模型", "算法", "操作系统",
                       "仿真", "embodied", "foundation model"],
    "结构件": ["结构件", "压铸", "轻量化", "镁合金", "铝合金"],
    "连接器": ["连接器", "线缆", "线束", "connector"],
    "材料": ["磁材", "钕铁硼", "永磁", "稀土", "磁性材料", "伺服材料"],
    "热管理": ["热管理", "散热", "液冷"],
    "应用场景": ["工厂", "汽车", "物流", "仓储", "零售", "便利店", "家庭",
                 "医疗", "巡检", "教育", "商业", "产线"],
}

BULL_WORDS = ["量产", "交付", "订单", "中标", "签约", "融资", "上市", "IPO",
              "发布", "首发", "扩产", "投产", "增长", "扭亏", "超预期", "合作",
              "收购", "试点", "补贴", "支持", "落地", "部署", "商用", "突破",
              "funding", "deploy", "launch", "order", "raises", "partnership"]
BEAR_WORDS = ["亏损", "下滑", "裁员", "解散", "取消", "延期", "召回", "事故",
              "处罚", "调查", "降价", "过剩", "限制", "禁止", "退出", "失败",
              "下修", "layoff", "lawsuit", "recall", "delay", "cancel"]
DIRECTIONS = ("利好", "利空", "中性")


def candidate_segments(c):
    text = " ".join([c["rep"].get("title") or "",
                     c["rep"].get("summary") or "",
                     c["rep"].get("title_original") or "",
                     " ".join(r.get("title") or "" for r in c["items"])]).lower()
    # 具体环节优先；只有具体环节都没命中、且确实提到本体/人形机器人时，才算「本体」。
    # 完全无关的条目不归类，避免把新闻硬塞给整机公司。
    hit = [seg for seg in SEGMENT_ORDER
           if seg != "本体"
           and any(w.lower() in text for w in SEGMENT_WORDS.get(seg, []))]
    if hit:
        return hit
    if any(w.lower() in text for w in SEGMENT_WORDS.get("本体", [])):
        return ["本体"]
    return []


def candidate_direction(c):
    text = " ".join([c["rep"].get("title") or "",
                     c["rep"].get("summary") or "",
                     c["rep"].get("title_original") or ""]).lower()
    bear = any(w.lower() in text for w in BEAR_WORDS)
    bull = any(w.lower() in text for w in BULL_WORDS)
    if bear and not bull:
        return "利空"
    if bull and not bear:
        return "利好"
    if bear and bull:
        # 同时出现时，负面事件与「延期/下滑」等词优先提示风险
        negative = ["召回", "处罚", "取消", "解散", "事故", "延期", "放缓",
                    "下滑", "失败", "裁员", "亏损", "召回"]
        return "利空" if any(w in text for w in negative) else "利好"
    return "中性"


# 新闻按产业链环节归组：(关键词, 权重)，顺序即同分时的优先级（越靠前越具体）
NEWS_SEGMENTS = [
    ("大模型与算法", [("具身智能", 3), ("大模型", 3), ("世界模型", 3), ("vla", 3),
                     ("端到端", 3), ("基础模型", 3), ("embodied ai", 3), ("world model", 3),
                     ("强化学习", 2), ("模型训练", 2), ("神经网络", 2), ("智能体", 2),
                     ("ai agent", 2), ("算法", 2), ("仿真", 2), ("数字孪生", 2),
                     ("foundation model", 3), ("vision-language", 3),
                     ("reinforcement learning", 3), ("ai model", 2), ("neural", 2),
                     ("sim2real", 2), ("algorithm", 2), ("training", 1)]),
    ("感知与传感器", [("电子皮肤", 3), ("六维力", 3), ("力矩传感", 3), ("3d视觉", 3),
                     ("激光雷达", 3), ("机器视觉", 3), ("传感器", 3), ("力觉", 3),
                     ("触觉", 3), ("视觉感知", 2), ("惯性测量", 2), ("毫米波", 2),
                     ("imu", 2), ("摄像头", 2), ("感知", 1),
                     ("lidar", 3), ("tactile", 3), ("sensor", 3), ("vision system", 3),
                     ("camera", 2), ("perception", 2)]),
    ("执行器与关节", [("灵巧手", 3), ("滚柱丝杠", 3), ("行星滚柱", 3), ("关节模组", 3),
                     ("执行器", 3), ("线性执行", 3), ("末端执行", 3), ("丝杠", 3),
                     ("关节", 2), ("夹爪", 2), ("手部", 2),
                     ("actuator", 3), ("gripper", 3), ("dexterous", 3),
                     ("joint module", 3), ("end effector", 3), ("robotic hand", 3)]),
    ("减速器与传动", [("谐波减速", 3), ("rv减速", 3), ("行星减速", 3), ("减速器", 3),
                     ("谐波", 2), ("齿轮", 2), ("传动", 2), ("导轨", 2), ("轴承", 2),
                     ("gearbox", 3), ("harmonic drive", 3), ("reducer", 3)]),
    ("伺服与电机", [("伺服电机", 3), ("无框力矩", 3), ("微特电机", 3), ("驱动模组", 2),
                    ("伺服", 3), ("电机", 2), ("驱动器", 2), ("电控", 2),
                    ("servo", 3), ("motor", 2), ("encoder", 2), ("drive system", 2)]),
    ("材料与结构件", [("钕铁硼", 3), ("稀土", 3), ("永磁", 3), ("镁合金", 3),
                     ("粉末冶金", 3), ("碳纤维", 3), ("peek", 3), ("铝合金", 2),
                     ("压铸", 2), ("mim", 2), ("结构件", 2), ("轻量化", 2),
                     ("注塑", 2), ("磁材", 2), ("材料", 1),
                     ("magnesium", 3), ("carbon fiber", 3), ("aluminum", 2),
                     ("die-cast", 2), ("material", 1)]),
    ("量产与供应链", [("量产", 3), ("扩产", 3), ("产能", 2), ("产线", 2), ("投产", 2),
                     ("交付", 2), ("订单", 2), ("供应链", 2), ("代工", 2), ("备货", 2),
                     ("出货", 2), ("定点", 2), ("供货", 2),
                     ("mass production", 3), ("production line", 3),
                     ("manufacturing", 2), ("supply chain", 2),
                     ("delivery", 1)]),
    ("融资与政策", [("融资", 3), ("ipo", 3), ("funding", 3), ("raises", 3), ("领投", 3),
                   ("轮融资", 3), ("估值", 2), ("上市", 2), ("政策", 2), ("补贴", 2),
                   ("规划", 2), ("募资", 2), ("定增", 2), ("收购", 2), ("并购", 2),
                   ("基金", 2), ("投资", 1), ("股东", 1),
                   ("valuation", 2), ("acquisition", 2), ("investment", 1),
                   ("series a", 3), ("series b", 3), ("series c", 3)]),
    ("落地应用与场景", [("落地", 3), ("场景", 2), ("工厂", 2), ("物流", 2), ("仓储", 2),
                     ("零售", 2), ("家庭", 2), ("医疗", 2), ("巡检", 2), ("教育", 2),
                     ("商用", 2), ("部署", 2), ("服务业", 2), ("应用", 1),
                     ("deployment", 3), ("deploy", 3), ("warehouse", 2), ("logistics", 2),
                     ("factory", 2), ("retail", 2), ("hospital", 2), ("pilot", 2),
                     ("field trial", 2), ("home", 1)]),
    ("本体与整机", [("人形机器人", 3), ("四足机器人", 3), ("机器狗", 3), ("协作机器人", 3),
                   ("工业机器人", 3), ("服务机器人", 3), ("扫地机器人", 3),
                   ("机器人本体", 3), ("双足", 3), ("轮式机器人", 3), ("机械臂", 3),
                   ("humanoid", 3), ("robot dog", 3), ("cobot", 3),
                   ("industrial robot", 3), ("service robot", 3),
                   ("整机", 2), ("机器人", 1), ("robot", 1), ("robotics", 1)]),
]


def classify_news_segment(title, summary=""):
    """按关键词权重把一条新闻归到一个主环节；同分时按 NEWS_SEGMENTS 顺序取前者。"""
    text = f"{title} {summary}".lower()
    best, score = "其他", 0
    for name, words in NEWS_SEGMENTS:
        s = sum(w for word, w in words if word in text)
        if s > score:
            best, score = name, s
    return best


def _rel_terms(text, terms):
    """返回文本命中的词（英文按词边界，中文按子串），去重保序。"""
    low = prep_text(text or "").lower()
    out = []
    for term in terms:
        t = term.lower()
        if re.fullmatch(r"[a-z0-9][a-z0-9 .+\-]*", t):
            ok = en_word_hit(low, t)
        else:
            ok = t in low
        if ok and term not in out:
            out.append(term)
    return out


def _rel_join(terms, limit=5):
    seen, out = set(), []
    for t in terms:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return "、".join(out[:limit])


def relevance_assess(title, summary="", source_id="", board="", lang="zh"):
    """机器人/具身主线相关性闸门。

    返回 (是否保留, 说明字典)。说明字典含 score / why / flags / segment，
    会随条目写入 data.json，页面可展示“为什么判为相关”。
    """
    title = (title or "").strip()
    summary = (summary or "").strip()
    if not title:
        return False, {"score": 0, "why": ["标题为空"], "flags": ["空标题"], "segment": "其他"}

    why, flags = [], []
    strong_t = _rel_terms(title, RELEVANCE_STRONG_ZH + RELEVANCE_STRONG_EN)
    emb_t = _rel_terms(title, RELEVANCE_EMBODIED)
    core_t = _rel_terms(title, RELEVANCE_CORE)
    native_t = _rel_terms(title, RELEVANCE_NATIVE_COMPANIES)
    big_t = _rel_terms(title, RELEVANCE_BIGTECH)
    weak_t = _rel_terms(title, RELEVANCE_WEAK)
    policy_t = _rel_terms(title, RELEVANCE_POLICY)

    # 综合早报/多主题：机器人只是其中一段时整条挡掉，避免手机定价借“机械臂”混入
    if RELEVANCE_DIGEST_RE.search(title):
        segs = [p.strip() for p in RELEVANCE_DIGEST_SPLIT.split(title) if len(p.strip()) >= 4]
        if len(segs) >= 2:
            robot_segs = [p for p in segs
                          if _rel_terms(p, RELEVANCE_STRONG_ZH + RELEVANCE_STRONG_EN
                                        + RELEVANCE_EMBODIED + RELEVANCE_CORE
                                        + RELEVANCE_NATIVE_COMPANIES)]
            # 汽车/数据中心的产业段（自动驾驶、车载 AI、算力基础设施等）不再视为噪声
            ctx_segs = [p for p in segs if p not in robot_segs
                        and _rel_terms(p, RELEVANCE_AUTO_CONTEXT + RELEVANCE_DC_CONTEXT)]
            bad_segs = [p for p in segs if p not in robot_segs and p not in ctx_segs
                        and _rel_terms(p, RELEVANCE_NEG_CONSUMER_HARD)]
            ratio = (len(robot_segs) + len(ctx_segs)) / len(segs)
            if ratio < 0.6 or bad_segs:
                detail = f"综合早报/多主题：机器人/产业主题仅 {len(robot_segs) + len(ctx_segs)}/{len(segs)} 段"
                if bad_segs:
                    detail += "，夹带手机定价/消费电子等无关内容"
                return False, {"score": 0, "why": [detail], "flags": ["综合早报"],
                               "segment": classify_news_segment(title, summary)}
            flags.append("综合早报")
            why.append(f"综合条目：机器人/产业主题 {len(robot_segs) + len(ctx_segs)}/{len(segs)} 段")

    score = 0
    if strong_t:
        score += 6
        why.append("标题命中：" + _rel_join(strong_t))
    elif emb_t:
        score += 5
        why.append("标题命中具身智能：" + _rel_join(emb_t))
    elif core_t:
        score += 5
        why.append("标题命中核心零部件：" + _rel_join(core_t))

    if native_t:
        score += 4
        why.append("标题点名机器人公司：" + _rel_join(native_t))
    elif big_t:
        score += 1
        flags.append("大厂背景")

    if weak_t and not (strong_t or emb_t or core_t):
        score += 1
        why.append("标题含泛科技词：" + _rel_join(weak_t, 3))

    # 大厂官方博客是泛科技源：标题需直接讲机器人/具身，或明确落在汽车/数据中心产业场景
    ctx_pre_t = _rel_terms(title, RELEVANCE_AUTO_CONTEXT + RELEVANCE_DC_CONTEXT)
    ctx_pre_s = _rel_terms(summary, RELEVANCE_AUTO_CONTEXT + RELEVANCE_DC_CONTEXT)
    if board == "bigtech" and not (strong_t or emb_t or core_t or native_t
                                   or ctx_pre_t or ctx_pre_s):
        return False, {"score": score,
                       "why": ["大厂源标题未直接讲机器人/具身智能或汽车/数据中心"],
                       "flags": ["大厂泛科技"], "segment": classify_news_segment(title, summary)}
    if board == "bigtech" and not (strong_t or emb_t or core_t or native_t) and (ctx_pre_t or ctx_pre_s):
        score += 3
        why.append("大厂 + 汽车/数据中心产业场景：" + _rel_join(ctx_pre_t + ctx_pre_s))

    # 摘要补强：标题没点名，但摘要明确是机器人本体/核心零部件/具身智能
    summary_hits = _rel_terms(summary, RELEVANCE_STRONG_ZH + RELEVANCE_STRONG_EN
                              + RELEVANCE_EMBODIED + RELEVANCE_CORE)
    if summary_hits and score < 5:
        score += 3
        why.append("摘要命中：" + _rel_join(summary_hits))
    if policy_t and summary_hits and score < 5:
        score += 2
        why.append("政策/资本 + 机器人主体")

    robot_main = bool(strong_t or emb_t or core_t)
    consumer_t = _rel_terms(title, RELEVANCE_NEG_CONSUMER_HARD)
    auto_t = _rel_terms(title, RELEVANCE_NEG_AUTO)
    dc_t = _rel_terms(title, RELEVANCE_NEG_CHIP)
    auto_ctx_t = _rel_terms(title, RELEVANCE_AUTO_CONTEXT)
    dc_ctx_t = _rel_terms(title, RELEVANCE_DC_CONTEXT)
    summary_auto = _rel_terms(summary, RELEVANCE_AUTO_CONTEXT)
    summary_dc = _rel_terms(summary, RELEVANCE_DC_CONTEXT)
    dc_fin_t = _rel_terms(title, RELEVANCE_DC_FIN)

    # 手机定价、数码评测、消费电子发布会：一律挡掉
    if consumer_t and not robot_main:
        return False, {"score": score,
                       "why": ["消费电子/手机主题：" + _rel_join(consumer_t)],
                       "flags": ["消费电子"], "segment": classify_news_segment(title, summary)}

    # 航天/航空主题与机器人无关时挡掉（航展、商业航天、火箭、卫星等）
    other_t = _rel_terms(title, RELEVANCE_NEG_OTHER)
    if other_t and not robot_main:
        return False, {"score": score,
                       "why": ["非机器人主题（航天/航空）：" + _rel_join(other_t)],
                       "flags": ["航天航空"], "segment": classify_news_segment(title, summary)}

    # 汽车：只有纯车型发布/降价/销量等消费者新闻排除；
    # 与机器人、自动驾驶、车载 AI、智能制造、供应链相关则保留
    if auto_t and not (robot_main or auto_ctx_t or summary_auto or summary_hits):
        return False, {"score": score,
                       "why": ["纯汽车消费新闻：" + _rel_join(auto_t)],
                       "flags": ["纯汽车"], "segment": classify_news_segment(title, summary)}

    # 数据中心：与 AI 算力/GPU/服务器/液冷/电力基础设施相关则保留；
    # 纯财报、纯采购、与 AI 无关的 IDC 新闻仍排除
    if dc_t:
        if dc_fin_t and not (robot_main or dc_ctx_t or summary_dc):
            return False, {"score": score,
                           "why": ["数据中心纯财报/采购：" + _rel_join(dc_fin_t)],
                           "flags": ["数据中心财报"], "segment": classify_news_segment(title, summary)}
        if not (robot_main or dc_ctx_t or summary_dc or summary_hits):
            return False, {"score": score,
                           "why": ["与 AI 算力无关的 IDC 新闻：" + _rel_join(dc_t)],
                           "flags": ["无关 IDC"], "segment": classify_news_segment(title, summary)}

    # 汽车/数据中心产业条目：给出相关性得分，避免只靠泛科技弱词被分数阈值挡掉
    # 注意：只有标题本身落在汽车/数据中心场景才加分，摘要顺带出现“芯片/推理”不算
    ctx_all = auto_ctx_t + dc_ctx_t
    ctx_sum = summary_auto + summary_dc
    if ctx_all or (ctx_sum and (auto_t or dc_t)):
        if score < 5:
            score += 3
        why.append("产业相关：" + _rel_join(ctx_all + (ctx_sum if (auto_t or dc_t) else [])))
        flags.append("汽车/数据中心")

    segment = classify_news_segment(title, summary)
    if score < 3:
        return False, {"score": score,
                       "why": why or ["未命中机器人、具身智能或核心零部件"],
                       "flags": flags, "segment": segment}
    why.append("环节：" + segment)
    return True, {"score": score, "why": why[:6], "flags": flags, "segment": segment}


# ------------------------------------------------------------ 新闻优先级 ----
# ① 科技大厂的人形机器人/具身智能进展
# ② 机器人本体与大厂进展
# ③ 政策与标准
# ④ 融资、产业链、零部件、其他
PRIORITY_BIGTECH_KEYWORDS = [
    "华为", "huawei", "小米", "xiaomi", "阿里", "alibaba", "腾讯", "tencent",
    "字节", "bytedance", "百度", "baidu", "英伟达", "nvidia", "特斯拉", "tesla",
    "苹果", "apple", "三星", "samsung", "微软", "microsoft", "谷歌", "google",
    "deepmind", "meta", "亚马逊", "amazon", "openai",
]
PRIORITY_OEM_KEYWORDS = [
    "宇树", "unitree", "优必选", "ubtech", "智元", "agibot", "傅利叶", "fourier",
    "figure ai", "figure robotics", "agility robotics", "agility", "波士顿动力", "boston dynamics",
    "发那科", "fanuc", "abb", "库卡", "kuka", "安川", "yaskawa",
    "银河通用", "galbot", "众擎", "engineai", "星动纪元", "robotera",
    "逐际动力", "limx", "松延动力", "noetix", "乐聚", "leju",
    "云深处", "deep robotics", "擎朗", "keenon", "开普勒", "kepler",
]
PRIORITY_POLICY_KEYWORDS = [
    "政策", "规划", "指导意见", "行动方案", "实施方案", "标准体系", "行业标准",
    "国家标准", "团体标准", "标准制定", "标准发布", "监管", "白名单", "试点",
    "补贴", "工信部", "发改委", "科技部", "国务院", "政府工作报告", "立法",
    "条例", "备案", "认证", "policy", "regulation", "regulatory", "guideline",
    "national standard", "industry standard", "roadmap", "task force",
]
# 大厂新闻必须是“人形/具身/机器人平台”本身，而不是泛机器人或顺带提一句
PRIORITY_HUMANOID_FOCUS = [
    "人形", "具身", "灵巧手", "运动控制", "机器人",
    "humanoid", "humanoids", "robotics", "embodied", "physical ai", "optimus",
    "vla", "dexterous", "manipulation", "robot foundation model", "world model",
]
# 只有泛机器人词、且标题落在制造/数据中心等产业场景时，不占头条
PRIORITY_STRONG_FOCUS = [
    "人形", "具身", "灵巧手", "humanoid", "humanoids", "embodied", "physical ai",
    "optimus", "vla", "dexterous", "world model", "robot foundation model",
]
PRIORITY_INDUSTRY_CONTEXT = [
    "manufacturing", "factory", "factories", "supply chain", "data center",
    "data centre", "grid", "automotive", "vehicle", "汽车", "工厂", "产线",
    "制造", "数据中心", "算力", "gpu", "服务器", "液冷", "电力",
]
AUTHORITATIVE_MEDIA = [
    "新华社", "人民日报", "央视", "中国新闻网", "证券时报", "上海证券报",
    "中国证券报", "证券日报", "第一财经", "财联社", "每日经济新闻", "界面新闻",
    "澎湃新闻", "21世纪经济报道", "经济观察报", "经济日报", "光明日报",
    "中国经营报", "新浪财经", "网易科技", "腾讯新闻", "凤凰网", "观察者网",
    "环球时报", "36氪", "虎嗅", "钛媒体", "爱范儿", "IT之家", "雷峰网",
    "量子位", "机器之心", "新智元", "晚点LatePost", "硬氪", "中国机器人网",
    "高工机器人", "机器人大讲堂",
    "reuters", "bloomberg", "financial times", "wall street journal",
    "techcrunch", "ieee spectrum", "the robot report", "robotics 24/7",
    "techxplore", "wired", "mit news", "nature", "science", "venturebeat",
    "the verge", "cnbc", "forbes", "associated press",
]
OFFICIAL_WECHAT_NAMES = {
    "宇树科技", "优必选科技", "智元机器人", "特斯拉", "NVIDIA英伟达",
    "银河通用机器人", "傅利叶Fourier", "众擎机器人", "星动纪元", "加速进化",
    "松延动力", "乐聚机器人", "逐际动力LimX Dynamics", "珞石机器人",
    "云深处科技", "中国政府网", "工信微报",
}


def source_tier(rec):
    """来源层级：0 官方/公司发布，1 权威媒体，2 自媒体/聚合。"""
    name = (rec.get("source") or "").strip()
    kind = (rec.get("source_kind") or "").strip().lower()
    low = name.lower()
    if name in OFFICIAL_WECHAT_NAMES:
        return 0
    if kind == "official" or any(k in name for k in
                                 ("官网", "官方", "新闻发布", "政府", "工信部", "发改委", "科技部", "国务院")):
        return 0
    if any(k in low for k in ("amazon science", "microsoft research", "meta ai",
                              "apple newsroom", "samsung newsroom", "tesla.com")):
        return 0
    if low.endswith("blog") or "newsroom" in low or "press release" in low:
        return 0
    if name in AUTHORITATIVE_MEDIA or _rel_terms(name, AUTHORITATIVE_MEDIA):
        return 1
    if kind in ("media", "bing_site"):
        return 1
    return 2


def priority_info(rec):
    """给条目定优先级；以标题主体为准，避免摘要顺带提到大厂就被抬到头条。"""
    title = rec.get("title") or ""
    summary = rec.get("summary") or ""
    tier = source_tier(rec)
    title_big = _rel_terms(title, PRIORITY_BIGTECH_KEYWORDS)
    # “前大厂/大厂前员工/投资人”不是大厂自身进展，降为普通产业链
    if re.search(r"\b(former|ex)\b|insider|turned[- ]vc", title, re.I):
        title_big = []
    title_oem = _rel_terms(title, PRIORITY_OEM_KEYWORDS)
    title_policy = _rel_terms(title, PRIORITY_POLICY_KEYWORDS)
    if title_big:
        focus = _rel_terms(title + " " + summary, PRIORITY_HUMANOID_FOCUS)
        strong = _rel_terms(title + " " + summary, PRIORITY_STRONG_FOCUS)
        industry = _rel_terms(title + " " + summary, PRIORITY_INDUSTRY_CONTEXT)
        # 只有泛“机器人/robotics”且落在制造/数据中心场景：是产业链，不是大厂人形进展
        if focus and (strong or not industry):
            return {"rank": 1, "label": "科技大厂", "short": "大厂", "tier": tier}
        # 大厂但只是泛机器人/顺带提及，不占头条，落到产业链
        return {"rank": 4, "label": "产业链/其他", "short": "产业链", "tier": tier}
    if title_oem:
        return {"rank": 2, "label": "机器人本体", "short": "本体", "tier": tier}
    if title_policy:
        return {"rank": 3, "label": "政策标准", "short": "政策", "tier": tier}
    src_low = (rec.get("source") or "").lower()
    if any(k in src_low for k in ("nvidia", "google deepmind", "openai", "microsoft",
                                  "apple newsroom", "samsung", "tesla", "amazon science",
                                  "meta ai", "华为", "小米", "阿里", "腾讯", "百度", "字节")):
        focus = _rel_terms(title + " " + summary, PRIORITY_HUMANOID_FOCUS)
        strong = _rel_terms(title + " " + summary, PRIORITY_STRONG_FOCUS)
        industry = _rel_terms(title + " " + summary, PRIORITY_INDUSTRY_CONTEXT)
        if focus and (strong or not industry):
            return {"rank": 1, "label": "科技大厂", "short": "大厂", "tier": tier}
    if _rel_terms(summary, PRIORITY_POLICY_KEYWORDS):
        return {"rank": 3, "label": "政策标准", "short": "政策", "tier": tier}
    return {"rank": 4, "label": "产业链/其他", "short": "产业链", "tier": tier}


def fresh_hours(published, now):
    """条目距本轮抓取时间的时长（小时）；时间解析失败按最旧处理。"""
    try:
        dt = datetime.fromisoformat(published)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=CST)
        return max(0.0, (now - dt).total_seconds() / 3600.0)
    except Exception:  # noqa: BLE001
        return 24 * 7


def pick_rep(items):
    """优先挑中文标题条目做要点，再按发布时间取最新。"""
    zh = [r for r in items if CJK_CHAR.search(r.get("title") or "")]
    pool = zh or items
    return max(pool, key=lambda r: r.get("published") or "")


def build_links(items, limit=SUMMARY_LINK_LIMIT):
    """要点对应的原文链接：同一站点只取一条，按发布时间倒序。"""
    links, seen = [], set()
    for rec in sorted(items, key=lambda r: r.get("published") or "", reverse=True):
        host = site_of(rec.get("url"))
        if not rec.get("url") or host in seen:
            continue
        seen.add(host)
        name = rec.get("source") or host
        if name in ("Bing 新闻检索", "Bing News"):
            name = host          # 与信息核对一致：检索通道没解析出媒体名时用原站域名
        name = clean_source_name(name)
        links.append({"title": rec.get("title") or "", "url": rec["url"],
                      "source": name, "published": rec.get("published") or "",
                      "host": host})
        if len(links) >= limit:
            break
    return links


def score_cluster(items, now):
    """给一个事件聚类打分：cross 印证 > 硬信息 > 时效 > 本体/大厂。"""
    verify = (items[0].get("verify") or {}) if items else {}
    level = verify.get("level") or "single"
    count = int(verify.get("count") or 1)
    latest = max(items, key=lambda r: r.get("published") or "")
    hours = fresh_hours(latest.get("published"), now)
    score = 0.0
    if level == "cross":
        score += 4.0 + min(1.5, 0.5 * max(0, count - 2))
    score += max(0.0, 2.0 - hours / 12.0)
    title_low = (latest.get("title") or "").lower()
    all_low = " ".join(((r.get("title") or "") + " " + (r.get("summary") or "")).lower()
                       for r in items)
    if any(w.lower() in title_low for w in HARD_ZH + HARD_EN):
        score += 2.5
    elif any(w.lower() in all_low for w in HARD_ZH + HARD_EN):
        score += 1.0
    if any(w.lower() in title_low for w in BODY_ZH + BODY_EN):
        score += 1.0
    if latest.get("companies"):
        score += 1.2
    if latest.get("board") == "bigtech":
        score += 0.6
    return score, latest, level, count


def topic_tags(text):
    """标题/摘要命中的事件类型，用于同一公司同类事件的去重。"""
    low = (text or "").lower()
    tags = set()
    for tag, words in TOPIC_GROUPS.items():
        if any(w in low for w in words):
            tags.add(tag)
    return tags


def build_candidates(selected, now, limit=CANDIDATE_MAX):
    """规则先筛候选池：事件聚类 → 打分排序 → 去重，供重点新闻与 DeepSeek 使用。"""
    scored = []
    for g in event_clusters(selected):
        items = g["items"]
        if not items:
            continue
        score, latest, level, count = score_cluster(items, now)
        info = priority_info(latest)
        scored.append((info["rank"], info["tier"], score, items,
                       pick_rep(items), level, count))
    # 先按发布时间倒序，再按 ①大厂 ②本体 ③政策 ④其他 + 官方>媒体>自媒体 稳定排序
    scored.sort(key=lambda x: x[4].get("published") or "", reverse=True)
    scored.sort(key=lambda x: (x[0], x[1], -x[2]))

    candidates, seen_reps, seen_co_topics = [], [], {}
    for rank, tier, score, items, rep, level, count in scored:
        if len(candidates) >= limit:
            break
        text = (rep.get("title") or "").strip()
        if not text:
            continue
        # 行情评论式标题（走势稳健/震荡/板块异动…）不是新闻事件，不进候选池
        if is_market_commentary(text):
            continue
        if any(title_sim(text, t) >= 0.28 for t in seen_reps):
            continue
        cos = sorted({c for r in items for c in (r.get("companies") or [])})
        tag_text = " ".join((r.get("title") or "") + " " + (r.get("summary") or "")
                            for r in items)
        tags = topic_tags(tag_text)
        if tags and cos:
            if any(tags & seen_co_topics.get(c, set()) for c in cos):
                continue
            for c in cos:
                seen_co_topics[c] = seen_co_topics.get(c, set()) | tags

        candidates.append({
            "id": len(candidates) + 1,
            "items": items,
            "rep": rep,
            "level": level,
            "count": count,
            "score": round(score, 2),
            "priority": priority_info(rep),
            "tags": [t for t, _ in SIGNAL_ORDER if t in tags],
            "links": build_links(items),
        })
        seen_reps.append(text)
    return candidates


def candidate_topic(c):
    """先看代表条目标题命中的事件类型，再看整组聚类，避免「上市」被误判为量产。"""
    title_low = (c["rep"].get("title") or "").lower()
    for tag, _label in SIGNAL_ORDER:
        if any(w.lower() in title_low for w in TOPIC_GROUPS[tag]):
            return tag
    return c["tags"][0] if c.get("tags") else ""


def impact_for(c):
    return IMPACT_BY_TOPIC.get(candidate_topic(c), IMPACT_FALLBACK)


def candidate_detail(c, limit=160):
    """候选条目的中文摘要（没有中文摘要就不展示，避免英文原文混入日报正文）。"""
    detail = (c["rep"].get("summary") or "").strip()
    if not detail or not CJK_CHAR.search(detail):
        return ""
    return shorten(detail, limit)


def rule_top_news(candidates, limit=TOP_MAX):
    out = []
    for c in candidates[:limit]:
        rep = c["rep"]
        out.append({
            "event": clean_headline(rep.get("title") or ""),
            "impact": impact_for(c),
            "impact_mode": "rule",
            "level": c["level"],
            "count": c["count"],
            "companies": rep.get("companies") or [],
            "priority": c.get("priority") or {},
            "board": rep.get("board") or "",
            "published": rep.get("published") or "",
            "detail": candidate_detail(c),
            "links": c["links"],
        })
    return out


def rule_signals(candidates, top_ids, limit=5):
    """规则口径的前瞻信号：量产/交付、融资、上市、政策、财报、新品。"""
    out, seen_text = [], set()
    for c in candidates:
        topic = candidate_topic(c)
        if not topic:
            continue
        # 优先用未进重点新闻的条目，避免整份日报只围绕同一件事
        if c["id"] in top_ids:
            continue
        text = clean_headline(c["rep"].get("title") or "")
        key = norm_title(text)[:24]
        if key and key in seen_text:
            continue
        links = c["links"]
        rep = c["rep"]
        out.append({
            "tag": SIGNAL_LABEL.get(topic, "产业动态"),
            "text": text,
            "level": c["level"],
            "count": c["count"],
            "published": rep.get("published") or "",
            "source": (links[0]["source"] if links else (rep.get("source") or "")),
            "url": (links[0]["url"] if links else (rep.get("url") or "")),
        })
        if key:
            seen_text.add(key)
        if len(out) >= limit:
            break
    return out


# 只能当语气词、不构成事件名的标题主干
FOCUS_STOPWORDS = {"刚刚", "最新", "突发", "快讯", "重磅", "独家", "热点", "观察",
                   "解读", "速递", "盘前", "早报", "晚报", "日报", "周报"}
# 标题开头的语气前缀，如「刚刚，」「突发：」，不构成事件本身
FOCUS_PREFIX_RE = re.compile(
    r"^\s*(?:刚刚|最新消息|最新|突发|快讯|重磅|独家|热点|速递|盘前|早报|晚报)"
    r"[，,：:！!\s]*")


def rule_mainline(candidates, judgement, now=None):
    """规则式新闻焦点：用新闻视角说清近三日发生了什么、后续看什么。

    不写「主线」「偏多/偏空」「走势」这类行情式或研究结论式措辞，
    也不出现条数、通道、交叉印证等统计信息。
    """
    if not candidates:
        return "近三日未抓到可用条目，暂无焦点事件；请查看页脚抓取状态或稍后重试。"
    now = now or datetime.now(CST)
    # 焦点事件优先选真正的新闻事件，行情评论式标题不参与
    first = next((c for c in candidates
                  if not is_market_commentary(c["rep"].get("title") or "")),
                 candidates[0])
    raw_title = clean_headline(first["rep"].get("title") or "")
    # 去掉「刚刚，」「突发：」这类前缀，只留真正的事件主干
    raw_title = FOCUS_PREFIX_RE.sub("", raw_title).strip()
    # 焦点里只取标题主干（逗号/括号前）；主干太短（如「刚刚」「突发」）就退回完整标题
    title = re.split(r"[，,（(]", raw_title)[0].strip()
    if len(title) < 6 or title in FOCUS_STOPWORDS:
        title = raw_title
    title = shorten(title, 40)
    if is_market_commentary(title):
        # 极端情况：候选全是行情评论式标题，就不硬挑一条当焦点
        return ("近三日新闻分散在产业链各环节，暂无单一焦点事件；"
                "建议结合分类新闻与原文核对。")
    items = (judgement or {}).get("items") or []
    pos = [it.get("segment") for it in items
           if it.get("direction") == "利好" and it.get("segment")][:2]
    neg = [it.get("segment") for it in items
           if it.get("direction") == "利空" and it.get("segment")][:2]
    seg_txt = "、".join(pos or neg)
    if pos and not neg:
        tail = (f"{seg_txt}环节进展较集中，后续看量产、订单与交付落地。"
                if seg_txt else "后续看量产、订单与交付落地。")
    elif neg and not pos:
        tail = (f"{seg_txt}环节出现承压信息，后续跟踪公司回应与订单变化。"
                if seg_txt else "后续跟踪公司回应与订单变化。")
    elif pos and neg:
        tail = "进展与承压信息并存，方向待后续订单与量产数据确认。"
    else:
        tail = "暂未出现方向性变化，建议结合原文与公司公告核对。"
    return f"近三日新闻焦点在「{title}」，{tail}"


def build_key_changes(candidates, now, limit=5):
    """关键变化：优先取 ①大厂 ②本体 ③政策，再按当日/发布时间排序。"""
    pool = [c for c in candidates if (c.get("priority") or {}).get("rank", 4) <= 3]
    if len(pool) < limit:
        pool += [c for c in candidates if c not in pool]
    pool = pool[:max(limit, 6)]
    today = now.strftime("%Y-%m-%d")

    def is_today(c):
        return (c["rep"].get("published") or "")[:10] == today

    pool = sorted(pool, key=lambda c: (
        (c.get("priority") or {}).get("rank", 4),
        (c.get("priority") or {}).get("tier", 2),
        0 if is_today(c) else 1,
    ))
    out = []
    for c in pool[:limit]:
        rep = c["rep"]
        out.append({
            "date": (rep.get("published") or "")[:10],
            "text": clean_headline(rep.get("title") or ""),
            "level": c["level"],
            "count": c["count"],
            "companies": rep.get("companies") or [],
            "priority": c.get("priority") or {},
            "links": c["links"],
        })
    return out


def rule_judgement(candidates, limit=5):
    """规则口径的利好/利空：先按事件方向与产业链环节聚合，再写传导逻辑。"""
    groups = {}
    for c in candidates:
        direction = candidate_direction(c)
        if direction == "中性":
            continue
        for seg in candidate_segments(c)[:2]:
            key = (seg, direction)
            g = groups.setdefault(key, {"direction": direction, "segment": seg,
                                        "events": [], "count": 0})
            g["count"] += 1
            title = clean_headline(c["rep"].get("title") or "")
            if title and title not in g["events"]:
                g["events"].append(title)

    ordered = sorted(groups.values(),
                     key=lambda g: (g["count"], g["direction"] == "利好"), reverse=True)
    bull = sum(g["count"] for g in groups.values() if g["direction"] == "利好")
    bear = sum(g["count"] for g in groups.values() if g["direction"] == "利空")

    items = []
    for g in ordered[:limit]:
        ex = "；".join(shorten(t, 30) for t in g["events"][:2])
        if g["direction"] == "利好":
            logic = (f"{g['segment']}环节出现积极进展（{ex}）。"
                     f"若量产、订单或技术进展兑现，将直接抬升该环节需求，"
                     f"并向上下游零部件与设备传导。")
        else:
            logic = (f"{g['segment']}环节出现偏谨慎信息（{ex}）。"
                     f"短期可能压制订单与估值预期，需跟踪事件后续进展与公司回应。")
        items.append({"direction": g["direction"], "segment": g["segment"],
                      "logic": logic, "count": g["count"]})

    bullish_segs = [g["segment"] for g in ordered if g["direction"] == "利好"][:2]
    bearish_segs = [g["segment"] for g in ordered if g["direction"] == "利空"][:2]
    if not groups:
        summary = "近三日未出现明确的方向性信号，整体判断中性；建议结合原文与公司公告核对。"
    elif bull > bear * 1.15:
        summary = (f"整体偏利好：积极进展主要集中在{'、'.join(bullish_segs) or '产业链'}环节，"
                   f"后续看量产与订单兑现。")
    elif bear > bull * 1.15:
        summary = (f"整体偏利空：风险信号主要集中在{'、'.join(bearish_segs) or '产业链'}环节，"
                   f"短期需关注订单与估值压力。")
    else:
        summary = ("多空交织、整体中性：方向性仍需后续订单与量产数据确认。")
    return {"summary": summary, "items": items}


def build_listed_companies(judgement_items, limit=10):
    """按受影响的产业链环节，从已核验的白名单中挑 A 股公司。"""
    seen = {}
    for j in judgement_items:
        for co in SEGMENT_MAP.get(j["segment"], [])[:3]:
            if co["code"] in seen:
                continue
            core = co["confidence"] == "高"
            reason = (f"{j['segment']}环节出现{j['direction']}信号；"
                      f"公司主营{co['biz']}，属于该环节{'核心' if core else '相关'}标的。")
            seen[co["code"]] = {
                "name": co["name"], "code": co["code"], "segment": j["segment"],
                "direction": j["direction"], "impact": "高" if core else "中",
                "confidence": co["confidence"], "reason": reason,
            }
    ordered = sorted(seen.values(), key=lambda x: (x["impact"] == "高", x["direction"] == "利好"),
                     reverse=True)
    return ordered[:limit]


def http_post_json(url, payload, headers, timeout=45):
    """最小可用的 JSON POST（仅用于可选的 LLM 总结，避免引入第三方依赖）。"""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        enc = (resp.headers.get("Content-Encoding") or "").lower()
        if enc == "gzip":
            raw = gzip.decompress(raw)
        elif enc == "deflate":
            raw = zlib.decompress(raw)
        return json.loads(raw.decode("utf-8", "replace"))


def redact(text, key):
    """错误信息里若意外带上 key，一律打码后再记录。"""
    return (text or "").replace(key, "***") if key else (text or "")


DEEPSEEK_SYSTEM_PROMPT = """你是国联民生证券研究所汽车行业研究团队的机器人产业日报编辑。
必须严格遵守以下规则：
1. 只能使用用户给出的候选新闻（编号 [#1]…[#N]）中的事实；禁止引入候选之外的公司、产品、订单、金额、数字、时间或来源。
2. 不得编造数据、链接、引述，不得给出目标价、投资评级或收益承诺。
3. 只输出一个 JSON 对象，不要 markdown 代码块，不要输出 JSON 之外的任何文字。
4. JSON 结构必须严格为：
{"mainline":"一句话概括近三日机器人行业的新闻焦点事件（40-90 字）",
 "key_changes":[{"candidate_id":1,"text":"一句话说清关键变化（不超过 70 字）"}],
 "judgement":{"summary":"整体影响判断（不超过 90 字）",
   "items":[{"direction":"利好|利空|中性","segment":"产业链环节","logic":"传导逻辑（不超过 160 字）"}]},
 "listed_companies":[{"code":"688017","name":"绿的谐波","segment":"减速器",
   "direction":"利好|利空","impact":"高|中|低","confidence":"高|中","reason":"受影响原因（不超过 90 字）"}],
 "top_news":[{"candidate_id":2,"event":"一句话说清发生了什么（不超过 60 字）","impact":"1-2 句影响判断（不超过 90 字）"}],
 "signals":[{"candidate_id":3,"text":"一句前瞻或跟踪信号（不超过 50 字）"}]}
5. 时间窗口：候选新闻为近 3 天内容，每条已标注日期。key_changes 输出 3-5 条：优先 ①科技大厂人形/具身进展 ②机器人本体与大厂进展 ③政策与标准，其后才是融资/产业链/零部件；同类里官方发布 > 权威媒体 > 自媒体，再按当日/日期排序；candidate_id 必须来自候选列表。
6. judgement：先给一句总判断（整体偏利好 / 整体偏利空 / 多空交织中性 / 暂无方向性信号），再按产业链环节给出方向与传导逻辑。环节只能取：本体、减速器、伺服/电机、丝杠、轴承、灵巧手、执行器、传感器、电子皮肤、控制器、机器视觉、软件/具身智能、结构件、连接器、材料、热管理、应用场景。每条 logic 必须写清「事件 → 影响哪个环节 → 如何传导到订单/成本/估值」，不能只贴标签；没有把握时 direction 用「中性」。
7. listed_companies：只能从用户提供的白名单中选择（A 股为主，含代码经核验的港股），code 与 name 必须与白名单完全一致，禁止自创公司或凭印象写代码；输出 4-10 家，尽量覆盖上游零部件/材料、本体与整机、软件与算法、下游应用与场景，同时纳入直接竞争对手与间接受益方；reason 说明受影响原因，impact 取 高/中/低，confidence 取 高/中。白名单里没有合适标的时输出空数组 []。
8. top_news 输出 3-5 条，按 ①科技大厂 ②机器人本体 ③政策标准 ④其他的优先级从高到低排序，同类里官方发布优先；candidate_id 必须来自候选列表，且不能重复。
9. signals 输出 0-4 条，聚焦量产节点、订单、融资、政策等前瞻信息；候选新闻里没有可用信号时输出空数组 []。
10. 若某条新闻无法判断影响，impact 写「暂无明确信号」。
11. mainline 不得罗列条目标题，要用新闻视角概括近三日最值得关注的焦点事件（谁做了什么、进展到哪一步）。
12. 日报正文（mainline、key_changes 的 text、judgement 的 summary/logic、top_news 的 event/impact、signals 的 text、listed_companies 的 reason）只写事实、结论与判断：禁止出现条数、多少条、覆盖多少信息、通道数、来源数、交叉印证数量、多家印证、覆盖率、窗口条数、抓取统计等任何过程性或统计性表述，也不要复述候选列表里「印证：多家印证（N 家独立站点）」这类标注。用户消息中的统计数字只用于你判断，不得写进正文。
13. mainline 写「近三日新闻焦点在哪个事件/哪条进展 + 后续看什么」，优先概括科技大厂、机器人大厂或政策标准的实质进展，不要写「本轮覆盖…」「共…条」这类统计句。
14. mainline 禁止行情评论式措辞：不得出现「走势」「震荡」「盘面」「情绪」「涨跌/涨幅/跌幅」「主力资金」「板块异动」「概念股」「估值修复」「偏多/偏空」「多空交织」等字眼，也不要对股价或板块行情下判断，只陈述新闻事件与产业进展。"""


def build_candidate_prompt(candidates, date_label, window=None):
    """固定模板：把候选池按编号交给模型，模型只能引用这些编号与白名单公司。"""
    lines = [f"日期：{date_label}"]
    if window:
        lines.append(f"时间窗口：近 {window.get('days', WINDOW_DAYS)} 天"
                     f"（{window.get('from', '')} 至 {window.get('to', '')}），"
                     f"窗口内 {window.get('count', len(candidates))} 条，"
                     f"其中当日 {window.get('today', 0)} 条。")
        lines.append("（以上统计仅供你判断主次，不得写进日报正文；正文只写结论与判断。）")
    lines.append(f"候选新闻共 {len(candidates)} 条（只能引用这些编号）：")
    for c in candidates:
        rep = c["rep"]
        verify = (f"多家印证（{c['count']} 家独立站点）"
                  if c["level"] == "cross" else "单家报道")
        cos = "、".join(rep.get("companies") or []) or "未标注"
        detail = candidate_detail(c, 220) or "无摘要"
        pub = (rep.get("published") or "")[:16].replace("T", " ")
        lines.append(f"[#{c['id']}] 标题：{clean_headline(rep.get('title') or '')}")
        lines.append(f"     来源：{rep.get('source') or ''}；时间：{pub}；"
                     f"涉及公司：{cos}；印证：{verify}")
        lines.append(f"     摘要：{detail}")
    lines.append("A 股公司白名单（listed_companies 只能从这里选，code 与 name 必须完全一致）：")
    lines.append("；".join(f"{co['code']} {co['name']}（{co['segment']}，{co['biz']}）"
                          for co in COMPANY_CHAIN))
    lines.append("请按固定 JSON 结构输出。正文（含 mainline）只写结论与判断，"
                 "禁止出现条数、来源数、交叉印证、覆盖率、抓取统计等元信息。")
    return "\n".join(lines)


def parse_candidate_id(value):
    """模型可能把候选编号写成 12 / "12" / "#12" / "[#12]"，统一还原为整数。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    m = re.search(r"\d+", str(value or ""))
    return int(m.group()) if m else None


def repair_json_quotes(text):
    """修复模型在字符串内部写了未转义英文双引号导致的 JSON 解析失败。

    判定方式：字符串内的 `"` 后面若不是 , } ] : 或结尾，就视为正文里的引号并转义。
    中文引号「」和 “” 不受影响。
    """
    out, in_str, esc = [], False, False
    n = len(text)
    for i, ch in enumerate(text):
        if not in_str:
            if ch == '"':
                in_str = True
            out.append(ch)
            continue
        if esc:
            out.append(ch)
            esc = False
            continue
        if ch == "\\":
            out.append(ch)
            esc = True
            continue
        if ch == '"':
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            nxt = text[j] if j < n else ""
            if nxt in (",", "}", "]", ":", ""):
                in_str = False
                out.append(ch)
            else:
                out.append('\\"')
            continue
        out.append(ch)
    return "".join(out)


def validate_llm_report(obj, candidates, verbose=True):
    """严格校验模型输出：编号必须来自候选池，越界/重复/过短一律丢弃；
    公司必须与白名单的 code+name 完全一致，否则丢弃。"""
    by_id = {c["id"]: c for c in candidates}
    if not isinstance(obj, dict):
        raise RuntimeError("模型输出不是 JSON 对象")
    mainline = str(obj.get("mainline") or "").strip()
    if not (8 <= len(mainline) <= 240):
        raise RuntimeError("mainline 缺失或长度不合规")

    key_changes, seen_kc = [], set()
    for item in obj.get("key_changes") or []:
        if not isinstance(item, dict):
            continue
        cid = parse_candidate_id(item.get("candidate_id"))
        text = str(item.get("text") or "").strip()
        if cid is None or cid in seen_kc or cid not in by_id or not (6 <= len(text) <= 100):
            continue
        c = by_id[cid]
        rep = c["rep"]
        key_changes.append({
            "date": (rep.get("published") or "")[:10],
            "text": text,
            "level": c["level"],
            "count": c["count"],
            "companies": rep.get("companies") or [],
            "priority": c.get("priority") or {},
            "links": c["links"],
        })
        seen_kc.add(cid)
        if len(key_changes) >= 5:
            break
    key_changes.sort(key=lambda x: ((x.get("priority") or {}).get("rank", 4),
                                    (x.get("priority") or {}).get("tier", 2)))

    judgement = None
    j = obj.get("judgement")
    if isinstance(j, dict):
        summary = str(j.get("summary") or "").strip()
        jitems, seen_seg = [], set()
        for it in j.get("items") or []:
            if not isinstance(it, dict):
                continue
            direction = str(it.get("direction") or "").strip()
            segment = str(it.get("segment") or "").strip().replace("／", "/")
            logic = str(it.get("logic") or "").strip()
            if direction not in DIRECTIONS or segment not in SEGMENT_ORDER:
                continue
            if not (16 <= len(logic) <= 280):
                continue
            if segment in seen_seg:
                continue
            related = len([c for c in candidates
                           if segment in candidate_segments(c)
                           and candidate_direction(c) == direction])
            jitems.append({"direction": direction, "segment": segment,
                           "logic": logic, "count": related})
            seen_seg.add(segment)
            if len(jitems) >= 6:
                break
        if jitems and 8 <= len(summary) <= 240:
            judgement = {"summary": summary, "items": jitems}

    allowed = {(co["code"], co["name"]): co for co in COMPANY_CHAIN}
    listed, seen_code = [], set()
    for it in obj.get("listed_companies") or []:
        if not isinstance(it, dict):
            continue
        code = str(it.get("code") or "").strip()
        name = str(it.get("name") or "").strip()
        co = allowed.get((code, name))
        if not co or code in seen_code:
            continue
        direction = str(it.get("direction") or "").strip()
        impact = str(it.get("impact") or "").strip()
        confidence = str(it.get("confidence") or "").strip()
        reason = str(it.get("reason") or "").strip()
        if direction not in ("利好", "利空") or not (12 <= len(reason) <= 260):
            continue
        if impact not in ("高", "中", "低"):
            impact = "中"
        if confidence not in ("高", "中"):
            confidence = co["confidence"]
        listed.append({
            "name": co["name"], "code": co["code"], "segment": co["segment"],
            "direction": direction, "impact": impact,
            "confidence": confidence, "reason": reason,
        })
        seen_code.add(code)
        if len(listed) >= 10:
            break

    # 模型漏掉判断或公司名单时，用规则口径从同一候选池补齐，保证板块完整
    if judgement is None:
        judgement = rule_judgement(candidates)
    if not listed:
        listed = build_listed_companies(judgement.get("items") or [])

    raw_tops = obj.get("top_news") or []
    tops, seen = [], set()
    for item in raw_tops:
        if not isinstance(item, dict):
            continue
        cid = parse_candidate_id(item.get("candidate_id"))
        if cid is None or cid in seen or cid not in by_id:
            continue
        event = str(item.get("event") or "").strip()
        impact = str(item.get("impact") or "").strip()
        if not (4 <= len(event) <= 110) or not (4 <= len(impact) <= 170):
            continue
        c = by_id[cid]
        rep = c["rep"]
        tops.append({
            "event": event,
            "impact": impact,
            "impact_mode": "deepseek",
            "level": c["level"],
            "count": c["count"],
            "companies": rep.get("companies") or [],
            "priority": c.get("priority") or {},
            "board": rep.get("board") or "",
            "published": rep.get("published") or "",
            "detail": candidate_detail(c),
            "links": c["links"],          # 链接一律取真实条目，不用模型输出
        })
        seen.add(cid)
        if len(tops) >= TOP_MAX:
            break
    if len(tops) < TOP_MIN:
        # 模型偶尔漏输出或多给了无效编号：用同一候选池的规则口径补齐，
        # 保留模型的主线/判断，避免整份日报降级。
        if verbose:
            print(f"      模型输出字段：{list(obj.keys())}", flush=True)
            print(f"      top_news 原始值：{str(obj.get('top_news'))[:400]}", flush=True)
        for c in candidates:
            if len(tops) >= TOP_MAX:
                break
            if c["id"] in seen:
                continue
            rep = c["rep"]
            tops.append({
                "event": clean_headline(rep.get("title") or ""),
                "impact": impact_for(c),
                "impact_mode": "rule",
                "level": c["level"],
                "count": c["count"],
                "companies": rep.get("companies") or [],
                "priority": c.get("priority") or {},
                "board": rep.get("board") or "",
                "published": rep.get("published") or "",
                "detail": candidate_detail(c),
                "links": c["links"],
            })
            seen.add(c["id"])
        if verbose:
            print(f"      重点新闻不足，已用候选池规则补齐至 {len(tops)} 条", flush=True)
    tops.sort(key=lambda x: ((x.get("priority") or {}).get("rank", 4),
                             (x.get("priority") or {}).get("tier", 2)))
    if len(tops) < TOP_MIN:
        raise RuntimeError(f"有效重点新闻仅 {len(tops)} 条（模型返回 {len(raw_tops)} 条），"
                           f"低于 {TOP_MIN} 条")

    signals, seen_sig = [], set()
    for item in obj.get("signals") or []:
        if not isinstance(item, dict):
            continue
        cid = parse_candidate_id(item.get("candidate_id"))
        text = str(item.get("text") or "").strip()
        if cid is None or cid in seen_sig or cid not in by_id or not (4 <= len(text) <= 70):
            continue
        c = by_id[cid]
        rep = c["rep"]
        links = c["links"]
        topic = candidate_topic(c)
        signals.append({
            "tag": SIGNAL_LABEL.get(topic, "产业动态"),
            "text": text,
            "level": c["level"],
            "count": c["count"],
            "published": rep.get("published") or "",
            "source": (links[0]["source"] if links else (rep.get("source") or "")),
            "url": (links[0]["url"] if links else (rep.get("url") or "")),
        })
        seen_sig.add(cid)
        if len(signals) >= 4:
            break
    return {"mainline": mainline, "key_changes": key_changes,
            "judgement": judgement, "listed_companies": listed,
            "top_news": tops, "signals": signals}


def deepseek_report(cfg, candidates, date_label, window=None):
    """按固定提示词模板调用 DeepSeek（OpenAI 兼容），返回校验后的日报内容。"""
    llm = cfg.get("llm") or {}
    model = (llm.get("model") or "").strip()
    if not model:
        raise RuntimeError("config.llm.model 未配置")
    env_name = (llm.get("api_key_env") or "DEEPSEEK_API_KEY").strip()
    key = (os.environ.get(env_name) or "").strip()
    if not key:
        raise RuntimeError(f"环境变量 {env_name} 为空，未配置 key")
    base = (llm.get("base_url") or "https://api.deepseek.com").rstrip("/")
    url = base + "/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": DEEPSEEK_SYSTEM_PROMPT},
            {"role": "user", "content": build_candidate_prompt(candidates, date_label, window)},
        ],
        "temperature": float(llm.get("temperature", 0.3)),
        "max_tokens": int(llm.get("max_tokens", 8192)),
        "response_format": {"type": "json_object"},
        "stream": False,
    }
    try:
        data = http_post_json(url, payload, {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
        }, timeout=int(llm.get("timeout") or 60))
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(redact(f"{type(e).__name__}: {str(e)[:200]}", key))

    try:
        content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    except Exception:  # noqa: BLE001
        content = ""
    content = content.strip()
    if not content:
        raise RuntimeError("模型返回内容为空")
    content = re.sub(r"^```(?:json)?|```$", "", content, flags=re.M).strip()
    try:
        obj = json.loads(content)
    except Exception:  # noqa: BLE001
        # 模型偶尔会在 JSON 后追加说明文字或多输出一个对象：
        # 用 raw_decode 只取第一个完整 JSON 对象，避免整份日报被降级。
        try:
            obj, _ = json.JSONDecoder().raw_decode(content.lstrip())
        except Exception:  # noqa: BLE001
            m = re.search(r"\{.*\}", content, re.S)
            if not m:
                raise RuntimeError("模型输出不是合法 JSON")
            try:
                obj = json.loads(m.group(0))
            except Exception as e:  # noqa: BLE001
                pos = getattr(e, "pos", 0) or 0
                print(f"      DeepSeek 原始输出 {len(content)} 字，JSON 不完整：{e}；"
                      f"出错位置附近：{content[max(0, pos-60):pos+60]!r}", flush=True)
                # 常见原因：正文里写了未转义的英文双引号，尝试修复后重新解析
                try:
                    obj = json.loads(repair_json_quotes(m.group(0)))
                except Exception:  # noqa: BLE001
                    print(f"      末尾：…{content[-60:]!r}", flush=True)
                    raise
    return validate_llm_report(obj, candidates)


WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def format_date_label(now):
    return f"{now.year}年{now.month}月{now.day}日 {WEEKDAYS[now.weekday()]}"


def fill_listed_coverage(listed, judgement, limit=10):
    """模型可能漏掉某个环节：对每个有方向的环节补齐至少一家白名单公司，
    保证名单覆盖上游零部件、本体/直接竞争对手与下游应用。"""
    have = {c["code"] for c in listed}
    segs = {c["segment"] for c in listed}
    for item in judgement.get("items") or []:
        seg = item.get("segment")
        if not seg or seg in segs or item.get("direction") not in ("利好", "利空"):
            continue
        for co in SEGMENT_MAP.get(seg, []):
            if co["code"] in have:
                continue
            listed.append({
                "name": co["name"], "code": co["code"], "segment": seg,
                "direction": item["direction"], "impact": "中",
                "confidence": co["confidence"],
                "reason": (f"{seg}环节出现{item['direction']}信号；"
                           f"公司主营{co['biz']}，属于该环节"
                           f"{'核心' if co['confidence'] == '高' else '相关'}标的。"),
            })
            have.add(co["code"])
            segs.add(seg)
            break
        if len(listed) >= limit:
            break

    # 覆盖仍不足时，在同一环节补可比公司，保证至少覆盖 8 家（不引入白名单外公司）
    target = min(8, limit)
    if len(listed) < target:
        seg_dir = {c["segment"]: c["direction"] for c in listed}
        for seg, direction in seg_dir.items():
            if len(listed) >= target:
                break
            for co in SEGMENT_MAP.get(seg, []):
                if co["code"] in have:
                    continue
                listed.append({
                    "name": co["name"], "code": co["code"], "segment": seg,
                    "direction": direction, "impact": "中",
                    "confidence": co["confidence"],
                    "reason": (f"{seg}环节出现{direction}信号；"
                               f"公司主营{co['biz']}，为同环节可比标的。"),
                })
                have.add(co["code"])
                break
    return listed[:limit]


def build_report(selected, now, cfg, counts=None, issue_no=1, verbose=True):
    """生成日报：规则式打底；DeepSeek 开启且有 key 时按固定模板改写，
    任何解析/超时/限流/鉴权失败都回落到规则式，页面始终有内容。

    统计窗口固定为近 3 天（72 小时）：当日条目置顶，其余按发布时间倒序，
    三日内的新闻同时参与主线提炼、重点筛选与利好利空判断。
    """
    counts = counts or {}
    llm = cfg.get("llm") or {}

    window_items = [r for r in selected
                    if fresh_hours(r.get("published"), now) <= WINDOW_HOURS]
    candidates = build_candidates(window_items, now)
    cross_n = len([r for r in window_items
                   if (r.get("verify") or {}).get("level") == "cross"])
    today = now.strftime("%Y-%m-%d")
    today_n = len([r for r in window_items if (r.get("published") or "")[:10] == today])
    window = {
        "days": WINDOW_DAYS,
        "from": (now - timedelta(hours=WINDOW_HOURS)).strftime("%Y-%m-%d %H:%M"),
        "to": now.strftime("%Y-%m-%d %H:%M"),
        "count": len(window_items),
        "today": today_n,
    }

    top_news = rule_top_news(candidates)
    signals = rule_signals(candidates, {c["id"] for c in candidates[:TOP_MAX]})
    key_changes = build_key_changes(candidates, now)
    judgement = rule_judgement(candidates)
    listed = build_listed_companies(judgement["items"])

    report = {
        "issue_no": issue_no,
        "date": today,
        "date_label": format_date_label(now),
        "team": "国联民生证券研究所 · 汽车组",
        "mode": "rule",
        "generated_at": now.isoformat(),
        "generated_label": now.strftime("%Y-%m-%d %H:%M"),
        "window": window,
        "mainline": rule_mainline(candidates, judgement, now),
        "key_changes": key_changes,
        "judgement": judgement,
        "listed_companies": listed,
        "top_news": top_news,
        "signals": signals,
        "stats": {
            "items": len(window_items),
            "cross": cross_n,
            "single": len(window_items) - cross_n,
            "clusters": len(event_clusters(window_items)),
            "candidates": len(candidates),
            "today": today_n,
            "window_days": WINDOW_DAYS,
        },
        "llm": {
            "enabled": bool(llm.get("enabled")),
            "used": False,
            "provider": llm.get("provider") or "deepseek",
            "model": llm.get("model") or "",
            "error": "",
        },
    }

    if not llm.get("enabled"):
        return report
    if not candidates:
        report["llm"]["error"] = "近三日无候选条目"
        if verbose:
            print("      日报：近三日无候选条目，使用规则式", flush=True)
        return report
    try:
        out = deepseek_report(cfg, candidates, report["date_label"], window)
        # 模型偶尔仍会写行情式措辞（走势/震荡/情绪…），命中就退回规则式新闻焦点
        model_mainline = out["mainline"]
        report["mainline"] = (model_mainline if not is_market_commentary(model_mainline)
                              else rule_mainline(candidates, out.get("judgement") or judgement))
        report["key_changes"] = out.get("key_changes") or key_changes
        report["judgement"] = out.get("judgement") or judgement
        report["listed_companies"] = fill_listed_coverage(
            out.get("listed_companies") or listed, report["judgement"])
        report["top_news"] = out["top_news"]
        report["signals"] = out["signals"]
        report["mode"] = "deepseek"
        report["llm"]["used"] = True
        if verbose:
            print(f"      日报：DeepSeek（{report['llm']['model']}）生成成功", flush=True)
    except Exception as e:  # noqa: BLE001
        report["llm"]["error"] = redact(f"{type(e).__name__}: {str(e)[:200]}",
                                        os.environ.get(
                                            (llm.get("api_key_env") or "DEEPSEEK_API_KEY")
                                            .strip(), ""))
        if verbose:
            print(f"      日报：DeepSeek 失败，降级为规则式（{report['llm']['error']}）",
                  flush=True)
    # 固定排序：先按 ①大厂 ②本体 ③政策 ④其他，再按日期倒序（模型顺序也统一纠正）
    kcs = report.get("key_changes") or []
    kcs.sort(key=lambda k: k.get("date") or "", reverse=True)
    kcs.sort(key=lambda k: ((k.get("priority") or {}).get("rank", 4),
                            (k.get("priority") or {}).get("tier", 2)))
    report["key_changes"] = kcs
    return report


# ---------------------------------------------------------------- 翻译 ----
def load_cache():
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:  # noqa: BLE001
            return {}
    return {}


def save_cache(cache):
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=1)


def translate(text, cache):
    """调用 Google 翻译公开接口把英文转中文；失败返回 None。"""
    text = text.strip()
    if not text:
        return ""
    key = hashlib.md5(text.encode("utf-8")).hexdigest()
    if key in cache:
        return cache[key]
    # 接口单次长度限制，截断到 1500 字符
    q = text[:1500]
    url = ("https://translate.googleapis.com/translate_a/single"
           "?client=gtx&sl=auto&tl=zh-CN&dt=t&q=" + urllib.parse.quote(q))
    try:
        raw = fetch(url, timeout=10, retries=0)
        data = json.loads(raw)
        zh = "".join(seg[0] for seg in data[0] if seg and seg[0])
        zh = zh.strip()
        if zh:
            cache[key] = zh
            return zh
    except Exception:  # noqa: BLE001
        return None
    return None


# ---------------------------------------------------------------- 主流程 ----
def fetch_sources(sources, workers=16, timeout=12, retries=0):
    """并发拉取所有通道；单个通道失败只记录原因，不影响其他通道。

    失败通道不再逐条重试：168 个通道里大量站点在境外机房会超时，
    「2 次尝试 × 超时」会把整轮拖到 10 分钟以上；这里改成单次尝试 + 更短超时，
    真正失败的原因仍然照实写进 source_report。
    """
    results = {}

    def one(src):
        try:
            return src["id"], fetch(src["url"], timeout=timeout, retries=retries), ""
        except Exception as e:  # noqa: BLE001
            return src["id"], None, f"{type(e).__name__}: {str(e)[:160]}"

    from concurrent.futures import ThreadPoolExecutor, as_completed
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(one, s) for s in sources]
        for fut in as_completed(futures):
            sid, xml_text, err = fut.result()
            results[sid] = (xml_text, err)
    return results


def load_wechat_sources():
    """读取公众号白名单；文件缺失或损坏时返回空列表，不影响其他通道。"""
    if not os.path.exists(WECHAT_FILE):
        return [], ""
    try:
        with open(WECHAT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        accounts = data.get("accounts") if isinstance(data, dict) else data
        return (accounts or []), (data.get("note") or "" if isinstance(data, dict) else "")
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] wechat_sources.json 读取失败：{e}", flush=True)
        return [], ""


def wechat_search_url(name):
    return ("https://weixin.sogou.com/weixin?type=2&ie=utf8&s_from=input&query="
            + urllib.parse.quote(name))


def wechat_allowed(account):
    """收录规则：只收已认证号；券商类只允许国联民生证券汽车组「汽车琰究」。
    「文章级核验」用于页面未直接暴露认证标识、但样本文章可稳定解析的垂直号：
    必须至少有一条固定链接/RSS/合集，才允许自动抓取，避免按名称泛抓。"""
    name = (account.get("name") or "").strip()
    if account.get("type") == "券商" and name != "汽车琰究":
        return False, "按收录规则，券商类公众号只收录国联民生证券汽车组「汽车琰究」"
    certified = (account.get("certified") or "").strip()
    if certified not in ("已认证", "文章级核验"):
        return False, "认证状态未核验（certified≠已认证），暂不自动抓取"
    if certified == "文章级核验":
        has_anchor = bool(account.get("links") or account.get("rss_url")
                          or account.get("feed_id") or account.get("albums"))
        if not has_anchor:
            return False, "文章级核验号必须配置固定链接/RSS/合集，暂不按名称泛抓"
    return True, ""


def parse_sogou_articles(page_html):
    """解析搜狗微信搜索结果页；返回 [(title, url, summary, published_dt)]。"""
    low = page_html.lower()
    if "验证码" in page_html or "antispider" in low or "异常访问" in page_html:
        raise RuntimeError("搜狗微信触发反爬验证（需人工登录/换 IP）")
    out = []
    blocks = re.split(r'<li id="sogou_vr_', page_html)[1:]
    for b in blocks:
        m = re.search(r'<h3[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not m:
            continue
        href = html.unescape(m.group(1)).strip()
        title = strip_html(m.group(2))
        summary = ""
        sm = re.search(r'<p class="txt-info"[^>]*>(.*?)</p>', b, re.S)
        if sm:
            summary = strip_html(sm.group(1))
        ts = None
        tm = re.search(r"timeConvert\('(\d{10})'\)", b)
        if tm:
            try:
                ts = datetime.fromtimestamp(int(tm.group(1)), CST)
            except Exception:  # noqa: BLE001
                ts = None
        if href.startswith("/"):
            href = "https://weixin.sogou.com" + href
        if title and href.startswith("http"):
            out.append((title, href, summary, ts))
    if not out:
        # 没有任何结果块：可能是真无结果，也可能是反爬/验证页伪装成 200
        if "没有找到" in page_html or "暂无相关" in page_html:
            return []
        raise RuntimeError("搜狗微信未返回可解析文章（可能为反爬验证或页面结构变化）")
    return out


def _load_wewe_all_feeds(wewe_base):
    """若配置了 WEWE_RSS_BASE_URL，拉取 /feeds/all.json（回退 /feeds/all.atom），按公众号名分组返回。"""
    if not wewe_base:
        return {}, ""
    by_name = {}
    # 优先 JSON Feed（包含 author.name / title / url / date_published / summary）
    for path, kind in [("/feeds/all.json", "json"), ("/feeds/all.atom", "atom")]:
        try:
            raw = fetch(wewe_base + path, timeout=20, retries=1)
            if kind == "json":
                data = json.loads(raw)
                for it in (data.get("items") or []):
                    author = ""
                    if isinstance(it.get("author"), dict):
                        author = (it["author"].get("name") or "").strip()
                    elif isinstance(it.get("authors"), list) and it["authors"]:
                        author = (it["authors"][0].get("name") or "").strip()
                    title = strip_html(it.get("title") or "")
                    link = (it.get("url") or it.get("id") or "").strip()
                    summary = strip_html(it.get("summary") or it.get("content_text") or it.get("content_html") or "")
                    pub = it.get("date_published") or it.get("date_modified") or ""
                    if author and title and link:
                        key = re.sub(r"\s+", "", author).lower()
                        by_name.setdefault(key, []).append({
                            "title": title, "link": link, "summary_raw": summary, "published_raw": pub
                        })
                return by_name, f"wewe-rss({path})"
            else:
                root = ET.fromstring(raw.encode("utf-8"))
                for ent in root.findall("atom:entry", NS):
                    author = nodes_text(ent, ["atom:author/atom:name"])
                    title = strip_html(nodes_text(ent, ["atom:title"]))
                    link = ""
                    for lk in ent.findall("atom:link", NS):
                        href = (lk.attrib.get("href") or "").strip()
                        if href and lk.attrib.get("rel", "alternate") == "alternate":
                            link = href
                            break
                    summary = strip_html(nodes_text(ent, ["atom:summary", "atom:content"]))
                    pub = nodes_text(ent, ["atom:published", "atom:updated"])
                    if author and title and link:
                        key = re.sub(r"\s+", "", author).lower()
                        by_name.setdefault(key, []).append({
                            "title": title, "link": link, "summary_raw": summary, "published_raw": pub
                        })
                return by_name, f"wewe-rss({path})"
        except Exception:  # noqa: BLE001
            continue
    return {}, "wewe-rss 聚合源拉取失败"


def fetch_wechat(accounts, now, seen_urls, seen_titles, verbose=True):
    """抓取公众号白名单：
    按优先级依次尝试：
    1) WeWe-RSS / RSSHub（单号 rss_url、feed_id 或全局 WEWE_RSS_BASE_URL/feeds/all.json 自动按号匹配）；
    2) 微信公开合集直连（biz + albums，无需登录/无验证码，GitHub Actions 原生可用）；
    3) 搜狗微信检索（带反爬熔断，避免云端 IP 连续触发验证码拖慢任务）；
    4) 固定文章直链 links 补收。
    失败/无更新/未启用都如实记录，绝不用其他来源顶替或伪造。
    """
    records, report, meta = [], [], []
    horizon = now - timedelta(days=30)
    deadline = time.time() + 150
    wewe_base = (os.environ.get("WEWE_RSS_BASE_URL") or "").strip().rstrip("/")
    wewe_all, wewe_note = _load_wewe_all_feeds(wewe_base) if wewe_base else ({}, "")
    # 账号之间互相独立，改成小并发（4 路）+ 共享去重锁 + 搜狗熔断计数：
    # 串行时 22 个号逐个等超时，单这一段的硬上限就到 5 分钟；并发后按账号最慢的那个算。
    dedup_lock = threading.Lock()
    sogou_state = {"blocked": 0}

    def _one_account(acc):
        records = []
        name = (acc.get("name") or "").strip()
        if not name:
            return None
        sid = acc.get("id") or ("wechat-" + hashlib.md5(name.encode("utf-8")).hexdigest()[:8])
        status = {"id": sid, "name": "公众号·" + name, "board": "wechat",
                  "url": wechat_search_url(name), "status": "ok", "count": 0,
                  "raw": 0, "error": ""}
        allowed, why = wechat_allowed(acc)
        cfg_status = (acc.get("status") or "active").strip()
        if not allowed:
            status["status"] = "manual"
            status["error"] = why
        elif cfg_status != "active":
            status["status"] = "manual"
            status["error"] = acc.get("error") or f"白名单状态为 {cfg_status}，未启用自动抓取"
        elif time.time() > deadline:
            status["status"] = "timeout"
            status["error"] = "本轮超过公众号抓取时间预算，未完成，下轮重试；未用其他来源顶替"
        else:
            def _keep_wx_item(title, link, summary, ts, strict_title=False):
                if not title or not link or ts is None:
                    return False
                if is_market_commentary(title):
                    return False
                if RELEVANCE_NON_NEWS_RE.search(title):
                    return False
                if strict_title and not (is_robot_related(title, "zh")
                                         or is_robot_strong(title, "zh")
                                         or is_robot_related(title, "en")
                                         or is_robot_strong(title, "en")):
                    return False
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=CST)
                else:
                    ts = ts.astimezone(CST)
                if ts < horizon or ts > now + timedelta(hours=6):
                    return False
                if not (is_robot_related(title, "zh")
                        or is_robot_related(summary, "zh")
                        or is_robot_strong(title, "zh")
                        or is_robot_strong(summary, "zh")):
                    return False
                rel_ok, rel = relevance_assess(title, summary, sid, "domestic", "zh")
                if not rel_ok:
                    return False
                url_key = re.sub(r"[#?].*$", "", link).rstrip("/")
                tkey = norm_title(title)[:28]
                with dedup_lock:
                    if url_key in seen_urls or (tkey and tkey in seen_titles):
                        return False
                    seen_urls.add(url_key)
                    if tkey:
                        seen_titles.add(tkey)
                records.append({
                    "board": "domestic",
                    "title": title,
                    "title_original": "",
                    "summary": shorten(summary, 240),
                    "summary_original": "",
                    "source": "公众号·" + name,
                    "source_id": sid,
                    "via": name,
                    "url": link,
                    "published": ts.isoformat(),
                    "lang": "zh",
                    "companies": [],
                    "segment": classify_news_segment(title, summary),
                    "relevance": rel,
                    "is_placeholder": False,
                })
                status["count"] += 1
                return True

            # 1) 优先走 WeWe-RSS / RSSHub（支持单号 rss_url、feed_id，或全局 WEWE_RSS_BASE_URL 聚合源按公众号名自动匹配）
            rss_url = (acc.get("rss_url") or "").strip()
            feed_id = (acc.get("feed_id") or "").strip()
            if not rss_url and wewe_base and feed_id:
                rss_url = f"{wewe_base}/feeds/{feed_id}.atom"
            rss_ok = False
            name_key = re.sub(r"\s+", "", name).lower()
            if not rss_url and wewe_all and name_key in wewe_all:
                matched_ents = wewe_all[name_key]
                status["raw"] += len(matched_ents)
                status["url"] = wewe_base + "/feeds/all.json"
                for ent in matched_ents:
                    _keep_wx_item(ent.get("title") or "", ent.get("link") or "",
                                  ent.get("summary_raw") or "", parse_date(ent.get("published_raw") or ""))
                rss_ok = True
                if status["count"] == 0:
                    status["status"] = "empty"
                    status["error"] = f"{wewe_note} 近 30 天无机器人相关文章"
            elif rss_url and rss_url.startswith("http"):
                try:
                    rss_xml = fetch(rss_url, timeout=15, retries=0)
                    if not (rss_xml or "").strip():
                        status["status"] = "empty"
                        status["url"] = rss_url
                        status["error"] = "RSS 返回空内容（该公众号尚未采集到文章）"
                        rss_ok = True
                    else:
                        rss_entries = parse_feed(rss_xml)
                        status["raw"] += len(rss_entries)
                        status["url"] = rss_url
                        for ent in rss_entries:
                            _keep_wx_item(ent.get("title") or "", ent.get("link") or "",
                                          ent.get("summary_raw") or "", parse_date(ent.get("published_raw") or ""))
                        rss_ok = True
                        if status["count"] == 0:
                            status["status"] = "empty"
                            status["error"] = "RSS 中转源近 30 天无机器人相关文章"
                except Exception as e:  # noqa: BLE001
                    status["error"] = f"RSS 中转失败({type(e).__name__})，尝试后续通道"

            # 2) 微信公开合集直连（biz + albums，原生免登录/免验证码）
            album_ok = False
            biz = (acc.get("biz") or "").strip()
            albums = acc.get("albums") or []
            if not rss_ok and biz and albums:
                for alb in albums:
                    if time.time() > deadline:
                        break
                    aid = str(alb.get("album_id") or "").strip()
                    if not aid:
                        continue
                    try:
                        alb_arts = fetch_wechat_album(biz, aid, count=int(alb.get("count") or 15))
                        status["raw"] += len(alb_arts)
                        album_ok = True
                        for a in alb_arts:
                            _keep_wx_item(a.get("title") or "", a.get("url") or "",
                                          "", parse_date(a.get("published") or ""))
                    except Exception as e:  # noqa: BLE001
                        status["error"] = ((status["error"] + "；") if status["error"] else "")                             + f"合集抓取失败({type(e).__name__})"
                if album_ok and status["count"] == 0:
                    status["status"] = "empty"
                    status["error"] = "微信合集近 30 天无机器人相关文章"

            # 3) 搜狗微信检索回退（带云端反爬熔断）
            if not rss_ok and not album_ok:
                if sogou_state["blocked"] >= 2:
                    status["status"] = "fail"
                    status["error"] = "搜狗微信对当前云端 IP 触发反爬验证（已熔断）；配置 WEWE_RSS_BASE_URL 或账号 albums 即可自动抓取"
                else:
                    try:
                        page = fetch(status["url"], timeout=15, retries=0)
                        arts = parse_sogou_articles(page)
                        status["raw"] = len(arts)
                        for title, url, summary, ts in arts:
                            _keep_wx_item(title, url, summary, ts)
                        if status["count"] == 0:
                            status["status"] = "empty"
                            status["error"] = ("搜狗微信未返回该号近 30 天的可解析文章"
                                               "（可能无更新或触发反爬），未使用其他来源顶替")
                    except Exception as e:  # noqa: BLE001
                        status["status"] = "fail"
                        status["error"] = f"{type(e).__name__}: {str(e)[:160]}"
                        if "反爬" in str(e) or "验证码" in str(e):
                            with dedup_lock:
                                sogou_state["blocked"] += 1
            # 固定链接兜底：搜狗只能按关键词返回前 10 条，常常拿不到该号最新文章；
            # 白名单里配置的 links 逐条直连文章页，人工选定后每轮都会检查是否在窗口内。
            links = [u for u in (acc.get("links") or [])
                     if isinstance(u, str) and u.startswith("http")]
            pinned = 0
            for link in links:
                if time.time() > deadline:
                    break
                try:
                    page = fetch(link, timeout=15, retries=0)
                    info = parse_wechat_article_page(page)
                except Exception as e:  # noqa: BLE001
                    status["error"] = ((status["error"] + "；") if status["error"] else "") \
                        + f"固定链接抓取失败 {link[-12:]}：{type(e).__name__}"
                    continue
                ts = None
                if info.get("published"):
                    try:
                        ts = datetime.fromisoformat(info["published"])
                    except Exception:  # noqa: BLE001
                        ts = None
                if ts is None or ts < horizon or ts > now + timedelta(hours=6):
                    continue
                pin_title = info["title"]
                pin_summary = info.get("summary") or ""
                if is_market_commentary(pin_title):
                    continue
                if not (is_robot_related(pin_title, "zh") or is_robot_strong(pin_title, "zh")
                        or is_robot_related(pin_title, "en") or is_robot_strong(pin_title, "en")):
                    continue
                pin_ok, pin_rel = relevance_assess(pin_title, pin_summary, sid, "domestic", "zh")
                if not pin_ok:
                    continue
                url_key = re.sub(r"[#?].*$", "", link).rstrip("/")
                tkey = norm_title(info["title"])[:28]
                with dedup_lock:
                    if url_key in seen_urls or (tkey and tkey in seen_titles):
                        continue
                    seen_urls.add(url_key)
                    if tkey:
                        seen_titles.add(tkey)
                records.append({
                    "board": "domestic",
                    "title": info["title"],
                    "title_original": "",
                    "summary": shorten(info.get("summary") or "", 240),
                    "summary_original": "",
                    "source": "公众号·" + name,
                    "source_id": sid,
                    "via": name,
                    "url": link,
                    "published": ts.isoformat(),
                    "lang": "zh",
                    "companies": [],
                    "segment": pin_rel.get("segment") or classify_news_segment(info["title"], info.get("summary") or ""),
                    "relevance": pin_rel,
                    "is_placeholder": False,
                })
                pinned += 1
            if pinned:
                status["status"] = "ok"
                status["count"] += pinned
                status["error"] = ((status["error"] + "；") if status["error"] else "") \
                    + f"固定链接补收 {pinned} 篇"
        return records, status, {
            "name": name,
            "type": acc.get("type") or "",
            "certified": acc.get("certified") or "",
            "reason": acc.get("reason") or "",
            "status": status["status"],
            "error": status["error"],
            "count": status["count"],
        }

    from concurrent.futures import ThreadPoolExecutor
    todo = [a for a in accounts if (a.get("name") or "").strip()]
    if todo:
        # 4 路并发：既压缩整段耗时，又不至于瞬间打满搜狗/微信触发反爬
        with ThreadPoolExecutor(max_workers=min(4, len(todo))) as pool:
            for res in pool.map(_one_account, todo):
                if not res:
                    continue
                recs, status, meta_entry = res
                records.extend(recs)
                report.append(status)
                meta.append(meta_entry)
                if verbose:
                    print(f"  [{'OK  ' if status['status'] == 'ok' else status['status'].upper():<6}]"
                          f" {status['name']:<26} kept={status['count']}"
                          + (f" {status['error']}" if status["error"] else ""), flush=True)
    return records, report, meta


def load_wechat_article_cfg():
    """读取「汽车琰究」文章栏配置；缺失时返回一个可渲染的失败态。"""
    base = {
        "account": "汽车琰究", "type": "券商", "certified": "已认证",
        "auto_discover": True, "links": [], "max_items": 6,
        "album": {}, "note": "",
    }
    if not os.path.exists(WECHAT_ARTICLES_FILE):
        base["_error"] = "wechat_articles.json 不存在"
        return base
    try:
        with open(WECHAT_ARTICLES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        base.update(data if isinstance(data, dict) else {})
    except Exception as e:  # noqa: BLE001
        base["_error"] = f"wechat_articles.json 读取失败：{e}"
    return base


def _wx_meta(pat, text, flags=re.S):
    m = re.search(pat, text, flags)
    return html.unescape(m.group(1)).strip() if m else ""


def parse_wechat_article_page(page_html):
    """解析 mp.weixin.qq.com 文章页：标题、发布时间、作者、摘要。"""
    if "环境异常" in page_html or "该内容已被发布者删除" in page_html:
        raise RuntimeError("微信返回环境异常/文章已删除")
    title = _wx_meta(r'<meta property="og:title" content="(.*?)"', page_html)
    if not title:
        title = _wx_meta(r'<h1[^>]*class="rich_media_title"[^>]*>(.*?)</h1>', page_html)
    title = strip_html(title)
    ct = _wx_meta(r'var ct = "(\d+)"', page_html)
    if not ct:
        ct = _wx_meta(r'<meta property="article:published_time" content="(\d+)"', page_html)
    published = ""
    if ct:
        try:
            published = datetime.fromtimestamp(int(ct), CST).isoformat()
        except Exception:  # noqa: BLE001
            published = ""
    author = _wx_meta(r'var author = "(.*?)"', page_html)
    if not author:
        author = _wx_meta(r'<meta name="author" content="(.*?)"', page_html)
    account = _wx_meta(r'id="js_name"[^>]*>(.*?)</a>', page_html)
    if not account:
        account = _wx_meta(r'nick_name["\']?\s*[:=]\s*["\'](.*?)["\']', page_html)
    biz = _wx_meta(r'var biz = "(.*?)"', page_html)
    desc = _wx_meta(r'<meta name="description" content="(.*?)"', page_html)
    body = ""
    m = re.search(r'id="js_content"[^>]*>(.*?)</div>', page_html, re.S)
    if m:
        body = re.sub(r"\s+", " ", strip_html(m.group(1))).strip()
    summary = desc or body[:200]
    if not title:
        raise RuntimeError("未解析到文章标题")
    return {"title": title, "published": published,
            "author": strip_html(author), "summary": summary[:240],
            "account": strip_html(account), "biz": biz}


def fetch_wechat_album(biz, album_id, count=20):
    """解析公众号合集页（公开 JSON），返回文章列表；拿不到就抛错。"""
    url = ("https://mp.weixin.qq.com/mp/appmsgalbum?action=getalbum&__biz="
           + urllib.parse.quote(biz, safe="")
           + "&album_id=" + urllib.parse.quote(str(album_id), safe="")
           + f"&count={int(count)}&f=json")
    raw = fetch(url, timeout=25, retries=1)
    data = json.loads(raw)
    arts = (data.get("getalbum_resp") or {}).get("article_list") or []
    out = []
    for a in arts:
        ts = a.get("create_time") or a.get("publish_time")
        published = ""
        if ts:
            try:
                published = datetime.fromtimestamp(int(ts), CST).isoformat()
            except Exception:  # noqa: BLE001
                published = ""
        u = (a.get("url") or "").replace("http://", "https://", 1)
        if a.get("title") and u:
            out.append({"title": strip_html(a["title"]), "url": u,
                        "published": published})
    return out


def _wx_key(url, title="", published=""):
    """同一篇文章的短链与 __biz 长链不同，用标题+日期做去重签名。"""
    t = re.sub(r"\s+", "", title or "")
    if t:
        return "t:" + t[:40] + "|" + (published or "")[:10]
    m = re.search(r"[?&]sn=([0-9a-fA-F]+)", url or "")
    if m:
        return "sn:" + m.group(1).lower()
    return (url or "").split("#")[0]


def load_prev_article_cache():
    try:
        with open(DATA_JSON, "r", encoding="utf-8") as f:
            d = json.load(f)
        return {_wx_key(i.get("url"), i.get("title"), i.get("published")): i
                for i in ((d.get("wechat_articles") or {}).get("items") or [])}
    except Exception:  # noqa: BLE001
        return {}


def fetch_wechat_articles(cfg, now, verbose=True):
    """抓取「汽车琰究」最新文章：手动链接清单 + 合集自动发现。
    抓不到也保留栏目，返回 last_success 与失败原因。"""
    account = cfg.get("account") or "汽车琰究"
    prev = load_prev_article_cache()
    items, errors = [], []
    # 与公众号白名单同理：给文章栏设总预算，避免个别页面拖住整轮任务
    deadline = time.time() + 120
    auto = {"enabled": bool(cfg.get("auto_discover")),
            "status": "off", "count": 0, "label": "", "error": ""}

    def add(meta, url, fallback_title=""):
        cached = prev.get(_wx_key(url, meta.get("title") or fallback_title,
                                  meta.get("published"))) or {}
        item = {
            "title": meta.get("title") or fallback_title or cached.get("title") or "（无标题）",
            "published": meta.get("published") or cached.get("published") or "",
            "author": meta.get("author") or cached.get("author") or "",
            "summary": (meta.get("summary") or cached.get("summary")
                        or "（该文章未返回摘要，请点击原文查看）"),
            "url": url,
            "source": "公众号·" + account,
        }
        sig = _wx_key(url, item["title"], item["published"])
        if any(_wx_key(x["url"], x["title"], x["published"]) == sig for x in items):
            return
        items.append(item)

    # 1) 手动链接：逐个抓文章页，并核对公众号归属
    links = [u for u in (cfg.get("links") or []) if isinstance(u, str) and u.strip()]
    page_budget = 4
    wl_accounts, _ = load_wechat_sources()
    wl = {(a.get("name") or "").strip(): a for a in wl_accounts}
    rejected, external_records = [], []
    cfg_biz = ((cfg.get("album") or {}).get("biz") or cfg.get("biz") or "")
    for url in links[:12]:
        if time.time() > deadline:
            errors.append("本轮超过文章栏抓取时间预算，其余手动链接跳过")
            break
        try:
            page = fetch(url.strip(), timeout=12, retries=0)
            meta = parse_wechat_article_page(page)
            acc = (meta.get("account") or "").strip()
            if not acc:
                rejected.append({"url": url.strip(), "account": "",
                                 "reason": "无法确认公众号归属，未入库"})
                continue
            if acc != account:
                info = wl.get(acc)
                if info and info.get("type") == "券商":
                    rejected.append({"url": url.strip(), "account": acc,
                                     "reason": "其他券商公众号，按规则只收国联民生「汽车琰究」"})
                elif info and info.get("certified") == "已认证":
                    external_records.append({
                        "board": "domestic", "title": meta["title"],
                        "title_original": "", "summary": meta["summary"],
                        "summary_original": "", "source": "公众号·" + acc,
                        "source_id": "", "via": acc, "url": url.strip(),
                        "published": meta["published"], "lang": "zh",
                        "companies": [], "is_placeholder": False,
                        "segment": classify_news_segment(meta["title"], meta["summary"]),
                    })
                else:
                    rejected.append({"url": url.strip(), "account": acc,
                                     "reason": "不在公众号白名单或未认证，未入库"})
                continue
            if cfg_biz and meta.get("biz") and meta["biz"] != cfg_biz:
                rejected.append({"url": url.strip(), "account": acc,
                                 "reason": "公众号 biz 与「汽车琰究」不一致，未入库"})
                continue
            add(meta, url.strip())
        except Exception as e:  # noqa: BLE001
            errors.append(f"手动链接失败 {url[-18:]}：{type(e).__name__}: {str(e)[:80]}")

    # 2) 合集自动发现（遍历配置中的多个合集，只覆盖被合集收录的文章）
    albums = cfg.get("albums") or []
    if not albums and (cfg.get("album") or {}).get("album_id"):
        albums = [cfg["album"]]
    biz = ((cfg.get("album") or {}).get("biz") or cfg.get("biz") or "")
    if auto["enabled"] and albums and biz:
        auto["albums"] = []
        for alb in albums:
            if time.time() > deadline:
                auto["albums"].append({"album_id": alb.get("album_id"),
                                       "label": alb.get("label") or "", "status": "fail",
                                       "count": 0, "error": "超过文章栏抓取时间预算"})
                continue
            aid = alb.get("album_id")
            item_auto = {"album_id": aid, "label": alb.get("label") or "",
                         "status": "fail", "count": 0, "error": ""}
            try:
                arts = fetch_wechat_album(biz, aid, alb.get("count", 20))
                item_auto.update(status="ok", count=len(arts))
                auto["count"] += len(arts)
                for a in sorted(arts, key=lambda x: x.get("published") or "", reverse=True)[:12]:
                    key = _wx_key(a["url"], a["title"], a["published"])
                    cached = prev.get(key)
                    if (cached and cached.get("summary")) or page_budget <= 0 \
                            or time.time() > deadline:
                        items.append({
                            "title": a["title"], "published": a["published"],
                            "author": (cached or {}).get("author") or "",
                            "summary": (cached or {}).get("summary")
                                       or "（该文章未返回摘要，请点击原文查看）",
                            "url": a["url"], "source": "公众号·" + account,
                        })
                        continue
                    try:
                        page = fetch(a["url"], timeout=12, retries=0)
                        meta = parse_wechat_article_page(page)
                        meta["title"] = meta.get("title") or a["title"]
                        meta["published"] = meta.get("published") or a["published"]
                        add(meta, a["url"], a["title"])
                    except Exception as e:  # noqa: BLE001
                        errors.append(f"合集文章失败 {a['title'][:14]}：{type(e).__name__}")
                        items.append({
                            "title": a["title"], "published": a["published"],
                            "author": "", "summary": "（该文章未返回摘要，请点击原文查看）",
                            "url": a["url"], "source": "公众号·" + account,
                        })
                    page_budget -= 1
            except Exception as e:  # noqa: BLE001
                item_auto["error"] = f"{type(e).__name__}: {str(e)[:100]}"
            auto["albums"].append(item_auto)
        auto["status"] = "ok" if any(a["status"] == "ok" for a in auto["albums"]) else "fail"
        auto["error"] = "" if auto["status"] == "ok" else "所有合集都未能解析"
        auto["label"] = "、".join(a["label"] for a in auto["albums"] if a["label"])

    # 去重、按发布时间倒序、按近 N 天过滤、截断
    uniq, seen = [], set()
    for it in sorted(items, key=lambda x: x.get("published") or "", reverse=True):
        k = _wx_key(it["url"], it["title"], it["published"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(it)
    total_found = len(uniq)
    max_items = int(cfg.get("max_items") or 7)
    uniq = uniq[:max_items]

    if uniq:
        status, error = "ok", ""
    elif errors or auto["status"] == "fail" or cfg.get("_error"):
        status = "fail"
        error = cfg.get("_error") or "；".join(errors[:2]) or auto.get("error") or "抓取失败"
    else:
        status, error = "empty", "暂未抓到可解析文章"

    meta = {
        "account": account,
        "type": cfg.get("type") or "券商",
        "certified": cfg.get("certified") or "已认证",
        "status": status,
        "error": error,
        "max_items": max_items,
        "total_found": total_found,
        "rejected": rejected,
        "external_records": external_records,
        "last_attempt": now.isoformat(),
        "last_success": now.isoformat() if uniq else "",
        "auto_discover": auto,
        "items": uniq,
    }
    if verbose:
        print(f"  [{'OK  ' if status == 'ok' else status.upper():<6}] 公众号·{account} 文章栏"
              f" kept={len(uniq)} auto={auto['status']}/{auto['count']}"
              + (f" {error}" if error else ""))
    return meta



# -------------------------------------------------------- 自定义信源与合规审查 ----
COMPETING_BROKER_WORDS = (
    "中信证券", "中金公司", "中金点睛", "华泰证券", "国泰君安", "海通证券",
    "广发证券", "招商证券", "申万宏源", "银河证券", "兴业证券", "天风证券",
    "长江证券", "东吴证券", "浙商证券", "开源证券", "方正证券", "安信证券",
    "国信证券", "光大证券", "平安证券", "东方证券", "中信建投", "国盛证券",
)
ALLOWED_GUOLIAN_WORDS = ("国联民生", "国联证券", "民生证券", "汽车琰究")


def validate_custom_source(item):
    """合规审查：验证 URL 格式并拦截非国联民生系的竞争券商来源。"""
    url = str(item.get("url") or "").strip()
    name = str(item.get("name") or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        return False, "仅支持 http:// 或 https:// 开头的有效网址"
    blob = f"{name} {url}"
    if any(w in blob for w in COMPETING_BROKER_WORDS) and not any(w in blob for w in ALLOWED_GUOLIAN_WORDS):
        return False, "按收录规则，券商类信源仅收录国联民生证券研究所体系"
    return True, "ok"


def load_custom_sources():
    """读取 custom_sources.json，拆分为动态抓取通道（rss/site）与直链文章（article/wechat）。"""
    if not os.path.exists(CUSTOM_SOURCES_FILE):
        return [], []
    try:
        with open(CUSTOM_SOURCES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print(f"[WARN] custom_sources.json 读取失败：{e}", flush=True)
        return [], []
    items = data.get("sources") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    dyn_channels, direct_articles = [], []
    for idx, it in enumerate(items or []):
        if not isinstance(it, dict):
            continue
        if it.get("enabled", True) is False:
            continue
        ok, _ = validate_custom_source(it)
        if not ok:
            continue
        url = str(it.get("url") or "").strip()
        name = str(it.get("name") or "").strip() or site_of(url) or f"自定义信源{idx + 1}"
        board = it.get("board") if it.get("board") in ("domestic", "overseas", "bigtech") else "domestic"
        lang = it.get("lang") if it.get("lang") in ("zh", "en") else ("zh" if CJK_CHAR.search(name) else "en")
        stype = str(it.get("type") or "").lower().strip()
        if not stype:
            if "mp.weixin.qq.com" in url:
                stype = "wechat"
            elif any(k in url.lower() for k in ("rss", "feed", ".xml", "atom")):
                stype = "rss"
            elif urllib.parse.urlparse(url).path.strip("/") == "":
                stype = "site"
            else:
                stype = "article"
        if stype == "rss":
            dyn_channels.append({
                "id": f"custom-rss-{idx}", "name": f"自定义 · {name}", "board": board,
                "lang": lang, "url": url, "filter": None, "channel": "custom",
            })
        elif stype == "site":
            dom = site_of(url)
            if dom:
                q = f'site:{dom} (机器人 OR 人形机器人 OR 具身智能 OR robot OR humanoid) when:14d'
                dyn_channels.append({
                    "id": f"custom-site-{idx}", "name": f"自定义站点 · {name}", "board": board,
                    "lang": lang, "url": gnews(q) if lang == "zh" else gnews(q, hl="en-US", gl="US", ceid="US:en"),
                    "filter": None, "channel": "custom",
                })
        else:
            direct_articles.append({"name": name, "url": url, "board": board, "lang": lang, "type": stype})
    return dyn_channels, direct_articles


def fetch_custom_direct_articles(direct_articles, now, seen_urls, seen_titles):
    """直接抓取用户通过网址栏提交的单篇新闻/公众号文章。"""
    out = []
    for it in direct_articles:
        url = it["url"]
        if url in seen_urls:
            continue
        title = it["name"]
        summary = ""
        try:
            html_txt = fetch(url, timeout=15, retries=0)
            m_og = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', html_txt, re.I)
            m_t = re.search(r'<title[^>]*>([^<]+)</title>', html_txt, re.I)
            m_desc = re.search(r'<meta[^>]+(?:name=["\']description["\']|property=["\']og:description["\'])[^>]+content=["\']([^"\']+)["\']', html_txt, re.I)
            if m_og and m_og.group(1).strip():
                title = html.unescape(m_og.group(1).strip())
            elif m_t and m_t.group(1).strip():
                title = html.unescape(m_t.group(1).strip())
            if m_desc and m_desc.group(1).strip():
                summary = html.unescape(m_desc.group(1).strip())[:240]
        except Exception:
            pass
        nt = norm_title(title)
        if nt in seen_titles:
            continue
        rel_ok, rel = relevance_assess(title, summary, "custom-article", it["board"], it["lang"])
        if not rel_ok:
            continue
        seen_urls.add(url)
        seen_titles.add(nt)
        out.append({
            "title": title,
            "title_original": "",
            "summary": summary or f"通过自定义网址收录，来源：{it['name']}",
            "url": url,
            "source": f"自定义 · {it['name']}",
            "source_id": "custom-article",
            "source_kind": "custom",
            "board": it["board"],
            "lang": it["lang"],
            "published": now.isoformat(),
            "published_label": now.strftime("%m-%d %H:%M"),
            "links": [{"title": title, "url": url, "source": it["name"]}],
            "related": 1,
            "relevance": rel,
        })
    return out


def collect(verbose=True):
    now = datetime.now(CST)
    horizon = now - timedelta(days=60)
    records, report, seen_urls, seen_titles = [], [], set(), set()
    # 大厂通道口径统计：进入判定的条数 / 判定为非机器人被剔除 / 机器人相关但不属大厂被分流
    stats = {"bt_raw": 0, "bt_dropped": 0, "bt_demoted": 0, "rel_dropped": 0}

    custom_channels, custom_articles = load_custom_sources()
    all_sources = list(SOURCES) + custom_channels
    if verbose:
        print(f"      并发拉取 {len(all_sources)} 个通道（含自定义 {len(custom_channels)} 个）...", flush=True)
    fetched = fetch_sources(all_sources)
    tick(f"通道并发抓取（{len(all_sources)} 个）")

    # Bing 会间歇性把 RSS 请求 302 到首页 HTML；先并发识别非 XML 响应，
    # 再用同关键词的 Google News RSS 批量兜底，避免在逐条解析时串行重试。
    fb_map = {}
    for src in all_sources:
        src.pop("_gnews_fallback", None)   # 常驻进程多轮抓取时重置上一轮标记
        kind = src.get("channel") or ("bing" if src["id"].startswith("bing") else "direct")
        body, err = fetched.get(src["id"], (None, ""))
        if err or not body or kind not in ("bing", "bing_site"):
            continue
        if not looks_like_xml(body):
            fb_map[src["id"]] = {"id": src["id"], "url": bing_gnews_url(src)}
    if fb_map:
        fb = fetch_sources(list(fb_map.values()), workers=12, timeout=8)
        src_by_id = {s["id"]: s for s in all_sources}
        recovered = 0
        for sid in fb_map:
            body, err = fb.get(sid, (None, ""))
            if body and not err and looks_like_xml(body):
                fetched[sid] = (body, "")
                src_by_id[sid]["_gnews_fallback"] = True
                recovered += 1
        if verbose:
            print(f"      Bing 非 RSS {len(fb_map)} 个，Google News 兜底恢复 {recovered} 个", flush=True)
    tick(f"Bing 非RSS检测 + GoogleNews 兜底（{len(fb_map)} 个）")

    for src in all_sources:
        kind = src.get("channel") or ("bing" if src["id"].startswith("bing") else "direct")
        if src.get("reprint"):
            kind = "reprint"
        status = {"id": src["id"], "name": src["name"], "board": src["board"],
                  "kind": kind, "url": src["url"], "status": "ok",
                  "count": 0, "raw": 0, "error": ""}
        used_gnews = bool(src.get("_gnews_fallback"))
        if used_gnews:
            status["fallback"] = "gnews"
            status["note"] = "Bing 返回非 RSS，已用 Google News 兜底"
        xml_text, err = fetched.get(src["id"], (None, "未抓取"))
        if xml_text is None or err:
            status["status"] = "fail"
            status["error"] = err or "空响应"
            report.append(status)
            if verbose:
                print(f"  [FAIL] {src['name']:<26} {status['error']}")
            continue
        try:
            entries = parse_feed(xml_text)
        except Exception as e:  # noqa: BLE001
            snippet = re.sub(r"\s+", " ", (xml_text or "")[:100])
            status["status"] = "fail"
            status["error"] = (f"{type(e).__name__}: {str(e)[:100]} | body:{snippet}"
                               + (" | Google News 兜底响应仍非 RSS" if used_gnews else ""))
            report.append(status)
            if verbose:
                print(f"  [FAIL] {src['name']:<26} {status['error']}")
            continue

        status["raw"] = len(entries)
        for ent in entries:
            title = ent["title"]
            link = ent["link"]
            if not title or not link:
                continue
            if src["id"].startswith("gnews"):
                title = unwrap_gnews_title(title)
            link = unwrap_bing(link)
            if not link.startswith("http"):
                continue

            dt = parse_date(ent["published_raw"])
            if dt is None:
                continue
            dt = dt.astimezone(CST)
            if dt < horizon or dt > now + timedelta(hours=6):
                continue

            is_gnews = src["id"].startswith("gnews") or used_gnews
            is_bing = src["id"].startswith("bing") and not used_gnews
            is_site = src.get("channel") == "bing_site" and not used_gnews
            media = clean_media(ent.get("media", ""))
            if is_gnews:
                title = unwrap_gnews_title(title)
                # 去掉描述里重复的标题与媒体名，只留真正有信息量的片段
                if media and ent["summary_raw"].endswith(media):
                    ent["summary_raw"] = ent["summary_raw"][: -len(media)].strip()
                if ent["summary_raw"].startswith(title):
                    ent["summary_raw"] = ent["summary_raw"][len(title):].strip()
                if len(norm_title(ent["summary_raw"])) <= len(norm_title(title)):
                    ent["summary_raw"] = ""

            blob = f"{title} {ent['summary_raw']}"
            if src["board"] == "bigtech":
                stats["bt_raw"] += 1
            mode = src["filter"]
            if mode == "zh":                       # 标题或摘要命中中文机器人词
                keep = is_robot_related(blob, "zh")
            elif mode == "zh_title":               # 媒体 RSS：标题必须命中，避免正文提一句就误收
                keep = is_robot_related(title, "zh")
            elif mode == "en":
                keep = is_robot_related(blob, "en")
            elif mode == "en_title":
                keep = is_robot_related(title, "en")
            elif mode == "robot_only":             # 大厂源：任何语种，但必须与机器人相关
                keep = is_robot_related(blob, "zh") or is_robot_related(blob, "en")
            else:
                keep = True
            if not keep:
                if src["board"] == "bigtech":
                    stats["bt_dropped"] += 1
                continue

            # 统一相关性闸门：泛科技源按条目过滤，避免手机/汽车/芯片新闻混入
            rel_ok, rel = relevance_assess(title, ent["summary_raw"], src["id"],
                                           src["board"], src["lang"])
            if not rel_ok:
                stats["rel_dropped"] += 1
                continue

            url_key = re.sub(r"[#?].*$", "", link).rstrip("/")
            tkey = norm_title(title)[:28]
            if url_key in seen_urls or (tkey and tkey in seen_titles):
                continue

            # 「大厂重点」口径：必须与机器人强相关，且是大厂/头部机器人公司的内容
            lang = src["lang"]
            bt_title = bigtech_hit(title)
            bt_all = bt_title or bigtech_hit(blob)
            # 标题直接讲机器人，或摘要出现强相关词（本体/核心零部件/具身智能等）
            robot_ok = (is_robot_related(title, "zh") or is_robot_related(title, "en")
                        or is_robot_strong(title, "zh") or is_robot_strong(title, "en")
                        or is_robot_strong(blob, "zh") or is_robot_strong(blob, "en"))

            board = src["board"]
            if board == "bigtech":
                own_company = SOURCE_COMPANY.get(src["id"])
                if robot_ok and (bt_all or own_company):
                    board = "bigtech"
                else:
                    # 与机器人无关/只是顺带提及 → 不进「大厂重点」
                    board = "overseas" if lang == "en" else "domestic"
                    bt_all = bt_title
                    stats["bt_demoted"] += 1
            elif robot_ok and bt_title:
                # 标题点名机器人大厂 + 机器人相关 → 归入大厂重点
                board = "bigtech"

            summary = shorten(ent["summary_raw"], 240 if lang == "zh" else 460)

            # 取数通道：定向检索的条目在页面按原站署名，真实通道另存字段以便追溯
            if is_site:
                if host_matches(link, src.get("domain") or ""):
                    display_source = src["origin"]
                else:
                    display_source = media or site_of(link)
                src_kind, via = "bing_site", "定向检索"
            elif is_bing:
                display_source = media or site_of(link)
                src_kind, via = "bing", ("Bing" if media else "")
            elif is_gnews:
                display_source = media or site_of(link)
                src_kind = "gnews"
                via = "Google News 兜底" if used_gnews else (src["name"] if media else "")
            else:
                display_source = src["name"]
                src_kind, via = "direct", ""

            seen_urls.add(url_key)
            if tkey:
                seen_titles.add(tkey)
            # 行情评论式标题（走势稳健/震荡/涨停/股价…）不是新闻事件，整条不入库
            if is_market_commentary(title):
                continue
            record = {
                "board": board,
                "title": title,
                "title_original": "",
                "summary": summary,
                "summary_original": "",
                "source": display_source,
                "source_id": src["id"],
                "source_kind": src_kind,
                "via_kind": src_kind,
                "via": via,
                "url": link,
                "published": dt.isoformat(),
                "lang": lang,
                "companies": (bt_title or bt_all)[:2],
                "segment": classify_news_segment(title, summary),
                "relevance": rel,
                "is_placeholder": False,
            }
            if is_site:
                record["channel"] = f"{SITE_CHANNEL}（site:{src['domain']}）"
                record["channel_detail"] = f"site:{src['domain']} {src.get('query', '')}".strip()
            if src.get("reprint"):
                record["reprint"] = True
            records.append(record)
            status["count"] += 1

        report.append(status)
        if verbose:
            flag = "OK  " if status["status"] == "ok" else "FAIL"
            print(f"  [{flag}] {src['name']:<26} raw={status['raw']:<4} kept={status['count']}")

    tick("解析 + 相关性闸门")

    # ---- 微信公众号白名单（独立通道：失败/无更新/未启用都如实记录） ----
    wechat_accounts, wechat_note = load_wechat_sources()
    wechat_meta = []
    if wechat_accounts:
        if verbose:
            print(f"      公众号白名单 {len(wechat_accounts)} 个 ...", flush=True)
        # 搜狗微信在境外机房可能长时间不返回，用守护线程加硬上限，避免拖垮整轮
        box = []
        th = threading.Thread(
            target=lambda: box.append(fetch_wechat(wechat_accounts, now,
                                                   seen_urls, seen_titles, verbose)),
            daemon=True)
        th.start()
        th.join(timeout=180)
        if box:
            w_records, w_report, w_meta = box[0]
        else:
            w_records = []
            w_report = [{"id": a.get("id") or "wechat", "name": "公众号·" + (a.get("name") or ""),
                         "board": "wechat", "url": "", "status": "timeout", "count": 0,
                         "raw": 0,
                         "error": "公众号抓取超过 3 分钟上限，本轮未完成；未用其他来源顶替"}
                        for a in wechat_accounts]
            w_meta = [{"name": a.get("name") or "", "type": a.get("type") or "",
                       "certified": a.get("certified") or "", "reason": a.get("reason") or "",
                       "status": "timeout", "error": "超过本轮时间上限", "count": 0}
                      for a in wechat_accounts]
        records.extend(w_records)
        report.extend(w_report)
        wechat_meta = {"note": wechat_note, "accounts": w_meta}
    tick(f"公众号白名单（{len(wechat_accounts)} 个）")

    # ---- 「汽车琰究」文章栏：手动链接清单 + 合集自动发现，抓不到也保留栏目 ----
    article_cfg = load_wechat_article_cfg()
    abox = []
    th2 = threading.Thread(target=lambda: abox.append(fetch_wechat_articles(article_cfg, now,
                                                                           verbose)),
                           daemon=True)
    th2.start()
    th2.join(timeout=120)
    if abox:
        article_meta = abox[0]
    else:
        article_meta = {
            "account": "汽车琰究", "type": "券商", "certified": "已认证",
            "status": "fail", "error": "文章栏抓取超过 2 分钟上限，本轮未完成",
            "max_items": int(article_cfg.get("max_items") or 7), "total_found": 0,
            "rejected": [], "external_records": [], "last_attempt": now.isoformat(),
            "last_success": "",
            "auto_discover": {"enabled": bool(article_cfg.get("auto_discover")),
                              "status": "fail", "count": 0, "label": "",
                              "error": "超过本轮时间上限", "albums": []},
            "items": [],
        }
    # 手动链接中属于其他已认证官方号的，按白名单转入国内新闻板块
    records.extend(article_meta.pop("external_records", []))
    if not article_meta.get("last_success"):
        try:
            with open(DATA_JSON, "r", encoding="utf-8") as fh:
                prev = (json.load(fh).get("wechat_articles") or {}).get("last_success")
            article_meta["last_success"] = prev or ""
        except Exception:  # noqa: BLE001
            pass

    tick("公众号文章栏（汽车琰究）")

    if custom_articles:
        c_recs = fetch_custom_direct_articles(custom_articles, now, seen_urls, seen_titles)
        records.extend(c_recs)
        if verbose:
            print(f"      自定义直链文章命中 {len(c_recs)} 条", flush=True)
    tick("自定义直链文章")
    return records, report, now, stats, wechat_meta, article_meta


def assign_companies(rec):
    if rec["companies"]:
        return rec["companies"]
    blob = rec["title"] + " " + rec["summary"]
    return bigtech_hit(blob)[:2]


def extract_meta_desc(page_html):
    """从文章页里取 meta description / og:description，作为缺失摘要的补充。"""
    pats = [
        r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']{20,})["\']',
        r'<meta[^>]+content=["\']([^"\']{20,})["\'][^>]+name=["\']description["\']',
        r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']{20,})["\']',
        r'<meta[^>]+content=["\']([^"\']{20,})["\'][^>]+property=["\']og:description["\']',
        r'<meta[^>]+name=["\']twitter:description["\'][^>]+content=["\']([^"\']{20,})["\']',
    ]
    for p in pats:
        m = re.search(p, page_html, re.I)
        if m:
            txt = strip_html(html.unescape(m.group(1)))
            if len(txt) >= 20:
                return txt
    return ""


def enrich_summaries(records, verbose=True, limit=40):
    """对「有直链但无摘要」的条目，抓原文页面的 meta 描述补摘要（抓不到就留空）。"""
    from concurrent.futures import ThreadPoolExecutor

    cand = [r for r in records if not r["summary"] and r["url"].startswith("http")
            and "news.google.com" not in r["url"]][:limit]

    def fill(rec):
        try:
            page = fetch(rec["url"], timeout=8, retries=0)
        except Exception:  # noqa: BLE001
            return 0
        desc = extract_meta_desc(page)
        if not desc:
            return 0
        rec["summary"] = shorten(desc, 240 if rec["lang"] == "zh" else 460)
        return 1

    filled = 0
    if cand:
        # 串行抓 40 个页面最坏要 8 分钟，CI 里容易被拖到超时；并发抓取并压短超时
        with ThreadPoolExecutor(max_workers=8) as pool:
            filled = sum(pool.map(fill, cand))
    if verbose:
        print(f"      补摘要：{filled}/{len(cand)} 条", flush=True)
    return filled


def translate_records(records, verbose=True, budget=180):
    cache = load_cache()
    total = [r for r in records if r["lang"] == "en"]
    done, fails = 0, 0
    started = time.time()
    for rec in total:
        if time.time() - started > budget:
            print(f"      翻译超过 {budget}s 预算，剩余 {len(total) - done} 条保留英文原文", flush=True)
            break
        zh_title = translate(rec["title"], cache)
        zh_sum = translate(rec["summary"], cache) if rec["summary"] else ""
        if zh_title:
            rec["title_original"] = rec["title"]
            rec["title"] = zh_title
        if zh_sum:
            rec["summary_original"] = rec["summary"]
            rec["summary"] = shorten(zh_sum, 240)
        if not zh_title:
            fails += 1
        else:
            fails = 0
        if fails >= 5:
            print("      翻译接口连续失败，停止翻译；其余条目保留英文原文。", flush=True)
            break
        done += 1
        if verbose and done % 10 == 0:
            print(f"  ... translated {done}/{len(total)}", flush=True)
        time.sleep(0.05)
    save_cache(cache)
    return len([r for r in records if r["title_original"]])


def load_config():
    """读取 config.json；缺失或损坏时回落到默认值，不让进程因此退出。"""
    cfg = {"interval_minutes": 60, "retries": 1, "max": 400,
           "per_source": 16, "translate": True,
           "llm": {"enabled": False, "provider": "deepseek",
                   "model": "deepseek-chat",
                   "base_url": "https://api.deepseek.com",
                   "api_key_env": "DEEPSEEK_API_KEY",
                   "max_tokens": 4096, "temperature": 0.3, "timeout": 60}}
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            cfg.update({k: v for k, v in data.items() if k in cfg})
            if isinstance(data.get("llm"), dict):
                cfg["llm"].update({k: v for k, v in data["llm"].items()
                                   if k in cfg["llm"]})
        except Exception as e:  # noqa: BLE001
            print(f"[WARN] config.json 读取失败，使用默认配置：{e}", flush=True)
    return cfg


def load_today_report(date):
    """读取当日已归档的日报（用于常规轮次沿用 9:00 的 DeepSeek 版）。"""
    path = os.path.join(ARCHIVE_DIR, f"{date}.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        rep = data.get("report") or {}
        return rep if rep.get("date") == date else None
    except Exception:  # noqa: BLE001
        return None


def load_archive_index():
    """读取归档索引（按日期升序）。不存在时返回空列表。"""
    path = os.path.join(ARCHIVE_DIR, "index.json")
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


def save_archive(payload, force=True):
    """把当日完整日报快照写入 archive/<日期>.json，并更新索引。

    - force=True（每日 9:00 日报任务）：始终覆盖当日快照，写入 DeepSeek 或降级后的规则版；
    - force=False（每 30 分钟常规抓取）：只在当日尚无 DeepSeek 版时更新规则版，
      避免把当天已生成的 DeepSeek 日报覆盖掉。历史其他日期永不改写。
    """
    os.makedirs(ARCHIVE_DIR, exist_ok=True)
    rep = payload.get("report") or {}
    date = rep.get("date") or payload.get("generated_at", "")[:10]
    if not date:
        return []
    index = load_archive_index()
    existing = [e for e in index if e.get("date") == date]
    if existing and not force and existing[0].get("mode") == "deepseek":
        return index

    path = os.path.join(ARCHIVE_DIR, f"{date}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    entry = {
        "date": date,
        "issue_no": rep.get("issue_no"),
        "date_label": rep.get("date_label") or date,
        "mainline": rep.get("mainline") or "",
        "mode": rep.get("mode") or "rule",
        "generated_label": payload.get("generated_label") or "",
        "counts": {
            "domestic": len(payload.get("boards", {}).get("domestic", {}).get("items", [])),
            "overseas": len(payload.get("boards", {}).get("overseas", {}).get("items", [])),
            "bigtech": len(payload.get("boards", {}).get("bigtech", {}).get("items", [])),
        },
    }
    index = [e for e in index if e.get("date") != date]
    index.append(entry)
    index.sort(key=lambda e: e.get("date") or "")
    with open(os.path.join(ARCHIVE_DIR, "index.json"), "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=1)
    return index


def write_data_files(payload, archive_index=None):
    """写 data.json / data.js；data.js 同时内嵌归档索引，供 file:// 双击时使用。"""
    with open(DATA_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    if archive_index is None:
        archive_index = load_archive_index()
    with open(DATA_JS, "w", encoding="utf-8") as f:
        f.write("window.ROBOT_NEWS_DATA = ")
        json.dump(payload, f, ensure_ascii=False)
        f.write(";\nwindow.ROBOT_NEWS_ARCHIVE = ")
        json.dump(archive_index, f, ensure_ascii=False)
        f.write(";\n")


def log_line(msg):
    """同时打印到控制台并追加到 daemon.log，便于回看每轮结果。"""
    line = f"[{datetime.now(CST).strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass


def pick_board_records(records, key, max_items, per_source):
    """板块选入：直连源优先，Bing/Google 等检索源最多占板块约一半。"""
    pool = [r for r in records if r.get("board") == key]
    direct = [r for r in pool if r.get("source_kind", "direct") == "direct"]
    search = [r for r in pool if r.get("source_kind", "direct") != "direct"]

    def take(cands, quota):
        out, cnt = [], {}
        for rec in cands:
            if len(out) >= quota:
                break
            sid = rec.get("source_id") or ""
            # Google 检索源多为「标题+跳转链接」，无摘要，限额小一些；自有 RSS 可多留
            cap = 6 if sid.startswith("gnews") else (16 if sid.startswith("bing") else 20)
            cap = min(cap, per_source)
            if cnt.get(sid, 0) >= cap:
                continue
            out.append(rec)
            cnt[sid] = cnt.get(sid, 0) + 1
        return out

    picked = take(direct, max_items)
    # 检索通道配额：不超过板块一半，保证直连优先，同时避免板块条数骤降
    search_cap = min(max_items - len(picked), max(10, round(max_items * 0.5)))

    def take_balanced(cands, quota):
        """按来源轮转取条目：先保证每家媒体至少一条，避免单一站点占满板块。"""
        if quota <= 0:
            return []
        buckets = {}
        for rec in cands:                       # cands 已按发布时间倒序
            sid = rec.get("source_id") or ""
            cap = min(6, per_source)
            if len(buckets.get(sid, [])) >= cap:
                continue
            buckets.setdefault(sid, []).append(rec)
        out, queues = [], [q for q in buckets.values() if q]
        while len(out) < quota and queues:
            moved = False
            for q in queues:
                if len(out) >= quota:
                    break
                if q:
                    out.append(q.pop(0))
                    moved = True
            # 池子里的条目全部取完仍不够配额就收尾；否则空队列会让 while 永远转下去
            if not moved:
                break
        return out

    # 定向检索（原站可追溯）优先于泛检索补位
    site_pool = [r for r in search if r.get("source_kind") == "bing_site"]
    other_pool = [r for r in search if r.get("source_kind") != "bing_site"]
    site_picked = take_balanced(site_pool, search_cap)
    picked += site_picked
    picked += take_balanced(other_pool, max(0, search_cap - len(site_picked)))
    picked.sort(key=lambda r: r.get("published") or "", reverse=True)
    # 板块容量诊断：候选多少、入选多少、上限是否真的卡住，写进日志便于核对
    print(f"      板块 {key}：候选 {len(pool)}（直连 {len(direct)} / 检索 {len(search)}）"
          f" → 入选 {len(picked)}（上限 {max_items}"
          f"{'，已触顶' if len(picked) >= max_items else '，未触顶'}）", flush=True)
    return picked


_GENERIC_LATIN = {
    "robot", "robots", "robotic", "robotics", "humanoid", "humanoids",
    "the", "and", "with", "for", "from", "that", "this", "into", "will",
    "has", "have", "its", "artificial", "intelligence", "news",
    "physical", "embodied", "foundation", "model", "models", "data",
}


def latin_tokens(text):
    """提取标题里的英文专名（产品名/公司名），用于判断是否为同一事件。"""
    return {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]{3,}", text or "")
            if w.lower() not in _GENERIC_LATIN}


def display_event_clusters(items):
    """展示用的事件聚类：比信息核对更宽松，但要求同一主体，避免把不同事件硬拼。

    - 标题高度相似（≥0.34）直接合并；
    - 相似度 ≥0.22 且命中同一家大厂/头部公司时合并；
    - 同一主体且标题共享英文专名（如 Atlas / GlobalFoundries / Spot）时合并。
    """
    groups = []
    for rec in sorted(items, key=lambda r: r.get("published") or "", reverse=True):
        key_text = (rec.get("title") or "") + " " + (rec.get("title_original") or "")
        cos = set(rec.get("companies") or [])
        lt = latin_tokens(key_text)
        best, best_sim = None, 0.0
        for g in groups:
            # 只与组内代表条目比较，避免中间条目把不相关的事件“桥接”进来
            sim = title_sim(key_text, g["rep_key"])
            common_ent = cos & g["rep_cos"]
            same_entity = bool(common_ent)
            # 共享的英文专名不能只是公司名本身，否则同一家公司的不同新闻会被硬拼
            company_tokens = set()
            for ent in common_ent:
                company_tokens |= latin_tokens(ent)
            distinct_shared = bool((lt & g["rep_lt"]) - company_tokens)
            if sim >= 0.34 or (same_entity and distinct_shared and sim >= 0.22):
                if sim > best_sim:
                    best, best_sim = g, sim
        if best is not None:
            best["items"].append(rec)
        else:
            groups.append({"rep_key": key_text, "items": [rec],
                           "rep_cos": cos, "rep_lt": lt})
    return groups


def merge_board_events(items):
    """把同一板块内同一事件的零碎报道合并成一条完整事件，多个原文链接挂在同一条下。"""
    out = []
    for g in display_event_clusters(items):
        group = g["items"]
        if not group:
            continue
        if len(group) == 1:
            out.append(group[0])
            continue
        rep = pick_rep(group)
        merged = dict(rep)
        zh_sum = [r for r in group if CJK_CHAR.search(r.get("summary") or "")]
        best = max(zh_sum or group, key=lambda r: len(r.get("summary") or ""))
        if best.get("summary"):
            merged["summary"] = best["summary"]
        merged["links"] = build_links(group, limit=6)
        merged["related"] = len(group)
        # 合并后按事件内覆盖最全的来源清单标记核对状态
        tmp = [dict(r) for r in group]
        attach_verification(tmp)
        merged["verify"] = max((r.get("verify") or {} for r in tmp),
                               key=lambda v: v.get("count") or 1)
        # 合并后按最早发布时间展示，避免旧事件被误标成今天
        merged["published"] = min((r.get("published") or "" for r in group),
                                  default=rep.get("published") or "")
        merged["priority"] = priority_info(merged)
        out.append(merged)
    # 列表排序：严格按发布时间从新到旧；无时间的沉到末尾（不丢条目）；
    # 同时间戳用「标题|链接」定序，保证每次抓取顺序稳定不抖动。
    out.sort(key=lambda r: (r.get("title") or "") + "|" + (r.get("url") or ""))
    out.sort(key=lambda r: r.get("published") or "", reverse=True)
    out.sort(key=lambda r: 0 if (r.get("published") or "") else 1)
    return out


def run_round(args, cfg, daily=False):
    """跑一轮抓取 + 翻译 + 写数据文件，返回 data payload。

    daily=True：每日 9:00 的正式日报任务，允许调用 DeepSeek 并强制归档当日一期；
    daily=False：每 30 分钟的常规抓取，只更新列表与规则式日报，不调用大模型。
    """
    # 板块条数上限以 config.json 的 max 为准；--max 仅保留兼容，只能抬高、不再压低
    max_items = max(int(cfg.get("max", 400)), int(args.max or 0))
    per_source = args.per_source or int(cfg.get("per_source", 16))
    do_translate = (not args.no_translate) and bool(cfg.get("translate", True))
    reset_timing()

    print(f"[1/4] 抓取 {len(SOURCES)} 个公开来源 + 公众号白名单 ...", flush=True)
    records, report, now, stats, wechat_meta, article_meta = collect()
    print(f"[t {time.time() - _ROUND_T0:6.1f}s] collect 阶段合计（含收尾）", flush=True)
    print(f"      原始命中 {len(records)} 条；大厂通道进入判定 {stats['bt_raw']} 条，"
          f"判定非机器人剔除 {stats['bt_dropped']} 条，"
          f"相关性闸门再剔除 {stats['rel_dropped']} 条，"
          f"机器人相关但不属大厂分流 {stats['bt_demoted']} 条", flush=True)

    print(f"      开始加工 {len(records)} 条（公司识别 / 优先级 / 板块筛选）...", flush=True)
    for i, rec in enumerate(records, 1):
        # 个别源会把整页 HTML 塞进标题/摘要，正则扫描会被拖着走；超长文本先截断再判定
        if len(rec.get("title") or "") > 300:
            rec["title"] = rec["title"][:300]
        if len(rec.get("summary") or "") > 800:
            rec["summary"] = rec["summary"][:800]
        rec["companies"] = assign_companies(rec)
        rec["priority"] = priority_info(rec)
        rec["id"] = hashlib.md5((rec["url"] + rec["title"]).encode("utf-8")).hexdigest()[:12]
        if i % 200 == 0:
            print(f"      加工进度 {i}/{len(records)}（{time.time() - _ROUND_T0:.0f}s）", flush=True)

    records.sort(key=lambda r: r["published"], reverse=True)
    boards = {}
    for key in ["domestic", "overseas", "bigtech"]:
        boards[key] = pick_board_records(records, key, max_items, per_source)
    tick(f"公司/优先级/板块筛选（候选 {len(records)} 条）")

    for rec in records:
        rec.pop("source_id", None)
        rec.pop("source_kind", None)

    selected = [r for k in ["domestic", "overseas", "bigtech"] for r in boards[k]]
    print(f"      加工完成：候选 {len(records)} 条 → 板块入选 {len(selected)} 条", flush=True)
    if do_translate:
        print(f"[2/4] 补全缺失摘要 + 翻译英文条目（{len([r for r in selected if r['lang'] == 'en'])} 条英文待翻译）...", flush=True)
        enrich_summaries(selected)
        tick("补全缺失摘要")
        translated = translate_records(selected)
        tick("翻译英文条目")
        print(f"      已翻译 {translated} 条", flush=True)
    else:
        print("[2/4] 跳过翻译（--no-translate）", flush=True)

    # 翻译后再去一次重：同一站点同标题（如 Unite.AI 中英文版同稿）只保留一条
    for key in ["domestic", "overseas", "bigtech"]:
        kept, seen_key = [], set()
        for rec in boards[key]:
            dup_key = (norm_title(rec["title"])[:40], site_of(rec["url"]))
            if dup_key[0] and dup_key in seen_key:
                continue
            seen_key.add(dup_key)
            kept.append(rec)
        boards[key] = kept
    selected = [r for k in ["domestic", "overseas", "bigtech"] for r in boards[k]]

    attach_verification(selected)
    cross = len([r for r in selected if r["verify"]["level"] == "cross"])
    print(f"      信息核对：已交叉印证 {cross} 条，单一来源 {len(selected) - cross} 条", flush=True)
    tick("翻译后去重 + 信息核对")

    # 同一板块内同一事件的零碎报道合并为一条，多个原文链接挂在同一条下
    raw_total = len(selected)
    for key in ["domestic", "overseas", "bigtech"]:
        boards[key] = merge_board_events(boards[key])
    merged_total = sum(len(boards[k]) for k in ["domestic", "overseas", "bigtech"])
    print(f"      同事件合并：列表 {raw_total} 条 → {merged_total} 条")
    tick("同事件合并")

    # 期号：同一日期重跑沿用原期号，新日期顺延
    archive_index = load_archive_index()
    today = now.strftime("%Y-%m-%d")
    same_day = [e for e in archive_index if e.get("date") == today]
    issue_no = (same_day[0].get("issue_no") or len(archive_index) + 1) if same_day \
        else len(archive_index) + 1

    # 常规抓取不调用大模型：复制一份配置并关闭 llm，节约调用成本
    report_cfg = cfg
    if not daily:
        report_cfg = dict(cfg)
        report_cfg["llm"] = dict(cfg.get("llm") or {}, enabled=False)

    daily_report = build_report(selected, now, report_cfg,
                                counts={k: len(boards[k])
                                        for k in ["domestic", "overseas", "bigtech"]},
                                issue_no=issue_no)
    # 常规轮次不覆盖当日 9:00 的 DeepSeek 日报：列表更新，日报正文沿用当天正式一期
    if not daily:
        prev = load_today_report(today)
        if prev and prev.get("mode") == "deepseek":
            daily_report = prev
            print("      日报：沿用今日已生成的 DeepSeek 版（常规轮次只更新列表）")
    mode_txt = "DeepSeek 生成" if daily_report["mode"] == "deepseek" else "规则式（常规轮次或无 key 降级）"
    print(f"      日报：第 {issue_no} 期，重点 {len(daily_report['top_news'])} 条、"
          f"信号 {len(daily_report['signals'])} 条、"
          f"关键变化 {len(daily_report.get('key_changes') or [])} 条、"
          f"上市公司 {len(daily_report.get('listed_companies') or [])} 家（{mode_txt}）")
    tick("日报生成（规则式/沿用）")

    # 保留已有段子（脚本绝不改写段子内容，也不写入任何示例占位内容）
    existing_jokes = []
    if os.path.exists(DATA_JSON):
        try:
            with open(DATA_JSON, "r", encoding="utf-8") as f:
                old = json.load(f)
            old_jokes = old.get("boards", {}).get("jokes", {}).get("items", [])
            if isinstance(old_jokes, list):
                existing_jokes = [j for j in old_jokes
                                  if isinstance(j, dict) and not j.get("is_placeholder")]
        except Exception:  # noqa: BLE001
            existing_jokes = []
    boards["jokes"] = existing_jokes

    def board_meta(key):
        alive = [r for r in report if r["board"] == key]
        return {
            "ok_sources": len([r for r in alive if r["status"] == "ok"]),
            "failed_sources": len([r for r in alive if r["status"] == "fail"]),
        }

    payload = {
        "generated_at": now.isoformat(),
        "generated_label": now.strftime("%Y-%m-%d %H:%M"),
        "boards": {
            "domestic": {"key": "domestic", "name": "国内新闻",
                         "desc": "中国人形机器人、产业链与国产机器人公司的公开新闻",
                         "items": boards["domestic"], **board_meta("domestic")},
            "overseas": {"key": "overseas", "name": "海外新闻",
                         "desc": "海外机器人公司、产业动态与人形机器人进展",
                         "items": boards["overseas"], **board_meta("overseas")},
            "bigtech": {"key": "bigtech", "name": "大厂重点",
                        "desc": "机器人大厂动态：OpenAI、特斯拉、英伟达、DeepMind、Meta，以及宇树、优必选、智元、Figure、Boston Dynamics 等",
                        "items": boards["bigtech"], **board_meta("bigtech")},
            "jokes": {"key": "jokes", "name": "近期段子",
                      "desc": "机器人相关段子与梗，由用户手动提供；暂无内容时显示空态",
                      "items": boards["jokes"], "ok_sources": 0, "failed_sources": 0},
        },
        "source_report": report,
        "wechat": wechat_meta,
        "wechat_articles": article_meta,
        "report": daily_report,
        "meta": {
            "total_items": sum(len(boards[k]) for k in ["domestic", "overseas", "bigtech"]),
            "translated": 0 if not do_translate else len([r for r in selected if r["title_original"]]),
            "bigtech_filter": stats,
            "verify": {"cross": cross, "single": len(selected) - cross},
            "note": "数据来自公开 RSS、按站点限定的定向检索与公众号白名单；每条含来源与原文链接。"
                    "日报统计窗口为近 3 天，当日条目置顶。抓取失败的源见 source_report。",
            "timing": dict(TIMING),
        },
    }

    archive_index = save_archive(payload, force=daily)
    write_data_files(payload, archive_index)
    tick("写入 data.json / data.js / archive")

    print("[3/4] 写入 data.json / data.js / archive 完成", flush=True)
    print(f"      本轮总耗时 {time.time() - _ROUND_T0:.0f}s；分段耗时："
          + "，".join(f"{k} {v:.0f}s" for k, v in TIMING.items()), flush=True)
    print("[4/4] 汇总：", flush=True)
    for k in ["domestic", "overseas", "bigtech", "jokes"]:
        n = len(payload["boards"][k]["items"])
        print(f"      {payload['boards'][k]['name']}: {n} 条")
    print(f"      归档：共 {len(archive_index)} 期，当日快照 archive/{daily_report['date']}.json")
    failed = [r for r in report if r["status"] == "fail"]
    print(f"      抓取通道：{len(report)} 个，成功 {len(report) - len(failed)} 个，失败 {len(failed)} 个")
    if failed:
        print("      失败来源：" + ", ".join(f"{r['name']}({r['id']})" for r in failed))
    return payload


def daemon_loop(args, cfg):
    """常驻定时抓取：按 interval_minutes 循环，单轮失败重试，失败不退出。"""
    log_line(f"定时抓取启动：间隔 {max(1, int(cfg.get('interval_minutes', 60)))} 分钟，"
             f"单轮最多重试 {max(0, int(cfg.get('retries', 1)))} 次，日志写入 {LOG_FILE}")
    while True:
        interval = max(1, int(cfg.get("interval_minutes", 60)))
        retries = max(0, int(cfg.get("retries", 1)))
        started = time.time()
        payload = None
        for attempt in range(retries + 1):
            try:
                payload = run_round(args, cfg, daily=getattr(args, "daily", False))
                break
            except Exception as e:  # noqa: BLE001
                log_line(f"本轮抓取失败（第 {attempt + 1} 次尝试）：{type(e).__name__}: {e}")
                if attempt < retries:
                    time.sleep(min(30, 5 * (attempt + 1)))
        if payload is None:
            log_line("本轮放弃，保留上一份 data.json；等待下一轮")
        else:
            b = payload["boards"]
            counts = "、".join(
                f"{b[k]['name']} {len(b[k]['items'])} 条" for k in ["domestic", "overseas", "bigtech"])
            failed = [r for r in payload["source_report"] if r["status"] != "ok"]
            fail_txt = ("、".join(f"{r['name']}({r['id']})" for r in failed) if failed else "无")
            log_line(f"本轮完成：{counts}；失败通道 {fail_txt}；耗时 {time.time() - started:.0f}s")
        wait_sec = max(3, interval * 60 - (time.time() - started))
        log_line(f"下一轮在 {wait_sec / 60:.1f} 分钟后")
        time.sleep(wait_sec)
        # 每轮重新读配置，改 config.json 里的间隔后无需重启进程
        new_cfg = load_config()
        if cfg.get("_interval_fixed"):
            new_cfg["interval_minutes"] = cfg["interval_minutes"]
            new_cfg["_interval_fixed"] = True
        cfg = new_cfg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=None, help="每个板块最多保留条数（默认读 config.json）")
    ap.add_argument("--per-source", type=int, default=None,
                    help="同一抓取源在每个板块的条数上限（默认读 config.json）")
    ap.add_argument("--no-translate", action="store_true", help="不翻译英文条目")
    ap.add_argument("--sync-only", action="store_true",
                    help="不联网抓取，仅把现有 data.json 同步生成 data.js（手动改完段子后用）")
    ap.add_argument("--daemon", action="store_true", help="常驻定时抓取模式")
    ap.add_argument("--daily", action="store_true",
                    help="每日正式日报：允许调用 DeepSeek 并强制归档当日一期（9:00 任务用）")
    ap.add_argument("--interval", type=int, default=None, help="定时抓取间隔（分钟，覆盖 config.json）")
    args = ap.parse_args()

    if args.sync_only:
        with open(DATA_JSON, "r", encoding="utf-8") as f:
            payload = json.load(f)
        write_data_files(payload)
        n = len(payload.get("boards", {}).get("jokes", {}).get("items", []))
        print(f"已从 data.json 生成 data.js（段子 {n} 条）。刷新页面即可看到改动。")
        return

    cfg = load_config()
    # 卡住时每 2 分钟往日志打一次调用栈，便于定位到底停在哪一行
    faulthandler.enable()
    faulthandler.dump_traceback_later(120, repeat=True)
    if args.interval:
        cfg["interval_minutes"] = args.interval
        cfg["_interval_fixed"] = True
    if args.daemon:
        daemon_loop(args, cfg)
    else:
        run_round(args, cfg, daily=args.daily)
        # 个别源的 socket 会「慢速吐字节」拖住线程池收尾，解释器退出时还会等它们；
        # 数据文件此时已落盘，直接退出，避免整个 CI 任务被拖到超时。
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(0)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n已停止。", flush=True)
        sys.exit(130)
