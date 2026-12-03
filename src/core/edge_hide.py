"""贴边隐藏（Windows）

设计取舍，都是踩过坑后的结论：

1. 只做左右边。上下贴边和阅读滚动/标题栏拖动抢手势，收益低、误触高。
2. 全部几何用物理像素（Win32 的 GetWindowRect / GetMonitorInfo），
   不碰 pywebview 的逻辑像素——HiDPI 150% 下两者不一致，混用会错位。
3. 松手后等 250ms 再判断，避免把「拖拽中途路过边缘」当成吸附意图。
4. 鼠标左键按住时一律不动，让系统拖动/缩放完全优先。
5. 缩回只留 8px 把手（可见），不是隐形 4px——找不到窗口是最劝退的体验。
6. 控制器是纯状态机 + 注入的探测函数，便于在没有真实窗口的环境里测。
"""
import ctypes
import sys
import threading
import time

from loguru import logger

# Linux 没有 ctypes.wintypes，不能放在模块顶层；_Win32 只在 Windows 构造
if sys.platform == 'win32':
    from ctypes import wintypes

# 距离屏幕边缘多近算「想贴边」（物理像素）
SNAP_MARGIN = 12
# 缩回后留在屏幕上可见的宽度
STRIP_WIDTH = 8
# 鼠标进到把手内多深算「要唤回」
EXPAND_TOLERANCE = 4
# 松手后等待稳定再判断吸附
SETTLE_MS = 250
# 轮询间隔：60ms 足够跟手，又不至于空转烧 CPU
TICK_SECONDS = 0.06

VK_LBUTTON = 0x01
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
MONITOR_DEFAULTTONEAREST = 0x00000002


# ── 纯几何：可单测 ──

def is_maximized(rect, work, tolerance=2):
    """窗口是否已占满工作区（最大化时不应贴边/缩回）"""
    return (abs(rect[0] - work[0]) <= tolerance and abs(rect[1] - work[1]) <= tolerance
            and abs(rect[2] - work[2]) <= tolerance and abs(rect[3] - work[3]) <= tolerance)


def detect_edge(rect, work, margin=SNAP_MARGIN):
    """窗口贴到哪条边（只认左右），返回 'left' / 'right' / None"""
    left, _top, right, _bottom = rect
    work_left, _t, work_right, _b = work
    if abs(left - work_left) <= margin:
        return 'left'
    if abs(work_right - right) <= margin:
        return 'right'
    return None


def collapsed_x(rect, work, edge, strip=STRIP_WIDTH):
    """缩回后窗口左上角的 x"""
    left, _t, right, _b = rect
    width = right - left
    work_left, _wl_t, work_right, _wb = work
    if edge == 'left':
        return work_left - width + strip
    return work_right - strip


def expanded_x(rect, work, edge):
    left, _t, right, _b = rect
    width = right - left
    work_left, _wl_t, work_right, _wb = work
    return work_left if edge == 'left' else work_right - width


def cursor_in_strip(cursor, rect, work, edge, strip=STRIP_WIDTH, tolerance=EXPAND_TOLERANCE):
    """光标是否落在缩回后的把手上"""
    cx, cy = cursor
    left, top, right, bottom = rect
    if cy < top or cy > bottom:
        return False
    if edge == 'right':
        strip_left = work[2] - strip - tolerance
        return cx >= strip_left
    if edge == 'left':
        strip_right = work[0] + strip + tolerance
        return cx <= strip_right
    return False


def cursor_outside(cursor, rect, margin=6):
    cx, cy = cursor
    left, top, right, bottom = rect
    return cx < left - margin or cx > right + margin or cy < top - margin or cy > bottom + margin


# ── Win32 探测（真实环境用） ──

