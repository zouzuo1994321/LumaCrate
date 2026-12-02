# -*- coding: utf-8 -*-
"""数据库体检（只读）：当前形态能不能撑住万部 / 五万部，瓶颈到底在哪。

**只读**：用 `mode=ro` 打开真实索引库，不建索引、不 ANALYZE、不写任何东西。
"""
import os
import sqlite3
import statistics
import time

DB = r"E:/【01】自研软件/【26-19】本地影视中心/index_data/media_center.db"
print("db:", DB)
print("size: %.1f MB" % (os.path.getsize(DB) / 1048576))

conn = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True, timeout=10)
conn.row_factory = sqlite3.Row
c = conn.cursor()


def one(sql, *a):
    return c.execute(sql, a).fetchone()[0]


print("\n=== 1. 文件级参数 ===")
for k in ("page_size", "page_count", "freelist_count", "journal_mode",
          "auto_vacuum", "encoding", "user_version", "synchronous"):
    try:
        print("  %-16s %s" % (k, one("PRAGMA %s" % k)))
    except Exception as e:
        print("  %-16s ERR %s" % (k, e))
print("  %-16s %.1f MB" % ("页面总量",
                          one("PRAGMA page_count") * one("PRAGMA page_size") / 1048576))

print("\n=== 2. 表行数 ===")
for t in ("media", "people", "media_people", "vector_overrides"):
    try:
        print("  %-18s %d" % (t, one("SELECT COUNT(*) FROM %s" % t)))
    except Exception as e:
        print("  %-18s ERR %s" % (t, e))
print("  media by kind      %s" % dict(
    (r[0], r[1]) for r in c.execute("SELECT kind, COUNT(*) FROM media GROUP BY kind")))
print("  media 顶层/子记录   %s / %s" % (
    one("SELECT COUNT(*) FROM media WHERE parent_id IS NULL"),
    one("SELECT COUNT(*) FROM media WHERE parent_id IS NOT NULL")))

print("\n=== 3. 空间占用（dbstat：表与索引各自占多少） ===")
rows = []
try:
    rows = c.execute("SELECT name, SUM(pgsize) FROM dbstat GROUP BY name "
                     "ORDER BY 2 DESC").fetchall()
    for r in rows:
        print("  %-34s %8.2f MB" % (r[0], r[1] / 1048576))
    print("  %-34s %8.2f MB" % ("合计", sum(r[1] for r in rows) / 1048576))
except Exception as e:
    print("  dbstat 不可用：", e)

print("\n=== 3b. media 表里的 overflow（大文本溢出页） ===")
try:
    for r in c.execute("SELECT pagetype, SUM(pgsize) FROM dbstat WHERE name='media' "
                       "GROUP BY pagetype ORDER BY 2 DESC"):
        print("  %-10s %8.2f MB" % (r[0], r[1] / 1048576))
except Exception as e:
    print("  ERR", e)

print("\n=== 4. 文本列体量（决定行宽 / 缓存命中率） ===")
q = ("SELECT COUNT(*), "
     "SUM(LENGTH(IFNULL(plot,''))), MAX(LENGTH(IFNULL(plot,''))), "
     "SUM(LENGTH(IFNULL(title,''))), "
     "SUM(LENGTH(IFNULL(tags,''))), "
     "SUM(LENGTH(IFNULL(genres,''))), "
     "SUM(LENGTH(IFNULL(file_path,''))) FROM media")
n, sp, mp, st, sg, sgg, sf = c.execute(q).fetchone()
print("  行数 %d" % n)
print("  plot   合计 %.2f MB  平均 %d 字  最长 %d 字" % (sp / 1048576, sp / n, mp))
print("  title  合计 %.2f MB  平均 %d 字" % (st / 1048576, st / n))
print("  tags   合计 %.2f MB  平均 %d 字" % (sg / 1048576, sg / n))
print("  genres 合计 %.2f MB  平均 %d 字" % (sgg / 1048576, sgg / n))
print("  path   合计 %.2f MB  平均 %d 字" % (sf / 1048576, sf / n))
print("  ⇒ 单行文本合计 ≈ %d 字 ≈ %.2f KB" % ((sp + st + sg + sgg + sf) / n,
                                              (sp + st + sg + sgg + sf) / n / 1024))

print("\n=== 5. 索引清单 ===")
idx = c.execute("SELECT name, tbl_name, IFNULL(sql,'(auto)') FROM sqlite_master "
                "WHERE type='index' ORDER BY tbl_name, name").fetchall()
for r in idx:
    print("  %-22s %-14s %s" % (r[0], r[1], r[2][:96]))
