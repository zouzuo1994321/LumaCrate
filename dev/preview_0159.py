# -*- coding: utf-8 -*-
"""0159 出图 + 断言（走真实工具窗：点导航切页，不另搭窗口）。

输出：dev/preview/v228/*.png  日志：同目录 preview.log
"""
import io
import os
import sys
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.chdir(os.path.join(ROOT, "src"))
os.environ["LMC_NO_SYSMON"] = "1"

OUT = os.path.join(ROOT, "dev", "preview", "v228")
os.makedirs(OUT, exist_ok=True)
LOG = io.open(os.path.join(OUT, "preview.log"), "w", encoding="utf-8", buffering=1)
# 出图脚本一旦卡住就 dump 栈并退出（不然会一直挂着）
import faulthandler                                              # noqa: E402
faulthandler.dump_traceback_later(75, exit=True, file=LOG)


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
S = {}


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
    # 工具窗会把页面套进 QScrollArea（QScrollArea 自己没有 layout）
    while isinstance(w, QScrollArea) and w.widget() is not None:
        w = w.widget()
    return w, st


def shot(dlg, name, extra_h=0):
    pump(25)
    img = dlg.grab()
    if extra_h:
        img = img.copy(0, 0, img.width(), min(img.height(), extra_h))
    p = os.path.join(OUT, name)
    img.save(p)
    log("存图 %s %dx%d" % (p, img.width(), img.height()))


def run():
    dlg = us.SettingsDialog(None)
    dlg.resize(1320, 960)
    dlg.move(20, 10)
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    pump(40)
    S["dlg"] = dlg

    # ---------- 演员刮削 ----------
    dlg.sub_btns["演员刮削"].click()
    pump(40)
    page, _st = page_of(dlg)
    for i, s in enumerate(order_of(page)):
        log("刮削 %d. %s" % (i, s))
    log("折叠体默认可见 = %s（期望 False）｜按钮=%r"
        % (dlg._sc_adv_body.isVisible(), dlg.sc_adv_btn.text()))
    shot(dlg, "scraper_collapsed.png")
    dlg.sc_adv_btn.click()
    pump(40)
    log("展开后：可见=%s 按钮=%r 配置=%s"
        % (dlg._sc_adv_body.isVisible(), dlg.sc_adv_btn.text(),
           dlg.s.scraper.get("advanced_open")))
    shot(dlg, "scraper_expanded.png")
    dlg.sc_adv_btn.click()
    pump(30)
    dlg.s.set_scraper(advanced_open=False)

    # ---------- 标签优化 ----------
    dlg.sub_btns["标签优化"].click()
    pump(50)
    page, _st = page_of(dlg)
    for i, s in enumerate(order_of(page)):
        log("标签优化 %d. %s" % (i, s))
    log("折叠体默认可见 = %s（期望 False）｜按钮=%r"
        % (dlg._to_adv_body.isVisible(), dlg.to_adv_btn.text()))
    shot(dlg, "tagopt_collapsed.png")
    dlg.to_adv_btn.click()
    pump(50)
    shot(dlg, "tagopt_expanded.png")
    dlg.to_adv_btn.click()
    pump(30)
    dlg.s.set_tagopt(advanced_open=False)

    # ---------- 个性化设置（导航菜单行高）----------
    dlg.sub_btns["个性化设置"].click()
    pump(50)
    log("NAV_ROW_H=%d rows=%d 列表高=%d（期望 %d）首行 hint=%d"
        % (us.NAV_ROW_H, len(dlg.s.nav), dlg.nav_list.height(),
           len(dlg.s.nav) * us.NAV_ROW_H + 14,
           dlg.nav_list.item(0).sizeHint().height() if dlg.nav_list.count() else -1))
    shot(dlg, "personal_nav.png")

    log("DONE")
    app.quit()


QTimer.singleShot(600, run)
app.exec()
LOG.close()
print("OK")
