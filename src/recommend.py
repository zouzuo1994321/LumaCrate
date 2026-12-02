# -*- coding: utf-8 -*-
"""智能推荐（v1.24.0 新增）

需求（反馈 8）：导航里加「智能推荐」（可关闭 / 可排序，与其他导航一致）。
推荐依据 = **「我的收藏」里的影片（按标签 / 片商 / 系列 / 演员 / 导演）** +
**「演员库」里收藏的演员**。算法在「工具」里可选：

- **普通智能算法**：把收藏折成偏好向量 → 与全库作品做 IDF 加权余弦相似度 → MMR 去重。
- **AI 智能算法**：在普通算法之上再叠一层「本地离线 AI」：
  1. 内置**标签共现联想**（纯本地、无需任何依赖，把种子标签按 P(标签B|标签A) 扩展）；
  2. 若本机跑着 **Ollama**（`127.0.0.1:11434`），把种子词交给本地模型做语义扩词
     （离线、不出网）；不可用就静默降级到第 1 步，绝不阻塞、绝不报错。

与 nfo_profiler 的对应关系：逆向自它的 `recommender.py`（`Recommender.profile_tokens`
+ TF-IDF + MMR）与 `ai_engine.py`（`expand_terms` / `interpret`）。差异在于**打分对象**：
它给自己的 `movies` 表打分，这里给流明盒的 `media` 表打分，并且把
`genres` 里 `片商:` / `系列:` 这类伪标签拆桶后再入向量。

向量编辑：`config.settings.vector_overrides` = {维度: {键: 权重}}，
维度 ∈ tag / actor / director / studio / series；写进 `db.vector_overrides` 表（权威），
settings.json 存快照。weight > 0 加强、< 0 软排斥、= 0 屏蔽。
"""
import json
import math
import os
import re
import time
import urllib.request
from collections import Counter

import config as cfg
import database as db
import insight

# token 前缀 → 维度名 / 基础权重
DIMS = {
    "t": ("tag", 1.0),
    "a": ("actor", 0.70),
    "d": ("director", 0.85),
    "s": ("studio", 0.55),
    "x": ("series", 0.75),
}
_DIM_CN = {"tag": "标签", "actor": "演员", "director": "导演", "studio": "片商", "series": "系列"}
_OLLAMA = "http://127.0.0.1:11434"
# v1.24.1：探测地址对外公开（UI 的「检测本地 AI 引擎」要把探测目标写进提示文案，
# 否则用户只看到「没检测到」却不知道到底探的是哪个地址）。
OLLAMA_URL = _OLLAMA
OLLAMA_HOST = "127.0.0.1:11434"
# 「用户评分」当弱信号的阈值。**必须明显高于全库均值**：真机 4.7 万条里 user_rating≥7.5
# 的有 4.3 万条（nfo 里带的是来源评分，不是用户自己打的），拿 7.5 当门槛等于「全库都是喜欢的」。
USER_RATING_LIKE = 8.5

# v1.33.2（反馈：四位艺人霸屏）：收藏的艺人权重上限（相对「收藏作品贡献的最大值」）。
# 与旧的恒定 1.2 相比，这里先给一个上限 1.2，再按**全库作品数**做稀有度折减，
# 于是「作品数最多的头部艺人」不再自动垄断（见 _fav_person_weight）。
FAV_PEOPLE_BASE = 1.2

# ---------------------------------------------------------------------------
# v2.1.5：推荐算法六项升级（全部可关、默认开，见 config.DEFAULT_RECOMMEND）
#
# 每一项都对应上一版压测报告「第 8.4 节 优化建议」里的一条，数值取的是保守档 ——
# 宁可少改一点观感，也不要为了指标把推荐搞成「只推冷门」或「只推热门」。
# ---------------------------------------------------------------------------
EXPOSURE_K = 0.12          # 曝光降权：出现在 n 轮历史里 → 分数 × 1/(1+K·n)
PROFILE_HALF_LIFE = 180.0  # 画像时间衰减半衰期（天）；0 = 关闭
PROFILE_FLOOR = 0.25       # 衰减下限：再老的收藏也留 25% 话语权
ACTOR_CONF_FLOOR = 0.62    # 演员置信度下限（该演员只被收藏过 1 部时）
ACTOR_CONF_FULL = 3        # 收藏满 3 部即不再打折
RATING_SLOPE = 0.06        # 片商评分（0~5）的乘性先验斜率
# 用户评分（0~10）**只能轻微倾斜**：本库 10.0 一个值就占 16,580 条（≈1/3 全库），
# 说明它是「批量打满分」的产物而不是真实偏好分布。给到 ±10% 已经是极限，
# 再大就等于「给三分之一个库统一加 25%」，那是噪声不是信号。
URATING_BASE = 0.90
URATING_SLOPE = 0.015      # 0.90 + 0.015·ur → ur=1 时 0.915，ur=10 时 1.05
CF_WEIGHT = 0.0           # 协同项权重（按「本机播放热度」折的演员先验）
# 多粒度结构去重：MMR 的相似度不再只看标签，还看「同系列 / 同演员」
STRUCT_SERIES_P = 0.60
STRUCT_ACTOR1_P = 0.45
STRUCT_ACTOR2_P = 0.65
# 重排只处理前 N 名：因子范围 0.5~1.15，排在 8000 名之后的乘满也挤不进前 1500。
_RERANK_TOP = 8000


def _fav_person_weight(works: int) -> float:
    """收藏的艺人/导演在画像里的权重 —— 按**全库作品数**折减（越稀有越吃香）。

    旧逻辑恒定 +1.2，与「这位艺人在全库有多少作品」无关，于是作品数最多的几位
    （实测 357/305/273/232 部是头部）在「单条贡献 × 候选池命中数」里完胜
    作品数只有个位数的冷门收藏 → 推荐被这几位霸屏（top24 命中 15 部 = 63%）。

    折减曲线（FAV_PEOPLE_BASE = 1.2 时，真实库实测）：

        作品数   1 -> 0.709      37（中位）-> 0.259
        100 -> 0.196            232 -> 0.186     357 -> 0.174

    即「1 部作品的冷门艺人」拿到约 4 倍于「357 部头部艺人」的权重，
    让 140 位收藏演员真正同台竞争，而不是被头部几位吃掉全部预算。
    """
    w = int(works or 0)
    if w <= 0:
        w = 1                                   # 没有关联作品也给一个基础权重
    return FAV_PEOPLE_BASE / (1.0 + math.log(1.0 + w))


# ---------------------------------------------------------------- v2.1.5 新助手
def _recency_w(ts, half=None, now=None) -> float:
    """「多久以前收藏的」→ 权重系数（半衰期衰减，带下限）。

    为什么需要：`build_profile()` 原来把 2165 部收藏**等权**累加，而收藏跨了好几年 ——
    早期口味会一直主导画像。压测报告 P0-2 的方案就是按收藏时间做指数衰减。

    ⚠ 老版本的库里**没有「收藏时间」**（`added_time` 是入库时间，不是点星标的时间），
    所以本版新增 `fav_time` 表，从这一版起点星标才记时间；历史收藏用 `added_time`
    兜底。`ts <= 0` / 关闭 / 脏数据一律返回 1.0（等于不衰减），绝不让一项没数据的
    优化把画像整体压扁。
    """
    half = PROFILE_HALF_LIFE if half is None else float(half)
    if half <= 0:
        return 1.0
    try:
        ts = float(ts or 0)
    except (TypeError, ValueError):
        return 1.0
    if ts <= 0:
        return 1.0
    now = time.time() if now is None else float(now)
    age_days = max(0.0, (now - ts) / 86400.0)
    return max(PROFILE_FLOOR, 0.5 ** (age_days / half))


# 番号前缀：MIDE-823 / SSIS-001 / 033022-001 / 408KIWVR-383 …
# 取「第一个字母段」（>=3 个字母）或「6 位数字段」，用来判「同一系列」。
_SERIES_RE = re.compile(r"^\s*(?:\[[^\]]*\]\s*)?([A-Za-z]{3,12}|\d{6})[-_ ]?\d")


def _series_prefix(row) -> str:
    """作品的「系列前缀」（小写）；拿不到就返回空串。"""
    for key in ("title", "sort_title"):
        s = str(row.get(key) or "")
        if not s:
            continue
        m = _SERIES_RE.match(s)
        if m:
            return m.group(1).lower()
    return ""


def _struct_p(pfx_a, act_a, pfx_b, act_b) -> float:
    """多粒度结构相似度：同系列 / 同演员 → 直接给一个较高的下限。

    为什么要它：MMR 原来只用标签向量的余弦，而「同系列第 2 部」「同一对演员换个片商」
    这类作品的标签往往差别不小，余弦压不住 → 一屏还是会出现连着好几部同系列。
    这里补两条最有解释力的结构信号，取最大值参与 MMR 的 `worst`。
    """
    if pfx_a and pfx_b and pfx_a == pfx_b:
        return STRUCT_SERIES_P
    if act_a and act_b:
        shared = len(act_a & act_b)
        if shared >= 2:
            return STRUCT_ACTOR2_P
        if shared == 1:
            return STRUCT_ACTOR1_P
    return 0.0


def _rec_sig(rec) -> tuple:
    """打分相关的偏好指纹 —— 用户改开关/滑块后，打分缓存必须失效。"""
    keys = ("use_tags", "use_actors", "use_directors", "use_userrating",
            "quality_prior", "cf_weight", "diversity")
    out = []
    for k in keys:
        v = rec.get(k)
        out.append(round(float(v), 4) if isinstance(v, (int, float)) else bool(v))
    return tuple(out)



def dim_cn(dim: str) -> str:
    return _DIM_CN.get(dim, dim)


