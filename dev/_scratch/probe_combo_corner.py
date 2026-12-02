# -*- coding: utf-8 -*-
"""量下拉弹层「圆角外那一圈黑」到底是哪一层在画，并逐个变体验证修法。

判据（不靠肉眼、不靠合成）：`popup.grab()` 得到的是**带 alpha 的图**。
圆角外如果真透明 → 四角 alpha=0；如果被某层刷了实色 → alpha=255 且颜色很暗。

v2.1.6 只给弹层窗口设了 `WA_TranslucentBackground`，用户仍看到黑框 —— 说明**还有一层
在往整个矩形上刷底色**（最可能是全局 `QWidget{background:…}` 命中了
`QComboBoxPrivateContainer` 这个顶层 QWidget）。这里把每层的贡献分开量。
"""
import os
import sys

os.environ["LMC_NO_SPLASH"] = "1"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.chdir(os.path.join(ROOT, "src"))
TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_combo"
os.makedirs(TMP, exist_ok=True)
import applog                                                        # noqa: E402
applog.base_dir = lambda: TMP

from PySide6.QtCore import Qt                                        # noqa: E402
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame,      # noqa: E402
                               QLabel, QVBoxLayout, QWidget)
from PySide6.QtGui import QFontDatabase, QPalette                    # noqa: E402

app = QApplication(sys.argv)
for f in (r"C:/Windows/Fonts/msyh.ttc",):
    if os.path.exists(f):
        QFontDatabase.addApplicationFont(f)

import main_window as mw                                             # noqa: E402

mw.load_style(app)

SHOT = os.path.join(TMP, "shots")
os.makedirs(SHOT, exist_ok=True)


def corners(pm):
    img = pm.toImage()
    w, h = img.width(), img.height()
    pts = {"LT": (2, 2), "RT": (w - 3, 2), "LB": (2, h - 3), "RB": (w - 3, h - 3),
           "CEN": (w // 2, h // 2)}
    out = {}
    for k, (x, y) in pts.items():
        c = img.pixelColor(x, y)
        out[k] = "a=%d rgba(%d,%d,%d)" % (c.alpha(), c.red(), c.green(), c.blue())
    return out


def build(win, variant):
    combo = QComboBox(win)
    combo.addItems(["高（按原尺寸存，最清晰，占用最大）",
                    "中（推荐：卡片尺寸无损，占用小）",
                    "低（更省空间，放大略软）"])
    combo.setCurrentIndex(1)
    combo.setFixedWidth(300)
    return combo


def apply_variant(combo, variant):
    w = combo.view().window()
    if variant == 0:
        return w
    w.setAttribute(Qt.WA_TranslucentBackground, True)
    w.setAutoFillBackground(False)
    if variant >= 2:                       # + 调色板 Window 透明
        p = w.palette()
        p.setColor(QPalette.Window, Qt.transparent)
        p.setColor(QPalette.Base, Qt.transparent)
        w.setPalette(p)
    if variant >= 3:                       # + 容器自身 stylesheet
        w.setStyleSheet("background: transparent; border: none;")
    if variant >= 4:                       # + 容器内那层 QFrame 也透明
        for fr in w.findChildren(QFrame):
            fr.setStyleSheet("background: transparent; border: none;")
    return w


def run(variant, name):
    win = QWidget()
    win.setObjectName("ProbeHost")
    win.resize(520, 260)
    lay = QVBoxLayout(win)
    lay.addWidget(QLabel("测试宿主"))
    combo = build(win, variant)
    lay.addWidget(combo)
    win.show()
    app.processEvents()
    popup = apply_variant(combo, variant)
    combo.showPopup()
    for _ in range(30):
        app.processEvents()
    pm = popup.grab()
    p = os.path.join(SHOT, "v%d_%s.png" % (variant, name))
    pm.save(p)
    cs = corners(pm)
    print("[变体 %d] %-28s %dx%d  %s" % (variant, name, pm.width(), pm.height(),
                                        " ".join("%s:%s" % kv for kv in cs.items())),
          flush=True)
    combo.hidePopup()
    app.processEvents()
    win.close()
    win.deleteLater()
    app.processEvents()
    return pm


print("=== 弹层四角 alpha / 颜色（a=0 才算真透明）===", flush=True)
run(0, "baseline_无处理")
run(1, "只WA_Translucent")
run(2, "+palette透明")
run(3, "+容器stylesheet")
run(4, "+内层QFrame透明")
print("\n[图]", SHOT, flush=True)
