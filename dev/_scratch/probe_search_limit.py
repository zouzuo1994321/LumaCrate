# -*- coding: utf-8 -*-
"""诊断：顶栏搜索为什么只显示 27 条。
只读真实索引库，不改任何数据。
"""
import os
import sys
import json

ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

import database as db  # noqa: E402

KW = "パンスト"

print("== 库路径 ==")
print(db.db_path())

conn = db.get_conn()
cur = conn.cursor()

print("\n== 总量 ==")
cur.execute("SELECT COUNT(*), SUM(kind='movie'), SUM(kind='episode') FROM media")
print("media 总数 / movie / episode =", cur.fetchone())

print("\n== 各字段命中（独立） ==")
for col in ("title", "plot", "tags", "genres", "original_title", "director",
            "studio", "label", "series"):
    try:
        cur.execute(
            f"SELECT COUNT(*) FROM media WHERE IFNULL({col},'') LIKE ?",
            (f"%{KW}%",))
        print(f"  {col:15s} -> {cur.fetchone()[0]}")
    except Exception as e:
        print(f"  {col:15s} -> ERR {e}")

print("\n== _media_where 的实际 SQL ==")
try:
    w, p = db._media_where(KW, top_only=True)
    print("WHERE:", w)
    print("PARAMS:", p)
except Exception as e:
    print("ERR", e)

print("\n== count_media（真总数） ==")
try:
    print("count_media(top_only=True) =", db.count_media(KW, top_only=True))
    print("count_media()               =", db.count_media(KW))
except Exception as e:
    print("ERR", e)

print("\n== search_media 不传 limit（_do_search 的真实调用） ==")
items = db.search_media(KW, person=None, top_only=True)
print("len =", len(items))
if items:
    ids = [it.get("id") for it in items]
    print("首 5 条:", [(it.get("id"), it.get("title")) for it in items[:5]])
    print("末 5 条:", [(it.get("id"), it.get("title")) for it in items[-5:]])

print("\n== 传大 limit 试探 ==")
for lim in (500, 1000, 3000, 100000):
    r = db.search_media(KW, person=None, top_only=True, limit=lim)
    print(f"  limit={lim:7d} -> {len(r)}")

print("\n== 签名 ==")
import inspect
print(inspect.signature(db.search_media))
print(inspect.signature(db.count_media))

print("\n== search_media 源码里出现的 limit 用法 ==")
src = inspect.getsource(db.search_media)
for i, line in enumerate(src.splitlines(), 1):
    if "limit" in line or "LIMIT" in line:
        print(f"  {i:3d}| {line}")
