# -*- coding: utf-8 -*-
"""v2.1.3 压测 · 第四层：智能推荐算法（性能 + 质量）

用户实际配置：algo=ai / count=27 / diversity=0.65 / ai_model=deepseek-r1:14b / auto_start_ollama=1

指标
  P  各阶段耗时：_load / build_profile / 建 tokens / idf / 打分 / MMR
  Q  质量：top-N 的多样性（演员 / 片商 / 系列 / 标签的熵）、
     与「收藏画像」的命中率、连续几批（换一批）之间的重复率
  A  AI 模式 vs 普通模式（Ollama 不在线时 AI 模式应静默降级、不多花时间）
"""
import math
import os
import statistics
import sys
import time
from collections import Counter

os.environ["LMC_NO_SPLASH"] = "1"
os.environ["LMC_NO_SYSMON"] = "1"

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
os.chdir(SRC)

import applog                                                        # noqa: E402
TMP = os.path.join(os.environ.get("TEMP", "C:/Windows/Temp"), "lmc_rec_stress")
os.makedirs(TMP, exist_ok=True)
applog.base_dir = lambda: TMP

import config as cfg                                                 # noqa: E402
import database as db                                                # noqa: E402
import insight                                                       # noqa: E402
import recommend as rc                                               # noqa: E402

OUT = []


def log(m=""):
    print(m, flush=True)
    OUT.append(str(m))


def ent(counts):
    n = sum(counts.values())
    if n <= 0:
        return 0.0
    h = 0.0
    for c in counts.values():
        if c:
            p = c / n
            h -= p * math.log(p, 2)
    return h


db.init_db()
s = cfg.get_settings()
log("=" * 92)
log("智能推荐算法 压测")
log("=" * 92)
log("当前配置：algo=%s count=%s diversity=%s ai_model=%s"
    % (s.recommend.get("algo"), s.recommend.get("count"),
       s.recommend.get("diversity"), s.recommend.get("ai_model")))
log("Ollama 探测：%r" % (rc.probe_ollama(timeout=0.4),))
log("收藏作品数：%d   收藏人：%d"
    % (len(db.favorites() or []), len(db.favorite_people() or [])))

# ---------------------------------------------------------------- 阶段耗时
log("\n【P】阶段耗时（普通模式，一次性）")
R = rc.Recommender(s)

t = time.perf_counter()
rows, actors, directors = R._load(None, None)
t_load = (time.perf_counter() - t) * 1000.0
log("  _load（全库取数 + 演员/导演关联）        %9.1f ms   rows=%d actors=%d directors=%d"
    % (t_load, len(rows), len(actors), len(directors)))

t = time.perf_counter()
rows2, actors2, directors2 = R._load(None, None)
log("  _load 第二次（内存缓存命中）             %9.1f ms" % ((time.perf_counter() - t) * 1000.0))

t = time.perf_counter()
prof, meta = R.build_profile(rows, actors, directors)
t_prof = (time.perf_counter() - t) * 1000.0
log("  build_profile                            %9.1f ms   画像 %d 个 token" % (t_prof, len(prof)))
log("     meta: 收藏 %d / 高分 %d / 收藏人 %d"
    % (meta["favorites"], meta["liked"], meta["fav_people_n"]))

t = time.perf_counter()
item_tokens, item_rows = [], []
for r in rows:
    if r.get("favorite"):
        continue
    toks = R._tokens(r, actors, directors)
    if not toks:
        continue
    item_tokens.append(toks)
    item_rows.append(r)
t_tok = (time.perf_counter() - t) * 1000.0
log("  建候选池 tokens（每部片拆标签/演员/导演）  %9.1f ms   候选 %d 部" % (t_tok, len(item_rows)))

t = time.perf_counter()
idf = R._idf(prof, item_tokens, len(item_rows))
t_idf = (time.perf_counter() - t) * 1000.0
log("  _idf                                     %9.1f ms   %d 个 token 的 df" % (t_idf, len(idf)))

t = time.perf_counter()
pvec, pnorm = R._normalize(prof, idf)
scored = []
for row, toks in zip(item_rows, item_tokens):
    s_, norm, hit = R._cosine(pvec, pnorm, toks, idf)
    if s_ <= 0:
        continue
    s_ = s_ / max(pnorm * norm, 1e-9)
    s_ *= R._boost(row, s.recommend)
    scored.append((s_, row, toks, hit))
t_score = (time.perf_counter() - t) * 1000.0
log("  余弦打分（全候选池）                      %9.1f ms   有分 %d 部" % (t_score, len(scored)))

t = time.perf_counter()
scored.sort(key=lambda x: -x[0])
picks = R._mmr(scored[:1500], 27, 0.65, idf)
t_mmr = (time.perf_counter() - t) * 1000.0
log("  MMR 去重（k=27，候选 1500，λ=0.65）       %9.1f ms" % t_mmr)

