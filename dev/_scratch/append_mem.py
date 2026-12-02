# -*- coding: utf-8 -*-
"""把记忆片段追加到今天的日志（append-only；先查重，避免重复运行写两遍）。"""
import io
import os

MEM = r"E:/【01】自研软件/【26-19】本地影视中心/.workbuddy/memory/2026-11-30.md"
SNIP = r"E:/【01】自研软件/【26-19】本地影视中心/dev/_scratch/mem_v212_snippet.md"

snip = io.open(SNIP, encoding="utf-8").read()
cur = io.open(MEM, encoding="utf-8").read()
print("before:", len(cur))
if "v2.1.2 反馈 30-1/30-2" in cur:
    print("already appended, skip")
else:
    io.open(MEM, "a", encoding="utf-8").write(snip)
    cur = io.open(MEM, encoding="utf-8").read()
    print("after:", len(cur))
print("tail check:", cur.strip().splitlines()[-1][:60])
