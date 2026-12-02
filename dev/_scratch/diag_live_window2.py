# -*- coding: utf-8 -*-
"""诊断 2：等**真正的主窗口**出现（而不是 PyInstaller 的隐藏窗口 / 启动画面）。

打印每次窗口集合变化（含 cls / 可见性 / rect），主窗口出现后再等 5s 让它画完，
然后置前、全屏抓一张、按 rect 裁一张，肉眼对照是否真拍到了应用。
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
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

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


def snap(pids):
    out = []

    def cb(h, _l):
        pid = wt.DWORD()
        u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value in pids and u32.IsWindowVisible(h):
            r = wt.RECT()
            u32.GetWindowRect(h, ctypes.byref(r))
            cls = ctypes.create_unicode_buffer(256)
            u32.GetClassNameW(h, cls, 256)
            out.append((h, (r.left, r.top, r.right - r.left, r.bottom - r.top), cls.value))
        return True

    u32.EnumWindows(EnumWindowsProc(cb), 0)
    out.sort(key=lambda x: -x[1][2] * x[1][3])
    return out


exe = newest_exe()
name = os.path.basename(exe)
print("exe:", name, flush=True)
before = pids_of(name)
t0 = time.time()
proc = subprocess.Popen([exe], cwd=ROOT)

pids = set()
main = None
seen = set()
while time.time() - t0 < 120:
    pids = pids_of(name) - before
    if not pids:
        time.sleep(0.4)
        continue
    ws = snap(pids)
    sig = tuple(ws)
    if sig != seen:
        seen = sig
        print("[%5.1fs] pids=%s wins=%s" % (time.time() - t0, sorted(pids)[:3],
                                            [(w[1], w[2]) for w in ws]), flush=True)
    for h, rc, cls in ws:
        if rc[2] >= 1200 and rc[3] >= 700 and "PyInstaller" not in cls:
            main = (h, rc, cls)
            break
    if main:
        print("[%5.1fs] MAIN hwnd=%s rect=%s cls=%s" % (time.time() - t0, main[0], main[1], main[2]),
              flush=True)
        break
    time.sleep(0.8)

if not main:
    raise SystemExit("120s 内没等到主窗口（w>=1200 h>=700）")

h, rc, cls = main
u32.ShowWindow(h, 9)
u32.SetForegroundWindow(h)
time.sleep(5.0)
print("after 5s wait, rect now:", end=" ")
r = wt.RECT()
u32.GetWindowRect(h, ctypes.byref(r))
print((r.left, r.top, r.right - r.left, r.bottom - r.top), flush=True)

pt = wt.POINT(0, 0)
u32.ClientToScreen(h, ctypes.byref(pt))
print("client origin:", pt.x, pt.y, flush=True)

full = ImageGrab.grab(all_screens=True)
print("full:", full.size)
full.save(os.path.join(OUT, "diag2_full.png"))

lx, ly, lw, lh = r.left, r.top, r.right - r.left, r.bottom - r.top
part = ImageGrab.grab(bbox=(lx, ly, lx + lw, ly + lh))
print("part:", part.size)
part.save(os.path.join(OUT, "diag2_part.png"))

for pid in pids:
    subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, timeout=15)
print("done")
