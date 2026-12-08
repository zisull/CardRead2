"""实测 pywebview 无边框窗口的真实边界构成

要回答的问题：
1. GetWindowRect（含不可见边框）和实际可见区域差多少？
2. 缩回时留的 8px，到底落在可见区还是不可见边框里？
3. 用 DWMWA_EXTENDED_FRAME_BOUNDS 能否拿到真实可见边界？

这决定了「贴边缩回」应该留多少像素、判定区在哪。
"""
import ctypes
import sys
import threading
import time
from ctypes import wintypes

import webview

user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi

DWMWA_EXTENDED_FRAME_BOUNDS = 9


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
    def p(m):
        print(m, flush=True)

    hwnd = 0
    for _ in range(40):
        hwnd = hwnd_of(window)
        if hwnd:
            break
        time.sleep(0.25)
    if not hwnd:
        p('[FAIL] 拿不到句柄')
        return

    h = wintypes.HWND(hwnd)

    # 1. 窗口矩形（含不可见边框）
    wr = wintypes.RECT()
    user32.GetWindowRect(h, ctypes.byref(wr))
    p(f'GetWindowRect       = {wr.left}, {wr.top} → {wr.right}, {wr.bottom}  '
      f'({wr.right-wr.left} × {wr.bottom-wr.top})')

    # 2. 客户区矩形（不含边框）
    cr = wintypes.RECT()
    user32.GetClientRect(h, ctypes.byref(cr))
    p(f'GetClientRect       = 0, 0 → {cr.right}, {cr.bottom}  '
      f'({cr.right} × {cr.bottom})')

    # 3. 客户区转屏幕坐标（真实内容区位置）
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(h, ctypes.byref(pt))
    p(f'客户区屏幕坐标      = {pt.x}, {pt.y} '
      f'→ {pt.x+cr.right}, {pt.y+cr.bottom}')

    # 4. DWM 扩展边界（真实可见边界，不含阴影）
    ext = wintypes.RECT()
    hr = dwmapi.DwmGetWindowAttribute(
        h, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(ext), ctypes.sizeof(ext))
    if hr == 0:
        p(f'DWM 可见边界        = {ext.left}, {ext.top} → {ext.right}, {ext.bottom}  '
          f'({ext.right-ext.left} × {ext.bottom-ext.top})')
    else:
        p(f'DWM 可见边界        = 查询失败 hr=0x{hr & 0xFFFFFFFF:X}')

    # 5. 边框厚度推算
    left_border = pt.x - wr.left
    top_border = pt.y - wr.top
    right_border = wr.right - (pt.x + cr.right)
    bottom_border = wr.bottom - (pt.y + cr.bottom)
    p(f'')
    p(f'>>> 不可见边框厚度：左 {left_border}px  上 {top_border}px  '
      f'右 {right_border}px  下 {bottom_border}px')

    # 6. 关键结论：缩回留 8px 时，可见多少内容？
    p('')
    p('>>> 缩回可见性分析（当前留 8px）：')
    p(f'    GetWindowRect 宽度 = {wr.right-wr.left}px')
    p(f'    右边缘的不可见边框  = {right_border}px')
    if right_border >= 8:
        p(f'    [问题] 留 8px ≤ 边框 {right_border}px，')
        p(f'           缩回后可见区域全在不可见边框内，用户看不到任何东西！')
        p(f'           建议至少留 {right_border + 6}px')
    else:
        p(f'    留 8px > 边框 {right_border}px，还能露出 '
          f'{8-right_border}px 真实内容')

    # 7. 验证：真的缩回到左边只留 8px，然后截图范围内的可见性
    SWP_NOSIZE, SWP_NOZORDER, SWP_NOACTIVATE = 0x0001, 0x0004, 0x0010
    work_left = 0
    target = work_left - (wr.right - wr.left) + 8
    user32.SetWindowPos(h, wintypes.HWND(0), target, wr.top, 0, 0,
                        SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
    time.sleep(0.2)
    wr2 = wintypes.RECT()
    user32.GetWindowRect(h, ctypes.byref(wr2))
    pt2 = wintypes.POINT(0, 0)
    user32.ClientToScreen(h, ctypes.byref(pt2))
    p('')
    p(f'>>> 实测缩回到左边缘留 8px：')
    p(f'    窗口矩形   = {wr2.left} → {wr2.right}')
    p(f'    客户区起点 = {pt2.x}（内容真正开始的位置）')
    visible_content = max(0, pt2.x + cr.right) if pt2.x < 0 else (pt2.x + cr.right)
    p(f'    内容右边缘 = {pt2.x + cr.right}px')
    if pt2.x >= 0:
        p(f'    [OK] 内容可见 {pt2.x + cr.right}px')
    else:
        p(f'    [问题] 客户区起点 {pt2.x} < 0，内容完全在屏幕外，'
          f'可见的只有不可见边框 → 用户看到空白/无反应')

    # 8. 测一下留 24px 的效果
    target = work_left - (wr.right - wr.left) + 24
    user32.SetWindowPos(h, wintypes.HWND(0), target, wr.top, 0, 0,
                        SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
    time.sleep(0.2)
    wr3 = wintypes.RECT()
    user32.GetWindowRect(h, ctypes.byref(wr3))
    pt3 = wintypes.POINT(0, 0)
    user32.ClientToScreen(h, ctypes.byref(pt3))
    p('')
    p(f'>>> 实测缩回到左边缘留 24px：')
    p(f'    窗口矩形   = {wr3.left} → {wr3.right}')
    p(f'    客户区起点 = {pt3.x}')
    p(f'    内容可见   = {pt3.x + cr.right}px')


def main():
    window = webview.create_window(
        '边界探针', html='<body style="background:#223;color:#fff;'
        'font:16px sans-serif;display:grid;place-items:center;height:100vh">'
        '边界探针</body>',
        width=700, height=450, frameless=True, easy_drag=False,
        background_color='#223344',
    )

    def worker():
        try:
            run(window)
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
