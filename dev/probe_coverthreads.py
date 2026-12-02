# -*- coding: utf-8 -*-
"""0160 探针：封面解码线程数对「首屏封面到齐」的影响（真库、离屏、只读。

用法：LMC_THREADS=6 python probe_coverthreads.py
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

THREADS = int(os.environ.get("LMC_THREADS", "6"))

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc",):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import main_window as mw                                        # noqa: E402
import ui_hero as uh                                            # noqa: E402

uh._COVER_THREADS = THREADS          # 必须在 cover_loader() 首次创建之前改

win = mw.MainWindow()
win.setAttribute(Qt.WA_DontShowOnScreen, True)
win.resize(1920, 1080)
win.show()
app.processEvents()

page = win._wall_page("全部")
win.stack.addWidget(page)
win.stack.setCurrentWidget(page)
win._prime_first_screen(page)

ld = uh.cover_loader()
print("threads=%d 起手待解码=%d" % (ld.pool.maxThreadCount(), len(ld._waiting)))
t0 = time.monotonic()
hit = None
while (time.monotonic() - t0) * 1000.0 < 8000:
    app.processEvents()
    time.sleep(0.005)
    if len(ld._waiting) <= 6 and hit is None:
        hit = (time.monotonic() - t0) * 1000.0
    if not ld._waiting:
        break
print("threads=%d 全部到齐 %.0f ms（剩 6 张 %.0f ms）"
      % (THREADS, (time.monotonic() - t0) * 1000.0, hit or -1))
