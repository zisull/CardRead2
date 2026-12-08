"""Windows 托盘图标（无第三方依赖）

用 Shell_NotifyIconW + 一个隐藏消息窗口实现托盘常驻，支持：
- 左键单击回调（用于快速显示/隐藏窗口）
- 右键弹出菜单（显示主窗口 / 隐藏所有窗口 / 退出）

接口刻意保持很小：`TrayIcon(callback).start()/stop()`，
真正的窗口操作由 Api 的回调决定，模块本身不碰 pywebview。
非 Windows 平台 `available()` 返回 False，调用方直接跳过。
"""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from typing import Callable, Optional

from loguru import logger

if sys.platform == 'win32':
    from ctypes import wintypes

    _user32 = ctypes.WinDLL('user32', use_last_error=True)
    _shell32 = ctypes.WinDLL('shell32', use_last_error=True)
    _kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)

    WM_DESTROY = 0x0002
    WM_CLOSE = 0x0010
    WM_CONTEXTMENU = 0x007B
    WM_NULL = 0x0000
    WM_LBUTTONUP = 0x0202
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205

    WM_APP_TRAY = 0x8000 + 0x51

    NIM_ADD = 0x00000000
    NIM_MODIFY = 0x00000001
    NIM_DELETE = 0x00000002

    NIF_MESSAGE = 0x00000001
    NIF_ICON = 0x00000002
    NIF_TIP = 0x00000004

    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x00000010
    LR_DEFAULTSIZE = 0x00000040
    IDI_APPLICATION = 32512

    MF_STRING = 0x00000000
    MF_SEPARATOR = 0x00000800
    TPM_RETURNCMD = 0x0100
    TPM_RIGHTBUTTON = 0x0002
    TPM_LEFTALIGN = 0x0000
    TPM_TOPALIGN = 0x0000

    ID_SHOW = 1001
    ID_HIDE_ALL = 1002
    ID_QUIT = 1003

    class GUID(ctypes.Structure):
        _fields_ = [
            ('Data1', wintypes.DWORD),
            ('Data2', wintypes.WORD),
            ('Data3', wintypes.WORD),
            ('Data4', ctypes.c_ubyte * 8),
        ]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ('cbSize', wintypes.DWORD),
            ('hWnd', wintypes.HWND),
            ('uID', wintypes.UINT),
            ('uFlags', wintypes.UINT),
            ('uCallbackMessage', wintypes.UINT),
            ('hIcon', wintypes.HICON),
            ('szTip', wintypes.WCHAR * 128),
            ('dwState', wintypes.DWORD),
            ('dwStateMask', wintypes.DWORD),
            ('szInfo', wintypes.WCHAR * 256),
            ('uVersion', wintypes.UINT),
            ('szInfoTitle', wintypes.WCHAR * 64),
            ('dwInfoFlags', wintypes.DWORD),
            ('guidItem', GUID),
            ('hBalloonIcon', wintypes.HICON),
        ]

    WNDPROC = ctypes.WINFUNCTYPE(
        ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
        wintypes.WPARAM, wintypes.LPARAM,
    )

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ('style', wintypes.UINT),
            ('lpfnWndProc', WNDPROC),
            ('cbClsExtra', ctypes.c_int),
            ('cbWndExtra', ctypes.c_int),
            ('hInstance', wintypes.HINSTANCE),
            ('hIcon', wintypes.HICON),
            ('hCursor', wintypes.HANDLE),
            ('hbrBackground', wintypes.HBRUSH),
            ('lpszMenuName', wintypes.LPCWSTR),
            ('lpszClassName', wintypes.LPCWSTR),
        ]

    _user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    _user32.RegisterClassW.restype = wintypes.ATOM
    _user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p,
    ]
    _user32.CreateWindowExW.restype = wintypes.HWND
    _user32.DefWindowProcW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    ]
    _user32.DefWindowProcW.restype = ctypes.c_ssize_t
    _user32.DestroyWindow.argtypes = [wintypes.HWND]
    _user32.DestroyWindow.restype = wintypes.BOOL
    _user32.PostMessageW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    ]
    _user32.PostMessageW.restype = wintypes.BOOL
    _user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
    ]
    _user32.GetMessageW.restype = wintypes.BOOL
    _user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _user32.DispatchMessageW.restype = ctypes.c_ssize_t
    _user32.PostQuitMessage.argtypes = [ctypes.c_int]
    _user32.LoadImageW.argtypes = [
        wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    _user32.LoadImageW.restype = wintypes.HANDLE
    _user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    _user32.LoadIconW.restype = wintypes.HICON
    _user32.DestroyIcon.argtypes = [wintypes.HICON]
    _user32.CreatePopupMenu.restype = wintypes.HMENU
    _user32.AppendMenuW.argtypes = [
        wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR,
    ]
    _user32.AppendMenuW.restype = wintypes.BOOL
    _user32.DestroyMenu.argtypes = [wintypes.HMENU]
    _user32.DestroyMenu.restype = wintypes.BOOL
    _user32.TrackPopupMenu.argtypes = [
        wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, wintypes.HWND, ctypes.c_void_p,
    ]
    _user32.TrackPopupMenu.restype = wintypes.UINT
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user32.GetCursorPos.restype = wintypes.BOOL
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.SetForegroundWindow.restype = wintypes.BOOL
    _kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    _kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    _shell32.Shell_NotifyIconW.argtypes = [
        wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW),
    ]
    _shell32.Shell_NotifyIconW.restype = wintypes.BOOL


