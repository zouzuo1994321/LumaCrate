# -*- coding: utf-8 -*-
"""从录屏里抠出「回跳」前后几帧存成 PNG，肉眼确认到底跳了多少、跳成什么样。"""
import os

import cv2

VID = r"C:/Users/zouzu/Desktop/屏幕录制 2026-12-01 004458.mp4"
OUT = r"E:/【01】自研软件/【26-19】本地影视中心/dev/screenshots"
os.makedirs(OUT, exist_ok=True)

# 录屏 30fps：18.6~19.8s 那一段轨迹从 5106 → 4890 → 5190，最像真回跳
WANT = [556, 562, 566, 570, 574, 580, 586, 592]

cap = cv2.VideoCapture(VID)
i = 0
saved = []
while True:
    ok, f = cap.read()
    if not ok:
        break
    i += 1
    if i in WANT:
        # 只保留内容区，减小体积（去掉左右侧栏与顶栏）
        h, w = f.shape[:2]
        crop = f[int(h * 0.10):int(h * 0.95), int(w * 0.18):int(w * 0.95)]
        p = os.path.join(OUT, "vidjump_%04d.png" % i)
        # ⚠ cv2.imwrite 在 Windows 上**写不了非 ASCII 路径**（这里带「【01】」），
        #   会静默失败返回 False —— 必须先 imencode 再 tofile。
        ok2, buf = cv2.imencode(".png", crop)
        if ok2:
            buf.tofile(p)
        saved.append((i, p, ok2))
cap.release()
for i, p, ok2 in saved:
    print(i, "%.2fs" % (i / 30.0), "ok=%s" % ok2, p)
