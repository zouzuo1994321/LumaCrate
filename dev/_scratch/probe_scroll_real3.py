# -*- coding: utf-8 -*-
"""真事件内省 v3：只查一件事 —— `_back()` 之后表格的 value 是**什么时候**被清回 0 的。

线索：exe 的 app.log 已经证明记住与恢复都成功（`remember 90` → `restore OK got=90`），
但截图 B 仍在顶部 → 说明恢复**之后**又被谁重置了。每 150ms 采样一次 value，
并在关键节点打印，把「清零」那一刻夹出来。

顺带确认一个容易搞错的量：QTableView 默认 `ScrollPerItem`，`value()` 是**行号**不是像素。
"""
import ctypes
import ctypes.wintypes as wt
import os
import sys
import time
import traceback

os.environ["LMC_NO_SYSMON"] = "1"
os.environ["LMC_NO_SPLASH"] = "1"
os.environ["LMC_DEBUG_SCROLL"] = "1"

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
os.chdir(SRC)

from PySide6.QtCore import QTimer, QPoint
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication

TMP = os.path.join(os.environ.get("TEMP", "C:/Windows/Temp"), "lmc_probe_scroll3")
os.makedirs(TMP, exist_ok=True)

import applog
applog.base_dir = lambda: TMP

u32 = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

app = QApplication(sys.argv)
for _f in (r"C:/Windows/Fonts/msyh.ttc", r"C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db
import main_window as mw

db.init_db()
mw.load_style(app)

win = mw.MainWindow(logo_path=None)
win.resize(1920, 1080)
win.show()
T0 = time.monotonic()
S = {"v": 600, "samples": 0}


def log(msg):
    print("[%5.2fs] %s" % (time.monotonic() - T0, msg), flush=True)


def click(x, y, n=1, gap=0.07):
    u32.SetCursorPos(int(x), int(y))
    time.sleep(0.2)
    for _ in range(n):
        u32.mouse_event(0x0002, 0, 0, 0, 0)
        time.sleep(0.03)
        u32.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(gap)


def bring_front():
    hwnd = int(win.winId())
    u32.SetWindowPos(hwnd, wt.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
    win.raise_()
    win.activateWindow()
    time.sleep(0.6)


def s0():
    try:
        bring_front()
        page = win.stack.currentWidget()
        tv = page.table
        log("首屏 rows=%s value=%s max=%s scrollmode=%s"
            % (tv.rowCount(), tv.verticalScrollBar().value(),
               tv.verticalScrollBar().maximum(), tv.verticalScrollMode()))
        tv.verticalScrollBar().setValue(S["v"])
        QTimer.singleShot(1000, s1)
    except Exception:
        traceback.print_exc()


def s1():
    try:
        tv = win.stack.currentWidget().table
        S["v"] = int(tv.verticalScrollBar().value())
        vp = tv.viewport()
        row = tv.rowAt(vp.height() // 2)
        y = tv.rowViewportPosition(row) + tv.rowHeight(row) // 2
        pt = vp.mapToGlobal(QPoint(max(30, vp.width() // 3), y))
        log("滚到 value=%s rowAt(0)=%s，双击第 %s 行 @%s"
            % (S["v"], tv.rowAt(0), row, (pt.x(), pt.y())))
        click(pt.x(), pt.y(), n=2)
        QTimer.singleShot(5000, s2)
    except Exception:
        traceback.print_exc()


def s2():
    try:
        log("详情页 page=%s nav_len=%s state=%s"
            % (type(win.stack.currentWidget()).__name__, len(win._nav), dict(win._nav_state)))
        win._back()
        S["t_back"] = time.monotonic()
        sample()
    except Exception:
        traceback.print_exc()


def sample():
    """每 150ms 采一次，共 40 次（6 秒）。"""
    try:
        page = win.stack.currentWidget()
        tv = page.table if hasattr(page, "table") else None
        if tv is not None:
            sb = tv.verticalScrollBar()
            log("  t+%4dms value=%s max=%s rowAt0=%s rows=%s visible=%s"
                % ((time.monotonic() - S["t_back"]) * 1000, sb.value(), sb.maximum(),
                   tv.rowAt(0), tv.rowCount(), tv.viewport().height()))
    except Exception:
        traceback.print_exc()
    S["samples"] += 1
    if S["samples"] < 40:
        QTimer.singleShot(150, sample)
    else:
        QTimer.singleShot(200, app.quit)


QTimer.singleShot(7000, s0)
app.exec()
print("--- app.log（SCROLL 行）---", flush=True)
try:
    import glob as _g
    for f in _g.glob(os.path.join(TMP, "**", "app.log"), recursive=True):
        for line in open(f, encoding="utf-8", errors="replace").read().splitlines():
            if "SCROLL" in line:
                print("   ", line)
except Exception:
    traceback.print_exc()
print("done", flush=True)
