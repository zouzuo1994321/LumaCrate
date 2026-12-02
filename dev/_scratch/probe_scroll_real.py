# -*- coding: utf-8 -*-
"""真事件内省探针：源程序 + 真窗口 + **真滚轮/真双击/真点击**，直接读内部状态。

与 `dev/live_scroll_v212.py` 的区别：那个驱动打包后的 exe（无法内省），这个把
`MainWindow` 跑在当前进程里，于是每一步都能打印 `_nav_state` / 表格 value。
与离屏冒烟的区别：用 `mouse_event` 送的是**系统真实事件**，走 Qt 的正常事件链
（离屏是直接 `setValue`，绕过了滚动手感、节流、双击这些真机行为）。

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

TMP = os.path.join(os.environ.get("TEMP", "C:/Windows/Temp"), "lmc_probe_scroll")
os.makedirs(TMP, exist_ok=True)

import applog
applog.base_dir = lambda: TMP

u32 = ctypes.windll.user32
k32 = ctypes.windll.kernel32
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
win.show()
T0 = time.monotonic()
S = {}


def log(msg):
    print("[%5.2fs] %s" % (time.monotonic() - T0, msg), flush=True)


def table():
    page = win.stack.currentWidget()
    return page, (page.table if hasattr(page, "table") else None)


def snapshot(tag):
    page, tv = table()
    v = tv.verticalScrollBar().value() if tv is not None else -1
    mx = tv.verticalScrollBar().maximum() if tv is not None else -1
    log("%s page=%s nav_i=%s shown=%s nav_len=%s value=%s max=%s state=%s"
        % (tag, type(page).__name__, win._nav_i, win._shown_nav_i, len(win._nav), v, mx,
           dict(win._nav_state)))
    return page, tv, int(v)


def wheel(notches, step=0.05):
    for _ in range(notches):
        u32.mouse_event(0x0800, 0, 0, -120, 0)
        time.sleep(step)


def click(x, y, n=1, gap=0.07):
    u32.SetCursorPos(int(x), int(y))
    time.sleep(0.15)
    for _ in range(n):
        u32.mouse_event(0x0002, 0, 0, 0, 0)
        time.sleep(0.03)
        u32.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(gap)


def bring_front():
    """进程内直接把自家窗口提到最前并激活（比跨进程 SetForegroundWindow 靠谱）。"""
    hwnd = int(win.winId())
    u32.SetWindowPos(hwnd, wt.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
    win.raise_()
    win.activateWindow()
    time.sleep(0.5)


def s0():
    try:
        bring_front()
        page, tv, v = snapshot("① 首屏")
        S["page"] = page
        vp = tv.viewport()
        pt = vp.mapToGlobal(QPoint(vp.width() // 2, vp.height() // 2))
        S["hover"] = (pt.x(), pt.y())
        log("表格视口中心(全局坐标) = %s" % (S["hover"],))
        u32.SetCursorPos(*S["hover"])
    except Exception:
        traceback.print_exc()


def s1():
    try:
        log("真滚轮 30 格 …")
        wheel(30)
        QTimer.singleShot(4000, s2)
    except Exception:
        traceback.print_exc()


def s2():
    try:
        page, tv, v = snapshot("② 滚动后")
        S["v"] = v
        log("双击光标所在行 …")
        click(S["hover"][0], S["hover"][1], n=2)
        QTimer.singleShot(5000, s3)
    except Exception:
        traceback.print_exc()


def s3():
    try:
        snapshot("③ 详情页（离开首页后立刻看）")
        bw = win.back_btn
        c = bw.mapToGlobal(bw.rect().center())
        log("← 按钮全局位置 = (%d,%d)，左上角几何 = %s" % (c.x(), c.y(), bw.rect()))
        win._back()
        QTimer.singleShot(4500, s4)
    except Exception:
        traceback.print_exc()


def s4():
    try:
        page, tv, v = snapshot("④ 返回后")
        log("RESULT 离开时 value=%s 返回后 value=%s 差=%s"
            % (S.get("v"), v, v - S.get("v", 0)))
        log("nav_len=%s（2 才说明真压了详情页）" % len(win._nav))
    except Exception:
        traceback.print_exc()
    finally:
        QTimer.singleShot(400, app.quit)


QTimer.singleShot(7000, s0)
QTimer.singleShot(7500, s1)
app.exec()
print("--- app.log ---", flush=True)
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
