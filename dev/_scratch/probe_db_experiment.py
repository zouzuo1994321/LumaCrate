# -*- coding: utf-8 -*-
"""数据库演进的对照实验（全部在 C: 副本上做，真实库只读不动）。

要回答三个问题：
  ① 少几条「死索引 / 重复索引」能省多少空间、会不会变慢？
  ② `plot` 这种大文本列留在主表里到底值不值（行宽 vs 回表）？
  ③ FTS5 / trigram 在本机 SQLite 上到底可不可用、代价多大？
"""
import os
import shutil
import sqlite3
import statistics
import time

SRC = r"E:/【01】自研软件/【26-19】本地影视中心/index_data/media_center.db"
TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_dbexp"
COPY = os.path.join(TMP, "media_center.db")

print("sqlite version:", sqlite3.sqlite_version)
print("threadsafety:", sqlite3.threadsafety)


def mbsize(p):
    return os.path.getsize(p) / 1048576 if os.path.exists(p) else 0.0


def median_ms(conn, sql, params=(), n=3):
    ts = []
    for _ in range(n):
        t0 = time.perf_counter()
        conn.execute(sql, params).fetchall()
        ts.append((time.perf_counter() - t0) * 1000)
    return statistics.median(ts)


os.makedirs(TMP, exist_ok=True)
if not os.path.exists(COPY):
    t0 = time.perf_counter()
    shutil.copy2(SRC, COPY)
    print("copy %.1f MB in %.1fs -> %.1f MB" % (mbsize(SRC), time.perf_counter() - t0,
                                                mbsize(COPY)))
# 副本上残留的 -wal/-shm 清掉，保证从单文件状态开始
for ext in ("-wal", "-shm"):
    try:
        os.remove(COPY + ext)
    except OSError:
        pass

WALL = ("SELECT m.* FROM media m WHERE m.parent_id IS NULL "
        "ORDER BY m.sort_title COLLATE NOCASE ASC, m.year DESC, m.id ASC "
        "LIMIT 60 OFFSET ?")
KW = "%パンスト%"
KSQL = ("SELECT COUNT(*) FROM media m WHERE m.parent_id IS NULL AND "
        "(m.title LIKE ? OR m.plot LIKE ? OR IFNULL(m.tags,'') LIKE ?)")

# ---------------- ① 折叠 test ----------------
conn = sqlite3.connect(COPY)
print("\n=== 基线（副本） ===")
print("  文件 %.1f MB" % mbsize(COPY))
base_wall = median_ms(conn, WALL, (0,))
base_deep = median_ms(conn, WALL, (30000,))
base_kw = median_ms(conn, KSQL, (KW, KW, KW))
print("  影片墙首屏 %.1f ms / OFFSET 30000 %.1f ms / 关键词 count %.1f ms"
      % (base_wall, base_deep, base_kw))

DEAD = ["idx_wall_title", "idx_wall_time", "idx_media_sort_title",
        "idx_media_title", "idx_media_kind"]
print("\n=== ① 砍掉「死索引 / 完全重复」后 ===")
print("  待砍：", DEAD)
for name in DEAD:
    try:
        conn.execute("DROP INDEX IF EXISTS %s" % name)
    except Exception as e:
        print("   DROP %s 失败：%s" % (name, e))
conn.commit()
print("  DROP 后（未 VACUUM）%.1f MB" % mbsize(COPY))
t0 = time.perf_counter()
conn.execute("VACUUM")
print("  VACUUM %.1fs → %.1f MB" % (time.perf_counter() - t0, mbsize(COPY)))
conn.execute("ANALYZE")
conn.commit()

after_wall = median_ms(conn, WALL, (0,))
after_deep = median_ms(conn, WALL, (30000,))
after_kw = median_ms(conn, KSQL, (KW, KW, KW))
print("  影片墙首屏 %.1f ms（前 %.1f）/ OFFSET 30000 %.1f ms（前 %.1f）/ 关键词 %.1f ms（前 %.1f）"
      % (after_wall, base_wall, after_deep, base_deep, after_kw, base_kw))
