# -*- coding: utf-8 -*-
"""0161 真机验收：①两页首屏内容是否还雷同  ②互切后滚动位置是否回原位。

做法（全部真实输入，不用 Qt 合成事件）：
  启动 exe（带 `LMC_DEBUG_SCROLL=1`）→ 点「全部」→ 鼠标移到内容区 → 真实滚轮滚一段
  → 抓图 A → 点侧栏「Javlibrary」→ 抓图 B → 点回「全部」→ 抓图 C
  → 比 A/C 是否同一位置，并解析 app.log 里的 SCROLL remember / set。

坐标（客户区 1920×1080，窗口 1936×1119，边框 8 / 标题栏 31）来自
`side_zoom.png` / `side_zoom_low.png` 量测：全部 y=355、Javlibrary y=513。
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
LOG = io.open(os.path.join(OUT, "live_0161_scroll.log"), "w", encoding="utf-8", buffering=1)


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
    u32.SetCursorPos(int(x), int(y))
    time.sleep(0.08)
    u32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.06)
    u32.mouse_event(0x0004, 0, 0, 0, 0)


def real_wheel(times, notches=3, pause=0.05):
    """真实滚轮：`notches` 个 120 单位为一格，向下为负。"""
    for _ in range(times):
        u32.mouse_event(0x0800, 0, 0, -120 * notches, 0)
        time.sleep(pause)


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


def diff_ratio(p1, p2):
    """两图的像素差比例（只用来判断「同一位置」还是「完全换了一批」）。"""
    try:
        from PIL import Image, ImageChops
        a = Image.open(p1).convert("RGB")
        b = Image.open(p2).convert("RGB")
        if a.size != b.size:
            return -1.0
        d = ImageChops.difference(a, b).convert("L")
        hist = d.histogram()
        tot = sum(hist) or 1
        big = sum(hist[32:])          # 差异 > 32 的像素
        return big / float(tot)
    except Exception as e:
        log("[警告] 比对失败：%s" % e)
        return -1.0


def main():
    exe = newest_exe()
    if not exe:
        log("[失败] 根目录没有 exe")
        return 1
    name = os.path.basename(exe)
    log("[EXE]", name, os.path.getsize(exe) // 1024 // 1024, "MB")

    logpath = os.path.join(ROOT, "index_data", "logs", "app.log")
    before = os.path.getsize(logpath) if os.path.exists(logpath) else 0

    env = dict(os.environ)
    env["LMC_DEBUG_SCROLL"] = "1"
    subprocess.Popen([exe], close_fds=True, env=env)
    hwnd = find_window(name, 90)
    if not hwnd:
        log("[失败] 没找到主窗口")
        subprocess.run(["taskkill", "/IM", name, "/T", "/F"], capture_output=True)
        return 1

    r = wt.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    log("[窗口] hwnd=%d %dx%d 左上=(%d,%d) title=%r"
        % (hwnd, r.right - r.left, r.bottom - r.top, r.left, r.top, wtitle(hwnd)))

    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    u32.SetForegroundWindow(hwnd)
    time.sleep(3.0)
    ox, oy = r.left + 8, r.top + 31

    # ---------- ① 两页首屏内容 ----------
    log("[动作] 点「全部」")
    real_click(ox + 40, oy + 355)
    time.sleep(2.2)
    a_all = grab(app, hwnd, "a_all_first.png")

    log("[动作] 点「JavLibrary」")
    real_click(ox + 60, oy + 513)
    time.sleep(2.2)
    b_lib = grab(app, hwnd, "b_lib_first.png")
    d1 = diff_ratio(a_all, b_lib) if (a_all and b_lib) else -1
    log("[①] 全部 vs JavLibrary 首屏像素差 = %.1f%%  %s"
        % (d1 * 100.0, "（不同 ✔）" if d1 > 0.35 else "（仍雷同 ✘）"))

    # ---------- ② 位置记忆 ----------
    log("[动作] 回到「全部」并滚一段")
    real_click(ox + 40, oy + 355)
    time.sleep(1.6)
    u32.SetCursorPos(ox + 900, oy + 520)
    time.sleep(0.2)
    real_wheel(24, notches=3, pause=0.05)
    time.sleep(2.5)
    c_scrolled = grab(app, hwnd, "c_all_scrolled.png")

    log("[动作] 点「JavLibrary」（换页）")
    real_click(ox + 60, oy + 513)
    time.sleep(1.6)
    grab(app, hwnd, "d_lib_page.png")

    log("[动作] 点回「全部」（应回到刚滚到的位置）")
    real_click(ox + 40, oy + 355)
    time.sleep(2.0)
    e_back = grab(app, hwnd, "e_all_back.png")
    d2 = diff_ratio(c_scrolled, e_back) if (c_scrolled and e_back) else -1
    log("[②] 切回「全部」与切走前像素差 = %.1f%%（含封面未解完的干扰）" % (d2 * 100.0))
    # 等封面解完再抓一张 —— 刚切回时占位图会拉高像素差，不是位置问题。
    time.sleep(6.0)
    f_late = grab(app, hwnd, "f_all_back_late.png")
    d3 = diff_ratio(c_scrolled, f_late) if (c_scrolled and f_late) else -1
    log("[②] 封面解完后与切走前像素差 = %.1f%%  %s"
        % (d3 * 100.0, "（回原位 ✔）" if 0 <= d3 < 0.05 else "（位置丢了 ✘）"))

    # ---------- 日志 ----------
    time.sleep(1.0)
    lines = []
    bad = []
    if os.path.exists(logpath) and os.path.getsize(logpath) > before:
        with io.open(logpath, "r", encoding="utf-8", errors="replace") as f:
            f.seek(before)
            new = f.read()
        log("[日志] 新增 %d 行" % new.count("\n"))
        for ln in new.splitlines():
            if "SCROLL" in ln:
                lines.append(ln.strip())
            low = ln.lower()
            if "未捕获" in ln or "traceback" in low or "exception" in low:
                bad.append(ln.strip())
    else:
        log("[警告] app.log 无新增")
    log("[日志] 异常行 %d" % len(bad))
    for b in bad[:8]:
        log("   !", b)

    rem = [x for x in lines if "remember" in x]
    sets = [x for x in lines if "SCROLL set" in x]
    for x in rem[-6:]:
        log("[SCROLL]", x)
    for x in sets[-6:]:
        log("[SCROLL]", x)
    if not lines:
        log("[警告] 没有 SCROLL 行（LMC_DEBUG_SCROLL 没生效？）")

    subprocess.run(["taskkill", "/IM", name, "/T", "/F"], capture_output=True)
    time.sleep(1.0)
    left = subprocess.run(["tasklist", "/fi", "IMAGENAME eq " + name],
                          capture_output=True).stdout.decode("gbk", "replace")
    log("[清理] 残留进程:", "无" if name.lower() not in left.lower() else "有！")
    log("OK" if not bad else "HAS_ERROR")
    return 0


sys.exit(main())
