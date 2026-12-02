# -*- coding: utf-8 -*-
"""量化「卡片控件池」的收益（v2.1.6 需求 3）。

同一组滚动（40 步 × 60px）跑两遍：
  A. 池开启（默认）；
  B. 池关闭（`_POOL_MAX = 0` → 出窗口即 deleteLater，等价旧行为）。
统计：单轮 `_render` 中位/总耗时、`_pool_hit`（复用次数）、`_pool_new`（新建次数）。

离屏跑，只读真实库（不写任何数据）。
"""
import os
import statistics
import sys
import time

ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_pool_probe"
os.makedirs(TMP, exist_ok=True)
os.environ["LMC_CONFIG"] = os.path.join(TMP, "settings.json")
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import Qt                                    # noqa: E402
from PySide6.QtGui import QFontDatabase, QFont                    # noqa: E402
from PySide6.QtWidgets import QApplication, QScrollArea, QWidget  # noqa: E402

import database as db                                             # noqa: E402
import main_window as mw                                          # noqa: E402

app = QApplication(sys.argv)
for f in (r"C:/Windows/Fonts/msyh.ttc", r"C:/Windows/Fonts/msyhl.ttc"):
    if os.path.exists(f):
        QFontDatabase.addApplicationFont(f)
app.setFont(QFont("Microsoft YaHei", 9))
mw.load_style(app)


def build(pool_max):
    holder = QWidget()
    holder.resize(1660, 1000)
    sa = QScrollArea(holder)
    sa.setGeometry(0, 0, 1660, 1000)
    sa.setWidgetResizable(False)
    sa.setFrameShape(QScrollArea.NoFrame)

    holder2 = QWidget()
    sa.setWidget(holder2)
    lay = holder2.layout()
    if lay is None:
        from PySide6.QtWidgets import QVBoxLayout
        lay = QVBoxLayout(holder2)
        lay.setContentsMargins(0, 0, 0, 0)

    total = db.count_media({})

    def fetch(off, lim):
        rows = db.search_media(limit=lim, offset=off, sort="random", asc=False,
                               top_only=True)
        ids = [r["id"] for r in rows]
        crew = db.cast_crew_map_ex(ids) if hasattr(db, "cast_crew_map_ex") else {}
        parts = db.parts_counts(ids) if hasattr(db, "parts_counts") else {}
        return [(r, crew.get(r["id"], {}) if isinstance(crew, dict) else {},
                 parts.get(r["id"], 0) if isinstance(parts, dict) else 0)
                for r in rows]

    def make(pair):
        m, c, pn = pair
        return mw.PosterCard(m, lambda *a: None, "", "",
                             parts_count=pn,
                             actor_crew=c.get("actors", []) if isinstance(c, dict) else [],
                             director_crew=c.get("directors", []) if isinstance(c, dict) else [])

    g = mw.LazyGrid(fetch, make, total, kind="media", unit="部", virtual=True)
    lay.addWidget(g)
    holder.show()
    sa.show()
    app.processEvents()
    g.attach_scroll(sa.verticalScrollBar(), sa.viewport())
    g._POOL_MAX = pool_max
    for _ in range(6):
        app.processEvents()
        g._render()
    return holder, sa, g


def run(pool_max, steps=40, step_px=60):
    holder, sa, g = build(pool_max)
    sb = sa.verticalScrollBar()
    times = []
    for i in range(steps):
        t0 = time.perf_counter()
        sb.setValue((i + 1) * step_px)
        g._win_key = None          # 强制每步都走完整 _render（模拟窗口真的移动）
        g._render()
        app.processEvents()
        times.append((time.perf_counter() - t0) * 1000.0)
    res = {
        "median_ms": statistics.median(times),
        "mean_ms": sum(times) / len(times),
        "total_ms": sum(times),
        "pool_hit": g._pool_hit,
        "pool_new": g._pool_new,
        "cards": len(g._cards),
        "pool_size": len(g._pool),
    }
    holder.close()
    holder.deleteLater()
    app.processEvents()
    return res


print("总条数", db.count_media({}))
a = run(56)
b = run(0)
print()
print("=== 池开启 ===")
for k, v in a.items():
    print("  %-10s %s" % (k, round(v, 2) if isinstance(v, float) else v))
print("=== 池关闭（旧行为）===")
for k, v in b.items():
    print("  %-10s %s" % (k, round(v, 2) if isinstance(v, float) else v))
print()
if b["total_ms"] > 0:
    print("总耗时 %.0f ms -> %.0f ms（省 %.1f%%），中位 %.2f -> %.2f ms"
          % (b["total_ms"], a["total_ms"],
             (b["total_ms"] - a["total_ms"]) * 100.0 / b["total_ms"],
             b["median_ms"], a["median_ms"]))
print("复用 %d 次 / 新建 %d 次" % (a["pool_hit"], a["pool_new"]))
