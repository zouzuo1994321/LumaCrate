# -*- coding: utf-8 -*-
"""0160 真机验收（轻量版）：启动新 exe → 抓主窗截图 → 读 app.log 查未捕获异常 → 清进程。

不做点击自动化（坐标表要求 1920×1080 客户区，本机 2560×1440 不匹配），
所以这里只验「能启动、能画、0 异常、0 残留」；弹层像素由离屏 + Fusion 全链路探针覆盖。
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
OUT = os.path.join(ROOT, "dev", "preview", "v229")
os.makedirs(OUT, exist_ok=True)
LOG = io.open(os.path.join(OUT, "live_0160.log"), "w", encoding="utf-8", buffering=1)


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


def pids_of_exe(exe_name):
    """onefile exe 会 re-exec：真窗口属于**子进程**，所以按镜像名收集全部 pid。"""
    raw = subprocess.run(["tasklist", "/fo", "csv", "/nh"],
                         capture_output=True, timeout=20).stdout or b""
    res = set()
    for line in raw.decode("gbk", "replace").splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower() == exe_name.lower() and parts[1].isdigit():
            res.add(int(parts[1]))
    return res


def find_window(exe_name, timeout=90):
    """每轮重算 pid 集合：onefile 的子进程要过一会儿才出现，开局捕获的 pid 是假的。"""
    end = time.time() + timeout
    last = set()
    while time.time() < end:
        pids = pids_of_exe(exe_name)
        if not pids:
            time.sleep(0.6)
            continue
        last = pids
        arr = []

        def cb(h, _):
            if u32.IsWindowVisible(h) and wpid(h) in pids:
                t = wtitle(h)
                if ("Build" in t) or ("v2." in t) or ("流明盒" in t):
                    arr.append(h)
            return True

        u32.EnumWindows(ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)(cb), 0)
        for h in arr:
            r = wt.RECT()
            u32.GetWindowRect(h, ctypes.byref(r))
            # 主窗远大于启动画面（440x344），用它把两者分开
            if r.right - r.left > 1200 and "Build" in wtitle(h):
                return h
        time.sleep(0.6)
    return None


def main():
    exe = newest_exe()
    if not exe:
        log("[失败] 根目录没有 exe")
        return 1
    name = os.path.basename(exe)
    log("[EXE]", exe, os.path.getsize(exe) // 1024 // 1024, "MB")
    logpath = os.path.join(ROOT, "index_data", "logs", "app.log")
    before = os.path.getsize(logpath) if os.path.exists(logpath) else 0

    proc = subprocess.Popen([exe], close_fds=True)
    hwnd = find_window(name, 90)
    if not hwnd:
        log("[失败] 没找到主窗口，当前 pid=%s" % sorted(pids_of_exe(name)))
        pids = pids_of_exe(name)
        rows = []

        def cb2(h, _):
            if wpid(h) in pids:
                r = wt.RECT()
                u32.GetWindowRect(h, ctypes.byref(r))
                rows.append("  hwnd=%d vis=%s %dx%d title=%r"
                            % (h, bool(u32.IsWindowVisible(h)),
                               r.right - r.left, r.bottom - r.top, wtitle(h)))
            return True

        u32.EnumWindows(ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)(cb2), 0)
        for x in rows:
            log(x)
        subprocess.run(["taskkill", "/IM", name, "/T", "/F"], capture_output=True)
        return 1
    r = wt.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    log("[窗口] hwnd=%d pid=%d %dx%d title=%r"
        % (hwnd, wpid(hwnd), r.right - r.left, r.bottom - r.top, wtitle(hwnd)))

    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    u32.SetForegroundWindow(hwnd)
    time.sleep(3.0)
    pm = None
    for i in range(15):
        pm = app.primaryScreen().grabWindow(hwnd)
        if pm.width() > 1:
            break
        time.sleep(0.5)
    png = os.path.join(OUT, "live_main.png")
    if pm is not None and pm.width() > 1:
        pm.save(png)
        log("[截图]", png, "%dx%d" % (pm.width(), pm.height()))
    else:
        log("[警告] 抓图失败")

    # 日志：只看新增部分
    time.sleep(1.5)
    bad = []
    if os.path.exists(logpath) and os.path.getsize(logpath) > before:
        with io.open(logpath, "r", encoding="utf-8", errors="replace") as f:
            f.seek(before)
            new = f.read()
        n_lines = new.count("\n")
        log("[日志] 本次新增 %d 行" % n_lines)
        for ln in new.splitlines():
            low = ln.lower()
            if ("未捕获" in ln or "traceback" in low
                    or "error" in low or "exception" in low):
                bad.append(ln.strip())
        log("[日志] 异常行 %d" % len(bad))
        for b in bad[:12]:
            log("   !", b)
        # 自检行
        for ln in new.splitlines():
            if "样式自检" in ln:
                log("[自检]", ln.strip())
            if "预渲染" in ln:
                log("[预渲染]", ln.strip())
            if "预载入" in ln:
                log("[预载入]", ln.strip())
    else:
        log("[警告] app.log 没有新增（可能日志被重定向到别处）")

    subprocess.run(["taskkill", "/IM", name, "/T", "/F"], capture_output=True)
    time.sleep(1.0)
    left = subprocess.run(["tasklist", "/fi", "IMAGENAME eq " + name],
                          capture_output=True).stdout.decode("gbk", "replace")
    log("[清理] 残留进程:", "无" if name.lower() not in left.lower() else "有！")
    log("OK" if not bad else "HAS_ERROR")
    return 0


sys.exit(main())
