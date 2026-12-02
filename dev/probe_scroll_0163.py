# -*- coding: utf-8 -*-
"""0163 探针 5：滚动时「画面外预取」够不够 —— 量每一步视口里的封面命中率。

用户口径：「加大画面外预加载的数量，做到无缝滚动的感觉」。

判据与 `probe_load_0163` 一致：视口里每一张卡的 poster 是否已在 `_COVER_CACHE`
（命中 = 用户看到真图；未命中 = 字母占位图）。

三组动作：
  A. **一格一格滚**（每步 120px、停 120ms）—— 模拟普通滚轮；
  B. **连滚 10 格不停**（每 25ms 一步）—— 模拟快滚，停下后再量；
  C. **跳一屏**（`setValue += 视口高`）—— 模拟滚轮翻页 / 拖滚动条。
"""
import io
import os
import sys
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.environ.setdefault("LMC_NO_SYSMON", "1")
os.environ["LMC_NO_SPLASH"] = "1"

OUT = os.path.join(ROOT, "dev", "preview", "v222")
os.makedirs(OUT, exist_ok=True)
LOG = io.open(os.path.join(OUT, "probe_scroll_0163.log"), "w", encoding="utf-8", buffering=1)


def log(*a):
    s = " ".join(str(x) for x in a)
    LOG.write(s + "\n")
    print(s, flush=True)


from PySide6.QtWidgets import QApplication, QPushButton
from PySide6.QtGui import QFontDatabase

app = QApplication.instance() or QApplication([])
QFontDatabase.addApplicationFont(r"C:\Windows\Fonts\msyh.ttc")

import main_window as mw
import preload as preload_mod

mw.load_style(app)


def pump(ms):
    t0 = time.monotonic()
    while (time.monotonic() - t0) * 1000.0 < ms:
        app.processEvents()
        time.sleep(0.003)


def ratio():
    page = win.stack.currentWidget()
    gs = page.findChildren(mw.LazyGrid) if page is not None else []
    if not gs:
        return (0, 0)
    g = gs[0]
    loaded = total = 0
    for c in list(g._cards.values()):
        try:
            if not c.isVisible():
                continue
            vr = c.visibleRegion()
            if vr.isEmpty() or vr.boundingRect().height() < c.height() * 0.6:
                continue
            m = getattr(c, "media", None)
            if not isinstance(m, dict):
                continue
            p = m.get("poster") or m.get("thumb")
            if not p:
                continue
            total += 1
            if mw._cover_cached(p, mw.POSTER_W, mw.POSTER_H) is not None:
                loaded += 1
        except RuntimeError:
            continue
    return loaded, total


def page_scroll():
    """从网格自己的 `_viewport` 反查滚动条 —— 比 findChildren(QScrollArea) 准：
    墙页外层是容器、滚动区在里面，而且 `_viewport` 就是它真正挂的那个。"""
    page = win.stack.currentWidget()
    gs = page.findChildren(mw.LazyGrid) if page is not None else []
    if not gs:
        return None
    vp = getattr(gs[0], "_viewport", None)
    if vp is None:
        return None
    sa = vp.parentWidget()
    return sa.verticalScrollBar() if sa is not None else None


def nav(text):
    for b in win.findChildren(QPushButton):
        if b.objectName() == "Nav" and b.text().startswith(text) and b.isVisible():
            return b
    return None


preload_mod.start()
win = mw.MainWindow()
win.resize(1920, 1080)
win.show()
pump(150)
win.prewarm_first_screen()
_ok, _el = preload_mod.wait_visible(4200)
log("预载入可见档完成=%s 等待 %.2fs" % (_ok, _el))

nav("全部").click()
pump(500)
sb = page_scroll()
if sb is None:
    log("[失败] 找不到滚动条")
    sys.exit(1)
log("滚动条 range 0..%d，视口高 %d" % (sb.maximum(), sb.pageStep()))
log("起点：%d/%d" % ratio())

# A. 一格一格滚（120px 一步）
worst = (99, 0, 0)
for i in range(12):
    sb.setValue(sb.value() + 120)
    pump(120)
    l, t = ratio()
    if t and l * 100.0 / t < worst[0]:
        worst = (l * 100.0 / t, l, t)
    if i < 4 or l < t:
        log("  A 第 %2d 步 value=%5d → %d/%d" % (i + 1, sb.value(), l, t))
log("A 结论：12 步一格一格滚，最差 %d/%d（%.0f%%）" % (worst[1], worst[2], worst[0]))

# B. 连滚 10 格不停（25ms 一步 = 约 2 屏）
for i in range(10):
    sb.setValue(sb.value() + 120)
    pump(25)
l, t = ratio()
log("B 连滚 10 格后立刻量：%d/%d" % (l, t))
pump(300)
l, t = ratio()
log("B 停 300ms 后：%d/%d" % (l, t))

# C. 跳一屏
step = max(200, sb.pageStep())
sb.setValue(sb.value() + step)
pump(200)
l, t = ratio()
log("C 跳一屏（+%d）后 200ms：%d/%d" % (step, l, t))
pump(800)
l, t = ratio()
log("C 再等 800ms：%d/%d" % (l, t))

LOG.close()
sys.stdout.flush()
os._exit(0)
