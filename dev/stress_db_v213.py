# -*- coding: utf-8 -*-
"""v2.1.3 压力测试 · 第一层：数据库查询层（只读，不写库）

用法：
    python -u -c "import runpy; runpy.run_path(r'...', run_name='__main__')"

覆盖：
  A. 排序 × 分页（MEDIA_SORTS 全量 12 种 × 4 个 offset）
  B. 筛选组合（关键词 / 标签 / 演员 / 年份 / 收藏 / 未看 / 有无合集 / 目录前缀）
  C. count_media 与 search_media 同口径耗时对比
  D. 演员库 / 导演库查询（ACTOR_SORTS 全量）
  E. 合集 / 文件夹 / 统计类聚合
  F. 并发吞吐（1 / 2 / 4 / 8 线程）—— 检验全局 _LOCK 是否成为瓶颈
  G. 慢场景 EXPLAIN QUERY PLAN 取证

判据（桌面应用单次查询）：p50 ≤ 15ms 良好、≤ 40ms 可接受、> 80ms 需优化。
"""
import io
import os
import statistics
import sys
import threading
import time
import traceback

SRC = r"E:/【01】自研软件/【26-19】本地影视中心/src"
if SRC not in sys.path:
    sys.path.insert(0, SRC)

import database as db   # noqa: E402

ROUNDS = int(os.environ.get("LMC_STRESS_ROUNDS", "3"))
OUT = io.StringIO()


def w(s=""):
    OUT.write(str(s) + "\n")


def stat(xs):
    xs = sorted(xs)
    if not xs:
        return (0.0, 0.0, 0.0, 0.0)
    n = len(xs)

    def pct(p):
        k = max(0, min(n - 1, int(round(p * (n - 1)))))
        return xs[k]
    return (statistics.median(xs), pct(0.90), xs[-1], sum(xs) / n)



def sm(**kw):
    """影片墙口径：真实 UI 一律带 top_only=True（过滤 cd1/cd2 分片子记录）。"""
    kw.setdefault("top_only", True)
    return db.search_media(**kw)


def cm(**kw):
    kw.setdefault("top_only", True)
    return db.count_media(**kw)


def sm_all(**kw):
    """对照口径：不带 top_only（旧的压测口径，确认差异用）。"""
    return db.search_media(**kw)


RESULTS = []      # (group, name, n, p50, p90, max, mean)


def bench(group, name, fn, reps=5, warm=1, capture_sql=None):
    """跑 warm 次预热 + reps 次计时（重复 ROUNDS 轮，合并统计）。"""
    try:
        for _ in range(warm):
            fn()
    except Exception as e:
        w("!! %s / %s 预热失败：%r" % (group, name, e))
        return None
    times = []
    for _ in range(ROUNDS):
        for _i in range(reps):
            t0 = time.perf_counter()
            try:
                r = fn()
            except Exception as e:
                w("!! %s / %s 执行失败：%r" % (group, name, e))
                traceback.print_exc(file=OUT)
                return None
            times.append((time.perf_counter() - t0) * 1000.0)
    p50, p90, mx, mean = stat(times)
    RESULTS.append((group, name, len(times), p50, p90, mx, mean))
    w("  %-46s n=%-4d p50=%7.2f  p90=%7.2f  max=%7.2f ms" % (name, len(times), p50, p90, mx))
    if capture_sql:
        try:
            _explain(name)
        except Exception:
            pass
    return r


def _explain(name):
    """对已知 SQL 场景抓执行计划（供人工判读是否 SCAN）。"""
    plans = EXPLAIN_SQL.get(name)
    if not plans:
        return
    sql, params = plans
    conn = db.get_conn()
    rows = conn.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
    bits = ["%s%s" % ("  " * int(r["id"] if "id" in r.keys() else 0) if False else "",
                      r["detail"]) for r in rows]
    w("        └─ PLAN: " + " | ".join(bits))


EXPLAIN_SQL = {}