log("  ---- 合计 %.1f ms（不含 UI 渲染）" % (t_load + t_prof + t_tok + t_idf + t_score + t_mmr))
log("  ---- 其中「每次换一批都要重算」的部分 = %.1f ms（建 tokens + idf + 打分 + mmr）"
    % (t_tok + t_idf + t_score + t_mmr))

# ---------------------------------------------------------------- 端到端
log("\n【P2】端到端 recommend()（各自新建 Recommender，模拟真实「进入页面」）")
for algo in ("normal", "ai"):
    xs = []
    for _ in range(3):
        R2 = rc.Recommender(s)
        t = time.perf_counter()
        res = R2.recommend(limit=27, algo=algo, library=None, exclude_ids=())
        xs.append((time.perf_counter() - t) * 1000.0)
    log("  algo=%-6s 首次 %9.1f ms   pick=%d pool=%d engine=%s"
        % (algo, statistics.median(xs), len(res.get("picks", [])),
           res.get("pool", 0), res.get("engine")))

log("\n【P3】换一批（同一 Recommender，累计 5 批）")
R3 = rc.Recommender(s)
seen = set()
round_times = []
for i in range(5):
    excl = sorted(seen)
    t = time.perf_counter()
    res = R3.recommend(limit=27, algo="normal", exclude_ids=excl)
    dt = (time.perf_counter() - t) * 1000.0
    round_times.append(dt)
    ids = [p["id"] for p in res["picks"]]
    new = len([x for x in ids if x not in seen])
    log("  第 %d 批：%8.1f ms   本批 %d 部，其中新面孔 %d 部（%.0f%%），累计去重 %d"
        % (i + 1, dt, len(ids), new, 100.0 * new / max(len(ids), 1), len(seen | set(ids))))
    seen |= set(ids)

# ---------------------------------------------------------------- 质量
log("\n【Q】质量指标（第 1 批 27 部）")
R4 = rc.Recommender(s)
res = R4.recommend(limit=27, algo="normal", exclude_ids=())
picks = res["picks"]


def stats_of(picks):
    aa, ss, xx, tt = Counter(), Counter(), Counter(), Counter()
    for p in picks:
        for a in actors.get(p["id"], ()):
            if not insight.is_junk_person(a):
                aa[a] += 1
        st = str(p.get("studio") or "").strip()
        if st:
            ss[st] += 1
        if p.get("collection"):
            xx[str(p["collection"]).strip()] += 1
        tags, studios, _pubs, series = insight.split_tags(p.get("genres"))
        for t in tags:
            tt[t] += 1
        for sg in studios:
            ss[sg] += 1
        for sg in series:
            xx[sg] += 1
    return aa, ss, xx, tt


aa, ss, xx, tt = stats_of(picks)
n = max(len(picks), 1)
log("  演员：不同人数 %d/%d（%.0f%%），最高出镜 %d 次，熵 %.2f bit"
    % (len(aa), n, 100.0 * len(aa) / n, max(aa.values()) if aa else 0, ent(aa)))
log("  片商：不同数 %d/%d，最高 %d 次，熵 %.2f bit"
    % (len(ss), n, max(ss.values()) if ss else 0, ent(ss)))
log("  系列：不同数 %d/%d，熵 %.2f bit" % (len(xx), n, ent(xx)))
log("  标签：不同数 %d，出现最多：%s" % (len(tt), tt.most_common(5)))
if picks:
    log("  相似度：min %.4f  median %.4f  max %.4f"
        % (min(p["score"] for p in picks),
           statistics.median([p["score"] for p in picks]),
           max(p["score"] for p in picks)))
    yrs = Counter(int(p.get("year") or 0) for p in picks)
    log("  年份分布：%s" % dict(sorted(yrs.items())))

# 「命中画像」：top 里有多少部含画像 top-10 的 token
top_tokens = [t for t, _w in sorted(prof.items(), key=lambda kv: -kv[1])[:10]]
hit_n = 0
for p in picks:
    toks = R4._tokens(p, actors, directors)
    if any(t in toks for t in top_tokens):
        hit_n += 1
log("  画像 top10 token 命中：%d/%d（%.0f%%）" % (hit_n, n, 100.0 * hit_n / n))
log("  画像 top10：%s" % [t for t in top_tokens])

# ---------------------------------------------------------------- 重复率
log("\n【Q2】连续 3 批的重叠（同一 Recommender，不传 exclude，纯看算法本身稳定性）")
batches = []
for i in range(3):
    r = R4.recommend(limit=27, algo="normal", exclude_ids=())
    batches.append({p["id"] for p in r["picks"]})
log("  批1∩批2 = %d 部（完全相同 = 算法确定性输出）" % len(batches[0] & batches[1]))
log("  批1∩批3 = %d 部" % len(batches[0] & batches[2]))

p = r"C:/Users/zouzu/AppData/Local/Temp/stress_rec_v213.log"
open(p, "w", encoding="utf-8").write("\n".join(OUT))
print("WROTE", p, len(OUT))
