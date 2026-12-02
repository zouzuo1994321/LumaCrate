# -*- coding: utf-8 -*-
"""0162 出图：合集页 vs 文件夹页（真库只读、离屏）。

用途：①留一份「改前」对比；②改完后同脚本再跑一次，看两页是否同一套排布。
"""
import os
import sys
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

from PySide6.QtWidgets import QApplication                      # noqa: E402
from PySide6.QtGui import QFontDatabase                          # noqa: E402
from PySide6.QtCore import Qt                                    # noqa: E402

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import main_window as mw                                        # noqa: E402

OUT = os.path.join(ROOT, "dev", "preview", "v220")
os.makedirs(OUT, exist_ok=True)
TAG = sys.argv[1] if len(sys.argv) > 1 else "before"


def pump(ms):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def shot(page, name):
    # ⚠ 顺序：必须先 show 再 prime —— 虚拟网格的 `_render` 第一行就是
    #   `if not self.isVisible(): return`，在 show 之前调只会空转。
    page.resize(1920 - 186 - 20, 900)
    page.show()
    pump(500)
    win._prime_first_screen(page)
    pump(900)
    pm = page.grab()
    p = os.path.join(OUT, "%s_%s.png" % (name, TAG))
    pm.save(p)
    print("[出图]", p, "%dx%d" % (pm.width(), pm.height()))
    return p


win = mw.MainWindow()
win.setAttribute(Qt.WA_DontShowOnScreen, True)
win.resize(1920, 1080)
win.show()
pump(400)

for fn, name in ((win._view_collections, "collections"),
                 (win._view_folders, "folders")):
    try:
        page = fn()
        win.stack.addWidget(page)
        win.stack.setCurrentWidget(page)
        pump(300)
        shot(page, name)
        # 量一下卡片几何：第一行有几张、横向间距多少
        grid = getattr(page, "lazy_grid", None)
        if grid is None:
            f = page.findChildren(mw.LazyGrid)
            grid = f[0] if f else None
        if grid is not None:
            if getattr(grid, "_virtual", False):
                cards = [grid._cards[k] for k in sorted(grid._cards)[:12]]
                print("    virtual=True cols=%s cell_w=%s pitch=%.1f len(_cards)=%d"
                      % (getattr(grid, "_cols_now", None), getattr(grid, "_cell_w", None),
                         float(getattr(grid, "_pitch", 0) or 0), len(grid._cards)))
            else:
                cards = [grid._grid.itemAt(i).widget()
                         for i in range(min(12, grid._grid.count()))
                         if grid._grid.itemAt(i) is not None
                         and grid._grid.itemAt(i).widget() is not None]
                print("    virtual=False cols=%s loaded=%d" % (grid._cols, grid._loaded))
            xs = sorted({c.x() for c in cards if c is not None})
            print("    首行卡片 x 坐标：%s" % xs[:10])
            if len(xs) > 1:
                print("    卡片横向间距 = %s px" % (xs[1] - xs[0]))
        win.stack.removeWidget(page)
        page.setParent(None)
    except Exception as e:
        print("[失败] %s: %s: %s" % (name, type(e).__name__, e))
