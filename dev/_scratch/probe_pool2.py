# -*- coding: utf-8 -*-
"""直接量化「新建一张卡」vs「bind 复用一张卡」（v2.1.6 需求 3）。

上一版试图在离屏环境里驱动整个 LazyGrid，但离屏容器拿不到真实视口尺寸
（`vp.width()` 为 0 → 列数退化成 1 → 每轮只建 1 张），量出来的 0.07ms 是假的。
这里把被测对象收敛成单个卡片控件，离屏也能测准。

只读真实库。
"""
import os
import statistics
import sys
import time

ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_pool_probe2"
os.makedirs(TMP, exist_ok=True)
os.environ["LMC_CONFIG"] = os.path.join(TMP, "settings.json")
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtGui import QFont, QFontDatabase                   # noqa: E402
from PySide6.QtWidgets import QApplication                        # noqa: E402

import database as db                                             # noqa: E402
import main_window as mw                                          # noqa: E402

app = QApplication(sys.argv)
for f in (r"C:/Windows/Fonts/msyh.ttc",):
    if os.path.exists(f):
        QFontDatabase.addApplicationFont(f)
app.setFont(QFont("Microsoft YaHei", 9))
mw.load_style(app)

rows = db.search_media(limit=60, offset=0, sort="random", asc=False, top_only=True)
ids = [r["id"] for r in rows]
crew = db.cast_crew_map_ex(ids)
parts = db.parts_counts(ids)
pairs = []
for r in rows:
    c = crew.get(r["id"], {}) if isinstance(crew, dict) else {}
    pairs.append((r, c, parts.get(r["id"], 0) if isinstance(parts, dict) else 0))

print("样本 %d 条" % len(pairs))


def mk(pair):
    m, c, pn = pair
    return mw.PosterCard(m, lambda *a: None, "", "", parts_count=pn,
                         actor_crew=c.get("actors", []) if isinstance(c, dict) else [],
                         director_crew=c.get("directors", []) if isinstance(c, dict) else [])


# ---- A：全部新建 ----
ta = []
made = []
for p in pairs:
    t0 = time.perf_counter()
    w = mk(p)
    w.setParent(None)
    made.append(w)
    ta.append((time.perf_counter() - t0) * 1000.0)
print("\n=== 新建（构造 PosterCard）===")
print("  中位 %.3f ms  合计 %.1f ms  (n=%d)"
      % (statistics.median(ta), sum(ta), len(ta)))

# ---- B：同一张卡反复 bind ----
card = mk(pairs[0])
tb = []
ok = 0
for p in pairs[1:]:
    t0 = time.perf_counter()
    if card.bind(p):
        ok += 1
    tb.append((time.perf_counter() - t0) * 1000.0)
print("=== 复用（bind 换内容）===")
print("  中位 %.3f ms  合计 %.1f ms  (成功 %d/%d)"
      % (statistics.median(tb), sum(tb), ok, len(tb)))

if sum(ta) > 0:
    print("\n单张：%.3f ms -> %.3f ms（%.1f 倍）"
          % (statistics.median(ta), statistics.median(tb),
             statistics.median(ta) / max(1e-6, statistics.median(tb))))
    print("一屏 45 张：%.0f ms -> %.0f ms"
          % (statistics.median(ta) * 45, statistics.median(tb) * 45))

# ---- C：卡高一致性（池能命中的前提）----
hs = {w.height() for w in made}
print("\n样本卡高集合：%s（同一网格内必须唯一，否则 bind 会拒绝复用）" % sorted(hs))
