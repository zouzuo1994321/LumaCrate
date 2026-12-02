# -*- coding: utf-8 -*-
"""补做实验（干净副本）：修掉上一轮 CREATE INDEX 带 `m.` 前缀的错误，
拿「补齐排序索引」的真实收益；并试 runtime 生成列。
"""
import os
import shutil
import sqlite3
import statistics
import time

SRC = r"E:/【01】自研软件/【26-19】本地影视中心/index_data/media_center.db"
TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_dbexp2"
COPY = os.path.join(TMP, "c.db")

os.makedirs(TMP, exist_ok=True)
for ext in ("", "-wal", "-shm"):
    try:
        os.remove(COPY + ext)
    except OSError:
        pass
shutil.copy2(SRC, COPY)
print("干净副本 %.1f MB" % (os.path.getsize(COPY) / 1048576))

CASES = [
    ("kind", "kind"),
    ("premiere", "premiere"),
    ("year", "year"),
    ("favorite", "favorite"),
    ("last_played", "last_played"),
    ("play_count", "play_count"),
]
RT = "CAST(substr(IFNULL(m.runtime,''),1,2) AS INTEGER)*3600"


def med(conn, sql, params=(), n=3):
    ts = []
    for _ in range(n):
        t0 = time.perf_counter()
        conn.execute(sql, params).fetchall()
        ts.append((time.perf_counter() - t0) * 1000)
    return statistics.median(ts)


def plan(conn, sql, params=()):
    return " | ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql, params))


def q(expr):
    return ("SELECT m.id FROM media m WHERE m.parent_id IS NULL "
            "ORDER BY %s DESC, m.year DESC, m.id ASC LIMIT 60 OFFSET ?" % expr)


c = sqlite3.connect(COPY)
print("\n=== 补索引前 ===")
before = {}
for key, col in CASES:
    before[key] = (med(c, q("m." + col), (0,)), med(c, q("m." + col), (30000,)))
    print("  %-12s 首屏 %7.2f  深翻页 %7.2f  %s"
          % (key, before[key][0], before[key][1], plan(c, q("m." + col), (0,))[:70]))
before["runtime"] = (med(c, q(RT), (0,)), med(c, q(RT), (30000,)))
print("  %-12s 首屏 %7.2f  深翻页 %7.2f  %s"
      % ("runtime", before["runtime"][0], before["runtime"][1], plan(c, q(RT), (0,))[:70]))

print("\n=== 建索引（正确写法，不带表别名） ===")
for key, col in CASES:
    ddl = ("CREATE INDEX IF NOT EXISTS idx_wallp_%s ON media(parent_id, %s DESC, year DESC, id ASC)"
           % (key, col))
    t0 = time.perf_counter()
    try:
        c.execute(ddl)
        print("  %-24s 建成 %.1fs" % ("idx_wallp_" + key, time.perf_counter() - t0))
    except Exception as e:
        print("  idx_wallp_%s 失败：%s" % (key, e))

# runtime：表达式 → 生成列（STORED）+ 索引
t0 = time.perf_counter()
try:
    c.execute("ALTER TABLE media ADD COLUMN runtime_sec INTEGER GENERATED ALWAYS AS "
              "(CAST(substr(IFNULL(runtime,''),1,2) AS INTEGER)*3600 "
              "+ CAST(substr(IFNULL(runtime,''),4,2) AS INTEGER)*60 "
              "+ CAST(substr(IFNULL(runtime,''),7,2) AS INTEGER)) STORED")
    c.execute("CREATE INDEX IF NOT EXISTS idx_wallp_runtime ON media(parent_id, runtime_sec DESC, year DESC, id ASC)")
    print("  runtime 生成列 + 索引 建成 %.1fs" % (time.perf_counter() - t0))
    HAS_RT_COL = True
except Exception as e:
    print("  runtime 生成列失败：%s" % e)
    HAS_RT_COL = False
c.commit()
c.execute("ANALYZE")
c.commit()

print("\n=== 补索引后 ===")
for key, col in CASES:
    t0 = med(c, q("m." + col), (0,))
    t1 = med(c, q("m." + col), (30000,))
    print("  %-12s 首屏 %7.2f（前 %7.2f） 深翻页 %7.2f（前 %7.2f）  %s"
          % (key, t0, before[key][0], t1, before[key][1],
             "TEMP B-TREE" if "TEMP B-TREE" in plan(c, q("m." + col), (0,)) else "走索引"))
if HAS_RT_COL:
    sql = ("SELECT m.id FROM media m WHERE m.parent_id IS NULL "
           "ORDER BY m.runtime_sec DESC, m.year DESC, m.id ASC LIMIT 60 OFFSET ?")
    print("  %-12s 首屏 %7.2f（前 %7.2f） 深翻页 %7.2f（前 %7.2f）  %s"
          % ("runtime(生成列)", med(c, sql, (0,)), before["runtime"][0],
             med(c, sql, (30000,)), before["runtime"][1], plan(c, sql, (0,))[:60]))

print("\n  文件 %.1f MB（补 7 条索引后，未 VACUUM）"
      % (os.path.getsize(COPY) / 1048576))
c.close()
