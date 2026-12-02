# -*- coding: utf-8 -*-
"""真桌面截图对比：下拉弹层圆角外到底是什么颜色。

一次只开一个变体、**上一个弹层彻底关掉再开下一个**，每个变体存一张局部截图
（弹层 + 四周 60px 留白），肉眼对比：
  A 不处理 / B 只设属性（交付做法）/ C 属性 + 改旗标（会多出空窗，仅作对照）
"""
import os
import sys

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.chdir(os.path.join(ROOT, "src"))
OUT = r"C:/Users/zouzu/AppData/Local/Temp/v217fix"
os.makedirs(OUT, exist_ok=True)

from PySide6.QtCore import Qt                                        # noqa: E402
from PySide6.QtGui import QFontDatabase, QGuiApplication             # noqa: E402
from PySide6.QtWidgets import (QApplication, QComboBox, QWidget,     # noqa: E402
                               QVBoxLayout, QLabel)

app = QApplication(sys.argv)
QFontDatabase.addApplicationFont("C:/Windows/Fonts/msyh.ttc")

import main_window as mw                                            # noqa: E402
import uiwin                                                        # noqa: E402

mw.load_style(app)
uiwin.polish_combo = lambda c: None          # 本探针自己控

VARIANT = sys.argv[1] if len(sys.argv) > 1 else "B"


class Host(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("corner-%s" % VARIANT)
        self.resize(620, 380)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet("background:#2b6cb0;")     # 亮蓝底：黑角一眼可见
        lay = QVBoxLayout(self)
        lay.setContentsMargins(40, 30, 40, 30)
        lay.addWidget(QLabel("背景是亮蓝色，圆角外若发黑一眼就能看出来"))
        self.cb = QComboBox()
        for i in range(6):
            self.cb.addItem("选项 %d —— 把弹层撑到足够高" % i, i)
        lay.addWidget(self.cb)
        lay.addStretch(1)


host = Host()
host.move(320, 200)
host.show()
for _ in range(60):
    app.processEvents()

w = host.cb.view().window()
if VARIANT == "A":
    w.setAttribute(Qt.WA_TranslucentBackground, False)
    w.setStyleSheet("")
elif VARIANT == "B":
    w.setAttribute(Qt.WA_TranslucentBackground, True)
    w.setAutoFillBackground(False)
    w.setStyleSheet("background: transparent; border: none;")
elif VARIANT == "C":
    w.setWindowFlags(w.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
    w.setAttribute(Qt.WA_TranslucentBackground, True)
    w.setAutoFillBackground(False)
    w.setStyleSheet("background: transparent; border: none;")
for _ in range(20):
    app.processEvents()

host.cb.showPopup()
for _ in range(80):
    app.processEvents()

g = w.frameGeometry()
pad = 60
img = QGuiApplication.primaryScreen().grabWindow(
    0, g.x() - pad, g.y() - pad, g.width() + pad * 2, g.height() + pad * 2).toImage()
path = os.path.join(OUT, "corner_%s.png" % VARIANT)
img.save(path)
print("[%s] popup=%dx%d @(%d,%d) -> %s" % (VARIANT, g.width(), g.height(), g.x(), g.y(), path))
print("[%s] 可见顶层：%s" % (VARIANT, [(type(x).__name__, x.width(), x.height(),
                                   type(x.parent()).__name__ if x.parent() else None)
                                  for x in app.topLevelWidgets() if x.isVisible()]))
print("PROBE_DONE")
