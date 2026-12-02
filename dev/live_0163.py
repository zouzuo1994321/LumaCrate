# -*- coding: utf-8 -*-
"""0163（v2.3.0）真机验收：启动画面等封面预载入 + 首屏载入质量 + 滚动。

用户三条要求逐条在**真 exe** 上验：
  1. 启动动画真的被「拉长」到预载入完成 —— 从 Popen 起计时，直到**启动画面消失、
     主窗口成为前台**为止；期间每 600ms 抓一帧启动画面存图（要能看到 88%→99% 的
     「正在预载入封面… N/M」）。
  2. 进「全部」后 350ms 抓一张、1.4s 再抓一张 —— 第一张就该是满屏真图
     （改前是半屏字母占位图）。
  3. 向下滚 6 格，停 900ms 抓一张 —— 不该有空洞（画面外预取 5 行生效）。

日志核对（`index_data/logs/app.log` 本轮新增）：
  · `[预载入] 计划 N 张（可见 V / 深 D，P 个页面，命中缓存 C，失败 0）`
  · `[预载入] 可见区 V/V 张（完成），等待 xxxx ms；整档 ... 继续后台补`
  · `启动画面结束，主窗口显示（启动合计 xxxx ms）`
  · `未捕获异常` / `Traceback` 必须为 0
最后杀进程并核对无残留。

坐标（客户区，来源 = `dev/probe_navcoords_0163.py` 离屏 1920×1080 实量）：
  侧栏 y：首页 86 ｜ 最近播放 123 ｜ 我的收藏 160 ｜ 智能推荐 197 ｜ 文件夹 234
          合集 271 ｜ **全部 354** ｜ 演员库 391 ｜ 导演库 428（x=40）
  ⚠ 「全部」在「媒体库」组里（y=354），不是 y=87 —— 87 是「首页」。
"""
import ctypes
import ctypes.wintypes as wt
import glob
import io
import os
import subprocess
import sys
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
OUT = os.path.join(ROOT, "dev", "preview", "v230")
os.makedirs(OUT, exist_ok=True)
LOG = io.open(os.path.join(OUT, "live_0163.log"), "w", encoding="utf-8", buffering=1)


def log(*a):
    s = " ".join(str(x) for x in a)
    LOG.write(s + "\n")
    print(s, flush=True)


u32 = ctypes.windll.user32
u32.SetProcessDPIAware()

P_ALL = (40, 354)


def newest_exe():
    cand = []
    for pat in ("流明盒-*.exe", "本地影视中心-*.exe"):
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


def enum_all(pids):
    """进程的所有可见窗口：[(hwnd, title, w, h)]。"""
    arr = []

    def cb(h, _):
        if u32.IsWindowVisible(h) and wpid(h) in pids:
            r = wt.RECT()
            u32.GetWindowRect(h, ctypes.byref(r))
            w, hh = r.right - r.left, r.bottom - r.top
            if w >= 200 and hh >= 120:
                arr.append((h, wtitle(h), w, hh))
        return True

    u32.EnumWindows(ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)(cb), 0)
    return arr


def find_main(name, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        pids = pids_of_exe(name)
        if pids:
            for h, t, w, hh in enum_all(pids):
                if "Build" in t and w >= 1200:
                    return h
        time.sleep(0.5)
    return None


def real_click(x, y):
    u32.SetCursorPos(int(x), int(y))
    time.sleep(0.10)
    u32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.06)
    u32.mouse_event(0x0004, 0, 0, 0, 0)


def wheel_down(n=1, x=960, y=600):
    u32.SetCursorPos(int(x), int(y))
    time.sleep(0.08)
    for _ in range(n):
        u32.mouse_event(0x0800, 0, 0, -120, 0)
        time.sleep(0.05)


def nav_active(app, pt, ox, oy):
    """侧栏某一项当前是否高亮（= 就是当前页）。

    实测：高亮行整体均值 **33.1**（并带 250 的文字峰值），非高亮行 **18.2**（峰值 170）。
    阈值取 26 足够分辨，且不受「有没有文字」影响。坐标 = 客户区 + 窗口原点。
    """
    pm = app.primaryScreen().grabWindow(0)
    if pm.width() <= 1:
        return False
    img = pm.toImage()
    y0, y1 = oy + pt[1] - 18, oy + pt[1] + 18
    xs = range(ox + 6, ox + 190, 4)
    tot = 0
    for y in range(y0, y1):
        for x in xs:
            c = img.pixelColor(x, y)
            tot += max(c.red(), c.green(), c.blue())
    return (tot / float(max(1, (y1 - y0) * len(list(xs))))) > 26.0


def click_nav(app, hwnd, ox, oy, pt, label, tries=6):
    """点侧栏并**确认真的切过去了**（高亮行变了），返回「点击发生的那一刻」。

    为什么返回值是时间戳：后面要量「点击后 300ms / 1300ms 时封面到没到」，
    确认高亮本身要花几十毫秒，不能把它算进载入时间里。
    """
    for i in range(tries):
        u32.SetForegroundWindow(hwnd)
        time.sleep(0.12)
        t_click = time.monotonic()
        real_click(ox + pt[0], oy + pt[1])
        for _ in range(17):                       # 最多再等 ~1.0s
            # ⚠ 判高亮前必须把鼠标**挪开**：`QPushButton#Nav:hover` 也会把整行提亮，
            #   实测 hover 均值同样过阈值 —— 不挪开就会「点了没切页也判成功」。
            u32.SetCursorPos(ox + 900, oy + 760)
            time.sleep(0.06)
            if nav_active(app, pt, ox, oy):
                log("[动作] 点「%s」→ 高亮确认（第 %d 次，点击后 %.0f ms 生效）"
                    % (label, i + 1, (time.monotonic() - t_click) * 1000))
                return t_click
            time.sleep(0.06)
    log("[警告] 点「%s」%d 次都没切过去（高亮未变）" % (label, tries))
    return None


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


