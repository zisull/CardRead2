"""还原真实启动时序：create_window -> 立刻轮询句柄 -> webview.start()

验证上次「贴边隐藏初始化失败：始终拿不到窗口句柄」是不是真的会发生，
以及 10 秒够不够。

这一段完全复刻 main.py 的顺序：
    window = webview.create_window(...)
    api._init_edge_hide(window)        # 后台线程开始 40 次 × 0.25s 轮询
    webview.start(debug=False)         # 此时窗口才真正创建
"""
import ctypes
import threading
import time

import webview

user32 = ctypes.windll.user32


def window_handle(window):
    """与 src/web/native_window.py 完全一致的实现"""
    native = getattr(window, 'native', None)
    if native is None:
        return 0
    for holder in (native, getattr(native, 'form', None)):
        if holder is None:
            continue
        try:
            handle = holder.Handle
            handle = int(handle.ToInt64()) if hasattr(handle, 'ToInt64') else int(handle)
            if handle:
                return handle
        except Exception:
            continue
    return 0


def main():
    t_start = time.monotonic()
    window = webview.create_window(
        '时序探针', html='<body style="background:#223;color:#fff;'
        'font:16px sans-serif">时序探针</body>',
        width=700, height=450, frameless=True, easy_drag=False,
    )

    # 完全复刻 _init_edge_hide 的 _boot：40 次 × 0.25 秒
    def boot():
        for i in range(40):
            hwnd = window_handle(window)
            elapsed = time.monotonic() - t_start
            if hwnd:
                print(f'[OK] 第 {i+1} 次轮询拿到句柄 0x{hwnd:X}，'
                      f'耗时 {elapsed:.2f}s（启动后 {elapsed:.2f}s）', flush=True)
                return
            if i == 0:
                print(f'[..] 首次轮询 window.native = '
                      f'{getattr(window, "native", "不存在")}', flush=True)
            if i % 4 == 0:
                print(f'[..] {i+1}/40 次，已等 {elapsed:.2f}s，仍未拿到句柄', flush=True)
            time.sleep(0.25)
        print(f'[FAIL] 10 秒超时，始终拿不到句柄 → 贴边功能不会初始化', flush=True)

    threading.Thread(target=boot, daemon=True).start()

    def quit_later():
        time.sleep(3)
        try:
            window.destroy()
        except Exception:
            pass

    threading.Thread(target=quit_later, daemon=True).start()
    webview.start(debug=False)


if __name__ == '__main__':
    main()
