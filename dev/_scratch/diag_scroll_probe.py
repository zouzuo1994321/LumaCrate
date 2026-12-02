# -*- coding: utf-8 -*-
"""真机滚动取证·第一步：启动 -> 截图看真实布局 -> 试真实滚轮 -> 再截图。

上一版 `diag_scroll_live.py` 的两个硬伤（本次修正）：
  1. 点击 (x0+93, y0+87) 落到了侧栏品牌区，触发了「打开链接」外链 —— 坐标是猜的；
  2. 滚轮走 `SendInput` 一条 SCROLL 日志都没产生 —— 改成 `mouse_event`（click 用的它，是通的）。

本轮只做取证：截图落盘 + 打印窗口 rect + 打印 app.log 增量，先定准坐标再跑全流程。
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
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004


def move(x, y):
    u32.SetCursorPos(int(x), int(y))


def click(x, y):
    move(x, y)
    time.sleep(0.08)
    u32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.04)
    u32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def wheel(notches, gap=0.06):
    """notches>0 向下。mouse_event 的 dwData 是 DWORD，负数取 32 位补码。"""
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
        buf = ctypes.create_unicode_buffer(n + 1)
        u32.GetWindowTextW(hwnd, buf, n + 1)
        if substr in buf.value:
            found.append((hwnd, buf.value))
        return True

    u32.EnumWindows(cb, 0)
    return found


def rect_of(hwnd):
    r = wt.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def client_rect(hwnd):
    r = wt.RECT()
    u32.GetClientRect(hwnd, ctypes.byref(r))
    return r.right - r.left, r.bottom - r.top


def grab(x0, y0, x1, y1, name):
    from PIL import ImageGrab
    os.makedirs(SHOT, exist_ok=True)
    p = os.path.join(SHOT, name)
    ImageGrab.grab(bbox=(x0, y0, x1, y1)).save(p)
    print("shot ->", p)
    return p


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

    hwnd = None
    for _ in range(140):
        time.sleep(0.5)
        ws = [w for w in find_window("流明盒") if w[0] != 0]
        if ws:
            hwnd = ws[0][0]
            break
    if hwnd is None:
        print("no window")
        p.kill()
        return 1
    time.sleep(2.5)
    u32.SetForegroundWindow(hwnd)
    time.sleep(0.5)
    x0, y0, x1, y1 = rect_of(hwnd)
    cw, ch = client_rect(hwnd)
    print("hwnd=%d rect=(%d,%d,%d,%d) size=%dx%d client=%dx%d"
          % (hwnd, x0, y0, x1, y1, x1 - x0, y1 - y0, cw, ch))
    # 记录边框偏移：客户区左上角相对窗口 rect 的偏移
    pt = wt.POINT(0, 0)
    u32.ClientToScreen(hwnd, ctypes.byref(pt))
    print("client origin screen = (%d,%d)  => frame=(%d,%d)"
          % (pt.x, pt.y, pt.x - x0, pt.y - y0))

    grab(x0, y0, x1, y1, "01_home.png")

    cx, cy = pt.x, pt.y
    # 客户区坐标系下的候选点（1920x1080 设计值）
    gx, gy = cx + 900, cy + 600
    move(gx, gy)
    time.sleep(0.4)
    grab(x0, y0, x1, y1, "02_moved.png")

    print("wheel 5 down at (%d,%d)" % (gx, gy))
    wheel(5, 0.08)
    time.sleep(1.0)
    grab(x0, y0, x1, y1, "03_wheel5.png")

    print("wheel 5 down again")
    wheel(5, 0.08)
    time.sleep(1.0)
    grab(x0, y0, x1, y1, "04_wheel10.png")

    time.sleep(0.5)
    txt = ""
    if os.path.exists(app_log):
        txt = open(app_log, "r", encoding="utf-8", errors="replace").read()[mark:]
    lines = [l for l in txt.splitlines() if ("SCROLL" in l or "GRID" in l or "打开链接" in l)]
    print("--- app.log 增量相关行 %d ---" % len(lines))
    for l in lines[-30:]:
        print("   ", l[-160:])

    try:
        p.kill()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
