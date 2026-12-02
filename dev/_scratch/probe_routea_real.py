# -*- coding: utf-8 -*-
"""v2.0.15（路线 A）真实库对拍 + 速度实测。

做法：
  ① 把真实索引**复制**一份到临时目录（绝不碰真实库）；
  ② 挑一个真实媒体库根，用新代码以 mode="overwrite" 重扫；
  ③ `upsert_media_state` 的 overwrite 只写**值真的变了**的列 —— 所以
     `state == "same"` 就等于「新管线产出的每一列都与旧代码写进库的值一致」；
  ④ 同时给所有磁盘调用记账，量出「每条片子到底还剩几次往返」。
"""
import builtins
import os
import shutil
import sqlite3
import sys
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
REAL_DB = os.path.join(ROOT, "index_data", "media_center.db")
TMP = os.path.join(os.environ["TEMP"], "lmc_routea_real")
LIB_ROOT = r"Y:\【01】Jav精选-14"

if not os.path.isdir(LIB_ROOT):
    for c in (r"Y:\【01】Jav精选-13", r"Y:\【01】Jav精选-12", r"Y:\【01】Jav精选-11"):
        if os.path.isdir(c):
            LIB_ROOT = c
            break
print("对拍根目录：%s" % LIB_ROOT)

os.makedirs(TMP, exist_ok=True)
DBX = os.path.join(TMP, "copy.db")
if not os.path.exists(DBX):
    shutil.copy2(REAL_DB, DBX)
    print("已复制索引 → %s (%.1f MB)" % (DBX, os.path.getsize(DBX) / 1048576))

# ---------- 先快照原值（新代码会覆盖） ----------
_con = sqlite3.connect("file:%s?mode=ro" % REAL_DB.replace("\\", "/"), uri=True)
_con.row_factory = sqlite3.Row
pre = os.path.abspath(LIB_ROOT).rstrip("\\/") + os.sep
OLD = {}
for r in _con.execute("SELECT * FROM media WHERE substr(file_path,1,?)=?", (len(pre), pre)):
    OLD[r["file_path"]] = dict(r)
OLD_PEOPLE = {}
for r in _con.execute("SELECT media_id, COUNT(*) c FROM media_people GROUP BY media_id"):
    OLD_PEOPLE[r["media_id"]] = r["c"]
_con.close()
print("快照 %d 条旧记录" % len(OLD))

# ---------- 记账 ----------
LEDGER = []
ON = [False]
_WANT = ("scanner.py", "media_meta.py", "nfo_parser.py")


def _wrap(mod, name, label):
    orig = getattr(mod, name)

    def inner(*a, **k):
        if not ON[0]:
            return orig(*a, **k)
        where = "?"
        f = sys._getframe(1)
        while f is not None:
            fn = os.path.basename(f.f_code.co_filename)
            if fn in _WANT:
                where = "%s:%s:%d" % (fn, f.f_code.co_name, f.f_lineno)
                break
            f = f.f_back
        LEDGER.append((label, where))
        return orig(*a, **k)

    setattr(mod, name, inner)


for _m, _n, _l in [(os, "stat", "stat"), (os, "listdir", "listdir"),
                   (os, "scandir", "scandir"), (os, "walk", "walk"),
                   (os.path, "getsize", "getsize"), (os.path, "getmtime", "getmtime"),
                   (os.path, "exists", "exists"), (os.path, "isdir", "isdir")]:
    _wrap(_m, _n, _l)
OPEN_N = [0]
_orig_open = builtins.open


def _open(*a, **k):
    if ON[0]:
        OPEN_N[0] += 1
    return _orig_open(*a, **k)


builtins.open = _open

import database as db          # noqa: E402
import scanner                 # noqa: E402

db.db_path = (lambda q: (lambda: q))(DBX)
db.init_db()

# ---------- 分母（替代 _count_path 的那一步） ----------
t = time.perf_counter()
indexed = db.media_paths_under(LIB_ROOT)
t_index = (time.perf_counter() - t) * 1000
print("db.media_paths_under()：%d 条 / %.0f ms（旧版 _count_path 是整盘 os.walk）"
      % (len(indexed), t_index))

