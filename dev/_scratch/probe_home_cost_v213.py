# -*- coding: utf-8 -*-
"""v2.1.3 压测 · 首页 / 文件夹页构建成本分解。

为什么这两页每次切回来都要 300~700ms，而「全部」「演员库」只要 30~40ms？
把构建拆成「取数 / 建控件 / 填表」几段，量清各占多少，再决定优化方案。
"""
import os
import statistics
import sys
import time

os.environ["LMC_NO_SPLASH"] = "1"
os.environ["LMC_NO_SYSMON"] = "1"

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
os.chdir(SRC)

from PySide6.QtGui import QFontDatabase                             # noqa: E402
from PySide6.QtWidgets import QApplication                          # noqa: E402

TMP = os.path.join(os.environ.get("TEMP", "C:/Windows/Temp"), "lmc_home_cost")
os.makedirs(TMP, exist_ok=True)
import applog                                                        # noqa: E402
applog.base_dir = lambda: TMP

app = QApplication(sys.argv)
for _f in (r"C:/Windows/Fonts/msyh.ttc", r"C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db                                               # noqa: E402
import main_window as mw                                            # noqa: E402
import ui_home                                                      # noqa: E402

OUT = []


def log(m=""):
    print(m, flush=True)
    OUT.append(str(m))


def med(fn, n=3):
    xs = []
    for _ in range(n):
        t = time.perf_counter()
        r = fn()
        xs.append((time.perf_counter() - t) * 1000.0)
    return statistics.median(xs), r


db.init_db()
mw.load_style(app)
win = mw.MainWindow(logo_path=None)
win.resize(1920, 1080)
win.show()
app.processEvents()

log("=" * 86)
log("首页 / 文件夹页 构建成本分解")
log("=" * 86)

# ---------------------------------------------------------------- 首页
t1_rows = None


def _read_all():
    global t1_rows
    t = time.perf_counter()
    t1_rows = db.search_media(limit=100000, light=True, top_only=True)
    return (time.perf_counter() - t) * 1000.0


log("\n【首页 HomeListView】")
ms_db, _ = med(_read_all, 3)
log("  ① search_media(limit=100000, top_only)      %7.1f ms  → %d 行" % (ms_db, len(t1_rows)))

# ② 构造（内部会 _load + 建控件 + 填视口）
ms_ctor, hl = med(lambda: ui_home.HomeListView(
    on_open_actor=win._open_actor, on_open_media=win._open_media,
    on_hover_media=win._backdrop_from_media, on_changed=win._refresh_stats,
    on_open_actors=lambda: None, on_person_replaced=lambda a, b: None,
    on_bulk_action=win._home_bulk), 3)
log("  ② HomeListView(...) 全构造                  %7.1f ms" % ms_ctor)
log("     └ 扣掉 ① 的取数后 = 建控件+填表            %7.1f ms" % (ms_ctor - ms_db))

# ③ 单独再调一次 _load（等价于「切回来后重新载一遍」）
ms_load, _ = med(lambda: hl._load(), 3)
log("  ③ hl._load()（重载数据 + 重填视口）          %7.1f ms" % ms_load)

# ④ 只重建控件、不带数据：_apply_view 单独
ms_av, _ = med(lambda: hl._apply_view(), 3)
log("  ④ hl._apply_view()（只重填视口）             %7.1f ms" % ms_av)

# ⑤ 纯取数再走一遍 filter_view（看过滤开销）
ms_fv, _ = med(lambda: hl._filter_view(list(t1_rows)), 3)
log("  ⑤ _filter_view(5 万行)                       %7.1f ms" % ms_fv)

# ⑥ actors_map 只取视口那一段
ids = [m.get("id") for m in t1_rows[:60]]
ms_am, _ = med(lambda: db.actors_map(ids=ids), 3)
log("  ⑥ db.actors_map(视口 60 个 id)               %7.1f ms" % ms_am)

# ---------------------------------------------------------------- 文件夹
log("\n【文件夹页】")


def build_folders():
    t = time.perf_counter()
    w = win._view_folders()
    return (time.perf_counter() - t) * 1000.0


ms_fd, _ = med(build_folders, 3)
log("  _view_folders() 全构建                       %7.1f ms" % ms_fd)

import config as cfg                                                 # noqa: E402
paths = []
for L in (cfg.get_settings().libraries or []):
    paths.extend(L.get("paths") or [])
log("  取样路径 %d 条" % len(paths))
ms_fs, _ = med(lambda: db.folder_stats(paths), 3)
log("  db.folder_stats(全部路径)                    %7.1f ms" % ms_fs)
ms_fs1, _ = med(lambda: db.folder_stats(paths[:1]), 3)
log("  db.folder_stats(单路径)                      %7.1f ms" % ms_fs1)

log("\n【对照：便宜的那几页】")
for name, fn in (("_view_grid(全部)", win._view_grid),
                 ("_view_actors", win._view_actors),
                 ("_view_directors", win._view_directors),
                 ("_view_recent", win._view_recent),
                 ("_view_favorites", win._view_favorites),
                 ("_view_collections", win._view_collections),
                 ("_view_smart", win._view_smart)):
    try:
        ms, _w = med(fn, 2)
        log("  %-18s %7.1f ms" % (name + "()", ms))
    except Exception as e:
        log("  %-18s 失败 %r" % (name, e))

p = r"C:/Users/zouzu/AppData/Local/Temp/probe_home_cost_v213.log"
open(p, "w", encoding="utf-8").write("\n".join(OUT))
print("WROTE", p)