def grab_region(app, hwnd, name):
    """抓**整屏再裁** —— 启动画面是半透明无边框窗口，`grabWindow(hwnd)` 抓到的是空白，
    只有 DWM 合成后的整屏里才有真内容。"""
    r = wt.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    x, y = max(0, r.left), max(0, r.top)
    w, h = r.right - r.left, r.bottom - r.top
    full = app.primaryScreen().grabWindow(0)
    if full.width() <= 1:
        log("[警告] 整屏抓取失败:", name)
        return None
    pm = full.copy(x, y, w, h)
    if pm.width() <= 1:
        log("[警告] 裁切为空:", name, (x, y, w, h))
        return None
    path = os.path.join(OUT, name)
    pm.save(path)
    log("[截图]", name, "%dx%d @(%d,%d)" % (pm.width(), pm.height(), x, y))
    return path


def log_size():
    p = os.path.join(ROOT, "index_data", "logs", "app.log")
    return os.path.getsize(p) if os.path.exists(p) else 0


def read_log_since(off, n=1200):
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
    log("[判定] 文件名含 2612020163:", "是" if "2612020163" in name else "否！")

    mark = log_size()
    t0 = time.monotonic()
    subprocess.Popen([exe], close_fds=True)

    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])

    # —— 1) 盯着启动画面：每 900ms 抓一帧 + 计时到它消失 ——————————
    shots = 0
    splash_seen = 0.0
    gone_at = None
    last_shot = -9.0
    while time.monotonic() - t0 < 45.0:
        el = time.monotonic() - t0
        pids = pids_of_exe(name)
        wins = enum_all(pids) if pids else []
        small = [w for w in wins if w[2] < 1200]
        big = [w for w in wins if w[2] >= 1200 and "Build" in w[1]]
        if small:
            splash_seen = splash_seen or el
            if shots < 8 and el - last_shot >= 0.9:
                pick = max(small, key=lambda w: w[2] * w[3])
                grab_region(app, pick[0],
                            "splash_%d_%04dms.png" % (shots + 1, int(el * 1000)))
                shots += 1
                last_shot = el
        elif big and splash_seen:
            gone_at = el
            break
        time.sleep(0.15)
    log("[启动] 启动画面首次出现 %.2fs，消失（主窗可用）%.2fs"
        % (splash_seen, gone_at if gone_at is not None else -1))

    hwnd = find_main(name, 30)
    if not hwnd:
        log("[失败] 没找到主窗口")
        subprocess.run(["taskkill", "/IM", name, "/T", "/F"], capture_output=True)
        return 1
    r = wt.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    log("[窗口] %dx%d 左上=(%d,%d)" % (r.right - r.left, r.bottom - r.top, r.left, r.top))
    u32.SetForegroundWindow(hwnd)
    ox, oy = r.left + 8, r.top + 31

    # —— 2) 进「全部」，300ms / 1.3s 各抓一张 ————————————————
    #   ⚠ 必须先等 1.2 秒：主窗刚映射时还在淡出（420ms）+ 首帧布局。
    #   ⚠ 而且必须**确认高亮真的切过去**再计时：真机上第一次点击常被「激活窗口」吃掉，
    #     不确认就会拍到「首页」还当成「封面没载入」（第一版就误判过一次）。
    log("[动作] 等 1.2s（淡出结束、首帧稳定）")
    time.sleep(1.2)
    t_click = click_nav(app, hwnd, ox, oy, P_ALL, "全部")

    def _wait_to(sec):
        if t_click is None:
            time.sleep(sec)
            return
        d = sec - (time.monotonic() - t_click)
        if d > 0:
            time.sleep(d)

    _wait_to(0.30)
    grab(app, hwnd, "wall_0300ms.png")
    _wait_to(1.30)
    grab(app, hwnd, "wall_1300ms.png")
    if t_click is None:
        log("[失败] 「全部」没打开，后面的载入质量判定不作数")

    # —— 3) 向下滚 6 格，停 900ms ————————————————————————
    log("[动作] 滚轮向下 6 格")
    wheel_down(6, ox + 900, oy + 500)
    time.sleep(0.90)
    grab(app, hwnd, "wall_scrolled.png")

    # —— 4) 日志核对 ————————————————————————————————
    time.sleep(0.5)
    lines = read_log_since(mark)
    pre = [l for l in lines if "[预载入]" in l]
    boot = [l for l in lines if "启动画面结束" in l]
    bad = [l for l in lines if "未捕获异常" in l or "Traceback" in l]
    log("[日志] 本轮新增 %d 行；预载入 %d 行 / 启动耗时 %d 行" % (len(lines), len(pre), len(boot)))
    for l in pre[:8]:
        log("   ", l.strip())
    for l in boot[-3:]:
        log("   ", l.strip())
    ok_vis = any("（完成）" in l for l in pre)
    log("[判定] 可见档「完成」（不是超时放行）:", "是" if ok_vis else "否！（超时或没跑到）")
    log("[日志] 未捕获异常/回溯:", "无" if not bad else ("有 %d 行！" % len(bad)))
    for l in bad[:5]:
        log("   !", l.strip())

    subprocess.run(["taskkill", "/IM", name, "/T", "/F"], capture_output=True)
    time.sleep(1.0)
    left = subprocess.run(["tasklist", "/fi", "IMAGENAME eq " + name],
                          capture_output=True).stdout.decode("gbk", "replace")
    log("[清理] 残留进程:", "无" if name.lower() not in left.lower() else "有！")
    return 0


sys.exit(main())
