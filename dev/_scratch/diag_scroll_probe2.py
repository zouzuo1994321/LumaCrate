# -*- coding: utf-8 -*-
"""真机滚动取证·第二步：修好「前台/遮挡/坐标」三件事后重试。

前一次失败根因：
  A. 窗口不在前台（WorkBuddy 压在上面，启动画面还在 82%）→ 滚轮全投给别的窗口，0 条 SCROLL；
  B. 用窗口 rect 的 (x0,y0) 当客户区原点 → 实际 frame 偏移 (8,31)，点进了侧栏品牌区触发外链；
  C. ImageGrab 抓的是桌面（会被遮挡）→ 改用 PrintWindow(PW_RENDERFULLCONTENT)。

本轮目标：拿到「滚轮真生效」的证据（app.log 出现 SCROLL on 行 + 截图内容下移）。
"""
import ctypes
import ctypes.wintypes as wt
import os
import shutil
import subprocess
import sys
import time

ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
PY = r"C:/Users/zouzu/.workbuddy/binaries/python/envs/default/Scripts/python.exe"
TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_scroll_probe"
SHOT = r"C:/Users/zouzu/AppData/Local/Temp/lmc_shots"

u32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
HWND_TOPMOST = -1
SWP_NOSIZE, SWP_NOMOVE, SWP_SHOWWINDOW = 0x0001, 0x0002, 0x0040


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


def print_window(hwnd, w, h, name):
    """从窗口自身抓像素：不受其它窗口遮挡影响。"""
    from PIL import Image
    os.makedirs(SHOT, exist_ok=True)
    hdc = u32.GetWindowDC(hwnd)
    mdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mdc, bmp)
    u32.PrintWindow(hwnd, mdc, 2)          # PW_RENDERFULLCONTENT
    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.biWidth = w
    bi.biHeight = -h                        # 负数 = 自上而下
    bi.biPlanes = 1
    bi.biBitCount = 32
    bi.biCompression = 0
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
    p = os.path.join(SHOT, name)
    img.save(p)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mdc)
    u32.ReleaseDC(hwnd, hdc)
    return p


def move(x, y):
    u32.SetCursorPos(int(x), int(y))


def click(x, y):
    move(x, y)
    time.sleep(0.08)
    u32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.04)
    u32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def wheel(notches, gap=0.06):
    val = (-120 if notches > 0 else 120) & 0xFFFFFFFF
    for _ in range(abs(notches)):
        u32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, val, 0)
        time.sleep(gap)


def find_window(substr):
    found = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _l):
        if not u32.IsWindowVisible(hwnd):
            return True
        n = u32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        b = ctypes.create_unicode_buffer(n + 1)
        u32.GetWindowTextW(hwnd, b, n + 1)
        if substr in b.value:
            found.append((hwnd, b.value))
        return True

    u32.EnumWindows(cb, 0)
    return found


def bring_front(hwnd):
    u32.ShowWindow(hwnd, 9)                 # SW_RESTORE
    u32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                     SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW)
    u32.keybd_event(0x12, 0, 0, 0)          # ALT down（绕前台锁）
    u32.SetForegroundWindow(hwnd)
    u32.keybd_event(0x12, 0, 2, 0)          # ALT up
    u32.BringWindowToTop(hwnd)


def main():
    if os.path.isdir(TMP):
        shutil.rmtree(TMP, ignore_errors=True)
    os.makedirs(TMP, exist_ok=True)
    cfg = os.path.join(TMP, "settings.json")
    shutil.copyfile(os.path.join(ROOT, "settings.json"), cfg)

    env = dict(os.environ)
    env["LMC_CONFIG"] = cfg
    env["LMC_DEBUG_SCROLL"] = "1"
    env["PYTHONUNBUFFERED"] = "1"

    app_log = os.path.join(ROOT, "index_data", "logs", "app.log")
    mark = os.path.getsize(app_log) if os.path.exists(app_log) else 0

    p = subprocess.Popen([PY, "-u", os.path.join(ROOT, "src", "main.py")],
                         cwd=ROOT, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # 注意：启动画面的标题也叫「流明盒」（440x344）→ 必须挑面积最大的那个才是主窗
    hwnd = None
    for _ in range(140):
        time.sleep(0.5)
        best = None
        for hw, _t in find_window("流明盒"):
            if not hw:
                continue
            rr = wt.RECT()
            u32.GetWindowRect(hw, ctypes.byref(rr))
            area = (rr.right - rr.left) * (rr.bottom - rr.top)
            if best is None or area > best[0]:
                best = (area, hw, rr)
        if best and best[1] and (best[2].right - best[2].left) >= 1200:
            hwnd = best[1]
            break
    if hwnd is None:
        print("no window")
        p.kill()
        return 1

    r = wt.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    print("hwnd=%d rect=(%d,%d,%d,%d) %dx%d" % (hwnd, r.left, r.top, r.right, r.bottom, w, h))

    bring_front(hwnd)
    time.sleep(6.0)                          # 等启动画面彻底淡出

    pt = wt.POINT(0, 0)
    u32.ClientToScreen(hwnd, ctypes.byref(pt))
    cx, cy = pt.x, pt.y
    print("client origin=(%d,%d) foreground=%d" % (cx, cy, u32.GetForegroundWindow()))

    print(print_window(hwnd, w, h, "10_boot_done.png"))

    gx, gy = cx + 940, cy + 620
    move(gx, gy)
    time.sleep(0.5)
    wheel(5, 0.08)
    time.sleep(1.2)
    print(print_window(hwnd, w, h, "11_after_wheel5.png"))

    wheel(5, 0.08)
    time.sleep(1.2)
    print(print_window(hwnd, w, h, "12_after_wheel10.png"))

    txt = ""
    if os.path.exists(app_log):
        txt = open(app_log, "r", encoding="utf-8", errors="replace").read()[mark:]
    lines = [l for l in txt.splitlines() if ("SCROLL" in l or "GRID" in l or "打开链接" in l)]
    print("--- app.log 相关行 %d ---" % len(lines))
    for l in lines[-30:]:
        print("   ", l[-160:])

    try:
        p.kill()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
