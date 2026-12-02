# -*- coding: utf-8 -*-
"""0163 基线探针 3：把启动里那几块重活拆开量（只读，不改库）。

1) 逐个 import 项目模块，看谁是「import main_window 594ms」的主犯；
2) `db.library_counts()` / 侧栏 / 顶栏 / 首页全量取数各自多少；
3) 首页那条 `search_media(limit=100000, light=True, top_only=True)` 的
   SQL 计划与不同 limit 的耗时（判断「能不能少读」）。
"""
import io
import os
import sys
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
OUT = os.path.join(ROOT, "dev", "preview", "v222")
os.makedirs(OUT, exist_ok=True)

from PySide6.QtWidgets import QApplication  # noqa: E402
app = QApplication([])

import applog  # noqa: E402

applog.setup()
import database as db  # noqa: E402

db.init_db()


def t(fn, label, n=1):
    best = 1e9
    for _ in range(n):
        t0 = time.monotonic()
        r = fn()
        best = min(best, (time.monotonic() - t0) * 1000.0)
    print("  %-46s %8.1f ms" % (label, best), flush=True)
    return r


print("== 1) 逐模块 import ==", flush=True)
mods = ["version", "i18n", "config", "database", "applog", "scanner", "player",
        "media_meta", "backdrop", "veil", "recommend", "guide_translate", "sysmon",
        "scan_ring", "glyphs", "uiwin", "editfix", "update_check", "ui_hero",
        "ui_home", "ui_settings", "main_window"]
for m in mods:
    if m in sys.modules:
        continue
    t0 = time.monotonic()
    __import__(m)
    print("  %-24s %7.1f ms" % (m, (time.monotonic() - t0) * 1000.0), flush=True)

print("\n== 2) 启动里的重活 ==", flush=True)
t(lambda: db.library_counts(), "db.library_counts()（侧栏库名后的计数）", 3)
t(lambda: db.media_epoch(), "db.media_epoch()")
t(lambda: db.count_media(), "db.count_media()")
t(lambda: db.search_media(limit=100000, light=True, top_only=True),
  "search_media(limit=100000, light=True)", 2)
for n in (500, 2000, 5000, 20000):
    t(lambda n=n: db.search_media(limit=n, light=True, top_only=True),
      "search_media(limit=%d)" % n, 2)
t(lambda: db.recent(60), "db.recent(60)")
t(lambda: db.search_media(limit=60, offset=0, sort="sort_title", asc=True, top_only=True),
  "search_media(墙页首屏 60)")

print("\n== 3) 首页那条查询的 SQL 计划 ==", flush=True)
try:
    conn = db.get_conn()
    sql = ("SELECT m.id FROM media m WHERE m.parent_id IS NULL "
           "ORDER BY m.added_time DESC, m.id ASC LIMIT 100000")
    for r in conn.execute("EXPLAIN QUERY PLAN " + sql):
        print("   ", tuple(r), flush=True)
    t0 = time.monotonic()
    n = len(conn.execute(sql).fetchall())
    print("  裸查 id 列：%d 行 %.1f ms" % (n, (time.monotonic() - t0) * 1000.0), flush=True)
except Exception as e:
    print("  计划查询失败：", e, flush=True)

sys.stdout.flush()
os._exit(0)
