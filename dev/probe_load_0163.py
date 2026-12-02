# -*- coding: utf-8 -*-
"""0163 基线探针：多轮「进页面后封面还没载入完」的量化测试（真窗口，非离屏）。

为什么要真窗口：`LazyGrid._prefetch_covers` 里有 `self.isVisible()` 门，
离屏下永远 False → 预取压根不会跑，测出来的数是假的。

做法（一轮 = 模拟一次启动）：
  建 MainWindow → show → `prewarm_first_screen()` → `schedule_prefetch_covers()`
  （与 `main.py` 完全同序），然后依次点侧栏进各页面，在 0.3s / 1.2s / 3.0s
  三个时刻统计**当前可见卡片**里「封面已在 `_COVER_CACHE`」的比例。

判据：`_cover_cached(poster, POSTER_W, POSTER_H) is not None`
  —— 卡片 bind 时先查它，命中就直接贴真图、否则贴字母占位图并投异步请求。
  所以「未命中」== 用户看到的就是占位图，与截图里那种情况完全一致。

用法：`python -u dev/probe_load_0163.py [轮数]`
"""
import io
import os
import sys
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.environ.setdefault("LMC_NO_SYSMON", "1")     # 少一条干扰线程
os.environ["LMC_NO_SPLASH"] = "1"               # 启动画面不参与本探针

OUT = os.path.join(ROOT, "dev", "preview", "v222")
os.makedirs(OUT, exist_ok=True)
LOG = io.open(os.path.join(OUT, "probe_load_0163.log"), "w", encoding="utf-8", buffering=1)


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

#: 访问顺序 = 用户最可能走的顺序（截图里出问题的正是媒体库页）
PAGES = ["全部", "Javlibrary", "Jav-VR", "最近播放", "我的收藏",
         "文件夹", "合集", "演员库", "导演库"]
MARKS = (0.30, 1.20, 3.00)      # 秒 —— 进页面后的三个采样时刻


def pump(ms):
    """跑真实事件循环 ms 毫秒（`app.exec()` 的等价物，能跑定时器与跨线程回调）。"""
    t0 = time.monotonic()
    while (time.monotonic() - t0) * 1000.0 < ms:
        app.processEvents()
        time.sleep(0.004)


def nav_btn(text):
    """按前缀匹配 —— 媒体库按钮的文字是「库名（N）」，带计数后缀。"""
    for b in win.findChildren(QPushButton):
        if b.objectName() == "Nav" and b.text().startswith(text) and b.isVisible():
            return b
    return None


def current_grid():
    page = win.stack.currentWidget()
    if page is None:
        return None
    gs = page.findChildren(mw.LazyGrid)
    return gs[0] if gs else None


def _pix_rich(pm):
    """缩到 24×24 看灰度标准差 —— 占位图是「纯灰底 + 一个字母」，方差极低。"""
    try:
        if pm is None or pm.isNull() or pm.width() < 4:
            return False
        img = pm.toImage().scaled(24, 24)
        vals = []
        for yy in range(0, 24, 2):
            for xx in range(0, 24, 2):
                c = img.pixelColor(xx, yy)
                vals.append((c.red() + c.green() + c.blue()) / 3.0)
        if not vals:
            return False
        avg = sum(vals) / len(vals)
        var = sum((v - avg) ** 2 for v in vals) / len(vals)
        return var ** 0.5 > 10.0
    except Exception:
        return False


def measure():
    """(已载入, **真正在视口里**的卡数, 建卡耗时ms)。

    · 海报卡（`media` 是 dict）：查 `_COVER_CACHE` —— 与 bind 时的判定同一条路径；
    · 文件夹 / 演员 / 导演卡：看 `_img` 上那张图**是不是真的画了东西**（灰度方差）。
    """
    g = current_grid()
    if g is None:
        return (0, 0, -1.0)
    loaded = total = 0
    for c in list(g._cards.values()):
        try:
            if not c.isVisible():
                continue
            # ⚠ 必须用 `visibleRegion()` 而不是 `isVisible()`：overscan 行（视口上下
            #   各 3 行）的卡也是「可见」的，但被视口裁掉了 —— 把它们算进来会把
            #   「用户能看见的那一屏」稀释成 54 张，指标就不准了。
            vr = c.visibleRegion()
            if vr.isEmpty() or vr.boundingRect().height() < c.height() * 0.6:
                continue
            m = getattr(c, "media", None)
            lb = getattr(c, "_img", None)
            if isinstance(m, dict):
                p = m.get("poster") or m.get("thumb")
                if not p:
                    continue
                total += 1
                if mw._cover_cached(p, mw.POSTER_W, mw.POSTER_H) is not None:
                    loaded += 1
            elif lb is not None:
                total += 1
                if _pix_rich(lb.pixmap()):
                    loaded += 1
        except RuntimeError:
            continue
    return (loaded, total, float(getattr(g, "_last_ms", -1.0) or -1.0))


def main(rounds=2):
    global win
    log("== 0163 基线：进页面后封面载入比例（真窗口） ==")
    for rd in range(1, rounds + 1):
        t_boot = time.monotonic()
        # ⚠ 顺序完全照 `main.py`：预载入先排 → 建窗 → show → 预渲染首屏 → 等可见档
        t_pre = time.monotonic()
        preload_mod.start()
        win = mw.MainWindow()
        win.resize(1920, 1080)
        win.show()
        pump(120)
        win.prewarm_first_screen()
        _ok, _el = preload_mod.wait_visible(
            int(os.environ.get("LMC_PRELOAD_WAIT", "4200")))
        import preload as _pl
        _p = _pl.progress()
        log("  [预载入] 可见档 %d/%d（%s）等待 %.2fs ｜ 建窗到放行 %.2fs"
            % (_p["vis_done"], _p["vis_total"], "完成" if _ok else "超时",
               _el, time.monotonic() - t_boot))
        log("\n---- 第 %d 轮（建窗 %.0f ms）----"
            % (rd, (time.monotonic() - t_boot) * 1000.0))

        for name in PAGES:
            b = nav_btn(name)
            if b is None:
                log("  %-12s 侧栏找不到该按钮（跳过）" % name)
                continue
            b.click()
            t0 = time.monotonic()
            marks = []
            for mk in MARKS:
                need = mk - (time.monotonic() - t0)
                if need > 0:
                    pump(need * 1000.0)
                marks.append(measure())
            log("  %-12s 可见 %3d 张 ｜ 0.3s %3d ｜ 1.2s %3d ｜ 3.0s %3d ｜ 建卡 %5.1f ms"
                % (name, marks[-1][1], marks[0][0], marks[1][0], marks[2][0],
                   marks[-1][2]))
        win.close()
        win.deleteLater()
        pump(400)
    log("\n【完成】两种颜色最容易看：0.3s 就满 = 无感；3.0s 还没满 = 用户会看见占位图。")
    LOG.close()
    sys.stdout.flush()
    os._exit(0)          # 后台解码线程池还在跑，正常退出会在析构阶段 segfault


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    main(n)
