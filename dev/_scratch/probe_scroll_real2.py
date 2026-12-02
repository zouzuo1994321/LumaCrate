# -*- coding: utf-8 -*-
"""真事件内省探针 v2：源程序 + 1920×1080 真窗口，按**行坐标**精确双击进详情，再返回。

第一版失败点：`viewport()` 中心点双击没命中（`nav_len` 仍为 1），等于没测到目标路径。
这一版位置全部由 `QTableWidget` 自己算（`rowAt` / `rowViewportPosition`），不再靠猜。

只读真库，不写、不扫。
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

TMP = os.path.join(os.environ.get("TEMP", "C:/Windows/Temp"), "lmc_probe_scroll2")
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
S = {"v": 600}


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


def snap(tag):
    page = win.stack.currentWidget()
    tv = page.table if hasattr(page, "table") else None
    v = int(tv.verticalScrollBar().value()) if tv is not None else -1
    log("%s page=%s nav_i=%s shown=%s nav_len=%s value=%s state=%s"
        % (tag, type(page).__name__, win._nav_i, win._shown_nav_i, len(win._nav), v,
           dict(win._nav_state)))
    return page, tv, v


def s0():
    try:
        bring_front()
        page, tv, v = snap("① 首屏")
        tv.verticalScrollBar().setValue(S["v"])
        QTimer.singleShot(1200, s1)
    except Exception:
        traceback.print_exc()


def s1():
    try:
        page, tv, v = snap("② 滚到 %d 后" % S["v"])
        S["v"] = v
        vp = tv.viewport()
        h = vp.height()
        row = tv.rowAt(h // 2)
        y_in_vp = tv.rowViewportPosition(row) + tv.rowHeight(row) // 2
        pt = vp.mapToGlobal(QPoint(max(30, vp.width() // 3), y_in_vp))
        log("双击第 %s 行，视口内 y=%s，全局 %s" % (row, y_in_vp, (pt.x(), pt.y())))
        click(pt.x(), pt.y(), n=2)
        QTimer.singleShot(5000, s2)
    except Exception:
        traceback.print_exc()


def s2():
    try:
        page, tv, v = snap("③ 双击后（应为详情页，nav_len=2）")
        if len(win._nav) < 2:
            log("!! 双击没进详情，改用程序调用 _open_media 补测")
            pick = None
            for m in (getattr(win.stack.currentWidget(), "_view", []) or []):
                if m.get("id"):
                    pick = m
                    break
            win._open_media(pick)
            QTimer.singleShot(5000, s3)
        else:
            s3()
    except Exception:
        traceback.print_exc()


def s3():
    try:
        snap("④ 详情页")
        log("_back()")
        win._back()
        QTimer.singleShot(5000, s4)
    except Exception:
        traceback.print_exc()


def s4():
    try:
        page, tv, v = snap("⑤ 返回后")
        log("RESULT 离开时 value=%s 返回后 value=%s 差=%s nav_len=%s"
            % (S.get("v"), v, v - S.get("v", 0), len(win._nav)))
    except Exception:
        traceback.print_exc()
    finally:
        QTimer.singleShot(400, app.quit)


QTimer.singleShot(7000, s0)
app.exec()
print("--- app.log（SCROLL 行）---", flush=True)
try:
    import glob as _g
    for f in _g.glob(os.path.join(TMP, "**", "app.log"), recursive=True):
        print(f)
        for line in open(f, encoding="utf-8", errors="replace").read().splitlines():
            if "SCROLL" in line:
                print("   ", line)
except Exception:
    traceback.print_exc()
print("done", flush=True)
