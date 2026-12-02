# -*- coding: utf-8 -*-
"""反向对照（v2.1.3 缺陷 2）：**只**把缓存键的宽度换掉，封面就变空白。

用来把「空白」钉死在宽度键不一致上，而不是别的什么（后台没跑、回调没到、
控件已销毁……）。三组对照：

  A. 缓存里存 (path, 82, 108)，按整宽 164 拼贴 → 应**空白**
  B. 缓存里存 (path, 164, 108)，按整宽 164 拼贴 → 应有封面
  C. 缓存里存 (path, 82, 108)，按半宽 82 拼贴   → 应有封面

A 空白 + B/C 有图 = 唯一变量就是键里的宽度。
"""
import os
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"

SRC = r"E:/【01】自研软件/【26-19】本地影视中心/src"
sys.path.insert(0, SRC)
TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_probe_folders"
os.makedirs(TMP, exist_ok=True)

import applog
applog.log_dir = lambda: TMP

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

app = QApplication([])
import main_window as mw  # noqa: E402

H = mw.FOLDER_COVER_H
W = mw.FOLDER_COVER_W
P = os.path.join(TMP, "a.png")


def dark_ratio(pm):
    img = pm.toImage()
    dark = tot = 0
    for y in range(0, img.height(), 3):
        for x in range(0, img.width(), 3):
            c = img.pixelColor(x, y)
            tot += 1
            if c.red() < 40 and c.green() < 40 and c.blue() < 40:
                dark += 1
    return dark / max(1, tot)


def fill(path, w, h):
    """模拟后台解码：往缓存里塞一张 (path, w, h) 的图（与 _cover_store 同键）。"""
    pm = QPixmap(w, h)
    pm.fill(QColor(210, 90, 60))
    mw._cover_store(path, w, h, pm)


def run(label, stored_w, compose_w, compose_h, expect_blank):
    mw._COVER_CACHE.clear()
    fill(P, stored_w, H)
    pm = mw.folder_cover_pixmap([P], compose_w, compose_h, cached_only=True)
    dr = dark_ratio(pm)
    blank = dr > 0.9
    ok = (blank == expect_blank)
    print("[%s] 缓存键宽=%d 拼贴宽=%d -> 深色占比 %.2f 判定=%s 预期空白=%s -> %s"
          % (label, stored_w, compose_w, dr, "空白" if blank else "有图",
             expect_blank, "OK" if ok else "FAIL"))
    return ok


res = [
    run("A 旧行为：存 82 / 拼 164", 82, W, H, True),
    run("B 正确键：存 164 / 拼 164", W, W, H, False),
    run("C 正确键：存 82 / 拼 82", 82, 82, H, False),
]
print("=== %d/%d ===" % (sum(res), len(res)))
sys.exit(0 if all(res) else 1)
