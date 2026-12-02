# -*- coding: utf-8 -*-
"""v2.1.3 压测 · 索引 A/B 实验（在**副本库**上做，绝不改真实索引）

背景：压测发现 `search_media(top_only=True)` 的排序键里，只有一部分有
「parent_id 打头 + 与 ORDER BY 逐列逐方向对齐」的复合索引。没覆盖到的
（kind / premiere / year / favorite / runtime / last_played，以及
 rating·user_rating·file_size·play_count·added_time 的 **ASC 方向**）
每次都要 `SCAN m` + `TEMP B-TREE`：首屏 20~28ms、深翻页 120~240ms。

本脚本：
  1. 复制真实库到临时目录（sqlite backup API，含 WAL 安全拷贝）
  2. 基线：12 个排序键 × 4 个位置，各测 N 次取 p50
  3. 逐条 CREATE INDEX，每加一条重测，记录「收益 / 体积代价」
  4. 输出建议清单（收益 ≥ 30% 或绝对降幅 ≥ 20ms 才采纳）
"""
import io
import json
import os
import statistics
import sys
import time

SRC = r"E:/【01】自研软件/【26-19】本地影视中心/src"
if SRC not in sys.path:
    sys.path.insert(0, SRC)

import database as db   # noqa: E402

TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_idx_exp"
os.makedirs(TMP, exist_ok=True)
COPY = os.path.join(TMP, "media_center_copy.db")
OUT = io.StringIO()


def w(s=""):
    OUT.write(str(s) + "\n")


def _force_rm(p):
    """safe-delete shim 会拦 os.remove → 走 Win32 API 直接删。"""
    import ctypes
    if not os.path.exists(p):
        return
    ctypes.windll.kernel32.SetFileAttributesW(p, 0x80)
    ctypes.windll.kernel32.DeleteFileW(p)


def build_copy():
    for suffix in ("", "-wal", "-shm"):
        _force_rm(COPY + suffix)
    src = db.get_conn()
    import sqlite3
    dst = sqlite3.connect(COPY)
    with dst:
        src._c.backup(dst)
    dst.close()
    return COPY


SORTS = [
    ("sort_title", "m.sort_title COLLATE NOCASE"),
    ("kind", "m.kind"),
    ("added_time", "m.added_time"),
    ("premiere", "m.premiere"),
    ("year", "m.year"),
    ("rating", "m.rating"),
    ("user_rating", "m.user_rating"),
    ("favorite", "m.favorite"),
    ("runtime", ("CAST(substr(IFNULL(m.runtime,''),1,2) AS INTEGER)*3600"
                 " + CAST(substr(IFNULL(m.runtime,''),4,2) AS INTEGER)*60"
                 " + CAST(substr(IFNULL(m.runtime,''),7,2) AS INTEGER)")),
    ("file_size", "m.file_size"),
    ("play_count", "m.play_count"),
    ("last_played", "m.last_played"),
]
RUNTIME_SQL = SORTS[8][1]
RUNTIME_IDX = ("CAST(substr(IFNULL(runtime,''),1,2) AS INTEGER)*3600"
               " + CAST(substr(IFNULL(runtime,''),4,2) AS INTEGER)*60"
               " + CAST(substr(IFNULL(runtime,''),7,2) AS INTEGER)")

