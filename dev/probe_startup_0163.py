# -*- coding: utf-8 -*-
"""0163 基线探针 2：启动各阶段耗时拆解（源码口径，真窗口）。

要点：`main.py` 的顺序一模一样地重放一遍，每一步 `monotonic()` 打点；
再把 `MainWindow` 内部几个重活（`_build` / `_backfill_crew` / `_refresh_stats` /
首屏 `go` / `_apply_appearance`）用方法替换包一层计时，看时间到底花在哪。

用法：`python -u dev/probe_startup_0163.py`
"""
import io
import os
import sys
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.environ.setdefault("LMC_NO_SYSMON", "1")
os.environ["LMC_NO_SPLASH"] = "1"

OUT = os.path.join(ROOT, "dev", "preview", "v222")
os.makedirs(OUT, exist_ok=True)
LOG = io.open(os.path.join(OUT, "probe_startup_0163.log"), "w", encoding="utf-8", buffering=1)


def log(*a):
    s = " ".join(str(x) for x in a)
    LOG.write(s + "\n")
    print(s, flush=True)


T = time.monotonic
t00 = T()
rows = []


def mark(name, t0):
    ms = (T() - t0) * 1000.0
    rows.append((name, ms))
    log("  %-28s %7.1f ms" % (name, ms))
    return ms


log("== 0163 启动阶段拆解 ==")
t = T()
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QStyleFactory
mark("import PySide6", t)

t = T()
import version as ver
import applog
import config as cfg
import database as db
import splash as splash_mod
mark("import 项目模块（db/cfg/…）", t)

applog.setup()
t = T()
app = QApplication([])
mark("QApplication()", t)

t = T()
_st = QStyleFactory.create("Fusion")
app.setStyle(_st)
mark("setStyle(Fusion)", t)

t = T()
QFontDatabase.addApplicationFont(r"C:\Windows\Fonts\msyh.ttc")
mark("注册中文字体", t)

t = T()
s = cfg.get_settings()
mark("config.get_settings()", t)

t = T()
db.init_db()
mark("db.init_db()", t)

t = T()
import main_window as mw
mark("import main_window（最重的模块）", t)

t = T()
mw.load_style(app)
mark("load_style()（解析 style.qss）", t)

# —— 把 MainWindow 内部重活包一层计时 ——
_patches = []


def wrap(cls, name):
    orig = getattr(cls, name)

    def fn(self, *a, **k):
        t0 = T()
        try:
            return orig(self, *a, **k)
        finally:
            mark("  ·MainWindow.%s" % name, t0)

    setattr(cls, name, fn)
    _patches.append((cls, name, orig))


for nm in ("_build", "_build_sidebar", "_topbar", "_backfill_crew",
           "_refresh_stats", "_apply_appearance", "_start_bg_task", "_view_home"):
    try:
        wrap(mw.MainWindow, nm)
    except Exception as e:
        log("  [跳过埋点]", nm, e)

t = T()
win = mw.MainWindow()
mark("MainWindow() 合计", t)

t = T()
win.resize(1920, 1080)
win.show()
app.processEvents()
mark("show() 首次映射", t)

t = T()
win.prewarm_first_screen()
mark("prewarm_first_screen()", t)

t = T()
for _ in range(6):
    app.processEvents()
    time.sleep(0.004)
mark("首帧后续事件（24ms 窗口）", t)

log("\n  进程到此处合计 %.0f ms" % ((T() - t00) * 1000.0))
log("  最大三项：")
for name, ms in sorted(rows, key=lambda r: -r[1])[:6]:
    log("    %-30s %7.1f ms" % (name, ms))

LOG.close()
sys.stdout.flush()
os._exit(0)
