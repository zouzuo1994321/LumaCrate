# -*- coding: utf-8 -*-
"""真机取证：抓「不停冒出来的小窗口」到底是什么。

现象（用户 v2.1.7 反馈 1 / 3）：桌面上不断弹出 186x93 左右的小窗，任务栏里同一个应用
堆出好几条「选集 1」。光看截图分不清是谁建的，所以这里做三件事：

1. 每 0.4s `EnumWindows` 一次，把**启动之后新出现**的顶层窗口全记下来：hwnd、类名
   （`Qt...QWindowIcon` / `Chrome_WidgetWin_1`(WebView2) / `Qt...QWindowToolTip` 一眼可辨）、
   标题、尺寸、是否可见、owner、进程；
2. 同窗口反复出现（销毁→重建）也计一次「重现」，这正是「不停弹」的量化口径；
3. 顺带记录该 exe 名下的**进程数**随时间的变化（「堆积了一堆进程」的另一半）。

剧本：静置 15s → 点「全部」→ 滚 30 格 → 静置 20s → 点「首页」→ 静置 10s。
"""
import ctypes
import ctypes.wintypes as wt
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, r"E:/【01】自研软件/【26-19】本地影视中心/dev")

_LV_LOG = r"C:/Users/zouzu/AppData/Local/Temp/lmc_live_verify.log"
if os.path.exists(_LV_LOG):
    shutil.copyfile(_LV_LOG, _LV_LOG + ".bak")

import live_verify as lv  # noqa: E402

OUT = r"C:/Users/zouzu/AppData/Local/Temp/diag_popup_watch.log"
sys.stdout = sys.stderr = open(OUT, "w", encoding="utf-8")
if os.path.exists(_LV_LOG + ".bak"):
    shutil.move(_LV_LOG + ".bak", _LV_LOG)

u32 = ctypes.windll.user32
u32.GetClassNameW.argtypes = [wt.HWND, ctypes.c_wchar_p, ctypes.c_int]
u32.GetWindowLongW.restype = ctypes.c_long
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = 0x00000080, 0x00040000
EnumProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def cls_name(h):
    b = ctypes.create_unicode_buffer(256)
    u32.GetClassNameW(h, b, 256)
    return b.value


def info(h):
    r = wt.RECT()
    u32.GetWindowRect(h, ctypes.byref(r))
    ex = u32.GetWindowLongW(h, GWL_EXSTYLE)
    tags = []
    if ex & WS_EX_TOOLWINDOW:
        tags.append("TOOL")
    if ex & WS_EX_APPWINDOW:
        tags.append("APP")
    return {
        "hwnd": h,
        "cls": cls_name(h),
        "title": lv.wtitle(h),
        "w": r.right - r.left,
        "h": r.bottom - r.top,
        "x": r.left,
        "y": r.top,
        "vis": bool(u32.IsWindowVisible(h)),
        "ex": "+".join(tags) or "-",
        "pid": lv.wpid(h),
        "owner": u32.GetWindow(h, 4),      # GW_OWNER
    }


def snapshot(pids):
    rows = []

    def cb(h, _):
        if lv.wpid(h) in pids:
            rows.append(info(h))
        return True
    u32.EnumWindows(EnumProc(cb), 0)
    return rows


