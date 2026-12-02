# -*- coding: utf-8 -*-
"""v2.0.15 调研（四）：**冷目录**上量 scandir vs stat 的单价。

前三轮都在「刚碰过的目录」上量，SMB 客户端有缓存 → scandir 只要 0.3ms，可能偏乐观。
这里从 14 条路径里各挑 1 个**这一轮从没访问过**的子目录，只做一次动作，量冷启动成本。
只读、极小样本（12 次调用）。
"""
import os
import statistics
import sys
import time

sys.path.insert(0, r"E:\【01】自研软件\【26-19】本地影视中心\src")

import json  # noqa: E402

CFG = r"E:\【01】自研软件\【26-19】本地影视中心\settings.json"
libs = json.load(open(CFG, encoding="utf-8")).get("libraries") or []
roots = []
for L in libs:
    if L.get("name") == "Javlibrary":
        roots = [p for p in (L.get("paths") or []) if os.path.isdir(p)]
print("Javlibrary 路径 %d 条" % len(roots))

scandir_cold, stat_cold, walk_cold = [], [], []
for r in roots:
    try:
        with os.scandir(r) as it:
            subs = [e.path for e in it if e.is_dir()][:1]
    except OSError as e:
        print("跳过", r, e)
        continue
    if not subs:
        continue
    d = subs[0]
    # ① 冷 scandir：这一轮第一次碰这个目录
    t = time.perf_counter()
    with os.scandir(d) as it:
        ents = [(e.name, e.is_file(), e.stat().st_size, e.stat().st_mtime) for e in it]
    dt = (time.perf_counter() - t) * 1000
    scandir_cold.append(dt)

    # ② 冷 stat：挑目录里第一个体积 >1MB 的文件（刚枚举过，但 stat 一个陌生文件）
    target = None
    for nm, isf, sz, mt in ents:
        if isf and sz and sz > 1_000_000:
            target = os.path.join(d, nm)
            break
    if target:
        t = time.perf_counter()
        st = os.stat(target)
        stat_cold.append((time.perf_counter() - t) * 1000)

    # ③ 冷 walk：一个下面没有子目录的叶子（避免深挖）
    t = time.perf_counter()
    n_dir = 0
    for _dp, _dn, _fn in os.walk(d):
        n_dir += 1
        if n_dir >= 40:
            break
    walk_cold.append((time.perf_counter() - t) * 1000 / max(n_dir, 1))

    print("  %-52s scandir %6.1f ms  (条目 %d)" % (os.path.basename(d)[:50], dt, len(ents)))

print()
def show(label, xs, unit="ms"):
    if not xs:
        return
    print("  %-26s n=%-3d 中位 %7.1f  平均 %7.1f  最差 %7.1f  %s"
          % (label, len(xs), statistics.median(xs), statistics.mean(xs), max(xs), unit))


print("冷目录单价")
show("scandir（一次拿全）", scandir_cold)
show("os.stat（单文件）", stat_cold)
show("os.walk（每目录）", walk_cold)

if scandir_cold and stat_cold:
    print()
    print("  ⇒ 一条片子若只枚举目录：%.1f ms；若像现在这样 2~4 次单文件 stat：%.1f~%.1f ms"
          % (statistics.median(scandir_cold),
             statistics.median(stat_cold) * 2, statistics.median(stat_cold) * 4))
if walk_cold:
    med = statistics.median(walk_cold)
    print("  ⇒ 4.89 万个目录走一遍：%.0f 秒（%.1f 分钟）" % (med * 48879 / 1000, med * 48879 / 60000))
    print("     现在实扫一遍 = 3 遍 walk：约 %.1f 分钟" % (med * 48879 * 3 / 60000))
