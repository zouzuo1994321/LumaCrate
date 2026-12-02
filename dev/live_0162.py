# -*- coding: utf-8 -*-
"""0162（v2.2.1）真机验收：合集布局 + 关于页版本检测。

做四件事，全部在**真 exe** 上：
  1. 启动后读 `index_data/logs/app.log`：要见到「[版本检测] 已排程：启动查一次，
     之后每 60 分钟一次」，且**没有**「未捕获异常」。
  2. 点「关于」→ 整屏抓图，确认版本条真的画出来（状态点 / 文案 / 时间 / 按钮），
     再按 ESC 关掉；顺便验 `index_data/update_cache.json` 真被写出来（联网链路通）。
  3. 点侧栏「文件夹」抓图，点「合集」抓图 —— 对比两页的列数与间距。
  4. 收尾杀进程，报告残留。

坐标（客户区，来源 = 离屏同尺寸量测，与真机实测差 ≤2px）：
  关于 (1879, 25) ｜ 文件夹 (92, 234) ｜ 合集 (92, 271)
"""
import ctypes
import ctypes.wintypes as wt
import glob
import io
import json
import os
import subprocess
import sys
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
OUT = os.path.join(ROOT, "dev", "preview", "v221")
os.makedirs(OUT, exist_ok=True)
LOG = io.open(os.path.join(OUT, "live_0162.log"), "w", encoding="utf-8", buffering=1)


def log(*a):
    s = " ".join(str(x) for x in a)
    LOG.write(s + "\n")
    print(s, flush=True)


u32 = ctypes.windll.user32
u32.SetProcessDPIAware()

# 客户区坐标（离屏 MainWindow 1920×1080 量测）
P_ABOUT = (1879, 25)
P_FOLDERS = (92, 234)
P_COLLECTIONS = (92, 271)


def newest_exe():
    cand = []
    for pat in ("流明盒-v*.exe", "本地影视中心-v*.exe"):
        cand += glob.glob(os.path.join(ROOT, pat))
    cand = sorted(set(cand), key=os.path.getmtime)
    return cand[-1] if cand else None


def wtitle(h):
    n = u32.GetWindowTextLengthW(h)
    if n <= 0:
        return ""
    b = ctypes.create_unicode_buffer(n + 1)
    u32.GetWindowTextW(h, b, n + 1)
    return b.value


def wpid(h):
    p = wt.DWORD()
    u32.GetWindowThreadProcessId(h, ctypes.byref(p))
    return p.value


def pids_of_exe(name):
    raw = subprocess.run(["tasklist", "/fo", "csv", "/nh"],
                         capture_output=True, timeout=20).stdout or b""
    res = set()
    for line in raw.decode("gbk", "replace").splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower() == name.lower() and parts[1].isdigit():
            res.add(int(parts[1]))
    return res


def enum_windows(pids, key=None, min_w=0):
    arr = []

    def cb(h, _):
        if u32.IsWindowVisible(h) and wpid(h) in pids:
            t = wtitle(h)
            if key is None or key in t:
                r = wt.RECT()
                u32.GetWindowRect(h, ctypes.byref(r))
                if (r.right - r.left) >= min_w:
                    arr.append((h, t, r.right - r.left, r.bottom - r.top))
        return True

    u32.EnumWindows(ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)(cb), 0)
    return arr


def find_main(name, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        pids = pids_of_exe(name)
        if not pids:
            time.sleep(0.6)
            continue
        for h, t, w, hh in enum_windows(pids, "Build", 1200):
            return h
        time.sleep(0.6)
    return None


def real_click(x, y):
    u32.SetCursorPos(int(x), int(y))
    time.sleep(0.10)
    u32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.06)
    u32.mouse_event(0x0004, 0, 0, 0, 0)


def press_esc():
    u32.keybd_event(0x1B, 0, 0, 0)
    time.sleep(0.05)
    u32.keybd_event(0x1B, 0, 2, 0)


def grab(app, hwnd, name):
    pm = None
    for _ in range(12):
        pm = app.primaryScreen().grabWindow(hwnd)
        if pm.width() > 1:
            break
        time.sleep(0.15)
    if pm is None or pm.width() <= 1:
        log("[警告] 抓图失败:", name)
        return None
    path = os.path.join(OUT, name)
    pm.save(path)
    log("[截图]", name, "%dx%d" % (pm.width(), pm.height()))
    return path


def log_size():
    p = os.path.join(ROOT, "index_data", "logs", "app.log")
    return os.path.getsize(p) if os.path.exists(p) else 0


def read_log_since(off, n=900):
    """从**字节偏移**读新日志。⚠ 别拿字符串长度当偏移（中文日志下会切空）。"""
    p = os.path.join(ROOT, "index_data", "logs", "app.log")
    if not os.path.exists(p):
        return []
    with io.open(p, "rb") as f:
        f.seek(min(off, os.path.getsize(p)))
        txt = f.read().decode("utf-8", "replace")
    return txt.splitlines()[-n:]


