# -*- coding: utf-8 -*-
"""用相位相关（phaseCorrelate）逐帧测「内容垂直位移」，定位录屏里的回退。

上一版 `probe_scroll_video.py` 是去量某列像素找滚动条滑块 —— 滑块列估错就彻底失效
（结论是「无上跳」）。这里改成直接测内容本身：
  · crop 内容区（避开侧栏/顶栏/状态栏）；
  · 相邻帧 phaseCorrelate → (dx, dy)，dy > 0 = 画面内容整体下移 = 往回退。
"""
import cv2
import numpy as np

SRC = r"C:/Users/zouzu/Desktop/屏幕录制 2026-12-01 213236.mp4"
# 内容区（1922x1112）：左边避开侧栏 ~186px，右边避开滚动条 ~40px
X0, X1, Y0, Y1 = 200, 1870, 60, 1040

cap = cv2.VideoCapture(SRC)
n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
prev = None
rows = []
idx = 0
while True:
    ok, fr = cap.read()
    if not ok:
        break
    g = cv2.cvtColor(fr[Y0:Y1, X0:X1], cv2.COLOR_BGR2GRAY)
    g = g.astype(np.float32)
    if prev is not None:
        (dx, dy), resp = cv2.phaseCorrelate(prev, g)
        rows.append((idx, dx, dy, resp))
    prev = g
    idx += 1
cap.release()

print("帧数 %d，位移样本 %d" % (idx, len(rows)))

# 累计位移：向下滚 = 内容上移 = dy < 0，累计 -dy 即「已滚过多少像素」
cum = 0.0
series = []
for i, dx, dy, resp in rows:
    if resp > 0.05 and abs(dy) < 400:
        cum += -dy
    series.append((i, dy, resp, cum))

print("\n=== 明显反向位移（dy > +6px，即内容下移=回退）===")
bad = [s for s in series if s[1] > 6]
if not bad:
    print("  无")
for i, dy, resp, c in bad[:50]:
    print("  frame %3d  dy=%+7.2f  resp=%.3f  累计滚动=%.0f" % (i, dy, resp, c))

print("\n=== 逐帧摘要（每 15 帧一行；负=向下滚，正=回退）===")
line = []
for i, dy, resp, c in series:
    if i % 15 == 0:
        if line:
            print("  " + " ".join(line))
        line = []
    line.append("%d:%+.0f" % (i, dy))
if line:
    print("  " + " ".join(line))

print("\n总累计滚动 %.0f px" % cum)