# ---------- 扫描 ----------
items = []
LEDGER.clear()
OPEN_N[0] = 0
ON[0] = True
t0 = time.perf_counter()
try:
    counts = scanner.scan_library(LIB_ROOT, None, library_name="Javlibrary",
                                  mode="overwrite", on_item=items.append)
except Exception as e:
    import traceback
    traceback.print_exc()
    counts = {"error": str(e)}
elapsed = (time.perf_counter() - t0) / 60
ON[0] = False

print()
print("=" * 78)
print("扫描 %s" % LIB_ROOT)
print("  用时 %.2f 分钟，处理 %d 个条目，counts=%s" % (elapsed, len(items), counts))
print("  每条平均 %.0f ms" % (elapsed * 60000 / max(1, len(items))))

agg = {}
for label, where in LEDGER:
    agg.setdefault(label, [0, {}])
    agg[label][0] += 1
    agg[label][1][where] = agg[label][1].get(where, 0) + 1
print()
print("  磁盘调用账单：")
for label in ("scandir", "stat", "getsize", "getmtime", "exists", "isdir", "listdir", "walk"):
    if label in agg:
        n, det = agg[label]
        print("    %-9s %6d 次   %s" % (label, n, sorted(det.items(), key=lambda kv: -kv[1])[:3]))
    else:
        print("    %-9s      0 次" % label)
print("    nfo open  %6d 次" % OPEN_N[0])
_tot = sum(v[0] for v in agg.values())
print("    ---- 合计 %d 次 / %d 条 = %.1f 次每条"
      % (_tot, len(items), _tot / max(1, len(items))))

# ---------- 状态与逐列对拍 ----------
NEW = {}
_states = {}
for it in items:
    p = it.get("path")
    if p:
        _states[p] = it.get("state")
con = sqlite3.connect("file:%s?mode=ro" % DBX.replace("\\", "/"), uri=True)
con.row_factory = sqlite3.Row
for r in con.execute("SELECT * FROM media WHERE substr(file_path,1,?)=?", (len(pre), pre)):
    NEW[r["file_path"]] = dict(r)
NEW_PEOPLE = {}
for r in con.execute("SELECT media_id, COUNT(*) c FROM media_people GROUP BY media_id"):
    NEW_PEOPLE[r["media_id"]] = r["c"]
con.close()

from collections import Counter
cnt = Counter(_states.values())
print()
print("=" * 78)
print("新旧对拍：state 分布 %s" % dict(cnt))

CHANGED = [p for p, s in _states.items() if s and s != "same"]
print("  值有差异的条目：%d" % len(CHANGED))

# 逐列对比（用 state=changed 的那些，看具体哪一列不同；只打印前 20 条）
_SKIP = {"id", "sort_title", "favorite", "play_count", "last_played", "user_rating"}
showed = 0
for p in CHANGED:
    o, n = OLD.get(p), NEW.get(p)
    if not o or not n:
        print("    [行缺失] %s old=%s new=%s" % (os.path.basename(p), bool(o), bool(n)))
        showed += 1
        continue
    diff = {k: (o.get(k), n.get(k)) for k in n
            if k not in _SKIP and o.get(k) != n.get(k)}
    if diff:
        print("    %s" % os.path.basename(p))
        for k, (a, b) in diff.items():
            sa, sb = str(a), str(b)
            print("       %-12s 旧=%-40s 新=%-40s" % (k, sa[:40], sb[:40]))
        showed += 1
    if showed >= 20:
        print("    …（只列前 20 条）")
        break

# 演员关联数是否一致
bad_people = 0
for p, o in OLD.items():
    n = NEW.get(p)
    if n and OLD_PEOPLE.get(o["id"], 0) != NEW_PEOPLE.get(n["id"], 0):
        bad_people += 1
print("  演员关联数与旧库不一致的条目：%d" % bad_people)

print()
if not CHANGED and not bad_people:
    print("ROUTEA_REAL_SAME_OK")
else:
    print("ROUTEA_REAL_DIFF")
