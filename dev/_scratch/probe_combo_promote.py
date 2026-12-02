# -*- coding: utf-8 -*-
"""定位 v2.1.7 新增的「一堆小窗口」：`uiwin.polish_combo` 里的 `setWindowFlags` 会不会
把**子控件**提升成顶层窗口。

线索：`QWidget.window()` 的语义是「最近的一个 isWindow() 祖先」——
  · 正常情况：`combo.view()` 的父是 Qt 内部的 `QComboBoxPrivateContainer`（Qt::Popup，
    本身就是窗口）→ `window()` 返回它，`setWindowFlags` 只是给它换旗标，无害；
  · 但如果某个 combo 的弹层容器**还没建出来**（或视图被直接挂在 combo 下），
    `window()` 就会返回**外层对话框/主窗**，甚至返回视图自己 ——
    对**子控件**调 `setWindowFlags` 会让它**变成顶层窗口**（Windows 立刻给它配一个
    标题栏 + `_q_titlebar`），屏幕上就是「一堆只有图标、没有内容的小窗」。

本探针把每个 combo 的 `view().window()` 都打印出来，并在建/显示页面前后统计
「顶层控件里那些 parent 不为空的」（= 被提升的子控件，正常应为 0）。
"""
import os
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
os.environ["LMC_NO_SPLASH"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

from PySide6.QtWidgets import QApplication, QComboBox, QWidget   # noqa: E402
from PySide6.QtGui import QFontDatabase                          # noqa: E402
from PySide6.QtCore import Qt                                    # noqa: E402

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc",):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db                                            # noqa: E402
import config as cfg                                             # noqa: E402

TMP = tempfile.mkdtemp(prefix="lmc_probe_promote_")
db.db_path = lambda: os.path.join(TMP, "index_data", "media_center.db")
cfg.config_path = lambda: os.path.join(TMP, "settings.json")
cfg._SETTINGS = None
db.init_db()

from main_window import MainWindow, load_style                   # noqa: E402
from ui_settings import SettingsDialog                           # noqa: E402

load_style(app)


def promoted():
    """顶层控件里 parent 不为空 / 是 QListView 的 —— 正常应该一个都没有。"""
    out = []
    for w in app.topLevelWidgets():
        try:
            if w.parent() is not None:
                out.append(("CHILD", type(w).__name__, w.objectName(),
                            "%dx%d" % (w.width(), w.height()),
                            type(w.parent()).__name__))
            elif isinstance(w, QWidget) and w.metaObject().className().startswith("QComboBox"):
                out.append(("COMBO?", type(w).__name__, w.objectName(),
                            "%dx%d" % (w.width(), w.height()), "-"))
        except Exception:
            pass
    return out


win = MainWindow()
win.setAttribute(Qt.WA_DontShowOnScreen, True)
win.resize(1920, 1080)
win.show()
for _ in range(10):
    app.processEvents()

print("[基线] 顶层控件 %d 个，其中被提升的 %d 个" % (len(app.topLevelWidgets()), len(promoted())))
for row in promoted()[:10]:
    print("   ", row)

dlg = SettingsDialog(win)
dlg.setAttribute(Qt.WA_DontShowOnScreen, True)
dlg.resize(1320, 960)
dlg.show()
for _ in range(15):
    app.processEvents()
print("[建完工具窗] 顶层 %d 个，被提升 %d 个" % (len(app.topLevelWidgets()), len(promoted())))
for row in promoted()[:12]:
    print("   ", row)

print("\n[逐 combo 检查] `view().window()` 到底返回谁 ——")
bad = 0
for c in dlg.findChildren(QComboBox):
    try:
        v = c.view()
        w = v.window() if v is not None else None
    except Exception as e:
        print("   !! 取 view 失败:", e)
        continue
    if w is None:
        print("   combo: window() = None")
        continue
    cls = type(w).__name__
    is_popup = cls.startswith("QComboBoxPrivateContainer")
    flag = "ok" if is_popup else "★ 不是弹层容器！"
    if not is_popup:
        bad += 1
    print("   combo=%-16s parent=%-14s → window=%-26s isWindow=%s %s"
          % (c.objectName() or type(c).__name__, type(c.parent()).__name__,
             cls, w.isWindow(), flag))

print("\n[结论] 非弹层容器的 combo 数量 = %d" % bad)
for pg in ("智能推荐", "重复检测", "服务管理", "日志中心", "演员刮削"):
    try:
        dlg._show(pg)
    except Exception as e:
        print("   _show(%s) 失败: %s" % (pg, e))
        continue
    for _ in range(10):
        app.processEvents()
    p = promoted()
    print("[%s] 顶层 %d 个，被提升 %d 个" % (pg, len(app.topLevelWidgets()), len(p)))
    for row in p[:8]:
        print("   ", row)

print("PROBE_DONE")
