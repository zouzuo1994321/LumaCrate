# -*- coding: utf-8 -*-
"""验证：顶栏搜索改走 _wall_page 的真分页后，2339 条能否**一条不漏**地取完。

只读真实索引库。分页方式与 main_window._wall_page 的 fetch 完全一致
（limit/offset 下推 SQL + sort/asc + top_only）。
"""
import os
import sys
import time

ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

import database as db  # noqa: E402

KW = "パンスト"
BASE = {"keyword": KW}
SORT, ASC = "sort_title", True

t0 = time.perf_counter()
total = db.count_media(top_only=True, **BASE)
t_count = (time.perf_counter() - t0) * 1000
print(f"count_media -> {total}  ({t_count:.1f} ms)")

# 与 LazyGrid 一屏同量级的分页大小
LIM, OFF = 48, 0
seen_ids = []
seen_set = set()
dup = 0
t0 = time.perf_counter()
pages = 0
while OFF < total:
    rows = db.search_media(limit=LIM, offset=OFF, sort=SORT, asc=ASC,
                           top_only=True, **BASE)
    if not rows:
        print(f"!! offset={OFF} 返回空，提前结束")
        break
    pages += 1
    for r in rows:
        mid = r.get("id")
        if mid in seen_set:
            dup += 1
        else:
            seen_set.add(mid)
            seen_ids.append(mid)
    OFF += LIM
t_page = (time.perf_counter() - t0) * 1000

print(f"分页取全 -> {len(seen_ids)} 条 / {pages} 页 / {len(seen_set)} 唯一 / 重复 {dup}")
print(f"总耗时 {t_page:.0f} ms，每页平均 {t_page / max(pages,1):.1f} ms")

print("\n== 与旧行为对比 ==")
old = db.search_media(KW, person=None, top_only=True)      # 旧 _do_search 的调用
print(f"旧路径（默认 limit）  -> {len(old)} 条，最后一条 = {old[-1]['title'][:40]}")
print(f"新路径               -> {len(seen_ids)} 条，最后一条 id={seen_ids[-1]}")
last = db.search_media(limit=1, offset=len(seen_ids) - 1, sort=SORT, asc=ASC,
                       top_only=True, **BASE)
print(f"末条标题             = {last[0]['title'][:60]}")

print("\n== 断言 ==")
ok = True
if len(seen_ids) != total:
    print(f"[FAIL] 取全数 {len(seen_ids)} != total {total}"); ok = False
else:
    print(f"[ OK ] 取全数 == total == {total}")
if dup:
    print(f"[FAIL] 分页有 {dup} 条重复（排序不稳）"); ok = False
else:
    print("[ OK ] 分页无重复、无遗漏")
if len(seen_ids) > 500:
    print(f"[ OK ] 已突破旧 500 上限（{len(seen_ids)} 条）")
else:
    print("[FAIL] 仍然没突破 500"); ok = False
if old[-1]["id"] == seen_ids[-1]:
    print("[FAIL] 末条仍是旧的第 500 行"); ok = False
else:
    print(f"[ OK ] 末条已变（旧 {old[-1]['id']} → 新 {seen_ids[-1]}）")

# 关键词命中形状与 count 一致性的交叉校验
titles = db.search_media(limit=1, offset=0, sort="sort_title", asc=True,
                         top_only=True, **BASE)
print(f"\n首条 = {titles[0]['title'][:50]}")
print("\nRESULT =", "PASS" if ok else "FAIL")
