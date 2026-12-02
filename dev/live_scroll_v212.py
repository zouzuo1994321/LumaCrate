# -*- coding: utf-8 -*-
"""真机验收（v2.1.2）：启动打包后的 exe，**真的**滚一段 → 双击一行进详情 → 点 ← 返回，
用像素相似度判断「回到原来那一屏」。

为什么要单独写：`live_verify.py` 只点侧边栏，覆盖不到「滚动位置记忆」（反馈 30-1）。
离屏脚本 `dev/_scratch/probe_scroll_fix.py` 直接读 `scrollbar.value()`，但打包后的真机
还多几层：真实滚轮、真实渲染节拍、**首页其实是列表视图（QTableWidget）而不是海报墙**。
最后这一条就是本脚本第一次跑出来才发现的（`_remember_scroll` 在首页上是空转）。

抓图为什么用 PrintWindow：本机同时开着别的窗口，`SetForegroundWindow` 会被系统挡回来，
`ImageGrab` 拍到的是压在应用上面的窗口（第一次跑就是这么拍到一堆微信截图的）。
`PrintWindow(PW_RENDERFULLCONTENT)` 直接问窗口要内容，不受遮挡影响。

判据（三分类，避免「点歪了」被误判成「没记住」）：只裁**表格文字区**在原分辨率下算
平均绝对差（MAD）。真机实测：同一屏 **2.4**、不同位置 **12.0**、详情页 **47.8**，5 倍余量。
- MAD(B,A) ≤ 4   → 返回后与离开前是同一屏  → **OK_POSITION_RESTORED**
- MAD(B,D) ≤ 4   → 还在详情页（← 没点中）  → **UNDECIDED_BACK_NOT_CLICKED**
- MAD(B,S0) ≤ 4  → 回到了顶部（老行为）     → **FAIL_BACK_TO_TOP**
⚠ 别再用 64×36 灰度余弦判这类页面：文字列表缩到那个尺寸后「同一屏」只给 0.15、
  「第 90 行 vs 首屏」反倒给 0.97，直接把通过判成失败（本脚本第一版就这么翻了车）。
"""
import ctypes
import ctypes.wintypes as wt
import glob
import os
import subprocess
import time

from PIL import Image, ImageGrab, ImageStat

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SHOT_DIR = os.path.join(ROOT, "dev", "screenshots")
os.makedirs(SHOT_DIR, exist_ok=True)

u32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
k32 = ctypes.windll.kernel32

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        u32.SetProcessDPIAware()
    except Exception:
        pass

EnumWindowsProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


# ---------------- 抓图：PrintWindow（不怕遮挡） ----------------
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
    u32.PrintWindow(hwnd, mfc, 2)               # PW_RENDERFULLCONTENT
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
    return Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")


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


def click(x, y, n=1, gap=0.08):
    """n=2 就是真的双击（两次左键，间隔 < 系统双击时限）。"""
    u32.SetCursorPos(int(x), int(y))
    time.sleep(0.2)
    for _ in range(n):
        u32.mouse_event(0x0002, 0, 0, 0, 0)
        time.sleep(0.05)
        u32.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(gap)


def wheel(notches, step=0.06):
    """负 = 向下滚。中间小睡，模拟「人快速拨滚轮」而不是一次灌进去。"""
    for _ in range(notches):
        u32.mouse_event(0x0800, 0, 0, -120, 0)
        time.sleep(step)


def force_foreground(hwnd):
    u32.ShowWindow(hwnd, 9)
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


# ---------------- 像素相似度 ----------------
# ⚠ 判定指标踩过坑：一开始用 64×36 灰度 z-score 余弦（当年判海报墙录屏用的那套），
#   结果「同一屏」只给 0.15、「列表第 90 行 vs 首屏」反而给 0.97 —— 文字列表缩到
#   64×36 后结构长得一模一样，指标把**通过**判成了失败，比 bug 本身更费时间。
#   改：只裁**表格文字区**（去掉侧栏/顶栏/右侧详情）在**原分辨率**下算平均绝对差。
#   真机实测：同一屏 2.4，不同位置 12.0，详情页 47.8 —— 5 倍余量。
BOX = (120, 270, 980, 1050)


def crop_table(img):
    try:
        return img.convert("L").crop(BOX)
    except Exception:
        return img.convert("L")


def mad(a, b):
    ca, cb = crop_table(a), crop_table(b)
    da = list(ca.getdata())
    db = list(cb.getdata())
    n = min(len(da), len(db)) or 1
    return sum(abs(da[i] - db[i]) for i in range(n)) / float(n)


