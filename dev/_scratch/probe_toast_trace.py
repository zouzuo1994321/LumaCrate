# -*- coding: utf-8 -*-
"""给 _show_toast / _clear_toast 打 logging 包装，看是谁把消息抹掉的。"""
import os
import sys
import tempfile
import time
import traceback

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

TMP = tempfile.mkdtemp(prefix="lmc_probe_toast_trace_")
os.makedirs(os.path.join(TMP, "index_data", "logs"), exist_ok=True)

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase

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

import main_window as mw

LOG = []


def wrap(cls, name):
    orig = getattr(cls, name)

    def inner(self, *a, **k):
        frames = []
        f = sys._getframe(1)
        for _ in range(4):
            if f is None:
                break
            frames.append("%s:%s" % (os.path.basename(f.f_code.co_filename), f.f_lineno))
            f = f.f_back
        LOG.append("%s%s  <- %s" % (name, a, " | ".join(frames)))
        return orig(self, *a, **k)

    setattr(cls, name, inner)


wrap(mw.MainWindow, "_show_toast")
wrap(mw.MainWindow, "_clear_toast")

win = mw.MainWindow()
win.show()
app.processEvents()
print("A 建窗后:", repr(win._toast_lbl.text()), "timer", win._toast_timer.isActive())

LOG.clear()
win._toast("旧消息", 800)
print("B emit 后(同线程=直连应先跑):", repr(win._toast_lbl.text()),
      "timer", win._toast_timer.isActive())
app.processEvents()
print("C processEvents 后:", repr(win._toast_lbl.text()), "timer", win._toast_timer.isActive())
print("\n调用链:")
for x in LOG:
    print("  ", x)
