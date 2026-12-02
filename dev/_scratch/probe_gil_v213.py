# -*- coding: utf-8 -*-
"""对照实验：后台线程做 `decode_cover`（网络盘）时，主线程创建控件的成本是否被拖慢。

假设：PySide6 在 `QImageReader.read()` 期间没有释放 GIL（或只在很短的片段释放），
于是 6 个 worker 并行读盘时主线程被"挤"住 —— 卡片建设从 1.4ms 涨到 55ms。

两组：
  A. 没有任何后台任务 → 量 N 次建卡平均耗时；
  B. 6 个线程各跑 20 次 decode_cover → 同一段建卡代码再量一次。
"""
import os
import sys
import threading
import time

os.environ["LMC_NO_SYSMON"] = "1"
os.environ["LMC_NO_SPLASH"] = "1"

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
os.chdir(SRC)

from PySide6.QtWidgets import QApplication, QLabel, QFrame
from PySide6.QtGui import QFontDatabase

app = QApplication([])
for _f in (r"C:/Windows/Fonts/msyh.ttc", r"C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db
import ui_hero as uh

db.init_db()
rows = db.search_media(limit=200, offset=0, sort="sort_title", asc=True, top_only=True)
paths = [(r.get("poster") or r.get("thumb")) for r in rows]
paths = [p for p in paths if p]
print("海报样本", len(paths))


def make_card():
    """模拟 PosterCard 的控件建设部分（不含图片）。"""
    w = QFrame()
    lab = QLabel()
    lab.setPixmap(uh.placeholder_pixmap(172, 240, text="测"))
    lab.setFixedSize(172, 240)
    t = QLabel("一二三四五六七八九十")
    t.setWordWrap(True)
    return w


def bench(tag, n=30):
    make_card()
    t0 = time.monotonic()
    for _ in range(n):
        make_card()
    per = (time.monotonic() - t0) * 1000.0 / n
    print("%-10s 单次 %.2fms" % (tag, per))
    return per


a = bench("A 空载")


def worker(ps):
    for p in ps:
        uh.decode_cover(p, 172, 240)


chunks = [paths[i::6] for i in range(6)]
ths = [threading.Thread(target=worker, args=(c,), daemon=True) for c in chunks]
for t in ths:
    t.start()
time.sleep(0.02)
b = bench("B 有后台IO")
for t in ths:
    t.join()
print("比值 B/A = %.2f" % (b / max(a, 0.001)))
