# -*- coding: utf-8 -*-
"""快滚「来回跳」取证探针 v4（源程序 + 真窗口 + 真滚轮事件）。

⚠ 与 v3 的区别：**不再 monkeypatch `LazyGrid._render`**。v3 把它替换成模块级函数后，
`QTimer.timeout`（在 `__init__` 里 `connect(self._render)`）会间歇性抛
`TypeError: QWidget.render(): not enough arguments`，于是 70 次滚轮只有 8 次渲染，
把探针自己的故障误读成应用缺陷。这一版只用：
  · 内置的 `LMC_DEBUG_GRID=1`（每轮渲染一行 `GRID ... holes=... ms=...`）；
  · 普通方法包装（`_safe_fetch` / `_poster_card`，不是信号槽，安全）；
  · 额外的 `valueChanged` / `rangeChanged` 监听（不改原有连接）。

要回答的问题（用数据，不猜）：
  A. 滚动条 value 有没有**变小**（真回跳）？谁调的（抓栈）？
  B. maximum / 视口高 / body 高在滚动中是否变化（被夹值）？
  C. 每轮渲染「窗口内有几格没建出来」、单轮耗时多少？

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
os.environ["LMC_DEBUG_GRID"] = "1"

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
os.chdir(SRC)

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication, QPushButton

TMP = os.path.join(os.environ.get("TEMP", "C:/Windows/Temp"), "lmc_probe_jump4")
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

T0 = time.monotonic()
EV = []
Q = []


def log(msg):
    print("[%6.2fs] %s" % (time.monotonic() - T0, msg), flush=True)


_orig_count = db.count_media
_orig_search = db.search_media


def count_media(*a, **kw):
    t = time.monotonic()
    r = _orig_count(*a, **kw)
    Q.append(("count", (time.monotonic() - t) * 1000.0, r))
    return r


def search_media(*a, **kw):
    t = time.monotonic()
    r = _orig_search(*a, **kw)
    Q.append(("search", (time.monotonic() - t) * 1000.0, len(r or [])))
    return r


db.count_media = count_media
db.search_media = search_media

db.init_db()
mw.load_style(app)

LG = mw.LazyGrid
_orig_safe_fetch = LG._safe_fetch


def safe_fetch(self, off, lim):
    t = time.monotonic()
    r = _orig_safe_fetch(self, off, lim)
    Q.append(("fetch", (time.monotonic() - t) * 1000.0, len(r or []), off, lim))
    return r


LG._safe_fetch = safe_fetch

_orig_card = mw.MainWindow._poster_card


def poster_card(self, item, *a, **kw):
    t = time.monotonic()
    w = _orig_card(self, item, *a, **kw)
    Q.append(("card", (time.monotonic() - t) * 1000.0,))
    return w


mw.MainWindow._poster_card = poster_card

T_BUILD0 = time.monotonic()
win = mw.MainWindow(logo_path=None)
win.resize(1920, 1080)
win.show()
log("窗口已建（含 _view_home 首屏）%.0fms" % ((time.monotonic() - T_BUILD0) * 1000.0))

S = {}


def find_page():
    btns = win.sidebar.findChildren(QPushButton)
    want = None
    for b in btns:
        try:
            if b.text().strip() == "全部":
                want = b
                break
        except RuntimeError:
            continue
    if want is None:
        log("!! 找不到「全部」按钮")
        app.quit()
        return
    S["t_click"] = time.monotonic()
    want.click()
    log("已点「全部」")
    QTimer.singleShot(400, hook_bars)


def hook_bars():
    page = win.stack.currentWidget()
    grid = None
    for g in page.findChildren(LG):
        grid = g
        break
    S["page"] = page
    S["grid"] = grid
    if grid is None:
        log("!! 页面里没有 LazyGrid: %s" % type(page).__name__)
        app.quit()
        return
    sb = grid._scrollbar
    S["sb"] = sb
    log("页面=%s total=%s row_h=%s cols=%s vh=%s max=%s value=%s（距点击 %.0fms）"
        % (type(page).__name__, grid._total, grid._row_h, grid._cols_now,
           grid._viewport.height() if grid._viewport else -1,
           sb.maximum() if sb else -1, sb.value() if sb else -1,
           (time.monotonic() - S["t_click"]) * 1000.0))
    log("首屏卡片数=%d（应等于整窗格子数）" % len(grid._cards))

    def onv(v, _st={"prev": int(sb.value()) if sb else 0}):
        try:
            mx = int(sb.maximum())
        except Exception:
            return
        pv = _st["prev"]
        _st["prev"] = int(v)
        if int(v) < pv - 2:
            EV.append(("DOWN", time.monotonic(), pv, int(v), mx,
                       [ln.strip() for ln in traceback.format_stack(limit=10)[-8:]]))
        else:
            EV.append(("V", time.monotonic(), int(v), mx))

    def onr(mn, mx):
        EV.append(("RANGE", time.monotonic(), int(mn), int(mx)))

    try:
        sb.valueChanged.connect(onv)
        sb.rangeChanged.connect(onr)
    except Exception:
        traceback.print_exc()
    QTimer.singleShot(1200, bring_front)


def bring_front():
    hwnd = int(win.winId())
    u32.SetWindowPos(hwnd, wt.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
    win.raise_()
    win.activateWindow()
    time.sleep(0.7)
    log("开始快速滚轮")
    fast_wheel()


def fast_wheel(n=70, notches=4, gap=0.018, i=0):
    if i >= n:
        QTimer.singleShot(1600, report)
        return
    vp = S["grid"]._viewport
    gx = vp.mapToGlobal(vp.rect().center())
    u32.SetCursorPos(int(gx.x()), int(gx.y()))
    u32.mouse_event(0x0800, 0, 0, -120 * notches, 0)
    QTimer.singleShot(int(gap * 1000), lambda: fast_wheel(n, notches, gap, i + 1))


def report():
    try:
        grid = S.get("grid")
        sb = S.get("sb")
        log("=== 汇总 ===")
        log("valueChanged=%d  DOWN(真回退)=%d  RANGE(范围变)=%d"
            % (sum(1 for e in EV if e[0] == "V"),
               sum(1 for e in EV if e[0] == "DOWN"),
               sum(1 for e in EV if e[0] == "RANGE")))
        if grid is not None:
            log("末尾 grid: value=%s max=%s row_h=%s cols=%s cards=%d 缓冲=%s"
                % (sb.value() if sb else -1, sb.maximum() if sb else -1,
                   grid._row_h, grid._cols_now, len(grid._cards),
                   (grid._buf_lo, grid._buf_hi)))
        for e in EV:
            if e[0] == "DOWN":
                log("DOWN %s -> %s (max=%s)" % (e[2], e[3], e[4]))
                for ln in e[5]:
                    log("      %s" % ln)
        log("--- 取数/建卡耗时（最后 30 条）---")
        cards = [q for q in Q if q[0] == "card"]
        if cards:
            ms = sorted(q[1] for q in cards)
            log("  建卡 %d 次 中位=%.2fms p90=%.2fms max=%.2fms"
                % (len(ms), ms[len(ms) // 2], ms[int(len(ms) * 0.9) - 1], ms[-1]))
        fs = [q for q in Q if q[0] == "fetch"]
        if fs:
            ms = sorted(q[1] for q in fs)
            log("  fetch %d 次 中位=%.1fms max=%.1fms"
                % (len(ms), ms[len(ms) // 2], ms[-1]))
        for q in Q[-12:]:
            log("  %-7s %7.2fms %s" % (q[0], q[1], q[2:]))
    except Exception:
        traceback.print_exc()
    finally:
        QTimer.singleShot(300, app.quit)


QTimer.singleShot(7000, find_page)
app.exec()
print("--- app.log（GRID 行）---", flush=True)
try:
    import glob as _g
    for f in _g.glob(os.path.join(TMP, "**", "app.log"), recursive=True):
        print(f)
        ls = [ln for ln in open(f, encoding="utf-8", errors="replace").read().splitlines()
              if "GRID" in ln]
        for ln in ls[:12]:
            print("   ", ln)
        if len(ls) > 24:
            print("    ...")
        for ln in ls[-14:]:
            print("   ", ln)
        print("   GRID 总条数 =", len(ls))
        bad = [ln for ln in open(f, encoding="utf-8", errors="replace").read().splitlines()
               if "未捕获" in ln or "Error" in ln or "Traceback" in ln]
        print("   异常行 =", len(bad))
        for ln in bad[:6]:
            print("     ", ln)
except Exception:
    traceback.print_exc()
print("done", flush=True)
