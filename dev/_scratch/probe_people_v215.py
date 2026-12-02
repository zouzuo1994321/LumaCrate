# -*- coding: utf-8 -*-
"""演员库 / 导演库首屏 317ms 的拆解探针。"""
import sys
import time

SRC = r"E:/【01】自研软件/【26-19】本地影视中心/src"
sys.path.insert(0, SRC)

import database as db   # noqa: E402

db.init_db()


def t(label, fn, n=3):
    best = None
    out = None
    for _ in range(n):
        t0 = time.perf_counter()
        out = fn()
        d = (time.perf_counter() - t0) * 1000
        best = d if best is None else min(best, d)
    print("  %-40s %8.1f ms  -> %s" % (label, best, (len(out) if hasattr(out, '__len__') else out)))
    return out


print("演员库首屏拆解（最优 3 次）：")
t("count_people(Actor)", lambda: db.count_people("Actor"))
t("people_letter_index(Actor)", lambda: db.people_letter_index("Actor"))
t("query_people(Actor, works, 0..48)",
  lambda: db.query_people("Actor", limit=48, offset=0))
t("query_people(Actor, name asc, 0..48)",
  lambda: db.query_people("Actor", limit=48, offset=0, sort="name", asc=True))
print("导演库：")
t("count_people(Director)", lambda: db.count_people("Director"))
t("people_letter_index(Director)", lambda: db.people_letter_index("Director"))
t("query_people(Director, works, 0..48)",
  lambda: db.query_people("Director", limit=48, offset=0))

t("query_people(Actor, offset=2400)", lambda: db.query_people("Actor", limit=48, offset=2400))

conn = db.get_conn()
print("\n--- EXPLAIN ---")
for label, sql, params in [
    ("works desc 首页",
     "SELECT * FROM (SELECT p.*, COALESCE(p.works,0) AS works, p.last_year AS last_year "
     "FROM people p WHERE p.role_type=?) p ORDER BY IFNULL(pinned,0) DESC, works DESC, id ASC "
     "LIMIT 48 OFFSET 0", ("Actor",)),
    ("字母索引",
     "SELECT COUNT(*) FROM people p WHERE p.role_type=?", ("Actor",)),
]:
    print(label)
    for r in conn.execute("EXPLAIN QUERY PLAN " + sql, params):
        print("   ", r[-1])
print("\npeople 总数：", conn.execute("SELECT COUNT(*) FROM people").fetchone()[0])
print("索引：", [r[0] for r in conn.execute(
    "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='people'").fetchall()])
print("people 列：", [r[1] for r in conn.execute("PRAGMA table_info(people)").fetchall()])
