# -*- coding: utf-8 -*-
"""真机复核「向下滚动会回退」—— 用真实滚轮驱动，读 app.log 里的滚动轨迹取证。

做法：
  1. 复制一份真实 settings.json 到临时目录（`LMC_CONFIG`），不碰用户配置；
  2. 以源码方式启动 `src/main.py`，带 `LMC_DEBUG_SCROLL=1`；
  3. 用真实鼠标（SendInput）点侧栏「全部」，然后**真实滚轮**向下滚；
  4. 复现「切走再切回、立刻滚」的竞态（位置恢复窗口 250ms）；
  5. 杀掉进程，解析 app.log 的 `SCROLL on` / `SCROLL set` 轨迹，找 value 回退。
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
PY = r"C:/Users/zouzu/.workbuddy/binaries/python/envs/default/Scripts/python.exe"
TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_scroll_diag"
LOG = os.path.join(TMP, "driver.log")

u32 = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_ABSOLUTE = 0x8000


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.POINTER(wt.ULONG))]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _U)]


def _send(flags, dx=0, dy=0, data=0):
    inp = INPUT(type=0)
    inp.mi = MOUSEINPUT(dx, dy, data, flags, 0, None)
    u32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def move(x, y):
    u32.SetCursorPos(int(x), int(y))


def click(x, y):
    move(x, y)
    time.sleep(0.05)
    u32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.03)
    u32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def wheel(notches, step_delay=0.06):
    """notches > 0 = 向下滚。一格 = -120。"""
    for _ in range(abs(notches)):
        _send(MOUSEEVENTF_WHEEL, 0, 0, -120 if notches > 0 else 120)
        time.sleep(step_delay)


def log(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write("%.3f %s\n" % (time.time(), msg))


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
    log("launch pid=%d" % p.pid)

    hwnd = None
    for _ in range(120):
        time.sleep(0.5)
        ws = [w for w in find_window("流明盒") if w[0] != 0]
        if ws:
            hwnd = ws[0][0]
            break
    if hwnd is None:
        log("no window")
        p.kill()
        return 1
    time.sleep(2.0)
    u32.SetForegroundWindow(hwnd)
    time.sleep(0.4)
    x0, y0, x1, y1 = rect_of(hwnd)
    log("window %d rect=%s" % (hwnd, (x0, y0, x1, y1)))

    # 侧栏坐标（live_verify 用的同一套：1920x1080 客户区）
    sx, sy = x0 + 93, y0 + 354        # 全部
    gx, gy = x0 + 900, y0 + 600       # 网格中部

    log("PHASE enter_all")
    click(sx, sy)
    time.sleep(1.5)

    log("PHASE scroll_down_30")
    move(gx, gy)
    wheel(30, 0.06)
    time.sleep(1.0)

    log("PHASE scroll_down_30_more")
    wheel(30, 0.06)
    time.sleep(1.0)

    # 竞态：切走再切回，**立刻**开始滚（不等 250ms 恢复窗口结束）
    log("PHASE leave")
    click(x0 + 93, y0 + 87)          # 首页
    time.sleep(0.8)
    log("PHASE reenter_and_scroll_immediately")
    click(sx, sy)
    time.sleep(0.10)                 # 只等 100ms 就开滚（恢复循环还有 ~150ms）
    move(gx, gy)
    wheel(20, 0.05)
    time.sleep(1.0)
    log("PHASE scroll_down_20")
    wheel(20, 0.06)
    time.sleep(1.0)

    log("PHASE end")
    try:
        p.kill()
    except Exception:
        pass
    time.sleep(0.6)

    # ---- 解析 app.log ----
    txt = open(app_log, "r", encoding="utf-8", errors="replace").read()[mark:]
    lines = [l for l in txt.splitlines() if "SCROLL " in l or "GRID " in l]
    print("本次会话滚动日志 %d 行" % len(lines))

    seq = []
    for l in lines:
        if "SCROLL on v=" in l:
            try:
                v = int(l.split("SCROLL on v=")[1].split()[0])
                mx = int(l.split("max=")[1].split()[0])
                body = int(l.split("body=")[1].split()[0])
            except Exception:
                continue
            seq.append((v, mx, body, l))
    print("valueChanged 事件 %d 次" % len(seq))
    back = []
    for i in range(1, len(seq)):
        d = seq[i][0] - seq[i - 1][0]
        if d < -5:
            back.append((i, seq[i - 1][0], seq[i][0], d, seq[i][1], seq[i][2]))
    print("\n=== value 回退事件（向下滚期间出现即为 BUG）===")
    for b in back[:40]:
        print("  #%d  %d -> %d (Δ=%d)  max=%d body=%d" % b)
    if not back:
        print("  无")

    # 打印回退前后的原始日志（带 SCROLL set / GRID 上下文）
    for b in back[:3]:
        i = b[0]
        lo = max(0, i - 6)
        hi = min(len(lines), i + 6)
        print("\n--- 回退 #%d 前后 ---" % i)
        for l in lines[lo:hi]:
            print("   ", l[-150:])

    # 摘要：每个阶段的最终 value / max
    print("\n=== 日志尾部 ===")
    for l in lines[-12:]:
        print("   ", l[-150:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
