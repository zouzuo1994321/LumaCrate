# -*- coding: utf-8 -*-
"""v2.1.5 预览图：工具 → 服务管理（缩略图缓存 / 全文索引）与 智能推荐（算法增强）。

输出到 dev/screenshots/v215_*.png（alpha 已合成到面板底色，不是透明底图）。
"""
import os
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

from PySide6.QtCore import Qt                       # noqa: E402
from PySide6.QtGui import QColor, QFontDatabase, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication          # noqa: E402

app = QApplication(sys.argv)
for f in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(f):
        QFontDatabase.addApplicationFont(f)

import config as cfg      # noqa: E402
import ui_settings as uis  # noqa: E402
import main_window as mw   # noqa: E402

mw.load_style(app)
mw.render_style({"accent": "#e4587c"})
# 用临时 settings.json（不会写坏真实配置）；缩略图缓存目录也跟着落到临时目录
import shutil
TMP = r"C:/Users/zouzu/AppData/Local/Temp/v215render"
shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(os.path.join(TMP, "index_data", "logs"), exist_ok=True)
shutil.copyfile(os.path.join(ROOT, "settings.json"), os.path.join(TMP, "settings.json"))
cfg.config_path = lambda: os.path.join(TMP, "settings.json")
cfg._SETTINGS = None
dlg = uis.SettingsDialog(None)

OUT = os.path.join(ROOT, "dev", "screenshots")
os.makedirs(OUT, exist_ok=True)


def shot(page, name, bg="#18181b", max_h=1500):
    page.setAttribute(Qt.WA_StyledBackground, True)
    page.resize(1080, 0)
    page.adjustSize()
    h = min(max_h, max(page.sizeHint().height(), 300))
    page.resize(1080, h)
    page.show()
    app.processEvents()
    pm: QPixmap = page.grab()
    from PySide6.QtGui import QImage, QPainter
    img = QImage(pm.size(), QImage.Format_RGB32)
    img.fill(QColor(bg))
    p = QPainter(img)
    p.drawPixmap(0, 0, pm)
    p.end()
    p2 = os.path.join(OUT, name)
    img.save(p2, "PNG")
    print("saved", name, img.width(), "x", img.height())


shot(dlg._build_service(), "v215_service.png")
shot(dlg._build_smart(), "v215_smart.png")
print("done")