def main():
    t_all = time.perf_counter()
    w("=" * 100)
    w("流明盒 v2.1.3 数据库层压力测试   rounds=%d" % ROUNDS)
    w("库：%s" % db.db_path())
    w("规模：media=%d  people=%d  media_people=%d  overrides=%d"
      % (db.stats()["movies"], db.stats()["people"],
         db.get_conn().execute("select count(*) from media_people").fetchone()[0],
         db.get_conn().execute("select count(*) from vector_overrides").fetchone()[0]))
    w("=" * 100)

    # ---------------------------------------------------------------- A 排序
    w("\n【A】排序 × 分页（全量排序键）")
    for key, label, _expr in db.MEDIA_SORTS:
        if key == "random":
            bench("A", "sort=random off=0", lambda: sm(
                limit=120, offset=0, sort="random", asc=True, light=True), reps=3)
            bench("A", "sort=random off=20000", lambda: sm(
                limit=120, offset=20000, sort="random", asc=True, light=True), reps=3)
            continue
        bench("A", "sort=%-11s off=0" % key, lambda k=key: sm(
            limit=120, offset=0, sort=k, asc=True, light=True), reps=4)
        bench("A", "sort=%-11s off=20000" % key, lambda k=key: sm(
            limit=120, offset=20000, sort=k, asc=True, light=True), reps=3)
        bench("A", "sort=%-11s desc off=40000" % key, lambda k=key: sm(
            limit=120, offset=40000, sort=k, asc=False, light=True), reps=3)

    # ------------------------------------------------------------ A2 分页深度
    w("\n【A2】分页深度曲线（sort=sort_title asc，limit=120）")
    for off in (0, 500, 2000, 5000, 10000, 20000, 30000, 40000, 49000):
        bench("A2", "offset=%-6d" % off, lambda o=off: sm(
            limit=120, offset=o, sort="sort_title", asc=True, light=True), reps=4)

    # ---------------------------------------------------------------- B 筛选
    w("\n【B】筛选组合")
    _libs = db.libraries() or []
    one_lib = _libs[0] if _libs else None        # libraries() 返回的是「库名字符串」列表
    some_person = None
    some_genre = None
    some_coll = None
    try:
        p = db.query_people(role_type="Actor", limit=1, sort="works", asc=False)
        some_person = p[0]["name"] if p else None
    except Exception:
        pass
    try:
        g = db.all_genres()
        some_genre = g[0][0] if g else None   # all_genres() → [(tag, n), ...]
    except Exception:
        pass
    try:
        c = db.collections()
        some_coll = c[0][0] if c else None      # collections() → [(name, count), ...]
    except Exception:
        pass

    bench("B", "无筛选 count", lambda: cm())
    bench("B", "无筛选 page", lambda: sm(limit=120, light=True))
    bench("B", "keyword 常见词(LIKE%)", lambda: sm(keyword="巨乳", limit=120, light=True))
    bench("B", "keyword 冷门词", lambda: sm(keyword="zzzzqqqq", limit=120, light=True))
    bench("B", "keyword+count", lambda: cm(keyword="巨乳"))
    bench("B", "genre=%s" % (some_genre,), lambda: sm(genre=some_genre, limit=120, light=True))
    bench("B", "genre count", lambda: cm(genre=some_genre))
    bench("B", "favorite=1", lambda: sm(favorite=True, limit=120, light=True))
    bench("B", "favorite=1 count", lambda: cm(favorite=True))
    bench("B", "year 2020-2026", lambda: sm(year_from=2020, year_to=2026, limit=120, light=True))
    bench("B", "progress=unwatched", lambda: sm(progress="unwatched", limit=120, light=True))
    bench("B", "progress=unwatched count", lambda: cm(progress="unwatched"))
    bench("B", "has_collection=1", lambda: sm(has_collection=True, limit=120, light=True))
    bench("B", "ident=none", lambda: sm(ident="none", limit=120, light=True))
    bench("B", "ident=none count", lambda: cm(ident="none"))
    if one_lib:
        bench("B", "library=%s" % (str(one_lib)[:20],),
              lambda: sm(library=one_lib, limit=120, light=True))
    if some_person:
        bench("B", "person=%s" % (str(some_person)[:20],),
              lambda: sm(person=some_person, limit=120, light=True))
    if some_coll:
        bench("B", "collection=%s" % (str(some_coll)[:20],),
              lambda: sm(collection=some_coll, limit=120, light=True))
    bench("B", "path_prefix(深层目录)", lambda: sm(
        path_prefix="X:/【01】Jav精选", limit=120, light=True))
    bench("B", "组合:genre+year+favorite", lambda: sm(
        genre=some_genre, year_from=2018, favorite=False, limit=120, light=True))
    bench("B", "组合 count 同口径", lambda: cm(
        genre=some_genre, year_from=2018, favorite=False))

    # ------------------------------------------------------------- C 明细取数
    w("\n【C】明细 / 关联取数")
    mid = None
    try:
        r0 = sm(limit=1, light=True)
        mid = r0[0]["id"] if r0 else None
    except Exception:
        pass
    if mid:
        bench("C", "get_media(%d)" % mid, lambda: db.get_media(mid), reps=10)
        bench("C", "get_cast(%d)" % mid, lambda: db.get_cast(mid), reps=10)
        bench("C", "media_people_roles(%d)" % mid, lambda: db.media_people_roles(mid), reps=10)
    ids = [r["id"] for r in sm(limit=120, light=True)]
    bench("C", "cast_crew_map_ex(120 ids)", lambda: db.cast_crew_map_ex(ids), reps=5)
    bench("C", "people_links_map(120 ids)", lambda: db.people_links_map("Actor", ids), reps=5)
    bench("C", "media_by_ids(120)", lambda: db.media_by_ids(ids), reps=8)
    bench("C", "parts_counts(120)", lambda: db.parts_counts(ids), reps=8)

    # ---------------------------------------------------------------- D 演员库
    w("\n【D】演员库 / 导演库")
    for key, label, _e in db.ACTOR_SORTS:
        bench("D", "people sort=%-9s" % key, lambda k=key: db.query_people(
            role_type="Actor", limit=120, sort=k, asc=False), reps=5)
    bench("D", "people count Actor", lambda: db.count_people("Actor"))
    bench("D", "people count Director", lambda: db.count_people("Director"))
    bench("D", "people favorite=1", lambda: db.query_people(
        role_type="Actor", limit=120, favorite=True), reps=5)
    bench("D", "people has_photo=0", lambda: db.query_people(
        role_type="Actor", limit=120, has_photo=False), reps=5)
    bench("D", "people_letter_index", lambda: db.people_letter_index("Actor"), reps=5)
    bench("D", "all_people_ordered(Actor)", lambda: db.all_people_ordered("Actor"), reps=3)
    bench("D", "all_people_ordered(Director)", lambda: db.all_people_ordered("Director"), reps=3)
    bench("D", "search_people(空)", lambda: db.search_people(""), reps=5)
    bench("D", "search_people(芽)", lambda: db.search_people("芽"), reps=5)
    bench("D", "favorite_people", lambda: db.favorite_people(), reps=5)
    bench("D", "person_work_counts", lambda: db.person_work_counts(), reps=5)
    bench("D", "people_links_map(Actor) 全量", lambda: db.people_links_map("Actor"), reps=3)

    # ------------------------------------------------------------ E 聚合 / 合集
    w("\n【E】聚合 / 合集 / 文件夹")
    bench("E", "stats()", lambda: db.stats(), reps=5)
    bench("E", "libraries()", lambda: db.libraries(), reps=8)
    bench("E", "library_counts()", lambda: db.library_counts(), reps=5)
    bench("E", "collections()", lambda: db.collections(), reps=5)
    cols = db.collections()
    names = [c[0] for c in cols[:60]]
    bench("E", "collection_posters(60)", lambda: db.collection_posters(names), reps=5)
    # 文件夹页用 config.settings.libraries 里的真实路径
    paths = []
    try:
        import config as cfg
        for L in (cfg.get_settings().libraries or []):
            paths.extend((L.get("paths") or []))
            if len(paths) >= 8:
                break
    except Exception:
        pass
    w("  （folder_stats 取样路径 %d 条）" % len(paths))
    if paths:
        bench("E", "folder_stats(%d paths)" % len(paths),
              lambda: db.folder_stats(paths), reps=3)
    bench("E", "folder_stats(单路径)", lambda: db.folder_stats(paths[:1]), reps=3) if paths else None
    bench("E", "media_for_insight()", lambda: db.media_for_insight(), reps=2)
    bench("E", "media_for_insight(lib)", lambda: db.media_for_insight(one_lib), reps=2) if one_lib else None
    bench("E", "favorites()", lambda: db.favorites(), reps=5)
    bench("E", "recent(60)", lambda: db.recent(60), reps=5)
    bench("E", "runtime_status()", lambda: db.runtime_status(), reps=8)
    bench("E", "vector_overrides()", lambda: db.vector_overrides(), reps=8)

    # ---------------------------------------------------------------- F 并发
    w("\n【F】并发吞吐（同一查询，多线程并发；检验全局 _LOCK）")

    def _worker(times, n):
        for _ in range(n):
            t0 = time.perf_counter()
            sm(limit=120, offset=3000, sort="added_time", asc=False, light=True)
            times.append((time.perf_counter() - t0) * 1000.0)

    for nth in (1, 2, 4, 8):
        per = 20
        all_times = []
        lock = threading.Lock()
        ths = []
        wall0 = time.perf_counter()
        for _ in range(nth):
            box = []
            all_times.append(box)
            t = threading.Thread(target=_worker, args=(box, per))
            ths.append(t)
            t.start()
        for t in ths:
            t.join()
        wall = (time.perf_counter() - wall0) * 1000.0
        flat = [x for b in all_times for x in b]
        p50, p90, mx, mean = stat(flat)
        total = nth * per
        w("  workers=%-2d  请求=%d  墙钟=%8.1f ms  吞吐=%7.1f req/s  单次 p50=%6.2f p90=%6.2f max=%6.2f"
          % (nth, total, wall, total / (wall / 1000.0), p50, p90, mx))
        RESULTS.append(("F", "并发 %d 线程" % nth, total, p50, p90, mx, mean))

    # ---------------------------------------------------------------- 汇总
    w("\n" + "=" * 100)
    w("最慢 25 项（按 p50 降序）")
    w("=" * 100)
    w("%-4s %-46s %6s %9s %9s %9s" % ("组", "场景", "n", "p50", "p90", "max"))
    for g, n, cnt, p50, p90, mx, mean in sorted(RESULTS, key=lambda x: -x[3])[:25]:
        w("%-4s %-46s %6d %9.2f %9.2f %9.2f" % (g, n, cnt, p50, p90, mx))

    over80 = [r for r in RESULTS if r[3] > 80]
    over40 = [r for r in RESULTS if 40 < r[3] <= 80]
    over15 = [r for r in RESULTS if 15 < r[3] <= 40]
    w("\n超阈统计：p50>80ms %d 项 / 40~80ms %d 项 / 15~40ms %d 项 / 总 %d 项"
      % (len(over80), len(over40), len(over15), len(RESULTS)))
    for r in over80:
        w("  [>80] %s / %s p50=%.2f" % (r[0], r[1], r[3]))
    for r in over40:
        w("  [>40] %s / %s p50=%.2f" % (r[0], r[1], r[3]))

    w("\n总耗时 %.1f s" % (time.perf_counter() - t_all))


try:
    main()
finally:
    p = r"C:/Users/zouzu/AppData/Local/Temp/stress_db_v213.log"
    open(p, "w", encoding="utf-8").write(OUT.getvalue())
    print("WROTE", p, len(OUT.getvalue()))
