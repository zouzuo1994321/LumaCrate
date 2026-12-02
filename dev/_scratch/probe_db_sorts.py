# -*- coding: utf-8 -*-
"""系统体检：13 个排序键是否都能走索引（项目铁律「排序必须与索引逐列对齐」）。

真实库只读；另外在副本上试建缺的索引看收益。
"""
import os
import sqlite3
import statistics
import time

SRC = r"E:/【01】自研软件/【26-19】本地影视中心/index_data/media_center.db"
COPT = r"C:/Users/zouzu/AppData/Local/Temp/lmc_dbexp/media_center.db"

SORTS = [
    ("sort_title", "m.sort_title COLLATE NOCASE"),
    ("kind", "m.kind"),
    ("added_time", "m.added_time"),
    ("premiere", "m.premiere"),
    ("year", "m.year"),
    ("rating", "m.rating"),
    ("user_rating", "m.user_rating"),
    ("favorite", "m.favorite"),
    ("runtime", "CAST(substr(IFNULL(m.runtime,''),1,2) AS INTEGER)*3600"),
    ("file_size", "m.file_size"),
    ("play_count", "m.play_count"),
    ("last_played", "m.last_played"),
]


def plan(conn, sql, params=()):
    return [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql, params)]


def med(conn, sql, params=(), n=3):
    ts = []
    for _ in range(n):
        t0 = time.perf_counter()
        conn.execute(sql, params).fetchall()
        ts.append((time.perf_counter() - t0) * 1000)
    return statistics.median(ts)


conn = sqlite3.connect("file:%s?mode=ro" % SRC.replace("\\", "/"), uri=True)
print("=== 真实库：13 个排序键 × 首屏 / 深翻页 ===")
print("%-13s %9s %9s   %s" % ("排序键", "首屏ms", "深翻页ms", "执行计划"))
bad = []
for key, expr in SORTS:
    sql = ("SELECT m.id FROM media m WHERE m.parent_id IS NULL "
           "ORDER BY %s DESC, m.year DESC, m.id ASC LIMIT 60 OFFSET ?" % expr)
    p0 = plan(conn, sql, (0,))
    t0 = med(conn, sql, (0,))
    t1 = med(conn, sql, (30000,))
    flag = "TEMP B-TREE" in " ".join(p0)
    print("%-13s %9.2f %9.2f   %s%s" % (key, t0, t1, " ".join(p0)[:78],
                                        "   ← 全表排序" if flag else ""))
    if flag:
        bad.append((key, expr, t0, t1))
conn.close()

print("\n走全表排序的键：", [b[0] for b in bad])

print("\n=== 副本上补索引看收益 ===")
if os.path.exists(COPT):
    c2 = sqlite3.connect(COPT)
    for key, expr, t0, t1 in bad:
        if key in ("runtime",):        # 表达式排序，普通索引帮不上
            print("  %-12s 跳过（表达式排序，需要生成列）" % key)
            continue
        name = "idx_wallp_" + key
        sql = ("CREATE INDEX IF NOT EXISTS %s ON media(parent_id, %s DESC, year DESC, id ASC)"
               % (name, expr))
        try:
            t = time.perf_counter()
            c2.execute(sql)
            c2.commit()
            print("  建 %-22s %.1fs" % (name, time.perf_counter() - t))
        except Exception as e:
            print("  建 %s 失败：%s" % (name, e))
    c2.execute("ANALYZE")
    c2.commit()
    print("\n  补完索引后：")
    for key, expr, t0, t1 in bad:
        sql = ("SELECT m.id FROM media m WHERE m.parent_id IS NULL "
               "ORDER BY %s DESC, m.year DESC, m.id ASC LIMIT 60 OFFSET ?"
               % ("CAST(substr(IFNULL(m.runtime,''),1,2) AS INTEGER)*3600"
                  if key == "runtime" else expr))
        p0 = plan(c2, sql, (0,))
        print("  %-12s 首屏 %6.2f ms（前 %.2f） 深翻页 %6.2f ms（前 %.2f）  %s"
              % (key, med(c2, sql, (0,)), t0, med(c2, sql, (30000,)), t1,
                 "TEMP B-TREE" if "TEMP B-TREE" in " ".join(p0) else "走索引"))
    print("\n  文件 %.1f MB" % (os.path.getsize(COPT) / 1048576))
    c2.close()

print("\n=== 写放大：索引数量 vs 扫描写入 ===")
if os.path.exists(COPT):
    for label, drop in (("现状 32 条索引", []),
                        ("瘦身后 26 条", ["idx_wall_title", "idx_wall_time",
                                          "idx_media_sort_title", "idx_media_title",
                                          "idx_media_kind"])):
        c3 = sqlite3.connect(COPT)
        for d in drop:
            c3.execute("DROP INDEX IF EXISTS %s" % d)
        c3.commit()
        # 模拟扫描写入：1000 次 UPSERT（改 file_mtime 触发 UPDATE 路径）
        rows = c3.execute("SELECT id FROM media WHERE parent_id IS NULL LIMIT 1000").fetchall()
        t0 = time.perf_counter()
        for (mid,) in rows:
            c3.execute("UPDATE media SET file_mtime=? WHERE id=?", (time.time(), mid))
        c3.commit()
        dt = time.perf_counter() - t0
        print("  %-14s 1000 次 UPDATE  %.0f ms（%.2f ms/条）" % (label, dt * 1000, dt))
        c3.close()
