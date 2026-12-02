# -*- coding: utf-8 -*-
"""诊断：为什么真机截图拍到的是桌面而不是应用窗口。

一次启动，打印：DPI 感知状态、屏幕度量、全屏抓图尺寸、该 PID 的所有可见窗口
（标题 + rect + 样式位），并存一张全屏图与一张按 rect 裁的图，肉眼对照。
"""
import ctypes
import ctypes.wintypes as wt
import glob
import os
import subprocess
import time

from PIL import ImageGrab

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
OUT = os.path.join(ROOT, "dev", "screenshots")
os.makedirs(OUT, exist_ok=True)

u32 = ctypes.windll.user32
k32 = ctypes.windll.kernel32

try:
    r = ctypes.windll.shcore.SetProcessDpiAwareness(2)
    print("SetProcessDpiAwareness(2) ->", r)
except Exception as e:
    print("SetProcessDpiAwareness failed:", e)

EnumWindowsProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def newest_exe():
    cand = []
    for pat in ("流明盒-v*.exe", "本地影视中心-v*.exe"):
        cand += glob.glob(os.path.join(ROOT, pat))
    return sorted(set(cand), key=os.path.getmtime)[-1]


def pids_of(exe_name):
    raw = subprocess.run(["tasklist", "/fo", "csv", "/nh"],
                         capture_output=True, timeout=15).stdout or b""
    res = set()
    for line in raw.decode("gbk", "replace").splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower() == exe_name.lower() and parts[1].isdigit():
            res.add(int(parts[1]))
    return res


def windows_of(pids):
    out = []

    def cb(h, _l):
        pid = wt.DWORD()
        u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value in pids:
            r = wt.RECT()
            u32.GetWindowRect(h, ctypes.byref(r))
            n = u32.GetWindowTextLengthW(h)
            buf = ctypes.create_unicode_buffer(n + 2)
            u32.GetWindowTextW(h, buf, n + 2)
            cls = ctypes.create_unicode_buffer(256)
            u32.GetClassNameW(h, cls, 256)
            out.append({
                "hwnd": h, "vis": bool(u32.IsWindowVisible(h)),
                "rect": (r.left, r.top, r.right - r.left, r.bottom - r.top),
                "title": buf.value, "cls": cls.value,
                "iconic": bool(u32.IsIconic(h)),
            })
        return True

    u32.EnumWindows(EnumWindowsProc(cb), 0)
    return out


print("SM_CXSCREEN/CYSCREEN:", u32.GetSystemMetrics(0), u32.GetSystemMetrics(1))
print("SM_CXVIRTUALSCREEN/CY:", u32.GetSystemMetrics(78), u32.GetSystemMetrics(79))
try:
    print("GetDpiForSystem:", u32.GetDpiForSystem())
except Exception as e:
    print("GetDpiForSystem n/a", e)

exe = newest_exe()
name = os.path.basename(exe)
print("exe:", name)
before = pids_of(name)
proc = subprocess.Popen([exe], cwd=ROOT)

pids = set()
for _ in range(40):
    time.sleep(0.5)
    pids = pids_of(name) - before
    if pids:
        break
print("pids:", pids)

time.sleep(8.0)
wins = windows_of(pids)
big = [w for w in wins if w["vis"] and w["rect"][2] >= 1200]
print("--- 该 PID 的窗口（按面积倒序）")
for w in sorted(wins, key=lambda x: -x["rect"][2] * x["rect"][3])[:10]:
    print("   vis=%d iconic=%d rect=%s cls=%s title=%r"
          % (w["vis"], w["iconic"], w["rect"], w["cls"], w["title"][:60]))

full = ImageGrab.grab(all_screens=True)
print("full grab size:", full.size)
full.save(os.path.join(OUT, "diag_full.png"))

if big:
    w = big[0]
    u32.ShowWindow(w["hwnd"], 9)
    u32.SetForegroundWindow(w["hwnd"])
    time.sleep(1.5)
    print("target hwnd:", w["hwnd"], "rect:", w["rect"])
    lx, ly, lw, lh = w["rect"]
    part = ImageGrab.grab(bbox=(lx, ly, lx + lw, ly + lh))
    print("part size:", part.size)
    part.save(os.path.join(OUT, "diag_part.png"))

for pid in pids:
    subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, timeout=15)
print("done")
