# -*- coding: utf-8 -*-
"""cProfile 剖 _render：一轮建 45 张卡，钱到底花在哪个函数。"""
import cProfile
import io
import os
import pstats
import shutil
import sys
import tempfile
import time

ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
LOG = r"C:/Users/zouzu/AppData/Local/Temp/lmc_render_prof.log"
_f = open(LOG, "w", encoding="utf-8", buffering=1)
sys.stdout = sys.stderr = _f
sys.path.insert(0, os.path.join(ROOT, "src"))

TMP = tempfile.mkdtemp(prefix="lmc_prof_")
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


EMPTY = mw.LazyGrid(lambda o, l: [], lambda it: None, 0)   # 预热 QSS polish

win = mw.MainWindow()
win.resize(1920, 1080)
win.show()
pump(300)
win.go(lambda: win._wall_page("PROF"))
pump(900)
pg = win.stack.currentWidget()
g = pg.findChild(mw.LazyGrid)
sb = g._scrollbar
rh = max(1, g._row_h)
step = max(1, int(g._viewport.height() // rh)) * rh

# 先滚一遍预热（QSS / 字体 / 缓存都热了），再剖面
for i in range(10):
    sb.setValue(int((i + 2) * step))
    pump(320)

pr = cProfile.Profile()
pr.enable()
sb.setValue(int(40 * step))
pump(600)
pr.disable()

st = pstats.Stats(pr, stream=_f)
st.sort_stats("cumulative")
_f.write("\n===== cumulative top 40 =====\n")
st.print_stats(40)
st.sort_stats("tottime")
_f.write("\n===== tottime top 40 =====\n")
st.print_stats(40)
print("\nPROF_DONE")
