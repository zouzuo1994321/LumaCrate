# -*- coding: utf-8 -*-
"""修掉被 shell 反引号污染的那段记忆：截到污染片段之前，再追加干净片段。"""
import io

MEM = r"E:/【01】自研软件/【26-19】本地影视中心/.workbuddy/memory/2026-11-30.md"
SNIP = r"E:/【01】自研软件/【26-19】本地影视中心/dev/_scratch/mem_v212_snippet.md"

cur = io.open(MEM, encoding="utf-8").read()
MARK = "## v2.1.2 反馈 30-1/30-2"
i = cur.find(MARK)
print("marker at:", i, "len:", len(cur))
if i < 0:
    raise SystemExit("没找到标记，不动")

head = cur[:i].rstrip() + "\n"
print("head len:", len(head))
print("污染片段样例:", repr(cur[i:i + 200]))

snip = io.open(SNIP, encoding="utf-8").read()
out = head + snip
io.open(MEM, "w", encoding="utf-8").write(out)
chk = io.open(MEM, encoding="utf-8").read()
print("after:", len(chk))
bad = [ln for ln in chk.splitlines() if "（**当前屏上这一页**对应哪条导航）" in ln]
print("干净行命中:", len(bad))
print("tail:", chk.strip().splitlines()[-1][:70])
