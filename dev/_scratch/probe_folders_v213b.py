# -*- coding: utf-8 -*-
"""探针（v2.1.3 缺陷 2）：单海报合集卡的封面能不能靠后台补图填上。

现象：真机「合集（8254）」页里，**「共 1 部」的卡封面全空**（标题、「共 N 部」还在，
只有封面是深色底）。真机 8254 个合集里约 57% 是单部。

根因假设：`FolderCard.__init__` 的预取循环按**半宽 82** 去取图，而
`folder_cover_pixmap(cached_only=True)` 单张分支按**整宽 164** 查缓存 →
键 `(path, 宽, 高)` 对不上 → 解码结果写进缓存却查不到 → 封面永远空白。

本探针：造一张真实海报（临时目录里的 PNG），清空缓存 → 建 FolderCard（1 张 / 2 张）
→ 跑事件循环等后台 → 断言 `_img.pixmap()` 非空 **且不是纯深色底**。
"""
import os
import sys
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"

SRC = r"E:/【01】自研软件/【26-19】本地影视中心/src"
sys.path.insert(0, SRC)

TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_probe_folders"
os.makedirs(TMP, exist_ok=True)

import applog
applog.log_dir = lambda: TMP

from PySide6.QtCore import Qt, QEventLoop, QTimer, QRect
from PySide6.QtGui import QColor, QFontDatabase, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

app = QApplication([])

# 中文字体（与离屏冒烟一致：不注册 sizeHint 会虚高）
for fp in (r"C:/Windows/Fonts/msyh.ttc", r"C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(fp):
        QFontDatabase.addApplicationFont(fp)

import main_window as mw  # noqa: E402


def mk_png(name, rgb):
    """造一张真实海报：底色 + 斜纹（保证不是纯色，便于肉眼/像素区分）。"""
    p = os.path.join(TMP, name)
    img = QImage(300, 420, QImage.Format_RGB32)
    img.fill(QColor(*rgb))
    pt = QPainter(img)
    pt.setPen(QColor(255, 255, 255, 60))
    for i in range(-420, 300, 18):
        pt.drawLine(i, 0, i + 420, 420)
    pt.end()
    img.save(p)
    return p


def pump(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def stats(pm):
    """返回 (是否空, 深色像素占比)。"""
    if pm is None or pm.isNull():
        return True, 1.0
    img = pm.toImage()
    dark = tot = 0
    for y in range(0, img.height(), 3):
        for x in range(0, img.width(), 3):
            c = img.pixelColor(x, y)
            tot += 1
            if c.red() < 40 and c.green() < 40 and c.blue() < 40:
                dark += 1
    return False, (dark / max(1, tot))


def case(label, posters, expect_cover):
    mw._COVER_CACHE.clear()
    card = mw.FolderCard("测试合集", None, 1, posters, lambda *_a: None)
    pm0 = card._img.pixmap()
    nul0, dark0 = stats(pm0)
    pump(3500)                       # 等后台线程池读完 + 回主线程重拼
    pm1 = card._img.pixmap()
    nul1, dark1 = stats(pm1)
    ok = (not nul1) and dark1 < 0.55
    print("[%s] 建卡后: null=%s 深色=%.2f | 等 3.5s 后: null=%s 深色=%.2f | 预期有封面=%s -> %s"
          % (label, nul0, dark0, nul1, dark1, expect_cover, "OK" if ok == expect_cover else "FAIL"))
    card.deleteLater()
    return ok == expect_cover


def main():
    p1 = mk_png("a.png", (210, 90, 60))
    p2 = mk_png("b.png", (60, 130, 200))
    results = []

    # 缺陷现场：单张海报、缓存冷启
    results.append(case("单张海报（原来空白的那种卡）", [p1], True))
    # 两张海报
    results.append(case("两张海报", [p1, p2], True))
    # 无海报：应保持占位图（有「夹」字，不算深色底）
    results.append(case("无海报（应显示占位）", [], True))

    # 切法同源自检：拼贴用到的每个 (path, 宽, 高) 必须能被预取循环复现
    sl1 = mw.folder_cover_slices([p1], mw.FOLDER_COVER_W)
    sl2 = mw.folder_cover_slices([p1, p2], mw.FOLDER_COVER_W)
    print("切法 单张:", sl1)
    print("切法 两张:", sl2)
    ok_same = (len(sl1) == 1 and sl1[0][2] == mw.FOLDER_COVER_W
               and [s[2] for s in sl2] == [mw.FOLDER_COVER_W // 2,
                                           mw.FOLDER_COVER_W - mw.FOLDER_COVER_W // 2])
    print("切法自检:", "OK" if ok_same else "FAIL")
    results.append(ok_same)

    print("=== %d/%d ===" % (sum(1 for r in results if r), len(results)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
