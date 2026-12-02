# -*- coding: utf-8 -*-
"""只验 MMR 增量版与朴素版等价（快，10 秒）。"""
import os, sys, random
from collections import Counter
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
import recommend as rc

rng = random.Random(20261201)
synth = []
for i in range(400):
    tk = Counter()
    for _ in range(rng.randint(3, 12)):
        tk["t:k%d" % rng.randint(0, 40)] += 1
    synth.append((rng.random(), {"id": i}, tk, []))
synth.sort(key=lambda x: -x[0])


def naive(scored, k, diversity):
    if not scored or k <= 0:
        return []
    picked = [scored[0]]
    pool = scored[1:]
    lam = max(0.0, min(0.9, float(diversity)))
    while pool and len(picked) < k:
        best_i, best_v = 0, None
        for i, (s, row, toks, hit) in enumerate(pool[:600]):
            worst = 0.0
            for _s2, _r2, toks2, _h2 in picked:
                worst = max(worst, rc._jaccard(toks, toks2))
                if worst >= 1.0:
                    break
            v = (1.0 - lam) * s - lam * worst
            if best_v is None or v > best_v:
                best_i, best_v = i, v
        picked.append(pool.pop(best_i))
    return picked


bad = 0
for lam in (0.0, 0.2, 0.35, 0.5, 0.65, 0.8, 0.9):
    for k in (24, 40, 60):
        a = [x[1]["id"] for x in rc.Recommender._mmr(synth, k, lam, {})]
        b = [x[1]["id"] for x in naive(synth, k, lam)]
        ok = a == b
        if not ok:
            bad += 1
            print("  [x] lam=%.2f k=%d  fast=%s slow=%s" % (lam, k, a[:8], b[:8]))
        else:
            print("  [v] lam=%.2f k=%d  first6=%s" % (lam, k, a[:6]))
print("BAD=%d" % bad)