def available() -> bool:
    return sys.platform == 'win32'


class TrayIcon:
    """托盘图标生命周期封装；回调在独立线程执行，避免阻塞消息循环。"""

    def __init__(self, callback: Callable[[str], None],
                 tooltip: str = 'Cardread Pro',
                 icon_path: Optional[str] = None):
        self._callback = callback
        self._tooltip = tooltip
        self._icon_path = icon_path
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._hwnd = 0
        self._icon = 0
        self._class_name = f'CardreadTray_{id(self)}_{time.time_ns()}'
        self._wndproc = None  # 持有引用，否则回调会被 GC

    # ── 生命周期 ──

    def start(self) -> bool:
        if not available():
            return False
        if self._thread is not None and self._thread.is_alive():
            return True
        self._ready.clear()
        self._thread = threading.Thread(
            target=self._run, name='tray-icon', daemon=True,
        )
        self._thread.start()
        return self._ready.wait(2.0)

    def stop(self) -> None:
        thread = self._thread
        hwnd = int(self._hwnd or 0)
        if not hwnd and thread is not None and thread.is_alive():
            # 启动过程中就被要求停止：等窗口创建好再投递关闭消息
            self._ready.wait(1.0)
            hwnd = int(self._hwnd or 0)
        if hwnd and available():
            try:
                _user32.PostMessageW(wintypes.HWND(hwnd), WM_CLOSE, 0, 0)
            except Exception:
                pass
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(1.0)
        self._thread = None

    # ── 内部 ──

    def _emit(self, action: str) -> None:
        if not self._callback:
            return
        threading.Thread(
            target=self._safe_callback, args=(action,), daemon=True,
        ).start()

    def _safe_callback(self, action: str) -> None:
        try:
            self._callback(action)
        except Exception as e:  # noqa: BLE001
            logger.debug(f"托盘命令执行失败({action}): {e}")

    def _load_icon(self) -> int:
        if self._icon_path:
            try:
                handle = _user32.LoadImageW(
                    None, self._icon_path, IMAGE_ICON, 0, 0,
                    LR_LOADFROMFILE | LR_DEFAULTSIZE,
                )
                if handle:
                    return int(handle)
            except Exception as e:
                logger.debug(f"加载托盘图标失败: {e}")
        try:
            return int(_user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION)))
        except Exception:
            return 0

    def _fill(self, data: NOTIFYICONDATAW) -> None:
        data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        data.hWnd = wintypes.HWND(self._hwnd)
        data.uID = 1
        data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        data.uCallbackMessage = WM_APP_TRAY
        data.hIcon = wintypes.HICON(self._icon)
        data.szTip = (self._tooltip or 'Cardread Pro')[:127]

    def _add_icon(self) -> bool:
        data = NOTIFYICONDATAW()
        self._fill(data)
        return bool(_shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(data)))

    def _remove_icon(self) -> None:
        if not self._hwnd:
            return
        try:
            data = NOTIFYICONDATAW()
            self._fill(data)
            _shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(data))
        except Exception:
            pass

    def _show_menu(self) -> None:
        try:
            menu = _user32.CreatePopupMenu()
            if not menu:
                return
            try:
                _user32.AppendMenuW(menu, MF_STRING, ID_SHOW, '显示主窗口')
                _user32.AppendMenuW(menu, MF_STRING, ID_HIDE_ALL, '隐藏所有窗口')
                _user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
                _user32.AppendMenuW(menu, MF_STRING, ID_QUIT, '退出')
                point = wintypes.POINT()
                _user32.GetCursorPos(ctypes.byref(point))
                _user32.SetForegroundWindow(wintypes.HWND(self._hwnd))
                command = _user32.TrackPopupMenu(
                    menu, TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_LEFTALIGN | TPM_TOPALIGN,
                    point.x, point.y, 0, wintypes.HWND(self._hwnd), None,
                )
            finally:
                _user32.DestroyMenu(menu)
            # 菜单关闭后补一条空消息，避免托盘菜单残留
            _user32.PostMessageW(wintypes.HWND(self._hwnd), WM_NULL, 0, 0)
            actions = {ID_SHOW: 'show', ID_HIDE_ALL: 'hide_all', ID_QUIT: 'quit'}
            action = actions.get(int(command))
            if action:
                self._emit(action)
        except Exception as e:  # noqa: BLE001
            logger.debug(f"托盘菜单失败: {e}")

    def _run(self) -> None:
        try:
            instance = _kernel32.GetModuleHandleW(None)
            self._wndproc = WNDPROC(self._window_proc)
            wc = WNDCLASSW()
            wc.style = 0
            wc.lpfnWndProc = self._wndproc
            wc.cbClsExtra = 0
            wc.cbWndExtra = 0
            wc.hInstance = instance
            wc.hIcon = 0
            wc.hCursor = 0
            wc.hbrBackground = 0
            wc.lpszMenuName = None
            wc.lpszClassName = self._class_name
            if not _user32.RegisterClassW(ctypes.byref(wc)):
                logger.debug("托盘窗口类注册失败")
                return

            self._icon = self._load_icon()
            hwnd = _user32.CreateWindowExW(
                0, self._class_name, self._tooltip, 0,
                0, 0, 0, 0, None, None, instance, None,
            )
            if not hwnd:
                logger.debug("托盘隐藏窗口创建失败")
                return
            self._hwnd = int(hwnd)
            if not self._add_icon():
                logger.debug("Shell_NotifyIcon 添加托盘图标失败")
                return
            self._ready.set()

            msg = wintypes.MSG()
            while True:
                ret = _user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret == 0 or ret == -1:
                    break
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as e:  # noqa: BLE001
            logger.debug(f"托盘线程异常: {e}")
        finally:
            self._remove_icon()
            if self._hwnd:
                try:
                    _user32.DestroyWindow(wintypes.HWND(self._hwnd))
                except Exception:
                    pass
            if self._icon:
                try:
                    _user32.DestroyIcon(wintypes.HICON(self._icon))
                except Exception:
                    pass
            self._hwnd = 0
            self._icon = 0

    def _window_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_APP_TRAY:
            event = int(lparam) & 0xFFFF
            if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                self._emit('toggle')
            elif event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                self._show_menu()
            return 0
        if msg == WM_CLOSE:
            # 先移除托盘图标，再销毁窗口；否则 NIM_DELETE 拿到的是失效句柄，
            # Windows 会留下一个点到就消失的“幽灵图标”
            self._remove_icon()
            _user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            _user32.PostQuitMessage(0)
            return 0
        return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)
