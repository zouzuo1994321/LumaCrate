# -*- coding: utf-8 -*-
"""0161 真机截图：启动后预渲染的「最近播放」「我的收藏」首屏是否已是真图。

流程：启动 → 等 14s（预载入 299 张解完大半）→ 点侧栏「最近播放」→ 抓图
      → 点「我的收藏」→ 抓图 → 收尾。
坐标（客户区，1920×1080）：最近播放 y=122、我的收藏 y=157（`side_zoom.png` 量测）。
"""
import ctypes
import ctypes.wintypes as wt
import glob
import io
import os
import subprocess
import sys
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
OUT = os.path.join(ROOT, "dev", "preview", "v221")
os.makedirs(OUT, exist_ok=True)
LOG = io.open(os.path.join(OUT, "live_0161_pages.log"), "w", encoding="utf-8", buffering=1)


def log(*a):
    s = " ".join(str(x) for x in a)
    LOG.write(s + "\n")
    print(s, flush=True)


u32 = ctypes.windll.user32
u32.SetProcessDPIAware()


def newest_exe():
    cand = []
    for pat in ("流明盒-v*.exe", "本地影视中心-v*.exe"):
        cand += glob.glob(os.path.join(ROOT, pat))
    cand = sorted(set(cand), key=os.path.getmtime)
    return cand[-1] if cand else None


def wtitle(h):
    n = u32.GetWindowTextLengthW(h)
    if n <= 0:
        return ""
    b = ctypes.create_unicode_buffer(n + 1)
    u32.GetWindowTextW(h, b, n + 1)
    return b.value


def wpid(h):
    p = wt.DWORD()
    u32.GetWindowThreadProcessId(h, ctypes.byref(p))
    return p.value


def pids_of_exe(name):
    raw = subprocess.run(["tasklist", "/fo", "csv", "/nh"],
                         capture_output=True, timeout=20).stdout or b""
    res = set()
    for line in raw.decode("gbk", "replace").splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower() == name.lower() and parts[1].isdigit():
            res.add(int(parts[1]))
    return res


def find_window(name, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        pids = pids_of_exe(name)
        if not pids:
            time.sleep(0.6)
            continue
        arr = []

        def cb(h, _):
            if u32.IsWindowVisible(h) and wpid(h) in pids and "Build" in wtitle(h):
                arr.append(h)
            return True

        u32.EnumWindows(ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)(cb), 0)
        for h in arr:
            r = wt.RECT()
            u32.GetWindowRect(h, ctypes.byref(r))
            if r.right - r.left > 1200:
                return h
        time.sleep(0.6)
    return None


def real_click(x, y):
    u32.SetCursorPos(int(x), int(y))
    time.sleep(0.08)
    u32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.06)
    u32.mouse_event(0x0004, 0, 0, 0, 0)


def grab(app, hwnd, name):
    pm = None
    for _ in range(12):
        pm = app.primaryScreen().grabWindow(hwnd)
        if pm.width() > 1:
            break
        time.sleep(0.15)
    if pm is None or pm.width() <= 1:
        log("[警告] 抓图失败:", name)
        return None
    path = os.path.join(OUT, name)
    pm.save(path)
    log("[截图]", name, "%dx%d" % (pm.width(), pm.height()))
    return path


def main():
    exe = newest_exe()
    if not exe:
        log("[失败] 根目录没有 exe")
        return 1
    name = os.path.basename(exe)
    log("[EXE]", name)

    subprocess.Popen([exe], close_fds=True)
    hwnd = find_window(name, 90)
    if not hwnd:
        log("[失败] 没找到主窗口")
        subprocess.run(["taskkill", "/IM", name, "/T", "/F"], capture_output=True)
        return 1
    r = wt.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    log("[窗口] %dx%d 左上=(%d,%d)" % (r.right - r.left, r.bottom - r.top, r.left, r.top))

    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    u32.SetForegroundWindow(hwnd)
    ox, oy = r.left + 8, r.top + 31
    log("[动作] 等 14s 让预载入解码…")
    time.sleep(14.0)

    log("[动作] 点「最近播放」")
    real_click(ox + 40, oy + 122)
    time.sleep(1.2)
    grab(app, hwnd, "g_recent.png")

    log("[动作] 点「我的收藏」")
    real_click(ox + 40, oy + 157)
    time.sleep(1.6)
    grab(app, hwnd, "h_favorites.png")

    subprocess.run(["taskkill", "/IM", name, "/T", "/F"], capture_output=True)
    time.sleep(1.0)
    left = subprocess.run(["tasklist", "/fi", "IMAGENAME eq " + name],
                          capture_output=True).stdout.decode("gbk", "replace")
    log("[清理] 残留进程:", "无" if name.lower() not in left.lower() else "有！")
    return 0


sys.exit(main())
