# -*- coding: utf-8 -*-
"""量真机侧栏导航的客户区坐标（给 live_0163 用）。

离屏建 `MainWindow`、1920×1080、`show()` 之后按 `objectName == "Nav"` 取全部导航按钮
（包括媒体库行，它们也是 `QPushButton#Nav`），打印「文字 → 客户区中心 y」。

⚠ 必须 `show()`：只 `resize()` 时 `mapTo()` 全返 0。
⚠ 客户区原点要减掉窗口 frame（真机 live 脚本统一用 `left+8, top+31`），
   所以这里同时给出「相对 `win.mapToGlobal((0,0))`」与相对窗口左上角两种 y。
"""
import os
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
os.environ["LMC_NO_SPLASH"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

import tempfile
TMP = tempfile.mkdtemp(prefix="lmc_nav_")
os.makedirs(os.path.join(TMP, "index_data", "logs"), exist_ok=True)

from PySide6.QtWidgets import (QApplication, QPushButton)
from PySide6.QtGui import QFontDatabase
from PySide6.QtCore import Qt

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc",):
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

import main_window as mw
try:
    mw.load_style(app)
except Exception as _e:
    print("[警告] load_style 失败:", _e)

win = mw.MainWindow()
win.resize(1920, 1080)
win.show()
for _ in range(30):
    app.processEvents()

origin = win.mapToGlobal(win.rect().topLeft())
print("[窗口] size=%dx%d 屏幕原点=(%d,%d)"
      % (win.width(), win.height(), origin.x(), origin.y()))
print("[提示] 真机客户区原点 = 窗口 left+8 / top+31，所以 live 里用 (y_client) 即可")

btns = [b for b in win.findChildren(QPushButton) if b.objectName() == "Nav" and b.isVisible()]
rows = []
for b in btns:
    p = b.mapTo(win, b.rect().center())
    rows.append((p.y(), b.text()))
rows.sort()
for y, t in rows:
    print("  y=%4d  %s" % (y, t))
print("共 %d 个导航按钮" % len(rows))

sys.stdout.flush()
os._exit(0)
