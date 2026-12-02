# -*- coding: utf-8 -*-
"""录屏取证：估算「内容纵向位移」随时间的轨迹，判断滚动是否真的来回跳。

方法（比上一版靠谱的地方）：
- 上一版用整帧 64×36 缩略图算相似度，只能看出「画面变了」，看不出**方向**。
- 这一版对**相邻两帧**做局部模板匹配：取上一帧中间一条横带（避开顶部栏/底部状态栏），
  在下一帧里上下滑动找最佳对齐位置 → 得到这一帧的纵向位移（正=内容上移=向下滚）。
- 位移做累加得到轨迹；若出现**负位移**且幅度接近一次滚动的量级，就是真实的「往回跳」。
- 同时统计「同一画面重复出现」（内容位移 0 但时间在走 = 卡住）。
"""
import os
import sys

import cv2
import numpy as np

VID = r"C:/Users/zouzu/Desktop/屏幕录制 2026-12-01 004458.mp4"
OUT = r"E:/【01】自研软件/【26-19】本地影视中心/dev/screenshots"
os.makedirs(OUT, exist_ok=True)

cap = cv2.VideoCapture(VID)
fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
print("video: %.1f fps, %d frames, %dx%d, %.1fs" % (fps, n, w, h, n / fps))

# 内容区（避开左右侧栏、顶栏、底部状态栏）
X0, X1 = int(w * 0.20), int(w * 0.92)
BAND_Y0, BAND_Y1 = int(h * 0.30), int(h * 0.60)      # 用来匹配的横带
SEARCH = 260                                          # 允许的最大位移（像素）

frames = []
idx = []
while True:
    ok, f = cap.read()
    if not ok:
        break
    g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
    frames.append(g[BAND_Y0:BAND_Y1, X0:X1])
    idx.append(len(idx))
cap.release()
print("decoded", len(frames), "frames")

offsets = [0]
scores = [1.0]
for i in range(1, len(frames)):
    prev, cur = frames[i - 1], frames[i]
    bw = prev.shape[1]
    # 在 cur 里找 prev 这条带的位置：用 prev 的窄条（去掉边界）当模板
    tpl = prev[:, bw // 4: bw * 3 // 4]
    pad = SEARCH
    big = cv2.copyMakeBorder(cur, pad, pad, 0, 0, cv2.BORDER_REPLICATE)
    res = cv2.matchTemplate(big, tpl, cv2.TM_CCOEFF_NORMED)
    _mn, mx, _ml, ml = cv2.minMaxLoc(res)
    dy = ml[1] - pad            # 内容在新帧里的位置偏移
    offsets.append(dy)
    scores.append(float(mx))

off = np.array(offsets[1:], dtype=float)
sc = np.array(scores[1:], dtype=float)
# dy>0 = prev 的横带在 cur 里更靠下 = 内容往上走 = 用户向下滚
pos = np.clip(off, 0, None)
neg = -np.clip(off, None, 0)
print()
print("相邻帧位移统计：正(向下滚) 总 %.0f px / 中位 %.1f / 最大 %.0f" %
      (pos.sum(), np.median(pos[pos > 0]) if (pos > 0).any() else 0, pos.max()))
print("            负(往回跳) 总 %.0f px / 次数 %d / 最大单帧 %.0f" %
      (neg.sum(), int((neg > 2).sum()), neg.max()))
print("匹配置信度：中位 %.3f / p05 %.3f" % (np.median(sc), np.percentile(sc, 5)))

# 打印「往回跳」的具体帧
big_neg = [(i + 1, off[i], sc[i]) for i in range(len(off)) if off[i] < -20]
print("\n明显回跳（>20px）共 %d 次：" % len(big_neg))
for t, d, s in big_neg[:40]:
    print("   frame %4d  t=%5.2fs  dy=%+6.0f  conf=%.3f" % (t, t / fps, d, s))

# 轨迹（累加）
traj = np.cumsum(-off)          # 内容位移累计 = 滚动进度
print("\n轨迹：起点 %.0f → 终点 %.0f（净滚动 %.0f px）" % (traj[0], traj[-1], traj[-1] - traj[0]))
# 轨迹里「先增后减」的段落
turns = 0
for i in range(2, len(traj)):
    if (traj[i] - traj[i - 1]) < -3 and (traj[i - 1] - traj[i - 2]) > 3:
        turns += 1
print("轨迹折返次数（上→下 / 下→上 各算一次）：", turns)

# 每 10 帧打一次轨迹，便于肉眼看形状
print("\n轨迹抽样（每 6 帧）：")
for i in range(0, len(traj), 6):
    bar = "#" * max(0, int((traj[i] - traj[0]) / 40))
    print("  t=%5.2fs  %7.0f  %s" % ((i + 1) / fps, traj[i], bar[:90]))
