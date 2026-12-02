# -*- coding: utf-8 -*-
"""最小复现：从「全部」切到「媒体库」时不停冒出来的无标题小窗是什么。

用户答复：弹窗发生在「从全部切换到媒体库」时；任务栏里「看不清 / 只有图标」→ 说明那些
窗口没有标题（Qt::Popup / ToolTip / 未 setWindowTitle 的顶层 widget 都是这样）。

探针只做两件事：
1. 点「全部」→ 等 6s → 点媒体库行 → 盯 12s，每 0.35s 枚举一次；
2. 把**新出现的 hwnd** 连同类名 / owner / 尺寸 / ex 样式打印出来 —— 类名能直接指认来源
   （`...QWindowPopupWindow` = 下拉弹层、`...QWindowToolTip` = 悬停卡、`QWidget` = 野控件）。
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

OUT = r"C:/Users/zouzu/AppData/Local/Temp/diag_lib_switch.log"
sys.stdout = sys.stderr = open(OUT, "w", encoding="utf-8")
if os.path.exists(_LV_LOG + ".bak"):
    shutil.move(_LV_LOG + ".bak", _LV_LOG)

u32 = ctypes.windll.user32
u32.GetClassNameW.argtypes = [wt.HWND, ctypes.c_wchar_p, ctypes.c_int]
u32.GetWindowLongW.restype = ctypes.c_long
EnumProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def cls(h):
    b = ctypes.create_unicode_buffer(256)
    u32.GetClassNameW(h, b, 256)
    return b.value


def snapshot(pids):
    rows = []

    def cb(h, _):
        pid = wt.DWORD()
        u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value in pids:
            r = wt.RECT()
            u32.GetWindowRect(h, ctypes.byref(r))
            ex = u32.GetWindowLongW(h, -20)
            rows.append((h, cls(h), lv.wtitle(h), r.right - r.left, r.bottom - r.top,
                         r.left, r.top, bool(u32.IsWindowVisible(h)),
                         bool(u32.IsIconic(h)), ex, u32.GetWindow(h, 4)))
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
        time.sleep(4.5)
        print("[主窗]", lv.win_probe(hwnd), flush=True)

        seen = {}
        order = []
        appears = {}

        def tick(tag):
            pids = lv.pids_of_exe(exe_name) | {proc.pid}
            for r in snapshot(pids):
                h = r[0]
                appears[r[1:6]] = appears.get(r[1:6], 0) + 1
                if h not in seen:
                    seen[h] = dict(tag=tag, cls=r[1], title=r[2], w=r[3], h=r[4],
                                   x=r[5], y=r[6], vis=r[7], ico=r[8], ex=r[9],
                                   owner=r[10], t=round(time.time() - t0, 2))
                    order.append(h)

        t0 = time.time()
        for _ in range(6):
            tick("boot")
            time.sleep(0.35)
        base = set(order)
        print("[基线] 已有窗口 %d 个" % len(base), flush=True)

        lv.click(hwnd, 93, 354)          # 全部
        for _ in range(18):
            tick("all")
            time.sleep(0.35)
        print("[阶段] 已在「全部」，窗口数=%d" % len(order), flush=True)

        # 媒体库行（侧栏媒体库组下面第一行）
        for y in (510, 471, 549):
            lv.click(hwnd, 93, y)
            for _ in range(40):
                tick("lib_y%d" % y)
                time.sleep(0.35)
            print("[阶段] 点 y=%d 后，窗口数=%d" % (y, len(order)), flush=True)
            time.sleep(1.0)

        # 再反复来回切，抓「反复重现」
        for i in range(4):
            lv.click(hwnd, 93, 354)
            time.sleep(1.2)
            lv.click(hwnd, 93, 510)
            for _ in range(12):
                tick("pingpong%d" % i)
                time.sleep(0.35)

        print("\n=== 本次运行看到的所有窗口（按首次出现）===", flush=True)
        for h in order:
            r = seen[h]
            new = "" if h in base else "  <== 基线之后新增"
            print("t=%6.2f %-10s hwnd=%-9d %-32s %4dx%-4d at(%d,%d) vis=%d ico=%d "
                  "ex=0x%08X owner=%-8d %r%s"
                  % (r["t"], r["tag"], h, r["cls"], r["w"], r["h"], r["x"], r["y"],
                     r["vis"], r["ico"], r["ex"] & 0xFFFFFFFF, r["owner"],
                     r["title"], new), flush=True)

        print("\n=== 反复出现（同签名出现次数 >1）===", flush=True)
        for k, n in sorted(appears.items(), key=lambda kv: -kv[1]):
            if n > 1:
                print("  x%-4d %-32s %4dx%-4d vis=%d ico=%d ex=0x%08X %r"
                      % (n, k[0], k[1], k[2], k[3], k[4], k[5] & 0xFFFFFFFF, k[6]),
                      flush=True)

        # 给新增小窗留图
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        os.makedirs(r"C:/Users/zouzu/AppData/Local/Temp/lmc_v217_shots", exist_ok=True)
        k = 0
        for h in order:
            r = seen[h]
            if h in base or not u32.IsWindow(h) or r["w"] < 20 or r["w"] > 500:
                continue
            k += 1
            pm = app.primaryScreen().grabWindow(h)
            p = (r"C:/Users/zouzu/AppData/Local/Temp/lmc_v217_shots/lib_%02d_%s.png"
                 % (k, r["cls"][:16]))
            pm.save(p)
            print("[图] %s %dx%d %r" % (p, pm.width(), pm.height(), r["title"]), flush=True)
        return 0
    finally:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
        time.sleep(1.0)
        print("[残留]", sorted(lv.pids_of_exe(exe_name)), flush=True)


if __name__ == "__main__":
    sys.exit(main())
