# -*- coding: utf-8 -*-
"""真机验收 0153：点侧栏媒体库 + 打开工具窗并展开一个下拉，全程枚举「可疑小窗」。

判据：可见 + 无标题 + 宽<400 + 高<240（CardCrew 那批是 41~130x32）。
同时每步截一张全屏图，便于肉眼复核。
"""
import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
OUT = r"C:/Users/zouzu/AppData/Local/Temp/v217e"
os.makedirs(OUT, exist_ok=True)
u32 = ctypes.windll.user32
gdi = ctypes.windll.gdi32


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
        cls = ctypes.create_unicode_buffer(256)
        u32.GetClassNameW(hwnd, cls, 256)
        out.append((hwnd, bool(u32.IsWindowVisible(hwnd)), buf.value, cls.value,
                    (r.left, r.top, r.right - r.left, r.bottom - r.top), p.value))
        return True

    u32.EnumWindows(cb, 0)
    return out


def main_window(timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        for hwnd, vis, title, cls, rect, pid in enum_all():
            if vis and "Build" in title and rect[2] > 800:
                return hwnd, pid
        time.sleep(0.5)
    return None, None


def click(hwnd, x, y):
    u32.SetForegroundWindow(hwnd)
    time.sleep(0.3)
    u32.SetCursorPos(x, y)
    time.sleep(0.08)
    u32.mouse_event(2, 0, 0, 0, 0)
    u32.mouse_event(4, 0, 0, 0, 0)


def shot(name):
    """全屏截图（含所有顶层窗口）。"""
    w = u32.GetSystemMetrics(0)
    h = u32.GetSystemMetrics(1)
    hdc = u32.GetDC(0)
    mdc = gdi.CreateCompatibleDC(hdc)
    bmp = gdi.CreateCompatibleBitmap(hdc, w, h)
    gdi.SelectObject(mdc, bmp)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                    ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                    ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                    ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                    ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]

    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.biWidth = w
    bi.biHeight = -h
    bi.biPlanes = 1
    bi.biBitCount = 32
    gdi.BitBlt(mdc, 0, 0, w, h, hdc, 0, 0, 0x00CC0020)
    buf = ctypes.create_string_buffer(w * h * 4)
    got = gdi.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    gdi.DeleteObject(bmp)
    gdi.DeleteDC(mdc)
    u32.ReleaseDC(0, hdc)
    if got != h:
        print("   [shot] GetDIBits 失败 got=%s" % got)
        return
    from PIL import Image
    Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB").save(
        os.path.join(OUT, name))


def report(pid, tag):
    rows = [r for r in enum_all() if r[1] and r[5] == pid]
    small = [r for r in rows if r[4][2] < 400 and r[4][3] < 240 and not r[2].strip()]
    print("[%s] 本进程可见窗口 %d 个；可疑小窗 %d 个" % (tag, len(rows), len(small)))
    for h in small:
        print("    ★ hwnd=%s class=%s size=%dx%d @(%d,%d)"
              % (h[0], h[3], h[4][2], h[4][3], h[4][0], h[4][1]))
    return len(small)


def main():
    exe = os.path.join(ROOT, "流明盒-v2.1.7-2612020153.exe")
    if not os.path.exists(exe):
        print("没找到 0153 exe")
        return 1
    print("[EXE]", exe)
    proc = subprocess.Popen([exe], close_fds=True)
    hwnd, pid = main_window()
    if not hwnd:
        print("[失败] 没找到主窗口")
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
        return 1
    print("[窗口] hwnd=%s pid=%s" % (hwnd, pid))
    u32.ShowWindow(hwnd, 9)
    u32.SetForegroundWindow(hwnd)
    time.sleep(3.5)

    r = wt.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    ox, oy = r.left + 8, r.top + 31
    bad = report(pid, "刚启动")
    shot("00_start.png")

    # 侧栏媒体库：Javlibrary 那一行（视频里在客户区 y≈532）
    for name, (x, y) in [("点 Javlibrary", (93, 532)),
                         ("点 Jav-VR", (93, 569)),
                         ("点 全部", (93, 354)),
                         ("点 智能推荐", (93, 198)),
                         ("点 全部", (93, 354))]:
        click(hwnd, ox + x, oy + y)
        time.sleep(2.6)
        bad += report(pid, name)

    shot("01_after_libs.png")
    print("\n[结论] 可疑小窗累计 %d 个（应为 0）" % bad)
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    return 0 if bad == 0 else 2


sys.exit(main())
