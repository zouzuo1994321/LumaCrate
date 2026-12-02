# -*- coding: utf-8 -*-
"""0161 探针：预载入是否覆盖「我的收藏 / 最近播放」，且用的是各自正确的查询。

只读真库、离屏。把 `applog.log` 换成内存收集，不污染真机 `app.log`。
"""
import os
import sys
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

from PySide6.QtWidgets import QApplication                      # noqa: E402
from PySide6.QtGui import QFontDatabase                          # noqa: E402
from PySide6.QtCore import Qt                                    # noqa: E402

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import applog                                                    # noqa: E402
_LINES = []
applog.log = lambda *a, **k: _LINES.append(" ".join(str(x) for x in a))

import main_window as mw                                        # noqa: E402
import database as db                                            # noqa: E402
import config as cfg                                             # noqa: E402


def pump(ms):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


win = mw.MainWindow()
win.setAttribute(Qt.WA_DontShowOnScreen, True)
win.resize(1920, 1080)
win.show()
pump(300)

s = cfg.get_settings()
print("墙偏好 sort=%s asc=%s ｜ 媒体库=%s ｜ 收藏=%d 部"
      % (s.wall_prefs.get("sort"), s.wall_prefs.get("asc"),
         [L.get("name") for L in (s.libraries or [])],
         db.count_media(top_only=True, favorite=True)))

t0 = time.monotonic()
win.prefetch_wall_covers()
ms = (time.monotonic() - t0) * 1000.0
print("\n[日志] %.0f ms 内返回：" % ms)
for ln in _LINES:
    print("   ", ln)

# ---- 抽查：最近播放 / 收藏的首条封面是否已进缓存（等一会儿让线程解出来）----
rec = db.recent(60)
fav = db.search_media(limit=5, offset=0, sort=s.wall_prefs.get("sort") or "sort_title",
                      asc=bool(s.wall_prefs.get("asc", True)), top_only=True, favorite=True)
targets = []
if rec:
    targets.append(("最近播放#0", rec[0]))
if fav:
    targets.append(("我的收藏#0", fav[0]))
if len(rec) > 1:
    targets.append(("最近播放#1", rec[1]))

print("\n[抽查] 等 8s 让后台解码…")
pump(8000)
for label, m in targets:
    p = m.get("poster")
    hit = mw._cover_cached(p, mw.POSTER_W, mw.POSTER_H) if p else None
    print("   %-10s %s ｜ poster=%s ｜ 缓存=%s"
          % (label, (m.get("title") or "")[:22], bool(p),
             "命中 ✔" if hit is not None else "未命中 ✘"))

# ---- 顺序口径：最近播放必须与 db.recent 一致，而不是墙页排序 ----
print("\n[口径] 最近播放前 5 条（db.recent）：")
for m in rec[:5]:
    print("   ", (m.get("title") or "")[:40])
print("[口径] 若换成墙页排序取前 5 条会完全不同：")
for m in db.search_media(limit=5, sort=s.wall_prefs.get("sort") or "sort_title",
                         asc=bool(s.wall_prefs.get("asc", True)), top_only=True):
    print("   ", (m.get("title") or "")[:40])

# 进程级封面线程池还挂着后台任务，正常退出会在析构阶段 segfault（只影响探针，不影响
# 真机 —— 真机走 `closeEvent` 里的 `stop_shared_worker()`）。用 _exit 直接收尾。
sys.stdout.flush()
os._exit(0)
