"""老板键与贴边隐藏 Mixin

从 api_windows.py 拆出：快捷键解析、全局老板键、贴边隐藏状态。
"""
import sys
import threading
import time
from contextlib import suppress
from typing import Any, Dict, Optional

from loguru import logger


# ── 老板键：快捷键解析 ──

_MOD_ALT = 0x0001
_MOD_CONTROL = 0x0002
_MOD_SHIFT = 0x0004
_MOD_WIN = 0x0008
_MOD_NOREPEAT = 0x4000
_WM_HOTKEY = 0x0312
_WM_APP_SET_BOSS_HOTKEY = 0x8000 + 0x21

_HOTKEY_MODIFIERS = {
    'ctrl': (_MOD_CONTROL, 'Ctrl'),
    'control': (_MOD_CONTROL, 'Ctrl'),
    'alt': (_MOD_ALT, 'Alt'),
    'shift': (_MOD_SHIFT, 'Shift'),
    'win': (_MOD_WIN, 'Win'),
    'windows': (_MOD_WIN, 'Win'),
    'meta': (_MOD_WIN, 'Win'),
    'super': (_MOD_WIN, 'Win'),
}


def _build_hotkey_key_table() -> Dict[str, Any]:
    table: Dict[str, Any] = {}
    for i in range(26):
        name = chr(65 + i)
        table[name] = (name, 0x41 + i)
    for i in range(10):
        table[str(i)] = (str(i), 0x30 + i)
    for i in range(1, 25):
        name = f'F{i}'
        table[name] = (name, 0x70 + i - 1)
    for i in range(10):
        table[f'NUM{i}'] = (f'Num{i}', 0x60 + i)
    table.update({
        'SPACE': ('Space', 0x20),
        'TAB': ('Tab', 0x09),
        'ENTER': ('Enter', 0x0D),
        'RETURN': ('Enter', 0x0D),
        'BACKSPACE': ('Backspace', 0x08),
        'DELETE': ('Delete', 0x2E),
        'DEL': ('Delete', 0x2E),
        'INSERT': ('Insert', 0x2D),
        'INS': ('Insert', 0x2D),
        'HOME': ('Home', 0x24),
        'END': ('End', 0x23),
        'PAGEUP': ('PageUp', 0x21),
        'PAGEDOWN': ('PageDown', 0x22),
        'LEFT': ('Left', 0x25),
        'UP': ('Up', 0x26),
        'RIGHT': ('Right', 0x27),
        'DOWN': ('Down', 0x28),
        '-': ('-', 0xBD),
        '=': ('=', 0xBB),
        '[': ('[', 0xDB),
        ']': (']', 0xDD),
        '\\': ('\\', 0xDC),
        ';': (';', 0xBA),
        "'": ("'", 0xDE),
        '`': ('`', 0xC0),
        ',': (',', 0xBC),
        '.': ('.', 0xBE),
        '/': ('/', 0xBF),
    })
    return table


_HOTKEY_KEYS = _build_hotkey_key_table()


def parse_hotkey(spec: Any):
    """把 "Ctrl+Alt+F11" 解析为 (Win32 修饰符, 虚拟键码, 规范写法)。

    非法或不安全的组合抛 ValueError：字母/数字不能裸绑，避免抢占普通输入；
    F1-F24 允许单独作为老板键。
    """
    text = str(spec or '').strip()
    if not text:
        raise ValueError('快捷键不能为空')
    mods = 0
    key = None
    for raw in text.split('+'):
        part = raw.strip()
        if not part:
            continue
        low = part.lower()
        if low in _HOTKEY_MODIFIERS:
            mods |= _HOTKEY_MODIFIERS[low][0]
            continue
        info = _HOTKEY_KEYS.get(part.upper())
        if info is None:
            raise ValueError(f'不支持的按键: {part}')
        if key is not None:
            raise ValueError('只能包含一个主键')
        key = info
    if key is None:
        raise ValueError('缺少主键，请再按一个按键')
    name, vk = key
    is_function = 0x70 <= vk <= 0x87
    if not is_function and not (mods & (_MOD_CONTROL | _MOD_ALT | _MOD_WIN)):
        raise ValueError('字母/数字快捷键需要配合 Ctrl / Alt / Win（F1-F24 可单独使用）')
    order = [
        (_MOD_CONTROL, 'Ctrl'), (_MOD_ALT, 'Alt'),
        (_MOD_SHIFT, 'Shift'), (_MOD_WIN, 'Win'),
    ]
    names = [label for bit, label in order if mods & bit]
    names.append(name)
    return mods, vk, '+'.join(names)


