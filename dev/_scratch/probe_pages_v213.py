# -*- coding: utf-8 -*-
"""量「每个导航页第一次打开」的耗时（v2.1.3 验收口径）。

方法：点侧栏按钮 → 轮询到页面真正出图（首屏卡片/表格行已有内容）为止。
用主线程 `processEvents` 轮询而不是 sleep，避免把框架自身的阻塞算进去。
只读真库，不写、不扫。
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
from PySide6.QtWidgets import QApplication, QPushButton

TMP = os.path.join(os.environ.get("TEMP", "C:/Windows/Temp"), "lmc_pages_v213")
os.makedirs(TMP, exist_ok=True)

import applog
applog.base_dir = lambda: TMP

app = QApplication(sys.argv)
for _f in (r"C:/Windows/Fonts/msyh.ttc", r"C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db
import main_window as mw

T0 = time.monotonic()


def log(m):
    print("[%6.2fs] %s" % (time.monotonic() - T0, m), flush=True)


db.init_db()
mw.load_style(app)

t = time.monotonic()
win = mw.MainWindow(logo_path=None)
win.resize(1920, 1080)
win.show()
log("MainWindow 构造 + 首页 %.0fms" % ((time.monotonic() - t) * 1000.0))

ORDER = ["首页", "最近播放", "我的收藏", "智能推荐", "文件夹", "合集",
         "全部", "演员库", "导演库"]


def btn_of(text):
    for b in win.sidebar.findChildren(QPushButton):
        try:
            if b.text().strip() == text:
                return b
        except RuntimeError:
            continue
    return None


def ready(page):
    """页面是否已经"有内容"。"""
    try:
        grids = page.findChildren(mw.LazyGrid)
        if grids:
            g = grids[0]
            if int(g._total) == 0:
                return True
            # 虚拟网格看 `_cards`（绝对定位那张表）；非虚拟（合集页）看 `_loaded`
            # —— 后者压根不填 `_cards`，只看它永远判不出"就绪"。
            if g._virtual:
                return len(g._cards) > 0
            return int(g._loaded) > 0
        tv = getattr(page, "table", None)
        if tv is not None and tv.model() is not None:
            return tv.model().rowCount() > 0
        return True
    except RuntimeError:
        return True


RES = []


def step(i=0):
    if i >= len(ORDER):
        log("=== 结果 ===")
        for name, ms in RES:
            log("  %-8s %7.0fms" % (name, ms))
        QTimer.singleShot(200, app.quit)
        return
    name = ORDER[i]
    b = btn_of(name)
    if b is None:
        log("!! 找不到 %s" % name)
        QTimer.singleShot(10, lambda: step(i + 1))
        return
    t = time.monotonic()
    b.click()
    # 轮询到"有内容"，最多 20s
    while (time.monotonic() - t) < 20.0:
        app.processEvents()
        page = win.stack.currentWidget()
        if ready(page):
            break
        time.sleep(0.005)
    ms = (time.monotonic() - t) * 1000.0
    RES.append((name, ms))
    log("%-8s %7.0fms  (%s)" % (name, ms, type(win.stack.currentWidget()).__name__))
    QTimer.singleShot(300, lambda: step(i + 1))


QTimer.singleShot(6000, step)
app.exec()
print("--- 异常行 ---", flush=True)
try:
    import glob as _g
    for f in _g.glob(os.path.join(TMP, "**", "app.log"), recursive=True):
        bad = [ln for ln in open(f, encoding="utf-8", errors="replace").read().splitlines()
               if "未捕获" in ln or "错误" in ln or "Traceback" in ln]
        print(f, "异常行 =", len(bad))
        for ln in bad[:8]:
            print("   ", ln)
except Exception:
    traceback.print_exc()
print("done", flush=True)