print("  共 %d 条索引" % len(idx))
try:
    st1 = c.execute("SELECT COUNT(*) FROM sqlite_stat1").fetchone()[0]
    print("  sqlite_stat1 行数 %d（0 = 从未 ANALYZE，规划器在猜）" % st1)
except Exception as e:
    print("  sqlite_stat1 不可用：", e)


def explain(label, sql, params=()):
    print("\n  -- %s" % label)
    for r in c.execute("EXPLAIN QUERY PLAN " + sql, params):
        print("     %s" % (r[3] if len(r) > 3 else tuple(r)))


def timeit(label, sql, params=(), n=3):
    ts = []
    for _ in range(n):
        t0 = time.perf_counter()
        c.execute(sql, params).fetchall()
        ts.append((time.perf_counter() - t0) * 1000)
    print("     %-46s %7.1f ms（中位）" % (label, statistics.median(ts)))
    return statistics.median(ts)


print("\n=== 6. 关键查询：执行计划 + 计时 ===")
WALL = ("SELECT m.* FROM media m WHERE m.parent_id IS NULL "
        "ORDER BY m.sort_title COLLATE NOCASE ASC, m.year DESC, m.id ASC "
        "LIMIT 60 OFFSET ?")
explain("影片墙 名称升序 首屏", WALL, (0,))
timeit("影片墙 名称升序 OFFSET 0", WALL, (0,))
timeit("影片墙 名称升序 OFFSET 30000", WALL, (30000,))

RECENT = ("SELECT m.* FROM media m WHERE m.parent_id IS NULL "
          "ORDER BY m.added_time DESC, m.year DESC, m.id ASC LIMIT 60 OFFSET ?")
explain("影片墙 最近添加 首屏", RECENT, (0,))
timeit("影片墙 最近添加 OFFSET 0", RECENT, (0,))
timeit("影片墙 最近添加 OFFSET 30000", RECENT, (30000,))

KW = "%パンスト%"
KSQL = ("SELECT COUNT(*) FROM media m WHERE m.parent_id IS NULL AND "
        "(m.title LIKE ? OR m.plot LIKE ? OR IFNULL(m.tags,'') LIKE ?)")
explain("关键词 count（title|plot|tags）", KSQL, (KW, KW, KW))
timeit("关键词 count（title|plot|tags）", KSQL, (KW, KW, KW))

KQ = ("SELECT m.id FROM media m WHERE m.parent_id IS NULL AND "
      "(m.title LIKE ? OR m.plot LIKE ? OR IFNULL(m.tags,'') LIKE ?) "
      "ORDER BY m.sort_title COLLATE NOCASE ASC, m.year DESC, m.id ASC LIMIT 60")
explain("关键词 首页 60 条", KQ, (KW, KW, KW))
timeit("关键词 首页 60 条", KQ, (KW, KW, KW))

PEOPLE_Q = ("SELECT p.id FROM people p WHERE p.role_type='Actor' "
            "ORDER BY p.pinned DESC, p.works DESC, p.name COLLATE NOCASE LIMIT 60")
explain("演员库 首屏 60", PEOPLE_Q)
timeit("演员库 首屏 60", PEOPLE_Q)

CREW = ("SELECT mp.media_id, p.* FROM media_people mp JOIN people p ON p.id=mp.person_id "
        "WHERE mp.media_id IN (%s)" % ",".join("?" * 60))
ids = [r[0] for r in c.execute("SELECT id FROM media WHERE parent_id IS NULL LIMIT 60")]
explain("cast_crew_map_ex（60 条 id）", CREW, ids)
timeit("cast_crew_map_ex（60 条 id）", CREW, ids)

print("\n=== 7. 冗余/一致性抽查 ===")
print("  people.works 与 media_people 实际不一致的人数：%d" % one(
    "SELECT COUNT(*) FROM people p WHERE COALESCE(p.works,0) <> "
    "(SELECT COUNT(DISTINCT CASE WHEN m.parent_id IS NULL THEN m.id ELSE m.parent_id END) "
    " FROM media_people mp JOIN media m ON m.id=mp.media_id WHERE mp.person_id=p.id)"))
print("  有 tags 的行数 %d / 有 genres 的行数 %d" % (
    one("SELECT COUNT(*) FROM media WHERE IFNULL(tags,'')<>''"),
    one("SELECT COUNT(*) FROM media WHERE IFNULL(genres,'')<>''")))
print("  people.meta 非空行数 %d" % one("SELECT COUNT(*) FROM people WHERE IFNULL(meta,'')<>''"))
print("  media 中 parent_id 指向不存在的行 %d" % one(
    "SELECT COUNT(*) FROM media m WHERE m.parent_id IS NOT NULL AND NOT EXISTS "
    "(SELECT 1 FROM media x WHERE x.id=m.parent_id)"))

conn.close()
print("\nDONE")