SAME_MAX = 4.0          # ≤ 这个值算「同一屏」
DIFF_MIN = 8.0          # ≥ 这个值算「换了位置」


exe = newest_exe()
name = os.path.basename(exe)
print("exe:", name, flush=True)
before = pids_of(name)
# LMC_DEBUG_SCROLL=1：让 exe 把「记住了什么 / 恢复成没成」写进它自己的 app.log，
# 真机没有控制台，位置记忆这种跨页状态只能靠日志取证（默认关闭，零开销）。
env = dict(os.environ)
env["LMC_DEBUG_SCROLL"] = "1"
proc = subprocess.Popen([exe], cwd=ROOT, env=env)
print("launcher pid:", proc.pid, flush=True)

pids, main = set(), None
t0 = time.time()
while time.time() - t0 < 120:
    time.sleep(0.6)
    pids = pids_of(name) - before
    if not pids:
        continue
    main = find_main(pids)
    if main:
        break
if main is None:
    raise SystemExit("120s 内没等到主窗口")
hwnd, (lx, ly, lw, lh) = main
print("[%5.1fs] MAIN hwnd=%s rect=%s" % (time.time() - t0, hwnd, (lx, ly, lw, lh)), flush=True)

# 置顶：别的窗口（微信 / 编辑器）会盖在应用上，点击就落空了
u32.SetWindowPos(hwnd, wt.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
ok_fg = False
for _i in range(6):
    ok_fg = force_foreground(hwnd)
    if ok_fg:
        break
print("topmost set; foreground ok:", ok_fg, "attempt", _i + 1, flush=True)

pt = wt.POINT(0, 0)
u32.ClientToScreen(hwnd, ctypes.byref(pt))
cx0, cy0 = pt.x, pt.y
print("client origin:", cx0, cy0, flush=True)

time.sleep(8.0)                    # 真机要读网络盘上的索引，首屏卡片/行才建得出来


def shot(tag):
    img = print_window(hwnd, lw, lh)
    path = os.path.join(SHOT_DIR, "v212_live_%s.png" % tag)
    img.save(path)
    st = ImageStat.Stat(img.convert("L"))
    print("shot %s  mean=%.1f stddev=%.1f  -> %s" % (tag, st.mean[0], st.stddev[0], path),
          flush=True)
    return img


S0 = shot("s0")
u32.SetCursorPos(cx0 + 400, cy0 + 450)      # 光标停在列表行上，滚轮才会滚这张表
time.sleep(0.3)

# ---- 真滚轮：快速连拨 30 格 ----
wheel(30, 0.06)
time.sleep(3.0)                             # 等渲染补完 / 停手后的预取回填
A = shot("a")

# ---- 双击一行进详情（首页是列表视图：单击只是选中，双击才 push 详情页）----
click(cx0 + 400, cy0 + 450, n=2)
time.sleep(5.0)
D = shot("d")

# ---- 点 ← 返回：顶栏最左侧那对箭头，侧栏 186 + 边距 12 + 半宽 18 ----
BACK = (cx0 + 186 + 12 + 18, cy0 + 8 + 15)
click(*BACK)
time.sleep(4.5)
B = shot("b")

m_ba, m_bs0, m_bd, m_as0 = mad(B, A), mad(B, S0), mad(B, D), mad(A, S0)
print("MAD(B,A)  = %6.2f   # 返回后 vs 离开前（≤%.0f 即同一屏）" % (m_ba, SAME_MAX))
print("MAD(B,S0) = %6.2f   # 返回后 vs 首屏（≤%.0f = 掉回顶部，老行为）" % (m_bs0, SAME_MAX))
print("MAD(B,D)  = %6.2f   # 返回后 vs 详情（≤%.0f = ← 没点中）" % (m_bd, SAME_MAX))
print("MAD(A,S0) = %6.2f   # 离开前 vs 首屏（≥%.0f 才说明真滚动了）" % (m_as0, DIFF_MIN))

if m_bd <= SAME_MAX:
    verdict = "UNDECIDED_BACK_NOT_CLICKED"
elif m_ba <= SAME_MAX and m_ba < m_bs0:
    verdict = "OK_POSITION_RESTORED"
elif m_bs0 <= SAME_MAX and m_as0 >= DIFF_MIN:
    verdict = "FAIL_BACK_TO_TOP"
else:
    verdict = "UNDECIDED"
print("verdict:", verdict)
print("back click at:", BACK)

for pid in pids:
    subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                   capture_output=True, timeout=15)
print("done")
