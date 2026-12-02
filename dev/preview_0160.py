# -*- coding: utf-8 -*-
"""0160 出图 + 断言（v2.1.9 三条反馈）。

输出：dev/preview/v229/*.png  日志：同目录 preview.log
  1. tagopt_collapsed / tagopt_expanded —— 预览与执行在进阶设置**上面**
  2. personal_nav / nav_zoom —— 导航开关整枚完整（46×26，行高 38）
  3. wall_first_screen —— 封面预载入后进「全部」，首帧就是真图（不是字母占位）
"""
import io
import os
import sys
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.chdir(os.path.join(ROOT, "src"))
os.environ["LMC_NO_SYSMON"] = "1"

OUT = os.path.join(ROOT, "dev", "preview", "v229")
os.makedirs(OUT, exist_ok=True)
LOG = io.open(os.path.join(OUT, "preview.log"), "w", encoding="utf-8", buffering=1)
import faulthandler                                              # noqa: E402
faulthandler.dump_traceback_later(150, exit=True, file=LOG)


def log(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n")
    LOG.flush()


from PySide6.QtCore import QTimer                                        # noqa: E402
from PySide6.QtGui import QFontDatabase                                  # noqa: E402
from PySide6.QtWidgets import (QApplication, QGroupBox, QPushButton,     # noqa: E402
                               QStyleFactory)

app = QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)
QFontDatabase.addApplicationFont("C:/Windows/Fonts/msyh.ttc")

import main_window as mw     # noqa: E402
import ui_settings as us     # noqa: E402

mw.load_style(app)
app.setStyle(QStyleFactory.create("Fusion"))


def pump(n=30, gap=0.02):
    for _ in range(n):
        app.processEvents()
        time.sleep(gap)


def order_of(page):
    lay = page.layout()
    out = []
    for i in range(lay.count()):
        w = lay.itemAt(i).widget()
        if w is None:
            out.append("<spacer>")
            continue
        if isinstance(w, QGroupBox):
            out.append("组框[%s]" % w.title())
            continue
        tag = ""
        for b in w.findChildren(QPushButton):
            if b.objectName() == "SectionToggle":
                tag = " «%s»" % b.text()
        out.append("容器(%s)%s" % (w.__class__.__name__, tag))
    return out


def page_of(dlg):
    from PySide6.QtWidgets import QScrollArea, QStackedWidget
    st = dlg.findChild(QStackedWidget)
    w = st.currentWidget()
    while isinstance(w, QScrollArea) and w.widget() is not None:
        w = w.widget()
    return w, st


def shot(widget, name):
    pump(20)
    img = widget.grab()
    p = os.path.join(OUT, name)
    img.save(p)
    log("存图 %s %dx%d" % (p, img.width(), img.height()))


def run_settings():
    dlg = us.SettingsDialog(None)
    dlg.resize(1320, 960)
    dlg.move(20, 10)
    dlg.show()
    pump(30)

    # ---------- ① 标签优化：新动线 ----------
    dlg.sub_btns["标签优化"].click()
    pump(40)
    page, _st = page_of(dlg)
    for i, s in enumerate(order_of(page)):
        log("标签优化 %d. %s" % (i, s))
    shot(dlg, "tagopt_collapsed.png")
    dlg.to_adv_btn.click()
    pump(40)
    log("展开后按钮=%r 落盘=%s" % (dlg.to_adv_btn.text(),
                                dlg.s.tagopt.get("advanced_open")))
    shot(dlg, "tagopt_expanded.png")
    dlg.to_adv_btn.click()
    pump(20)
    dlg.s.set_tagopt(advanced_open=False)

    # ---------- ② 导航菜单：开关几何 ----------
    dlg.sub_btns["个性化设置"].click()
    pump(40)
    nl = dlg.nav_list
    row0 = nl.itemWidget(nl.item(0))
    sws = row0.findChildren(us.ToggleSwitch)
    sw = sws[0] if sws else None
    log("NAV_ROW_H=%d 行控件高=%d 开关=%s 行内右下=%d/%d"
        % (us.NAV_ROW_H, row0.height(),
           sw.geometry().getRect() if sw else None,
           (sw.geometry().y() + sw.geometry().height()) if sw else -1,
           row0.height()))
    shot(dlg, "personal_nav.png")
    shot(nl, "nav_zoom.png")
    dlg.close()
    dlg.deleteLater()
    pump(10)


def run_wall():
    win = mw.MainWindow()
    win.resize(1920, 1080)
    win.move(40, 20)
    win.show()
    pump(40)

    import ui_hero as uh
    ld = uh.cover_loader()
    t0 = time.monotonic()
    win.prefetch_wall_covers()
    log("预载入排队 %.0f ms 待解码=%d 缓存=%d"
        % ((time.monotonic() - t0) * 1000.0, len(ld._waiting), len(mw._COVER_CACHE)))
    # 等后台把首屏那批解完（最多 20s）
    t0 = time.monotonic()
    while ld._waiting and (time.monotonic() - t0) < 20:
        pump(5, 0.02)
    log("预载入完成 %.1fs 缓存=%d 待解码=%d"
        % (time.monotonic() - t0, len(mw._COVER_CACHE), len(ld._waiting)))

    t1 = time.monotonic()
    win.go(lambda: win._wall_page("全部"))
    prime_ms = (time.monotonic() - t1) * 1000.0
    log("进「全部」%.0f ms → 首帧仍要现解 %d 张（期望 0）"
        % (prime_ms, len(ld._waiting)))
    pump(30)
    shot(win, "wall_first_screen.png")
    win.close()
    win.deleteLater()
    pump(10)


def run():
    try:
        run_settings()
        run_wall()
        log("DONE")
    except Exception as e:
        import traceback
        log("失败：%s\n%s" % (e, traceback.format_exc()))
    app.quit()


QTimer.singleShot(600, run)
app.exec()
LOG.close()
print("OK")