class HotkeyMixin:
    """贴边隐藏与全局老板键"""

    # ── 贴边隐藏 / 老板键 ──

    def _init_window_behavior(self) -> None:
        """启动时初始化窗口行为状态并注册全局老板键。"""
        self._boss_hidden = False
        self._boss_saved_topmost: Dict[Any, bool] = {}
        self._boss_saved_visible: Dict[Any, bool] = {}
        self._boss_last_ts = 0.0
        self._boss_capture_until = 0.0
        self._edge_dock = None
        self._start_boss_hotkey()

    def _ensure_edge_dock(self):
        if getattr(self, '_edge_dock', None) is None:
            from src.web.edge_dock import EdgeDockManager
            self._edge_dock = EdgeDockManager(
                enabled_getter=lambda: bool(
                    self._data_store.get_setting('edge_hide_enabled', True)
                )
            )
            self._edge_dock.start()
        return self._edge_dock

    def _edge_dock_begin(self, key: str, window) -> None:
        if window is None:
            return
        with suppress(Exception):
            self._ensure_edge_dock().on_drag_begin(key, window)

    def _edge_dock_settle(self, key: str, window) -> None:
        if window is None:
            return
        with suppress(Exception):
            self._ensure_edge_dock().on_settle(key, window)

    def _start_boss_hotkey(self) -> None:
        """启动老板键消息线程；支持运行时更新快捷键。"""
        if sys.platform != 'win32':
            return
        try:
            import ctypes
            from ctypes import wintypes
        except Exception:
            return

        self._boss_hotkey_lock = threading.Lock()
        self._boss_hotkey_result: Optional[Dict[str, Any]] = None
        self._boss_hotkey_event = threading.Event()
        self._boss_hotkey_pending: Optional[str] = None
        self._boss_hotkey_tid = 0
        self._boss_active_hotkey = ''
        hotkey_id = 0x4253

        def _loop():
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            self._boss_hotkey_tid = int(kernel32.GetCurrentThreadId())

            def _apply(spec: Optional[str] = None) -> Dict[str, Any]:
                old = self._boss_active_hotkey
                if spec is None:
                    spec = self._data_store.get_setting('boss_hotkey', 'F11')
                try:
                    mods, vk, normalized = parse_hotkey(spec)
                except ValueError as e:
                    return {'ok': False, 'error': str(e)}
                if normalized == old:
                    return {'ok': True, 'hotkey': normalized}
                user32.UnregisterHotKey(None, hotkey_id)
                if user32.RegisterHotKey(None, hotkey_id, mods | _MOD_NOREPEAT, vk):
                    self._boss_active_hotkey = normalized
                    return {'ok': True, 'hotkey': normalized}
                # 新键失败时把旧键恢复，避免老板键彻底失效
                if old:
                    try:
                        omods, ovk, _ = parse_hotkey(old)
                        user32.RegisterHotKey(None, hotkey_id, omods | _MOD_NOREPEAT, ovk)
                    except Exception:
                        pass
                return {'ok': False, 'error': f'快捷键 {normalized} 已被其它程序占用'}

            initial = _apply()
            if initial.get('ok'):
                logger.info(f"老板键已注册: {initial['hotkey']}")
            else:
                logger.warning(f"老板键注册失败: {initial.get('error')}")

            msg = wintypes.MSG()
            try:
                while True:
                    ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                    if ret == 0 or ret == -1:
                        break
                    if msg.message == _WM_HOTKEY:
                        if time.time() < self._boss_capture_until:
                            continue
                        try:
                            if self._data_store.get_setting('boss_key_enabled', True):
                                self.boss_key_toggle()
                        except Exception as e:
                            logger.debug(f"老板键触发失败: {e}")
                    elif msg.message == _WM_APP_SET_BOSS_HOTKEY:
                        with self._boss_hotkey_lock:
                            pending = self._boss_hotkey_pending
                        result = _apply(pending)
                        if result.get('ok'):
                            logger.info(f"老板键已更新: {result['hotkey']}")
                        else:
                            logger.warning(f"老板键更新失败: {result.get('error')}")
                        with self._boss_hotkey_lock:
                            self._boss_hotkey_result = result
                        self._boss_hotkey_event.set()
                    else:
                        user32.TranslateMessage(ctypes.byref(msg))
                        user32.DispatchMessageW(ctypes.byref(msg))
            finally:
                with suppress(Exception):
                    user32.UnregisterHotKey(None, hotkey_id)

        threading.Thread(target=_loop, name='boss-hotkey', daemon=True).start()

    def set_boss_hotkey(self, hotkey: str) -> Dict[str, Any]:
        """注册/更新老板键。由设置页按下组合键后调用。"""
        if sys.platform != 'win32':
            return {'ok': False, 'error': '仅 Windows 支持全局快捷键'}
        try:
            _mods, _vk, normalized = parse_hotkey(hotkey)
        except ValueError as e:
            return {'ok': False, 'error': str(e)}
        if not getattr(self, '_boss_hotkey_tid', 0):
            return {'ok': False, 'error': '快捷键服务尚未就绪，请稍后重试'}
        import ctypes
        with self._boss_hotkey_lock:
            self._boss_hotkey_pending = normalized
            self._boss_hotkey_result = None
            self._boss_hotkey_event.clear()
            tid = int(self._boss_hotkey_tid)
        if not ctypes.windll.user32.PostThreadMessageW(tid, _WM_APP_SET_BOSS_HOTKEY, 0, 0):
            return {'ok': False, 'error': '注册快捷键失败'}
        if not self._boss_hotkey_event.wait(2.0):
            return {'ok': False, 'error': '注册快捷键超时'}
        with self._boss_hotkey_lock:
            result = self._boss_hotkey_result or {'ok': False, 'error': '注册快捷键失败'}
        if result.get('ok'):
            self._data_store.set_setting('boss_hotkey', result['hotkey'])
            with suppress(Exception):
                self._save_deferred(delay=0.5)
        return result

    def begin_boss_hotkey_capture(self) -> bool:
        """设置页开始录制快捷键：录制期间忽略现有老板键，避免误触发。"""
        self._boss_capture_until = time.time() + 30
        return True

    def end_boss_hotkey_capture(self) -> bool:
        self._boss_capture_until = 0.0
        return True

    def _all_app_windows(self):
        """主窗 + 阅读窗 + 便签窗口，供老板键统一隐藏/恢复。"""
        items = []
        main = getattr(self, '_window', None)
        if main is not None:
            items.append(('main', main))
        with self._windows_lock:
            for name, win in self._reader_windows.items():
                items.append(('reader:' + name, win))
            for note_id, win in getattr(self, '_note_editor_windows', {}).items():
                items.append(('note-editor:' + str(note_id), win))
            for note_id, win in getattr(self, '_note_viewer_windows', {}).items():
                items.append(('note-viewer:' + str(note_id), win))
            for key, win in getattr(self, '_cardnote_windows', {}).items():
                items.append(('cardnote:' + str(key), win))
        return items

    def boss_key_toggle(self) -> Dict[str, Any]:
        """老板键：一键隐藏/恢复所有窗口。

        隐藏用 Form.Hide()，不占任务栏；再次触发恢复。全局热键与
        前端入口可能同时触发，做 350ms 防抖。
        """
        if not hasattr(self, '_boss_hidden'):
            self._init_window_boss_state()
        now = time.time()
        if now - self._boss_last_ts < 0.35:
            return {'hidden': self._boss_hidden, 'debounced': True}
        self._boss_last_ts = now

        try:
            from src.web import window_bounds as wb
            from src.web.native_window import is_window_visible, window_handle
            items = self._all_app_windows()
            if not self._boss_hidden:
                dock = getattr(self, '_edge_dock', None)
                if dock is not None:
                    dock.suspend()
                saved = {}
                saved_visible = {}
                for key, win in items:
                    with suppress(Exception):
                        hwnd = window_handle(win)
                        if hwnd:
                            saved[key] = wb.is_topmost(hwnd)
                            saved_visible[key] = is_window_visible(hwnd)
                    with suppress(Exception):
                        self._set_window_on_top(win, False)
                    with suppress(Exception):
                        win.hide()
                self._boss_saved_topmost = saved
                self._boss_saved_visible = saved_visible
                self._boss_hidden = True
                return {'hidden': True}

            for key, win in items:
                # 本来就没显示的窗口（例如卡片模式启动时隐藏的主窗）不要被带出来
                if self._boss_saved_visible.get(key) is False:
                    continue
                with suppress(Exception):
                    win.show()
                with suppress(Exception):
                    win.restore()
                if self._boss_saved_topmost.get(key):
                    with suppress(Exception):
                        self._set_window_on_top(win, True)
            self._boss_saved_topmost = {}
            self._boss_saved_visible = {}
            self._boss_hidden = False
            dock = getattr(self, '_edge_dock', None)
            if dock is not None:
                dock.resume()
            return {'hidden': False}
        except Exception as e:
            logger.error(f"老板键切换失败: {e}")
            return {'hidden': getattr(self, '_boss_hidden', False), 'error': str(e)}

    def _init_window_boss_state(self) -> None:
        self._boss_hidden = False
        self._boss_saved_topmost = {}
        self._boss_saved_visible = {}
        self._boss_last_ts = 0.0
