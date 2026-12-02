# -*- coding: utf-8 -*-
"""A/B：`_render` 里逐张 `w.show()` 的首绘开销，能否用「批量关掉 updates 再统一打开」合并。

只量 LazyGrid._last_ms（它内部自己计的整轮耗时），同一批滚动位置各跑 N 轮取中位/p90。
"""
import os
import shutil
import sys
import tempfile
import time
import statistics

ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
LOG = r"C:/Users/zouzu/AppData/Local/Temp/lmc_render_ab.log"
_f = open(LOG, "w", encoding="utf-8", buffering=1)
sys.stdout = sys.stderr = _f
sys.path.insert(0, os.path.join(ROOT, "src"))

TMP = tempfile.mkdtemp(prefix="lmc_ab_")
COPY_DB = os.path.join(TMP, "media_center.db")
shutil.copy2(os.path.join(ROOT, "index_data", "media_center.db"), COPY_DB)
COPY_CFG = os.path.join(TMP, "settings.json")
RCFG = os.path.join(ROOT, "index_data", "settings.json")
if os.path.exists(RCFG):
    shutil.copy2(RCFG, COPY_CFG)
os.environ["LMC_CONFIG"] = COPY_CFG
os.environ["LMC_NO_SYSMON"] = "1"

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase
from PySide6.QtCore import Qt

app = QApplication(sys.argv)
for _p in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_p):
        QFontDatabase.addApplicationFont(_p)

import database as db
import config as cfg

db.db_path = lambda: COPY_DB
cfg.config_path = lambda: COPY_CFG
cfg._SETTINGS = None
try:
    import backdrop
    backdrop.auto_apply = lambda w, *a, **k: None
except Exception:
    pass

import main_window as mw

mw.load_style(app)


def pump(ms):
    end = time.perf_counter() + ms / 1000.0
    while time.perf_counter() < end:
        app.processEvents()
        time.sleep(0.002)
    app.processEvents()


win = mw.MainWindow()
win.resize(1920, 1080)
win.show()
pump(300)
win.go(lambda: win._wall_page("AB"))
pump(900)
pg = win.stack.currentWidget()
g = pg.findChild(mw.LazyGrid)
sb = g._scrollbar
rh = max(1, g._row_h)
vh = g._viewport.height()
span = max(1, int(vh // rh))
step = span * rh


def run(tag, n=14):
    """在同一批位置上滚，收集每轮 _render 自报耗时。"""
    times = []
    sb.setValue(0)
    pump(700)
    for i in range(n):
        tv = int((i * 5 + 3) * step)
        sb.setValue(tv)
        # 等节流 16ms 后那次 _render 跑完
        t_end = time.perf_counter() + 0.35
        while time.perf_counter() < t_end:
            app.processEvents()
            time.sleep(0.002)
        times.append(g._last_ms)
    med = statistics.median(times)
    p90 = sorted(times)[int(len(times) * 0.9) - 1]
    print("%-22s  中位 %6.1fms  p90 %6.1fms  最大 %6.1fms"
          % (tag, med, p90, max(times)))
    return med


print("== 影片墙 _render 单轮耗时 ==")
base = run("baseline")

# ---- 变体：批量关 updates ----
_orig = mw.LazyGrid._render
SRC = None


def render_batched(self):
    body = getattr(self, "_body", None)
    if body is not None:
        body.setUpdatesEnabled(False)
    try:
        return _orig(self)
    finally:
        if body is not None:
            try:
                body.setUpdatesEnabled(True)
            except RuntimeError:
                pass


mw.LazyGrid._render = render_batched
g._render = render_batched.__get__(g, mw.LazyGrid)
# 定时器已经连到实例方法 → 重建一个指向新函数
g._scroll_timer.timeout.disconnect()
g._scroll_timer.timeout.connect(g._render)
pump(200)
bat = run("batched(updates off)")

mw.LazyGrid._render = _orig
g._render = _orig.__get__(g, mw.LazyGrid)
g._scroll_timer.timeout.disconnect()
g._scroll_timer.timeout.connect(g._render)
pump(200)
again = run("baseline again")

print()
print("中位：%.1f → %.1f ms（%.0f%%）  again %.1f" % (base, bat, (bat / base - 1) * 100, again))
print("AB_DONE")
