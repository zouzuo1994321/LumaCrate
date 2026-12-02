# -*- coding: utf-8 -*-
"""快滚「来回跳」取证探针 v3（源程序 + 真窗口 + 真滚轮事件）。

要回答的问题只有三个，必须用数据而不是猜：
  A. 滚动条的 `value` 有没有**变小**（= 真回跳）？如果是，是谁调的（抓栈）？
  B. `maximum` / 视口高 / body 高在滚动中是否发生过变化（= 被夹值）？
  C. 每一轮 `_render` 里「窗口内有几格没建出来」（= 整行空洞）？

同时顺带量「首次打开」的取数耗时（count_media / search_media / 单卡建造成本）。

只读真库，不写、不扫。输出走重定向。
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

TMP = os.path.join(os.environ.get("TEMP", "C:/Windows/Temp"), "lmc_probe_jump3")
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
EV = []          # 事件流水
Q = []           # 取数耗时


def log(msg):
    print("[%6.2fs] %s" % (time.monotonic() - T0, msg), flush=True)


# ---------- 计时：库查询 / 建卡 ----------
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
    Q.append(("search", (time.monotonic() - t) * 1000.0, len(r or []),
              kw.get("offset"), kw.get("limit")))
    return r


db.count_media = count_media
db.search_media = search_media

db.init_db()
mw.load_style(app)

LG = mw.LazyGrid
_orig_render = LG._render
_orig_safe_fetch = LG._safe_fetch


def safe_fetch(self, off, lim):
    t = time.monotonic()
    r = _orig_safe_fetch(self, off, lim)
    Q.append(("fetch", (time.monotonic() - t) * 1000.0, len(r or []), off, lim))
    return r


def render(self):
    sb = self._scrollbar
    vp = self._viewport
    try:
        b = (int(sb.value()) if sb is not None else -1,
             int(sb.maximum()) if sb is not None else -1,
             int(vp.height()) if vp is not None else -1,
             int(self._body.height()) if self._body is not None else -1)
    except Exception:
        b = (-2, -2, -2, -2)
    t = time.monotonic()
    try:
        _orig_render(self)
    finally:
        try:
            a = (int(sb.value()) if sb is not None else -1,
                 int(sb.maximum()) if sb is not None else -1,
                 int(vp.height()) if vp is not None else -1,
                 int(self._body.height()) if self._body is not None else -1)
        except Exception:
            a = (-2, -2, -2, -2)
        EV.append(("R", t, b, a, (time.monotonic() - t) * 1000.0,
                   int(getattr(self, "_row_h", 0) or 0),
                   len(getattr(self, "_cards", {}) or {}),
                   bool(getattr(self, "_need_more", False))))


LG._render = render
LG._safe_fetch = safe_fetch

_on = LG._on_scroll


def on_scroll(self, value):
    EV.append(("S", time.monotonic(), int(value),
               self._scroll_timer.isActive()))
    try:
        return _on(self, value)
    except Exception:
        EV.append(("SERR", time.monotonic(), traceback.format_exc()))
        raise


LG._on_scroll = on_scroll

_hook_errors = []


def _excepthook(tp, val, tb):
    _hook_errors.append("".join(traceback.format_exception(tp, val, tb)))


sys.excepthook = _excepthook

# 拦截「无参数的 QWidget.render()」——异常没有 Python 栈，只能反查是谁在调。
from PySide6.QtWidgets import QWidget as _QW

_orig_wrender = _QW.render


def wrender(self, *a, **kw):
    EV.append(("WRENDER", time.monotonic(), type(self).__name__,
               traceback.format_stack(limit=14)))
    if not a:
        return None
    return _orig_wrender(self, *a, **kw)


_QW.render = wrender

_orig_card = mw.MainWindow._poster_card


def poster_card(self, item, *a, **kw):
    t = time.monotonic()
    w = _orig_card(self, item, *a, **kw)
    Q.append(("card", (time.monotonic() - t) * 1000.0,))
    return w


mw.MainWindow._poster_card = poster_card

win = mw.MainWindow(logo_path=None)
win.resize(1920, 1080)
win.show()
log("窗口已建（含 _view_home 首屏）")

S = {}


def find_page():
    """点侧边栏「全部」进入影片墙。"""
    btns = win.sidebar.findChildren(QPushButton)
    want = None
    for b in btns:
        try:
            if b.text().strip() in ("全部",):
                want = b
                break
        except RuntimeError:
            continue
    if want is None:
        log("!! 找不到「全部」按钮，候选=%s"
            % [b.text() for b in btns if b.text().strip()][:20])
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
    log("页面=%s total=%s row_h=%s vh=%s max=%s value=%s"
        % (type(page).__name__, grid._total, grid._row_h,
           grid._viewport.height() if grid._viewport else -1,
           sb.maximum() if sb else -1, sb.value() if sb else -1))

    def onv(v, _st={"prev": int(sb.value()) if sb else 0}):
        try:
            mx = int(sb.maximum())
        except Exception:
            return
        pv = _st["prev"]
        _st["prev"] = int(v)
        if int(v) < pv - 2:
            st = traceback.format_stack(limit=10)
            EV.append(("DOWN", time.monotonic(), pv, int(v), mx,
                       [ln.strip() for ln in st[-8:]]))
        else:
            EV.append(("V", time.monotonic(), int(v), mx))

    def onr(mn, mx):
        EV.append(("RANGE", time.monotonic(), int(mn), int(mx)))

    try:
        sb.valueChanged.connect(onv)
        sb.rangeChanged.connect(onr)
    except Exception:
        traceback.print_exc()
    QTimer.singleShot(1500, bring_front)


def bring_front():
    hwnd = int(win.winId())
    u32.SetWindowPos(hwnd, wt.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
    win.raise_()
    win.activateWindow()
    time.sleep(0.7)
    S["t_scroll"] = time.monotonic()
    log("开始快速滚轮")
    fast_wheel()


def fast_wheel(n=70, notches=4, gap=0.018, i=0):
    """真实滚轮事件：dwData 为负 = 向下滚。"""
    if i >= n:
        QTimer.singleShot(1600, report)
        return
    # 必须用**视口**中心，不能用网格本身：网格高度等于整个列表（几万像素），
    # rect().center() 落在屏幕外，滚轮就发到别的窗口去了。
    vp = S["grid"]._viewport
    gx = vp.mapToGlobal(vp.rect().center()) if vp is not None else \
        S["grid"].mapToGlobal(S["grid"].rect().center())
    u32.SetCursorPos(int(gx.x()), int(gx.y()))
    u32.mouse_event(0x0800, 0, 0, -120 * notches, 0)
    QTimer.singleShot(int(gap * 1000), lambda: fast_wheel(n, notches, gap, i + 1))


def report():
    try:
        grid = S.get("grid")
        sb = S.get("sb")
        log("=== 汇总 ===")
        log("渲染轮数=%d  valueChanged=%d  DOWN(回退)=%d  RANGE(范围变)=%d  on_scroll=%d"
            % (sum(1 for e in EV if e[0] == "R"),
               sum(1 for e in EV if e[0] == "V"),
               sum(1 for e in EV if e[0] == "DOWN"),
               sum(1 for e in EV if e[0] == "RANGE"),
               sum(1 for e in EV if e[0] == "S")))
        log("滚动中 on_scroll 的 timer 激活状态：%s"
            % [e[3] for e in EV if e[0] == "S"][:20])
        log("未捕获异常 %d 类；首个堆栈：\n%s"
            % (len(_hook_errors), _hook_errors[0] if _hook_errors else "(无)"))
        wr = [e for e in EV if e[0] == "WRENDER"]
        log("WRENDER 调用 %d 次" % len(wr))
        if wr:
            log("首个 WRENDER 调用方栈：\n%s" % "".join(wr[0][3]))
        if grid is not None:
            log("末尾 grid: value=%s max=%s row_h=%s cols=%s cards=%d"
                % (sb.value() if sb else -1, sb.maximum() if sb else -1,
                   grid._row_h, grid._cols_now, len(grid._cards)))
        # 渲染轮明细
        log("--- 渲染轮（前 40）值/max/vh/body/耗时/cards/need ---")
        k = 0
        for e in EV:
            if e[0] != "R":
                continue
            k += 1
            if k > 40:
                break
            log("R%02d v=%s->%s max=%s->%s vh=%s->%s body=%s->%s %.1fms cards=%s need=%s"
                % (k, e[2][0], e[3][0], e[2][1], e[3][1], e[2][2], e[3][2],
                   e[2][3], e[3][3], e[4], e[6], e[7]))
        log("--- 值回退（DOWN）明细 ---")
        for e in EV:
            if e[0] == "DOWN":
                log("DOWN %s -> %s (max=%s)" % (e[2], e[3], e[4]))
                for ln in e[5]:
                    log("      %s" % ln)
        log("--- RANGE 变化 ---")
        for e in EV:
            if e[0] == "RANGE":
                log("RANGE min=%s max=%s" % (e[2], e[3]))
        log("--- 取数耗时 ---")
        for name, ms, *rest in Q[-40:]:
            log("  %-7s %7.1fms %s" % (name, ms, rest))
    except Exception:
        traceback.print_exc()
    finally:
        QTimer.singleShot(300, app.quit)


QTimer.singleShot(7000, find_page)
app.exec()
print("--- app.log（GRID 行，最后 60 条）---", flush=True)
try:
    import glob as _g
    for f in _g.glob(os.path.join(TMP, "**", "app.log"), recursive=True):
        print(f)
        ls = [ln for ln in open(f, encoding="utf-8", errors="replace").read().splitlines()
              if "GRID" in ln]
        for ln in ls[-60:]:
            print("   ", ln)
        print("   GRID 总条数 =", len(ls))
except Exception:
    traceback.print_exc()
print("done", flush=True)
