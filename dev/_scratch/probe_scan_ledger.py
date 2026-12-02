# -*- coding: utf-8 -*-
"""v2.0.15 调研（三）：把「一条没变的片子」的系统调用账单逐笔记账。

用包装器替换 os.stat / os.path.getsize / getmtime / listdir / scandir / open，
对真实影片目录跑一次 `scanner._do_movie(mode="new")`，数出每一笔调用**几次、各多久**。
只读；db 指向临时副本。
"""
import builtins
import os
import shutil
import sqlite3
import sys
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
TMP = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Temp", "lmc_probe_scan")
os.makedirs(TMP, exist_ok=True)
DBX = os.path.join(TMP, "copy.db")
if not os.path.exists(DBX):
    shutil.copy2(os.path.join(ROOT, "index_data", "media_center.db"), DBX)

# ---------- 记账 ----------
LEDGER = []
_enabled = [False]


def _wrap(mod, name, label, qual=None):
    orig = getattr(mod, name)

    def inner(*a, **k):
        if not _enabled[0]:
            return orig(*a, **k)
        t = time.perf_counter()
        try:
            return orig(*a, **k)
        finally:
            LEDGER.append((label, (time.perf_counter() - t) * 1000,
                           os.path.basename(str(a[0])) if a else ""))
    setattr(mod, name, inner)
    return orig


_wrap(os, "stat", "os.stat")
_wrap(os, "scandir", "os.scandir")
_wrap(os, "listdir", "os.listdir")
_wrap(os.path, "getsize", "os.path.getsize")
_wrap(os.path, "getmtime", "os.path.getmtime")
_wrap(os.path, "exists", "os.path.exists")
_wrap(os.path, "isdir", "os.path.isdir")

_orig_open = builtins.open


def _open(*a, **k):
    if not _enabled[0] or len(a) > 1 and "b" not in str(a[1]) and "+" not in str(a[1] or ""):
        return _orig_open(*a, **k)
    t = time.perf_counter()
    try:
        return _orig_open(*a, **k)
    finally:
        LEDGER.append(("open(file)", (time.perf_counter() - t) * 1000,
                       os.path.basename(str(a[0]))))


builtins.open = _open

import database as db          # noqa: E402
import scanner                 # noqa: E402
import nfo_parser as nfo_mod   # noqa: E402

db.db_path = lambda: DBX

con = sqlite3.connect("file:%s?mode=ro" % DBX.replace("\\", "/"), uri=True)
con.row_factory = sqlite3.Row
rows = con.execute(
    "SELECT file_path FROM media WHERE library='Javlibrary' AND file_path LIKE '%.mp4' "
    "AND poster IS NOT NULL AND poster<>'' LIMIT 3").fetchall()
con.close()

for r in rows:
    fp = r["file_path"]
    folder = os.path.dirname(fp)
    if not os.path.isdir(folder):
        continue
    # 找一个真实存在的 .nfo（同名片名 nfo / movie.nfo）
    nfos = [f for f in os.listdir(folder) if f.lower().endswith(".nfo")]
    print()
    print("■ %s" % folder)
    print("  nfo: %s" % (nfos or "（无）"))

    LEDGER.clear()
    counts = {"movie": 0, "tvshow": 0, "episode": 0}
    _enabled[0] = True
    t0 = time.perf_counter()
    try:
        scanner._do_movie(folder, os.path.dirname(folder), counts, None, "Javlibrary", "new")
    except Exception as e:
        print("  _do_movie 异常：%s" % e)
    total = (time.perf_counter() - t0) * 1000
    _enabled[0] = False

    agg = {}
    for label, dt, nm in LEDGER:
        a = agg.setdefault(label, [0, 0.0, []])
        a[0] += 1
        a[1] += dt
        a[2].append((dt, nm))
    print("  ---- 一次 _do_movie(mode=new) 共 %.0f ms ----" % total)
    for label, (n, dt, items) in sorted(agg.items(), key=lambda kv: -kv[1][1]):
        print("   %-18s %2d 次  合计 %7.1f ms   明细 %s"
              % (label, n, dt, ["%s=%.1f" % (nm, d) for d, nm in items[:6]]))
    print("   合计调用 %d 次" % sum(v[0] for v in agg.values()))

print()
print("=" * 70)
print("对照：同一目录只做一次 scandir（并保留 DirEntry）能拿到什么")
for r in rows[:1]:
    folder = os.path.dirname(r["file_path"])
    t = time.perf_counter()
    with os.scandir(folder) as it:
        info = [(e.name, e.is_file(), e.stat().st_size, e.stat().st_mtime) for e in it]
    print("  %.2f ms，拿到 %d 个条目，每个都带 size+mtime：" % (
        (time.perf_counter() - t) * 1000, len(info)))
    for x in info[:4]:
        print("    ", x)

# ---- 顺带量 nfo 解析 ----
print()
print("nfo 解析成本：")
for r in rows:
    folder = os.path.dirname(r["file_path"])
    for f in os.listdir(folder):
        if f.lower().endswith(".nfo"):
            p = os.path.join(folder, f)
            t = time.perf_counter()
            nfo_mod.parse_movie(p)
            dt = (time.perf_counter() - t) * 1000
            print("   %-40s %7.1f ms" % (f, dt))
            break
