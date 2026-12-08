"""贴边隐藏可行性实测 —— 独立于产品代码

只验证一件事：程序能不能把 pywebview 的窗口移动/移出屏幕，
以及 GetWindowRect 读回来的坐标是否与 SetWindowPos 设进去的一致。

跑法：.venv/Scripts/python.exe tools/probe_edge_move.py
窗口出现后自动测试、打印结果、自动退出（约 6 秒）。
"""
import ctypes
import sys
import threading
import time
from ctypes import wintypes

import webview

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


def get_rect(hwnd):
    r = wintypes.RECT()
    if not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r)):
        return None
    return (r.left, r.top, r.right, r.bottom)


def get_workarea(hwnd):
    hmon = user32.MonitorFromWindow(wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST)
    if not hmon:
        return None
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(wintypes.HMONITOR(hmon), ctypes.byref(info)):
        return None
    w = info.rcWork
    return (w.left, w.top, w.right, w.bottom)


def set_x(hwnd, x, y=None):
    r = get_rect(hwnd)
    if not r:
        return False
    if y is None:
        y = r[1]
    ok = user32.SetWindowPos(
        wintypes.HWND(hwnd), wintypes.HWND(0), int(x), int(y), 0, 0,
        SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
    return bool(ok)


def hwnd_of(window):
    """pywebview 6.x：native 就是 WinForms Form"""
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


def run_tests(window):
    out = []

    def p(msg):
        print(msg, flush=True)
        out.append(msg)

    # 拿句柄（最多等 10 秒）
    hwnd = 0
    for i in range(40):
        hwnd = hwnd_of(window)
        if hwnd:
            break
        time.sleep(0.25)
    if not hwnd:
        p('[FAIL] 10 秒内拿不到窗口句柄')
        return out

    p(f'[OK] 句柄 = 0x{hwnd:X}')

    # DPI 信息
    try:
        dpi = user32.GetDpiForWindow(hwnd)
        p(f'[INFO] GetDpiForWindow = {dpi} (scale {dpi/96:.2f})')
    except Exception as e:
        p(f'[INFO] GetDpiForWindow 不可用: {e}')
    try:
        aware = ctypes.c_int(0)
        # -4 = SM_CXSCREEN 不相关；用 GetProcessDPIAwareness 需要 shcore
        p(f'[INFO] 进程 DPI aware: {user32.IsProcessDPIAware()}')
    except Exception as e:
        p(f'[INFO] IsProcessDPIAware 失败: {e}')

    rect = get_rect(hwnd)
    work = get_workarea(hwnd)
    p(f'[INFO] 初始 rect={rect}')
    p(f'[INFO] workarea={work}')

    # 测试 1：小幅移动 40px，能否生效
    x0 = rect[0]
    ok = set_x(hwnd, x0 + 40)
    time.sleep(0.15)
    r1 = get_rect(hwnd)
    p(f'[T1] SetWindowPos 返回 {ok}；x: {x0} -> 设 {x0+40} -> 读 {r1[0]} '
      f'| {"生效" if abs(r1[0] - (x0+40)) <= 2 else "未生效"}')

    # 测试 2：移出屏幕左侧（x 为负），模拟贴边缩回
    width = rect[2] - rect[0]
    target = work[0] - width + 8  # 左侧缩回只剩 8px
    ok = set_x(hwnd, target)
    time.sleep(0.15)
    r2 = get_rect(hwnd)
    p(f'[T2] 左缩回：设 x={target}，读 x={r2[0]} '
      f'| {"生效" if abs(r2[0] - target) <= 2 else "未生效（被系统拉回）"}')

    # 测试 3：右侧缩回
    target = work[2] - 8
    ok = set_x(hwnd, target)
    time.sleep(0.15)
    r3 = get_rect(hwnd)
    p(f'[T3] 右缩回：设 x={target}，读 x={r3[0]} '
      f'| {"生效" if abs(r3[0] - target) <= 2 else "未生效"}')

    # 测试 4：还原
    set_x(hwnd, work[0] + 60)
    time.sleep(0.15)
    r4 = get_rect(hwnd)
    p(f'[T4] 还原：读 x={r4[0]}')

    # 测试 5：SetWindowRgn 切可见区域（更可靠的缩回手段）
    try:
        gdi32 = ctypes.windll.gdi32
        gdi32.CreateRectRgn.restype = ctypes.c_ssize_t
        gdi32.CreateRectRgn.argtypes = [ctypes.c_int] * 4
        rgn = gdi32.CreateRectRgn(0, 0, width, 400)
        ok = user32.SetWindowRgn(wintypes.HWND(hwnd), rgn, True)
        p(f'[T5] SetWindowRgn 返回 {ok}（非 0 = 成功）')
    except Exception as e:
        p(f'[T5] SetWindowRgn 失败: {e}')

    return out


def main():
    window = webview.create_window(
        '贴边探针', html='<h1 style="font:20px sans-serif">edge probe</h1>',
        width=600, height=400, frameless=True, easy_drag=False,
    )

    def worker():
        try:
            results = run_tests(window)
        except Exception as e:
            print(f'[ERROR] {e}', flush=True)
            import traceback
            traceback.print_exc()
        finally:
            time.sleep(0.5)
            try:
                window.destroy()
            except Exception:
                pass

    threading.Thread(target=worker, daemon=True).start()
    webview.start(debug=False)


if __name__ == '__main__':
    main()
