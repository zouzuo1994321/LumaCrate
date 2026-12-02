# -*- coding: utf-8 -*-
"""AI 模式为什么 6.8 秒？拆 _cooccur_expand / _ollama_expand / 重复 idf。"""
import os
import statistics
import sys
import time

os.environ["LMC_NO_SPLASH"] = "1"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
os.chdir(SRC)

import applog
TMP = os.path.join(os.environ.get("TEMP", "C:/Windows/Temp"), "lmc_rec_ai")
os.makedirs(TMP, exist_ok=True)
applog.base_dir = lambda: TMP

import config as cfg
import database as db
import recommend as rc

OUT = []


def log(m=""):
    print(m, flush=True)
    OUT.append(str(m))


db.init_db()
s = cfg.get_settings()
R = rc.Recommender(s)
rows, actors, directors = R._load()
prof, meta = R.build_profile(rows, actors, directors)
log("画像 %d token，候选准备中…" % len(prof))

item_tokens, item_rows = [], []
t = time.perf_counter()
for r in rows:
    if r.get("favorite"):
        continue
    toks = R._tokens(r, actors, directors)
    if not toks:
        continue
    item_tokens.append(toks)
    item_rows.append(r)
log("建 tokens: %.1f ms（%d 部）" % ((time.perf_counter() - t) * 1000, len(item_rows)))

# ① 共现联想
t = time.perf_counter()
prof2 = R._cooccur_expand(prof, item_tokens)
t_co = (time.perf_counter() - t) * 1000.0
log("_cooccur_expand: %.1f ms  画像 %d → %d token" % (t_co, len(prof), len(prof2)))

# ② idf（3 次）
xs = []
for p_ in (prof, prof2, prof2):
    t = time.perf_counter()
    R._idf(p_, item_tokens, len(item_rows))
    xs.append((time.perf_counter() - t) * 1000.0)
log("_idf: %s ms" % ["%.0f" % x for x in xs])

# ③ Ollama 扩词
seeds = [t[2:] for t in list(prof2)[:40] if t.startswith("t:")]
log("\nOllama 探测 model=%r" % (rc.resolve_model(None),))
xs = []
for i in range(2):
    t = time.perf_counter()
    extra = rc._ollama_expand(seeds, model=s.recommend.get("ai_model"))
    dt = (time.perf_counter() - t) * 1000.0
    xs.append(dt)
    log("  _ollama_expand 第 %d 次: %8.1f ms  返回 %d 个词：%s"
        % (i + 1, dt, len(extra), extra[:12]))

# ④ 同样的 prompt 直接打一次，看是不是模型推理本身慢
log("\n单次 /api/generate 原始耗时（num_predict=220，temperature=0.4）：")
import json
import urllib.request
prompt = ("你是影视标签推荐助手。下面是用户收藏影片的高频标签/片商/演员名。\n"
          "请再给出 30 个**同类且更具体**的标签词（只输出词，逗号分隔，不要解释、不要编号）。\n"
          "种子：" + "、".join(seeds[:60]))
body = json.dumps({"model": rc.resolve_model(None), "prompt": prompt, "stream": False,
                   "options": {"temperature": 0.4, "num_predict": 220}}).encode("utf-8")
try:
    req = urllib.request.Request(rc._OLLAMA + "/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    t = time.perf_counter()
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    dt = (time.perf_counter() - t) * 1000.0
    log("  %.0f ms   eval_count=%s  prompt_eval=%s  total_duration=%.0fms"
        % (dt, data.get("eval_count"), data.get("prompt_eval_count"),
           (data.get("total_duration") or 0) / 1e6))
    log("  输出预览：%s" % str(data.get("response"))[:160].replace("\n", " "))
except Exception as e:
    log("  失败：%r" % (e,))

p = r"C:/Users/zouzu/AppData/Local/Temp/probe_rec_ai.log"
open(p, "w", encoding="utf-8").write("\n".join(OUT))
print("WROTE", p)
