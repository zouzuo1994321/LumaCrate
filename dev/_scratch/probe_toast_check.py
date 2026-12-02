# -*- coding: utf-8 -*-
"""隔离排查冒烟里那条「临时消息显示在右下且不覆盖版权」为什么红。
复刻 smoke_v1430.py 的 300~335 行，逐条件打印。
"""
import os
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

TMP = tempfile.mkdtemp(prefix="lmc_probe_toast_")
os.makedirs(os.path.join(TMP, "index_data", "logs"), exist_ok=True)

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase
from PySide6.QtCore import Qt

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db
import config as cfg
import applog

db.db_path = lambda: os.path.join(TMP, "index_data", "media_center.db")
cfg.config_path = lambda: os.path.join(TMP, "settings.json")
cfg._SETTINGS = None
applog.base_dir = lambda: TMP
db.init_db()

import version as VER
import main_window as mw

win = mw.MainWindow()
# 复刻 smoke_v1430.py 的 310~313 行（差异点就在这两句）
win.setAttribute(Qt.WA_DontShowOnScreen, True)
win.resize(1920, 1080)
win.show()
app.processEvents()

win._toast("测试临时消息", 1500)
app.processEvents()

print("FULL_VERSION      =", repr(VER.FULL_VERSION))
print("toast isVisible   =", win._toast_lbl.isVisible())
print("toast text        =", repr(win._toast_lbl.text()))
print("footer text       =", repr(win._footer_lbl.text()))
print("footer 含版本      =", VER.FULL_VERSION in win._footer_lbl.text())
print("三条件            =",
      win._toast_lbl.isVisible() and win._toast_lbl.text() == "测试临时消息"
      and VER.FULL_VERSION in win._footer_lbl.text())
print("toast geoms       =", win._toast_lbl.geometry())
print("footer geoms      =", win._footer_lbl.geometry())
