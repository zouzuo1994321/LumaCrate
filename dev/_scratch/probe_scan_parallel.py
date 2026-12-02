# -*- coding: utf-8 -*-
"""v2.0.15 调研（五）：SMB 上「并行枚举」到底能不能吃到甜头。

顺带量出：一条路径下有多少个番号目录（判断是不是扁平结构），
以及串行 vs 8/16/32 线程枚举同一批冷目录的墙钟时间。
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

print("① 结构：每条路径下有多少个子目录（番号目录）")
total_sub = 0
for p in paths:
    t = time.perf_counter()
    with os.scandir(p) as it:
        subs = [e.path for e in it if e.is_dir()]
    dt = (time.perf_counter() - t) * 1000
    total_sub += len(subs)
    print("   %-46s %5d 个子目录  (枚举 %.0f ms)" % (os.path.basename(p), len(subs), dt))
print("   合计 %d 个番号目录（库内 media 行 48968）" % total_sub)

# 取一条路径下的前 N 个目录做并行实验（这些目录本进程还没逐个扫过）
base = paths[0]
with os.scandir(base) as it:
    dirs = [e.path for e in it if e.is_dir()][:96]
print()
print("② 并行 vs 串行：同一批 %d 个冷目录，各自做一次 scandir(全字段)" % len(dirs))


def one(d):
    with os.scandir(d) as it:
        return [(e.name, e.is_file(), e.stat().st_size, e.stat().st_mtime) for e in it]


t = time.perf_counter()
rows_seq = [one(d) for d in dirs]
seq = time.perf_counter() - t
print("   串行            %6.2f s   （每目录 %.1f ms）" % (seq, seq / len(dirs) * 1000))

for n in (8, 16, 32):
    t = time.perf_counter()
    with cf.ThreadPoolExecutor(max_workers=n) as ex:
        rows = list(ex.map(one, dirs))
    dt = time.perf_counter() - t
    print("   %2d 线程并行     %6.2f s   （每目录 %.1f ms，加速 %.1f×，结果一致=%s）"
          % (n, dt, dt / len(dirs) * 1000, seq / dt, rows == rows_seq))

print()
print("③ 外推（按 48968 个番号目录）")
for label, per in (("串行", seq / len(dirs)),):
    print("   %-6s 每目录 %.1f ms ⇒ 一遍枚举 ≈ %.1f 分钟" % (label, per * 1000, per * 48968 / 60))
for n, factor_name in ((8, "8 线程"), (16, "16 线程"), (32, "32 线程")):
    t = time.perf_counter()
    with cf.ThreadPoolExecutor(max_workers=n) as ex:
        list(ex.map(one, dirs))
    dt = time.perf_counter() - t
    print("   %-6s 每目录 %.1f ms ⇒ 一遍枚举 ≈ %.1f 分钟"
          % (factor_name, dt / len(dirs) * 1000, dt / len(dirs) * 48968 / 60))
