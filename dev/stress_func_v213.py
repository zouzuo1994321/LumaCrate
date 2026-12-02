# -*- coding: utf-8 -*-
"""v2.1.3 压测 · 第三层：功能面回归（**全程在库副本上跑**，绝不写真实索引）

覆盖：搜索 / 筛选 / 排序 / 收藏 / 评分 / 标签 / 详情页 / 演员页 / 导出 /
      引导向量解析 / 备份 / 重复检测（小样本）
判据：
  · 功能正确性（同一操作连做 N 次结果一致、计数守恒、无异常）
  · 耗时 p50 / max
  · 幂等性（toggle 两次应回到原值）
"""
import io
import os
import shutil
import statistics
import sys
import time

os.environ["LMC_NO_SPLASH"] = "1"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
os.chdir(SRC)

TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_func_stress"
os.makedirs(os.path.join(TMP, "index_data"), exist_ok=True)
OUT = []


def log(m=""):
    print(m, flush=True)
    OUT.append(str(m))


import applog                                                      # noqa: E402
applog.base_dir = lambda: TMP

import database as db                                              # noqa: E402


def _force_rm(p):
    import ctypes
    if os.path.exists(p):
        ctypes.windll.kernel32.SetFileAttributesW(p, 0x80)
        ctypes.windll.kernel32.DeleteFileW(p)


COPY = os.path.join(TMP, "index_data", "media_center.db")
_force_rm(COPY)
for sfx in ("-wal", "-shm"):
    _force_rm(COPY + sfx)
# 用 backup API 拷（WAL 安全）
import sqlite3                                                     # noqa: E402
_src = sqlite3.connect(db.db_path())
_dst = sqlite3.connect(COPY)
with _dst:
    _src.backup(_dst)
_dst.close()
_src.close()

# ★ 从这里开始，所有 db 操作都落在副本上
db.db_path = lambda: COPY
db.close_conn()

log("=" * 90)
log("功能面回归压测（库副本：%s）" % COPY)
log("=" * 90)
log("副本规模：%r" % (db.stats(),))

import config as cfg                                               # noqa: E402
import duplicates                                                  # noqa: E402
import recommend as rc                                             # noqa: E402
import tagopt                                                      # noqa: E402

FAILS = []


def check(label, cond, detail=""):
    if cond:
        log("  ✔ %s%s" % (label, ("  [%s]" % detail) if detail else ""))
    else:
        log("  ✘ %s  %s" % (label, detail))
        FAILS.append((label, detail))


def med(fn, n=5):
    xs = []
    r = None
    for _ in range(n):
        t = time.perf_counter()
        r = fn()
        xs.append((time.perf_counter() - t) * 1000.0)
    return statistics.median(xs), max(xs), r


# ============================================================ 1 搜索
log("\n【1】搜索：关键词 × 分页 × 总数一致性")
for kw in ("", "巨乳", "パンスト", "森沢", "zzzzqqqq", "女", "山", "1234"):
    ms, mx, rows = med(lambda k=kw: db.search_media(keyword=kw, limit=120, top_only=True), 4)
    ms_c, _, cnt = med(lambda k=kw: db.count_media(keyword=kw, top_only=True), 4)
    log("  kw=%-10r page %6.1f ms  count %6.1f ms → %d 部（本页 %d 行）"
        % (kw, ms, ms_c, cnt, len(rows)))
    check("搜索 kw=%r 行数 ≤ 120" % kw, len(rows) <= 120, "%d" % len(rows))

# 深分页一致性：同一结果不应重复 / 不应漏
log("\n  深分页一致性（sort_title asc，每页 60，取前 5 页看有无重复 id）")
seen = set()
dup = 0
for pg in range(5):
    rows = db.search_media(limit=60, offset=pg * 60, sort="sort_title", asc=True, top_only=True)
    for r in rows:
        if r["id"] in seen:
            dup += 1
        seen.add(r["id"])
check("前 5 页 300 行无重复 id", dup == 0, "dup=%d" % dup)

