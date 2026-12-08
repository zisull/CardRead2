"""原生窗口交互（Windows）：平滑拖动与缩放

frameless 窗口没有标题栏和边框。早期实现靠前端每帧调
`move_main_window(dx, dy)`，一次拖动要跨 JS→Python 往返几十次，
中间还要等 WinForms 处理，肉眼就是掉帧和拖影。

后续尝试 `WM_NCLBUTTONDOWN + HTCAPTION` 让系统接管，但 WebView2 子窗口
持有鼠标捕获时，非 UI 线程发出的模态拖动消息常常只改变光标、窗口不跟手。

当前做法：mousedown 后在本进程里用 Win32 轮询光标的物理坐标，
直接 `SetWindowPos` 移动顶层窗口。没有跨进程往返，也没有系统模态循环，
约 6ms 一帧，手感跟手；松手后由调用方做边缘吸附与几何保存。
缩放仍走系统的 HT* 命中码。
"""
import ctypes
import sys
import threading
import time

from loguru import logger

# Linux 没有 ctypes.wintypes，Win32 调用只在 Windows 分支里用
if sys.platform == 'win32':
    from ctypes import wintypes

    _user32 = ctypes.WinDLL('user32', use_last_error=True)
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user32.GetCursorPos.restype = wintypes.BOOL
    _user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL

    from src.web.window_bounds import get_rect, is_zoomed

DRAG_FRAME_SEC = 0.006   # 约 160Hz 的跟随频率
VK_LBUTTON = 0x01

SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010

DRAG_START_PX = 3        # 移动超过这个距离才真正开始拖，避免点击时窗口抖动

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


def is_window_visible(hwnd: int) -> bool:
    if sys.platform != 'win32' or not hwnd:
        return False
    try:
        return bool(_user32.IsWindowVisible(wintypes.HWND(hwnd)))
    except Exception:
        return False


def is_window_minimized(hwnd: int) -> bool:
    if sys.platform != 'win32' or not hwnd:
        return False
    try:
        return bool(_user32.IsIconic(wintypes.HWND(hwnd)))
    except Exception:
        return False


def _left_button_down() -> bool:
    try:
        return bool(_user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)
    except Exception:
        return False


def _cursor_pos():
    try:
        point = wintypes.POINT()
        if _user32.GetCursorPos(ctypes.byref(point)):
            return int(point.x), int(point.y)
    except Exception:
        pass
    return None


def start_drag(window) -> bool:
    """平滑拖动顶层窗口，阻塞到用户松手。

    直接按光标物理坐标移动窗口，避免了 WebView2 子窗口捕获鼠标时
    系统模态拖动不生效的问题。窗口不在这里做边界夹取：拖动中夹取
    会在屏幕边缘产生“顶住不动”的粘滞感，松手后由调用方统一修正。
    """
    hwnd = window_handle(window)
    if sys.platform != 'win32' or not hwnd:
        return False
    origin = get_rect(hwnd)
    cursor = _cursor_pos()
    if not origin or cursor is None:
        return False
    if is_zoomed(hwnd):
        # 最大化时先还原，和普通桌面窗口的直觉一致
        try:
            window.restore()
        except Exception:
            pass
        origin = get_rect(hwnd)
        if not origin:
            return False

    offset_x = cursor[0] - origin['x']
    offset_y = cursor[1] - origin['y']
    start_x, start_y = cursor
    last_x, last_y = origin['x'], origin['y']
    moved = False

    try:
        while _left_button_down():
            point = _cursor_pos()
            if point is not None:
                cursor_x, cursor_y = point
                if not moved:
                    if abs(cursor_x - start_x) + abs(cursor_y - start_y) < DRAG_START_PX:
                        time.sleep(DRAG_FRAME_SEC)
                        continue
                    moved = True
                target_x = cursor_x - offset_x
                target_y = cursor_y - offset_y
                if target_x != last_x or target_y != last_y:
                    _user32.SetWindowPos(
                        wintypes.HWND(hwnd), None,
                        int(target_x), int(target_y), 0, 0,
                        SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
                    )
                    last_x, last_y = target_x, target_y
            time.sleep(DRAG_FRAME_SEC)
    except Exception as e:  # noqa: BLE001
        logger.debug(f"拖动窗口失败: {e}")
    return True


def start_resize(window, edge: str = 'bottom-right',
                 min_size=(200, 150)) -> bool:
    """平滑缩放窗口，阻塞到用户松手。

    和拖动一样直接 SetWindowPos，避免 WebView2 鼠标捕获导致系统
    HT* 模态缩放不跟手；同时保留右下角手柄的常见手感。
    """
    hwnd = window_handle(window)
    if sys.platform != 'win32' or not hwnd:
        return False
    edge = edge if edge in HIT_CODES else 'bottom-right'
    origin = get_rect(hwnd)
    cursor = _cursor_pos()
    if not origin or cursor is None:
        return False
    if is_zoomed(hwnd):
        try:
            window.restore()
        except Exception:
            pass
        origin = get_rect(hwnd)
        if not origin:
            return False

    min_w = max(80, int(min_size[0]))
    min_h = max(60, int(min_size[1]))
    start_x, start_y = cursor
    last = (origin['x'], origin['y'], origin['w'], origin['h'])
    moved = False

    try:
        while _left_button_down():
            point = _cursor_pos()
            if point is not None:
                if not moved:
                    if abs(point[0] - start_x) + abs(point[1] - start_y) < DRAG_START_PX:
                        time.sleep(DRAG_FRAME_SEC)
                        continue
                    moved = True
                dx = point[0] - start_x
                dy = point[1] - start_y
                left, top = origin['x'], origin['y']
                right = origin['x'] + origin['w']
                bottom = origin['y'] + origin['h']
                if 'left' in edge:
                    left = min(right - min_w, origin['x'] + dx)
                if 'right' in edge:
                    right = max(left + min_w, origin['x'] + origin['w'] + dx)
                if 'top' in edge:
                    top = min(bottom - min_h, origin['y'] + dy)
                if 'bottom' in edge:
                    bottom = max(top + min_h, origin['y'] + origin['h'] + dy)
                rect = (left, top, max(1, right - left), max(1, bottom - top))
                if rect != last:
                    _user32.SetWindowPos(
                        wintypes.HWND(hwnd), None,
                        int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3]),
                        SWP_NOZORDER | SWP_NOACTIVATE,
                    )
                    last = rect
            time.sleep(DRAG_FRAME_SEC)
    except Exception as e:  # noqa: BLE001
        logger.debug(f"缩放窗口失败: {e}")
    return True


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
