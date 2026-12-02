# -*- coding: utf-8 -*-
"""真窗口（不套 offscreen）复刻录屏：切到媒体库时冒出来的那个小窗到底是谁。

为什么必须真窗口：`setWindowFlags` / `show()` 在 offscreen 平台下的行为与真机不同 ——
离屏探针里一个多余可见窗口都看不到，但真机上每切一次页就冒一个 100×80 的小窗
（带原生标题栏 + 灰白客户区）。所以这里用真平台跑，逐个打印**可见**的顶层控件。
"""
import os
import sys

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.chdir(os.path.join(ROOT, "src"))

from PySide6.QtWidgets import QApplication, QPushButton, QWidget     # noqa: E402
from PySide6.QtGui import QFontDatabase                              # noqa: E402
from PySide6.QtCore import Qt                                        # noqa: E402

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc",):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db                                                # noqa: E402
import main_window as mw                                             # noqa: E402

db.init_db()
mw.load_style(app)

win = mw.MainWindow()
win.resize(1600, 900)
win.show()
for _ in range(30):
    app.processEvents()


def dump(label):
    rows = []
    for w in app.topLevelWidgets():
        try:
            if not w.isVisible():
                continue
            rows.append((type(w).__name__, w.objectName(), "%dx%d" % (w.width(), w.height()),
                         "parent=%s" % (type(w.parent()).__name__ if w.parent() else "None"),
                         "flags=%#x" % int(w.windowType())))
        except Exception:
            pass
    print("[%s] 可见顶层 = %d" % (label, len(rows)))
    for r in rows:
        print("    ", r)
    return rows


dump("基线")
for name in ("Javlibrary", "全部", "Javlibrary"):
    hit = None
    for b in win.sidebar.findChildren(QPushButton):
        if name in b.text():
            hit = b
            break
    if hit is None:
        print("  !! 侧栏没找到", name)
        continue
    hit.click()
    for _ in range(60):
        app.processEvents()
    dump("点击 " + name)

print("PROBE_REAL_DONE")