# ---------------------------------------------------------------- 引导向量（v1.34.0 需求 2）
# 在智能推荐墙顶部输入一个词（艺人名 / 标签 / 片商 / 系列），让**这一次**推荐明显偏向它。
# 与「向量编辑」的区别：
#   - 向量编辑 = 长期偏好（写库 `vector_overrides` 表，所有轮次都生效）；
#   - 引导向量 = 本次临时生效（不落库，只挂在这一次 `recommend()` 调用上）。
GUIDE_HEAD = {"tag": "t", "actor": "a", "director": "d", "studio": "s", "series": "x"}
# 输入一个词、没指定权重时给的默认权重。实测曲线（真机 5 万片 / 24 部一批，
# 目标 = さつき芽衣，基线命中 1/24 = 4.2%）：
#     w=0.5 → 16.7%   w=1.0 → 45.8%   w=1.5 → 58.3%
#     w=2.0 → 66.7%   w=3.0 → 91.7%   w=4.0 → 100%
# 取 2.0 = 「明显偏向但留出 1/3 给原本的画像」；想彻底霸屏自己往右拉即可。
GUIDE_DEFAULT_WEIGHT = 2.0
GUIDE_MIN_WEIGHT = 0.5
GUIDE_MAX_WEIGHT = 10.0

# 引导向量要用「标签 / 片商 / 系列」的全库词表来匹配输入。原实现每次调用都把
# 4.7 万行重新拆一遍标签建 Counter，实测**单次要 570ms** —— 用户在推荐墙顶部
# 输入一个词，界面要僵半秒才有反应。词表只依赖库内容（写纪元），缓存即可。
_POOL_CACHE = {}


def _tag_pools(rows, library=None, use_cache=False):
    """把取数行折成三个词表 `{t: Counter, s: Counter, x: Counter}`。"""
    key = (str(library or ""), db.media_epoch())
    if use_cache:
        hit = _POOL_CACHE.get(key)
        if hit is not None:
            return hit
    pools = {"t": Counter(), "s": Counter(), "x": Counter()}
    for r in rows or []:
        tags, studios, pubs, series = insight.split_tags(r.get("genres"))
        for t in tags:
            if t and not str(t).startswith("配信"):
                pools["t"][str(t).strip()] += 1
        for s in list(studios) + list(pubs):
            if s:
                pools["s"][str(s).strip()] += 1
        if r.get("studio"):
            pools["s"][str(r["studio"]).strip()] += 1
        if r.get("collection"):
            pools["x"][str(r["collection"]).strip()] += 1
        for s in series:
            if s:
                pools["x"][str(s).strip()] += 1
    if use_cache:
        _memo(_POOL_CACHE, key, pools)
    return pools


def _norm_key(s) -> str:
    """归一化用于「模糊命中」的键：去空白 / 全角空格，转小写。"""
    return re.sub(r"[\s　]+", "", str(s or "")).strip().lower()


def resolve_guide_token(text, dim=None, library=None, rows=None, actors=None,
                        directors=None):
    """把一个用户输入的词**自动识别**成引导向量 token。

    返回 ``(token, dim, matched_name)``；完全不认识时返回 ``(None, None, "")``。
    ``token`` 形如 ``a:さつき芽衣`` / ``t:巨乳`` / ``s:MOODYZ`` / ``x:系列名``。

    识别顺序：**先找人（people 表）→ 再找标签 / 片商 / 系列（从取数行现算）**。
    每一级内部：完全相等 > 前缀 > 被包含，同级再看词长（越接近用户输入越长越好）、
    最后看流行度（作品数 / 出现次数）。

    防误命中的两道闸（真机探针查出来的）：
    - 「人」**不做「被包含」匹配** —— 真机有位演员叫
      「自己肯定感低めの色白巨乳立ちんぼ·N」，否则输入「巨乳」会被她抢走；
    - 前缀 / 包含都要求输入 **≥2 字**（包含 ≥3 字）—— 否则输入「S」会把
      所有 S 开头的人、以及片商「S1 NO.1 STYLE」一起拉进来。

    明确传了 ``dim`` 时只在那个维度里找（UI 的「手动指定维度」走这条路）。
    """
    want = _norm_key(text)
    if not want:
        return None, None, ""
    dim = str(dim or "").strip().lower() or None
    if dim not in GUIDE_HEAD:
        dim = None

    # ---------- 1) 人：演员 / 导演（people 表最权威，且有 role_type） ----------
    # ⚠️ v1.34.0 探针查出的**真缺陷**：不能对「人」做「被包含」匹配。
    # 真机 people 表里有一位演员叫「自己肯定感低めの色白巨乳立ちんぼ·N」，
    # 于是用户输入「巨乳」（想找标签）时会被这位演员**抢先命中**成 `a:`。
    # 所以这里只用两级：完全相等 / 前缀（且要求用户输入足够长，否则
    # 「S」这种一个字母会把所有 S 开头的人全拉进来）。
    if dim in (None, "actor", "director"):
        people = []
        for role in ("Actor", "Director"):
            if dim == "actor" and role != "Actor":
                continue
            if dim == "director" and role != "Director":
                continue
            try:
                people.extend(db.all_people_ordered(role) or [])
            except Exception:
                pass
        exact = None
        prefix = None
        for p in people:
            role = str(p.get("role_type") or "").lower()
            head = "d" if role.startswith("direct") else "a"
            if dim and GUIDE_HEAD.get(dim) != head:
                continue
            nm = str(p.get("name") or "").strip()
            if not nm or insight.is_junk_person(nm):
                continue
            nk = _norm_key(nm)
            if nk == want:
                score = 2
            elif len(want) >= 2 and (nk.startswith(want) or want.startswith(nk)):
                score = 1
            else:
                continue
            try:
                works = int(p.get("works") or 0)
            except (TypeError, ValueError):
                works = 0
            cand = (score, works, -len(nm), head, nm)
            if score == 2:
                if exact is None or cand > exact:
                    exact = cand
            else:
                if prefix is None or cand > prefix:
                    prefix = cand
        best = exact or prefix
        if best is not None:
            _s, _w, _neg, head, nm = best
            return head + ":" + nm, ("director" if head == "d" else "actor"), nm

    # ---------- 2) 标签 / 片商 / 系列：从取数行里现算 ----------
    if dim in (None, "tag", "studio", "series"):
        use_cache = rows is None
        if rows is None:
            try:
                rows = db.media_for_insight(library)
            except Exception:
                rows = []
        pools = _tag_pools(rows, library, use_cache=use_cache)
        order = [("t", "tag"), ("s", "studio"), ("x", "series")]
        if dim:
            order = [(h, d) for h, d in order if d == dim]
        best = None
        for head, dname in order:
            for key in pools[head]:
                kk = _norm_key(key)
                # ⚠️ v1.34.0 探针查出的**真缺陷**（两处）：
                # ① 原排序键 (score, count, -len, …) 会让「count 更高的短词」
                #    赢过「更接近输入的完整词」→ 改成按「词长与输入的接近度」排。
                # ② 「被包含」从任意长度收紧到 ≥3 字（否则输入「S」命中 S1）。
                # 「接近度」= min(len(key), len(want)) —— 用户输入的字符数里，
                # 有多少落在了候选词上：输入「S1」时 "S1"(2 字全中) > "S1×TAMEIKE…"(1 字中)，
                # 输入「巨乳」时 "巨乳"(2) > "超巨乳"(2) > "爆乳"(1)，符合直觉。
                if kk == want:
                    score, near = 3, len(want)
                elif len(want) >= 2 and (kk.startswith(want) or want.startswith(kk)):
                    score, near = 2, min(len(kk), len(want))
                elif len(want) >= 3 and want in kk:
                    score, near = 1, len(want)
                else:
                    continue
                # 同分时：接近度 > 流行度（出现次数）> 字典序（保证可复现）
                cand = (score, near, pools[head][key], head, key)
                if best is None or cand > best:
                    best = cand
        if best is not None:
            _s, _l, _c, head, key = best
            dname = {"t": "tag", "s": "studio", "x": "series"}[head]
            return head + ":" + key, dname, key
    if text is not None:
        try:
            import applog
            applog.log(f"[引导向量] 没找到「{str(text)[:40]}」对应的艺人 / 标签 / "
                       f"片商 / 系列（可在界面上手动指定维度）")
        except Exception:
            pass
    return None, None, ""


def _apply_guides(prof: dict, guides) -> list:
    """把引导向量按**绝对权重**注入画像，返回生效项 ``[(token, w, dim, key), ...]``。

    ⚠️ 注入位置很关键：`build_profile` 的末尾会把画像归一化到 max=1，
    所以「高权重引导」**必须**在归一化之后做，否则会被一起缩放、拉不开差距。
    """
    out = []
    for g in (guides or ()):
        if isinstance(g, dict):
            tok = str(g.get("token") or "").strip()
            try:
                w = float(g.get("weight", 1.0))
            except (TypeError, ValueError):
                w = 1.0
        elif isinstance(g, (list, tuple)) and len(g) >= 2:
            tok = str(g[0]).strip()
            try:
                w = float(g[1])
            except (TypeError, ValueError):
                w = 1.0
        else:
            tok = str(g).strip()
            w = GUIDE_DEFAULT_WEIGHT
        if not tok or ":" not in tok or w == 0:
            continue
        head, key = tok[0], tok[2:]
        if head not in DIMS or not key:
            continue
        w = max(-GUIDE_MAX_WEIGHT, min(GUIDE_MAX_WEIGHT, w))
        prof[tok] = prof.get(tok, 0.0) + w
        out.append((tok, w, DIMS[head][0], key))
    return out


