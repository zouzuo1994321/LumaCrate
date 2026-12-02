# -*- coding: utf-8 -*-
"""v2.0.15 调研（六）：两个决定性小问题。

Q1. `DirEntry.stat()` 是不是**白拿**（不发额外往返）？→ 决定方案 A 能不能成。
Q2. 冷目录上 `os.stat(目录)` 比 `scandir(目录)` 便宜多少？→ 决定「目录签名」值不值。

都只在没碰过的冷目录上量，两组互不相交。
"""
import json
import os
import statistics
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
libs = json.load(open(os.path.join(ROOT, "settings.json"), encoding="utf-8")).get("libraries") or []
paths = []
for L in libs:
    if L.get("name") == "Javlibrary":
        paths = [p for p in (L.get("paths") or []) if os.path.isdir(p)]


def cold_dirs(p, start, n):
    with os.scandir(p) as it:
        ds = [e.path for e in it if e.is_dir()]
    return ds[start:start + n]


# ---------- Q1：names only vs names + entry.stat() ----------
a = cold_dirs(paths[10], 500, 20)
b = cold_dirs(paths[11], 500, 20)

t = time.perf_counter()
for d in a:
    with os.scandir(d) as it:
        names = [e.name for e in it]
t_names = (time.perf_counter() - t) / len(a) * 1000

t = time.perf_counter()
for d in b:
    with os.scandir(d) as it:
        rich = [(e.name, e.is_file(), e.stat().st_size, e.stat().st_mtime) for e in it]
t_stat = (time.perf_counter() - t) / len(b) * 1000

print("Q1  DirEntry.stat() 是否白拿（各 20 个冷目录，互不相交）")
print("   只要文件名         %7.1f ms/目录" % t_names)
print("   连 size+mtime 一起 %7.1f ms/目录   → 差值 %+.1f ms（≈0 就是白拿）"
      % (t_stat, t_stat - t_names))
print("   样本条目数：%d / %d" % (sum(len(x) for x in names) if isinstance(names, list) else 0,
                              sum(len(x) for x in rich)))

# ---------- Q2：stat(目录) vs scandir(目录) ----------
c = cold_dirs(paths[12], 800, 20)
e = cold_dirs(paths[13], 800, 20)

t = time.perf_counter()
for d in c:
    os.stat(d)
t_dstat = (time.perf_counter() - t) / len(c) * 1000

t = time.perf_counter()
for d in e:
    with os.scandir(d) as it:
        _ = [x.name for x in it]
t_scan = (time.perf_counter() - t) / len(e) * 1000

print()
print("Q2  冷目录：只看目录自身 mtime vs 完整枚举（各 20 个冷目录）")
print("   os.stat(目录)      %7.1f ms/目录" % t_dstat)
print("   scandir(目录)      %7.1f ms/目录   → 目录签名能省 %.0f%%"
      % (t_scan, (1 - t_dstat / max(t_scan, 1e-9)) * 100))