for label, sql, params in (
        ("最近添加首屏", "SELECT m.* FROM media m WHERE m.parent_id IS NULL "
                        "ORDER BY m.added_time DESC, m.year DESC, m.id ASC LIMIT 60", ()),
        ("按年份排序首屏", "SELECT m.* FROM media m WHERE m.parent_id IS NULL "
                          "ORDER BY m.year DESC, m.id ASC LIMIT 60", ()),
        ("按评分排序首屏", "SELECT m.* FROM media m WHERE m.parent_id IS NULL "
                          "ORDER BY m.rating DESC, m.year DESC, m.id ASC LIMIT 60", ())):
    print("  %-16s %.1f ms" % (label, median_ms(conn, sql, params)))

print("\n  -- 砍完后「按年份/评分」的执行计划（确认没退化成全表排序） --")
for label, sql in (
        ("按年份", "SELECT m.* FROM media m WHERE m.parent_id IS NULL "
                  "ORDER BY m.year DESC, m.id ASC LIMIT 60"),
        ("按评分", "SELECT m.* FROM media m WHERE m.parent_id IS NULL "
                  "ORDER BY m.rating DESC, m.year DESC, m.id ASC LIMIT 60")):
    print("   ", label, [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql)])

# ---------------- ② plot 拆表 ----------------
print("\n=== ② plot 留在主表里值不值 ===")
sel_all = "SELECT * FROM media WHERE parent_id IS NULL ORDER BY sort_title LIMIT 60"
sel_light = ("SELECT id,title,sort_title,year,rating,poster,fanart,thumb,library,"
             "genres,tags,file_size,added_time,favorite,play_count,collection "
             "FROM media WHERE parent_id IS NULL ORDER BY sort_title LIMIT 60")
a = median_ms(conn, sel_all, n=5)
b = median_ms(conn, sel_light, n=5)
print("  SELECT *（60 行）        %.2f ms" % a)
print("  只取列（去掉 plot/meta） %.2f ms" % b)
row = conn.execute("SELECT * FROM media LIMIT 1").fetchone()
cols = [d[0] for d in conn.execute("SELECT * FROM media LIMIT 1").description]
print("  media 共 %d 列" % len(cols))

# 真拆一次：把 plot 挪到副表，看主表能瘦多少
conn.execute("CREATE TABLE media_plot (media_id INTEGER PRIMARY KEY, plot TEXT)")
conn.execute("INSERT INTO media_plot SELECT id, plot FROM media WHERE IFNULL(plot,'')<>''")
conn.commit()
print("  media_plot 行数 %d，占 %.1f MB"
      % (conn.execute("SELECT COUNT(*) FROM media_plot").fetchone()[0],
         sum(r[1] for r in conn.execute(
             "SELECT name, SUM(pgsize)/1048576.0 FROM dbstat WHERE name='media_plot'")
         ) or 0))
conn.execute("UPDATE media SET plot=NULL")
conn.commit()
conn.execute("VACUUM")
print("  清空 media.plot + VACUUM 后文件 %.1f MB" % mbsize(COPY))
c = median_ms(conn, sel_all, n=5)
print("  SELECT *（60 行）%0.2f ms（拆前 %.2f）" % (c, a))

# ---------------- ③ FTS5 / trigram 可用性 ----------------
print("\n=== ③ FTS5 可用性 ===")
for label, ddl in (
        ("fts5 基本", "CREATE VIRTUAL TABLE t_fts USING fts5(title)"),
        ("fts5 unicode61", "CREATE VIRTUAL TABLE t_fu USING fts5(title, tokenize='unicode61')"),
        ("fts5 trigram", "CREATE VIRTUAL TABLE t_ft USING fts5(title, tokenize='trigram')"),
        ("fts5 porter", "CREATE VIRTUAL TABLE t_fp USING fts5(title, tokenize='porter')"),
):
    try:
        conn.execute(ddl)
        print("  [OK]   ", label)
    except Exception as e:
        print("  [FAIL] ", label, "->", e)

