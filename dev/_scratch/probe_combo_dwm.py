# -*- coding: utf-8 -*-
"""真桌面实测「下拉弹层圆角外黑框」：三种做法 A/B/C 各量一次像素。

为什么要真桌面：`popup.grab()` 拿不到窗口表面（四角恒 alpha=0），离屏平台也不合成 DWM
投影 —— 只有 `QScreen.grabWindow(0, …)` 量真实屏幕像素才算数。

三个变体（每个都用**自己的** combo，互不干扰）：
  A 不处理                     —— 对照组：圆角外应该露出容器底色/黑
  B 只设属性（v2.1.7 的交付做法）—— 期望：角上看穿到页面
  C 属性 + 改 windowFlags       —— v2.1.7 早期的做法。**只量不带**：
                                   它会把这个「窗口化子控件」重新落成普通顶层窗口，
                                   屏幕上会多一个 100×50 的空窗（用户录屏里那个）

判据：corner 更接近 out（页面底色）而不是 body（弹层底色）→ 角上真透明。
"""
import os
import sys

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.chdir(os.path.join(ROOT, "src"))

from PySide6.QtCore import Qt                                        # noqa: E402
from PySide6.QtGui import QFontDatabase, QGuiApplication             # noqa: E402
from PySide6.QtWidgets import (QApplication, QComboBox, QWidget,     # noqa: E402
                               QVBoxLayout, QLabel)

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc",):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import main_window as mw                                            # noqa: E402
import uiwin                                                        # noqa: E402

mw.load_style(app)
# 关掉自动 polish，本探针自己决定每个 combo 用哪个变体
uiwin.polish_combo = lambda c: None


def log(s):
    print(s, flush=True)


class Host(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("combo-corner-probe")
        self.resize(560, 300)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet("background:#18181b;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(40, 30, 40, 30)
        lay.addWidget(QLabel("A / B / C 三个下拉框，逐个弹开量像素"))
        self.combos = {}
        for tag in ("A", "B", "C"):
            cb = QComboBox()
            for i in range(6):
                cb.addItem("%s · 选项 %d（把弹层撑够高）" % (tag, i), i)
            lay.addWidget(cb)
            self.combos[tag] = cb


host = Host()
host.move(300, 220)
host.show()
for _ in range(40):
    app.processEvents()


def cfg(tag):
    cb = host.combos[tag]
    w = cb.view().window()
    if tag == "A":
        w.setAttribute(Qt.WA_TranslucentBackground, False)
        w.setStyleSheet("")
    elif tag == "B":
        w.setAttribute(Qt.WA_TranslucentBackground, True)
        w.setAutoFillBackground(False)
        w.setStyleSheet("background: transparent; border: none;")
    elif tag == "C":
        w.setWindowFlags(w.windowFlags() | Qt.FramelessWindowHint
                         | Qt.NoDropShadowWindowHint)
        w.setAttribute(Qt.WA_TranslucentBackground, True)
        w.setAutoFillBackground(False)
        w.setStyleSheet("background: transparent; border: none;")
    return w


popups = {t: cfg(t) for t in ("A", "B", "C")}
for _ in range(20):
    app.processEvents()

log("可见顶层控件：")
for w in app.topLevelWidgets():
    if w.isVisible():
        log("    %s %dx%d parent=%s" % (type(w).__name__, w.width(), w.height(),
                                        type(w.parent()).__name__ if w.parent() else "None"))


def shot(x, y, w, h):
    return QGuiApplication.primaryScreen().grabWindow(0, int(x), int(y), int(w), int(h)).toImage()


def lum(img, x, y):
    dpr = img.devicePixelRatio() or 1.0
    xi = max(0, min(img.width() - 1, int(round(x * dpr))))
    yi = max(0, min(img.height() - 1, int(round(y * dpr))))
    c = img.pixelColor(xi, yi)
    return 0.2126 * c.red() + 0.7152 * c.green() + 0.0722 * c.blue()


def measure(tag):
    cb = host.combos[tag]
    cb.showPopup()
    for _ in range(50):
        app.processEvents()
    w = popups[tag]
    g = w.frameGeometry()
    pad = 30
    img = shot(g.x() - pad, g.y() - pad, g.width() + pad * 2, g.height() + pad * 2)
    body = lum(img, pad + g.width() / 2, pad + g.height() / 2)
    corner = lum(img, pad + 3, pad + 3)
    out = lum(img, pad - 12, pad + g.height() / 2)
    shadow = lum(img, pad - 4, pad + g.height() / 2)
    to_out, to_body = abs(corner - out), abs(corner - body)
    verdict = "角上真透明" if to_out < to_body else "角上仍是实心/暗块"
    log("[%s] popup=%dx%d body=%.1f corner=%.1f out=%.1f 边外4px=%.1f"
        % (tag, g.width(), g.height(), body, corner, out, shadow))
    log("     |corner-out|=%.1f |corner-body|=%.1f → %s（投影深 %.1f）"
        % (to_out, to_body, verdict, out - shadow))
    cb.hidePopup()
    for _ in range(20):
        app.processEvents()
    return verdict


for t in ("A", "B", "C"):
    try:
        measure(t)
    except Exception as e:
        log("[%s] 量失败: %s: %s" % (t, type(e).__name__, e))

log("\n可见顶层控件（量完之后）：")
for w in app.topLevelWidgets():
    if w.isVisible():
        log("    %s %dx%d parent=%s" % (type(w).__name__, w.width(), w.height(),
                                        type(w.parent()).__name__ if w.parent() else "None"))
print("PROBE_DONE")
