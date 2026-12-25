"""贴边隐藏（Windows）

交互模型参考成熟的“侧边栏隐藏”做法，但拖动本身仍交给系统模态循环：
- 拖动/缩放结束时判断是否贴住 左/右/上 边缘（不处理下边缘）；
- 贴住后鼠标离开窗口一小段时间，窗口平滑滑出屏幕，只留几像素方便召回；
- 鼠标碰到露出条时平滑滑回；
- 贴边期间临时置顶，离开贴边/窗口关闭时恢复原来的置顶状态。

光标检测走 Win32 GetCursorPos，不依赖 CLR，后台线程开销很小。
"""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from typing import Any, Callable, Dict, Optional

from loguru import logger

from src.web import window_bounds as wb

PEEK_PX = 6            # 收起后留在屏幕内的宽度（物理像素）
SNAP_PX = 3            # 松手时距边缘多少像素内算贴边
HIDE_DELAY = 0.35      # 鼠标离开后多久收起（秒）
POLL_SEC = 0.03        # 光标轮询间隔
ANIM_STEPS = 8
ANIM_STEP_SEC = 0.012  # 约 96ms 的收起/展开动画（八步缓出，略快于旧版 145ms）

if sys.platform == 'win32':
    from ctypes import wintypes

    _user32 = ctypes.WinDLL('user32', use_last_error=True)
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user32.GetCursorPos.restype = wintypes.BOOL


def _cursor_pos() -> Optional[tuple]:
    if sys.platform != 'win32':
        return None
    point = wintypes.POINT()
    if not _user32.GetCursorPos(ctypes.byref(point)):
        return None
    return int(point.x), int(point.y)


