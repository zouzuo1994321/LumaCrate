# -*- coding: utf-8 -*-
"""逐帧量出滚动条滑块位置，定位「向下滚动会回退」发生在哪一帧。"""
import json
import os
import sys

import cv2
import numpy as np

VID = r"C:/Users/zouzu/Desktop/屏幕录制 2026-12-01 213236.mp4"
OUT = r"C:/Users/zouzu/AppData/Local/Temp/vid"
os.makedirs(OUT, exist_ok=True)

cap = cv2.VideoCapture(VID)
fps = cap.get(cv2.CAP_PROP_FPS)
n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
print("fps=%.1f frames=%d dur=%.1fs size=%dx%d" % (fps, n, n / fps, w, h))

# 1) 先找滚动条所在列：取若干帧，找最右侧「纵向连续亮像素」最多的列
samples = [int(i * (n - 1) / 20) for i in range(20)]
cols = None
for i in samples[:6]:
    cap.set(cv2.CAP_PROP_POS_FRAMES, i)
    ok, fr = cap.read()
    if not ok:
        continue
    g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    strip = g[:, int(w * 0.96):]
    col = strip.mean(axis=0)
    if cols is None:
        cols = col
    else:
        cols = cols + col
if cols is None:
    sys.exit("read failed")
# 滑块比轨道亮 → 均值最高的列就是滑块中心（轨道整列也亮，但滑块更亮更集中）
best = int(np.argmax(cols)) + int(w * 0.96)
print("最可能的滚动条列 x=%d（均值 %.1f）" % (best, cols.max()))

# 2) 逐帧量滑块 top/bottom
cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
tops, bots, grays = [], [], []
rows = []
while True:
    ok, fr = cap.read()
    if not ok:
        break
    g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
    colv = g[:, best].astype(np.float32)
    # 背景处处不同，用相对阈值：本列 90 分位以上算滑块
    thr = max(40.0, float(np.percentile(colv, 97)) * 0.75)
    on = colv > thr
    idx = np.where(on)[0]
    if len(idx) == 0:
        tops.append(-1)
        bots.append(-1)
    else:
        tops.append(int(idx.min()))
        bots.append(int(idx.max()))
    rows.append(float(colv.mean()))

print("帧数 %d" % len(tops))

# 3) 找「回退」：top 明显变小
events = []
for i in range(1, len(tops)):
    a, b = tops[i - 1], tops[i]
    if a < 0 or b < 0:
        continue
    d = b - a
    if d < -8:                      # 滑块往上跳 = 内容往回退
        events.append((i, round(i / fps, 2), a, b, d))
print("\n=== 滑块上跳（内容回退）事件 ===")
for e in events:
    print("  帧%4d  %.2fs  top %d -> %d  (Δ=%d)" % e)
if not events:
    print("  无（滑块一次也没有上跳）")

# 4) 大跳变（无论方向）
print("\n=== 单帧位移 > 120px 的帧 ===")
for i in range(1, len(tops)):
    a, b = tops[i - 1], tops[i]
    if a < 0 or b < 0:
        continue
    if abs(b - a) > 120:
        print("  帧%4d  %.2fs  top %d -> %d  (Δ=%d)" % (i, i / fps, a, b, b - a))

# 5) 把回退前后各 6 帧原图裁出来看
for k, (i, t, a, b, d) in enumerate(events[:6]):
    for j, fi in enumerate(range(max(0, i - 4), min(len(tops), i + 5))):
        cap.set(cv2.CAP_PROP_POS_FRAMES, fi)
        ok, fr = cap.read()
        if not ok:
            continue
        crop = fr[0:h, int(w * 0.55):w]          # 右半（含滚动条）
        cv2.imwrite(os.path.join(OUT, "ev%d_f%03d.jpg" % (k, fi)), crop,
                    [cv2.IMWRITE_JPEG_QUALITY, 88])
cap.release()

json.dump({"tops": tops, "fps": fps, "col": best},
          open(os.path.join(OUT, "scroll.json"), "w"))
print("\n已写出 ev*_f*.jpg")
