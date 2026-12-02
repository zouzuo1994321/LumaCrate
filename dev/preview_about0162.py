# -*- coding: utf-8 -*-
"""0162 出图：「关于」对话框的版本检测条（读真实缓存，不联网）。

顺带断言：状态点颜色、文案、上次检测时间、按钮文字；有更新时「前往下载」是否可见。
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
import update_check as upd                                       # noqa: E402
import version as ver                                            # noqa: E402

OUT = os.path.join(ROOT, "dev", "preview", "v220")
os.makedirs(OUT, exist_ok=True)


def pump(ms):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


print("缓存文件:", upd.cache_path(), os.path.exists(upd.cache_path() or ""))
print("缓存内容:", upd._read_cache())
print("当前结论:", upd.latest_result())

win = mw.MainWindow()
win.setAttribute(Qt.WA_DontShowOnScreen, True)
win.resize(1920, 1080)
win.show()
pump(300)

dlg = mw.AboutDialog(win)
dlg.setAttribute(Qt.WA_DontShowOnScreen, True)
dlg.show()
pump(600)
print("[状态] 文案 =", dlg._upd_text.text())
print("[状态] 时间 =", dlg._upd_time.text())
print("[状态] 前往下载可见 =", dlg._upd_go.isVisible())
print("[状态] 按钮 =", dlg._upd_btn.text(), "enabled =", dlg._upd_btn.isEnabled())

dlg.adjustSize()
pump(200)
pm = dlg.grab()
p = os.path.join(OUT, "about_update.png")
pm.save(p)
print("[出图]", p, "%dx%d" % (pm.width(), pm.height()))

# 模拟一次「有更新」的渲染（不联网，直接喂 dict）
dlg._render_update({"has_update": True, "latest": "v2.2.9", "local": ver.VERSION,
                    "url": upd.RELEASES_PAGE, "error": "",
                    "checked_at": "2026-12-02 16:58:00", "stale": False})
pump(150)
print("[模拟有新版本] 文案 =", dlg._upd_text.text(), "｜前往下载 =", dlg._upd_go.isVisible())
pm2 = dlg.grab()
p2 = os.path.join(OUT, "about_update_new.png")
pm2.save(p2)
print("[出图]", p2, "%dx%d" % (pm2.width(), pm2.height()))

# 模拟「连不上」
dlg._render_update({"has_update": False, "latest": "", "local": ver.VERSION,
                    "url": upd.RELEASES_PAGE, "error": "URLError",
                    "checked_at": "2026-12-02 16:59:00", "stale": False})
pump(150)
print("[模拟连不上] 文案 =", dlg._upd_text.text())
sys.stdout.flush()
os._exit(0)