def main():
    exe = newest_exe()
    if not exe:
        log("[失败] 根目录没有 exe")
        return 1
    name = os.path.basename(exe)
    log("[EXE]", name, "%.1f MB" % (os.path.getsize(exe) / 1048576.0))

    cache = os.path.join(ROOT, "index_data", "update_cache.json")
    # ★ 把旧缓存挪开：否则启动检查会直接吃缓存（TTL 1 小时），联网链路根本没被走到。
    #   挪开之后，只要启动后缓存重新出现，就证明**打包后的 exe 真能连上 GitHub 并写盘**。
    bak = cache + ".live_bak"
    if os.path.exists(cache):
        try:
            if os.path.exists(bak):
                os.remove(bak)
        except Exception:
            pass
        os.replace(cache, bak)
    before = 0
    log("[缓存] 启动前 update_cache.json:", "已挪开（本轮走真联网）" if os.path.exists(bak) else "不存在")

    mark = log_size()
    subprocess.Popen([exe], close_fds=True)
    hwnd = find_main(name, 90)
    if not hwnd:
        log("[失败] 没找到主窗口")
        subprocess.run(["taskkill", "/IM", name, "/T", "/F"], capture_output=True)
        return 1
    r = wt.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    log("[窗口] %dx%d 左上=(%d,%d)" % (r.right - r.left, r.bottom - r.top, r.left, r.top))

    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    u32.SetForegroundWindow(hwnd)
    ox, oy = r.left + 8, r.top + 31

    # —— 1) 版本检测：等启动检查跑完（4s 超时封顶）——————————————
    log("[动作] 等 6s 让启动检查与预载入推进…")
    time.sleep(6.0)

    # —— 2) 关于页 ————————————————————————————————
    log("[动作] 点「关于」")
    real_click(ox + P_ABOUT[0], oy + P_ABOUT[1])
    time.sleep(2.6)
    pids = pids_of_exe(name)
    dlg = [x for x in enum_windows(pids, "关于", 300)]
    if not dlg:
        dlg = [x for x in enum_windows(pids, "流明盒", 300) if x[0] != hwnd]
    log("[对话框]", "找到 %d 个候选: %s" % (len(dlg), [(d[1], d[2], d[3]) for d in dlg]))
    shot = None
    if dlg:
        shot = grab(app, dlg[0][0], "about_live.png")
    if shot is None:
        pm = app.primaryScreen().grabWindow(0)
        pm.save(os.path.join(OUT, "about_live_fullscreen.png"))
        log("[截图] about_live_fullscreen.png %dx%d（整屏）" % (pm.width(), pm.height()))

    # —— 2b) 手动「检测更新」：这是唯一会在界面上如实说失败的路径，也是
    #         验证「打包后 exe 能真连 GitHub」（含 HTTPS 证书）的关键一步。
    if dlg:
        dr = dlg[0]
        dh, dt = dr[0], dr[1]
        r2 = wt.RECT()
        u32.GetWindowRect(dh, ctypes.byref(r2))
        dx, dy = r2.left + 8, r2.top + 31           # 客户区原点（与主窗同一套 frame 量法）
        log("[动作] 点「检测更新」 client=(575,118)")
        real_click(dx + 575, dy + 118)
        time.sleep(0.30)
        grab(app, dh, "about_checking.png")
        time.sleep(2.60)
        grab(app, dh, "about_checked.png")

    press_esc()
    time.sleep(0.8)

    # —— 3) 文件夹 / 合集 对比 ——————————————————————
    log("[动作] 点「文件夹」")
    real_click(ox + P_FOLDERS[0], oy + P_FOLDERS[1])
    time.sleep(1.6)
    grab(app, hwnd, "h_folders.png")

    log("[动作] 点「合集」")
    real_click(ox + P_COLLECTIONS[0], oy + P_COLLECTIONS[1])
    time.sleep(1.8)
    grab(app, hwnd, "i_collections.png")

    # —— 4) 日志与缓存核对 ——————————————————————————
    time.sleep(0.6)
    lines = read_log_since(mark)
    ups = [l for l in lines if "版本检测" in l]
    bad = [l for l in lines if "未捕获异常" in l or "Traceback" in l]
    log("[日志] 本轮新增 %d 行；版本检测相关 %d 行" % (len(lines), len(ups)))
    for l in ups[-6:]:
        log("   ", l.strip())
    log("[日志] 未捕获异常/回溯:", "无" if not bad else ("有 %d 行！" % len(bad)))
    for l in bad[:5]:
        log("   !", l.strip())

    log("[缓存] 启动后 update_cache.json:", "存在" if os.path.exists(cache) else "不存在")
    if os.path.exists(cache):
        try:
            d = json.load(io.open(cache, encoding="utf-8"))
            log("   tag=%s error=%s ts=%s"
                % (d.get("tag"), d.get("error") or "（无）",
                   time.strftime("%H:%M:%S", time.localtime(float(d.get("ts") or 0)))))
            log("   本轮真联网写盘:", "是" if os.path.getmtime(cache) > before else "否")
        except Exception as e:
            log("   读取失败:", e)

    subprocess.run(["taskkill", "/IM", name, "/T", "/F"], capture_output=True)
    time.sleep(1.0)
    left = subprocess.run(["tasklist", "/fi", "IMAGENAME eq " + name],
                          capture_output=True).stdout.decode("gbk", "replace")
    log("[清理] 残留进程:", "无" if name.lower() not in left.lower() else "有！")
    return 0


sys.exit(main())
