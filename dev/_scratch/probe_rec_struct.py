# -*- coding: utf-8 -*-
"""v2.1.5：用**结构指标**衡量推荐质量的改善（留出法在这库上太粗，噪声盖过信号）。

指标（对一批 24 部）：
  · 系列重复 —— 24 部里有多少「同番号前缀」的重复（越低越好）
  · 演员集中 —— 出现最多的那位演员占了几部（越低越好）
  · 平均两两相似 —— 标签 Jaccard 的均值（越低越多样）
  · 曝光重合 —— 与最近 3 轮历史的重合部数（越低越"新鲜"）
"""
import sys
from collections import Counter

SRC = r"E:/【01】自研软件/【26-19】本地影视中心/src"
sys.path.insert(0, SRC)

import config as cfg          # noqa: E402
import database as db         # noqa: E402
import recommend as rc        # noqa: E402

db.init_db()
s = cfg.get_settings()
orig = dict(s.recommend)

# play_count>0 有多少条？协同项在没有播放行为时应该完全无副作用
played = sum(1 for r in db.media_for_insight() if int(r.get("play_count") or 0) > 0)
print("play_count>0 的作品：%d 部" % played)

ALL_OFF = {"profile_half_life": 0, "actor_confidence": False,
           "quality_prior": False, "cf_weight": 0,
           "exposure_debias": False, "struct_dedup": False}
ALL_ON = dict(cfg.DEFAULT_RECOMMEND)
for k in list(ALL_ON):
    if k not in ALL_OFF:
        ALL_ON.pop(k)


def metrics(picks, actors):
    n = len(picks)
    pfx = Counter()
    for p in picks:
        pfx[rc._series_prefix(p)] += 1
    dup = max(pfx.values()) if pfx else 0            # 单个系列最多出现几部
    ac = Counter()
    for p in picks:
        for a in actors.get(p["id"], ()):
            if not rc.insight.is_junk_person(a):
                ac[a] += 1
    top_actor = ac.most_common(1)[0][1] if ac else 0
    # 两两相似度（标签部分）
    toks = []
    for p in picks:
        toks.append({t for t in p.get("_toks", ()) if t.startswith(("t:", "s:"))})
    sims, cnt = 0.0, 0
    for i in range(n):
        for j in range(i + 1, n):
            a, b = toks[i], toks[j]
            if a and b:
                sims += len(a & b) / float(len(a | b))
                cnt += 1
    return dup, top_actor / float(max(n, 1)), sims / max(cnt, 1)


def run(label, rec, rounds=4):
    s.recommend = dict(ALL_OFF)      # ★ 必须先回到「全关」再叠加，否则测的是 orig
    s.recommend.update(rec)
    eng = rc.Recommender(s)
    rows, actors, _d = eng._load()
    tokm = {r["id"]: eng._tokens(r, actors, {}) for r in rows[:0]}   # 占位
    seen, hist = set(), []
    dups, tops, sims = [], [], []
    for i in range(rounds):
        res = eng.recommend(limit=24, exclude_ids=list(seen))
        picks = res["picks"]
        if not picks:
            break
        for p in picks:
            seen.add(p["id"])
            p["_toks"] = tuple(eng._tokens(p, actors, {}))
        d, t, sm = metrics(picks, actors)
        dups.append(d)
        tops.append(t)
        sims.append(sm)
        hist.append(len(seen))
    print("  %-10s 系列最大重复=%.2f  头部演员占比=%.3f  平均相似=%.3f  轮次进度=%s"
          % (label, sum(dups) / len(dups), sum(tops) / len(tops),
             sum(sims) / len(sims), hist))


print("=== 结构指标（4 轮 × 24 部）===")
run("全关", {})
run("全开", {k: ALL_ON[k] for k in ALL_OFF})
run("仅结构去重", {"struct_dedup": True})
run("仅曝光去偏", {"exposure_debias": True})
run("仅时间衰减", {"profile_half_life": 180})
run("仅演员置信", {"actor_confidence": True})
run("仅质量先验", {"quality_prior": True})
run("仅协同项", {"cf_weight": 0.15})

s.recommend = orig
print("done")
