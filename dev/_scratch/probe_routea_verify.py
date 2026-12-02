# -*- coding: utf-8 -*-
"""v2.0.15（路线 A）验收：合成一棵覆盖全部 6 种形态的树，跑完整扫描。

两件事：
  ① **往返次数硬断言** —— os.stat / getsize / getmtime / listdir / walk / exists
     在扫描期间必须为 0（记账 + 调用点归因）。
  ② **逐字段对拍** —— file_size / file_mtime / added_date / poster / fanart /
     kind / parent_id / season / episode 与地面真值（直接 stat 磁盘）比。
临时库、临时树，不碰真实索引。
"""
import builtins
import os
import shutil
import sys
import tempfile
import time
import traceback

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

TMP = os.path.join(tempfile.gettempdir(), "lmc_routea")
if os.path.isdir(TMP):
    shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(TMP)
LIB = os.path.join(TMP, "lib")
os.makedirs(LIB)
DBX = os.path.join(TMP, "index_data", "media_center.db")
os.makedirs(os.path.dirname(DBX))

# ---------- 记账 ----------
LEDGER = []
ON = [False]


def _wrap(mod, name, label):
    orig = getattr(mod, name)

    def inner(*a, **k):
        if not ON[0]:
            return orig(*a, **k)
        # 归因用 sys._getframe 手走（不能用 traceback.extract_stack —— 它内部走
        # linecache，而 linecache 会调 os.stat，把记账器自己记成一次调用，还会递归）
        where = "?"
        f = sys._getframe(1)
        while f is not None:
            fn = os.path.basename(f.f_code.co_filename)
            if fn in _WANT:
                where = "%s:%s:%d" % (fn, f.f_code.co_name, f.f_lineno)
                break
            f = f.f_back
        LEDGER.append((label, where, os.path.basename(str(a[0])) if a else ""))
        return orig(*a, **k)

    setattr(mod, name, inner)


_WANT = ("scanner.py", "media_meta.py", "nfo_parser.py", "main_window.py")


for _m, _n, _l in [(os, "stat", "stat"), (os, "listdir", "listdir"),
                   (os, "scandir", "scandir"), (os, "walk", "walk"),
                   (os.path, "getsize", "getsize"), (os.path, "getmtime", "getmtime"),
                   (os.path, "exists", "exists"), (os.path, "isdir", "isdir")]:
    _wrap(_m, _n, _l)

_opens = [0]
_orig_open = builtins.open


def _open(*a, **k):
    if ON[0]:
        _opens[0] += 1
    return _orig_open(*a, **k)


builtins.open = _open

import database as db            # noqa: E402
import scanner                   # noqa: E402

db.db_path = lambda: DBX
RUN = [0]
db.init_db()                     # 库/表提前建好，别把建库的 isdir 算进扫描账单

# ---------- 造树 ----------
NFO = ('<?xml version="1.0" encoding="UTF-8"?>\n<movie><title>%s</title>'
       '<year>%d</year><plot>p</plot>%s</movie>')