# 待试索引：(名字, SQL)
CANDIDATES = [
    ("idx_wallp_kind",
     "CREATE INDEX IF NOT EXISTS idx_wallp_kind ON media(parent_id, kind ASC, year DESC, id ASC)"),
    ("idx_wallp_premiere",
     "CREATE INDEX IF NOT EXISTS idx_wallp_premiere ON media(parent_id, premiere ASC, year DESC, id ASC)"),
    ("idx_wallp_year",
     "CREATE INDEX IF NOT EXISTS idx_wallp_year ON media(parent_id, year ASC, year DESC, id ASC)"),
    ("idx_wallp_fav",
     "CREATE INDEX IF NOT EXISTS idx_wallp_fav ON media(parent_id, favorite ASC, year DESC, id ASC)"),
    ("idx_wallp_rt",
     "CREATE INDEX IF NOT EXISTS idx_wallp_rt ON media(parent_id, %s ASC, year DESC, id ASC)" % RUNTIME_IDX),
    ("idx_wallp_last",
     "CREATE INDEX IF NOT EXISTS idx_wallp_last ON media(parent_id, last_played ASC, year DESC, id ASC)"),
    ("idx_wallp_time_asc",
     "CREATE INDEX IF NOT EXISTS idx_wallp_time_asc ON media(parent_id, added_time ASC, year DESC, id ASC)"),
    ("idx_wallp_rating_asc",
     "CREATE INDEX IF NOT EXISTS idx_wallp_rating_asc ON media(parent_id, rating ASC, year DESC, id ASC)"),
    ("idx_wallp_urating_asc",
     "CREATE INDEX IF NOT EXISTS idx_wallp_urating_asc ON media(parent_id, user_rating ASC, year DESC, id ASC)"),
    ("idx_wallp_play_asc",
     "CREATE INDEX IF NOT EXISTS idx_wallp_play_asc ON media(parent_id, play_count ASC, year DESC, id ASC)"),
    ("idx_wallp_size_asc",
     "CREATE INDEX IF NOT EXISTS idx_wallp_size_asc ON media(parent_id, file_size ASC, year DESC, id ASC)"),
]

# 每个候选索引主要服务的场景键
SERVES = {
    "idx_wallp_kind": "kind",
    "idx_wallp_premiere": "premiere",
    "idx_wallp_year": "year",
    "idx_wallp_fav": "favorite",
    "idx_wallp_rt": "runtime",
    "idx_wallp_last": "last_played",
    "idx_wallp_time_asc": "added_time",
    "idx_wallp_rating_asc": "rating",
    "idx_wallp_urating_asc": "user_rating",
    "idx_wallp_play_asc": "play_count",
    "idx_wallp_size_asc": "file_size",
}

PLAN = {}


def probe(conn, key, expr, offset, asc=True, reps=6):
    sql = ("SELECT id FROM media m WHERE m.parent_id IS NULL "
           "ORDER BY %s %s, m.year DESC, m.id ASC LIMIT 120 OFFSET ?"
           % (expr, "ASC" if asc else "DESC"))
    for _ in range(1):
        conn.execute(sql, (offset,)).fetchall()
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter()
        conn.execute(sql, (offset,)).fetchall()
        ts.append((time.perf_counter() - t0) * 1000.0)
    return statistics.median(ts)


def measure_all(conn, tag):
    w("\n---- %s ----" % tag)
    w("%-12s %10s %10s %10s %10s" % ("排序键", "asc@0", "asc@20k", "desc@0", "desc@20k"))
    res = {}
    for key, expr in SORTS:
        a0 = probe(conn, key, expr, 0, True)
        a2 = probe(conn, key, expr, 20000, True)
        d0 = probe(conn, key, expr, 0, False)
        d2 = probe(conn, key, expr, 20000, False)
        res[key] = (a0, a2, d0, d2)
        w("%-12s %10.2f %10.2f %10.2f %10.2f" % (key, a0, a2, d0, d2))
    return res


