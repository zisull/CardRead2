"""原生窗口交互（Windows）：拖动与缩放交给系统

frameless 窗口没有标题栏和边框，pywebview 只能靠前端每帧调
`move_main_window(dx, dy)`：一次拖动要跨 JS→Python 往返几十次，
中间还要等 WinForms 处理，肉眼就是掉帧和拖影。

这里换成 Win32 的标准做法——mousedown 时给窗口发
`WM_NCLBUTTONDOWN + HTCAPTION`，让系统进入模态拖动循环：
零延迟、跟手，还自带 Aero Snap（拖到屏幕边缘吸附）和双击最大化。
缩放同理，用 HTBOTTOMRIGHT 等命中码。

调用方是 JS 桥的独立线程（pywebview 用 Thread 分发），
所以 SendMessage 阻塞到松手也不会卡住界面。
非 Windows 或拿不到窗口句柄时返回 False，前端回落到原来的逐帧方案。
"""
import ctypes
import sys
import threading
import time

from loguru import logger

# Linux 没有 ctypes.wintypes，Win32 调用只在 Windows 分支里用
if sys.platform == 'win32':
    from ctypes import wintypes

WM_NCLBUTTONDOWN = 0x00A1

# HT* 命中测试码（WinUser.h）
HIT_CODES = {
    'caption': 2,        # HTCAPTION
    'left': 10,          # HTLEFT
    'right': 11,         # HTRIGHT
    'top': 12,           # HTTOP
    'top-left': 13,      # HTTOPLEFT
    'top-right': 14,     # HTTOPRIGHT
    'bottom': 15,        # HTBOTTOM
    'bottom-left': 16,   # HTBOTTOMLEFT
    'bottom-right': 17,  # HTBOTTOMRIGHT
}


def window_handle(window) -> int:
    """取顶层窗口的 HWND

    pywebview 在 Windows 上把 `window.native` 设成 BrowserForm（WinForms 的 Form 本体），
    部分版本会给出 EdgeChrome 包装对象（句柄在 .form 上），两种都兼容。
    """
    native = getattr(window, 'native', None)
    if native is None:
        return 0
    for holder in (native, getattr(native, 'form', None)):
        if holder is None:
            continue
        try:
            handle = holder.Handle
            # .Handle 是 IntPtr，不能直接 int()，要走 ToInt64
            handle = int(handle.ToInt64()) if hasattr(handle, 'ToInt64') else int(handle)
            if handle:
                return handle
        except Exception as e:  # 窗口已销毁 / 不是 WinForms 对象
            logger.debug(f"取窗口句柄失败: {e}")
            continue
    return 0


def _nclbuttondown(window, hit_name: str) -> bool:
    if sys.platform != 'win32':
        return False
    hit = HIT_CODES.get(hit_name)
    hwnd = window_handle(window)
    if not hit or not hwnd:
        return False
    try:
        user32 = ctypes.windll.user32
        # 浏览器自己可能还握着鼠标捕获，先交还给窗口
        user32.ReleaseCapture()
        user32.SendMessageW(wintypes.HWND(hwnd), WM_NCLBUTTONDOWN, hit, 0)
        return True
    except Exception as e:  # noqa: BLE001
        logger.debug(f"原生窗口操作失败({hit_name}): {e}")
        return False


def start_drag(window) -> bool:
    """让系统接管标题栏拖动（阻塞到用户松手）

    系统拖动本身不限制窗口跑出屏幕，所以拖动期间起一个轻量看门线程：
    只有窗口越界时才修正位置，正常拖动完全不受影响，手感仍是系统级跟手。
    """
    hwnd = window_handle(window)
    if sys.platform != 'win32' or not hwnd:
        return False
    stop = threading.Event()
    watcher = threading.Thread(
        target=_clamp_while_dragging, args=(hwnd, stop), name='drag-clamp', daemon=True
    )
    watcher.start()
    try:
        return _nclbuttondown(window, 'caption')
    finally:
        stop.set()


def _clamp_while_dragging(hwnd: int, stop: threading.Event) -> None:
    from src.web import window_bounds
    while not stop.wait(0.008):
        try:
            window_bounds.clamp_window(hwnd, fit_size=False)
        except Exception:
            pass


def start_resize(window, edge: str = 'bottom-right') -> bool:
    """让系统接管边框缩放（阻塞到用户松手）"""
    return _nclbuttondown(window, edge if edge in HIT_CODES else 'bottom-right')


def clamp_when_ready(window) -> None:
    """窗口句柄就绪后夹回当前显示器工作区（后台执行，不阻塞创建流程）。

    恢复上次保存的窗口几何时，如果原显示器已拔掉，窗口可能落在屏幕外，
    这里在窗口创建后尽快拉回可见区域；比窗口还大的尺寸会一并压到工作区。
    """
    if window is None or sys.platform != 'win32':
        return
    from src.web import window_bounds

    def _run():
        for _ in range(60):
            hwnd = window_handle(window)
            if hwnd:
                try:
                    window_bounds.clamp_window(hwnd, fit_size=True)
                except Exception:
                    pass
                return
            time.sleep(0.05)

    threading.Thread(target=_run, name='clamp-ready', daemon=True).start()


def support(window) -> dict:
    """当前环境是否支持原生拖动/缩放"""
    ok = sys.platform == 'win32' and bool(window_handle(window))
    return {'drag': ok, 'resize': ok}