# trigram 能否真的加速 LIKE 子串
try:
    conn.execute("CREATE VIRTUAL TABLE t_tri USING fts5(title, tokenize='trigram')")
    conn.execute("INSERT INTO t_tri(title) SELECT IFNULL(title,'') FROM media")
    conn.commit()
    print("  trigram 试建成功：%d 行" % conn.execute("SELECT COUNT(*) FROM t_tri").fetchone()[0])
    sz = conn.execute("SELECT SUM(pgsize)/1048576.0 FROM dbstat WHERE name LIKE 't_tri%'").fetchone()[0]
    print("  trigram 索引体积 %.1f MB（纯 title，原表 title 文本 2.85 MB）" % (sz or 0))
    q = "SELECT COUNT(*) FROM t_tri WHERE title LIKE ?"
    print("  trigram + LIKE '%%パンスト%%'  %.2f ms" % median_ms(conn, q, (KW,), 3))
    print("  执行计划:", [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + q, (KW,))])
except Exception as e:
    print("  trigram 实验失败：", e)

conn.close()

# ---------------- ④ 一万行规模 ----------------
print("\n=== ④ 「万部」规模的实测（另建 1 万行库） ===")
SMALL = os.path.join(TMP, "small_10k.db")
for ext in ("", "-wal", "-shm"):
    try:
        os.remove(SMALL + ext)
    except OSError:
        pass
s = sqlite3.connect(SMALL)
s.executescript("""
CREATE TABLE media (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
 title TEXT NOT NULL, sort_title TEXT, year INTEGER, plot TEXT, rating REAL,
 poster TEXT, fanart TEXT, thumb TEXT, file_path TEXT, nfo_path TEXT, library TEXT,
 genres TEXT, season INTEGER, episode INTEGER, parent_id INTEGER, runtime TEXT,
 country TEXT, studio TEXT, file_size INTEGER, quality TEXT, tmdb_id TEXT,
 certification TEXT, collection TEXT, added_date TEXT, premiere TEXT,
 user_rating REAL, file_mtime REAL, favorite INTEGER DEFAULT 0,
 play_count INTEGER DEFAULT 0, last_played REAL, added_time REAL, tags TEXT);
""")
rows = s.execute("SELECT kind,title,sort_title,year,plot,rating,poster,fanart,thumb,"
                 "file_path,nfo_path,library,genres,parent_id,runtime,country,studio,"
                 "file_size,quality,certification,collection,added_date,premiere,"
                 "user_rating,favorite,play_count,added_time,tags "
                 "FROM media LIMIT 10000").fetchall() if False else None
s.close()

# 用真实库的 1 万行按同样 DDL 复制（含索引），这样口径才一致
for ext in ("", "-wal", "-shm"):
    try:
        os.remove(SMALL + ext)
    except OSError:
        pass
dst = sqlite3.connect(SMALL)
src = sqlite3.connect("file:%s?mode=ro" % SRC.replace("\\", "/"), uri=True)
ddl = [r[0] for r in src.execute(
    "SELECT sql FROM sqlite_master WHERE type IN ('table','index') AND sql IS NOT NULL "
    "AND name NOT LIKE 'sqlite_%'")]
for q in ddl:
    try:
        dst.execute(q)
    except Exception as e:
        print("   DDL 失败:", str(e)[:80])
cols = [r[1] for r in src.execute("PRAGMA table_info(media)")]
colsql = ",".join(cols)
src.execute("ATTACH DATABASE ? AS d", (SMALL,))
src.execute("INSERT INTO d.media (%s) SELECT %s FROM main.media WHERE parent_id IS NULL LIMIT 10000"
            % (colsql, colsql))
src.commit()
src.execute("DETACH DATABASE d")
dst.close()
src.close()

dst = sqlite3.connect(SMALL)
dst.execute("ANALYZE")
dst.commit()
print("  1 万行库文件 %.1f MB" % mbsize(SMALL))
print("  影片墙首屏            %.2f ms" % median_ms(dst, WALL, (0,)))
print("  影片墙 OFFSET 8000    %.2f ms" % median_ms(dst, WALL, (8000,)))
print("  关键词 count          %.2f ms" % median_ms(dst, KSQL, (KW, KW, KW)))
print("  关键词 首页 60        %.2f ms" % median_ms(
    dst, "SELECT m.id FROM media m WHERE m.parent_id IS NULL AND "
         "(m.title LIKE ? OR m.plot LIKE ? OR IFNULL(m.tags,'') LIKE ?) "
         "ORDER BY m.sort_title LIMIT 60", (KW, KW, KW)))
dst.close()
print("\nDONE  副本留在", TMP)
