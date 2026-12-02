# -*- coding: utf-8 -*-
"""v2.1.5 推荐算法 P0-P2 的离线自证（只读真实库，不改任何东西）。

跑法：
  python -u -c "import runpy; runpy.run_path(r'<本文件>', run_name='__main__')"
"""
import os
import sys
import time

SRC = r"E:/【01】自研软件/【26-19】本地影视中心/src"
sys.path.insert(0, SRC)

import config as cfg          # noqa: E402
import database as db         # noqa: E402
import recommend as rc        # noqa: E402

db.init_db()
s = cfg.get_settings()
print("recommend 键：", sorted(s.recommend.keys()))
print("新键默认：half=%r conf=%r qual=%r cf=%r expo=%r struct=%r" % (
    s.recommend.get("profile_half_life"), s.recommend.get("actor_confidence"),
    s.recommend.get("quality_prior"), s.recommend.get("cf_weight"),
    s.recommend.get("exposure_debias"), s.recommend.get("struct_dedup")))

# ---- fav_time 表 ----
print("fav_time 行数：", len(db.fav_times()))
print("backfill 补行：", db.backfill_fav_time())
ft = db.fav_times()
print("补后 fav_time 行数：", len(ft))

# ---- 画像：时间衰减是否真的生效 ----
eng = rc.Recommender(s)
t0 = time.time()
rows, actors, directors = eng._load()
print("载入 %d 行 / %d 演员 / %d 导演  %.0fms" % (
    len(rows), len(actors), len(directors), (time.time() - t0) * 1000))

t0 = time.time()
prof, meta = eng.build_profile(rows, actors, directors)
print("画像 %d 个 token  %.0fms" % (len(prof), (time.time() - t0) * 1000))
for k in ("fav_time_n", "recency_half_life", "recency_decayed", "actor_confidence"):
    print("  meta[%s] = %r" % (k, meta.get(k)))

# ---- 推荐：真机一轮 ----
t0 = time.time()
res = eng.recommend(limit=24, progress=None)
print("推荐 %.0fms  pool=%s  engine=%s" % (
    (time.time() - t0) * 1000, res.get("pool"), res.get("engine")))
for p in res["picks"][:8]:
    print("   %.4f  %s" % (p["score"], str(p.get("title"))[:40]))

# ---- 二次（缓存）----
t0 = time.time()
eng2 = rc.Recommender(s)
res2 = eng2.recommend(limit=24)
print("第二次（换一批/缓存）%.0fms  picks=%d" % (
    (time.time() - t0) * 1000, len(res2["picks"])))

# ---- 开关全关：分数应当与开启时不同 ----
s.set_recommend(exposure_debias=False, actor_confidence=False,
                quality_prior=False, cf_weight=0.0, struct_dedup=False,
                profile_half_life=0)
eng3 = rc.Recommender(s)
res3 = eng3.recommend(limit=24)
a = [p["id"] for p in res["picks"]]
b = [p["id"] for p in res3["picks"]]
print("全开 vs 全关：重合 %d/24" % len(set(a) & set(b)))

# 复位（真实 settings.json 不留痕）
s.set_recommend(exposure_debias=True, actor_confidence=True, quality_prior=True,
                cf_weight=0.15, struct_dedup=True, profile_half_life=180)

# ---- 离线评估 ----
eng4 = rc.Recommender(s)
t0 = time.time()
ev = eng4.evaluate(holdout=200, k=20)
print("离线评估 %.1fs → %s" % (time.time() - t0, ev))
