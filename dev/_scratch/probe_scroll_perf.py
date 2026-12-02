# -*- coding: utf-8 -*-
"""滚动卡顿的定量取证（反馈 30-2）。

1. 从真实库只读取一条 poster 路径，量 `cover_pixmap()` 冷/热耗时；
2. 量 `PosterCard` 在「缓存命中 / 未命中」下的构建耗时；
3. 模拟滚过 2400 张不同海报，对比：
   a) 现方案 `_COVER_CACHE` 超 800 全清；
   b) LRU(800)；
   统计总耗时、解码次数、最长单次阻塞。
"""
import os
import sys
import tempfile
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

OUT = r"C:/Users/zouzu/AppData/Local/Temp/scroll_perf.txt"
REAL_DB = os.path.join(ROOT, "index_data", "media_center.db")
TMP = tempfile.mkdtemp(prefix="lmc_perf_")
os.makedirs(os.path.join(TMP, "index_data", "logs"), exist_ok=True)

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase
import sqlite3

import database as db
import config as cfg
import applog

db.db_path = lambda: os.path.join(TMP, "index_data", "media_center.db")
cfg.config_path = lambda: os.path.join(TMP, "settings.json")
cfg._SETTINGS = None
applog.base_dir = lambda: TMP
db.init_db()

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import main_window as mw

L = []
def say(s=""):
    L.append(str(s))


# ---------- 1. 真实海报路径 ----------
posters = []
try:
    ro = sqlite3.connect("file:%s?mode=ro" % REAL_DB.replace("\\", "/"), uri=True)
    posters = [r[0] for r in ro.execute(
        "SELECT poster FROM media WHERE poster IS NOT NULL AND poster<>'' LIMIT 400")]
    ro.close()
except Exception as e:
    say("读真实库失败：%s" % e)
say("真实库可用海报路径 = %d" % len(posters))
exists = [p for p in posters if os.path.exists(p)]
say("其中文件真实存在 = %d" % len(exists))
if exists:
    say("示例：%s" % exists[0])

W, H = mw.POSTER_W, mw.POSTER_H
say("POSTER_W/H = %d×%d  POSTER_CARD_W = %d" % (W, H, mw.POSTER_CARD_W))

if exists:
    mw._COVER_CACHE.clear()
    t0 = time.perf_counter()
    p = mw.cover_pixmap(exists[0], W, H)
    cold = (time.perf_counter() - t0) * 1000
    say("cover_pixmap 单张（首次，含磁盘+解码+缩放）= %.2fms  null=%s" % (cold, p.isNull()))
    n = min(40, len(exists))
    t0 = time.perf_counter()
    for x in exists[:n]:
        mw.cover_pixmap(x, W, H)
    warm = (time.perf_counter() - t0) * 1000
    say("%d 张连续冷读合计 = %.1fms，均 %.2fms/张" % (n, warm, warm / n))

# ---------- 2. PosterCard 构建耗时 ----------
cfg.get_settings()
say("")
say("== PosterCard 构建耗时 ==")
rows = [dict(id=1, kind="movie", title="测试片 %d" % i, year=2020, rating=8.0,
             poster=(exists[i] if i < len(exists) else None), file_path="")
        for i in range(60)]

for tag, hit in (("缓存命中", True), ("缓存未命中", False)):
    samples = []
    for i in range(30):
        if not hit:
            mw._COVER_CACHE.clear()
        t0 = time.perf_counter()
        mw.PosterCard(rows[i % len(rows)], lambda m: None, "", "", parts_count=0)
        samples.append((time.perf_counter() - t0) * 1000)
    samples.sort()
    say("  %s：均 %.2fms  中位 %.2fms  p90 %.2fms  最大 %.2fms" % (
        tag, sum(samples) / len(samples), samples[len(samples) // 2],
        samples[int(len(samples) * 0.9)], samples[-1]))

# ---------- 3. 滚过 2400 张：全清 vs LRU ----------
say("")
say("== 模拟滚动 2400 张不同海报（8 列 × 40 屏）==")


def walk(cache_mode, total=2400, cols=8):
    """返回 (总耗时, 解码次数, 最长单窗口耗时)。"""
    if cache_mode == "lru":
        from collections import OrderedDict
        cache = OrderedDict()
    else:
        cache = {}
    decodes = [0]
    real_cover = mw.cover_pixmap

    def fake_cover(path, w, h):
        key = (path, w, h)
        if cache_mode == "lru":
            if key in cache:
                cache.move_to_end(key)
                return cache[key]
            decodes[0] += 1
            pm = real_cover(path, w, h)
            cache[key] = pm
            if len(cache) > 800:
                cache.popitem(last=False)
            return pm
        pm = cache.get(key)
        if pm is None:
            decodes[0] += 1
            pm = real_cover(path, w, h)
            if len(cache) >= 800:
                cache.clear()
            cache[key] = pm
        return pm

    mw._cached_cover = fake_cover
    worst = 0.0
    total_ms = 0.0
    per_screen = []
    paths = [exists[i % len(exists)] for i in range(total)] if exists else [None] * total
    for s in range(0, total, cols * 6):          # 每屏 6 行
        t0 = time.perf_counter()
        for k in range(cols * 6):
            idx = s + k
            if idx >= total:
                break
            fake_cover(paths[idx], W, H)
        dt = (time.perf_counter() - t0) * 1000
        per_screen.append(dt)
        total_ms += dt
        worst = max(worst, dt)
    return total_ms, decodes[0], worst, per_screen


if exists:
    for mode, name in (("clear", "现方案（超 800 全清）"), ("lru", "LRU(800)")):
        t, d, w, ps = walk(mode)
        say("  %-22s 总 %.0fms  解码 %d 次  最慢一屏 %.0fms  平均一屏 %.1fms" % (
            name, t, d, w, t / max(1, len(ps))))
        # 找出最慢的几屏所处位置
        worst_idx = sorted(range(len(ps)), key=lambda i: -ps[i])[:5]
        say("      最慢的 5 屏（屏序:耗时）：%s" % ", ".join(
            "%d:%.0fms" % (i, ps[i]) for i in worst_idx))

with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(L) + "\n")
print("written", OUT)
