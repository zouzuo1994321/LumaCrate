# -*- coding: utf-8 -*-
"""A/B：LazyGrid._KEEP_ROWS = 0 vs 3，看单行滚动要不要重建卡、单轮省多少。

用户手感对应的是「滚轮拨一格」——窗口只挪 1 行。这里就按 1 行步长滚 30 步。
"""
import os
import shutil
import statistics
import sys
import tempfile
import time

ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
LOG = r"C:/Users/zouzu/AppData/Local/Temp/lmc_keep_ab.log"
_f = open(LOG, "w", encoding="utf-8", buffering=1)
sys.stdout = sys.stderr = _f
sys.path.insert(0, os.path.join(ROOT, "src"))

TMP = tempfile.mkdtemp(prefix="lmc_keep_")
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


win = mw.MainWindow()
win.resize(1920, 1080)
win.show()
pump(300)
win.go(lambda: win._wall_page("KEEP"))
pump(900)
g = win.stack.currentWidget().findChild(mw.LazyGrid)
sb = g._scrollbar
rh = max(1, g._row_h)

MADE = {"n": 0}
_orig_make = g._make


def _counting_make(item):
    MADE["n"] += 1
    return _orig_make(item)


g._make = _counting_make


def run(tag, keep, block, n=30):
    g._KEEP_ROWS = keep
    sb.setValue(0)
    # 清空现存卡，保证两边起点一致
    for w in list(g._cards.values()):
        try:
            w.hide()
            w.deleteLater()
        except RuntimeError:
            pass
    g._cards = {}
    g._built = []
    g._win_key = None
    MADE["n"] = 0
    t_first0 = time.perf_counter()
    pump(800)
    first_ms = (time.perf_counter() - t_first0) * 1000
    first_cards = MADE["n"]
    # 预热 6 步（不计入）
    for i in range(6):
        sb.setValue(int((i + 1) * rh))
        pump(320)
    MADE["n"] = 0
    times = []
    cards = []
    base = 20
    for i in range(n):
        # **来回模式**：在 base 与 base+1 行之间反复横跳（用户「上下微调」的真实动作）
        row = base if i % 2 == 0 else base + 1
        sb.setValue(int(row * rh))
        t_end = time.perf_counter() + 0.32
        while time.perf_counter() < t_end:
            app.processEvents()
            time.sleep(0.002)
        times.append(g._last_ms)
        cards.append(len(g._cards))
    med = statistics.median(times)
    print("%-20s 首建 %3d 张/%4.0fms  来回建卡 %3d 张（%.1f/步）  "
          "单轮中位 %6.1fms  p90 %6.1fms  活卡 %d~%d"
          % (tag, first_cards, first_ms, MADE["n"], MADE["n"] / float(n),
             med, sorted(times)[int(n * 0.9) - 1], min(cards), max(cards)))
    return med, MADE["n"] / float(n), first_cards


print("== 1 行来回横跳 30 次（%dpx/行）==" % rh)
m0, c0, f0 = run("keep=0(旧)", 0, 1)
m1, c1, f1 = run("keep=3", 3, 1)
m0b, c0b, f0b = run("keep=0(复核)", 0, 1)

print()
print("来回单轮中位：%.1fms → %.1fms   每次新建卡：%.1f → %.1f"
      % (m0, m1, c0, c1))
print("复核（应≈第一行）：%.1fms / %.1f 张" % (m0b, c0b))
print("KEEP_AB_DONE")