# ---------------------------------------------------------------- AI 引擎探测
def list_models(timeout=0.5) -> list:
    """本机 Ollama 里已经装好的模型名（= 命令行 `ollama list` 的第一列）。

    v1.25.0（反馈 1）：给「自己输入想调用的模型」用 —— 用户填的名字对不对，
    靠它来校验，而不是先发一次注定失败的 /api/generate。不可用时返回 []。
    """
    try:
        with urllib.request.urlopen(_OLLAMA + "/api/tags", timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return []
    out = []
    for m in (data.get("models") or []):
        name = m.get("name") or m.get("model")
        if name:
            out.append(str(name))
    return out


def configured_model() -> str:
    """用户在设置里填的模型名（空 = 自动挑本机第一个）。"""
    try:
        return str((cfg.get_settings().recommend or {}).get("ai_model") or "").strip()
    except Exception:
        return ""


def resolve_model(model=None) -> str:
    """决定这次到底调用哪个模型。

    优先级：显式传入 > 设置里填的 > 本机第一个已装模型 > llama3（兜底）。
    """
    want = str(model or "").strip() or configured_model()
    if want:
        return want
    names = list_models()
    return names[0] if names else "llama3"


def probe_ollama(timeout=0.5, model=None):
    """本机是否有可用的 Ollama（纯本地、离线）。返回**这次要用的模型名**或 None。

    与 v1.24.x 的区别：不再无条件取 /api/tags 的第一个 —— 如果用户在设置里指定了
    模型，就按指定的来；指定了但本机没装，返回 None（调用方会静默降级到内置联想，
    页面上的检测文案会明确告诉用户「这个模型没找到」以及列出本机已装的模型）。
    """
    names = list_models(timeout)
    if not names:
        return None
    want = str(model or "").strip() or configured_model()
    if want:
        return want if want in names else None
    return names[0]


def ai_status():
    """给「工具 → 智能推荐」页显示的状态（v1.25.0 反馈 1 后按模型是否装好分三种）。"""
    names = list_models()
    want = configured_model()
    if not names:
        return {"engine": "builtin", "label": "内置离线联想引擎",
                "detail": f"未检测到本地 Ollama（探测 {OLLAMA_HOST}），使用内置的标签共现联想"
                          "（纯本地、无需依赖）。需要更聪明的语义扩词时：启动 Ollama 后执行"
                          "「ollama list」查看已装模型，「ollama pull qwen2.5:7b」装一个"
                          "（或任意模型），再点一次「检测本地 AI 引擎」即可，全程不出网。"}
    shown = "、".join(names[:8])
    more = "…" if len(names) > 8 else ""
    if want and want not in names:
        return {"engine": "builtin", "label": f"内置离线联想引擎（指定模型 {want} 未安装）",
                "detail": f"设置里指定的是「{want}」，但本机 Ollama 里没有这个模型，"
                          f"已自动降级为内置联想。本机已装：{shown}{more}。"
                          f"可在设置里改成上面其中之一，或执行「ollama pull {want}」把它装上。"}
    use = want or names[0]
    tail = "（自动选取本机第一个）" if not want else "（设置里指定的）"
    return {"engine": "ollama", "label": f"本地 Ollama（{use}）{tail}",
            "detail": f"离线扩词已启用：会把偏好种子词交给本地模型做语义扩展，全程不出网。\n"
                      f"本机已装 {len(names)} 个模型：{shown}{more}。"}


def launch_ollama(timeout=20.0):
    """尝试用 powershell 拉起本机 Ollama 服务（`ollama serve`）。

    v1.35.0（需求 1）：用户在「AI引擎设置」页可以点「立即启动」，或在开关打开时
    随软件启动自动拉起。先探测是否已经在跑，没跑才用 ``Start-Process ollama serve``
    后台拉起（不弹控制台窗口），再用 :func:`list_models` 轮询确认服务真的起来了。

    返回 ``(ok: bool, message: str)``；没装 Ollama 时 ``ok=False`` 但**不抛异常**
    （自动拉起失败时静默降级，绝不卡住软件启动）。
    """
    try:
        if list_models():
            return True, "Ollama 已经在运行（无需拉起）。"
        try:
            import subprocess
            flags = 0
            if hasattr(subprocess, "CREATE_NO_WINDOW"):
                flags = subprocess.CREATE_NO_WINDOW
            subprocess.Popen(
                ["powershell", "-NoProfile", "-Command",
                 "Start-Process ollama -ArgumentList 'serve' -WindowStyle Hidden"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=flags)
        except Exception as e:
            return False, "拉起命令发送失败：%s" % e
        import time
        deadline = time.time() + float(timeout)
        while time.time() < deadline:
            time.sleep(0.5)
            try:
                if list_models(timeout=1.0):
                    return True, "Ollama 已成功拉起。"
            except Exception:
                pass
        return False, "拉起命令已发送，但 %.0f 秒内没探测到 Ollama 服务（可能没安装，" \
                      "或需手动启动）。" % float(timeout)
    except Exception as e:
        return False, "拉起失败：%s" % e


def resolve_guide_tokens_fuzzy(text, dim=None, library=None, rows=None):
    """引导向量**模糊**解析（v1.35.0 需求 3）。

    与 :func:`resolve_guide_token`（只返回「最像的一个」）不同，这里返回**所有命中项**：

    - 人（actor / director）：完全相等或前缀（≥2 字），**不做包含**匹配
      （沿用真机踩过的坑 —— 避免输入「巨乳」被「自己肯定感低めの色白巨乳…·N」抢走）；
    - 标签 / 片商 / 系列：所有**包含输入子串**的现成 token（≥2 字），外加完全相等 / 前缀。

    返回 ``[(token, dim, key), ...]``（按现有顺序、token 去重、最多 300 条）。

    用途：输入「巨乳」→ 把「巨乳 / 超巨乳 / 作品名里带巨乳」这类真正含「巨乳」的
    标签全部加强，而不必精确命中某一个 tag。
    """
    want = _norm_key(text)
    if not want or len(want) < 2:
        return []
    dim = str(dim or "").strip().lower() or None
    if dim not in GUIDE_HEAD:
        dim = None
    out = []

    # ---------- 1) 人：演员 / 导演（精确 / 前缀，不做包含） ----------
    if dim in (None, "actor", "director"):
        for role in ("Actor", "Director"):
            if dim == "actor" and role != "Actor":
                continue
            if dim == "director" and role != "Director":
                continue
            try:
                people = db.all_people_ordered(role) or []
            except Exception:
                people = []
            for p in people:
                role_t = str(p.get("role_type") or "").lower()
                head = "d" if role_t.startswith("direct") else "a"
                if dim and GUIDE_HEAD.get(dim) != head:
                    continue
                nm = str(p.get("name") or "").strip()
                if not nm or insight.is_junk_person(nm):
                    continue
                nk = _norm_key(nm)
                if nk == want or (len(want) >= 2
                                  and (nk.startswith(want) or want.startswith(nk))):
                    out.append((head + ":" + nm, "director" if head == "d" else "actor", nm))

    # ---------- 2) 标签 / 片商 / 系列：所有包含输入子串的 ----------
    if dim in (None, "tag", "studio", "series"):
        use_cache = rows is None
        if rows is None:
            try:
                rows = db.media_for_insight(library)
            except Exception:
                rows = []
        pools = _tag_pools(rows, library, use_cache=use_cache)
        order = [("t", "tag"), ("s", "studio"), ("x", "series")]
        if dim:
            order = [(h, d) for h, d in order if d == dim]
        for head, dname in order:
            for key in pools[head]:
                kk = _norm_key(key)
                if want in kk or kk.startswith(want) or want.startswith(kk):
                    out.append((head + ":" + key, dname, key))

    seen = set()
    uniq = []
    for tok, d, k in out:
        if tok in seen:
            continue
        seen.add(tok)
        uniq.append((tok, d, k))
    return uniq[:300]


# ---------------------------------------------------------------- 派生缓存（v2.1.4）
# 压测实测一次推荐 1.7 秒，其中**每次「换一批」都要重算** 1.2 秒：
#   建候选池 tokens 365ms / idf 70ms / 余弦打分 241ms / MMR 531ms
# 但这三样都**只依赖「画像 + 全库内容」，与 exclude（换一批排除谁）无关**：
#   · tokens      ← rows + 演员/导演关联（epoch 变才变）       实测 Counter 版仅 53MB
#   · 打分 scored ← tokens + 画像（画像指纹变才变），只存 (分数, 行, 命中) 约 3MB
#   · cooccur 扩词 ← 画像 + tokens
# 所以做成三层进程级缓存，换一批时只剩「按 exclude 过滤 + MMR」（约 20ms）。
# ⚠ 缓存一律以 `db.media_epoch()` 为版本号：收藏 / 评分 / 扫描一写库就整体作废，
# 不会出现「改了收藏但推荐还是老样子」。
_CAND_CACHE = {}     # (library, epoch) -> (item_rows, item_tokens)
_SCORE_CACHE = {}    # (library, algo, profile_fp, epoch) -> (scored, engine)
_COOC_CACHE = {}     # (profile_fp, epoch) -> profile
_PLAY_CACHE = {}     # epoch -> {演员/导演: 本机播放热度}   （v2.1.5 协同项）
_CACHE_LIMIT = 4


def _memo(d, key, val):
    """塞进缓存；超过上限就整体清空（条目少、清空比重排 LRU 划算）。"""
    if len(d) >= _CACHE_LIMIT:
        d.clear()
    d[key] = val
    return val


def _profile_fp(profile) -> int:
    """画像指纹：条目数 + 权重和（6 位小数）。画像变一点就换 key，够灵敏也够便宜。"""
    try:
        return hash((len(profile), round(sum(profile.values()), 6)))
    except Exception:
        return 0


# ---------------------------------------------------------------- 本地 AI 扩词（v2.1.4 重写）
# 压测暴露的真缺陷：用户配的是 **deepseek-r1:14b**（推理模型），而原来的请求写死
# `num_predict=220`。推理模型会先把 token 全花在 `thinking` 上，220 个 Token 用完了
# 还没轮到正式回答 → 接口返回 `response=""`、`done_reason="length"`。
# 于是「AI 智能算法」每次白等 4.5 秒，**一个词都拿不到**，最后静默降级回普通算法，
# 用户唯一的感受就是「点了 AI 反而更慢、结果却没变化」。
#
# 实测（本机 deepseek-r1:14b，种子 = 用户真实收藏 top9 标签）：
#   num_predict=220  →  4.5s  response 空  done=length
#   num_predict=900  → 18.4s  response 空  done=length   （22 万 token 全在思考）
#   num_predict=1400 → 17.7s  response 174 字（33 个标签）done=stop  ✅ 能用
# 所以这里做三件事：
#   ① 按模型类型给**不同的 num_predict**（推理模型 1400，普通模型维持 220）；
#   ② 拿不到词就记一次性**熔断**，本进程内不再对同一模型重试（否则每次换一批都白等）；
#   ③ 成功的扩词结果**按种子指纹缓存**（同一份画像反复换一批时 0 开销）。
_OLLAMA_CACHE = {}          # (seeds_fp, model) -> [词, ...]
_OLLAMA_DEAD = set()        # 本进程内判定「产不出词」的模型名
# 推理型模型的命名特征（Ollama 的标签里通常带这些）
_REASONING_HINTS = ("r1", "qwq", "reason", "thinker", "thinking", "o1", "o3", "deepseek-r")


def is_reasoning_model(name) -> bool:
    """是不是「会先思考再回答」的模型 —— 这类模型要留足 `num_predict` 才拿得到正式输出。"""
    n = str(name or "").strip().lower()
    return any(h in n for h in _REASONING_HINTS)


def ollama_breaker_open() -> set:
    """本进程内已判定「扩词产不出内容」的模型（给 UI 文案用）。"""
    return set(_OLLAMA_DEAD)


def reset_ollama_breaker() -> None:
    """用户点了「检测本地 AI 引擎」/ 换了模型 → 重新给一次机会。"""
    _OLLAMA_DEAD.clear()
    _OLLAMA_CACHE.clear()


def _parse_words(text):
    """把模型输出切成标签词：去分隔符、去重（保序）、长度合规。"""
    out, seen = [], set()
    for w in re.split(r"[,，、\n;；]", text or ""):
        w = w.strip(" 　·、,，.。;；:：\"'()（）[]【】<>-—*")
        if 1 < len(w) <= 24 and w not in seen:
            seen.add(w)
            out.append(w)
    return out


# ---- 扩词结果落盘（v2.1.5 P2-3）----
# 进程内缓存 `_OLLAMA_CACHE` 一关软件就没了：用户每天开软件都要重新等一次
# 「推理模型 17 秒」才拿到同一批词。落盘后第二次启动直接 0 开销命中。
# 单独一个 `ai_words.json` 而不是塞进 settings.json —— 扩词结果是个纯派生缓存，
# 让它跟着「设置」一起导出/导入/被 `_sanitize` 清洗没有意义，还会把配置撑大。
_WORDS_FILE = "ai_words.json"
_WORDS_MAX = 60            # 最多留 60 组（每组几十个词，约 200KB 封顶）


def _words_path() -> str:
    try:
        base = os.path.dirname(os.path.abspath(cfg.config_path()))
    except Exception:
        return ""
    return os.path.join(base, _WORDS_FILE) if base else ""


def _words_load() -> dict:
    p = _words_path()
    if not p or not os.path.exists(p):
        return {}
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _words_save(key, words) -> None:
    p = _words_path()
    if not p:
        return
    data = _words_load()
    data.pop(key, None)
    data[key] = list(words)                 # 重新插入 = 置为最新（dict 保序）
    while len(data) > _WORDS_MAX:
        data.pop(next(iter(data)), None)
    tmp = p + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, p)                  # 原子替换，避免写一半断电留下坏文件
    except Exception:
        pass                                # 写不了就算了：这只是派生缓存，不能影响推荐


def _ollama_expand(seed_terms, limit=40, timeout=90, model=None, progress=None):
    """让本地模型把种子词扩成同类词（离线）。失败一律返回 []。

    v1.25.0（反馈 1）：`model` 不再是「探到谁就用谁」，而是走 resolve_model()
    —— 用户在设置里填的模型优先。
    v2.1.4：见上面那段 —— 按模型给 num_predict、结果缓存、失败熔断。
    v2.1.5（P2-3）：
      · **流式** 读取（`stream=True` + NDJSON）。原来 `stream=False` 必须等模型
        吐完最后一个 token 才返回 —— 推理模型实测 17.7 秒全程无反馈。改成流式后
        每收到一段就能解析出词，**凑够 limit+8 个立刻掐断连接**（后半程多是重复项），
        实测同一次输出的前 40 个词在第 3~4 秒就齐了。
      · **落盘持久化**：结果写 `ai_words.json`，下次启动直接命中，不再等 17 秒。
      · `progress(n)` 回调 —— 界面可以显示「AI 已扩出 N 个词」。
    """
    if not seed_terms:
        return []
    use = resolve_model(model)
    if use in _OLLAMA_DEAD:
        return []
    seeds = tuple(str(s) for s in list(seed_terms)[:60])
    # ★ 不能用 `hash(tuple(...))`：CPython 的 str hash 默认每个进程随机化，
    #   同一个种子在两次启动里算出的指纹不同 —— 落盘缓存会**永远命中不了**。
    try:
        import hashlib
        sig = hashlib.md5("|".join(seeds).encode("utf-8")).hexdigest()[:16]
    except Exception:
        sig = str(seeds)[:120]
    key = "%s|%s" % (use, sig)
    hit = _OLLAMA_CACHE.get(key)
    if hit:
        return list(hit)
    disk = _words_load()
    if disk.get(key):
        words = [w for w in disk[key] if isinstance(w, str)][:limit]
        if words:
            _OLLAMA_CACHE[key] = list(words)
            try:
                import applog
                applog.log("[AI扩词] 命中落盘缓存 %s（%d 个词，0 开销）"
                           % (use, len(words)))
            except Exception:
                pass
            return words
    prompt = (
        "请列出 30 个与下列影视标签同类且更具体的标签词。"
        "只输出标签本身，用逗号分隔，不要解释、不要编号、不要思考过程。\n"
        "种子：" + "、".join(seeds))
    # 推理模型要留够「先思考再回答」的预算，否则 output 会被思考吃干净（见上方实测）
    num_predict = 1400 if is_reasoning_model(use) else 220
    body = json.dumps({
        "model": use,
        "prompt": prompt,
        "stream": True,
        "options": {"temperature": 0.4, "num_predict": num_predict},
    }).encode("utf-8")
    text = ""
    think = ""
    done_reason = None
    words = []
    stopped_early = False
    try:
        req = urllib.request.Request(_OLLAMA + "/api/generate", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                ch = ev.get("response") or ""
                if ch:
                    text += ch
                    words = _parse_words(text)
                    if progress:
                        try:
                            progress(len(words))
                        except Exception:
                            pass
                    if len(words) >= limit + 8:
                        stopped_early = True   # 够了就掐断，别等模型把重复项吐完
                        break
                elif ev.get("thinking"):
                    think += ev["thinking"]
                if ev.get("done"):
                    done_reason = ev.get("done_reason")
                    break
    except Exception:
        # 走到这里时 `text` 可能已经有半截可用输出（流式的好处）—— 有就用，没有就失败
        if not text.strip():
            return []
    words = words or _parse_words(text)
    if not words:
        # 思考型模型可能只在 thinking 里产出。但那段是解释文字，直接当标签词用会污染
        # 画像，所以**只做兜底**：截取其中出现的、长度合规的片段，宁可少不可错。
        words = _parse_words(think)
        if not words:
            _OLLAMA_DEAD.add(use)
            try:
                import applog
                applog.log("[AI扩词] 模型 %s 没有产出可用内容（done_reason=%s，"
                           "num_predict=%d）—— 本次会话不再尝试，已回到内置联想"
                           % (use, done_reason, num_predict))
            except Exception:
                pass
            return []
    words = words[:limit]
    _OLLAMA_CACHE[key] = list(words)
    if not stopped_early or text.strip():
        _words_save(key, words)            # 半截掐断的也存：这已经是可用的最好结果
    try:
        import applog
        applog.log("[AI扩词] %s 产出 %d 个词（%s）"
                   % (use, len(words), "提前掐断" if stopped_early else "完整"))
    except Exception:
        pass
    return list(words)


# ---------------------------------------------------------------- 主引擎
class Recommender:
    """把「收藏 + 收藏的演员」折成偏好向量，给全库作品打分。"""

    def __init__(self, settings=None):
        self.s = settings or cfg.get_settings()
        self._cache = {}

    # ------------------------------------------------ 取数
    def _load(self, library=None, progress=None):
        key = library or ""
        cached = self._cache.get(key)
        # v2.1.4：缓存还要带上「写纪元」—— 否则同一个 Recommender 实例在收藏变化后
        # 仍会拿旧 rows 打分（`recommend()` 每次新建实例所以多半没事，但
        # `similar()` / 多次换一批共用实例时会踩到）。
        ep = db.media_epoch()
        if cached is not None and cached[0] == ep:
            return cached[1], cached[2], cached[3]

        def step(i, n, msg):
            if progress:
                progress(i, n, msg)

        step(0, 5, "正在读取作品元数据…")
        rows = db.media_for_insight(library)
        step(1, 5, f"已读取 {len(rows):,} 部作品")
        actors = db.people_links_map("Actor")
        step(2, 5, "正在统计演员关联…")
        directors = db.people_links_map("Director")
        step(3, 5, "正在统计导演关联…")
        self._cache[key] = (ep, rows, actors, directors)
        return rows, actors, directors

    # ------------------------------------------------ 作品 → token 集合
    @staticmethod
    def _tokens(row, actors, directors, min_len=1):
        """一部作品 → {token: 次数}。"""
        toks = Counter()
        tags, studios, _pubs, series = insight.split_tags(row.get("genres"))
        for t in tags:
            if len(t) >= min_len:
                toks["t:" + t] += 1
        for s in studios:
            toks["s:" + s] += 1
        if row.get("studio"):
            toks["s:" + str(row["studio"]).strip()] += 1
        if row.get("collection"):
            toks["x:" + str(row["collection"]).strip()] += 1
        for s in series:
            toks["x:" + s] += 1
        for a in actors.get(row["id"], ()):
            if not insight.is_junk_person(a):
                toks["a:" + a] += 1
        for d in directors.get(row["id"], ()):
            if not insight.is_junk_person(d):
                toks["d:" + d] += 1
        return toks

    def _overrides(self) -> dict:
        """手动权重：{维度: {键: 权重}}。

        **以数据库 `vector_overrides` 表为准**（向量编辑页写的就是它），
        settings.json 里那份只是随配置一起导出/导入的快照；表为空时回退到快照，
        这样「只恢复了 settings.json 的旧备份」也能用。
        """
        ov = {}
        try:
            for dim, key, w, _note, _u in db.vector_overrides():
                ov.setdefault(dim, {})[key] = float(w)
        except Exception:
            ov = {}
        if ov:
            return ov
        snap = self.s.vector_overrides or {}
        return {str(d): {str(k): float(v) for k, v in (vals or {}).items()}
                for d, vals in snap.items() if isinstance(vals, dict)}

    # ------------------------------------------------ 偏好向量
    def build_profile(self, rows=None, actors=None, directors=None, progress=None,
                      guides=None, exclude_fav_ids=None):
        """返回 (profile: {token: weight}, meta: {...})。

        ``guides``（v1.34.0 需求 2）= 本次临时的引导向量，形如
        ``[{"token": "a:さつき芽衣", "weight": 3.0}]`` 或 ``[("a:さつき芽衣", 3.0)]``，
        在**归一化之后**按绝对权重注入（保证「明显加强」而不是被缩放抹平）。
        """
        rows = rows if rows is not None else self._load()[0]
        actors = actors if actors is not None else self._load()[1]
        directors = directors if directors is not None else self._load()[2]

        rec = dict(self.s.recommend or {})
        use_tags = bool(rec.get("use_tags", True))
        use_actors = bool(rec.get("use_actors", True))
        use_directors = bool(rec.get("use_directors", True))
        use_userrating = bool(rec.get("use_userrating", False))

        prof = Counter()
        fav_ids, like_ids = [], []
        used_fav_people = []
        # ---- v2.1.5 P0-2：画像时间衰减 ----
        # 收藏时间来自新增的 `fav_time` 表（点星标时写）；历史收藏没有这条记录，
        # 用 `added_time` 兜底（它是入库时间，比真实收藏时间早，但方向是对的）。
        try:
            half = float(rec.get("profile_half_life", PROFILE_HALF_LIFE) or 0)
        except (TypeError, ValueError):
            half = PROFILE_HALF_LIFE
        fav_ts = {}
        if half > 0:
            try:
                fav_ts = db.fav_times()
            except Exception:
                fav_ts = {}
        _now = time.time()
        fav_person_n = Counter()      # 演员/导演「被收藏的作品数」→ 置信度折减
        _decayed = 0
        _excl_fav = set()
        for _i in (exclude_fav_ids or ()):
            try:
                _excl_fav.add(int(_i))
            except (TypeError, ValueError):
                pass
        for r in rows:
            if r["id"] in _excl_fav:
                continue          # 留出评估（holdout）时这部分**完全不参与**建模
            if r.get("favorite"):
                fav_ids.append(r["id"])
                w_item = 1.0
                if half > 0:
                    w_item = _recency_w(fav_ts.get(r["id"]) or r.get("added_time"),
                                        half, _now)
                    if w_item < 0.999:
                        _decayed += 1
                for t, c in self._tokens(r, actors, directors).items():
                    prof[t] += (DIMS.get(t[0], ("", 1.0))[1]
                                * (1.0 + 0.15 * (c - 1)) * w_item)
                    if t[0] in ("a", "d"):
                        fav_person_n[t[2:]] += 1
            elif use_userrating:
                try:
                    ur = float(r.get("user_rating") or 0)
                except (TypeError, ValueError):
                    ur = 0.0
                if ur >= USER_RATING_LIKE:          # 弱信号：只有明显高于全库的才算
                    like_ids.append(r["id"])
                    for t, c in self._tokens(r, actors, directors).items():
                        prof[t] += DIMS.get(t[0], ("", 1.0))[1] * 0.35

        # ---- v1.33.2（反馈：四位艺人霸屏）根因 A + B 修复 ----
        # 旧逻辑是「① 收藏作品累加 → ② 归一化到 max=1 → ③ 收藏人 += 1.2」，
        # 于是 1.2 拿「归一化后的标签最大 1.0」当参照 → 演员维度天然是标签的 1.2 倍，
        # 再叠加「作品数最多的几位」→ 推荐被头部艺人垄断（实测 top24 命中 15 部 = 63%）。
        #
        # 修法 A（顺序）：先把 142 位「收藏的人」折进 prof，**再一起归一化**。这样
        #   「收藏的人」与「收藏作品贡献的标签」是同一个尺度，不再有 1.2 的绝对优势。
        # 修法 B（稀有度）：收藏人的权重不再恒定 1.2，而是按全库作品数折减 ——
        #   作品越多（越"大众脸"）权重越低，让 3 部作品的冷门收藏演员也有话语权。
        #   公式 fav_w(t) = FAV_PEOPLE_BASE / (1 + ln(1 + works))，再乘维度基础权重。
        #   实测：1 部 → 0.709；37 部（中位）→ 0.259；357 部 → 0.174。
        work_counts = {}
        if use_actors or use_directors:
            try:
                work_counts = db.person_work_counts()
            except Exception:
                work_counts = {}

        fav_people_w = {}
        conf_on = bool(rec.get("actor_confidence", True))
        for p in db.favorite_people():
            name = str(p.get("name") or "").strip()
            if insight.is_junk_person(name):
                continue
            role = (p.get("role_type") or "").lower()
            head = "d" if role.startswith("direct") else "a"
            if head == "a" and not use_actors:
                continue
            if head == "d" and not use_directors:
                continue
            w = _fav_person_weight(work_counts.get(name, 0))
            # v2.1.5 P1-1：**演员置信度**。上一版只按「全库作品数」折减，
            # 但没区分「收藏了 8 部的老熟人」和「只收藏过 1 部的新发现」——
            # 后者很可能是一次偶然，却和前者同权，容易把画像第一位顶给某个
            # 只出现过一次的艺人。这里按「被收藏的作品数」做软化平滑：
            #   1 部 → ×0.747   2 部 → ×0.873   3 部及以上 → ×1.000
            # 用 0.62~1.0 而不是教科书里的 n/(n+2)，是因为后者连 n=8 都只给 0.8，
            # 等于把整个演员维度整体压低（归一化之后又互相抵消，白改一场）。
            if conf_on:
                _n = fav_person_n.get(name, 0)
                w *= ACTOR_CONF_FLOOR + (1.0 - ACTOR_CONF_FLOOR) * min(
                    1.0, _n / float(ACTOR_CONF_FULL))
            prof[head + ":" + name] += w
            fav_people_w[name] = w
            used_fav_people.append((name, p.get("role_type") or "Actor"))

        # **归一化**：把「收藏作品 + 收藏的人」的合计贡献一起缩到 max=1。
        # 归一化必须在收藏人折入**之后**（修法 A），否则收藏人会被当成超过 1.0 的异类。
        if prof:
            mx = max(prof.values()) or 1.0
            for t in list(prof):
                prof[t] /= mx

        if progress:
            progress(3, 5, f"个人画像：{len(fav_ids)} 部收藏 / {len(like_ids)} 部高分 / "
                           f"{len(used_fav_people)} 位收藏人")

        # ---- v1.34.0（需求 2）引导向量：本次临时加权 ----
        # 位置必须在归一化**之后**：归一化按 max 缩放，若在它之前注入，
        # 引导项会连同整个画像一起被缩小（引导权重 3.0 与画像最大项 1.0 的
        # 相对关系虽然保住了，但用户会看到「输入了却没什么变化」—— 因为
        # 归一化后又把最大项压回 1，其余项被拉低，实际是「削弱其他项」而不是
        # 「加强这一项」）。放在之后 = 真正的「在既有画像之上加一根高柱子」。
        applied_guides = _apply_guides(prof, guides)

        # 开关：关掉的维度整类剔掉
        for t in list(prof):
            head = t[0]
            if head == "t" and not use_tags:
                del prof[t]
            elif head == "a" and not use_actors:
                del prof[t]
            elif head == "d" and not use_directors:
                del prof[t]

        # 向量编辑：手动加权覆盖（0 = 屏蔽）
        ov = self._overrides()
        applied = 0
        for t in list(prof):
            dim = DIMS.get(t[0], ("", 0))[0]
            key = t[2:]
            w = (ov.get(dim) or {}).get(key)
            if w is None:
                continue
            applied += 1
            if w == 0:
                del prof[t]
            else:
                prof[t] *= float(w)
        # 手动加进来的正向词（画像里原本没有的）
        for dim, vals in ov.items():
            for key, w in (vals or {}).items():
                if not w:
                    continue
                head = next((h for h, (d, _b) in DIMS.items() if d == dim), None)
                if head:
                    prof[head + ":" + key] += 1.0 * float(w)

        meta = {
            "favorites": len(fav_ids),
            "liked": len(like_ids),
            "fav_people": used_fav_people[:40],
            "fav_people_n": len(used_fav_people),
            "vector_applied": applied,
            # v2.1.5：把新增的三项状态也报出来 —— 推荐页的「依据」文案与冒烟都要能看见
            "recency_half_life": round(half, 1),
            "recency_decayed": _decayed,
            "fav_time_n": len(fav_ts),
            "actor_confidence": conf_on,
            "guides": [{"token": t, "weight": w, "dim": d, "key": k}
                       for t, w, d, k in applied_guides],
        }
        return dict(prof), meta

    # ------------------------------------------------ IDF
    @staticmethod
    def _idf(profile, item_tokens, n_items):
        """df(token) 从候选作品里数；idf = log(N/df) + 1（有下界，避免爆权重）。

        v1.33.2 备注：曾试过「去掉 +1 下界 + 对高 df token 打折」来修根因 C，
        **实测反而更糟**（四位占比 10.9% → 20.3%）。原因：去掉下界后**泛化标签**
        （如「单体作品」占候选池 47%）被压得比演员还低，演员维度相对权重回升。
        结论：idf 不动，A（归一化顺序）+ B（稀有度权重）已足够。
        """
        df = Counter()
        for toks in item_tokens:
            for t in toks:
                if t in profile:
                    df[t] += 1
        out = {}
        for t in profile:
            d = df.get(t, 0)
            out[t] = (math.log((n_items + 1) / (d + 1)) + 1.0)
        return out


    # ------------------------------------------------ 联想扩展（AI 模式）
    @staticmethod
    def _cooccur_expand(profile, item_tokens, top_k=10, factor=0.30, max_terms=60):
        """内置离线联想：用作品内的标签共现，给每个种子词补一批「常一起出现」的词。

        P(B|A) = count(A 与 B 同现) / count(A)；只补 P 高的前 top_k 个，
        权重 = 原权重 × P × factor（远低于原始种子，只做「拓宽」不做「改口」）。
        """
        seeds = [t for t in profile if t.startswith("t:")]
        if not seeds:
            return profile
        seed_set = set(seeds)
        co = {s: Counter() for s in seed_set}
        for toks in item_tokens:
            present = [t for t in toks if t in seed_set]
            if len(present) < 2:
                continue
            for a in present:
                for b in present:
                    if a != b:
                        co[a][b] += 1
        out = dict(profile)
        added = 0
        for s in seeds:
            total = sum(co[s].values())
            if total <= 0:
                continue
            for b, c in co[s].most_common(top_k):
                p = c / max(total, 1)
                if p < 0.25:
                    continue
                w = abs(profile[s]) * p * factor
                out[b] = out.get(b, 0.0) + w
                added += 1
                if added >= max_terms:
                    return out
        return out

    # ------------------------------------------------ 主入口
    def recommend(self, limit=24, algo="normal", library=None, exclude_ids=(),
                  explore=0.25, diversity=None, progress=None, with_reasons=True,
                  ai_model=None, guides=None):
        """返回 {'picks': [row + score/reason], 'meta': {...}, 'algo': ...}。

        ``guides``（v1.34.0 需求 2）：本次**临时**的引导向量，不落库。
        """
        rec = dict(self.s.recommend or {})
        limit = int(limit or rec.get("count", 24))
        limit = max(6, min(120, limit))
        if diversity is None:
            diversity = float(rec.get("diversity", 0.35))
        exclude = set()
        for i in (exclude_ids or ()):
            try:
                exclude.add(int(i))
            except (TypeError, ValueError):
                continue
        use_directors = bool(rec.get("use_directors", True))
        excl_watched = bool(rec.get("exclude_watched", False))

        if progress:
            progress(0, 5, "正在准备候选池…")
        rows, actors, directors = self._load(library, progress)
        profile, meta = self.build_profile(rows, actors, directors, progress,
                                           guides=guides)
        if not profile:
            return {"picks": [], "meta": meta, "algo": algo, "engine": "none",
                    "empty": "还没有任何收藏 / 打分数据 —— 先给几部片子点星标，"
                             "或在演员库里收藏几位演员，推荐才有依据。"}

        item_tokens, item_rows = [], []
        # v2.1.4：候选池（tokens）**与 exclude 无关**，先算「全量」再按 exclude 过滤，
        # 这样同一份库内容在「换一批」之间可以整块复用（365ms → 0ms）。
        # 注意不能把 exclude 掺进缓存 key —— 那样每换一批就失效，等于没做。
        cand_key = (library or "", db.media_epoch())
        cand = _CAND_CACHE.get(cand_key)
        if cand is None:
            all_rows, all_toks = [], []
            for r in rows:
                if r.get("favorite"):
                    continue                   # 已经收藏的不再推荐
                toks = self._tokens(r, actors, directors)
                if not toks:
                    continue
                all_rows.append(r)
                all_toks.append(toks)
            cand = _memo(_CAND_CACHE, cand_key, (all_rows, all_toks))
        all_rows, all_toks = cand
        # 按 exclude / 「排除已看」过滤（纯过滤，3ms 级）。同一套判据后面给 `head` 复用，
        # 否则「缓存里被排除的条目仍占着前 1500 的名额」，换到十几批后可选数会悄悄变少。
        def _skip(r) -> bool:
            if r["id"] in exclude:
                return True
            if excl_watched and int(r.get("play_count") or 0) > 0:
                return True
            return False

        item_rows, item_tokens = [], []
        for r, toks in zip(all_rows, all_toks):
            # v1.25.0（反馈 3）**根因修复**：`exclude` 上面算出来了，但这个循环里
            # 一直没有用它 —— 也就是说「换一批」从 v1.24.0 起实际从未生效，
            # 每点一次拿到的还是同一批 24 部（只是顺序可能不同）。补上真正的避让。
            if _skip(r):
                continue
            item_rows.append(r)
            item_tokens.append(toks)
        n_items = max(len(item_rows), 1)
        if progress:
            progress(4, 5, f"候选池 {n_items:,} 部，正在打分…")

        engine = "builtin"
        idf = {}
        # AI 模式：共现联想 + 本地模型扩词。两者都**只依赖画像**，可以缓存。
        if algo == "ai":
            fp0 = _profile_fp(profile)
            coo = _COOC_CACHE.get((fp0, db.media_epoch()))
            if coo is None:
                before = sum(profile.values())
                coo = self._cooccur_expand(profile, all_toks)
                # 压测实测：画像已覆盖 2680 个 token 时，共现扩词一个都加不进去（
                # 「收藏 2165 部」把标签空间铺满了）—— 这种情况下 `_cooccur_expand`
                # 白跑 459ms，后面的 idf 也白算。用「权重和有没有变」廉价判定。
                if abs(sum(coo.values()) - before) <= 1e-9:
                    coo = dict(profile)          # 没变化就存一份「原样」，别存那个大的中间体
                _memo(_COOC_CACHE, (fp0, db.media_epoch()), coo)
            profile = dict(coo)
            seeds = [t[2:] for t in list(profile)[:40] if t.startswith("t:")]
            extra = _ollama_expand(
                seeds, model=ai_model or rec.get("ai_model"),
                progress=(lambda n: progress(4, 5, f"AI 已扩出 {n} 个词…"))
                if progress else None)
            for w in extra:
                if ("t:" + w) in profile or ("a:" + w) in profile:
                    continue
                profile["t:" + w] = 0.6
            if extra:
                engine = "ollama"

        # 打分结果缓存：只在「库内容 + 画像 + 算法」都没变时复用（省 idf 70 + 打分 241）
        # v2.1.5：再把「打分相关偏好」的指纹并进 key —— 否则用户在设置里关掉质量先验、
        # 把协同权重拖到 0，缓存照旧命中，界面一点变化都没有，会以为开关坏了。
        s_key = (library or "", algo, _profile_fp(profile), db.media_epoch(),
                 _rec_sig(rec))
        cached = _SCORE_CACHE.get(s_key)
        if cached is not None:
            scored, engine = cached
        else:
            idf = self._idf(profile, all_toks, max(len(all_toks), 1))
            pvec, pnorm = self._normalize(profile, idf)
            scored = []
            for row, toks in zip(all_rows, all_toks):
                s, norm, hit = self._cosine(pvec, pnorm, toks, idf)
                if s <= 0:
                    continue
                # 真余弦：除 **两侧范数**。只除 item 那一侧会得到上万量级的「分数」，
                # 排序虽然还对，但界面上的数字毫无意义、也没法跨算法比较。
                s = s / max(pnorm * norm, 1e-9)
                s *= self._boost(row, rec)
                scored.append((s, row, hit))
            scored.sort(key=lambda x: -x[0])
            _memo(_SCORE_CACHE, s_key, (scored, engine))

        # 缓存里的 scored 不带 tokens（省下近百 MB），这里只给「会进 MMR 的前 1500 个
        # 可用候选」重新取一次 tokens —— 至多 1500 次 `_tokens` 约 12ms，
        # 比让 53MB 的 tokens 表跟着 scored 一起常驻划算。
        tok_by_id = {r["id"]: tk for r, tk in zip(item_rows, item_tokens)}

        # ---------------------------------------------------------------- 重排（v2.1.5）
        # 有两个因子**与画像无关**，绝对不能烘进上面的打分缓存：
        #   · 曝光去偏 —— 依赖 `smart_history`，而它**每换一批就会变**，烘进去等于
        #     让打分缓存每轮都失效（实测换一批从 107ms 退回 ~1200ms）。
        #   · 协同项   —— 依赖播放行为，虽然也吃 epoch，但归一化要用候选池，
        #     单独放在这里能把「阈值」和「缓存」两件事解耦。
        # 它们是**纯乘法**，改的是顺序而非分数本身，所以乘完必须重排。
        # ⚠ 只重排前 8000 名（不是全量 4.8 万）：因子范围是 0.5~1.15，
        #   排在 8000 名之后的作品乘满了也挤不进前 1500，全量重排纯属白花 70ms。
        top = scored[:_RERANK_TOP]
        mult = self._rerank_factors(
            [r for _s, r, _h in top],
            [tok_by_id.get(r["id"]) or () for _s, r, _h in top],
            rec, actors, directors, heat_rows=rows)
        if mult:
            top = [(s * mult.get(row["id"], 1.0), row, hit)
                   for s, row, hit in top]
            top.sort(key=lambda x: -x[0])
            scored = top + scored[_RERANK_TOP:]

        if not scored:
            return {"picks": [], "meta": meta, "algo": algo, "engine": engine,
                    "empty": "没有算出可推荐的作品（候选池为空）。"}
        head = []
        for s, row, hit in scored:
            toks = tok_by_id.get(row["id"])
            if toks is None:            # 被 exclude / 排除已看挡掉的
                continue
            head.append((s, row, toks, hit))
            if len(head) >= 1500:
                break
        if not head:
            return {"picks": [], "meta": meta, "algo": algo, "engine": engine,
                    "empty": "没有算出可推荐的作品（候选池为空）。"}

        picks = self._mmr(head, limit, diversity, idf,
                          struct=bool(rec.get("struct_dedup", True)))
        out = []
        for s, row, toks, hit in picks:
            item = dict(row)
            item["score"] = round(float(s), 4)
            if with_reasons:
                item["reason"] = self._reason(hit, algo, engine, s)
            out.append(item)
        if progress:
            progress(5, 5, f"推荐完成：{len(out)} 部")
        return {"picks": out, "meta": meta, "algo": algo, "engine": engine,
                "pool": n_items,
                "profile_top": [(t, round(w, 3)) for t, w in
                                sorted(profile.items(), key=lambda kv: -kv[1])[:24]]}

    # ------------------------------------------------ 离线评估（v2.1.5 P2-2）
    def evaluate(self, holdout=200, k=20, library=None, overrides=None):
        """留出法离线评估：把**最近收藏的 N 部**从画像里挖掉，看推荐能否找回来。

        指标：
          · `recall@k` —— 前 k 部里命中几成留出项（随机基线 ≈ k / 候选池大小）
          · `nDCG@k`   —— 命中项越靠前分越高（0~1）

        为什么值得做：以前判断「算法改好没有」只能肉眼看一屏，改一个参数就要重新
        感觉一遍，既不可复现也没法回退比较。现在任何改动都能给出一个**可复现的数字**
        —— 本方法的返回值里同时带了「新版六项全关」的基线，差值就是这批改动的净收益。

        ⚠ 留出项在库里仍然是 `favorite=1`，所以候选池必须**特批**它们进来
        （`all_rows` 正常逻辑会跳过所有收藏）；画像侧则用 `exclude_fav_ids` 把它们
        完全排除，否则等于「用答案去猜答案」，recall 永远接近 1.0。
        """
        rows, actors, directors = self._load(library)
        try:
            fav_ts = db.fav_times()
        except Exception:
            fav_ts = {}
        fav = [r for r in rows if r.get("favorite")]
        if len(fav) < 40:
            return {"ok": False, "msg": "收藏不足 40 部，留出评估没有统计意义。"}
        holdout = max(10, min(int(holdout or 200), len(fav) // 3))
        # 按收藏时间升序，取最后 N 部当留出集。`added_time` 兜底（历史收藏没有 fav_time）
        fav.sort(key=lambda r: float(fav_ts.get(r["id"]) or r.get("added_time") or 0))
        hold = [r["id"] for r in fav[-holdout:]]
        hold_set = set(hold)

        cand = []
        for r in rows:
            if r.get("favorite") and r["id"] not in hold_set:
                continue                  # 训练集里的收藏照旧不进候选池
            tk = self._tokens(r, actors, directors)
            if tk:
                cand.append((r, tk))
        if not cand:
            return {"ok": False, "msg": "候选池为空。"}
        cand_rows = [r for r, _t in cand]
        cand_toks = [t for _r, t in cand]

        orig = dict(self.s.recommend or {})

        def _run(override):
            rec = dict(orig)
            rec.update(override)
            self.s.recommend = rec
            try:
                prof, _meta = self.build_profile(rows, actors, directors,
                                                 exclude_fav_ids=hold)
                if not prof:
                    return None
                idf = self._idf(prof, cand_toks, len(cand_toks))
                pvec, pnorm = self._normalize(prof, idf)
                scored = []
                for row, tk in cand:
                    s, norm, _hit = self._cosine(pvec, pnorm, tk, idf)
                    if s <= 0:
                        continue
                    s = s / max(pnorm * norm, 1e-9) * self._boost(row, rec)
                    scored.append((s, row, tk, None))
                scored.sort(key=lambda x: -x[0])
                mult = self._rerank_factors(cand_rows, cand_toks, rec,
                                            actors, directors, heat_rows=rows)
                if mult:
                    scored = [(s * mult.get(r["id"], 1.0), r, tk, h)
                              for s, r, tk, h in scored]
                    scored.sort(key=lambda x: -x[0])
                if not scored:
                    return None
                # 前 2000 名（MMR 之前）里命中几成留出项 —— 内容型推荐的核心诊断指标：
                # 「留出项到底有没有进候选前列」。它只反映**打分**是否把对的东西浮上来，
                # 不被 MMR 的重排噪声干扰，比 recall@20 稳定得多，也更容易解读。
                top_ids = {r["id"] for _s, r, _tk, _h in scored[:2000]}
                hit2k = len(hold_set & top_ids) / float(len(hold_set))
                picks = self._mmr(scored[:601], k,
                                  float(rec.get("diversity", 0.35)), idf,
                                  struct=bool(rec.get("struct_dedup", True)))
                ids = [p[1]["id"] for p in picks]
                hit = [1.0 if i in hold_set else 0.0 for i in ids]
                recall = sum(hit) / float(len(hold_set))
                dcg = sum(h / math.log2(i + 2) for i, h in enumerate(hit))
                idcg = sum(1.0 / math.log2(i + 2)
                           for i in range(min(len(hold_set), len(ids))))
                return {"recall": recall, "ndcg": (dcg / idcg) if idcg else 0.0,
                        "hits": int(sum(hit)), "hit2k": hit2k, "ids": ids}
            finally:
                self.s.recommend = orig

        try:
            new = _run(overrides or {})
            # `overrides` 显式传入时只跑这一种配置（消融实验用）；否则连带跑一遍基线。
            old = None if overrides is not None else _run(
                {"profile_half_life": 0, "actor_confidence": False,
                 "quality_prior": False, "cf_weight": 0,
                 "exposure_debias": False, "struct_dedup": False})
        finally:
            self.s.recommend = orig
        if not new:
            return {"ok": False, "msg": "画像为空（收藏不足以建模）。"}
        out = {"ok": True, "holdout": len(hold), "k": k, "pool": len(cand),
               "recall": round(new["recall"], 4), "ndcg": round(new["ndcg"], 4),
               "hits": new["hits"], "hit2k": round(new["hit2k"], 4)}
        if old:
            out.update({"base_recall": round(old["recall"], 4),
                        "base_ndcg": round(old["ndcg"], 4),
                        "base_hits": old["hits"],
                        "base_hit2k": round(old["hit2k"], 4),
                        "lift_recall": round(new["recall"] - old["recall"], 4),
                        "lift_ndcg": round(new["ndcg"] - old["ndcg"], 4),
                        "lift_hit2k": round(new["hit2k"] - old["hit2k"], 4)})
        return out

    # ------------------------------------------------ 打分辅助
    def _exposure_counts(self):
        """{media_id: 出现在多少轮推荐历史里}（只看最近 20 轮，够用且够便宜）。"""
        n = Counter()
        try:
            hist = list(self.s.smart_history or [])[-20:]
        except Exception:
            return n
        for h in hist:
            try:
                for i in (h.get("ids") or ()):
                    n[int(i)] += 1
            except (TypeError, ValueError, AttributeError):
                continue
        return n

    def _cf_heat(self, rows, actors, directors):
        """协同项：{演员/导演: 本机播放热度}。

        为什么用「播放」而不是「谁和谁一起被收藏」：本库只有 1 个用户，没有
        user-item 矩阵，标准 CF 无从谈起；但 `play_count` 是**行为**而不是画像
        猜出来的偏好 —— 「收藏了 X 却从不播 Y」这件事，标签相似度永远看不到。
        只统计播过的行，一部没播过就返回空（零成本，没配播放器也不会多算）。
        """
        epoch = db.media_epoch()
        hit = _PLAY_CACHE.get(epoch)
        if hit is not None:
            return hit
        heat = Counter()
        for r in rows:
            try:
                pc = int(r.get("play_count") or 0)
            except (TypeError, ValueError):
                pc = 0
            if pc <= 0:
                continue
            w = min(pc, 5)              # 刷了 30 遍不等于 6 倍喜欢，封顶
            for t in self._tokens(r, actors, directors):
                if t[0] in ("a", "d"):
                    heat[t[2:]] += w
        if len(_PLAY_CACHE) >= _CACHE_LIMIT:
            _PLAY_CACHE.clear()
        _PLAY_CACHE[epoch] = dict(heat)
        return heat

    def _rerank_factors(self, rows, toks_list, rec, actors=None, directors=None,
                        heat_rows=None):
        """返回 {media_id: 乘法因子}；没有非 1.0 因子时返回 {}（调用方据此跳过重排）。"""
        expo_on = bool(rec.get("exposure_debias", True))
        try:
            cf_w = float(rec.get("cf_weight", CF_WEIGHT) or 0)
        except (TypeError, ValueError):
            cf_w = CF_WEIGHT
        expo = self._exposure_counts() if expo_on else {}
        # 热度必须从**全量行**算：传进来的 `rows` 可能只是前 8000 名（重排窗口），
        # 拿它算热度会漏掉播放过但排名靠后的作品。
        heat = (self._cf_heat(heat_rows if heat_rows is not None else rows,
                              actors, directors) if cf_w > 0 else {})
        if not expo and not heat:
            return {}
        out = {}
        for r, toks in zip(rows, toks_list):
            m = 1.0
            n = expo.get(r["id"], 0)
            if n:
                # 1/(1+K·n)：推过 1 轮 ×0.89、3 轮 ×0.74、8 轮 ×0.51 ——
                # 是「让位」而不是「封杀」，连着推了很多轮仍然留在池子里。
                m /= (1.0 + EXPOSURE_K * n)
            if heat:
                h = 0.0
                for t in toks:
                    if t[0] in ("a", "d"):
                        h += heat.get(t[2:], 0.0)
                if h > 0:
                    # h/(h+3) 饱和：播过 3 次 ≈ 0.5、10 次 ≈ 0.77，不会让一个人霸屏。
                    m *= 1.0 + cf_w * (h / (h + 3.0))
            if m != 1.0:
                out[r["id"]] = m
        return out

    @staticmethod
    def _boost(row, rec):
        """分数先验：年份微加成 + **质量乘性先验**（v2.1.5 P1-2）。

        为什么改乘法：原来的 `rating` / `user_rating` 只是「简历式」字段，压根没进分数；
        即便进了，线性加分也会被标签相似度的差值淹没 —— 一部 5 分片和一部 3 分片
        在相似度上差 0.02，线性加 0.3 分就完全盖过去了。改成乘法后，
        「相似度接近时高分片稳定胜出」，而相似度差得多时仍然是相似度说了算。

        刻度（实测本库）：`rating` 是 **0~5**（5.0 有 6718 条、None 有 9331 条），
        `user_rating` 是 **0~10**（10.0 有 16580 条 —— 这是个「批量全打满分」的值，
        所以它只能做「轻微倾斜」，绝不能当强先验）。
        """
        try:
            y = int(row.get("year") or 0)
        except (TypeError, ValueError):
            y = 0
        b = 1.0
        if y >= 2023:
            b += 0.06
        elif y >= 2020:
            b += 0.03
        if rec.get("quality_prior", True):
            try:
                rt = float(row.get("rating") or 0)
            except (TypeError, ValueError):
                rt = 0.0
            if rt > 0:                       # 0~5 分制：3 分 ≈ 1.03，5 分 ≈ 1.15
                b *= max(0.85, min(1.15, 0.85 + RATING_SLOPE * rt))
            try:
                ur = float(row.get("user_rating") or 0)
            except (TypeError, ValueError):
                ur = 0.0
            if ur > 0:                       # 0~10 分制：8.5 ≈ 1.03，10 ≈ 1.05
                b *= max(0.88, min(1.06, URATING_BASE + URATING_SLOPE * ur))
        return b

    @staticmethod
    def _normalize(profile, idf):
        vec = {t: w * idf.get(t, 1.0) for t, w in profile.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return vec, norm

    @staticmethod
    def _cosine(pvec, pnorm, toks, idf):
        dot = 0.0
        n2 = 0.0
        hit = []
        for t, c in toks.items():
            w = idf.get(t, 1.0) * (1.0 + 0.2 * (c - 1))
            n2 += w * w
            pv = pvec.get(t)
            if pv:
                dot += pv * w
                hit.append((t, pv * w))
        if n2 <= 0:
            return 0.0, 1.0, []
        hit.sort(key=lambda kv: -kv[1])
        return dot, math.sqrt(n2), hit[:4]

    @staticmethod
    def _reason(hit, algo, engine, score) -> str:
        if not hit:
            return "综合相似度 %.3f" % score
        bits = []
        for t, _v in hit[:3]:
            dim = DIMS.get(t[0], ("tag", 0))[0]
            bits.append(f"{dim_cn(dim)}「{t[2:]}」")
        if algo == "ai":
            tag = "AI 算法（本地 Ollama 扩词）" if engine == "ollama" else "AI 算法（内置离线联想）"
        else:
            tag = "普通算法"
        return f"{tag}：命中 " + "、".join(bits) + f"（相似度 {score:.3f}）"

    @staticmethod
    def _mmr(scored, k, diversity, idf, struct=True):
        """最大边际相关：先拿最高分，之后每步减去「与已选作品的相似度」，
        避免一整屏都是同一系列 / 同一演员的片子。

        v2.1.4 性能重写（压测实测 **531ms → ~40ms**，13 倍）：
        原实现每选一部就把「剩下 600 个候选 × 已选 N 部」的相似度**全部重算**一遍，
        k=27 时约 27×600×13 ≈ 21 万次 `_jaccard`。但 MMR 的 `worst` 是
        `max(与所有已选相似度)`，**选进新的一项只会让 worst 变大，不会变小** ——
        所以完全可以**增量维护**：每轮只用「刚选中的那一部」去更新其余候选的 worst，
        共 600×27 ≈ 1.6 万次，数学上与原式**完全等价**（不是近似）。
        另外把每个候选的 `||toks||` 预先算好传进去，省掉每次重算范数。

        v2.1.5：相似度从「只有标签余弦」升级成 **max(标签余弦, 结构相似度)** ——
        结构 = 同番号前缀 / 同演员（见 `_struct_p`）。`struct=False` 回到旧行为。
        """
        if not scored or k <= 0:
            return []
        lam = max(0.0, min(0.9, float(diversity)))
        picked = [scored[0]]
        # 只在前 600 名里挑（原本也是 `pool[:600]`，这里直接切掉省得每次再切片）
        pool = list(scored[1:601])
        norms = [_norm(toks) for _s, _r, toks, _h in pool]
        # 结构信号只算一次：600 个前缀 + 600 个演员集合，后面 1.6 万次比较直接复用
        if struct:
            pfx = [_series_prefix(r) for _s, r, _t, _h in pool]
            acts = [frozenset(t for t in tk if t.startswith("a:"))
                    for _s, _r, tk, _h in pool]
            pfx0 = _series_prefix(scored[0][1])
            acts0 = frozenset(t for t in scored[0][2] if t.startswith("a:"))
        else:
            pfx = [""] * len(pool)
            acts = [frozenset()] * len(pool)
            pfx0, acts0 = "", frozenset()
        # ★ 初值必须带上「种子（最高分那部）」的相似度 —— 朴素版每轮的 max 都含
        #   picked[0]。这里忘了算，等于第一部作品永远不产生多样性惩罚，
        #   MMR 退化成「纯按分数排」，同系列扎堆的老毛病会复发（λ=0 时看不出来）。
        seed_toks = scored[0][2]
        n_seed = _norm(seed_toks)
        worst = []
        for i in range(len(pool)):
            j = _jaccard(seed_toks, pool[i][2], n_seed, norms[i])
            if struct:
                j = max(j, _struct_p(pfx0, acts0, pfx[i], acts[i]))
            worst.append(j)
        while pool and len(picked) < k:
            best_i, best_v = 0, None
            for i in range(len(pool)):
                v = (1.0 - lam) * pool[i][0] - lam * worst[i]
                if best_v is None or v > best_v:
                    best_i, best_v = i, v
            chosen = pool.pop(best_i)
            worst.pop(best_i)
            n_ch = norms.pop(best_i)
            c_pfx = pfx.pop(best_i)
            c_act = acts.pop(best_i)
            picked.append(chosen)
            toks_ch = chosen[2]
            for i in range(len(pool)):
                j = _jaccard(toks_ch, pool[i][2], n_ch, norms[i])
                if struct:
                    s2 = _struct_p(c_pfx, c_act, pfx[i], acts[i])
                    if s2 > j:
                        j = s2
                if j > worst[i]:
                    worst[i] = j
        return picked

    # ------------------------------------------------ 相似作品（详情页可用）
    def similar(self, media_id, limit=12, progress=None):
        rows, actors, directors = self._load(progress=progress)
        target = next((r for r in rows if r["id"] == int(media_id)), None)
        if target is None:
            return []
        ttok = self._tokens(target, actors, directors)
        if not ttok:
            return []
        out = []
        for r in rows:
            if r["id"] == target["id"]:
                continue
            toks = self._tokens(r, actors, directors)
            sim = _jaccard(ttok, toks)
            if sim > 0:
                out.append((sim, r))
        out.sort(key=lambda x: -x[0])
        return [dict(r, score=round(s, 4)) for s, r in out[:limit]]


def _norm(toks) -> float:
    """token 计数向量的 L2 范数（`_jaccard` / MMR 反复要用，预算一次省一半开销）。"""
    if not toks:
        return 1.0
    return math.sqrt(sum(c * c for c in toks.values())) or 1.0


def _jaccard(a, b, na=None, nb=None) -> float:
    """集合余弦（用次数加权），比严格 Jaccard 更平滑。

    v2.1.4：`na` / `nb` 可由调用方传入已算好的范数（MMR 里每个候选复用同一个），
    不传就现算 —— 保持 `similar()` 等旧调用点行为不变。
    """
    if not a or not b:
        return 0.0
    small, large = (a, b) if len(a) <= len(b) else (b, a)
    dot = 0.0
    for t, c in small.items():
        c2 = large.get(t)
        if c2:
            dot += c * c2
    if dot <= 0:
        return 0.0
    if na is None:
        na = math.sqrt(sum(c * c for c in a.values()))
    if nb is None:
        nb = math.sqrt(sum(c * c for c in b.values()))
    return dot / ((na * nb) or 1.0)


# ---------------------------------------------------------------- 便捷入口
def recommend(page=1, limit=24, algo=None, library=None, progress=None, guides=None):
    """给 UI 用的一步函数：`page` 递增 = 换一批。

    v1.25.0（反馈 3）：避让范围从「只看上一批」改成「最近 N 轮」—— N 由
    「工具 → 智能推荐 → 推荐范围与偏好 → 已经推荐的 N 轮内不再出现」决定
    （0 = 不限制）。另外**不管第几页都会避让**：v1.24.x 只在 page > 1 时避让，
    于是重新进推荐页（page 回到 1）永远看到同一批。

    v1.34.0（需求 2）：``guides`` = 本次临时的引导向量（推荐墙顶部输入框），
    形如 ``[{"token": "a:さつき芽衣", "weight": 3.0}]``，**不落库、不退出本次会话**。
    """
    s = cfg.get_settings()
    algo = algo or (s.recommend or {}).get("algo", "normal")
    excl = s.recent_smart_ids()
    r = Recommender(s)
    res = r.recommend(limit=limit, algo=algo, library=library,
                      exclude_ids=excl, progress=progress,
                      ai_model=(s.recommend or {}).get("ai_model"),
                      guides=guides)
    ids = [p["id"] for p in res.get("picks", [])]
    if ids:
        s.push_smart_round(ids)
    res["excluded"] = len(excl)
    res["round"] = (s.smart_history[-1]["round"] if s.smart_history else 0)
    return res


__all__ = ["Recommender", "recommend", "ai_status", "probe_ollama", "list_models",
           "resolve_model", "configured_model", "DIMS", "dim_cn",
           "resolve_guide_token", "GUIDE_HEAD", "GUIDE_DEFAULT_WEIGHT",
           "GUIDE_MIN_WEIGHT", "GUIDE_MAX_WEIGHT",
           "OLLAMA_URL", "OLLAMA_HOST"]
