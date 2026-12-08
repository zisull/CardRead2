"""贴边隐藏完整链路实测 —— 真实窗口 + 真实 SetWindowPos，只伪造鼠标坐标

目的：验证「状态机能否真的把窗口缩回/展开」。
上一次失败的可能原因有三个，这个脚本逐个排除：
  1. 窗口不能被移动          -> probe_edge_move.py 已证明可以
  2. 状态机没被驱动          -> 本脚本直接 tick 驱动
  3. 开关 enabled 为 False   -> 本脚本显式置 True

跑法：.venv/Scripts/python.exe tools/probe_edge_chain.py
窗口出现后自动测，约 8 秒后退出。
"""
import ctypes
import sys
import threading
import time
from ctypes import wintypes

import webview

sys.path.insert(0, '.')

SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
MONITOR_DEFAULTTONEAREST = 0x00000002

user32 = ctypes.windll.user32


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ('cbSize', wintypes.DWORD),
        ('rcMonitor', wintypes.RECT),
        ('rcWork', wintypes.RECT),
        ('dwFlags', wintypes.DWORD),
    ]


class HybridProbe:
    """几何与移动用真实 Win32，鼠标位置由测试注入"""

    def __init__(self, hwnd):
        self.hwnd = hwnd
        self.fake_cursor = (0, 0)
        self.fake_left_down = False

    def rect(self):
        r = wintypes.RECT()
        if not user32.GetWindowRect(wintypes.HWND(self.hwnd), ctypes.byref(r)):
            return None
        return (r.left, r.top, r.right, r.bottom)

    def workarea(self):
        hmon = user32.MonitorFromWindow(wintypes.HWND(self.hwnd), MONITOR_DEFAULTTONEAREST)
        if not hmon:
            return None
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(wintypes.HMONITOR(hmon), ctypes.byref(info)):
            return None
        w = info.rcWork
        return (w.left, w.top, w.right, w.bottom)

    def cursor(self):
        return self.fake_cursor

    def left_down(self):
        return self.fake_left_down

    def move_x(self, x):
        r = self.rect()
        if not r:
            return False
        ok = user32.SetWindowPos(
            wintypes.HWND(self.hwnd), wintypes.HWND(0), int(x), int(r[1]), 0, 0,
            SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
        return bool(ok)


def hwnd_of(window):
    native = getattr(window, 'native', None)
    if native is None:
        return 0
    for holder in (native, getattr(native, 'form', None)):
        if holder is None:
            continue
        try:
            h = holder.Handle
            h = int(h.ToInt64()) if hasattr(h, 'ToInt64') else int(h)
            if h:
                return h
        except Exception:
            continue
    return 0


def run(window):
    from src.core.edge_hide import EdgeHideController
    from src.core.edge_hide import detect_edge, collapsed_x, expanded_x, cursor_in_strip

    log = []
    def p(m):
        print(m, flush=True)
        log.append(m)

    hwnd = 0
    for _ in range(40):
        hwnd = hwnd_of(window)
        if hwnd:
            break
        time.sleep(0.25)
    if not hwnd:
        p('[FAIL] 拿不到句柄')
        return
    p(f'[OK] 句柄 0x{hwnd:X}')

    probe = HybridProbe(hwnd)
    ctl = EdgeHideController(probe=probe, enabled=False, delay_ms=600)
    ctl.start()

    rect = probe.rect()
    work = probe.workarea()
    width = rect[2] - rect[0]
    p(f'[INFO] rect={rect} work={work} width={width}')

    # ---- 场景 A：窗口拖到左边缘，应吸附并锁定 edge ----
    user32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(0), work[0], rect[1], 0, 0,
                        SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
    time.sleep(0.2)
    probe.fake_cursor = (work[0] + width // 2, rect[1] + 100)  # 鼠标在窗口内
    ctl.enabled = True
    ctl.tick(now=time.monotonic() + 10, force=True)  # 跳过 settle
    time.sleep(0.2)
    st = ctl.state()
    p(f'[A] 贴左边缘后 edge={st["edge"]} collapsed={st["collapsed"]} '
      f'| {"通过" if st["edge"] == "left" else "失败"}')

    # ---- 场景 B：鼠标移开超过 delay，应缩回 ----
    probe.fake_cursor = (work[2] - 100, work[3] - 100)  # 远离窗口
    t0 = time.monotonic()
    for _ in range(30):
        ctl.tick(now=t0 + 10 + _ * 0.08)
        if ctl.collapsed:
            break
        time.sleep(0.02)
    r = probe.rect()
    expect_x = collapsed_x(rect, work, 'left')
    p(f'[B] 缩回状态={ctl.collapsed}，x 期望 {expect_x} 实际 {r[0]} '
      f'| {"通过" if ctl.collapsed and abs(r[0] - expect_x) <= 2 else "失败"}')

    # ---- 场景 C：鼠标回到把手，应展开 ----
    probe.fake_cursor = (work[0] + 2, rect[1] + 100)
    t1 = time.monotonic()
    for _ in range(10):
        ctl.tick(now=t1 + 20 + _ * 0.08)
        if not ctl.collapsed:
            break
        time.sleep(0.02)
    r = probe.rect()
    expect_x = expanded_x(rect, work, 'left')
    p(f'[C] 展开状态={not ctl.collapsed}，x 期望 {expect_x} 实际 {r[0]} '
      f'| {"通过" if not ctl.collapsed and abs(r[0] - expect_x) <= 2 else "失败"}')

    # ---- 场景 D：右侧同样测一遍 ----
    user32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(0),
                        work[2] - width, rect[1], 0, 0,
                        SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
    time.sleep(0.2)
    ctl.edge = None
    ctl.collapsed = False
    ctl._locked_work = None
    ctl._last_rect = None
    probe.fake_cursor = (work[2] - width // 2, rect[1] + 100)
    ctl.tick(now=time.monotonic() + 30, force=True)
    st = ctl.state()
    p(f'[D1] 贴右边缘 edge={st["edge"]} | {"通过" if st["edge"] == "right" else "失败"}')

    probe.fake_cursor = (work[0] + 100, work[3] - 100)
    t2 = time.monotonic()
    for _ in range(30):
        ctl.tick(now=t2 + 40 + _ * 0.08)
        if ctl.collapsed:
            break
        time.sleep(0.02)
    r = probe.rect()
    expect_x = work[2] - 8
    p(f'[D2] 右缩回={ctl.collapsed}，x 期望 {expect_x} 实际 {r[0]} '
      f'| {"通过" if ctl.collapsed and abs(r[0] - expect_x) <= 2 else "失败"}')

    ctl.stop()
    p('=== 结果汇总 ===')
    p(f'左吸附/缩回/展开: {"OK" if st else "?"} ; 全部明细见上')


def main():
    window = webview.create_window(
        '链路探针', html='<h1 style="font:20px sans-serif">chain probe</h1>',
        width=700, height=450, frameless=True, easy_drag=False,
    )

    def worker():
        try:
            run(window)
        except Exception as e:
            print(f'[ERROR] {e}', flush=True)
            import traceback
            traceback.print_exc()
        finally:
            time.sleep(0.3)
            try:
                window.destroy()
            except Exception:
                pass

    threading.Thread(target=worker, daemon=True).start()
    webview.start(debug=False)


if __name__ == '__main__':
    main()
