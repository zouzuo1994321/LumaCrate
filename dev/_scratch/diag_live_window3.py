# -*- coding: utf-8 -*-
"""诊断 3：真机抓图的两条路 —— 置顶 + PrintWindow vs ImageGrab。

结论要用数据定：PrintWindow(PW_RENDERFULLCONTENT) 能否拿到 Qt 的完整内容，
以及把窗口设成 HWND_TOPMOST 之后 ImageGrab 是否就拍得到（不再被别的窗口挡）。
"""
import ctypes
import ctypes.wintypes as wt
import glob
import os
import subprocess
import time

from PIL import Image, ImageGrab, ImageStat

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
OUT = os.path.join(ROOT, "dev", "screenshots")
os.makedirs(OUT, exist_ok=True)

u32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
k32 = ctypes.windll.kernel32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

EnumWindowsProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


def print_window(hwnd, w, h):
    hdc = u32.GetWindowDC(hwnd)
    mfc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mfc, bmp)
    ok = u32.PrintWindow(hwnd, mfc, 2)          # PW_RENDERFULLCONTENT
    bi = BITMAPINFO()
    bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.bmiHeader.biWidth = w
    bi.bmiHeader.biHeight = -h                  # 负数 = top-down
    bi.bmiHeader.biPlanes = 1
    bi.bmiHeader.biBitCount = 32
    bi.bmiHeader.biCompression = 0
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mfc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mfc)
    u32.ReleaseDC(hwnd, hdc)
    img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
    return ok, img


def stats(img, tag):
    st = ImageStat.Stat(img.convert("L"))
    print("  %-10s size=%s mean=%.1f stddev=%.1f" % (tag, img.size, st.mean[0], st.stddev[0]))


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


def find_main(pids):
    best = None

    def cb(h, _l):
        nonlocal best
        pid = wt.DWORD()
        u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value in pids and u32.IsWindowVisible(h):
            r = wt.RECT()
            u32.GetWindowRect(h, ctypes.byref(r))
            w, hh = r.right - r.left, r.bottom - r.top
            cls = ctypes.create_unicode_buffer(128)
            u32.GetClassNameW(h, cls, 128)
            if w >= 1200 and hh >= 700 and "PyInstaller" not in cls.value:
                if best is None or w * hh > best[1][2] * best[1][3]:
                    best = (h, (r.left, r.top, w, hh))
        return True

    u32.EnumWindows(EnumWindowsProc(cb), 0)
    return best


exe = newest_exe()
name = os.path.basename(exe)
print("exe:", name, flush=True)
before = pids_of(name)
t0 = time.time()
proc = subprocess.Popen([exe], cwd=ROOT)

pids, main = set(), None
while time.time() - t0 < 120:
    time.sleep(0.6)
    pids = pids_of(name) - before
    if not pids:
        continue
    main = find_main(pids)
    if main:
        break
if not main:
    raise SystemExit("没等到主窗口")
h, (lx, ly, lw, lh) = main
print("[%5.1fs] MAIN hwnd=%s rect=%s" % (time.time() - t0, h, (lx, ly, lw, lh)), flush=True)

# 置顶：HWND_TOPMOST = -1，SWP_NOMOVE(2)|SWP_NOSIZE(1)|SWP_SHOWWINDOW(0x40)
HWND_TOPMOST = wt.HWND(-1)
u32.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
time.sleep(0.6)
print("topmost set; GetForegroundWindow==hwnd:", u32.GetForegroundWindow() == h)

time.sleep(5.0)

ok, pw = print_window(h, lw, lh)
print("PrintWindow ok=%s" % ok)
stats(pw, "PrintWindow")
pw.save(os.path.join(OUT, "diag3_printwindow.png"))

grab = ImageGrab.grab(bbox=(lx, ly, lx + lw, ly + lh))
stats(grab, "ImageGrab")
grab.save(os.path.join(OUT, "diag3_imagegrab.png"))

for pid in pids:
    subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, timeout=15)
print("done")
