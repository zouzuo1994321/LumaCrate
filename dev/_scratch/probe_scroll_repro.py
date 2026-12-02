# -*- coding: utf-8 -*-
"""复现「滚动过快时页面来回跳」（反馈 30-2）。

思路：用 2 万行同构库起真实 MainWindow，向 LazyGrid 高频灌滚轮事件，
每次 `_render()` 记录 (y, cols, body_h, sbmax, window)，同时记录滚动条
valueChanged 的完整序列。任何「y 减小」「cols/body_h 变化」都是抖动线索。

输出：C:/Users/zouzu/AppData/Local/Temp/scroll_repro.txt
"""
import os
import sys
import tempfile
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

OUT = r"C:/Users/zouzu/AppData/Local/Temp/scroll_repro.txt"
TMP = tempfile.mkdtemp(prefix="lmc_scroll_")
os.makedirs(os.path.join(TMP, "index_data", "logs"), exist_ok=True)

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase, QWheelEvent
from PySide6.QtCore import Qt, QPoint, QPointF

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db
import config as cfg
import applog

db.db_path = lambda: os.path.join(TMP, "index_data", "media_center.db")
cfg.config_path = lambda: os.path.join(TMP, "settings.json")
cfg._SETTINGS = None
applog.base_dir = lambda: TMP
db.init_db()

N = 20000
conn = db.get_conn()
conn.executemany(
    "INSERT INTO media (kind,title,sort_title,file_path,library,year) VALUES (?,?,?,?,?,?)",
    [("movie", "测试片%05d" % i, "测试片%05d" % i, "C:/x/%05d.mp4" % i, "全部", 2000 + i % 20)
     for i in range(N)])
conn.commit()

import main_window as mw

L = []
def say(s=""):
    L.append(str(s))

# ---------- 在造页之前打补丁（__init__ 里 connect 的就是这个属性） ----------
TRACE = []
VALS = []
_orig = mw.LazyGrid._render


def _render_rec(self):
    sb = self._scrollbar
    try:
        y0 = int(sb.value()) if sb is not None else -1
        mx0 = int(sb.maximum()) if sb is not None else -1
    except RuntimeError:
        y0, mx0 = -1, -1
    t0 = time.monotonic()
    _orig(self)
    dt = (time.monotonic() - t0) * 1000.0
    try:
        bh = self._body.height()
        y1 = int(sb.value()) if sb is not None else -1
        mx1 = int(sb.maximum()) if sb is not None else -1
    except RuntimeError:
        bh, y1, mx1 = -1, -1, -1
    TRACE.append(dict(t=t0, y0=y0, y1=y1, mx0=mx0, mx1=mx1, cols=self._cols_now,
                      win=self._window, body=bh, n=len(self._cards), ms=dt))


mw.LazyGrid._render = _render_rec

win = mw.MainWindow()
win.resize(1920, 1080)
win.show()
for _ in range(20):
    app.processEvents()
    time.sleep(0.02)

win.go(lambda: win._wall_page("全部"))
for _ in range(40):
    app.processEvents()
    time.sleep(0.02)

page = win.stack.currentWidget()
sb = page.verticalScrollBar()
vp = page.viewport()
grid = page.findChild(mw.LazyGrid)
say("page=%s sb=%s vp=%dx%d grid=%s" % (type(page).__name__, sb is not None,
                                        vp.width(), vp.height(), grid is not None))
say("initial: value=%d max=%d pageStep=%d singleStep=%d" % (
    sb.value(), sb.maximum(), sb.pageStep(), sb.singleStep()))
say("grid: virtual=%s total=%d row_h=%d cols=%d win=%s" % (
    grid._virtual, grid._total, grid._row_h, grid._cols_now, grid._window))
TRACE.clear()

sb.valueChanged.connect(lambda v: VALS.append((time.monotonic(), int(v))))


def wheel(dy, target=None):
    p = QPointF(vp.width() / 2.0, vp.height() / 2.0)
    ev = QWheelEvent(p, p, QPoint(0, 0), QPoint(0, dy),
                     Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(target if target is not None else grid, ev)


# ---------- 场景 1：正常速度（每 20ms 一格，处理事件） ----------
say("")
say("== 场景 1：20ms/格，50 格 ==")
for i in range(50):
    wheel(-120)
    app.processEvents()
    time.sleep(0.02)
say("after: value=%d max=%d" % (sb.value(), sb.maximum()))
v1 = sb.value()

# ---------- 场景 2：极快（每 tick 连发 10 格、只 2ms 间隔） ----------
say("")
say("== 场景 2：2ms 间隔 × 连发 10 格 × 30 轮 ==")
t2 = time.monotonic()
for r in range(30):
    for i in range(10):
        wheel(-120)
    app.processEvents()
    time.sleep(0.002)
say("elapsed=%.2fs after: value=%d max=%d" % (time.monotonic() - t2, sb.value(), sb.maximum()))

# ---------- 场景 3：真实「甩一把」——一次事件带巨大 pixelDelta ----------
say("")
say("== 场景 3：pixelDelta 大位移 ==")
p = QPointF(vp.width() / 2.0, vp.height() / 2.0)
ev = QWheelEvent(p, p, QPoint(0, -900), QPoint(0, 0),
                 Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
QApplication.sendEvent(grid, ev)
for _ in range(20):
    app.processEvents()
    time.sleep(0.01)
say("after: value=%d max=%d" % (sb.value(), sb.maximum()))

# ---------- 分析 ----------
say("")
say("== 滚动条 value 序列（只在变化时记） ==")
prev = None
back = 0
for t, v in VALS:
    if prev is None or v != prev:
        if prev is not None and v < prev:
            back += 1
            say("  [回退] %.3f  %d -> %d" % (t - VALS[0][0], prev, v))
        prev = v
say("valueChanged 次数=%d，回退次数=%d" % (len(VALS), back))

say("")
say("== _render 轨迹（%d 次） ==" % len(TRACE))
say("  #   t(ms)   y0     y1    mx0      mx1     cols  body        n   win        ms")
for i, r in enumerate(TRACE):
    say("%3d %7.1f %6d %6d %8d %8d %5d %11d %3d %-12s %6.2f" % (
        i, (r["t"] - TRACE[0]["t"]) * 1000.0, r["y0"], r["y1"], r["mx0"], r["mx1"],
        r["cols"], r["body"], r["n"], str(r["win"]), r["ms"]))

say("")
say("== 异常检测 ==")
cols_set = sorted({r["cols"] for r in TRACE})
body_set = sorted({r["body"] for r in TRACE})
mx_set = sorted({r["mx1"] for r in TRACE})
say("cols 取值集合 = %s" % cols_set)
say("body_h 取值集合 = %s" % body_set)
say("sb.maximum 取值集合 = %s" % mx_set)
bad = [r for r in TRACE if r["y1"] != r["y0"]]
say("_render 内部改写了滚动条 value 的次数 = %d" % len(bad))
for r in bad[:10]:
    say("   y %d -> %d" % (r["y0"], r["y1"]))
slow = [r for r in TRACE if r["ms"] > 16]
say("单次 _render 超过 16ms 的次数 = %d（最大 %.1fms）" % (
    len(slow), max([r["ms"] for r in TRACE] or [0])))

with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(L) + "\n")
print("written", OUT)
