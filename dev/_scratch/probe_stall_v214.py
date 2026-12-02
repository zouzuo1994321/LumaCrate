# -*- coding: utf-8 -*-
"""v2.1.4 卡顿根因定位：独立线程当看门狗，主线程被堵 >40ms 就 dump 它当时在跑什么。

为什么不能只量「卡了多久」：`stress_scroll_v214.py` 已经量出演员库首屏一次堵 296ms，
但堵在 SQL、头像解码还是建控件，只有栈能回答。心跳定时器自己也被堵住 → 不能
在定时器里 dump，必须另起线程读 `sys._current_frames()`。
"""
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback

ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
LOG = r"C:/Users/zouzu/AppData/Local/Temp/lmc_stall_v214.log"
_f = open(LOG, "w", encoding="utf-8", buffering=1)
sys.stdout = sys.stderr = _f
sys.path.insert(0, os.path.join(ROOT, "src"))

TMP = tempfile.mkdtemp(prefix="lmc_stall_v214_")
COPY_DB = os.path.join(TMP, "media_center.db")
shutil.copy2(os.path.join(ROOT, "index_data", "media_center.db"), COPY_DB)
COPY_CFG = os.path.join(TMP, "settings.json")
REAL_CFG = os.path.join(ROOT, "index_data", "settings.json")
if os.path.exists(REAL_CFG):
    shutil.copy2(REAL_CFG, COPY_CFG)
os.environ["LMC_CONFIG"] = COPY_CFG
os.environ["LMC_NO_SYSMON"] = "1"

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase
from PySide6.QtCore import QTimer, QEvent, QCoreApplication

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

# ---------------- 心跳 + 看门狗 ----------------
BEAT = {"last": time.perf_counter()}
hb = QTimer()
hb.setInterval(10)
hb.timeout.connect(lambda: BEAT.__setitem__("last", time.perf_counter()))
hb.start()

MAIN_TID = threading.get_ident()
STALL = {"on": False, "hits": [], "ep": 0.0, "ep_stack": None, "ep_name": None}
PHASE = {"name": "-"}


def _watch():
    """⚠ 不能「越过 40ms 就记一次然后重置」—— 一次 296ms 的阻塞会被拆成 6 条 45ms，
    看谁都是 45ms，等于没测。这里按**卡顿区间**聚合：gap 一路涨就记最大值，
    等 gap 掉回 10ms 以下才算这一段结束，整段只出一条记录。"""
    while True:
        time.sleep(0.004)
        if not STALL["on"]:
            continue
        gap = time.perf_counter() - BEAT["last"]
        if gap > 0.040:
            if gap > STALL["ep"]:
                STALL["ep"] = gap
                fr = sys._current_frames().get(MAIN_TID)
                if fr is not None:
                    stack = traceback.format_stack(fr)
                    STALL["ep_stack"] = [ln.strip() for ln in stack
                                         if "src\\" in ln or "src/" in ln][-6:]
                    STALL["ep_name"] = PHASE["name"]
            continue
        if STALL["ep"] > 0 and gap < 0.010:
            STALL["hits"].append((STALL["ep_name"], STALL["ep"] * 1000,
                                  STALL["ep_stack"] or []))
            STALL["ep"] = 0.0
            STALL["ep_stack"] = None


threading.Thread(target=_watch, daemon=True, name="stall-watch").start()


def pump(ms):
    end = time.perf_counter() + ms / 1000.0
    while time.perf_counter() < end:
        app.processEvents()
        time.sleep(0.002)
    app.processEvents()


def drain():
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()


def go_phase(name):
    STALL["on"] = True
    PHASE["name"] = name
    BEAT["last"] = time.perf_counter()


# ---------------- 主窗 ----------------
win = mw.MainWindow()
win.resize(1920, 1080)
win.show()
pump(300)

# 冷启首页
go_phase("首页首屏")
win.go(lambda: win._view_home())
pump(800)

# 影片墙首屏
go_phase("影片墙首屏")
win.go(lambda: win._wall_page("卡顿定位"))
pump(900)

# 影片墙跳到底
pg = win.stack.currentWidget()
g = pg.findChild(mw.LazyGrid)
sb = g._scrollbar
go_phase("影片墙跳到底")
sb.setValue(sb.maximum())
pump(900)

# 影片墙来回
go_phase("影片墙来回")
for _ in range(3):
    sb.setValue(sb.minimum())
    pump(320)
    sb.setValue(sb.maximum())
    pump(320)

# 演员库首屏
go_phase("演员库首屏")
win.go(lambda: win._view_actors())
pump(1000)

# 演员库来回
pg = win.stack.currentWidget()
g2 = pg.findChild(mw.LazyGrid)
sb2 = g2._scrollbar
go_phase("演员库来回")
for _ in range(3):
    sb2.setValue(sb2.maximum())
    pump(320)
    sb2.setValue(sb2.minimum())
    pump(320)

pump(400)

# ---------------- 汇总 ----------------
print("=" * 78)
print("卡顿事件（>40ms），按「阶段 + 栈顶应用帧」聚合")
print("=" * 78)
agg = {}
for name, ms, frames in STALL["hits"]:
    key = (name, frames[-1] if frames else "?")
    agg.setdefault(key, []).append(ms)
for (name, top), vals in sorted(agg.items(), key=lambda x: -max(x[1])):
    print("\n[%s]  %d 次  最大 %.0fms  均值 %.0fms" % (name, len(vals), max(vals),
                                                      sum(vals) / len(vals)))
    print("    栈顶: %s" % top)

# 明细（每阶段最多 3 条，够看根因）
print()
print("=" * 78)
print("明细")
print("=" * 78)
seen = {}
for name, ms, frames in STALL["hits"]:
    seen[name] = seen.get(name, 0) + 1
    if seen[name] > 3:
        continue
    print("\n--- %s  %.0fms ---" % (name, ms))
    for ln in frames:
        print("   " + ln)
print("\nTOTAL_STALLS %d" % len(STALL["hits"]))
print("STALL_V214_DONE")
