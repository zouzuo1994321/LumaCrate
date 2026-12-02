# -*- coding: utf-8 -*-
"""v2.1.5 推荐六项的**消融实验**：每项单独开，看 hit2k / recall@20 怎么变。

只读真实库；改的偏好全部在进程内，脚本结束前复位，不落盘。
"""
import sys

SRC = r"E:/【01】自研软件/【26-19】本地影视中心/src"
sys.path.insert(0, SRC)

import config as cfg          # noqa: E402
import database as db         # noqa: E402
import recommend as rc        # noqa: E402

db.init_db()
s = cfg.get_settings()
s.recommend  # noqa
orig = dict(s.recommend)

ALL_OFF = {"profile_half_life": 0, "actor_confidence": False,
           "quality_prior": False, "cf_weight": 0,
           "exposure_debias": False, "struct_dedup": False}
CFG = [
    ("全关（基线）", {}),
    ("+时间衰减 90d", {"profile_half_life": 90}),
    ("+时间衰减 180d", {"profile_half_life": 180}),
    ("+时间衰减 365d", {"profile_half_life": 365}),
    ("+演员置信度", {"actor_confidence": True}),
    ("+质量先验", {"quality_prior": True}),
    ("+协同项 0.15", {"cf_weight": 0.15}),
    ("+结构去重", {"struct_dedup": True}),
]

for holdout in (300, 500):
    print("=" * 70)
    print("留出 %d 部" % holdout)
    for name, ov in CFG:
        o = dict(ALL_OFF)
        o.update(ov)
        eng = rc.Recommender(s)
        ev = eng.evaluate(holdout=holdout, k=20, overrides=o)
        print("  %-16s hit2k=%.4f  recall=%.4f  ndcg=%.4f  hits=%d"
              % (name, ev.get("hit2k", 0), ev.get("recall", 0),
                 ev.get("ndcg", 0), ev.get("hits", 0)))

s.recommend = orig
print("done")
