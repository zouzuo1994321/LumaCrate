# -*- coding: utf-8 -*-
"""出图验证 v2.1.6 的两处下拉框修正：
  A. 收起的 QComboBox 右侧有没有向下小三角（QSS ::down-arrow）；
  B. 弹开的下拉列表圆角外是不是还黑（uiwin.polish_combo 的透明化）。

为什么必须上真机（不能离屏）：弹层是**独立的顶层 Popup 窗口**，
离屏 grab 主窗根本抓不到它；只能让它真的弹在桌面上，再 `grabWindow(0)` 抓屏。
"""
import os
import shutil
import sys
import time

ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_combo_probe"
OUT = r"C:/Users/zouzu/AppData/Local/Temp/lmc_shots_combo"

sys.path.insert(0, os.path.join(ROOT, "src"))
os.makedirs(TMP, exist_ok=True)
os.makedirs(OUT, exist_ok=True)
os.environ["LMC_CONFIG"] = os.path.join(TMP, "settings.json")

from PySide6.QtCore import Qt, QTimer                      # noqa: E402
from PySide6.QtWidgets import (QApplication, QComboBox,     # noqa: E402
                               QLabel, QVBoxLayout, QWidget)

import main_window as mw                                    # noqa: E402

app = QApplication(sys.argv)
mw.load_style(app)

w = QWidget()
w.setWindowTitle("combo probe")
w.setWindowFlag(Qt.WindowStaysOnTopHint, True)
v = QVBoxLayout(w)
v.setContentsMargins(18, 16, 18, 16)
v.setSpacing(8)
lb = QLabel("画像时间衰减"); lb.setStyleSheet("color:#d4d4d8;font-size:12px;")
v.addWidget(lb)
cb1 = QComboBox()
for t in ("180 天半衰期（推荐）", "90 天半衰期", "365 天半衰期", "730 天半衰期"):
    cb1.addItem(t)
v.addWidget(cb1)
lb2 = QLabel("缩略图质量"); lb2.setStyleSheet("color:#d4d4d8;font-size:12px;")
v.addWidget(lb2)
cb2 = QComboBox()
for t in ("高", "中", "低"):
    cb2.addItem(t)
v.addWidget(cb2)
w.resize(380, 210)
w.move(300, 260)
w.show()
w.raise_()
w.activateWindow()


def grab(name, pad_bottom=0):
    scr = app.primaryScreen()
    pm = scr.grabWindow(0)
    g = w.frameGeometry()
    dpr = pm.width() / float(scr.geometry().width()) if scr.geometry().width() else 1.0
    x0 = int(g.x() * dpr)
    y0 = int(g.y() * dpr)
    x1 = int((g.x() + g.width()) * dpr)
    y1 = int((g.y() + g.height() + pad_bottom) * dpr)
    x0, y0 = max(0, x0 - 12), max(0, y0 - 12)
    sub = pm.copy(x0, y0, x1 - x0 + 24, y1 - y0 + 12)
    p = os.path.join(OUT, name)
    sub.save(p)
    print("saved", p, sub.width(), "x", sub.height(), flush=True)


def step1():
    grab("01_closed.png")
    cb1.showPopup()          # ★ 触发 app 级过滤器 → 弹层透明
    QTimer.singleShot(600, step2)


def step2():
    grab("02_open.png", pad_bottom=220)
    cb1.hidePopup()
    QTimer.singleShot(300, step3)


def step3():
    w.grab().save(os.path.join(OUT, "03_widget_only.png"))
    print("done", flush=True)
    app.quit()


QTimer.singleShot(700, step1)
app.exec()