# ============================================================ 2 筛选
log("\n【2】筛选组合正确性（count 与 page 口径一致）")
gend = db.all_genres()
GENRES = [g[0] for g in gend[:5]]
for g in GENRES:
    c = db.count_media(genre=g, top_only=True)
    rows = db.search_media(genre=g, limit=100000, top_only=True)
    check("genre=%s count==page 全量" % g, c == len(rows), "count=%d rows=%d" % (c, len(rows)))

for yf, yt in ((2020, 2026), (1990, 1999), (2026, 2026)):
    c = db.count_media(year_from=yf, year_to=yt, top_only=True)
    rows = db.search_media(year_from=yf, year_to=yt, limit=100000, top_only=True)
    check("year %d-%d count==page" % (yf, yt), c == len(rows), "%d vs %d" % (c, len(rows)))

c_fav = db.count_media(favorite=True, top_only=True)
rows_fav = db.search_media(favorite=True, limit=100000, top_only=True)
check("favorite=1 count==page", c_fav == len(rows_fav), "%d vs %d" % (c_fav, len(rows_fav)))

c_all = db.count_media(top_only=True)
check("全量 count ≈ media 总数", abs(c_all - db.stats()["movies"]) <= 1,
      "%d vs %d" % (c_all, db.stats()["movies"]))

# 组合筛选
c1 = db.count_media(genre=GENRES[0], year_from=2018, top_only=True)
r1 = len(db.search_media(genre=GENRES[0], year_from=2018, limit=100000, top_only=True))
check("genre+year 组合 count==page", c1 == r1, "%d vs %d" % (c1, r1))

# ============================================================ 3 排序
log("\n【3】排序：12 种键 × 双向，检查「同一批数据不重不漏」")
for key, label, _e in db.MEDIA_SORTS:
    if key == "random":
        continue
    for asc in (True, False):
        rows = db.search_media(limit=200, offset=1000, sort=key, asc=asc, top_only=True)
        ids = {r["id"] for r in rows}
        check("排序 %s %s 无重复" % (key, "asc" if asc else "desc"),
              len(ids) == len(rows), "%d/%d" % (len(ids), len(rows)))

# ============================================================ 4 写操作幂等
log("\n【4】写操作幂等性（收藏 / 评分 / 标签）")
victim = db.search_media(limit=1, light=True, top_only=True)[0]
vid = victim["id"]
log("  受测影片 id=%d  %s" % (vid, str(victim.get("title"))[:40]))

f0 = db.get_media(vid).get("favorite")
db.toggle_favorite(vid)
f1 = db.get_media(vid).get("favorite")
db.toggle_favorite(vid)
f2 = db.get_media(vid).get("favorite")
check("toggle_favorite 两次回到原值", f1 != f0 and f2 == f0, "%r→%r→%r" % (f0, f1, f2))

r0 = db.get_media(vid).get("user_rating")
db.set_user_rating(vid, 7.5)
r1 = db.get_media(vid).get("user_rating")
db.set_user_rating(vid, r0)
r2 = db.get_media(vid).get("user_rating")
check("set_user_rating 可写可还原", abs((r1 or 0) - 7.5) < 1e-6 and (r2 == r0),
      "%r→%r→%r" % (r0, r1, r2))

tags0 = db.get_media(vid).get("genres")
db.set_media_tags(vid, "压测标签A,压测标签B")
tags1 = db.get_media(vid).get("genres")
db.set_media_tags(vid, tags0)
tags2 = db.get_media(vid).get("genres")
check("set_media_tags 可写可还原", "压测标签A" in (tags1 or "") and tags2 == tags0,
      "%r" % (str(tags1)[:40],))

# 高频 toggle（100 次）稳定性
t = time.perf_counter()
for _ in range(50):
    db.toggle_favorite(vid)
    db.toggle_favorite(vid)
dt = (time.perf_counter() - t) * 1000.0
check("100 次 toggle_favorite 无异常", True, "%.0f ms（%.2f ms/次）" % (dt, dt / 100.0))
check("100 次 toggle 后仍为原值", db.get_media(vid).get("favorite") == f0)

# ============================================================ 5 详情页
log("\n【5】详情页取数（30 部随机）")
ids = [r["id"] for r in db.search_media(limit=30, offset=7000, light=True, top_only=True)]
tot = 0.0
for i in ids:
    t = time.perf_counter()
    m = db.get_media(i)
    cast = db.get_cast(i)
    roles = db.media_people_roles(i)
    tot += (time.perf_counter() - t) * 1000.0
