# -*- coding: utf-8 -*-
"""真机复现「切到媒体库冒出一堆无标题小窗」，并拿到**类名**。

背景（v2.1.7 反馈 1/3）：用户在「全部 → 媒体库」时看到小窗不停冒、任务栏堆一长串。
外部探针只能看到 Qt 统一窗口类名 `Qt6112QWindowIcon`（所有顶层 QWidget 共用），
分不出是谁 —— 所以在**源码进程内**直接读 `QApplication.topLevelWidgets()`：
类型名 / objectName / 父类 一眼就能指认是哪个控件被当成了窗口。
"""
import os
import sys

os.environ["LMC_NO_SPLASH"] = "1"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.chdir(os.path.join(ROOT, "src"))
TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_toplevel"
os.makedirs(TMP, exist_ok=True)
import applog                                                        # noqa: E402
applog.base_dir = lambda: TMP

from PySide6.QtWidgets import QApplication, QPushButton              # noqa: E402
from PySide6.QtGui import QFontDatabase                              # noqa: E402

app = QApplication(sys.argv)
for f in (r"C:/Windows/Fonts/msyh.ttc",):
    if os.path.exists(f):
        QFontDatabase.addApplicationFont(f)

import database as db                                                # noqa: E402
import main_window as mw                                             # noqa: E402


def desc(w):
    try:
        s = w.size()
        sz = "%dx%d" % (s.width(), s.height())
    except Exception:
        sz = "?"
    try:
        par = type(w.parentWidget()).__name__ if w.parentWidget() else "None"
    except Exception:
        par = "?"
    return (type(w).__name__, w.objectName(), w.windowTitle(), sz,
            "vis" if w.isVisible() else "hid", "lay" if w.layout() else "nolay", par)


def toplevels():
    out = {}
    for w in QApplication.topLevelWidgets():
        try:
            if w.isWindow():
                out[id(w)] = w
        except RuntimeError:
            pass
    return out


def snap(tag, known):
    cur = toplevels()
    new = [(k, w) for k, w in cur.items() if k not in known]
    print("\n[%s] 顶层控件 %d 个，新增 %d 个" % (tag, len(cur), len(new)), flush=True)
    bucket = {}
    for _k, w in new:
        d = desc(w)
        bucket[d] = bucket.get(d, 0) + 1
    for d, n in sorted(bucket.items(), key=lambda kv: -kv[1])[:12]:
        print("   x%-4d %-26s obj=%-16s title=%r %-9s %s %s parent=%s"
              % (n, d[0], d[1], d[2], d[3], d[4], d[5], d[6]), flush=True)
    return cur


def click(text):
    for b in win.sidebar.findChildren(QPushButton):
        if b.text().strip() == text:
            b.click()
            app.processEvents()
            return True
    return False


db.init_db()
mw.load_style(app)
win = mw.MainWindow(logo_path=None)
win.resize(1920, 1080)
win.show()
app.processEvents()

known = snap("启动", {})
for name in ("全部",):
    print("\n[点击] %s -> %s" % (name, click(name)), flush=True)
    for _ in range(40):
        app.processEvents()
    known = snap("点击 %s 后" % name, known)

# 侧栏里的媒体库按钮（名字来自配置，别写死）
libs = []
for b in win.sidebar.findChildren(QPushButton):
    t = b.text().strip()
    if t and t not in ("首页", "最近播放", "我的收藏", "智能推荐", "文件夹", "合集",
                       "全部", "演员库", "导演库", "＋ 新建", "新建", "＋", "刷新",
                       "扫描", "工具", "关于", "返回", "前进"):
        libs.append(t)
print("\n[侧栏按钮]", [b.text().strip() for b in win.sidebar.findChildren(QPushButton)],
      flush=True)

for name in libs[:4]:
    print("\n[点击媒体库] %r -> %s" % (name, click(name)), flush=True)
    for _ in range(60):
        app.processEvents()
    known = snap("点击 %r 后" % name, known)

print("\n=== 全部顶层控件（最后状态）===", flush=True)
for w in toplevels().values():
    d = desc(w)
    print("   %-26s obj=%-16s title=%r %-9s %s %s parent=%s" % d, flush=True)
print("\n[DONE]", flush=True)
