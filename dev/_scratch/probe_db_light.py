# -*- coding: utf-8 -*-
"""最后两问：
① 走索引的 60 行，`SELECT m.*` 与只取列表列差多少（决定列表页要不要 light=True）
② 「时长」排序能否用 VIRTUAL 生成列 + 索引（STORED 加不上去）
"""
import os
import sqlite3
import statistics
import time

COPT = r"C:/Users/zouzu/AppData/Local/Temp/lmc_dbexp2/c.db"
c = sqlite3.connect(COPT)
print("副本 %.1f MB" % (os.path.getsize(COPT) / 1048576))


def med(sql, params=(), n=5):
    ts = []
    for _ in range(n):
        t0 = time.perf_counter()
        rows = c.execute(sql, params).fetchall()
        ts.append((time.perf_counter() - t0) * 1000)
    return statistics.median(ts), len(rows)


print("\n=== ① SELECT * vs 列表列（都走 idx_wallp_title） ===")
full = ("SELECT m.* FROM media m WHERE m.parent_id IS NULL "
        "ORDER BY m.sort_title COLLATE NOCASE ASC, m.year DESC, m.id ASC LIMIT 60 OFFSET ?")
light = ("SELECT m.id, m.kind, m.title, m.sort_title, m.year, m.rating, m.user_rating, "
         "m.poster, m.fanart, m.thumb, m.genres, m.tags, m.file_size, m.added_time, "
         "m.favorite, m.play_count, m.collection, m.parent_id, m.runtime, m.quality "
         "FROM media m WHERE m.parent_id IS NULL "
         "ORDER BY m.sort_title COLLATE NOCASE ASC, m.year DESC, m.id ASC LIMIT 60 OFFSET ?")
for off in (0, 30000):
    a, na = med(full, (off,))
    b, nb = med(light, (off,))
    print("  OFFSET %-6d  SELECT * %6.2f ms / 列表列 %6.2f ms  （%d 行）"
          % (off, a, b, na))
sz = c.execute("SELECT SUM(LENGTH(IFNULL(plot,''))) FROM (SELECT plot FROM media WHERE "
               "parent_id IS NULL ORDER BY sort_title LIMIT 60)").fetchone()[0]
print("  这 60 行的 plot 文本合计 %.1f KB" % (sz / 1024))

print("\n=== ② runtime 排序：VIRTUAL 生成列 + 索引 ===")
RT = ("CAST(substr(IFNULL(m.runtime,''),1,2) AS INTEGER)*3600"
      "+ CAST(substr(IFNULL(m.runtime,''),4,2) AS INTEGER)*60"
      "+ CAST(substr(IFNULL(m.runtime,''),7,2) AS INTEGER)")
base_q = ("SELECT m.id FROM media m WHERE m.parent_id IS NULL "
          "ORDER BY %s DESC, m.year DESC, m.id ASC LIMIT 60 OFFSET ?" % RT)
t0, _ = med(base_q, (0,))
print("  现在（表达式排序）首屏 %.2f ms" % t0)
try:
    c.execute("ALTER TABLE media ADD COLUMN runtime_sec INTEGER GENERATED ALWAYS AS "
              "(CAST(substr(IFNULL(runtime,''),1,2) AS INTEGER)*3600 "
              "+ CAST(substr(IFNULL(runtime,''),4,2) AS INTEGER)*60 "
              "+ CAST(substr(IFNULL(runtime,''),7,2) AS INTEGER)) VIRTUAL")
    print("  加 VIRTUAL 生成列 OK")
    c.execute("CREATE INDEX IF NOT EXISTS idx_wallp_runtime ON media(parent_id, runtime_sec DESC, year DESC, id ASC)")
    c.commit()
    c.execute("ANALYZE")
    c.commit()
    q2 = ("SELECT m.id FROM media m WHERE m.parent_id IS NULL "
          "ORDER BY m.runtime_sec DESC, m.year DESC, m.id ASC LIMIT 60 OFFSET ?")
    t1, _ = med(q2, (0,))
    t2, _ = med(q2, (30000,))
    pl = " | ".join(r[3] for r in c.execute("EXPLAIN QUERY PLAN " + q2, (0,)))
    print("  VIRTUAL + 索引后 首屏 %.2f ms（前 %.2f） 深翻页 %.2f ms  %s"
          % (t1, t0, t2, pl[:70]))
    print("  文件 %.1f MB" % (os.path.getsize(COPT) / 1048576))
except Exception as e:
    print("  失败：%s" % e)

print("\n=== ③ 索引总账（当前副本已含 7 条新增） ===")
rows = c.execute("SELECT name, SUM(pgsize)/1048576.0 FROM dbstat WHERE name NOT LIKE 'sqlite_%' "
                 "GROUP BY name ORDER BY 2 DESC LIMIT 12").fetchall()
for r in rows:
    print("  %-24s %6.2f MB" % (r[0], r[1]))
c.close()
