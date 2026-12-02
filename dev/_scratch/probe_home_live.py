# -*- coding: utf-8 -*-
"""内省探针：用**真库 + 真窗口**跑一遍「首页滚到中间 → 进详情 → 返回」，每一步打印状态。

为什么不能只靠离屏冒烟：㊹ 段在离屏（300 行）里全绿，但真机（4.8 万行、真窗口、真渲染）
返回后回到了顶部。差异只可能出在**规模**或**时序**上，而离屏脚本看不到这些。
本脚本不起 exe，直接把 `MainWindow` 跑在当前进程里 —— 于是可以随意打印 `_nav_state`、
`_page_bars`、表格 `rowCount/maximum/value`。

注意：**只读**真库（`search_media` / `get_media`），不写、不扫、不动索引。
"""
import os
import sys
import time
import traceback

os.environ["LMC_NO_SYSMON"] = "1"
os.environ["LMC_NO_SPLASH"] = "1"

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
os.chdir(SRC)

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication

TMP = os.path.join(os.environ.get("TEMP", "C:/Windows/Temp"), "lmc_probe_home")
os.makedirs(TMP, exist_ok=True)

import applog
applog.base_dir = lambda: TMP

app = QApplication(sys.argv)
for _f in (r"C:/Windows/Fonts/msyh.ttc", r"C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db
import main_window as mw

print("db:", db.db_path(), flush=True)
db.init_db()
mw.load_style(app)

win = mw.MainWindow(logo_path=None)
win.resize(1680, 1000)
win.show()

T0 = time.monotonic()
STATE = {}


def log(msg):
    print("[%5.2fs] %s" % (time.monotonic() - T0, msg), flush=True)


def describe(tag):
    page = win.stack.currentWidget()
    info = {"page": type(page).__name__, "shown": win._shown_nav_i,
            "nav_i": win._nav_i, "nav_len": len(win._nav),
            "state": dict(win._nav_state)}
    bars = []
    for k, (name, sb) in enumerate(win._page_bars(page)):
        bars.append((k, name, int(sb.value()), int(sb.maximum())))
    info["bars"] = bars
    if hasattr(page, "table"):
        tv = page.table
        info["rows"] = tv.rowCount()
        info["view_len"] = len(getattr(page, "_view", []) or [])
        info["viewport_h"] = tv.viewport().height()
    log("%s -> %s" % (tag, info))
    return page, info


def step1():
    try:
        page, info = describe("① 首屏")
        STATE["page"] = page
        tv = page.table
        vsb = tv.verticalScrollBar()
        target = max(1, int(vsb.maximum()) // 2)
        STATE["target"] = target
        log("把表格滚到 %d（maximum=%d）" % (target, vsb.maximum()))
        vsb.setValue(target)
    except Exception:
        traceback.print_exc()


def step2():
    try:
        page, info = describe("② 滚动后")
        STATE["v"] = info["bars"][0][2] if info["bars"] else 0
        log("记下当前 value=%s target=%s" % (STATE["v"], STATE.get("target")))
        # 用真数据触发「打开详情」——与双击走同一个回调
        view = getattr(page, "_view", []) or []
        pick = None
        for m in view:
            if m.get("id"):
                pick = m
                break
        log("pick media id=%s title=%s" % (pick.get("id") if pick else None,
                                           (pick.get("title") or "")[:40] if pick else None))
        win._open_media(pick)
    except Exception:
        traceback.print_exc()


def step3():
    try:
        describe("③ 详情页")
        log("_nav_state=%s" % (dict(win._nav_state),))
        log("现在 _back()")
        win._back()
    except Exception:
        traceback.print_exc()


def step4():
    try:
        page, info = describe("④ 返回后")
        v = info["bars"][0][2] if info["bars"] else -1
        log("RESULT 返回后 value=%s 目标=%s 差=%s" % (v, STATE.get("v"), v - STATE.get("v", 0)))
        # 再看一眼 _restore_bars 是不是还在跑
        log("_nav_state=%s" % (dict(win._nav_state),))
    except Exception:
        traceback.print_exc()
    finally:
        QTimer.singleShot(300, app.quit)


QTimer.singleShot(6000, step1)
QTimer.singleShot(8000, step2)
QTimer.singleShot(14000, step3)
QTimer.singleShot(20000, step4)
app.exec()
print("done", flush=True)
