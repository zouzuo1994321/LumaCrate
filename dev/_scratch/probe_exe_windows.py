# -*- coding: utf-8 -*-
"""真机验收（针对 0152）：切页后**还有没有小窗口**。

0151 的「一堆窗口」是 `polish_combo` 里 `setWindowFlags` 把「窗口化子控件」
（combo 的弹层容器，100×30）重新落成普通顶层窗口。本脚本启动真 exe，来回切几页，
每次切完用 `EnumWindows` 按 pid 列出**可见**窗口，把「宽<260 且 高<140 且无标题」的
当成泄漏证据打印出来（另附全量清单，便于比对）。

⚠ 判据为什么用「可见 + 尺寸」而不是窗口数：Qt 的弹层容器本来就是 parent!=None 的窗口，
   数量统计在修好之后也一样会增长；只有**可见**且**带原生标题栏**的小窗才是缺陷。
"""
import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import tempfile
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
u32 = ctypes.windll.user32

PAGES = [("全部", (93, 354)), ("首页", (93, 87)), ("智能推荐", (93, 198)),
         ("全部", (93, 354)), ("导演库", (93, 428))]


def enum_windows(pid):
    """返回 [(hwnd, visible, label, rect, title)]。"""
    out = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _l):
        p = wt.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value != pid:
            return True
        r = wt.RECT()
        u32.GetWindowRect(hwnd, ctypes.byref(r))
        n = u32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        u32.GetWindowTextW(hwnd, buf, n + 1)
        out.append((hwnd, bool(u32.IsWindowVisible(hwnd)), buf.value,
                    (r.left, r.top, r.right - r.left, r.bottom - r.top)))
        return True

    u32.EnumWindows(cb, 0)
    return out


def enum_all():
    out = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _l):
        p = wt.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        r = wt.RECT()
        u32.GetWindowRect(hwnd, ctypes.byref(r))
        n = u32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        u32.GetWindowTextW(hwnd, buf, n + 1)
        out.append((hwnd, bool(u32.IsWindowVisible(hwnd)), buf.value,
                    (r.left, r.top, r.right - r.left, r.bottom - r.top), p.value))
        return True

    u32.EnumWindows(cb, 0)
    return out


def main_window(pid, timeout=50):
    """⚠ onefile 的 exe：启动的那个进程只是**引导器**，真正的界面在子进程里跑，
    所以不能按 pid 过滤 —— 按标题找（标题带 `(Build …)`，启动画面不带）。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        for hwnd, vis, title, rect, wpid_ in enum_all():
            if vis and "Build" in title and rect[2] > 800:
                return hwnd, wpid_
        time.sleep(0.5)
    return None, None


def click(hwnd, x, y):
    u32.SetForegroundWindow(hwnd)
    time.sleep(0.25)
    u32.SetCursorPos(x, y)
    time.sleep(0.05)
    u32.mouse_event(2, 0, 0, 0, 0)      # left down
    u32.mouse_event(4, 0, 0, 0, 0)      # left up


def report(pid, tag):
    rows = [r for r in enum_windows(pid) if r[1]]
    small = [r for r in rows if r[3][2] < 260 and r[3][3] < 140 and not r[2].strip()]
    print("[%s] 可见窗口 %d 个；可疑小窗 %d 个" % (tag, len(rows), len(small)))
    for h in small:
        print("    ★ 小窗 hwnd=%s title=%r size=%dx%d @(%d,%d)"
              % (h[0], h[2], h[3][2], h[3][3], h[3][0], h[3][1]))
    for h in rows:
        print("      - %-24r %dx%d @(%d,%d)" % (h[2][:22], h[3][2], h[3][3], h[3][0], h[3][1]))
    return len(small)


def main():
    exe = None
    for f in sorted(os.listdir(ROOT)):
        if f.startswith("流明盒-v") and f.endswith(".exe"):
            exe = os.path.join(ROOT, f)
    if not exe:
        print("没找到 exe")
        return 1
    print("[EXE]", exe)
    env = dict(os.environ)
    env["LMC_CONFIG"] = os.path.join(tempfile.mkdtemp(prefix="lmc_probe_win_"), "settings.json")
    proc = subprocess.Popen([exe], close_fds=True, env=env)
    hwnd, pid = main_window(proc.pid)
    if not hwnd:
        print("[失败] 没找到主窗口")
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
        return 1
    print("[窗口] hwnd=%s pid=%s（引导器 pid=%s）" % (hwnd, pid, proc.pid))
    u32.ShowWindow(hwnd, 9)
    u32.SetForegroundWindow(hwnd)
    time.sleep(3.0)

    r = wt.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    ox, oy = r.left + 8, r.top + 31      # frame 偏移 → 客户区原点
    bad = report(pid, "刚启动")
    for name, (x, y) in PAGES:
        click(hwnd, ox + x, oy + y)
        time.sleep(3.2)
        bad += report(pid, "切到 " + name)

    print("\n[结论] 可疑小窗累计 %d 个（应为 0）" % bad)
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    return 0 if bad == 0 else 2


sys.exit(main())
