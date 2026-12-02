# -*- coding: utf-8 -*-
"""滚动渲染耗时：改前 / 改后 对照（反馈 30-2 的验收依据）。

同一进程内做四组，**每组前清空缓存并把缓存上限调到能触发淘汰的规模**，
用真实海报文件（400 张真实 jpg）滚动 3000 条，记录每次 `_render` 的耗时：

  A 现状：cover_pixmap 整图解码 + 缓存超量全清（_COVER_CACHE_MAX=200）
  B 只换解码：QImageReader 定尺寸 + 仍全清
  C 解码+LRU
  D 解码+LRU+overscan=1

报告：次数 / 中位 / p90 / 最大 / 累计阻塞（GUI 线程被占用的总毫秒数）。
"""
import os
import sys
import tempfile
import time
from collections import OrderedDict

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
OUT = r"C:/Users/zouzu/AppData/Local/Temp/scroll_ab.txt"
REAL_DB = os.path.join(ROOT, "index_data", "media_center.db")
TMP = tempfile.mkdtemp(prefix="lmc_ab_")
os.makedirs(os.path.join(TMP, "index_data", "logs"), exist_ok=True)

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase, QImageReader, QPixmap, QImage, QWheelEvent
from PySide6.QtCore import Qt, QPoint, QPointF, QSize
import sqlite3

import database as db
import config as cfg
import applog

db.db_path = lambda: os.path.join(TMP, "index_data", "media_center.db")
cfg.config_path = lambda: os.path.join(TMP, "settings.json")
cfg._SETTINGS = None
applog.base_dir = lambda: TMP
db.init_db()

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import main_window as mw
from ui_hero import cover_pixmap as real_cover

ro = sqlite3.connect("file:%s?mode=ro" % REAL_DB.replace("\\", "/"), uri=True)
paths = [r[0] for r in ro.execute(
    "SELECT poster FROM media WHERE poster IS NOT NULL AND poster<>'' LIMIT 400")]
ro.close()
paths = [p for p in paths if os.path.exists(p)]
print("真实海报 %d 张" % len(paths))

N = 3000
conn = db.get_conn()
conn.executemany(
    "INSERT INTO media (kind,title,sort_title,file_path,library,year,poster) VALUES (?,?,?,?,?,?,?)",
    [("movie", "测试片%05d" % i, "测试片%05d" % i, "C:/x/%05d.mp4" % i, "全部",
      2000 + i % 20, paths[i % len(paths)]) for i in range(N)])
conn.commit()

L = []
def say(s=""):
    L.append(str(s))


# ---------- 快速解码 ----------
def fast_cover(path, w, h):
    if not path or not os.path.exists(path):
        return QPixmap()
    r = QImageReader(path)
    sz = r.size()
    img = None
    if sz.isValid() and sz.width() > 0 and sz.height() > 0:
        s = max(w / float(sz.width()), h / float(sz.height()))
        r.setScaledSize(QSize(max(1, int(round(sz.width() * s))),
                              max(1, int(round(sz.height() * s)))))
        img = r.read()
    if img is None or img.isNull():
        img = QImage(path)
    if img.isNull():
        return QPixmap()
    img = img.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    x = max(0, (img.width() - w) // 2)
    y = max(0, (img.height() - h) // 2)
    return QPixmap.fromImage(img.copy(x, y, w, h))


def install_cache(mode, cap):
    """mode: 'clear' | 'lru'"""
    if mode == "lru":
        cache = OrderedDict()
    else:
        cache = {}
    mw._COVER_CACHE = cache
    mw._COVER_CACHE_MAX = cap
    stats = {"decode": 0, "clear": 0}

    def _cached_cover(path, w, h):
        key = (path, w, h)
        pm = cache.get(key)
        if pm is not None:
            if mode == "lru":
                cache.move_to_end(key)
            return pm
        stats["decode"] += 1
        pm = mw.cover_pixmap(path, w, h)
        if mode == "lru":
            cache[key] = pm
            while len(cache) > cap:
                cache.popitem(last=False)
        else:
            if len(cache) >= cap:
                cache.clear()
                stats["clear"] += 1
            cache[key] = pm
        return pm

    mw._cached_cover = _cached_cover
    return stats


# ---------- 渲染计时 ----------
REC = []
_orig = mw.LazyGrid._render


def _render_rec(self):
    t0 = time.perf_counter()
    _orig(self)
    REC.append((time.perf_counter() - t0) * 1000.0)


mw.LazyGrid._render = _render_rec

win = mw.MainWindow()
win.resize(1920, 1080)
win.show()
for _ in range(15):
    app.processEvents()
    time.sleep(0.02)


def run(tag, cover, mode, cap, overscan, notches=160):
    mw.cover_pixmap = cover
    st = install_cache(mode, cap)
    win.go(lambda: win._wall_page("全部"))
    for _ in range(40):
        app.processEvents()
        time.sleep(0.01)
    page = win.stack.currentWidget()
    sb = page.verticalScrollBar()
    vp = page.viewport()
    grid = page.findChild(mw.LazyGrid)
    grid._overscan = overscan
    grid._win_key = None
    grid._render()
    app.processEvents()

    REC.clear()
    vp_center = QPointF(vp.width() / 2.0, vp.height() / 2.0)
    t_all = time.perf_counter()
    for i in range(notches):
        QApplication.sendEvent(grid, QWheelEvent(
            vp_center, vp_center, QPoint(0, 0), QPoint(0, -120),
            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
        app.processEvents()
    wall = (time.perf_counter() - t_all) * 1000.0
    ts = sorted(REC)
    if not ts:
        say("  %-30s 无渲染" % tag)
        return
    say("  %-30s 次数%3d 中位%7.2f p90%7.2f 最大%8.2f 累计阻塞%8.1f 总时长%8.1f 解码%4d 全清%d 滚动%5d" % (
        tag, len(ts), ts[len(ts) // 2], ts[int(len(ts) * 0.9)], ts[-1], sum(ts), wall,
        st["decode"], st["clear"], sb.value()))


say("== 滚动 160 格，记录每次 _render 耗时（ms） ==")
say("场景：3000 条 / 真实海报 400 张循环 / 缓存上限 200（触发淘汰）")
say("")
run("A 现状(整图解码+全清, os=3)", real_cover, "clear", 200, 3)
run("B 快解码+全清, os=3", fast_cover, "clear", 200, 3)
run("C 快解码+LRU, os=3", fast_cover, "lru", 200, 3)
run("D 快解码+LRU, os=2", fast_cover, "lru", 200, 2)
run("E 快解码+LRU, os=1", fast_cover, "lru", 200, 1)
say("")
say("对照：缓存上限足够大（800，不触发淘汰）")
run("A2 现状(整图解码, 上限800)", real_cover, "clear", 800, 3)
run("C2 快解码+LRU, 上限800", fast_cover, "lru", 800, 3)

with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(L) + "\n")
print("written", OUT)
