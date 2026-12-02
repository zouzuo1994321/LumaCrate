# -*- coding: utf-8 -*-
"""复现 / 验证「缓存全清尖峰」（反馈 30-2 的核心证据）。

同一个滚动过程跑两遍（**分进程**，避免 OS 文件缓存让第二遍占便宜）：
  MODE=clear → 老的 `_COVER_CACHE.clear()`（超 800 整表清空）
  MODE=lru   → v2.1.2 的 LRU(800)
用 1500 张**互不相同**的真实海报（1:1 对应 1500 部片），滚到把缓存撑满并越界，
统计每次 _render 的耗时分布与「冻结（>300ms）」次数。
"""
import os
import sys
import tempfile
import time

MODE = (sys.argv[1] if len(sys.argv) > 1 else "lru").lower()

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
OUT = r"C:/Users/zouzu/AppData/Local/Temp/cache_cliff_%s.txt" % MODE
REAL_DB = os.path.join(ROOT, "index_data", "media_center.db")
TMP = tempfile.mkdtemp(prefix="lmc_cliff_")
os.makedirs(os.path.join(TMP, "index_data", "logs"), exist_ok=True)

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase, QWheelEvent
from PySide6.QtCore import Qt, QPoint, QPointF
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

ro = sqlite3.connect("file:%s?mode=ro" % REAL_DB.replace("\\", "/"), uri=True)
paths = [r[0] for r in ro.execute(
    "SELECT poster FROM media WHERE poster IS NOT NULL AND poster<>'' LIMIT 1500")]
ro.close()
paths = [p for p in paths if os.path.exists(p)]

N = len(paths)
conn = db.get_conn()
conn.executemany(
    "INSERT INTO media (kind,title,sort_title,file_path,library,year,poster) VALUES (?,?,?,?,?,?,?)",
    [("movie", "测试片%05d" % i, "测试片%05d" % i, "C:/x/%05d.mp4" % i, "全部",
      2000 + i % 20, paths[i]) for i in range(N)])
conn.commit()

L = []
def say(s=""):
    L.append(str(s))

# 只替换缓存策略，其它逻辑保持与线上一致
if MODE == "clear":
    _orig_cached = mw._cached_cover

    def _cached_clear(path, w, h):
        if not path:
            from PySide6.QtGui import QPixmap
            return QPixmap()
        key = (path, w, h)
        pm = mw._COVER_CACHE.get(key)
        if pm is not None:
            return pm
        pm = mw.cover_pixmap(path, w, h)
        if len(mw._COVER_CACHE) >= mw._COVER_CACHE_MAX:
            mw._COVER_CACHE.clear()
            mw._CLIFF[0] += 1
        mw._COVER_CACHE[key] = pm
        return pm

    mw._CLIFF = [0]
    mw._cached_cover = _cached_clear
    mw.PosterCard.__init__.__globals__["_cached_cover"] = _cached_clear
    say("MODE=clear（老策略：超 800 整表清空），海报 %d 张" % N)
else:
    say("MODE=lru（v2.1.2：LRU 淘汰），海报 %d 张，上限 %d" % (N, mw._COVER_CACHE_MAX))


REC = []
_orig = mw.LazyGrid._render


def _rec(self):
    t0 = time.perf_counter()
    _orig(self)
    REC.append((time.perf_counter() - t0) * 1000.0)


mw.LazyGrid._render = _rec

win = mw.MainWindow()
win.resize(1920, 1080)
win.show()
for _ in range(15):
    app.processEvents()
    time.sleep(0.02)

win.go(lambda: win._wall_page("全部"))
for _ in range(40):
    app.processEvents()
    time.sleep(0.01)

page = win.stack.currentWidget()
sb = page.verticalScrollBar()
vp = page.viewport()
grid = page.findChild(mw.LazyGrid)
say("总条数=%d max=%d cols=%d row_h=%d" % (grid._total, sb.maximum(), grid._cols_now, grid._row_h))

REC.clear()
center = QPointF(vp.width() / 2.0, vp.height() / 2.0)
t_all = time.perf_counter()
for i in range(900):
    QApplication.sendEvent(grid, QWheelEvent(
        center, center, QPoint(0, 0), QPoint(0, -120),
        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
    app.processEvents()
wall = (time.perf_counter() - t_all) * 1000.0

ts = sorted(REC)
say("")
say("渲染次数 %d  中位 %.1f  p90 %.1f  最大 %.1f  累计阻塞 %.0fms" % (
    len(ts), ts[len(ts) // 2], ts[int(len(ts) * 0.9)], ts[-1], sum(ts)))
say("滚动总时长 %.0fms  最终 value=%d  缓存条目=%d" % (wall, sb.value(), len(mw._COVER_CACHE)))
say("冻结（单次 >300ms）次数 = %d" % len([t for t in ts if t > 300]))
say("尖峰（单次 >150ms）次数 = %d" % len([t for t in ts if t > 150]))
say("最慢 8 次：%s" % ", ".join("%.0f" % t for t in ts[-8:]))
if MODE == "clear":
    say("缓存被整表清空 %d 次" % mw._CLIFF[0])

with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(L) + "\n")
print("written", OUT)