class _Win32:

    def __init__(self, hwnd: int):
        self.hwnd = hwnd
        self.user32 = ctypes.windll.user32

    def rect(self):
        r = wintypes.RECT()
        if not self.user32.GetWindowRect(wintypes.HWND(self.hwnd), ctypes.byref(r)):
            return None
        return (r.left, r.top, r.right, r.bottom)

    def workarea(self):
        MONITORINFO = type('MONITORINFO', (ctypes.Structure,), {
            '_fields_': [('cbSize', wintypes.DWORD), ('rcMonitor', wintypes.RECT),
                         ('rcWork', wintypes.RECT), ('dwFlags', wintypes.DWORD)]
        })
        hmon = self.user32.MonitorFromWindow(wintypes.HWND(self.hwnd), MONITOR_DEFAULTTONEAREST)
        if not hmon:
            return None
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not self.user32.GetMonitorInfoW(wintypes.HMONITOR(hmon), ctypes.byref(info)):
            return None
        w = info.rcWork
        return (w.left, w.top, w.right, w.bottom)

    def cursor(self):
        pt = wintypes.POINT()
        if not self.user32.GetCursorPos(ctypes.byref(pt)):
            return None
        return (pt.x, pt.y)

    def left_down(self):
        return bool(self.user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)

    def move_x(self, x: int):
        r = self.rect()
        if not r:
            return False
        ok = self.user32.SetWindowPos(
            wintypes.HWND(self.hwnd), wintypes.HWND(0), int(x), int(r[1]), 0, 0,
            SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
        return bool(ok)


# ── 控制器 ──

class EdgeHideController:
    """贴边隐藏状态机

    probe 可注入，默认用 Win32；测试时换成假窗口即可无 UI 跑。
    """

    def __init__(self, probe=None, enabled=False, delay_ms=1200, on_collapsed=None):
        self.probe = probe
        self.enabled = bool(enabled)
        self.delay_ms = int(delay_ms)
        self.on_collapsed = on_collapsed
        self.edge = None
        self.collapsed = False
        self._last_rect = None
        self._locked_work = None
        self._settle_since = 0.0
        self._outside_since = None
        self._thread = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

    # 对外状态
    def state(self):
        return {'enabled': self.enabled, 'delay_ms': self.delay_ms,
                'edge': self.edge, 'collapsed': self.collapsed}

    def configure(self, enabled=None, delay_ms=None):
        with self._lock:
            if enabled is not None:
                self.enabled = bool(enabled)
                if not self.enabled:
                    if self.collapsed:
                        self._expand_locked()
                    self.edge = None
            if delay_ms is not None:
                self.delay_ms = max(300, min(5000, int(delay_ms)))

    def expand(self):
        with self._lock:
            self._expand_locked()

    def collapse(self):
        with self._lock:
            self._collapse_locked()

    # 内部
    def _expand_locked(self):
        if not self.collapsed:
            return
        rect = self.probe.rect() if self.probe else None
        # 缩回状态下窗口大部分在屏幕外，MonitorFromWindow 可能指向隔壁显示器，
        # 所以展开必须用缩回时记住的那块屏幕
        work = self._locked_work or (self.probe.workarea() if self.probe else None)
        if rect and work and self.edge:
            self.probe.move_x(expanded_x(rect, work, self.edge))
        self.collapsed = False
        self._outside_since = None
        self._notify_ui()

    def _collapse_locked(self):
        if self.collapsed or not self.edge or not self.probe:
            return
        rect = self.probe.rect()
        # 已贴边时一律沿用吸附时记住的那块工作区，避免窗口半出屏后取到别的值
        work = self._locked_work or self.probe.workarea()
        if rect and work:
            self._locked_work = work
            self.probe.move_x(collapsed_x(rect, work, self.edge))
            self.collapsed = True
            self._outside_since = None
            self._notify_ui()

    def _notify_ui(self):
        if not self.on_collapsed:
            return
        try:
            self.on_collapsed(self.collapsed, self.edge)
        except Exception as e:  # 前端通知失败不影响主流程
            logger.debug(f"贴边状态通知前端失败: {e}")

    def tick(self, now=None, force=False):
        """跑一次状态判断；返回是否发生了吸附/缩回/展开

        force=True 用于手动触发（设置页「试一下」），跳过「等松手稳定」的判断。
        """
        if not self.enabled or not self.probe:
            return False
        now = time.monotonic() if now is None else now
        rect = self.probe.rect()
        work = self.probe.workarea()
        cursor = self.probe.cursor()
        if not rect or not work or not cursor:
            return False
        if rect != self._last_rect:
            self._last_rect = rect
            self._settle_since = now
        # 鼠标按着（拖动/点选）时彻底让路
        if self.probe.left_down():
            self._outside_since = None
            return False
        # 最大化时不该贴边，也不该缩回
        if is_maximized(rect, work):
            if self.collapsed:
                with self._lock:
                    self._expand_locked()
            return False

        with self._lock:
            # 缩回状态下的唤回不受「等稳定」限制：手一碰到把手就该弹出来
            if self.collapsed:
                if cursor_in_strip(cursor, rect, self._locked_work or work, self.edge):
                    self._expand_locked()
                    return True
                return False

            if not force and (now - self._settle_since) * 1000 < SETTLE_MS:
                return False

            if not self.edge:
                edge = detect_edge(rect, work)
                if edge:
                    self._locked_work = work
                    self.probe.move_x(expanded_x(rect, work, edge))
                    self.edge = edge
                    self._last_rect = None
                    return True
                return False

            # 已贴边：鼠标离开窗口一段时间就缩回
            if cursor_outside(cursor, rect):
                if self._outside_since is None:
                    self._outside_since = now
                elif (now - self._outside_since) * 1000 >= self.delay_ms:
                    self._collapse_locked()
                    return True
                return False

            self._outside_since = None
            # 窗口被拖离边缘就取消贴边
            if detect_edge(rect, work) is None:
                self.edge = None
                self._locked_work = None
            return False

    # 线程
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name='edge-hide', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        while not self._stop.is_set():
            try:
                if self.enabled:
                    self.tick()
            except Exception as e:  # 线程不能因为一次探测失败就退出
                logger.debug(f"贴边检测异常: {e}")
            time.sleep(TICK_SECONDS)


def make_probe(hwnd: int):
    """真实环境的探针；非 Windows 返回 None"""
    if sys.platform != 'win32' or not hwnd:
        return None
    return _Win32(hwnd)
