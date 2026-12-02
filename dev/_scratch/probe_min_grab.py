# -*- coding: utf-8 -*-
"""验证：Qt 的 grabWindow(最小化窗口) 是否返回 0x0。

v2.1.6 现场：工具窗连抓 3 张 0x0，重跑一次就全好了（只多了 ShowWindow(SW_RESTORE)）。
如果「最小化 → 0x0」成立，那上一轮的失败就是工具窗被最小化，而不是窗口被销毁 ——
两者的归因完全不同，值得单独量一次。
"""
import ctypes
import ctypes.wintypes as wt
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, r"E:/【01】自研软件/【26-19】本地影视中心/dev")

# ⚠ live_verify 在**模块级**就把 sys.stdout 重定向到它自己的日志（并且是 "w" 模式）。
# 直接 import 会把上一轮真机验收的日志清空，也会吞掉本探针的所有输出。
# 所以：先备份日志，import 之后再把自己的输出接回来。
_LV_LOG = r"C:/Users/zouzu/AppData/Local/Temp/lmc_live_verify.log"
if os.path.exists(_LV_LOG):
    shutil.copyfile(_LV_LOG, _LV_LOG + ".bak")

import live_verify as lv  # noqa: E402

OUT = r"C:/Users/zouzu/AppData/Local/Temp/probe_min_grab.log"
sys.stdout = sys.stderr = open(OUT, "w", encoding="utf-8")
if os.path.exists(_LV_LOG + ".bak"):
    shutil.move(_LV_LOG + ".bak", _LV_LOG)   # 还原被 truncate 掉的验收日志

u32 = ctypes.windll.user32
SW_MINIMIZE, SW_RESTORE = 6, 9


def main():
    exe = lv.newest_exe()
    exe_name = os.path.basename(exe).lower()
    env = dict(os.environ)
    env["LMC_CONFIG"] = lv.make_temp_settings()
    proc = subprocess.Popen([exe], close_fds=True, env=env)
    try:
        hwnd = lv.find_window(exe_name, {proc.pid}, title_sub="Build", timeout=90)
        print("[主窗]", lv.win_probe(hwnd), flush=True)
        if not hwnd:
            return 1
        u32.ShowWindow(hwnd, SW_RESTORE)
        u32.SetForegroundWindow(hwnd)
        time.sleep(3.0)

        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])

        # 开工具窗（顶栏按钮，坐标来自 ui_coords）
        sx, sy = 1816, 25
        dlg = None
        for _ in range(3):
            lv.click(hwnd, sx, sy)
            dlg = lv.find_window_ex(exe_name, {proc.pid}, exclude={hwnd},
                                    title_sub="工具", timeout=8)
            if dlg:
                break
        if not dlg:
            print("[失败] 工具窗没出来", flush=True)
            return 1
        time.sleep(2.5)
        print("[工具窗]", lv.win_probe(dlg), flush=True)

        def shot(tag):
            pm = app.primaryScreen().grabWindow(dlg)
            print("  %-10s grab=%dx%d  %s"
                  % (tag, pm.width(), pm.height(), lv.win_probe(dlg)), flush=True)
            return pm.width()

        a = shot("正常")
        u32.ShowWindow(dlg, SW_MINIMIZE)
        time.sleep(1.2)
        app.processEvents()
        b = shot("最小化")
        u32.ShowWindow(dlg, SW_RESTORE)
        time.sleep(1.2)
        app.processEvents()
        c = shot("还原")

        print("[结论] 正常=%d 最小化=%d 还原=%d -> %s"
              % (a, b, c,
                 "最小化确实返回 0x0（上一轮失败=被最小化）" if b <= 1 and a > 1 and c > 1
                 else "最小化不影响抓图（失败另有原因）"), flush=True)
        u32.PostMessageW(dlg, 0x0010, 0, 0)
        time.sleep(0.8)
        return 0
    finally:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                       capture_output=True)
        time.sleep(1.0)
        print("[残留]", sorted(lv.pids_of_exe(exe_name)), flush=True)


if __name__ == "__main__":
    sys.exit(main())
