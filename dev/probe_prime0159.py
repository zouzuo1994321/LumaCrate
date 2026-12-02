# -*- coding: utf-8 -*-
"""0159 探针：切页「首屏预填充」到底花多少毫秒 / 建了几张卡（真库、离屏、只读）。

背景：真机第二版验收才看清 —— 启动页是「首页」，没有网格；用户说的「首屏延迟」
发生在他点「全部」/ 媒体库的那一刻。`go()` 里加了同步补批（`_prime_first_screen`），
这里量一下它的代价与收益，顺便确认它没有把整页都建完（那才是卡死）。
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


def main():
    win = mw.MainWindow()
    win.setAttribute(Qt.WA_DontShowOnScreen, True)
    win.resize(1920, 1080)
    win.show()
    app.processEvents()

    for title in ("全部", "最近添加"):
        t0 = time.monotonic()
        try:
            page = win._wall_page(title)
        except Exception as e:
            print("[%s] 建页失败：%s: %s" % (title, type(e).__name__, e))
            continue
        build_ms = (time.monotonic() - t0) * 1000.0
        win.stack.addWidget(page)
        win.stack.setCurrentWidget(page)
        grid = getattr(page, "lazy_grid", None)
        if grid is None:
            _f = page.findChildren(mw.LazyGrid)
            grid = _f[0] if _f else None
        if grid is None:
            print("[%s] 没有网格（页面类型 %s）" % (title, type(page).__name__))
            continue
        before = grid._loaded
        print("         virtual=%s batch=%s cols=%s viewport=%s scrollbar=%s"
              % (getattr(grid, "_virtual", None), getattr(grid, "batch", None),
                 getattr(grid, "_cols", None), getattr(grid, "_viewport", None) is not None,
                 getattr(grid, "_scrollbar", None) is not None))
        t1 = time.monotonic()
        win._prime_first_screen(page)
        prime_ms = (time.monotonic() - t1) * 1000.0
        print("[%s] 建页 %.0f ms ｜ 预填充 %.0f ms ｜ 卡片 %d → %d（共 %d）"
              % (title, build_ms, prime_ms, before, grid._loaded, grid._total))
        # 预填充之后再来一批要多久（说明「剩下的交给事件循环」没被吃掉）
        t2 = time.monotonic()
        app.processEvents()
        print("         processEvents 一趟 %.0f ms" % ((time.monotonic() - t2) * 1000.0))
        win.stack.removeWidget(page)
        page.setParent(None)


main()
