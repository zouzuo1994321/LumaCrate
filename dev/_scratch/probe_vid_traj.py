# -*- coding: utf-8 -*-
"""逐帧量「内容纵向位移」，还原录屏里的滚动轨迹（反馈 30-2）。

不依赖滚动条（该主题下滑块不可见）：直接对相邻两帧的**海报区**做归一化互相关，
取 ±SHIFT 内的最佳位移 → 累加得到绝对的滚动轨迹。
判定「来回跳」：轨迹出现负向 delta（与整体向下趋势相反）且幅度 > 阈值。
"""
import sys
import numpy as np
import cv2

VID = r"C:/Users/zouzu/Desktop/屏幕录制 2026-11-30 214715.mp4"
OUT = r"C:/Users/zouzu/AppData/Local/Temp/vid_traj.txt"
SHIFT = 200          # 最大可测单帧位移（±）
X0, X1 = 190, 1000   # 海报区横向取样带（避开侧栏与右侧留白）

cap = cv2.VideoCapture(VID)
fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
frames = []
while True:
    ok, fr = cap.read()
    if not ok:
        break
    g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    band = g[60:1050, X0:X1]
    # 纵向压成 1 列剖面（行均值），并做 z-score：亮度整体变化不影响相关性
    prof = band.mean(axis=1)
    prof = (prof - prof.mean()) / (prof.std() + 1e-6)
    frames.append(prof)
cap.release()

L = ["frames=%d fps=%.2f" % (len(frames), fps)]
L.append("idx  t(s)     dy     conf   cum")
cum = 0
dys = []
for i in range(1, len(frames)):
    a, b = frames[i - 1], frames[i]
    n = len(a)
    best, bestd = -1e9, 0
    scores = {}
    for d in range(-SHIFT, SHIFT + 1):
        if d >= 0:
            x = a[:n - d] if d else a
            y = b[d:]
        else:
            x = a[-d:]
            y = b[:n + d]
        if len(x) < 400:
            continue
        s = float(np.dot(x, y) / len(x))
        scores[d] = s
        if s > best:
            best, bestd = s, d
    # 次优（排除最佳附近 ±3）用于估置信度
    second = max([v for k, v in scores.items() if abs(k - bestd) > 3] or [-1e9])
    conf = best - second
    cum += bestd
    dys.append(bestd)
    L.append("%4d %6.2f %+6d  %5.2f %7d" % (i, i / fps, bestd, conf, cum))

L.append("")
L.append("== 反向位移（dy < 0） ==")
neg = [(i + 1, d) for i, d in enumerate(dys) if d < 0]
for i, d in neg:
    L.append("f%4d t=%6.2f  dy=%+d" % (i, i / fps, d))
L.append("反向帧数=%d / %d" % (len(neg), len(dys)))
L.append("dy 合计=%d  min=%d  max=%d" % (sum(dys), min(dys), max(dys)))
with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(L) + "\n")
print("written", OUT, len(L))
