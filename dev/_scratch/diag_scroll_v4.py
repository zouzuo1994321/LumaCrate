# -*- coding: utf-8 -*-
"""真机滚动取证·第四步：带「阶段墙钟标记 + 调用栈还原」的完整剧本。

相对 v3 的修正：
  1. `read()[mark:]` 用字节偏移切字符 → 中文下直接切成空串（前三版全栽在这），
     改成 `open(rb).seek(mark).read().decode()`；
  2. 每个 phase 记墙钟时间，回放时按秒对齐 app.log 的秒级时间戳；
  3. 新增「切回来充分等待」阶段 —— 用于单独判定「侧栏切页是否恢复位置」。
"""
import ctypes
import ctypes.wintypes as wt
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
PY = r"C:/Users/zouzu/.workbuddy/binaries/python/envs/default/Scripts/python.exe"
TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_scroll_diag3"
SHOT = r"C:/Users/zouzu/AppData/Local/Temp/lmc_shots3"
REPORT = r"C:/Users/zouzu/AppData/Local/Temp/diag_scroll4_report.log"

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

NAV = {"首页": (93, 87), "最近播放": (93, 124), "我的收藏": (93, 161),
       "智能推荐": (93, 198), "文件夹": (93, 235), "合集": (93, 272),
       "全部": (93, 354), "演员库": (93, 391), "导演库": (93, 428)}
GRID_PT = (900, 620)


class BIH(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


def shot(hwnd, w, h, name):
    from PIL import Image
    os.makedirs(SHOT, exist_ok=True)
    hdc = u32.GetWindowDC(hwnd)
    mdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mdc, bmp)
    u32.PrintWindow(hwnd, mdc, 2)
    bi = BIH()
    bi.biSize = ctypes.sizeof(BIH)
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


def wheel(n, gap=0.06):
    val = (-120 if n > 0 else 120) & 0xFFFFFFFF
    for _ in range(abs(n)):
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
        a = (r.right - r.left) * (r.bottom - r.top)
        if best is None or a > best[0]:
            best = (a, hwnd)
        return True

    u32.EnumWindows(cb, 0)
    return best


def front(hwnd):
    u32.ShowWindow(hwnd, 9)
    u32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                     SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW)
    u32.keybd_event(0x12, 0, 0, 0)
    u32.SetForegroundWindow(hwnd)
    u32.keybd_event(0x12, 0, 2, 0)
    u32.BringWindowToTop(hwnd)


