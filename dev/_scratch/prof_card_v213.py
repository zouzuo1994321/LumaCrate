# -*- coding: utf-8 -*-
"""剖析 `PosterCard` 单卡建设成本 —— 海报已改异步，55ms 到底花在哪。"""
import cProfile
import io
import os
import pstats
import sys
import time

os.environ["LMC_NO_SYSMON"] = "1"
os.environ["LMC_NO_SPLASH"] = "1"

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
os.chdir(SRC)

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase

app = QApplication([])
for _f in (r"C:/Windows/Fonts/msyh.ttc", r"C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db
import main_window as mw
import config as cfg

db.init_db()
mw.load_style(app)

# 只读真库
rows = db.search_media(limit=40, offset=0, sort="sort_title", asc=True, top_only=True)
pairs = mw.MainWindow._crewed(None, rows) if hasattr(mw.MainWindow, "_crewed") else None
print("rows", len(rows), "pairs", (len(pairs) if pairs else None))

win = mw.MainWindow(logo_path=None)          # 需要它来提供 _open_media 等回调
win.resize(1600, 1000)
win.show()

# 先热一次（字体/字体度量/QSS 缓存都要预热，否则第一次的 200ms 会污染结论）
make = lambda: win._poster_card(pairs[0])
make()

N = 30
t0 = time.monotonic()
for i in range(N):
    w = win._poster_card(pairs[i % len(pairs)])
    w.deleteLater()
per = (time.monotonic() - t0) * 1000.0 / N
print("单卡平均 %.2fms（%d 张）" % (per, N))

pr = cProfile.Profile()
pr.enable()
for i in range(N):
    w = win._poster_card(pairs[i % len(pairs)])
    w.deleteLater()
pr.disable()
buf = io.StringIO()
st = pstats.Stats(pr, stream=buf).sort_stats("cumulative")
st.print_stats(34)
print(buf.getvalue())
print("=== 按 tottime 排 ===")
buf2 = io.StringIO()
pstats.Stats(pr, stream=buf2).sort_stats("tottime").print_stats(20)
print(buf2.getvalue())
