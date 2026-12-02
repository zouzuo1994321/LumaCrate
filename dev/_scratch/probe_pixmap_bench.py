# -*- coding: utf-8 -*-
"""对比三种海报解码方式（反馈 30-2 的修复依据）。

现状 `cover_pixmap`：QPixmap(path) 整张解码 → SmoothTransformation 缩放到 158×236 → copy。
候选 A：QImageReader + setScaledSize（让解码器直接按目标尺寸出图）。
候选 B：QImage(path) 整图 + FastTransformation 缩放。
每轮打乱顺序、跑两遍（第一遍受磁盘/网络延迟影响，第二遍是热缓存），
分别报中位 / p90 / 最大，并校验结果尺寸与视觉差异。
"""
import os
import random
import statistics
import sys
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
OUT = r"C:/Users/zouzu/AppData/Local/Temp/pixmap_bench.txt"
REAL_DB = os.path.join(ROOT, "index_data", "media_center.db")

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QPixmap, QImage, QImageReader
from PySide6.QtCore import Qt, QSize
import sqlite3

app = QApplication(sys.argv)
from ui_hero import cover_pixmap

W, H = 158, 236

ro = sqlite3.connect("file:%s?mode=ro" % REAL_DB.replace("\\", "/"), uri=True)
paths = [r[0] for r in ro.execute(
    "SELECT poster FROM media WHERE poster IS NOT NULL AND poster<>'' LIMIT 600")]
ro.close()
paths = [p for p in paths if os.path.exists(p)]
random.Random(7).shuffle(paths)
paths = paths[:60]

L = []
def say(s=""):
    L.append(str(s))


def cur(path):
    return cover_pixmap(path, W, H)


def fast_reader(path):
    r = QImageReader(path)
    r.setAutoTransform(True)
    sz = r.size()
    if sz.isValid() and sz.width() > 0 and sz.height() > 0:
        # cover：按 KeepAspectRatioByExpanding 反推需要的解码尺寸
        sx = W / float(sz.width())
        sy = H / float(sz.height())
        s = max(sx, sy)
        tw = max(1, int(round(sz.width() * s)))
        th = max(1, int(round(sz.height() * s)))
        r.setScaledSize(QSize(tw, th))
    img = r.read()
    if img.isNull():
        return QPixmap()
    if img.width() > W or img.height() > H:
        img = img.scaled(W, H, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    x = max(0, (img.width() - W) // 2)
    y = max(0, (img.height() - H) // 2)
    return QPixmap.fromImage(img.copy(x, y, W, H))


def fast_transform(path):
    img = QImage(path)
    if img.isNull():
        return QPixmap()
    img = img.scaled(W, H, Qt.KeepAspectRatioByExpanding, Qt.FastTransformation)
    x = max(0, (img.width() - W) // 2)
    y = max(0, (img.height() - H) // 2)
    return QPixmap.fromImage(img.copy(x, y, W, H))


FUNCS = [("现状 QPixmap+Smooth", cur),
         ("A QImageReader 定尺寸", fast_reader),
         ("B QImage+Fast", fast_transform)]

say("样本 %d 张海报，目标 %d×%d" % (len(paths), W, H))
say("")
for rnd in (1, 2):
    say("=== 第 %d 轮（%s） ===" % (rnd, "冷/受 I/O 影响" if rnd == 1 else "热缓存"))
    for name, fn in FUNCS:
        ts = []
        for p in paths:
            t0 = time.perf_counter()
            pm = fn(p)
            ts.append((time.perf_counter() - t0) * 1000.0)
        ts.sort()
        say("  %-24s 合计 %7.1fms  中位 %5.2f  p90 %6.2f  最大 %7.2f  尺寸=%dx%d" % (
            name, sum(ts), statistics.median(ts), ts[int(len(ts) * 0.9)], ts[-1],
            pm.width(), pm.height()))
    say("")

# 视觉差异：与现状结果比平均像素差
say("== 视觉差异（相对现状，0~255） ==")
for name, fn in FUNCS[1:]:
    diffs = []
    for p in paths[:20]:
        a = cur(p).toImage().convertToFormat(QImage.Format_RGB32)
        b = fn(p).toImage().convertToFormat(QImage.Format_RGB32)
        if a.size() != b.size():
            diffs.append(-1)
            continue
        n = a.width() * a.height()
        pa = a.constBits().tobytes()
        pb = b.constBits().tobytes()
        d = sum(abs(x - y) for x, y in zip(pa[::7], pb[::7])) / max(1, len(pa[::7]))
        diffs.append(d)
    ok = [d for d in diffs if d >= 0]
    say("  %-24s 平均差 %.2f  最大 %.2f  尺寸不一致 %d 张" % (
        name, sum(ok) / max(1, len(ok)), max(ok or [0]), len(diffs) - len(ok)))

with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(L) + "\n")
print("written", OUT)
