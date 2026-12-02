# -*- coding: utf-8 -*-
"""0160 探针：首屏「卡片建好」之后，封面到底多久才到齐（真库、离屏、只读）。

用户反馈「预载入好像还是没实现」：截图里第二三行还是字母占位。
这里量清楚 —— 是「预渲染没跑」，还是「卡片外壳先出来、封面还在后台解码」。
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
import ui_hero as uh                                            # noqa: E402


def pending():
    ld = uh.cover_loader()
    return len(ld._waiting)


def main():
    win = mw.MainWindow()
    win.setAttribute(Qt.WA_DontShowOnScreen, True)
    win.resize(1920, 1080)
    win.show()
    app.processEvents()

    page = win._wall_page("全部")
    win.stack.addWidget(page)
    win.stack.setCurrentWidget(page)

    t0 = time.monotonic()
    win._prime_first_screen(page)
    prime_ms = (time.monotonic() - t0) * 1000.0
    print("预填充 %.0f ms ｜ 待解码封面 %d" % (prime_ms, pending()))

    marks = (50, 100, 200, 300, 500, 800, 1200, 2000)
    t0 = time.monotonic()
    for mk in marks:
        while (time.monotonic() - t0) * 1000.0 < mk:
            app.processEvents()
            time.sleep(0.005)
        print("  +%4d ms → 待解码 %3d" % (mk, pending()))
        if pending() == 0:
            print("  封面到齐用了 %.0f ms" % ((time.monotonic() - t0) * 1000.0))
            break

    # 缓存命中后的第二次（模拟「滚回来 / 再进一次」）
    t1 = time.monotonic()
    while (time.monotonic() - t1) * 1000.0 < 600:
        app.processEvents()
        time.sleep(0.005)
    print("缓存后待解码 %d" % pending())


main()
