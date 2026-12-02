# -*- coding: utf-8 -*-
"""真机验收（v2.1.1）：启动打包后的 exe，**真的**在顶栏搜一次「パンスト」，
截图确认标题里的「（N 部）」是 2339 而不是 500。

为什么要单独写：live_verify.py 只点侧边栏，覆盖不到顶栏搜索框。这一版改的正是
搜索取数链路，必须在真机上看到真总数。

实现要点（都是踩过的坑）：
- 这是自绘边框窗口，**合成事件（PostMessage）不够**，键盘必须走 SendInput 真事件；
  `KEYEVENTF_UNICODE` 可以直接送日文假名，不用管输入法组字。
- 先 SetForegroundWindow 再点，否则点击落在别的窗口上。
- 只按「本次启动的 PID」收尾，绝不按进程名批杀（同目录名也有「流明盒」）。
"""
import ctypes
import ctypes.wintypes as wt
import glob
import os
import subprocess
import sys
import time

from PIL import ImageGrab

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SHOT = os.path.join(ROOT, "dev", "screenshots", "v211_live_search.png")
KEYWORD = "パンスト"

u32 = ctypes.windll.user32
k32 = ctypes.windll.kernel32

# ⚠ 必须先把本进程设成 per-monitor DPI aware：否则 GetWindowRect / ClientToScreen /
#   SetCursorPos 拿到的是**被 DPI 虚拟化**的坐标（本机 150% 缩放），
#   而 PIL.ImageGrab 用的是物理像素 → 点歪、截到的也是旁边那几个窗口。
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        u32.SetProcessDPIAware()
    except Exception:
        pass

EnumWindowsProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

ULW = 0x0001 | 0x0002          # SWP_NOSIZE | SWP_NOMOVE


def newest_exe():
    cand = []
    for pat in ("流明盒-v*.exe", "本地影视中心-v*.exe"):
        cand += glob.glob(os.path.join(ROOT, pat))
    cand = sorted(set(cand), key=os.path.getmtime)
    if not cand:
        raise SystemExit("根目录未找到 exe")
    return cand[-1]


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
        if pid.value in pids and u32.IsWindowVisible(h):
            r = wt.RECT()
            u32.GetWindowRect(h, ctypes.byref(r))
            w, hgt = r.right - r.left, r.bottom - r.top
            if w > 400 and hgt > 300:
                out.append((w * hgt, h, (r.left, r.top, w, hgt)))
        return True

    u32.EnumWindows(EnumWindowsProc(cb), 0)
    out.sort(reverse=True)
    return out


def click(x, y):
    u32.SetCursorPos(int(x), int(y))
    time.sleep(0.15)
    u32.mouse_event(0x0002, 0, 0, 0, 0)      # LEFTDOWN
    time.sleep(0.06)
    u32.mouse_event(0x0004, 0, 0, 0, 0)      # LEFTUP


# ---- SendInput（真键盘事件，可直接送 Unicode）----
class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.POINTER(wt.ULONG))]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _U)]


def type_unicode(text):
    ins = (INPUT * (len(text) * 2))()
    i = 0
    for ch in text:
        # down
        ins[i].type = 1
        ins[i].ki.wVk = 0
        ins[i].ki.wScan = ord(ch)
        ins[i].ki.dwFlags = 0x0004                     # KEYEVENTF_UNICODE
        i += 1
        # up
        ins[i].type = 1
        ins[i].ki.wVk = 0
        ins[i].ki.wScan = ord(ch)
        ins[i].ki.dwFlags = 0x0004 | 0x0002            # UNICODE | KEYUP
        i += 1
    u32.SendInput(len(ins), ins, ctypes.sizeof(INPUT))


def press_vk(vk):
    u32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.05)
    u32.keybd_event(vk, 0, 2, 0)


def set_clipboard(text):
    """把文本放进剪贴板（CF_UNICODETEXT）。

    ⚠ 为什么不逐字 SendInput：本机中文输入法处于活动状态时，送进去的假名会被当成
       **组字串（preedit）**，`QLineEdit.text()` 里根本不是你要的那个词（v2.0.14 那次
       就是被这个骗了）。改用「剪贴板 + Ctrl+V」完全绕开输入法。
    """
    CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002
    # ⚠ 必须显式声明指针返回值：ctypes 默认把 restype 当 **32 位 int**，
    #   `GlobalAlloc/GlobalLock` 返回的是 64 位 HANDLE/LPVOID → 被截断成 0，
    #   紧跟着 `memmove` 就写空指针（OSError: access violation writing 0x0）。
    k32.GlobalAlloc.restype = ctypes.c_void_p
    k32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    u32.OpenClipboard.argtypes = [ctypes.c_void_p]
    u32.SetClipboardData.restype = ctypes.c_void_p
    u32.SetClipboardData.argtypes = [wt.UINT, ctypes.c_void_p]
    u32.OpenClipboard(None)
    try:
        u32.EmptyClipboard()
        buf = ctypes.create_unicode_buffer(text)
        n = ctypes.sizeof(buf)
        h = k32.GlobalAlloc(GMEM_MOVEABLE, n)
        p = k32.GlobalLock(h)
        ctypes.memmove(p, buf, n)
        k32.GlobalUnlock(h)
        u32.SetClipboardData(CF_UNICODETEXT, h)
    finally:
        u32.CloseClipboard()


