# -*- coding: utf-8 -*-
"""v2.0.15 调研（七）：决定「目录签名」能不能落地的最后一问。

在某一条路径的根上（约 3800 个番号目录），比较：
  A. 只要名字        —— 一次枚举的最低价
  B. 名字 + st_mtime —— 「目录签名」需要的全部数据
若 B 只比 A 贵一点，说明「一次根枚举就拿全 3800 个子目录的 mtime」可行，
那么「只枚举变过的目录」就能把 33 分钟压到几分钟。
"""
import json
import os
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
libs = json.load(open(os.path.join(ROOT, "settings.json"), encoding="utf-8")).get("libraries") or []
paths = []
for L in libs:
    if L.get("name") == "Javlibrary":
        paths = [p for p in (L.get("paths") or []) if os.path.isdir(p)]

p = paths[3]
print("根：%s" % p)

t = time.perf_counter()
with os.scandir(p) as it:
    names = [e.name for e in it if e.is_dir()]
t1 = time.perf_counter() - t
print("A 只要名字            %6.2f s  （%d 个目录 → %.2f ms/个）"
      % (t1, len(names), t1 / len(names) * 1000))

t = time.perf_counter()
with os.scandir(p) as it:
    rich = [(e.name, e.stat().st_mtime) for e in it if e.is_dir()]
t2 = time.perf_counter() - t
print("B 名字 + st_mtime     %6.2f s  （%d 个目录 → %.2f ms/个）"
      % (t2, len(rich), t2 / len(rich) * 1000))
print("   B - A = %+.2f s，即每个目录多付 %.2f ms" % (t2 - t1, (t2 - t1) / len(rich) * 1000))

# 再确认：os.stat(单个目录) 与「根枚举里拿到的 mtime」是否一致
sample = rich[len(rich) // 2][0]
sp = os.path.join(p, sample)
t = time.perf_counter()
st = os.stat(sp)
t3 = time.perf_counter() - t
print()
print("对照：单独 os.stat(%s) %.1f ms，mtime 一致=%s"
      % (sample[:22], t3 * 1000, abs(st.st_mtime - dict(rich)[sample]) < 1))
print()
print("⇒ 一遍全量枚举（48968 个番号目录 × 41 ms）≈ %.1f 分钟" % (48968 * 41 / 1000 / 60))
print("⇒ 只做 14 次根枚举拿签名（14 × %.1f s）≈ %.1f 分钟" % (t2, 14 * t2 / 60))
