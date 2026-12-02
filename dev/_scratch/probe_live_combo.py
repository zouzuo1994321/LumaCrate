# -*- coding: utf-8 -*-
"""真桌面验收：工具窗里真实下拉框弹层的圆角外颜色（now polish_combo 已是 no-op）。

判据：圆角外应透出**工具窗页面底色**（深灰），弹层本体是略亮的半透明深色；
      若角上/本体是**纯黑(0,0,0)** 则说明还有东西把窗口表面涂黑了。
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
from PySide6.QtWidgets import QApplication, QComboBox                # noqa: E402

app = QApplication(sys.argv)
QFontDatabase.addApplicationFont("C:/Windows/Fonts/msyh.ttc")

import database as db                                                # noqa: E402
import config as cfg                                                 # noqa: E402
import tempfile

TMP = tempfile.mkdtemp(prefix="lmc_live_combo_")
db.db_path = lambda: os.path.join(TMP, "index_data", "media_center.db")
cfg.config_path = lambda: os.path.join(TMP, "settings.json")
cfg._SETTINGS = None
db.init_db()

from main_window import MainWindow, load_style                       # noqa: E402
from ui_settings import SettingsDialog                               # noqa: E402

load_style(app)

win = MainWindow()
win.resize(1500, 900)
win.show()
for _ in range(30):
    app.processEvents()

dlg = SettingsDialog(win)
dlg.resize(1320, 960)
dlg.move(60, 40)
dlg.show()
for _ in range(40):
    app.processEvents()

dlg._show("智能推荐")
for _ in range(30):
    app.processEvents()
# 打开展开态，确保「画像时间衰减」下拉框在视口内
try:
    dlg.b_adv.click()
    for _ in range(20):
        app.processEvents()
except Exception:
    pass

cb = getattr(dlg, "cb_half", None)
if cb is None:
    print("!! 没找到 cb_half")
    raise SystemExit(1)
cb.setFocus()
for _ in range(10):
    app.processEvents()
cb.showPopup()
for _ in range(80):
    app.processEvents()

w = cb.view().window()
g = w.frameGeometry()
pad = 70
img = QGuiApplication.primaryScreen().grabWindow(
    0, g.x() - pad, g.y() - pad, g.width() + pad * 2, g.height() + pad * 2).toImage()
p = os.path.join(OUT, "live_combo_corner.png")
img.save(p)
print("gap: popup=%dx%d @(%d,%d) -> %s" % (g.width(), g.height(), g.x(), g.y(), p))
print("可见顶层：%s" % [(type(x).__name__, x.width(), x.height()) for x in app.topLevelWidgets()
                   if x.isVisible()])
print("PROBE_DONE")
