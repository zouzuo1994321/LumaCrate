# -*- coding: utf-8 -*-
"""0160 探针：封面预载入到底有没有让「进页面首帧就有图」（真库、离屏、只读）。

流程：
  1. 建主窗（等价于启动完成）
  2. `prefetch_wall_covers()` 排队 → 等后台解完
  3. 建「全部」页 + 预填充 → 看首帧还剩多少张要现解（理想 = 0）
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
for _f in ("C:/Windows/Fonts/msyh.ttc",):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import main_window as mw                                        # noqa: E402
import ui_hero as uh                                            # noqa: E402


def spin(ms):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


def main():
    win = mw.MainWindow()
    win.setAttribute(Qt.WA_DontShowOnScreen, True)
    win.resize(1920, 1080)
    win.show()
    spin(120)

    ld = uh.cover_loader()
    t0 = time.monotonic()
    win.prefetch_wall_covers()
    print("排队耗时 %.0f ms，待解码 %d，缓存 %d 张"
          % ((time.monotonic() - t0) * 1000.0, len(ld._waiting), len(mw._COVER_CACHE)))

    t0 = time.monotonic()
    while ld._waiting and (time.monotonic() - t0) < 20:
        spin(100)
    print("预载入完成 %.1f s，缓存 %d 张，待解码 %d"
          % (time.monotonic() - t0, len(mw._COVER_CACHE), len(ld._waiting)))

    page = win._wall_page("全部")
    win.stack.addWidget(page)
    win.stack.setCurrentWidget(page)
    t1 = time.monotonic()
    win._prime_first_screen(page)
    print("进页面预填充 %.0f ms → 首帧仍要现解 %d 张（0 = 全部命中缓存）"
          % ((time.monotonic() - t1) * 1000.0, len(ld._waiting)))


main()