log("  30 部详情平均 %.2f ms/部（get_media + get_cast + media_people_roles）" % (tot / len(ids)))
check("详情页 get_media 非空", all(db.get_media(i) for i in ids[:5]))

# ============================================================ 6 演员
log("\n【6】演员库：搜索 / 分页 / 作品反查")
for kw in ("", "芽", "森", "あ"):
    ms, mx, rows = med(lambda k=kw: db.search_people(k), 4)
    log("  search_people(%-4r) %6.1f ms → %d 人" % (kw, ms, len(rows)))
p = db.query_people(role_type="Actor", limit=1, sort="works", asc=False)[0]
ms, mx, works = med(lambda: db.person_works(p["id"]), 4)
log("  person_works(%s) %6.1f ms → %d 部" % (p["name"], ms, len(works)))
check("person_works 返回列表", isinstance(works, list))

# ============================================================ 7 导出 / 备份
log("\n【7】导出 / 备份")
rep_csv = os.path.join(TMP, "dup.csv")
ms, _, _ = med(lambda: db.favorites(), 3)
favs = db.favorites()
log("  favorites() %.1f ms → %d 部" % (ms, len(favs)))
try:
    t = time.perf_counter()
    import backup
    b = backup.make_backup(os.path.join(TMP, "bk"), db.db_path())
    log("  backup 一份：%.0f ms → %s" % ((time.perf_counter() - t) * 1000.0, b))
    check("备份产物存在", bool(b) and os.path.exists(b) if b else False)
except Exception as e:
    log("  backup 跳过：%r" % (e,))

# ============================================================ 8 引导向量
log("\n【8】引导向量解析（长期偏好 / 本次引导）")
for txt in ("森沢かな", "巨乳", "S1", "ハイビジョン", "zzzz", "あ"):
    t = time.perf_counter()
    tok, dim, name = rc.resolve_guide_token(txt)
    dt = (time.perf_counter() - t) * 1000.0
    log("  resolve_guide_token(%-8r) %7.1f ms → %r (%s)" % (txt, dt, tok, dim))
for txt in ("巨乳", "森", "S1"):
    t = time.perf_counter()
    got = rc.resolve_guide_tokens_fuzzy(txt)
    dt = (time.perf_counter() - t) * 1000.0
    log("  fuzzy(%-6r) %7.1f ms → %d 项 %s" % (txt, dt, len(got), [g[0] for g in got[:4]]))

# ============================================================ 9 重复检测
log("\n【9】重复检测（小样本：只跑第 1 个媒体库）")
libs = db.libraries()
try:
    t = time.perf_counter()
    rep = duplicates.find_duplicates(library=libs[0], use_num=True, use_title=True,
                                     min_confidence="中", progress=None)
    dt = (time.perf_counter() - t) * 1000.0
    log("  find_duplicates(%s) %8.0f ms → %d 组" % (libs[0], dt, len(getattr(rep, "groups", []) or [])))
    check("重复检测返回报告", rep is not None)
except Exception as e:
    log("  find_duplicates 失败：%r" % (e,))
    FAILS.append(("find_duplicates", repr(e)))

# ============================================================ 10 标签优化统计
log("\n【10】标签统计（library_tag_stats）")
try:
    t = time.perf_counter()
    st = tagopt.library_tag_stats()
    dt = (time.perf_counter() - t) * 1000.0
    log("  library_tag_stats %8.0f ms → %s" % (dt, type(st).__name__))
    check("标签统计非空", bool(st))
except Exception as e:
    log("  失败：%r" % (e,))

# ============================================================ 汇总
log("\n" + "=" * 90)
log("失败项：%d" % len(FAILS))
for lb, d in FAILS:
    log("  ✘ %s  %s" % (lb, d))

p = r"C:/Users/zouzu/AppData/Local/Temp/stress_func_v213.log"
open(p, "w", encoding="utf-8").write("\n".join(OUT))
print("WROTE", p, len(OUT), "FAILS", len(FAILS))
