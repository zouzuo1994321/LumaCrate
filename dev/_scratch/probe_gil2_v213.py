# -*- coding: utf-8 -*-
"""验证「异步方案」的正确形态：

1. `open(path,'rb').read()`（CPython 的 io 在 read syscall 期间**释放 GIL**）
   vs `QImageReader.read()`（PySide 期间**不释放 GIL**，已由 probe_gil 证实）
2. 从内存解码（QBuffer + setScaledSize）的纯 CPU 成本是多少
3. 6 个线程只做 Python 读字节时，主线程建控件是否仍然快
"""
import io
import os
import sys
import threading
import time

os.environ["LMC_NO_SYSMON"] = "1"
os.environ["LMC_NO_SPLASH"] = "1"

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
os.chdir(SRC)

from PySide6.QtCore import QBuffer, QByteArray, QSize
from PySide6.QtGui import QFontDatabase, QImage, QImageReader
from PySide6.QtWidgets import QApplication, QFrame, QLabel

app = QApplication([])
for _f in (r"C:/Windows/Fonts/msyh.ttc", r"C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db

db.init_db()
rows = db.search_media(limit=120, offset=0, sort="sort_title", asc=True, top_only=True)
paths = [(r.get("poster") or r.get("thumb")) for r in rows]
paths = [p for p in paths if p and os.path.exists(p)]
print("样本", len(paths))

W, H = 172, 240


def read_bytes(p):
    with open(p, "rb") as f:
        return f.read()


def decode_bytes(data, w=W, h=H):
    """从内存解码到目标尺寸（不读盘）。"""
    ba = QByteArray(data)
    buf = QBuffer(ba)
    buf.open(QBuffer.ReadOnly)
    r = QImageReader(buf)
    sz = r.size()
    if sz.isValid() and sz.width() > 0 and sz.height() > 0:
        s = max(w / float(sz.width()), h / float(sz.height()))
        r.setScaledSize(QSize(max(1, int(round(sz.width() * s))),
                              max(1, int(round(sz.height() * s)))))
    img = r.read()
    buf.close()
    return img


def stats(tag, ts):
    ts = sorted(ts)
    print("%-18s n=%d 中位=%.2f p90=%.2f max=%.2f 合计=%.0fms"
          % (tag, len(ts), ts[len(ts) // 2], ts[int(len(ts) * 0.9) - 1], ts[-1], sum(ts)))


# ---- 1. 读字节 / 解码 分开计时（冷读：清一次系统缓存做不到，就直接首批）----
tr, td = [], []
blobs = []
for p in paths[:40]:
    t = time.monotonic()
    b = read_bytes(p)
    tr.append((time.monotonic() - t) * 1000.0)
    blobs.append(b)
for b in blobs:
    t = time.monotonic()
    decode_bytes(b)
    td.append((time.monotonic() - t) * 1000.0)
stats("read_bytes(冷)", tr)
stats("decode_bytes(纯CPU)", td)
print("平均字节数 %.0fKB" % (sum(len(b) for b in blobs) / len(blobs) / 1024.0))

# ---- 2. 主线程建控件：空载 vs 6 线程 Python 读字节 ----
def make_card():
    w = QFrame()
    lab = QLabel()
    lab.setPixmap(_PH)
    lab.setFixedSize(W, H)
    t = QLabel("一二三四五六七八九十")
    t.setWordWrap(True)
    return w


import ui_hero as uh
_PH = uh.placeholder_pixmap(W, H, text="测")


def bench(tag, n=40):
    make_card()
    t0 = time.monotonic()
    for _ in range(n):
        make_card()
    per = (time.monotonic() - t0) * 1000.0 / n
    print("%-18s 单次 %.2fms" % (tag, per))
    return per


a = bench("A 空载")


def reader(ps):
    for p in ps:
        try:
            read_bytes(p)
        except Exception:
            pass


chunks = [paths[i::6] for i in range(6)]
ths = [threading.Thread(target=reader, args=(c * 3,), daemon=True) for c in chunks]
for t in ths:
    t.start()
time.sleep(0.02)
b = bench("B 6线程读字节")
for t in ths:
    t.join()
print("比值 B/A = %.2f" % (b / max(a, 0.001)))

# ---- 3. 主线程建控件：6 线程「读字节 + 内存解码」----
def reader2(ps):
    for p in ps:
        try:
            decode_bytes(read_bytes(p))
        except Exception:
            pass


ths = [threading.Thread(target=reader2, args=(c * 3,), daemon=True) for c in chunks]
for t in ths:
    t.start()
time.sleep(0.02)
c2 = bench("C 6线程读+解码")
for t in ths:
    t.join()
print("比值 C/A = %.2f" % (c2 / max(a, 0.001)))
