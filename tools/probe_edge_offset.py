"""精确定位缩回坐标的 10px 偏差来源

上一轮实测：
  窗口宽 950，移到左边缘 x=0 后，GetWindowRect 右边界读到 -10。
  也就是说「宽度」在移动后从 950 变成了 940（如果右边界 -10 是相对于左边界 0 算的，
  那宽度 = -10 - 0 = -10，完全不对）。

必须搞清楚：SetWindowPos 的 x 参数、GetWindowRect 返回的 left/right、
GetClientRect 的宽，三者是否一致。这决定缩回坐标该怎么算。
"""
import ctypes
import threading
import time
from ctypes import wintypes

import webview

user32 = ctypes.windll.user32
SWP_NOSIZE, SWP_NOZORDER, SWP_NOACTIVATE = 0x0001, 0x0004, 0x0010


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


def snapshot(hwnd, label):
    wr = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(wr))
    cr = wintypes.RECT()
    user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(cr))
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(pt))
    print(f'{label}', flush=True)
    print(f'  WindowRect  = {wr.left:>6} → {wr.right:>6}  宽 {wr.right-wr.left}', flush=True)
    print(f'  ClientRect  = 0 → {cr.right}  宽 {cr.right}', flush=True)
    print(f'  客户区起点  = {pt.x:>6}  内容右边界 = {pt.x + cr.right}', flush=True)
    return (wr.left, wr.top, wr.right, wr.bottom), (pt.x, pt.y, cr.right, cr.bottom)


def run(window):
    def p(m):
        print(m, flush=True)

    hwnd = 0
    for _ in range(40):
        hwnd = hwnd_of(window)
        if hwnd:
            break
        time.sleep(0.25)
    if not hwnd:
        p('[FAIL] 无句柄')
        return

    H = wintypes.HWND(hwnd)

    snapshot(hwnd, '【初始位置】')

    # --- 移到 x=0 ---
    user32.SetWindowPos(H, wintypes.HWND(0), 0, 100, 0, 0,
                        SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
    time.sleep(0.2)
    wr, cl = snapshot(hwnd, '【SetWindowPos x=0 后】')

    W = wr[2] - wr[0]
    p(f'')

    # 用 WindowRect 宽度算缩回
    target_a = 0 - W + 8
    user32.SetWindowPos(H, wintypes.HWND(0), target_a, 100, 0, 0,
                        SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
    time.sleep(0.2)
    wr_a, cl_a = snapshot(hwnd, f'【缩回 方案A：x = -{W} + 8 = {target_a}（用 WindowRect 宽）】')

    # 用 ClientRect 宽度算缩回
    Wc = cl[0 + 2] if False else None
    p('')

    # 用客户区宽度算
    client_w = None
    cr = wintypes.RECT()
    user32.GetClientRect(H, ctypes.byref(cr))
    client_w = cr.right
    # 客户区左边界相对窗口左边界的偏移
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(H, ctypes.byref(pt))
    wr_now = wintypes.RECT()
    user32.GetWindowRect(H, ctypes.byref(wr_now))
    offset = pt.x - wr_now.left
    p(f'客户区相对窗口左边界偏移 = {offset}px')

    # 回去 x=0
    user32.SetWindowPos(H, wintypes.HWND(0), 0, 100, 0, 0,
                        SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
    time.sleep(0.2)
    wr, cl = snapshot(hwnd, '【回到 x=0】')

    W = wr[2] - wr[0]
    target_b = 0 - W + 8 + offset
    user32.SetWindowPos(H, wintypes.HWND(0), target_b, 100, 0, 0,
                        SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
    time.sleep(0.2)
    snapshot(hwnd, f'【缩回 方案B：x = {target_b}（加客户区偏移 {offset}）】')

    p('')
    p('=== 结论 ===')
    p('如果方案 A 的"内容右边界"不是 8，而方案 B 是 8，说明必须用客户区偏移修正。')


def main():
    window = webview.create_window(
        '坐标探针', html='<body style="background:#1a2030;color:#fff;'
        'font:15px sans-serif;display:grid;place-items:center;height:100vh">坐标探针</body>',
        width=900, height=520, frameless=True, easy_drag=False,
        background_color='#1a2030',
    )

    def worker():
        try:
            run(window)
        except Exception as e:
            print(f'[ERROR] {e}', flush=True)
            import traceback
            traceback.print_exc()
        finally:
            time.sleep(0.4)
            try:
                window.destroy()
            except Exception:
                pass

    threading.Thread(target=worker, daemon=True).start()
    webview.start(debug=False)


if __name__ == '__main__':
    main()
