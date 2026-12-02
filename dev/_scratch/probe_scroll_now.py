# -*- coding: utf-8 -*-
"""改后实测：同一场景（3000 条 / 真实海报 400 张 / 滚 160 格）的渲染阻塞分布。

与 probe_scroll_ab.py 的基线同口径：
  改前 A：160 次渲染，中位 0.04ms，p90 116.5ms，最大 161.5ms，累计阻塞 3765.7ms
"""
import os
import sys
import tempfile
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
OUT = r"C:/Users/zouzu/AppData/Local/Temp/scroll_now.txt"
REAL_DB = os.path.join(ROOT, "index_data", "media_center.db")
TMP = tempfile.mkdtemp(prefix="lmc_now_")
os.makedirs(os.path.join(TMP, "index_data", "logs"), exist_ok=True)

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase, QWheelEvent
from PySide6.QtCore import Qt, QPoint, QPointF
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

ro = sqlite3.connect("file:%s?mode=ro" % REAL_DB.replace("\\", "/"), uri=True)
paths = [r[0] for r in ro.execute(
    "SELECT poster FROM media WHERE poster IS NOT NULL AND poster<>'' LIMIT 400")]
ro.close()
paths = [p for p in paths if os.path.exists(p)]

N = 3000
conn = db.get_conn()
conn.executemany(
    "INSERT INTO media (kind,title,sort_title,file_path,library,year,poster) VALUES (?,?,?,?,?,?,?)",
    [("movie", "测试片%05d" % i, "测试片%05d" % i, "C:/x/%05d.mp4" % i, "全部",
      2000 + i % 20, paths[i % len(paths)]) for i in range(N)])
conn.commit()

L = []
def say(s=""):
    L.append(str(s))


REC = []
STAT = {"fetch": 0.0, "make": 0, "make_ms": 0.0, "n": 0}
_orig = mw.LazyGrid._render
_orig_fetch = mw.LazyGrid._safe_fetch


def _fetch(self, off, lim):
    t0 = time.perf_counter()
    r = _orig_fetch(self, off, lim)
    STAT["fetch"] += (time.perf_counter() - t0) * 1000.0
    return r


def _rec(self):
    f0 = STAT["fetch"]
    m0 = STAT["make_ms"]
    n0 = STAT["make"]
    t0 = time.perf_counter()
    _orig(self)
    dt = (time.perf_counter() - t0) * 1000.0
    REC.append((dt, len(self._cards),
                STAT["fetch"] - f0, STAT["make_ms"] - m0, STAT["make"] - n0))


mw.LazyGrid._safe_fetch = _fetch
mw.LazyGrid._render = _rec

win = mw.MainWindow()
win.resize(1920, 1080)
win.show()
for _ in range(15):
    app.processEvents()
    time.sleep(0.02)

win.go(lambda: win._wall_page("全部"))
for _ in range(40):
    app.processEvents()
    time.sleep(0.01)

page = win.stack.currentWidget()
sb = page.verticalScrollBar()
vp = page.viewport()
grid = page.findChild(mw.LazyGrid)
_mk = grid._make


def _mk2(item):
    t0 = time.perf_counter()
    w = _mk(item)
    STAT["make_ms"] += (time.perf_counter() - t0) * 1000.0
    STAT["make"] += 1
    return w


grid._make = _mk2
say("cols=%d row_h=%d overscan=%d budget=%d 缓存=%d/%d" % (
    grid._cols_now, grid._row_h, grid._overscan, grid._BUILD_BUDGET,
    len(mw._COVER_CACHE), mw._COVER_CACHE_MAX))

REC.clear()
center = QPointF(vp.width() / 2.0, vp.height() / 2.0)
t_all = time.perf_counter()
for i in range(160):
    QApplication.sendEvent(grid, QWheelEvent(
        center, center, QPoint(0, 0), QPoint(0, -120),
        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
    app.processEvents()
wall = (time.perf_counter() - t_all) * 1000.0

ts = sorted(t for t, _, _, _, _ in REC)
work = [t for t in ts if t > 1.0]
say("")
say("渲染次数 %d（其中真正干活的 %d）" % (len(ts), len(work)))
if ts:
    say("中位 %.2fms  p90 %.2fms  最大 %.2fms  累计阻塞 %.1fms" % (
        ts[len(ts) // 2], ts[int(len(ts) * 0.9)], ts[-1], sum(ts)))
    say("单次 >50ms 的次数 = %d（改前基线：多次，最大 161.5ms）" % len([t for t in ts if t > 50]))
tot_f = sum(x[2] for x in REC)
tot_m = sum(x[3] for x in REC)
say("耗时拆分：查库合计 %.1fms  建卡合计 %.1fms（%d 张，均 %.2fms/张）  其余 %.1fms" % (
    tot_f, tot_m, STAT["make"], tot_m / max(1, STAT["make"]), sum(ts) - tot_f - tot_m))
say("滚动总时长 %.1fms（改前基线 6739.2ms），最终 value=%d" % (wall, sb.value()))
say("最终窗口=%s 卡片=%d 缓存=%d" % (grid._window, len(grid._cards), len(mw._COVER_CACHE)))

with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(L) + "\n")
print("written", OUT)
