# -*- coding: utf-8 -*-
"""0160 真机验收（墙面版）：启动 exe → 等预载入解完 → 用**真实鼠标**点侧栏「全部」→ 抓首帧。

为什么单独写一个：
- `live_0160.py` 只验「能启动、0 异常」，截图停在「最近添加」列表，看不见墙面，
  没法回答用户「预载入好像还是没实现」这一条。
- 这里点「全部」用的是 `SetCursorPos` + `mouse_event`（系统级真实输入，不是 Qt 合成
  事件、不是 PostMessage）。用户强调过：这种窗口上的点击必须是真实鼠标。

判据：
1. 点击后 ~0.4s 抓的**首帧**图里，墙面三行都是真海报（不是字母/纯色占位）；
2. 日志里出现 `[预载入] 首屏封面 N 张已排队`；
3. 全程 0 未捕获异常。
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
LOG = io.open(os.path.join(OUT, "live_0160_wall.log"), "w", encoding="utf-8", buffering=1)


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
    raw = subprocess.run(["tasklist", "/fo", "csv", "/nh"],
                         capture_output=True, timeout=20).stdout or b""
    res = set()
    for line in raw.decode("gbk", "replace").splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower() == exe_name.lower() and parts[1].isdigit():
            res.add(int(parts[1]))
    return res


def find_window(exe_name, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        pids = pids_of_exe(exe_name)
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
    """真实鼠标：移过去 → 左键按下 → 抬起。中间给 60ms 让 Qt 收到 enter/hover。"""
    u32.SetCursorPos(int(x), int(y))
    time.sleep(0.08)
    u32.mouse_event(0x0002, 0, 0, 0, 0)      # MOUSEEVENTF_LEFTDOWN
    time.sleep(0.06)
    u32.mouse_event(0x0004, 0, 0, 0, 0)      # MOUSEEVENTF_LEFTUP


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
    log("[EXE]", name, os.path.getsize(exe) // 1024 // 1024, "MB")

    logpath = os.path.join(ROOT, "index_data", "logs", "app.log")
    before = os.path.getsize(logpath) if os.path.exists(logpath) else 0

    subprocess.Popen([exe], close_fds=True)
    hwnd = find_window(name, 90)
    if not hwnd:
        log("[失败] 没找到主窗口")
        subprocess.run(["taskkill", "/IM", name, "/T", "/F"], capture_output=True)
        return 1

    r = wt.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    ww, wh = r.right - r.left, r.bottom - r.top
    log("[窗口] hwnd=%d %dx%d 左上=(%d,%d) title=%r"
        % (hwnd, ww, wh, r.left, r.top, wtitle(hwnd)))

    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    u32.SetForegroundWindow(hwnd)
    time.sleep(2.5)
    grab(app, hwnd, "wall_before_click.png")

    # 客户区 1920x1080 与窗口 1936x1119 的偏移：左右各 8、标题栏 31
    ox = r.left + 8
    oy = r.top + 31
    # 侧栏「全部」：客户区 (40, 355)。
    # ⚠ 别照「行距 36」硬推：`分类` 是**分组标题**（不可点，和上一项只隔 30px），
    #   所以「全部」比推算值低 ~19px；点 336 会正好落在「分类」上，页面纹丝不动。
    #   真值来自 `side_zoom.png`：放大图 y≈884 → 60 + 884/3 ≈ 355。
    tx, ty = ox + 40, oy + 355
    log("[动作] 等待预载入解码（9s）…")
    time.sleep(9.0)
    log("[动作] 真实鼠标点击「全部」 client=(40,355) screen=(%d,%d)" % (tx, ty))
    real_click(tx, ty)

    time.sleep(0.4)
    grab(app, hwnd, "wall_firstframe.png")      # 首帧：封面该已经在缓存里
    time.sleep(2.6)
    grab(app, hwnd, "wall_settled.png")         # 落定图

    # 日志
    time.sleep(1.0)
    bad, keys = [], []
    if os.path.exists(logpath) and os.path.getsize(logpath) > before:
        with io.open(logpath, "r", encoding="utf-8", errors="replace") as f:
            f.seek(before)
            new = f.read()
        log("[日志] 新增 %d 行" % new.count("\n"))
        for ln in new.splitlines():
            low = ln.lower()
            if "未捕获" in ln or "traceback" in low or "exception" in low or " error" in low:
                bad.append(ln.strip())
            if ("预载入" in ln) or ("预渲染" in ln) or ("封面" in ln):
                keys.append(ln.strip())
    else:
        log("[警告] app.log 无新增")

    log("[日志] 异常行 %d" % len(bad))
    for b in bad[:10]:
        log("   !", b)
    for k in keys[:12]:
        log("[关键]", k)

    subprocess.run(["taskkill", "/IM", name, "/T", "/F"], capture_output=True)
    time.sleep(1.0)
    left = subprocess.run(["tasklist", "/fi", "IMAGENAME eq " + name],
                          capture_output=True).stdout.decode("gbk", "replace")
    log("[清理] 残留进程:", "无" if name.lower() not in left.lower() else "有！")
    log("OK" if not bad else "HAS_ERROR")
    return 0


sys.exit(main())
