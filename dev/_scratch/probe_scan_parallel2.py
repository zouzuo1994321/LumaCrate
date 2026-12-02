# -*- coding: utf-8 -*-
"""v2.0.15 调研（五·修正）：并行加速比，**互不相交的冷目录**各测一组。

上一版拿同一批 96 个目录先串行再并行 → 并行跑的全是 SMB 客户端缓存命中，
量出 33~69× 是假的。这里从 4 条不同路径各取 24 个**本进程没碰过**的子目录，
分别给 串行 / 8 / 16 / 32 线程，互不重叠。
"""
import concurrent.futures as cf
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

# 用靠后的几条路径，且取「偏移 300 之后」的子目录：这些这一轮都没被访问过
groups = []
for p in paths[6:10]:
    with os.scandir(p) as it:
        d = [e.path for e in it if e.is_dir()][300:324]
    if len(d) == 24:
        groups.append((os.path.basename(p), d))
print("拿到 %d 组互不相交的冷目录，每组 24 个" % len(groups))


def one(d):
    with os.scandir(d) as it:
        return [(e.name, e.is_file(), e.stat().st_size, e.stat().st_mtime) for e in it]


configs = [("串行", 1), ("8 线程", 8), ("16 线程", 16), ("32 线程", 32)]
print()
print("%-8s %-18s %8s %10s %8s" % ("配置", "路径", "墙钟", "每目录", "条目数"))
res = {}
for (label, workers), (pname, dirs) in zip(configs, groups):
    t = time.perf_counter()
    if workers == 1:
        rows = [one(d) for d in dirs]
    else:
        with cf.ThreadPoolExecutor(max_workers=workers) as ex:
            rows = list(ex.map(one, dirs))
    dt = time.perf_counter() - t
    res[label] = dt / len(dirs)
    print("%-8s %-18s %7.2fs %8.1f ms %8d"
          % (label, pname[:16], dt, dt / len(dirs) * 1000, sum(len(r) for r in rows)))

base = res.get("串行")
print()
for label, per in res.items():
    print("  %-8s 每目录 %6.1f ms ⇒ 48968 个目录一遍：%5.1f 分钟%s"
          % (label, per * 1000, per * 48968 / 60,
             ("（加速 %.1f×）" % (base / per)) if base and label != "串行" else ""))
