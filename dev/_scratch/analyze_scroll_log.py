# -*- coding: utf-8 -*-
"""分析 app.log 里最近一次真机滚动的 SCROLL 轨迹（按字节 seek，避免字符/字节错位）。"""
import re
import sys

LOG = r"E:/【01】自研软件/【26-19】本地影视中心/index_data/logs/app.log"

raw = open(LOG, "rb").read()
txt = raw.decode("utf-8", "replace")
# 取「最后一次启动」之后的全部内容
i = txt.rfind("启动 流明盒")
seg = txt[i:] if i >= 0 else txt

rows = []
pat = re.compile(r"(\d\d:\d\d:\d\d) \[INFO\] SCROLL on v=(-?\d+) max=(\d+) body=(\d+) "
                 r"win=\(([-\d]+), ([-\d]+)\) rl=(-?\d+) rv=(\S+) t=([\d.]+)")
for line in seg.splitlines():
    m = pat.search(line)
    if m:
        rows.append({
            "hms": m.group(1),
            "v": int(m.group(2)), "max": int(m.group(3)), "body": int(m.group(4)),
            "win": (int(m.group(5)), int(m.group(6))),
            "rl": int(m.group(7)),
            "rv": m.group(8),
            "t": float(m.group(9)),
        })

print("本次会话 SCROLL on 样本：%d" % len(rows))
if not rows:
    sys.exit(0)
print("value %d .. %d ；max 取值集合 %s"
      % (min(r["v"] for r in rows), max(r["v"] for r in rows),
         sorted({r["max"] for r in rows})))
print("rl 非 0 的样本：%d（>0 说明恢复窗口正在跑）"
      % sum(1 for r in rows if r["rl"] > 0))

# 相邻样本 delta
for i in range(1, len(rows)):
    rows[i]["d"] = rows[i]["v"] - rows[i - 1]["v"]
    rows[i]["dt"] = (rows[i]["t"] - rows[i - 1]["t"]) * 1000.0
rows[0]["d"], rows[0]["dt"] = 0, 0.0

print("\n=== 全部 value 变化序列 ===")
cur = rows[0]["hms"]
buf = []
for r in rows:
    if r["hms"] != cur:
        if buf:
            print("  %s  %s" % (cur, " ".join(buf)))
        cur, buf = r["hms"], []
    buf.append("%d%s" % (r["v"], "" if r["d"] == 0 else ("(+%d)" % r["d"] if r["d"] > 0 else "(%d)" % r["d"])))
if buf:
    print("  %s  %s" % (cur, " ".join(buf)))

print("\n=== 回退段（连续负向，Δ≤-5）===")
i = 1
segs = []
while i < len(rows):
    if rows[i]["d"] <= -5:
        j = i
        tot = 0
        while j < len(rows) and rows[j]["d"] <= -5:
            tot += rows[j]["d"]
            j += 1
        segs.append((i, j - 1, tot))
        i = j
    else:
        i += 1
for a, b, tot in segs:
    print("  %s  %6d -> %6d  共 %d 步 累计 %d  Δt=%.0fms  win %s->%s"
          % (rows[a]["hms"], rows[a - 1]["v"], rows[b]["v"], b - a + 1, tot,
             sum(rows[k]["dt"] for k in range(a, b + 1)),
             rows[a - 1]["win"], rows[b]["win"]))
if not segs:
    print("  无")

# 反向滚（用户往上滚）应当成段出现；单步/短促的孤立回退才是 BUG
print("\n=== 孤立回退（步数 <= 2 且随后立刻继续向下）可能是 BUG ===")
for a, b, tot in segs:
    steps = b - a + 1
    after = rows[b + 1]["d"] if b + 1 < len(rows) else 0
    if steps <= 2 and after > 0:
        print("  ★ %s  %d -> %d (Δ=%d) 下一步 Δ=%+d  Δt前=%.0fms"
              % (rows[a]["hms"], rows[a - 1]["v"], rows[b]["v"], tot, after, rows[a]["dt"]))