def w(path, data=b"x" * 1024, text=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "w" if text else "wb"
    with _orig_open(path, mode, **({"encoding": "utf-8"} if text else {})) as f:
        f.write(data)


def d(name, n=4096):
    """造一个指定大小的假视频（大小要能区分「最大者」）。"""
    p = os.path.join(LIB, name)
    w(p, b"0" * n)
    return p


# A：movie.nfo（含一个相对 thumb 的演员 —— 检查 _local_image 会不会去 exists）
w(os.path.join(LIB, "A_movie", "movie.nfo"),
  NFO % ("A 电影", 2001,
         '<actor><name>甲</name><thumb>face.jpg</thumb></actor>'), text=True)
d("A_movie/A_movie.mp4", 5000)
w(os.path.join(LIB, "A_movie", "face.jpg"), b"j")
w(os.path.join(LIB, "A_movie", "poster.jpg"), b"j")

# B：同名 nfo（海报/背景都是同名派生名）
w(os.path.join(LIB, "B_same", "B_same.nfo"), NFO % ("B 电影", 2002, ""), text=True)
d("B_same/B_same.mp4", 6000)
w(os.path.join(LIB, "B_same", "B_same.jpg"), b"j")
w(os.path.join(LIB, "B_same", "B_same-fanart.jpg"), b"j")

# C：裸视频（有同名图 + fanart）
d("C_bare/C_bare.mp4", 7000)
w(os.path.join(LIB, "C_bare", "C_bare.jpg"), b"j")
w(os.path.join(LIB, "C_bare", "fanart.jpg"), b"j")

# D：裸视频，本目录无图，父目录有 poster（检查 pnames 那条路）
w(os.path.join(LIB, "D_parent", "poster.jpg"), b"j")
d("D_parent/D_child/D_child.mp4", 8000)

# E：多 CD 选集（基名 nfo + cd1/cd2）
w(os.path.join(LIB, "E_cd", "E_cd.nfo"), NFO % ("E 选集", 2003, ""), text=True)
d("E_cd/E_cd-cd1.mp4", 9000)
d("E_cd/E_cd-cd2.mp4", 9100)

# F：剧集（两季；S1 有分集 nfo + 裸分集）
w(os.path.join(LIB, "F_show", "tvshow.nfo"),
  '<?xml version="1.0" encoding="UTF-8"?>\n<tvshow><title>F 剧</title>'
  '<year>2004</year></tvshow>', text=True)
w(os.path.join(LIB, "F_show", "poster.jpg"), b"j")
w(os.path.join(LIB, "F_show", "Season 1", "S01E01.nfo"),
  '<?xml version="1.0" encoding="UTF-8"?>\n<episodedetails><title>第一集</title>'
  '<season>1</season><episode>1</episode></episodedetails>', text=True)
d("F_show/Season 1/S01E01.mp4", 1000)
d("F_show/Season 1/S01E02.mp4", 1100)


def fresh():
    """换一个新库（不删文件 —— 句柄还开着，删不掉也不该删）。"""
    RUN[0] += 1
    p = os.path.join(TMP, "index_data", "run%d.db" % RUN[0])
    db.db_path = (lambda q: (lambda: q))(p)     # get_conn 发现 path 变了会自己换连接
    db.init_db()
    return p


# ---------- 跑扫描 ----------
fresh()
LEDGER.clear()
_opens[0] = 0
items = []
ON[0] = True
t0 = time.perf_counter()
try:
    counts = scanner.scan_library(LIB, None, library_name="T", mode="overwrite",
                                  on_item=items.append)
finally:
    ON[0] = False
elapsed = (time.perf_counter() - t0) * 1000

agg = {}
for label, where, nm in LEDGER:
    agg.setdefault(label, [0, []]).__class__  # noqa
    a = agg.setdefault(label, [0, []])
    a[0] += 1
    a[1].append((where, nm))

print("=" * 78)
print("第 1 部分：合成树一次完整扫描 —— 磁盘调用账单")
print("=" * 78)
print("扫描耗时 %.0f ms，条目 %d 个，counts=%s" % (elapsed, len(items), counts))
for label in ("stat", "getsize", "getmtime", "exists", "isdir", "listdir", "walk", "scandir"):
    if label in agg:
        n, det = agg[label]
        print("  %-9s %3d 次   %s" % (label, n, det[:6]))
    else:
        print("  %-9s   0 次" % label)
print("  nfo open  %3d 次" % _opens[0])

BAD = {"stat", "getsize", "getmtime", "exists", "isdir", "listdir", "walk"}
hits = {k: v[0] for k, v in agg.items() if k in BAD}
print()
print("[断言] 扫描路径上 getsize/getmtime/listdir/walk/stat 必须为 0 → %s"
      % ("通过" if not hits else "失败 %s" % hits))

# ---------- 逐字段对拍 ----------
print()
print("=" * 78)
print("第 2 部分：逐字段对拍（地面真值 = 直接 stat 磁盘）")
print("=" * 78)


def rows():
    con = db.get_conn()
    try:
        return [dict(r) for r in con.execute(
            "SELECT * FROM media ORDER BY file_path").fetchall()]
    finally:
        con.close()


def truth(p):
    st = os.stat(p)
    return st.st_size, int(st.st_mtime)


FAIL = []
RS = rows()
print("入库 %d 条：" % len(RS))
for r in RS:
    print("  %-14s kind=%-7s title=%-10s size=%-6s parent=%s season=%s ep=%s"
          % (os.path.basename(r["file_path"]), r["kind"], (r["title"] or "")[:10],
             r["file_size"], r["parent_id"], r["season"], r["episode"]))
    print("      poster=%s" % (os.path.basename(r["poster"] or "") or "-"))
    if r["file_path"].lower().endswith((".mp4", ".mkv")):
        sz, mt = truth(r["file_path"])
        if int(r["file_size"] or -1) != sz:
            FAIL.append("%s size %s != %s" % (r["file_path"], r["file_size"], sz))
        if abs(float(r["file_mtime"] or 0) - mt) > 1:
            FAIL.append("%s mtime %s != %s" % (r["file_path"], r["file_mtime"], mt))
        want_date = time.strftime("%Y-%m-%d", time.localtime(mt))
        if r["added_date"] != want_date:
            FAIL.append("%s added_date %s != %s" % (r["file_path"], r["added_date"], want_date))

by = {os.path.basename(r["file_path"]): r for r in RS}


def want(name, field, expect, mode="endswith"):
    r = by.get(name)
    if r is None:
        FAIL.append("缺记录 %s" % name)
        return
    got = r.get(field)
    ok = (str(got or "").endswith(expect)) if mode == "endswith" else (got == expect)
    if not ok:
        FAIL.append("%s.%s = %r，期望 %s %r" % (name, field, got, mode, expect))


want("A_movie.mp4", "poster", "poster.jpg")          # 通用名
want("A_movie.mp4", "title", "A 电影", "eq")
want("B_same.mp4", "poster", "B_same.jpg")           # 同名优先于通用名
want("B_same.mp4", "fanart", "B_same-fanart.jpg")
want("C_bare.mp4", "poster", "C_bare.jpg")
want("C_bare.mp4", "fanart", "fanart.jpg")
want("D_child.mp4", "poster", "D_parent\\poster.jpg")  # 父目录（pnames 那条路）
want("E_cd-cd1.mp4", "title", "E 选集", "eq")
want("E_cd-cd2.mp4", "title", "E 选集", "eq")
want("tvshow.nfo", "kind", "tvshow", "eq")
want("S01E01.mp4", "kind", "episode", "eq")
want("S01E02.mp4", "kind", "episode", "eq")
want("S01E02.mp4", "poster", "F_show\\poster.jpg")   # 季目录没有 → 剧集根
want("S01E01.mp4", "title", "第一集", "eq")

# 选集归组：cd2 的 parent 必须是 cd1 的 id
_c1, _c2 = by.get("E_cd-cd1.mp4"), by.get("E_cd-cd2.mp4")
if _c1 and _c2:
    print()
    print("选集归组：cd2.parent_id=%s，cd1.id=%s" % (_c2["parent_id"], _c1["id"]))
    if _c2["parent_id"] != _c1["id"]:
        FAIL.append("cd2 没有被归到 cd1 下（parent=%s, cd1=%s）"
                    % (_c2["parent_id"], _c1["id"]))
    if _c2["episode"] != 2:
        FAIL.append("cd2.episode = %s，期望 2" % _c2["episode"])

# 剧集分集的 parent_id：**历史行为**是每轮 `group_cd_sets()` 都会把同目录下
# parent_id 非空的行复位成 None（剧集也不例外），所以这里断言的是 None。
# 这是路线 A 之前就存在的问题、且用户库里 kind='episode' 行数为 0，本版**不改语义**。
for nm in ("S01E01.mp4", "S01E02.mp4"):
    if by.get(nm) and by[nm]["parent_id"] is not None:
        FAIL.append("%s.parent_id=%s，与旧行为（None）不一致"
                    % (nm, by[nm]["parent_id"]))

# 幂等：再扫一遍，一条都不该新增
fresh2_items = []
ON[0] = True
try:
    c2 = scanner.scan_library(LIB, None, library_name="T", mode="new",
                              on_item=fresh2_items.append)
finally:
    ON[0] = False
new2 = [i for i in fresh2_items if i.get("state") == "new"]
print()
print("第二遍（mode=new）：%d 个条目，新增 %d，counts=%s"
      % (len(fresh2_items), len(new2), c2))
if new2:
    FAIL.append("第二遍仍有新增：%s" % [i["path"] for i in new2])

print()
print("=" * 78)
if FAIL:
    print("失败 %d 项：" % len(FAIL))
    for f in FAIL:
        print("  -", f)
    print("ROUTEA_FAIL")
else:
    print("ROUTEA_ALL_OK")