def main():
    exe = lv.newest_exe()
    exe_name = os.path.basename(exe).lower()
    env = dict(os.environ)
    env["LMC_CONFIG"] = lv.make_temp_settings()
    print("[EXE]", exe, flush=True)
    proc = subprocess.Popen([exe], close_fds=True, env=env)
    try:
        hwnd = lv.find_window(exe_name, {proc.pid}, title_sub="Build", timeout=90)
        if not hwnd:
            print("[失败] 主窗没出来", flush=True)
            return 1
        u32.ShowWindow(hwnd, 9)
        u32.SetForegroundWindow(hwnd)
        time.sleep(4.0)
        print("[主窗]", lv.win_probe(hwnd), flush=True)

        seen = {}          # hwnd -> info（第一次见到时）
        order = []         # hwnd 首次出现顺序
        repeat = {}        # (cls,title,w,h) -> 出现次数（含销毁后重建）
        proc_hist = []

        def tick(tag):
            pids = lv.pids_of_exe(exe_name) | {proc.pid}
            rows = snapshot(pids)
            for r in rows:
                if r["hwnd"] not in seen:
                    seen[r["hwnd"]] = dict(r, tag=tag, t=round(time.time() - t0, 1))
                    order.append(r["hwnd"])
                    key = (r["cls"], r["title"], r["w"], r["h"])
                    repeat[key] = repeat.get(key, 0) + 1
            n_proc = len(pids)
            if not proc_hist or proc_hist[-1][1] != n_proc:
                proc_hist.append((round(time.time() - t0, 1), n_proc))

        t0 = time.time()
        # 阶段 1：静置
        for _ in range(38):
            tick("idle")
            time.sleep(0.4)
        print("[阶段] 静置 15s 后，窗口数=%d 进程数=%d"
              % (len(snapshot(lv.pids_of_exe(exe_name) | {proc.pid})),
                 len(lv.pids_of_exe(exe_name) | {proc.pid})), flush=True)

        # 阶段 2：进「全部」并滚动（用户实际使用场景）
        lv.click(hwnd, 93, 354)
        for _ in range(25):
            tick("grid")
            time.sleep(0.4)
        # 滚轮是投给「光标下的窗口」的，先把光标挪到海报区正中
        r = wt.RECT()
        u32.GetWindowRect(hwnd, ctypes.byref(r))
        ctypes.windll.user32.SetCursorPos((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        time.sleep(0.6)
        for i in range(30):
            ctypes.windll.user32.mouse_event(0x0800, 0, 0, (-120) & 0xFFFFFFFF, 0)
            tick("scroll")
            time.sleep(0.25)
        for _ in range(50):
            tick("after_scroll")
            time.sleep(0.4)

        # 阶段 3：回首页静置
        lv.click(hwnd, 93, 87)
        for _ in range(25):
            tick("home")
            time.sleep(0.4)

        # ---- 汇总
        print("\n=== 启动后出现过的顶层窗口（按首次出现排序，共 %d 个 hwnd）===" % len(order),
              flush=True)
        for h in order:
            r = seen[h]
            alive = bool(u32.IsWindow(h))
            print("t=%6.1fs %-8s hwnd=%-9d %-28s %5dx%-5d vis=%d ex=%-6s pid=%-6d "
                  "title=%r alive=%d"
                  % (r["t"], r["tag"], h, r["cls"], r["w"], r["h"], r["vis"], r["ex"],
                     r["pid"], r["title"], alive), flush=True)

        print("\n=== 同一签名的窗口出现次数（>1 即「反复冒出」）===", flush=True)
        for k, n in sorted(repeat.items(), key=lambda kv: -kv[1]):
            if n > 1:
                print("  x%-3d %-28s %5dx%-5d title=%r" % (n, k[0], k[2], k[3], k[1]),
                      flush=True)

        print("\n=== 进程数变化（t, 个数）===", flush=True)
        print(" ", proc_hist, flush=True)

        # 给「可疑小窗」留证据图：宽 < 400 且可见的
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        k = 0
        for h in order:
            r = seen[h]
            if not u32.IsWindow(h) or not r["vis"] or r["w"] > 400 or r["w"] < 40:
                continue
            k += 1
            pm = app.primaryScreen().grabWindow(h)
            p = r"C:/Users/zouzu/AppData/Local/Temp/lmc_v217_shots/watch_%02d_%s.png" % (
                k, r["cls"][:18])
            os.makedirs(os.path.dirname(p), exist_ok=True)
            pm.save(p)
            print("[图] %s %dx%d %r" % (p, pm.width(), pm.height(), r["title"]), flush=True)
        return 0
    finally:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                       capture_output=True)
        time.sleep(1.0)
        print("[残留]", sorted(lv.pids_of_exe(exe_name)), flush=True)


if __name__ == "__main__":
    sys.exit(main())
