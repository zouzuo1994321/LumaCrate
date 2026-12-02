# -*- coding: utf-8 -*-
"""拆解「文件夹」页 1.4 秒花在哪。只读真库。"""
import os
import sys
import time
import traceback

os.environ["LMC_NO_SYSMON"] = "1"
os.environ["LMC_NO_SPLASH"] = "1"

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
os.chdir(SRC)

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase

app = QApplication([])
for _f in (r"C:/Windows/Fonts/msyh.ttc", r"C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db
import main_window as mw
import config as cfg

db.init_db()
mw.load_style(app)

T = []


def wrap(obj, name, tag):
    fn = getattr(obj, name)

    def f(*a, **kw):
        t = time.monotonic()
        try:
            return fn(*a, **kw)
        finally:
            T.append((tag, (time.monotonic() - t) * 1000.0))
    setattr(obj, name, f)


wrap(db, "libraries", "db.libraries")
wrap(db, "library_counts", "db.library_counts")
wrap(db, "folder_stats", "db.folder_stats")
wrap(cfg, "get_settings", "cfg.get_settings")
_isdir = os.path.isdir


def isdir(p):
    t = time.monotonic()
    try:
        return _isdir(p)
    finally:
        T.append(("os.path.isdir", (time.monotonic() - t) * 1000.0))


mw.os.path.isdir = isdir

_FC = mw.FolderCard.__init__


def fc_init(self, *a, **kw):
    t = time.monotonic()
    try:
        return _FC(self, *a, **kw)
    finally:
        T.append(("FolderCard()", (time.monotonic() - t) * 1000.0))


mw.FolderCard.__init__ = fc_init

win = mw.MainWindow(logo_path=None)
win.resize(1920, 1080)
win.show()
for _ in range(40):
    app.processEvents()
    time.sleep(0.01)

# 先逛别的页，模拟真实顺序（sqlite/字体缓存都热了）
T.clear()
t = time.monotonic()
page = win._view_folders()
total = (time.monotonic() - t) * 1000.0
for _ in range(20):
    app.processEvents()
print("_view_folders 总计 %.0fms（另加 20 次 processEvents）" % total)

agg = {}
for tag, ms in T:
    a = agg.setdefault(tag, [0, 0.0])
    a[0] += 1
    a[1] += ms
print("--- 分项 ---")
for tag, (n, ms) in sorted(agg.items(), key=lambda x: -x[1][1]):
    print("  %-18s n=%-3d 合计 %7.1fms  平均 %6.2fms" % (tag, n, ms, ms / n))
print("--- 明细（>1ms）---")
for tag, ms in T:
    if ms > 1.0:
        print("  %-18s %7.2fms" % (tag, ms))
