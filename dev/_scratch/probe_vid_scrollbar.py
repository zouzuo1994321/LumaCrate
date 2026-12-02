# -*- coding: utf-8 -*-
"""从录屏逐帧量「滚动条滑块」的纵向位置，判断滚动位置到底有没有回退。

做法：取画面最右侧一条竖带，滑块比槽亮得多 → 阈值切出来后取最大连续段的
y 范围与中心。322 帧全扫，输出中心位置的序列，再用「相邻帧 Δ」找反向跳变。
"""
import sys, os
import numpy as np

VID = r"C:/Users/zouzu/Desktop/屏幕录制 2026-11-30 214715.mp4"
OUT = r"C:/Users/zouzu/AppData/Local/Temp/vid_thumb2.txt"

import cv2

cap = cv2.VideoCapture(VID)
if not cap.isOpened():
    print("open fail", VID)
    sys.exit(1)
W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
N = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
FPS = cap.get(cv2.CAP_PROP_FPS)
lines = ["video %dx%d frames=%d fps=%.2f" % (W, H, N, FPS)]

# 先看一帧，找右侧哪一条 x 带最有「亮暗对比」（= 滚动条所在列）
cap.set(cv2.CAP_PROP_POS_FRAMES, N // 2)
ok, fr = cap.read()
if not ok:
    print("read fail")
    sys.exit(1)
g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
# 只看右侧 60px
strip = g[:, W - 60:]
col_std = strip.std(axis=0)
best = int(np.argmax(col_std))
x0 = W - 60 + best
lines.append("right strip col_std argmax -> x=%d (std=%.1f)" % (x0, col_std[best]))
for k in range(0, 60, 4):
    lines.append("  x=%d std=%.1f mean=%.1f" % (W - 60 + k, col_std[k], strip[:, k].mean()))

# 用这条 x 左右各 3px 的平均亮度作为信号
def thumb_span(gray):
    band = gray[:, max(0, x0 - 4):x0 + 5].mean(axis=1)   # (H,)
    # 自适应阈值：取带内 60 分位与 95 分位之间
    lo = np.percentile(band, 55)
    hi = np.percentile(band, 97)
    thr = lo + 0.45 * max(1.0, hi - lo)
    mask = band >= thr
    # 找最长连续段
    idx = np.flatnonzero(mask)
    if idx.size == 0:
        return None
    splits = np.flatnonzero(np.diff(idx) > 3)
    segs = np.split(idx, splits + 1)
    seg = max(segs, key=len)
    if len(seg) < 12:
        return None
    return int(seg[0]), int(seg[-1]), float(band[seg].mean())

cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
prev = None
rec = []
i = 0
while True:
    ok, fr = cap.read()
    if not ok:
        break
    gray = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
    sp = thumb_span(gray)
    t = i / (FPS or 30.0)
    if sp is None:
        rec.append((i, t, None))
    else:
        a, b, m = sp
        rec.append((i, t, (a, b, (a + b) / 2.0, b - a, m)))
    i += 1
cap.release()

lines.append("frames read = %d" % i)
lines.append("idx   t(s)   top   bot   mid   len")
for idx, t, sp in rec:
    if sp is None:
        lines.append("%4d %6.2f   ---" % (idx, t))
    else:
        lines.append("%4d %6.2f %5d %5d %7.1f %5d" % (idx, t, sp[0], sp[1], sp[2], sp[3]))

# 反向跳变检测：只看 mid 明显变化的地方
lines.append("")
lines.append("== 位置变化（|Δmid| > 3）==")
last = None
for idx, t, sp in rec:
    if sp is None:
        continue
    mid = sp[2]
    if last is not None:
        d = mid - last[1]
        if abs(d) > 3:
            lines.append("f%4d t=%6.2f  %7.1f -> %7.1f   Δ=%+7.1f  len=%d"
                         % (idx, t, last[1], mid, d, sp[3]))
    last = (idx, mid)

with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
print("written", OUT, len(lines), "lines")
