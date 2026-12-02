# -*- coding: utf-8 -*-
"""检测录屏里「页面回到之前看过的位置」—— 反馈 30-2 的硬判据。

做法：每帧取海报区缩略图（32×18 灰度，z-score 归一化），对每一帧 i 找
**更早**的帧 j ≤ i-6 里最相似的一帧。若某帧与很久以前的帧相似度极高
（>0.97），说明视图回到了旧位置 = 发生了回退跳。
"""
import numpy as np
import cv2

VID = r"C:/Users/zouzu/Desktop/屏幕录制 2026-11-30 214715.mp4"
OUT = r"C:/Users/zouzu/AppData/Local/Temp/vid_revisit.txt"
GW, GH = 32, 18
X0, X1, Y0, Y1 = 190, 1010, 60, 1060

cap = cv2.VideoCapture(VID)
fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
vecs = []
while True:
    ok, fr = cap.read()
    if not ok:
        break
    g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
    crop = cv2.resize(g[Y0:Y1, X0:X1], (GW, GH), interpolation=cv2.INTER_AREA).astype(np.float32)
    crop = crop.ravel()
    crop -= crop.mean()
    n = np.linalg.norm(crop)
    vecs.append(crop / (n + 1e-6))
cap.release()

M = np.stack(vecs)          # (N, D) 单位向量
S = M @ M.T                 # 余弦相似度
N = len(M)

L = ["frames=%d fps=%.2f  grid=%dx%d" % (N, fps, GW, GH)]
L.append("idx  t(s)   best_earlier  sim   best_any  sim")
for i in range(N):
    lo = S[i, :max(0, i - 5)]
    if lo.size:
        j = int(np.argmax(lo))
        L.append("%4d %6.2f       %4d  %.3f        -     -" % (i, i / fps, j, lo[j]))

L.append("")
L.append("== 疑似「回到旧位置」：与 6 帧以前某帧相似度 > 0.97 ==")
hits = []
for i in range(6, N):
    lo = S[i, :i - 5]
    j = int(np.argmax(lo))
    if lo[j] > 0.97:
        hits.append((i, j, float(lo[j])))
for i, j, s in hits:
    L.append("f%4d t=%6.2f  ≈ f%4d t=%6.2f  sim=%.4f  (间隔 %d 帧)" % (
        i, i / fps, j, j / fps, s, i - j))
L.append("命中数 = %d / %d" % (len(hits), N))

# 相邻帧相似度，找「突变」= 大幅位移
L.append("")
L.append("== 相邻帧相似度突变（< 0.55 视为大幅换页） ==")
prev = None
for i in range(1, N):
    s = float(S[i, i - 1])
    if s < 0.55:
        L.append("f%4d t=%6.2f  sim(prev)=%.3f" % (i, i / fps, s))
L.append("")
L.append("== 相邻帧相似度统计 ==")
adj = np.array([S[i, i - 1] for i in range(1, N)])
L.append("min=%.3f  p05=%.3f  median=%.3f  mean=%.3f" % (
    adj.min(), np.percentile(adj, 5), np.median(adj), adj.mean()))

with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(L) + "\n")
print("written", OUT)
