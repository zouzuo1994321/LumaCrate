# -*- coding: utf-8 -*-
"""拆解 PosterCard 构建耗时，找出 4.5ms/张 花在哪。"""
import os
import sys
import tempfile
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

from PySide6.QtWidgets import QApplication, QLabel, QFrame, QPushButton, QVBoxLayout, QWidget
from PySide6.QtGui import QFontDatabase, QPixmap
from PySide6.QtCore import Qt

app = QApplication(sys.argv)
QFontDatabase.addApplicationFont("C:/Windows/Fonts/msyh.ttc")

import config as cfg
import database as db
import applog

TMP = tempfile.mkdtemp()
db.db_path = lambda: TMP + "/x.db"
cfg.config_path = lambda: TMP + "/s.json"
cfg._SETTINGS = None
applog.base_dir = lambda: TMP
db.init_db()

import main_window as mw
cfg.get_settings()

OUT = r"C:/Users/zouzu/AppData/Local/Temp/card_bench.txt"
L = []
N = 200


def bench(label, fn):
    fn(0)                              # 预热
    t0 = time.perf_counter()
    for i in range(N):
        fn(i)
    dt = (time.perf_counter() - t0) * 1000.0 / N
    L.append("%-36s %7.3f ms/次" % (label, dt))


seq = []


def mk_label(i):
    l = QLabel()
    seq.append(l)


def mk_label_pm(i):
    l = QLabel()
    l.setPixmap(PM)


def mk_label_ss(i):
    l = QLabel()
    l.setStyleSheet("border-radius:6px;")


def mk_label_fs(i):
    l = QLabel()
    l.setFixedSize(158, 236)


def mk_vbox4(i):
    w = QWidget()
    v = QVBoxLayout(w)
    v.addWidget(QLabel())
    v.addWidget(QLabel())
    v.addWidget(QLabel())
    v.addWidget(QLabel())


PM = QPixmap(mw.POSTER_W, mw.POSTER_H)
PM.fill(Qt.darkGray)

bench("QLabel() 空构造", mk_label)
bench("QLabel + setPixmap", mk_label_pm)
bench("QLabel + setStyleSheet", mk_label_ss)
bench("QLabel + setFixedSize", mk_label_fs)
bench("QFrame()", lambda i: QFrame())
bench("QPushButton()", lambda i: QPushButton())
bench("QWidget + QVBoxLayout + 4×QLabel", mk_vbox4)

row = dict(id=1, kind="movie", title="测试片 12345 abcdef", year=2020, rating=8.0,
           poster=None, file_path="")
bench("PosterCard（无图无按钮）",
      lambda i: mw.PosterCard(row, lambda m: None, "演员A / 演员B", "导演C", parts_count=0))
bench("PosterCard（有播放+收藏+选集）",
      lambda i: mw.PosterCard(row, lambda m: None, "演员A", "导演C", parts_count=2,
                              on_play=lambda m: None, on_fav=lambda m: None))

# 逐段拆 PosterCard：先造好对象，只量某个动作
print("\n".join(L))
with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(L) + "\n")
