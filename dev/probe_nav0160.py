# -*- coding: utf-8 -*-
"""0160 探针：「导航菜单」行里开关到底被裁了多少（离屏、临时库）。

用户反馈：压缩行高之后「后面开关按钮就显示不全了」。这里直接量
行控件 / 开关的几何与列表可视宽度，看是「控件比行宽」还是「行比列表宽」。
"""
import os
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

TMP = tempfile.mkdtemp(prefix="lmc_probe_nav_")
os.makedirs(os.path.join(TMP, "index_data", "logs"), exist_ok=True)

from PySide6.QtWidgets import QApplication                      # noqa: E402
from PySide6.QtGui import QFontDatabase                          # noqa: E402
from PySide6.QtCore import Qt                                    # noqa: E402

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db                                           # noqa: E402
import config as cfg                                            # noqa: E402
import applog                                                   # noqa: E402

db.db_path = lambda: os.path.join(TMP, "index_data", "media_center.db")
cfg.config_path = lambda: os.path.join(TMP, "settings.json")
cfg._SETTINGS = None
applog.base_dir = lambda: TMP
db.init_db()

import ui_settings as uis                                       # noqa: E402
import main_window as mw                                        # noqa: E402


def main():
    qss = mw.render_style(cfg.get_settings().appearance)
    app.setStyleSheet(qss)
    dlg = uis.SettingsDialog(None)
    dlg.resize(int(os.environ.get("W","1320")), 960)
    dlg.show()
    app.processEvents()

    # 切到「个性化设置」（导航是按钮，唯一入口是 _show）
    dlg._show("个性化设置")
    app.processEvents()

    lst = dlg.nav_list
    print("列表 geometry=%s viewport=%d 内容宽=%d vbar=%s" %
          (lst.geometry().getRect(), lst.viewport().width(),
           lst.sizeHintForColumn(0), lst.verticalScrollBar().isVisible()))
    print("列表 item padding / 样式：", lst.styleSheet()[:40] or "(无)")
    rows = 0
    for i in range(lst.count()):
        it = lst.item(i)
        w = lst.itemWidget(it)
        if w is None:
            continue
        rows += 1
        rect = lst.visualItemRect(it)
        sw = None
        for c in w.findChildren(uis.ToggleSwitch):
            sw = c
        info = "行%d item=%s 行控件=%s" % (i, rect.getRect(), w.geometry().getRect())
        if sw is not None:
            g = sw.geometry()
            right_in_row = g.x() + g.width()
            info += " 开关=%s 右缘=%d/%d %s" % (
                g.getRect(), right_in_row, w.width(),
                "★超出" if right_in_row > w.width() else "ok")
        if i < 3 or i == lst.count() - 1:
            print(info)
    print("vbar 可见=%s 行数=%d" % (lst.verticalScrollBar().isVisible(), rows))
    print("行数=%d  行控件 right 与列表可视右边距：" % rows,
          lst.viewport().width() - (lst.itemWidget(lst.item(0)).width() +
                                    lst.itemWidget(lst.item(0)).x()))


main()