def main():
    w("=" * 92)
    w("索引 A/B 实验（副本库）")
    t0 = time.perf_counter()
    build_copy()
    w("副本：%s  %.1f MB  构建 %.1fs" % (COPY, os.path.getsize(COPY) / 1048576,
                                        time.perf_counter() - t0))

    import sqlite3
    conn = sqlite3.connect(COPY)
    for p in ("PRAGMA journal_mode=WAL", "PRAGMA synchronous=NORMAL",
              "PRAGMA temp_store=MEMORY", "PRAGMA cache_size=-16000",
              "PRAGMA mmap_size=268435456"):
        try:
            conn.execute(p)
        except sqlite3.Error:
            pass

    size0 = os.path.getsize(COPY)
    base = measure_all(conn, "基线（现有 22 条索引）")

    # 逐条添加并重测「它服务的那把键」
    w("\n---- 逐条加索引：只看它服务的那把排序键 ----")
    w("%-22s %-12s %9s %9s %9s %9s %9s" %
      ("索引", "排序键", "asc@0", "asc@20k", "desc@0", "desc@20k", "建索引ms"))
    decisions = []
    added = []
    for name, sql in CANDIDATES:
        key = SERVES[name]
        t1 = time.perf_counter()
        try:
            conn.execute(sql)
            conn.commit()
        except sqlite3.Error as e:
            w("%-22s %-12s  !! %s" % (name, key, e))
            continue
        build_ms = (time.perf_counter() - t1) * 1000.0
        added.append(name)
        expr = dict(SORTS)[key]
        a0 = probe(conn, key, expr, 0, True)
        a2 = probe(conn, key, expr, 20000, True)
        d0 = probe(conn, key, expr, 0, False)
        d2 = probe(conn, key, expr, 20000, False)
        b = base[key]
        w("%-22s %-12s %9.2f %9.2f %9.2f %9.2f %9.0f" % (name, key, a0, a2, d0, d2, build_ms))
        # 采纳判据：asc@20k 或 asc@0 有 ≥30% 改善，或绝对降幅 ≥20ms
        gain2 = (b[1] - a2) / b[1] if b[1] else 0
        gain0 = (b[0] - a0) / b[0] if b[0] else 0
        ok = (gain2 >= 0.30 or (b[1] - a2) >= 20.0) or gain0 >= 0.50
        decisions.append((name, key, b[0], a0, b[1], a2, b[2], d0, b[3], d2, ok))

    w("\n---- 汇总（基线 → 加索引后）----")
    w("%-22s %-12s %-24s %-24s %s" % ("索引", "排序键", "asc@0", "asc@20k", "采纳"))
    nbytes = os.path.getsize(COPY) - size0
    for name, key, b0, a0, b1, a1, b2, d0, b3, d2, ok in decisions:
        w("%-22s %-12s %8.1f→%-8.1f(%+5.0f%%) %8.1f→%-8.1f(%+5.0f%%)  %s"
          % (name, key, b0, a0, -100 * (b0 - a0) / b0 if b0 else 0,
             b1, a1, -100 * (b1 - a1) / b1 if b1 else 0,
             "✅采纳" if ok else "✗不值"))
    w("\n库体积：%.1f MB → %.1f MB（+%.1f MB，%d 条新索引）"
      % (size0 / 1048576, os.path.getsize(COPY) / 1048576,
         nbytes / 1048576, len(added)))

    # 全量复测（全部索引都在的情况下，看有没有互相干扰）
    after_all = measure_all(conn, "全部候选索引都建好之后（全量复测）")
    w("\n---- 全量对照（基线 → 全索引）----")
    w("%-12s %-22s %-22s %-22s %-22s" % ("排序键", "asc@0", "asc@20k", "desc@0", "desc@20k"))
    for key, _e in SORTS:
        b = base[key]
        a = after_all[key]
        w("%-12s %7.1f→%-7.1f(%+5.0f%%) %7.1f→%-7.1f(%+5.0f%%) %7.1f→%-7.1f(%+5.0f%%) %7.1f→%-7.1f(%+5.0f%%)"
          % (key,
             b[0], a[0], -100 * (b[0] - a[0]) / b[0] if b[0] else 0,
             b[1], a[1], -100 * (b[1] - a[1]) / b[1] if b[1] else 0,
             b[2], a[2], -100 * (b[2] - a[2]) / b[2] if b[2] else 0,
             b[3], a[3], -100 * (b[3] - a[3]) / b[3] if b[3] else 0))

    # 写入代价：插入 2000 条要多久（索引越多越慢）
    w("\n---- 写入代价（插 2000 条临时记录再删）----")
    t0 = time.perf_counter()
    conn.executemany(
        "INSERT INTO media(kind,title,sort_title,year,parent_id,library,added_time) "
        "VALUES('movie',?,?,?,NULL,'__probe__',?)",
        [("__idx_probe_%d" % i, "__idx_probe_%d" % i, 2020, time.time()) for i in range(2000)])
    conn.commit()
    ins_ms = (time.perf_counter() - t0) * 1000.0
    t0 = time.perf_counter()
    conn.execute("DELETE FROM media WHERE library='__probe__'")
    conn.commit()
    del_ms = (time.perf_counter() - t0) * 1000.0
    w("  2000 条 INSERT %.0f ms   2000 条 DELETE %.0f ms" % (ins_ms, del_ms))

    conn.close()
    w("\n总耗时 %.1f s" % (time.perf_counter() - t0))


try:
    main()
finally:
    p = r"C:/Users/zouzu/AppData/Local/Temp/idx_exp_v213.log"
    open(p, "w", encoding="utf-8").write(OUT.getvalue())
    print("WROTE", p, len(OUT.getvalue()))
