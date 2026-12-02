# -*- coding: utf-8 -*-
"""0163 基线探针 4：封面解码吞吐 —— 线程数怎么选、预载入要等多久。

做法：从库里取 N 张**不同**的海报，用 `cover_async` 全部排队，统计
「第一个回调到达 / 90% / 全部完成」的时间。线程数通过 `ui_hero._COVER_THREADS`
在**创建 loader 之前**改（loader 是懒建单例）。

注意：第一次跑用的是系统文件缓存里的冷数据；同一个进程里再跑第二轮就会命中
系统缓存（1.5ms/张），所以**必须先定线程数再测**，不能在同一进程里对比 6 和 12
—— 那对比的是「冷 vs 热」。这里一次一个进程，全靠命令行参数传线程数。
"""
import os
import sys
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.environ["LMC_NO_SPLASH"] = "1"
os.environ.setdefault("LMC_NO_SYSMON", "1")

N = int(sys.argv[1]) if len(sys.argv) > 1 else 360
THREADS = int(sys.argv[2]) if len(sys.argv) > 2 else 6
TAG = sys.argv[3] if len(sys.argv) > 3 else ""
OFF = int(sys.argv[4]) if len(sys.argv) > 4 else 0   # 取**不同的一段**，避免命中系统缓存

from PySide6.QtWidgets import QApplication  # noqa: E402
app = QApplication([])

import applog  # noqa: E402
import database as db  # noqa: E402
import ui_hero as uh  # noqa: E402

applog.setup()
db.init_db()
uh._COVER_THREADS = THREADS

rows = db.search_media(limit=N, offset=OFF, sort="sort_title", asc=True, top_only=True)
paths = []
seen = set()
for m in rows:
    p = m.get("poster") or m.get("thumb")
    if p and p not in seen:
        seen.add(p)
        paths.append(p)
    if len(paths) >= N:
        break

W, H = 158, 236
t0 = time.monotonic()
state = {"done": 0, "first": None, "n90": None, "errors": 0}


def cb(pm):
    state["done"] += 1
    now = time.monotonic() - t0
    if state["first"] is None:
        state["first"] = now
    if state["n90"] is None and state["done"] >= int(N * 0.9):
        state["n90"] = now
    if pm is None or pm.isNull():
        state["errors"] += 1


for p in paths:
    uh.cover_async((p, W, H), p, W, H, cb)

deadline = time.monotonic() + 60
while state["done"] < len(paths) and time.monotonic() < deadline:
    app.processEvents()
    time.sleep(0.004)

print("[线程 %2d] %s 张数=%d 首张 %.0f ms ｜ 90%% %.0f ms ｜ 全部 %.0f ms ｜ 失败 %d ｜ 吞吐 %.1f 张/秒"
      % (THREADS, TAG, len(paths),
         (state["first"] or 0) * 1000,
         (state["n90"] or 0) * 1000,
         (time.monotonic() - t0) * 1000,
         state["errors"],
         len(paths) / max(0.001, (time.monotonic() - t0))))
sys.stdout.flush()
os._exit(0)
