# -*- coding: utf-8 -*-
"""0161 探针：①「全部」与媒体库首屏内容是否雷同  ②两页互切后滚动位置是否还原。

背景（用户三条反馈里的前两条）：
  1. 两张截图里「全部 (49912)」与「JavLibrary (48950)」的卡片**完全一样**；
  2. 两页互切时位置不回上次，而是「随机跳」。

真库、离屏、只读。不写 settings、不改索引（`_wall_page` 只有点排序/筛选才会 persist）。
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

import main_window as mw                                        # noqa: E402
import config as cfg                                             # noqa: E402


def pump(ms):
    """跑 ms 毫秒事件循环（_restore_step 是 25ms 定时器，必须真跑起来）。"""
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def grid_of(page):
    g = getattr(page, "lazy_grid", None)
    if g is None:
        f = page.findChildren(mw.LazyGrid)
        g = f[0] if f else None
    return g


def cards_of(grid, n=8):
    """按 idx 顺序取前 n 张卡显示的标题（用来判断两页内容是否雷同）。"""
    out = []
    for idx in sorted(grid._cards.keys())[:n]:
        w = grid._cards[idx]
        it = getattr(w, "_item", None) or getattr(w, "_m", None) or {}
        t = (it or {}).get("title") if isinstance(it, dict) else None
        out.append((idx, (t or "?")[:26]))
    return out


def main():
    win = mw.MainWindow()
    win.setAttribute(Qt.WA_DontShowOnScreen, True)
    win.resize(1920, 1080)
    win.show()
    pump(200)

    s = cfg.get_settings()
    lib = next((L for L in (s.libraries or []) if (L.get("name") == "Javlibrary")), None)
    if lib is None:
        lib = (s.libraries or [None])[0]
    print("库:", (lib or {}).get("name"), "｜墙偏好:", s.wall_prefs.get("sort"),
          "asc=", s.wall_prefs.get("asc"))

    # ---------- ① 两页首屏内容 ----------
    win.go(lambda: win._wall_page("全部"))
    pump(400)
    p_all = win.stack.currentWidget()
    g_all = grid_of(p_all)
    all_cards = cards_of(g_all)
    print("\n[①] 全部  grid=%s total=%s 首屏:" % (id(g_all) % 10000, g_all._total))
    for idx, t in all_cards:
        print("      %2d %s" % (idx, t))

    win.go(lambda: win._lib_view(lib))
    pump(400)
    p_lib = win.stack.currentWidget()
    g_lib = grid_of(p_lib)
    lib_cards = cards_of(g_lib)
    print("\n[①] %s  grid=%s total=%s 首屏:" % ((lib or {}).get("name"),
                                               id(g_lib) % 10000, g_lib._total))
    for idx, t in lib_cards:
        print("      %2d %s" % (idx, t))

    same = [a[1] for a in all_cards] == [b[1] for b in lib_cards]
    print("\n[①] 结论：两页首屏标题序列 %s" % ("完全相同（应为不同！）" if same else "不同 ✔"))
    print("     grid 是同一实例？", g_all is g_lib)

    # ---------- ② 位置记忆 ----------
    print("\n[②] 位置记忆：")
    win.go(lambda: win._wall_page("全部"))
    pump(400)
    p = win.stack.currentWidget()
    g = grid_of(p)
    sb = g._scrollbar
    print("    全部 建好 max=%s value=%s total=%s" % (sb.maximum(), sb.value(), g._total))
    g.scroll_to(3000)          # 模拟用户滚到 3000
    pump(600)
    print("    滚到 3000 后 value=%s max=%s（_remember_scroll 会记 value）" % (sb.value(), sb.maximum()))
    want_all = int(sb.value())

    win.go(lambda: win._lib_view(lib))
    pump(400)
    p2 = win.stack.currentWidget()
    g2 = grid_of(p2)
    print("    切到 %s：value=%s max=%s" % ((lib or {}).get("name"),
                                          g2._scrollbar.value(), g2._scrollbar.maximum()))
    g2.scroll_to(1500)
    pump(600)
    want_lib = int(g2._scrollbar.value())
    print("    滚到 1500 后 value=%s" % want_lib)

    win.go(lambda: win._wall_page("全部"))
    pump(600)
    p3 = win.stack.currentWidget()
    g3 = grid_of(p3)
    got_all = int(g3._scrollbar.value())
    print("    ★ 切回「全部」：value=%s（应 %s）%s"
          % (got_all, want_all, "✔" if abs(got_all - want_all) <= 1 else "✘ 丢位置"))

    win.go(lambda: win._lib_view(lib))
    pump(600)
    p4 = win.stack.currentWidget()
    g4 = grid_of(p4)
    got_lib = int(g4._scrollbar.value())
    print("    ★ 切回 %s：value=%s（应 %s）%s"
          % ((lib or {}).get("name"), got_lib, want_lib,
             "✔" if abs(got_lib - want_lib) <= 1 else "✘ 丢位置"))

    print("\n    memo 键与值：")
    for k, v in win._scroll_memo.items():
        print("      %s -> %s" % (str(k)[:90], str(v)[:60]))


main()
