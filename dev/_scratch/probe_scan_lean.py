# -*- coding: utf-8 -*-
"""v2.0.15 调研（精简版）：单次 SMB 往返的单价 + 「一条没变的片子」现在的真实开销。

上一版探针在 Y: 上整盘 walk，跑了 8 分钟还没进到第 ③ 步 —— 这本身就是结论：
**Y:/X: 都是网络映射盘（GetDriveType=4），每目录 200~450ms**。
所以这里只挑 3 个真实影片目录，逐项量「一次解析要几个往返」。

只读：db 用**临时副本**（绝不写真实索引）。
"""
import json
import os
import shutil
import sqlite3
import statistics
import sys
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
TMP = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Temp",
                   "lmc_probe_scan")
os.makedirs(TMP, exist_ok=True)

DB = os.path.join(ROOT, "index_data", "media_center.db")
DBX = os.path.join(TMP, "copy.db")
for suffix in ("", "-wal", "-shm"):
    src, dst = DB + suffix, DBX + suffix
    if os.path.exists(src):
        shutil.copy2(src, dst)


def bench(fn, n=8, warm=1):
    for _ in range(warm):
        try:
            fn()
        except Exception:
            pass
    ts = []
    for _ in range(n):
        t = time.perf_counter()
        try:
            fn()
        except Exception:
            pass
        ts.append((time.perf_counter() - t) * 1000)
    return statistics.median(ts), max(ts)


con = sqlite3.connect("file:%s?mode=ro" % DBX.replace("\\", "/"), uri=True)
con.row_factory = sqlite3.Row
rows = con.execute(
    "SELECT file_path, file_mtime, poster, title FROM media "
    "WHERE library='Javlibrary' AND file_path LIKE '%.mp4' "
    "AND poster IS NOT NULL AND poster<>'' LIMIT 4").fetchall()
con.close()
print("样本 %d 条" % len(rows))
print("=" * 74)

import database as db          # noqa: E402
import scanner                 # noqa: E402
import nfo_parser as nfo_mod          # noqa: E402

db.db_path = lambda: DBX

for r in rows:
    fp = r["file_path"]
    folder = os.path.dirname(fp)
    if not os.path.isdir(folder):
        print("跳过（目录不在）", folder)
        continue
    nfo_p = os.path.join(folder, "movie.nfo")
    print()
    print("■ %s" % folder)
    print("  视频 %s" % os.path.basename(fp))

    # --- 单次系统调用单价 ---
    m, mx = bench(lambda: os.stat(fp))
    print("  os.stat(视频)                 %7.1f ms  (最差 %.1f)" % (m, mx))
    m2, _ = bench(lambda: os.stat(fp), n=8)
    m, mx = bench(lambda: os.scandir(folder).__next__().name)
    print("  os.scandir(目录)              %7.1f ms  (最差 %.1f)" % (m, mx))

    def full_scandir():
        with os.scandir(folder) as it:
            return [(e.name, e.is_file(), e.stat().st_size, e.stat().st_mtime) for e in it]
    m, mx = bench(full_scandir)
    print("  scandir 一次拿全(size+mtime)  %7.1f ms  (最差 %.1f)" % (m, mx))

    m, mx = bench(lambda: os.listdir(folder))
    print("  os.listdir(目录)              %7.1f ms  (最差 %.1f)" % (m, mx))

    m, mx = bench(lambda: os.path.exists(os.path.join(folder, "绝对不存在的图.jpg")))
    print("  os.path.exists(不存在的图)    %7.1f ms  (最差 %.1f)" % (m, mx))

    if os.path.exists(nfo_p):
        m, mx = bench(lambda: os.path.getsize(nfo_p))
        print("  os.path.getsize(nfo)          %7.1f ms  (最差 %.1f)" % (m, mx))
        m, mx = bench(lambda: open(nfo_p, "rb").read(), n=5)
        print("  open+read(nfo)                %7.1f ms  (最差 %.1f)" % (m, mx))
        m, mx = bench(lambda: nfo_mod.parse_movie(nfo_p), n=5)
        print("  nfo.parse_movie()             %7.1f ms  (最差 %.1f)" % (m, mx))

    # --- 现在的真实开销：走完整 _do_movie（mode=new，这条片子没变） ---
    counts = {"movie": 0, "tvshow": 0, "episode": 0}
    t = time.perf_counter()
    db_sel = None
    try:
        scanner._do_movie(folder, os.path.dirname(folder), counts, None, "Javlibrary", "new")
        dt_now = (time.perf_counter() - t) * 1000
        print("  ⇒ 现在：_do_movie(mode=new)  %7.1f ms   （没变也要走完整条链路）" % dt_now)
    except Exception as e:
        print("  _do_movie 失败：%s" % e)
        dt_now = None

    # --- 优化后：一次 stat 决定「跳过」 ---
    t = time.perf_counter()
    try:
        st = os.stat(fp)
        old = r["file_mtime"]
        skip = old is not None and abs(st.st_mtime - float(old)) < 1
        dt_fast = (time.perf_counter() - t) * 1000
        print("  ⇒ 优化：一次 stat + 比 mtime %7.1f ms   跳过=%s" % (dt_fast, skip))
    except OSError as e:
        print("  stat 失败", e)

    # --- 纯 DB 侧：按 file_path 取一行 ---
    m, mx = bench(lambda: db.media_id_by_path(fp), n=5)
    print("  DB: media_id_by_path()        %7.4f ms  (本地 sqlite，看是否真便宜)" % m)

print()
print("=" * 74)
print("库规模（临时副本，只读）")
con = sqlite3.connect("file:%s?mode=ro" % DBX.replace("\\", "/"), uri=True)
for q, label in (
    ("SELECT COUNT(*) FROM media", "media 总行"),
    ("SELECT COUNT(*) FROM media WHERE library='Javlibrary'", "Javlibrary"),
    ("SELECT COUNT(*) FROM media WHERE parent_id IS NULL", "顶层影片"),
    ("SELECT COUNT(*) FROM media_people", "media_people"),
    ("SELECT COUNT(*) FROM media WHERE poster IS NULL OR poster=''", "没有海报"),
    ("SELECT COUNT(*) FROM media WHERE file_mtime IS NULL", "缺 file_mtime"),
):
    print("  %-14s %s" % (label, con.execute(q).fetchone()[0]))
print("  file_path 上的索引：",
      [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='index' "
                                 "AND tbl_name='media'")])
con.close()
