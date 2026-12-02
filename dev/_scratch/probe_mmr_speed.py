# -*- coding: utf-8 -*-
import os, sys, random, time
from collections import Counter
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
import recommend as rc

rng = random.Random(7)
synth = []
for i in range(700):
    tk = Counter()
    for _ in range(rng.randint(3, 14)):
        tk["t:k%d" % rng.randint(0, 60)] += 1
    synth.append((rng.random(), {"id": i}, tk, []))
synth.sort(key=lambda x: -x[0])

for lam in (0.35, 0.65):
    best = 1e9
    for _ in range(5):
        t = time.perf_counter()
        rc.Recommender._mmr(synth, 27, lam, {})
        best = min(best, (time.perf_counter() - t) * 1000)
    print("lam=%.2f  k=27  %.1fms" % (lam, best))
