# -*- coding: utf-8 -*-
"""定位「首页每重建一次泄漏 ~153MB」的持有者。

手法：反复切 首页↔全部，每轮统计
  - 存活的 HomeListView 实例数与其 `_media` 长度
  - 全局 pixmap / poster 缓存条数
  - 用 gc.get_referrers 追一个具体大对象的引用链
"""
import gc
import io
import os
import sys
import time

os.environ["LMC_NO_SPLASH"] = "1"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.chdir(os.path.join(ROOT, "src"))
TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_leak"
os.makedirs(TMP, exist_ok=True)
import applog                                                        # noqa: E402
applog.base_dir = lambda: TMP

from PySide6.QtWidgets import QApplication, QPushButton              # noqa: E402
from PySide6.QtGui import QFontDatabase                              # noqa: E402

app = QApplication(sys.argv)
for f in (r"C:/Windows/Fonts/msyh.ttc",):
    if os.path.exists(f):
        QFontDatabase.addApplicationFont(f)

import psutil                                                        # noqa: E402
import database as db                                                # noqa: E402
import main_window as mw                                             # noqa: E402
import ui_home                                                       # noqa: E402

P = psutil.Process()
OUT = []


def log(m=""):
    print(m, flush=True)
    OUT.append(str(m))


def rss():
    return P.memory_info().rss / 1048576.0


db.init_db()
mw.load_style(app)
win = mw.MainWindow(logo_path=None)
win.resize(1920, 1080)
win.show()
app.processEvents()


def btn(t):
    for b in win.sidebar.findChildren(QPushButton):
        if b.text().strip() == t:
            return b


def survey():
    gc.collect()
    homes = [o for o in gc.get_objects()
             if type(o) is ui_home.HomeListView]
    alive = []
    for h in homes:
        try:
            alive.append(len(h._media))
        except Exception:
            alive.append(-1)
    # 全局封面缓存
    cov = len(getattr(mw, "_COVER_CACHE", {}) or {})
    # 数据库派生缓存
    dbc = len(db._CACHE)
    return len(homes), sum(x for x in alive if x > 0), cov, dbc, alive


log("构造后 RSS %.0f MB" % rss())
log("%4s %10s %14s %10s %10s %s" % ("轮", "RSS", "HomeListView", "存活行数", "封面缓存", "db缓存"))
for i in range(8):
    for name in ("全部", "首页"):
        btn(name).click()
        app.processEvents()
        time.sleep(0.20)
    n, rows, cov, dbc, detail = survey()
    log("%4d %10.0f %14d %10d %10d %4d   %s"
        % (i + 1, rss(), n, rows, cov, dbc, detail[:8]))

# ---- 追引用链：找一个存活的 HomeListView，看谁在引用它
homes = [o for o in gc.get_objects() if type(o) is ui_home.HomeListView]
log("\n存活 HomeListView 实例：%d" % len(homes))
if homes:
    h = homes[-1]
    log("  该实例 _media=%d  _view=%d  parent=%r  visible=%r"
        % (len(getattr(h, "_media", [])), len(getattr(h, "_view", [])),
           h.parent(), h.isVisible()))
    refs = gc.get_referrers(h)
    log("  直接引用者（%d 个）：" % len(refs))
    for r in refs[:12]:
        t = type(r).__name__
        extra = ""
        if isinstance(r, dict):
            keys = [k for k in list(r.keys())[:200] if r.get(k) is h]
            extra = "keys=%r" % (keys[:5],)
        elif isinstance(r, (list, tuple)):
            extra = "len=%d idx=%s" % (len(r), [i for i, x in enumerate(r[:5000]) if x is h][:5])
        log("    %-24s %s" % (t, extra))

# ---- 该实例里的 _media list 被谁引用
if homes:
    h = homes[-1]
    lst = getattr(h, "_media", None)
    if isinstance(lst, list):
        log("\n  _media list 的引用者（%d 个）：" % len(gc.get_referrers(lst)))
        for r in gc.get_referrers(lst)[:10]:
            log("    %-24s %s" % (type(r).__name__,
                                  (str(r)[:90] if not isinstance(r, list) else "len=%d" % len(r))))

p = r"C:/Users/zouzu/AppData/Local/Temp/leak_diag.log"
open(p, "w", encoding="utf-8").write("\n".join(OUT))
print("WROTE", p)
