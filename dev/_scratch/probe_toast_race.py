# -*- coding: utf-8 -*-
"""验证「陈旧的 toast 定时器事件会把新弹出的消息抹掉」这个竞态。

模型：`_show_toast` 里 `_toast_timer.start(ms)`；smoke 在两段之间用 time.sleep / 长任务
阻塞事件循环 → 定时器早已过期但 timeout 事件还没被投递；此时新弹一条 toast，
`processEvents()` 先投递「新消息」再投递「过期的 timeout」→ 新消息被立刻清空。
"""
import os
import sys
import tempfile
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

TMP = tempfile.mkdtemp(prefix="lmc_probe_toast_race_")
os.makedirs(os.path.join(TMP, "index_data", "logs"), exist_ok=True)

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db
import config as cfg
import applog

db.db_path = lambda: os.path.join(TMP, "index_data", "media_center.db")
cfg.config_path = lambda: os.path.join(TMP, "settings.json")
cfg._SETTINGS = None
applog.base_dir = lambda: TMP
db.init_db()

import main_window as mw

win = mw.MainWindow()
win.show()
app.processEvents()

print("step1: 弹旧消息（800ms）")
win._toast("旧消息", 800)
app.processEvents()
print("   text =", repr(win._toast_lbl.text()), "timer active =", win._toast_timer.isActive())

print("step2: 阻塞 1.2s（模拟冒烟里某个耗时片段），定时器过期但事件还没投递")
time.sleep(1.2)
print("   timer active =", win._toast_timer.isActive())

print("step3: 新弹一条 5000ms")
win._toast("新消息", 5000)
app.processEvents()
print("   text =", repr(win._toast_lbl.text()), "visible =", win._toast_lbl.isVisible())
print("\nRESULT:", "RACE_REPRODUCED(新消息被抹掉)"
      if win._toast_lbl.text() != "新消息" else "no race")
