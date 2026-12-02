# -*- coding: utf-8 -*-
"""0163 探针：点侧栏「全部」后，卡片到底是第几毫秒建出来的。

真机抓图里 **点「全部」后 300ms 主内容区还是空网格**（卡片要到 1.3s 那张才满），
但日志显示封面早就在缓存里 —— 说明卡的是**建卡时机**，不是解码。

这个探针用**真窗口**（`QT_QPA_PLATFORM=windows`，离屏下布局时机不同）复现：
建 `MainWindow` → show → 排空事件 → 找侧栏「全部」按钮 `.click()` →
每 10ms 采一次 `len(grid._cards)` / `_viewport` / `_total` / `_render` 调用次数，
打印「第一张卡出现」的时刻，以及每个关键时刻的视口尺寸 / 列数。
"""
import os
import sys
import time

ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.environ["LMC_NO_SYSMON"] = "1"
os.environ["LMC_NO_SPLASH"] = "1"

import tempfile
TMP = tempfile.mkdtemp(prefix="lmc_click_")
os.makedirs(os.path.join(TMP, "index_data", "logs"), exist_ok=True)

from PySide6.QtWidgets import QApplication, QPushButton
from PySide6.QtGui import QFontDatabase

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc",):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db
import config as cfg
import applog
import main_window as mw

mw.load_style(app)
win = mw.MainWindow()
win.resize(1920, 1080)
win.show()

for _ in range(40):
    app.processEvents()
time.sleep(0.5)
for _ in range(20):
    app.processEvents()

btns = [b for b in win.findChildren(QPushButton)
        if b.objectName() == "Nav" and b.text().startswith("全部")]
print("[侧栏] 找到「全部」按钮:", bool(btns))
if not btns:
    sys.exit(1)

# 统计 _render 被调了几次 + 每次耗时
LazyGrid = mw.LazyGrid
_orig_render = LazyGrid._render
CALLS = {"n": 0, "ms": []}


def _patched(self):
    t = time.monotonic()
    CALLS["n"] += 1
    try:
        return _orig_render(self)
    finally:
        CALLS["ms"].append((time.monotonic() - t) * 1000)


LazyGrid._render = _patched

# 页面构建本身（取数 + 建筛选条 + 挂滚动区）耗时
_orig_wall = mw.MainWindow._wall_page


def _wall_patched(self, *a, **kw):
    t = time.monotonic()
    try:
        return _orig_wall(self, *a, **kw)
    finally:
        print("[_wall_page] %.0f ms  args=%s" % ((time.monotonic() - t) * 1000, a[:1]))


mw.MainWindow._wall_page = _wall_patched

_orig_prime = mw.MainWindow._prime_first_screen


def _prime_patched(self, w):
    t = time.monotonic()
    try:
        return _orig_prime(self, w)
    finally:
        print("[_prime_first_screen] %.0f ms" % ((time.monotonic() - t) * 1000))


mw.MainWindow._prime_first_screen = _prime_patched

t0 = time.monotonic()
import cProfile
import pstats
_pr = cProfile.Profile()
_pr.enable()
btns[0].click()
_pr.disable()
print("[点击] .click() 返回耗时 %.1f ms" % ((time.monotonic() - t0) * 1000))
print("---- 热点（cumulative）----")
pstats.Stats(_pr).sort_stats("cumulative").print_stats(14)

grid = None
first_card_at = None
last_report = -1
while time.monotonic() - t0 < 2.0:
    app.processEvents()
    if grid is None:
        found = [g for g in win.findChildren(LazyGrid) if g.isVisible()]
        if found:
            grid = found[0]
    if grid is not None:
        n = len(getattr(grid, "_cards", {}) or {})
        el = (time.monotonic() - t0) * 1000
        if n and first_card_at is None:
            first_card_at = el
        if grid is not None and int(el // 100) != last_report:
            last_report = int(el // 100)
            vp = getattr(grid, "_viewport", None)
            print("  %6.0f ms  卡片=%2d  render=%d  视口=%s  总数=%s"
                  % (el, n, CALLS["n"],
                     (vp.width(), vp.height()) if vp is not None else None,
                     getattr(grid, "_total", None)))
    time.sleep(0.01)

print("[结论] 第一张卡出现在 %.0f ms（render 调用 %d 次）"
      % (first_card_at if first_card_at else -1, CALLS["n"]))
print("[render 明细] " + " / ".join("%.0fms" % m for m in CALLS["ms"]))
sys.stdout.flush()
os._exit(0)