def force_foreground(hwnd):
    """把窗口真正提到最前。

    ⚠ 单靠 `SetForegroundWindow` 会被系统挡掉（调用方不是前台进程时返回 FALSE），
      截图就会拍到「后面那几个窗口」。经典解法是把自己的输入队列**挂到目标线程**上
      再调 SetForegroundWindow，之后解除挂接。返回是否真的成了前台窗口。
    """
    u32.ShowWindow(hwnd, 9)                      # SW_RESTORE
    fg = u32.GetForegroundWindow()
    tid_cur = k32.GetCurrentThreadId()
    tid_fg = u32.GetWindowThreadProcessId(fg, None) if fg else 0
    tid_tgt = u32.GetWindowThreadProcessId(hwnd, None)
    attached = []
    for tid in {tid_fg, tid_tgt}:
        if tid and tid != tid_cur and u32.AttachThreadInput(tid_cur, tid, True):
            attached.append(tid)
    try:
        u32.BringWindowToTop(hwnd)
        u32.SetForegroundWindow(hwnd)
        u32.SetFocus(hwnd)
    finally:
        for tid in attached:
            u32.AttachThreadInput(tid_cur, tid, False)
    time.sleep(0.4)
    return u32.GetForegroundWindow() == hwnd


exe = newest_exe()
name = os.path.basename(exe)
print("exe:", name)
print("screen:", u32.GetSystemMetrics(0), u32.GetSystemMetrics(1))
before = pids_of(name)
proc = subprocess.Popen([exe], cwd=ROOT)
print("launcher pid:", proc.pid)

pids, win = set(), None
# ⚠ 先出来的是**启动画面**（约 440×344），主窗要等它结束才 1920×1080。
#   只按面积取最大还不够 —— 必须在同一轮里等到「宽度 ≥ 1200」的那一个。
for _ in range(80):
    time.sleep(0.5)
    pids = pids_of(name) - before
    if not pids:
        continue
    wins = [w for w in windows_of(pids) if w[2][2] >= 1200]
    if wins:
        _a, win, rect = wins[0]
        break
if win is None:
    raise SystemExit("主窗口未出现")
print("window:", win, rect)

# 置前（重试几次；拿不到前台窗口就直接报错，免得又拍到别的窗口）
ok_fg = False
for _i in range(6):
    ok_fg = force_foreground(win)
    if ok_fg:
        break
print("foreground ok:", ok_fg, "attempt", _i + 1)
if not ok_fg:
    raise SystemExit("无法把窗口置前，放弃（否则截图会是别的窗口）")
lx, ly, lw, lh = rect
# ⚠ 窗口可能是自绘边框：GetWindowRect 的左上角包含边框/标题区，
# 直接加偏移会点歪。用 ClientToScreen(0,0) 拿**客户区原点**再加偏移。
pt = wt.POINT(0, 0)
u32.ClientToScreen(win, ctypes.byref(pt))
cx0, cy0 = pt.x, pt.y
print("client origin:", cx0, cy0)
click(cx0 + 700, cy0 + 26)
time.sleep(0.5)
# 全选（清空原内容）+ 粘贴关键词（走剪贴板，绕开输入法组字）
u32.keybd_event(0x11, 0, 0, 0); press_vk(0x41); u32.keybd_event(0x11, 0, 2, 0)
time.sleep(0.2)
set_clipboard(KEYWORD)
time.sleep(0.2)
u32.keybd_event(0x11, 0, 0, 0); press_vk(0x56); u32.keybd_event(0x11, 0, 2, 0)
time.sleep(0.6)
print("keyword sent:", repr(KEYWORD))
press_vk(0x0D)                          # Enter
# 首屏卡片要等「count(117ms) + 取 60 行 + 查演员/分片 + 布局」都跑完才有；
# 只等 2.5s 时会拍到「共 N 部（仅显示可视区）」还没建卡的中间态。
time.sleep(4.0)
u32.SetCursorPos(cx0 + 700, cy0 + 400)
u32.mouse_event(0x0800, 0, 0, -120, 0)      # 滚一格 → 触发一次 _render
time.sleep(2.0)

img = ImageGrab.grab(bbox=(lx, ly, lx + lw, ly + lh))
img.save(SHOT)
print("saved:", SHOT, img.size)

# 收尾：只杀本次启动出来的 PID
for pid in pids:
    subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                   capture_output=True, timeout=15)
print("done")
