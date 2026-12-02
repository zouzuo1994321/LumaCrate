# -*- coding: utf-8 -*-
"""真机滚动取证·第三步（可跑通版）：进海报墙 -> 真实滚轮 -> 抓轨迹。

前两版踩的坑（已修）：
  1. `(x0+93, y0+87)` 用的是窗口 rect 原点 → 实际 frame 偏移 (8,31)，点进品牌区触发外链；
     改用 `ClientToScreen` 拿到客户区原点后再加 `live_verify.SIDEBAR` 的坐标。
  2. 窗口被 WorkBuddy 压住 + 启动画面未结束 → 滚轮投给别的窗口，0 条 SCROLL；
     改 `SetWindowPos(HWND_TOPMOST)` + ALT 绕前台锁 + 等 6s。
  3. 启动落在「首页」（列表模式，不走 LazyGrid）→ 必须先点侧栏「全部」进海报墙。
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
TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_scroll_diag2"
SHOT = r"C:/Users/zouzu/AppData/Local/Temp/lmc_shots2"
OUT = r"C:/Users/zouzu/AppData/Local/Temp/diag_scroll3_out.log"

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

# live_verify.SIDEBAR 的客户区坐标（1920x1080）
NAV = {"首页": (93, 87), "最近播放": (93, 124), "我的收藏": (93, 161),
       "智能推荐": (93, 198), "文件夹": (93, 235), "合集": (93, 272),
       "全部": (93, 354), "演员库": (93, 391), "导演库": (93, 428)}
GRID_PT = (900, 620)


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


def print_window(hwnd, w, h, name):
    from PIL import Image
    os.makedirs(SHOT, exist_ok=True)
    hdc = u32.GetWindowDC(hwnd)
    mdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mdc, bmp)
    u32.PrintWindow(hwnd, mdc, 2)
    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.biWidth, bi.biHeight = w, -h
    bi.biPlanes, bi.biBitCount, bi.biCompression = 1, 32, 0
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB") \
         .save(os.path.join(SHOT, name))
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mdc)
    u32.ReleaseDC(hwnd, hdc)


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


def find_main():
    best = None

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _l):
        nonlocal best
        if not u32.IsWindowVisible(hwnd):
            return True
        n = u32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        b = ctypes.create_unicode_buffer(n + 1)
        u32.GetWindowTextW(hwnd, b, n + 1)
        if "流明盒" not in b.value:
            return True
        r = wt.RECT()
        u32.GetWindowRect(hwnd, ctypes.byref(r))
        area = (r.right - r.left) * (r.bottom - r.top)
        if best is None or area > best[0]:
            best = (area, hwnd, r)
        return True

    u32.EnumWindows(cb, 0)
    return best


def bring_front(hwnd):
    u32.ShowWindow(hwnd, 9)
    u32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                     SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW)
    u32.keybd_event(0x12, 0, 0, 0)
    u32.SetForegroundWindow(hwnd)
    u32.keybd_event(0x12, 0, 2, 0)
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

    p = subprocess.Popen([PY, "-u", os.path.join(ROOT, "src", "main.py")],
                         cwd=ROOT, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    best = None
    for _ in range(160):
        time.sleep(0.5)
        best = find_main()
        if best and (best[2].right - best[2].left) >= 1200:
            break
    if not best:
        print("no window")
        p.kill()
        return 1
    _a, hwnd, r = best
    w, h = r.right - r.left, r.bottom - r.top
    bring_front(hwnd)
    time.sleep(6.5)                          # 等启动画面彻底走完

    pt = wt.POINT(0, 0)
    u32.ClientToScreen(hwnd, ctypes.byref(pt))
    cx, cy = pt.x, pt.y
    print("hwnd=%d size=%dx%d client=(%d,%d) fg=%d"
          % (hwnd, w, h, cx, cy, u32.GetForegroundWindow()), flush=True)

    def nav(name):
        dx, dy = NAV[name]
        click(cx + dx, cy + dy)

    def grid_wheel(n, gap=0.06):
        move(cx + GRID_PT[0], cy + GRID_PT[1])
        time.sleep(0.15)
        wheel(n, gap)

    mark = os.path.getsize(app_log) if os.path.exists(app_log) else 0

    print("PHASE enter_all", flush=True)
    nav("全部")
    time.sleep(3.0)
    print_window(hwnd, w, h, "20_all.png")

    print("PHASE scroll_30", flush=True)
    grid_wheel(30, 0.06)
    time.sleep(1.2)
    print_window(hwnd, w, h, "21_s30.png")

    print("PHASE scroll_30_fast", flush=True)
    grid_wheel(30, 0.012)                    # 快速连滚（用户真实手感）
    time.sleep(1.2)
    print_window(hwnd, w, h, "22_s60_fast.png")

    print("PHASE leave_home", flush=True)
    nav("首页")
    time.sleep(1.0)

    print("PHASE reenter_scroll_immediate", flush=True)
    nav("全部")
    time.sleep(0.10)                         # ★ 不等 250ms 恢复窗口结束就滚
    grid_wheel(20, 0.05)
    time.sleep(1.2)
    print_window(hwnd, w, h, "23_reenter_race.png")

    print("PHASE scroll_20_fast", flush=True)
    grid_wheel(20, 0.012)
    time.sleep(1.2)
    print_window(hwnd, w, h, "24_after_fast.png")

    print("PHASE up_then_down", flush=True)
    grid_wheel(-10, 0.05)                    # 反向滚一点（回退到底是不是在反向时统一发生）
    time.sleep(0.8)
    grid_wheel(25, 0.012)
    time.sleep(1.2)
    print_window(hwnd, w, h, "25_updown.png")

    print("PHASE end", flush=True)
    time.sleep(0.3)
    try:
        p.kill()
    except Exception:
        pass
    time.sleep(0.8)

    # ---------- 解析 ----------
    txt = ""
    if os.path.exists(app_log):
        txt = open(app_log, "r", encoding="utf-8", errors="replace").read()[mark:]
    lines = [l for l in txt.splitlines()
             if "SCROLL on v=" in l or "SCROLL set" in l or "SCROLL remember" in l
             or "SCROLL restore" in l]
    print("\n相关日志 %d 行" % len(lines), flush=True)

    seq = []
    for l in lines:
        if "SCROLL on v=" not in l:
            continue
        try:
            v = int(l.split("SCROLL on v=")[1].split()[0])
            mx = int(l.split("max=")[1].split()[0])
            body = int(l.split("body=")[1].split()[0])
            t = float(l.split("t=")[1].split()[0])
        except Exception:
            continue
        seq.append((v, mx, body, t, l))
    print("valueChanged 样本 %d 次" % len(seq), flush=True)
    if seq:
        print("value 范围 %d ~ %d ；max 范围 %d ~ %d"
              % (min(s[0] for s in seq), max(s[0] for s in seq),
                 min(s[1] for s in seq), max(s[1] for s in seq)), flush=True)

    back = []
    for i in range(1, len(seq)):
        d = seq[i][0] - seq[i - 1][0]
        if d <= -5:
            back.append((i, seq[i - 1][0], seq[i][0], d,
                         seq[i][1], seq[i - 1][1], seq[i][3] - seq[i - 1][3]))
    print("\n=== value 回退事件（Δ≤-5）%d 次 ===" % len(back), flush=True)
    for b in back[:60]:
        print("  #%-4d %6d -> %6d (Δ=%5d)  max %d->%d  Δt=%.0fms"
              % (b[0], b[1], b[2], b[3], b[5], b[4], b[6] * 1000), flush=True)

    for b in back[:5]:
        i = b[0]
        print("\n--- 回退 #%d 上下文 ---" % i, flush=True)
        for l in lines[max(0, i - 8):min(len(lines), i + 6)]:
            print("   ", l.split("] ", 1)[-1][:170], flush=True)

    print("\n=== 日志尾部 ===", flush=True)
    for l in lines[-15:]:
        print("   ", l.split("] ", 1)[-1][:170], flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
