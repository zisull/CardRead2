"""Windows 窗口几何（全部使用屏幕物理像素）

pywebview 的 window.x / window.y / window.width 是逻辑像素，扣掉 DPI 缩放后
再和 Win32 的屏幕/工作区混用很容易错位。这里统一走 Win32 物理像素，
只在纯计算函数里处理矩形，方便单测。

非 Windows 平台所有接口返回 None / False，调用方按“不支持”处理。
"""
from __future__ import annotations

import ctypes
import sys
from typing import Dict, Optional

Rect = Dict[str, int]

MONITOR_DEFAULTTONEAREST = 2

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010

HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008

if sys.platform == 'win32':
    from ctypes import wintypes

    class RECT(ctypes.Structure):
        _fields_ = [
            ('left', ctypes.c_long),
            ('top', ctypes.c_long),
            ('right', ctypes.c_long),
            ('bottom', ctypes.c_long),
        ]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ('cbSize', ctypes.c_ulong),
            ('rcMonitor', RECT),
            ('rcWork', RECT),
            ('dwFlags', ctypes.c_ulong),
        ]

    _user32 = ctypes.WinDLL('user32', use_last_error=True)
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.MonitorFromWindow.restype = wintypes.HANDLE
    _user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
    _user32.GetMonitorInfoW.restype = wintypes.BOOL
    _user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL
    _user32.IsZoomed.argtypes = [wintypes.HWND]
    _user32.IsZoomed.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongW.restype = wintypes.LONG


# ── 查询 ──

def get_rect(hwnd: int) -> Optional[Rect]:
    if sys.platform != 'win32' or not hwnd:
        return None
    r = RECT()
    if not _user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r)):
        return None
    return {
        'x': int(r.left), 'y': int(r.top),
        'w': max(1, int(r.right - r.left)),
        'h': max(1, int(r.bottom - r.top)),
    }


def get_work_area(hwnd: int) -> Optional[Rect]:
    """窗口所在显示器的工作区（已去掉任务栏）。"""
    if sys.platform != 'win32' or not hwnd:
        return None
    monitor = _user32.MonitorFromWindow(wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST)
    if not monitor:
        return None
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if not _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return None
    r = info.rcWork
    return {
        'x': int(r.left), 'y': int(r.top),
        'w': max(1, int(r.right - r.left)),
        'h': max(1, int(r.bottom - r.top)),
    }


def is_window(hwnd: int) -> bool:
    if sys.platform != 'win32' or not hwnd:
        return False
    return bool(_user32.IsWindow(wintypes.HWND(hwnd)))


def is_zoomed(hwnd: int) -> bool:
    if sys.platform != 'win32' or not hwnd:
        return False
    return bool(_user32.IsZoomed(wintypes.HWND(hwnd)))


def is_minimized(hwnd: int) -> bool:
    if sys.platform != 'win32' or not hwnd:
        return False
    return bool(_user32.IsIconic(wintypes.HWND(hwnd)))


def is_topmost(hwnd: int) -> bool:
    if sys.platform != 'win32' or not hwnd:
        return False
    style = _user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
    return bool(style & WS_EX_TOPMOST)


# ── 修改 ──

def set_rect(hwnd: int, rect: Rect) -> bool:
    """移动并设置尺寸（不改变 Z 序、不抢焦点）。"""
    if sys.platform != 'win32' or not hwnd:
        return False
    return bool(_user32.SetWindowPos(
        wintypes.HWND(hwnd), None,
        int(rect['x']), int(rect['y']), int(rect['w']), int(rect['h']),
        SWP_NOZORDER | SWP_NOACTIVATE,
    ))


def move_to(hwnd: int, x: int, y: int) -> bool:
    """只移动，不改尺寸。"""
    if sys.platform != 'win32' or not hwnd:
        return False
    return bool(_user32.SetWindowPos(
        wintypes.HWND(hwnd), None, int(x), int(y), 0, 0,
        SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
    ))


def set_topmost(hwnd: int, value: bool) -> bool:
    if sys.platform != 'win32' or not hwnd:
        return False
    insert_after = HWND_TOPMOST if value else HWND_NOTOPMOST
    return bool(_user32.SetWindowPos(
        wintypes.HWND(hwnd), insert_after, 0, 0, 0, 0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
    ))


# ── 纯计算 ──

def clamp_rect(rect: Rect, area: Rect, fit_size: bool = False) -> Rect:
    """把矩形限制在工作区内。

    fit_size=False：只挪位置，尺寸保持不变（拖动过程中用，避免窗口被瞬间改小）。
    fit_size=True：窗口比工作区还大时，先把尺寸压到工作区内。
    """
    w = int(rect['w'])
    h = int(rect['h'])
    if fit_size:
        w = min(w, int(area['w']))
        h = min(h, int(area['h']))
    if w >= int(area['w']):
        x = int(area['x'])
    else:
        x = min(max(int(rect['x']), int(area['x'])), int(area['x']) + int(area['w']) - w)
    if h >= int(area['h']):
        y = int(area['y'])
    else:
        y = min(max(int(rect['y']), int(area['y'])), int(area['y']) + int(area['h']) - h)
    return {'x': x, 'y': y, 'w': w, 'h': h}


def clamp_window(hwnd: int, fit_size: bool = False) -> Optional[Rect]:
    """读取当前矩形并夹回工作区；返回夹取后的矩形（已无需调整时也返回）。"""
    rect = get_rect(hwnd)
    area = get_work_area(hwnd)
    if not rect or not area:
        return rect
    if is_zoomed(hwnd) or is_minimized(hwnd):
        return rect
    fixed = clamp_rect(rect, area, fit_size=fit_size)
    if fixed != rect:
        set_rect(hwnd, fixed)
    return fixed


def detect_edge(rect: Rect, area: Rect, threshold: int = 2) -> Optional[str]:
    """判断窗口是否贴住左/右/上边缘。

    窗口几乎铺满工作区时视为最大化，不参与贴边（否则鼠标一离开就整窗收起）。
    """
    if rect['w'] >= area['w'] - 2 and rect['h'] >= area['h'] - 2:
        return None
    if rect['x'] <= area['x'] + threshold:
        return 'left'
    if rect['x'] + rect['w'] >= area['x'] + area['w'] - threshold:
        return 'right'
    if rect['y'] <= area['y'] + threshold:
        return 'top'
    return None


def snap_rect(rect: Rect, area: Rect, edge: str) -> Rect:
    """把窗口完全贴合到指定边缘。"""
    snapped = dict(rect)
    if edge == 'left':
        snapped['x'] = int(area['x'])
    elif edge == 'right':
        snapped['x'] = int(area['x']) + int(area['w']) - int(rect['w'])
    elif edge == 'top':
        snapped['y'] = int(area['y'])
    return snapped


def hidden_rect(rect: Rect, area: Rect, edge: str, peek: int) -> Rect:
    """贴边收起后的位置：只留 peek 像素在屏幕内。"""
    hidden = dict(rect)
    if edge == 'left':
        hidden['x'] = int(area['x']) - int(rect['w']) + peek
    elif edge == 'right':
        hidden['x'] = int(area['x']) + int(area['w']) - peek
    elif edge == 'top':
        hidden['y'] = int(area['y']) - int(rect['h']) + peek
    return hidden