def main():
    rep = open(REPORT, "w", encoding="utf-8")

    def p(*a):
        s = " ".join(str(x) for x in a)
        print(s, flush=True)
        rep.write(s + "\n")
        rep.flush()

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

    proc = subprocess.Popen([PY, "-u", os.path.join(ROOT, "src", "main.py")],
                            cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    best = None
    for _ in range(180):
        time.sleep(0.5)
        best = find_main()
        if best and True:
            r = wt.RECT()
            u32.GetWindowRect(best[1], ctypes.byref(r))
            if (r.right - r.left) >= 1200:
                break
    if not best:
        p("no window")
        proc.kill()
        return 1
    hwnd = best[1]
    r = wt.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    front(hwnd)
    time.sleep(6.5)

    pt = wt.POINT(0, 0)
    u32.ClientToScreen(hwnd, ctypes.byref(pt))
    cx, cy = pt.x, pt.y
    p("hwnd=%d size=%dx%d client=(%d,%d) fg=%d"
      % (hwnd, w, h, cx, cy, u32.GetForegroundWindow()))

    def nav(name):
        dx, dy = NAV[name]
        click(cx + dx, cy + dy)

    def gw(n, gap=0.06):
        move(cx + GRID_PT[0], cy + GRID_PT[1])
        time.sleep(0.15)
        wheel(n, gap)

    base = os.path.getsize(app_log) if os.path.exists(app_log) else 0
    phases = []          # (name, wallclock_start)

    def phase(name):
        phases.append((name, time.time()))
        p("PHASE %-28s @ %s" % (name, time.strftime("%H:%M:%S", time.localtime())))

    phase("enter_all")
    nav("全部")
    time.sleep(3.0)

    phase("scroll_30_slow")
    gw(30, 0.06)
    time.sleep(1.2)
    shot(hwnd, w, h, "40_s30.png")

    phase("scroll_30_fast")
    gw(30, 0.012)
    time.sleep(1.2)
    shot(hwnd, w, h, "41_s60.png")

    phase("leave_to_home")
    nav("首页")
    time.sleep(1.5)

    phase("reenter_wait_1.5s")
    nav("全部")
    time.sleep(1.5)                  # 充分等待：看位置到底有没有被恢复
    shot(hwnd, w, h, "42_reenter_wait.png")

    phase("scroll_20_after_wait")
    gw(20, 0.012)
    time.sleep(1.0)

    phase("leave_to_home2")
    nav("首页")
    time.sleep(0.8)

    phase("reenter_race_0.1s")
    nav("全部")
    time.sleep(0.10)
    gw(20, 0.012)
    time.sleep(1.0)
    shot(hwnd, w, h, "43_race.png")

    phase("scroll_50_fast")
    gw(50, 0.008)
    time.sleep(1.2)
    shot(hwnd, w, h, "44_s110.png")

    phase("end")
    time.sleep(0.4)
    try:
        proc.kill()
    except Exception:
        pass
    time.sleep(1.0)

    # ---------------- 解析（按字节 seek） ----------------
    with open(app_log, "rb") as f:
        f.seek(base)
        txt = f.read().decode("utf-8", "replace")

    pat = re.compile(r"(\d\d:\d\d:\d\d) \[INFO\] SCROLL on v=(-?\d+) max=(\d+) body=(\d+) "
                     r"win=\(([-\d]+), ([-\d]+)\) rl=(-?\d+) rv=(\S+) t=([\d.]+)(.*)$")
    rows = []
    cur = ""
    for line in txt.splitlines():
        if "PHASE" not in line and "SCROLL" not in line and "启用" not in line:
            pass
        m = pat.search(line)
        if m:
            tail = m.group(10)
            row = {"hms": m.group(1), "v": int(m.group(2)), "max": int(m.group(3)),
                   "body": int(m.group(4)), "win": (int(m.group(5)), int(m.group(6))),
                   "rl": int(m.group(7)), "rv": m.group(8), "t": float(m.group(9)),
                   "d": None, "stack": ""}
            dm = re.search(r"d=(-?\d+)", tail)
            if dm:
                row["d"] = int(dm.group(1))
            sm = re.search(r"stack=(\S+)", tail)
            if sm:
                row["stack"] = sm.group(1)
            rows.append(row)

    p("")
    p("SCROLL on 样本 %d ；max 集合 %s ；rl>0 样本 %d"
      % (len(rows), sorted({x["max"] for x in rows}),
         sum(1 for x in rows if x["rl"] > 0)))
    if not rows:
        p("！！没有抓到任何 SCROLL 日志，先确认是否真的滚动了")
        rep.close()
        return 0

    # 按阶段切分（日志只有秒级时间戳，按 phase 的墙钟秒对齐）
    bounds = []
    for i, (nm, ts) in enumerate(phases):
        bounds.append((nm, time.strftime("%H:%M:%S", time.localtime(ts))))
    p("")
    p("=== 各阶段 value 轨迹 ===")
    for i, (nm, hms) in enumerate(bounds):
        nxt = bounds[i + 1][1] if i + 1 < len(bounds) else "99:99:99"
        seg = [x for x in rows if hms <= x["hms"] < nxt]
        if not seg:
            p("  %-28s (无样本)" % nm)
            continue
        vs = [x["v"] for x in seg]
        bad = [x for x in seg if x["d"] is not None and x["d"] < 0]
        p("  %-28s %5d -> %5d  末端=%5d  样本=%3d  回退样本=%d"
          % (nm, vs[0], vs[-1], vs[-1], len(seg), len(bad)))
        for x in bad[:6]:
            p("        ★ %s %d (d=%d) stack=%s"
              % (x["hms"], x["v"], x["d"], x["stack"] or "-"))

    p("")
    p("=== 全部回退样本（d<0，按栈归因）===")
    neg = [x for x in rows if x["d"] is not None and x["d"] < 0]
    if not neg:
        p("  无")
    from collections import Counter
    c = Counter(x["stack"] for x in neg)
    for stack, n in c.most_common():
        p("  %3d 次  stack=%s" % (n, stack or "(空)"))
    for x in neg[:25]:
        p("    %s  v=%d d=%d max=%d win=%s" % (x["hms"], x["v"], x["d"], x["max"], x["win"]))

    p("")
    p("=== 大跳变（|d|>=300）===")
    for x in [y for y in rows if y["d"] is not None and abs(y["d"]) >= 300][:25]:
        p("    %s  v=%d d=%d stack=%s" % (x["hms"], x["v"], x["d"], x["stack"] or "-"))

    p("")
    p("=== remember / restore ===")
    for line in txt.splitlines():
        if "SCROLL remember" in line or "SCROLL restore" in line or "SCROLL set" in line:
            p("   " + line.split("] ", 1)[-1][:190])

    rep.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