class EdgeDockManager:
    def __init__(self, enabled_getter: Optional[Callable[[], bool]] = None):
        self._states: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.RLock()
        self._enabled_getter = enabled_getter or (lambda: True)
        self._paused = False
        self._thread: Optional[threading.Thread] = None

    # ── 生命周期 ──

    def start(self) -> None:
        if sys.platform != 'win32' or self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._loop, name='edge-dock', daemon=True
        )
        self._thread.start()

    def suspend(self) -> None:
        """老板键/退出前：把所有贴边窗口还原并暂停自动检测。"""
        self._paused = True
        for key in list(self._states):
            self._clear(key, show=True)

    def resume(self) -> None:
        self._paused = False

    def shutdown(self) -> None:
        self._paused = True
        for key in list(self._states):
            self._clear(key, show=False)

    def clear(self, key: str, show: bool = True) -> None:
        self._clear(key, show=show)

    # ── 对外事件 ──

    def on_drag_begin(self, key: str, window: Any) -> None:
        """开始拖动：取消收起动画，把窗口还原到可见位置。"""
        if sys.platform != 'win32':
            return
        with self._lock:
            st = self._states.get(key)
            if not st:
                return
            st['dragging'] = True
            st['animating'] = False
            st['token'] = object()
            st['leave_since'] = None
            if st.get('hidden'):
                wb.set_rect(st['hwnd'], st['rect'])
                st['hidden'] = False

    def on_settle(self, key: str, window: Any) -> None:
        """拖动/缩放结束：夹回工作区并判断贴边。"""
        if sys.platform != 'win32':
            return
        try:
            from src.web.native_window import window_handle
            hwnd = window_handle(window)
        except Exception:
            hwnd = 0
        if not hwnd or not wb.is_window(hwnd):
            self._clear(key, show=False)
            return

        if self._paused or not self._enabled():
            self._clear(key, show=True)
            return
        if wb.is_zoomed(hwnd):
            self._clear(key, show=True)
            return

        rect = wb.clamp_window(hwnd, fit_size=True)
        area = wb.get_work_area(hwnd)
        if not rect or not area:
            return
        edge = wb.detect_edge(rect, area, SNAP_PX)
        if not edge:
            self._clear(key, show=True)
            return

        snapped = wb.snap_rect(rect, area, edge)
        if snapped != rect:
            wb.set_rect(hwnd, snapped)

        with self._lock:
            st = self._states.get(key)
            if st is None:
                st = {'hwnd': hwnd, 'topmost_before': None}
                self._states[key] = st
            st.update({
                'win': window,
                'hwnd': hwnd,
                'edge': edge,
                'rect': snapped,
                'hidden_rect': wb.hidden_rect(snapped, area, edge, PEEK_PX),
                'hidden': False,
                'dragging': False,
                'animating': False,
                'leave_since': None,
                'token': object(),
            })
            self._keep_topmost(st)

    def on_window_closed(self, key: str) -> None:
        # 还原到可见位置再关闭，避免前端 beforeunload 把收起后的屏幕外坐标存下来
        self._clear(key, show=True)

    # ── 内部状态 ──

    def _enabled(self) -> bool:
        if self._paused:
            return False
        try:
            return bool(self._enabled_getter())
        except Exception:
            return True

    def _clear(self, key: str, show: bool = True) -> None:
        with self._lock:
            st = self._states.pop(key, None)
            if st:
                st['token'] = object()
        if not st:
            return
        if show and st.get('hidden'):
            try:
                wb.set_rect(st['hwnd'], st['rect'])
            except Exception:
                pass
        self._restore_topmost(st)

    def _keep_topmost(self, st: Dict[str, Any]) -> None:
        """贴边状态需要置顶，否则露出条会被别的窗口盖住。"""
        hwnd = st['hwnd']
        if st.get('topmost_before') is None:
            st['topmost_before'] = wb.is_topmost(hwnd)
        try:
            wb.set_topmost(hwnd, True)
        except Exception:
            pass

    def _restore_topmost(self, st: Dict[str, Any]) -> None:
        before = st.get('topmost_before')
        if before is None:
            return
        try:
            wb.set_topmost(st['hwnd'], bool(before))
        except Exception:
            pass
        st['topmost_before'] = None

    def _in_peek_strip(self, st: Dict[str, Any], cx: int, cy: int) -> bool:
        rect = st['rect']
        area = wb.get_work_area(st['hwnd'])
        if not area:
            return False
        edge = st['edge']
        if edge == 'left':
            return (area['x'] <= cx <= area['x'] + PEEK_PX + 3
                    and rect['y'] <= cy <= rect['y'] + rect['h'])
        if edge == 'right':
            right = area['x'] + area['w']
            return (right - PEEK_PX - 3 <= cx <= right
                    and rect['y'] <= cy <= rect['y'] + rect['h'])
        if edge == 'top':
            return (rect['x'] <= cx <= rect['x'] + rect['w']
                    and area['y'] <= cy <= area['y'] + PEEK_PX + 3)
        return False

    def _animate(self, st: Dict[str, Any], target: Dict[str, int], hide: bool) -> None:
        hwnd = st['hwnd']
        token = object()
        with self._lock:
            st['token'] = token
            st['animating'] = True
        if hide:
            self._keep_topmost(st)
        try:
            start = wb.get_rect(hwnd)
            if not start:
                return
            for index in range(1, ANIM_STEPS + 1):
                with self._lock:
                    if st.get('token') is not token or st.get('dragging'):
                        return
                t = 1 - (1 - index / ANIM_STEPS) ** 3
                x = int(round(start['x'] + (target['x'] - start['x']) * t))
                y = int(round(start['y'] + (target['y'] - start['y']) * t))
                wb.set_rect(hwnd, {'x': x, 'y': y, 'w': start['w'], 'h': start['h']})
                time.sleep(ANIM_STEP_SEC)
            with self._lock:
                if st.get('token') is not token:
                    return
                st['hidden'] = bool(hide)
                st['leave_since'] = None
        finally:
            with self._lock:
                if st.get('token') is token:
                    st['animating'] = False

    # ── 轮询 ──

    def _loop(self) -> None:
        while True:
            time.sleep(POLL_SEC)
            try:
                self._tick()
            except Exception as e:  # noqa: BLE001 - 后台线程不能因为一次异常退出
                logger.debug(f"贴边检测异常: {e}")

    def _tick(self) -> None:
        if self._paused:
            return
        with self._lock:
            states = list(self._states.items())
        if not states:
            return
        if not self._enabled():
            for key, _st in states:
                self._clear(key, show=True)
            return

        cursor = _cursor_pos()
        if cursor is None:
            return
        cx, cy = cursor
        now = time.monotonic()

        for key, st in states:
            with self._lock:
                if self._states.get(key) is not st:
                    continue
                if st.get('dragging') or st.get('animating'):
                    continue
                hwnd = st['hwnd']
                hidden = bool(st.get('hidden'))
                rect = st['rect']
                hidden_rect = st['hidden_rect']
                leave_since = st.get('leave_since')

            if not wb.is_window(hwnd):
                self._clear(key, show=False)
                continue
            if wb.is_zoomed(hwnd) or wb.is_minimized(hwnd):
                self._clear(key, show=True)
                continue

            if hidden:
                if self._in_peek_strip(st, cx, cy):
                    self._animate(st, rect, hide=False)
                continue

            pad = 4
            inside = (rect['x'] - pad <= cx <= rect['x'] + rect['w'] + pad
                      and rect['y'] - pad <= cy <= rect['y'] + rect['h'] + pad)
            should_hide = False
            with self._lock:
                if self._states.get(key) is not st:
                    continue
                if inside:
                    st['leave_since'] = None
                elif leave_since is None:
                    st['leave_since'] = now
                elif now - leave_since >= HIDE_DELAY:
                    should_hide = True
            if should_hide:
                self._animate(st, hidden_rect, hide=True)

    def debug_state(self) -> Dict[str, Any]:
        """测试/排查用：返回当前贴边状态快照。"""
        with self._lock:
            return {
                key: {
                    'edge': st.get('edge'), 'hidden': st.get('hidden'),
                    'dragging': st.get('dragging'),
                }
                for key, st in self._states.items()
            }
