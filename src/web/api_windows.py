"""窗口控制与应用信息 Mixin

提供窗口操作、日志查看、应用信息等接口。
"""
import json
import os
import re
import sys
import threading
import time
from contextlib import suppress
from typing import Any, Dict, Optional

from loguru import logger
from src.web.webview_tweaks import enable_native_context_menu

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


class WindowsMixin:
    """窗口控制与应用信息"""

    # ── 线程安全的窗口置顶 ──

    @staticmethod
    def _set_window_on_top(win, value: bool):
        """设置窗口置顶，通过 WinForms Invoke 确保在 UI 线程执行。
        pywebview 6.x 的 set_on_top 平台代码直接在调用线程设置 TopMost，
        从 JS 回调线程调用会死锁，因此这里手动做线程调度。"""
        try:
            import clr  # noqa: F401,F811
            from System import Func
            from System.Windows.Forms import Form
            native = win.native
            if hasattr(native, 'InvokeRequired') and native.InvokeRequired:
                native.Invoke(Func[Form](lambda: setattr(native, 'TopMost', value)))
            else:
                native.TopMost = value
        except Exception:
            # 非 WinForms 平台或原生接口不可用，回退到属性赋值
            with suppress(Exception):
                win.on_top = value

    # ── 贴边隐藏 / 老板键 ──

    def _init_window_behavior(self) -> None:
        """启动时初始化窗口行为状态并注册全局老板键。"""
        self._boss_hidden = False
        self._boss_saved_topmost: Dict[Any, bool] = {}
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
            from src.web.native_window import window_handle
            items = self._all_app_windows()
            if not self._boss_hidden:
                dock = getattr(self, '_edge_dock', None)
                if dock is not None:
                    dock.suspend()
                saved = {}
                for key, win in items:
                    with suppress(Exception):
                        hwnd = window_handle(win)
                        if hwnd:
                            saved[key] = wb.is_topmost(hwnd)
                    with suppress(Exception):
                        self._set_window_on_top(win, False)
                    with suppress(Exception):
                        win.hide()
                self._boss_saved_topmost = saved
                self._boss_hidden = True
                return {'hidden': True}

            for key, win in items:
                with suppress(Exception):
                    win.show()
                with suppress(Exception):
                    win.restore()
                if self._boss_saved_topmost.get(key):
                    with suppress(Exception):
                        self._set_window_on_top(win, True)
            self._boss_saved_topmost = {}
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
        self._boss_last_ts = 0.0

    # ── 主窗口几何 ──

    def get_saved_main_window_geometry(self) -> Dict[str, Any]:
        geo = self._data_store.get_setting('main_window_geometry', {}) or {}
        if not isinstance(geo, dict):
            geo = {}
        x = geo.get('x')
        y = geo.get('y')
        return {
            'x': int(x) if x is not None else None,
            'y': int(y) if y is not None else None,
        }

    def save_main_window_geometry(self) -> bool:
        try:
            win = getattr(self, '_window', None)
            if win is None:
                return False
            self._data_store.set_setting('main_window_geometry', {
                'x': int(win.x), 'y': int(win.y),
                'width': int(win.width), 'height': int(win.height),
            })
            self._save_deferred(delay=0.8)
            return True
        except Exception as e:
            logger.debug(f"保存主窗口位置失败: {e}")
            return False

    # ── 窗口控制 ──

    def open_data_folder(self) -> bool:
        try:
            if sys.platform == 'win32':
                os.startfile(self._appdata_dir)
            elif sys.platform == 'darwin':
                import subprocess
                subprocess.run(['open', self._appdata_dir])
            else:
                import subprocess
                subprocess.run(['xdg-open', self._appdata_dir])
            return True
        except Exception as e:
            logger.error(f"打开文件夹失败: {e}")
            return False

    def open_url_in_browser(self, url: str) -> bool:
        try:
            if not url.startswith(('http://', 'https://')):
                logger.warning(f"拒绝打开非 http(s) 链接: {url}")
                return False
            import webbrowser
            webbrowser.open(url)
            return True
        except Exception as e:
            logger.error(f"打开链接失败: {e}")
            return False

    def show_bookshelf(self) -> bool:
        try:
            import webview
            w = getattr(self, '_window', None)
            # 从阅读器点“打开书架”时，主窗可能正贴边收起：先还原
            if w is not None and getattr(self, '_edge_dock', None) is not None:
                self._edge_dock.clear('main', show=True)
            # 通过 webview.windows 判断主窗口是否仍然存活
            # destroy() 后 self._window 仍可能持有失效引用，直接调用会静默失败
            if w is not None and w not in webview.windows:
                w = None
                self._window = None
            if w:
                with suppress(Exception):
                    w.restore()
                with suppress(Exception):
                    w.show()
                with suppress(Exception):
                    self._set_window_on_top(w, True)
                    self._set_window_on_top(w, False)
            else:
                # 主窗口已被关闭（用户点了×但阅读器仍开着），重建主窗口
                self._recreate_main_window()
            return True
        except Exception as e:
            logger.error(f"显示书架失败: {e}")
            return False

    def _recreate_main_window(self) -> None:
        """重新创建主书架窗口。

        场景：用户关闭主窗口后，仍保留阅读器窗口；此时从阅读器点击"打开书架"
        需要重新拉起主窗口。pywebview 6.x 支持在 webview.start() 之后从任意
        线程调用 create_window（内部会调度到 UI 线程）。
        """
        import webview
        from src.config import APP_DISPLAY_NAME, APP_VERSION, MAIN_WINDOW_HEIGHT
        from src.web.main import get_html_path

        layout = self.get_home_layout()
        html_path = get_html_path(layout)
        geom = self.get_saved_main_window_geometry()
        create_kwargs = dict(
            title=f'{APP_DISPLAY_NAME} v{APP_VERSION}',
            url=html_path,
            js_api=self,
            width=1200,
            height=MAIN_WINDOW_HEIGHT,
            min_size=(900, 650),
            resizable=True,
            text_select=True,
            frameless=True,
            easy_drag=False,
            background_color='#0c0c14',
        )
        if geom.get('x') is not None and geom.get('y') is not None:
            create_kwargs['x'] = geom['x']
            create_kwargs['y'] = geom['y']
        window = webview.create_window(**create_kwargs)
        self._window = window
        enable_native_context_menu(window)
        from src.web.native_window import clamp_when_ready
        clamp_when_ready(window)
        self._is_maximized = False

    def minimize_window(self) -> bool:
        try:
            if self._window:
                self._window.minimize()
            return True
        except Exception as e:
            logger.error(f"最小化窗口失败: {e}")
            return False

    # ── 原生拖动 / 缩放 ──
    # 交给 Windows 的模态拖动循环，避免前端每帧跨进程调用 move_main_window

    def native_window_support(self) -> Dict[str, bool]:
        from src.web.native_window import support
        return support(self._window)

    def start_window_drag(self) -> bool:
        from src.web.native_window import support, start_drag
        if not support(self._window).get('drag'):
            return False
        self._edge_dock_begin('main', self._window)
        ok = start_drag(self._window)
        if ok:
            self._edge_dock_settle('main', self._window)
            self.save_main_window_geometry()
        return ok

    def start_window_resize(self, edge: str = 'bottom-right') -> bool:
        from src.web.native_window import support, start_resize
        # 最大化状态下拖边框没有意义，先还原
        try:
            if self._window and self._is_maximized:
                self._window.restore()
                self._is_maximized = False
        except Exception:
            pass
        if not support(self._window).get('resize'):
            return False
        dock = getattr(self, '_edge_dock', None)
        if dock is not None:
            dock.clear('main', show=True)
        ok = start_resize(self._window, edge)
        if ok:
            self._edge_dock_settle('main', self._window)
            self.save_main_window_geometry()
        return ok

    def resize_main_window(self, width: int, height: int) -> bool:
        """逐帧缩放的回退路径（原生不可用时才会用到）"""
        try:
            if not self._window:
                return False
            width = max(900, int(width))
            height = max(650, int(height))
            self._window.resize(width, height)
            from src.web import window_bounds
            from src.web.native_window import window_handle
            window_bounds.clamp_window(window_handle(self._window), fit_size=True)
            return True
        except Exception as e:
            logger.debug(f"调整主窗口大小失败: {e}")
            return False

    def finish_main_window_drag(self) -> bool:
        """逐帧拖动的收尾（原生拖动不可用时的回退路径）。"""
        self._edge_dock_settle('main', self._window)
        self.save_main_window_geometry()
        return True

    def get_main_window_position(self) -> Dict[str, int]:
        try:
            if self._window:
                return {'x': int(self._window.x), 'y': int(self._window.y)}
        except Exception:
            pass
        return {'x': 0, 'y': 0}

    def get_main_window_size(self) -> Dict[str, int]:
        try:
            if self._window:
                return {'width': int(self._window.width), 'height': int(self._window.height)}
        except Exception:
            pass
        return {'width': 0, 'height': 0}

    def get_saved_main_window_size(self) -> Dict[str, int]:
        """启动时用的窗口尺寸（上次调整过就沿用）"""
        from src.config import MAIN_WINDOW_HEIGHT
        geo = self._data_store.get_setting('main_window_size', {}) or {}
        try:
            width = int(geo.get('width', 1200))
            height = int(geo.get('height', MAIN_WINDOW_HEIGHT))
        except (TypeError, ValueError):
            width, height = 1200, MAIN_WINDOW_HEIGHT
        return {'width': max(900, width), 'height': max(650, height)}

    def save_main_window_size(self, width: int, height: int) -> bool:
        try:
            self._data_store.set_setting('main_window_size', {
                'width': max(900, int(width)), 'height': max(650, int(height)),
            })
            self._save_immediate()
            return True
        except Exception as e:
            logger.debug(f"保存主窗口尺寸失败: {e}")
            return False

    def toggle_maximize(self) -> bool:
        try:
            if self._window:
                if self._is_maximized:
                    self._window.restore()
                    self._is_maximized = False
                else:
                    self._window.maximize()
                    self._is_maximized = True
            return self._is_maximized
        except Exception as e:
            logger.error(f"切换最大化失败: {e}")
            return False

    def close_window(self) -> bool:
        try:
            if getattr(self, '_edge_dock', None) is not None:
                self._edge_dock.on_window_closed('main')
            for name in list(self._data_store.get_active_sessions().keys()):
                self._data_store.stop_reading_session(name)
            self._save_immediate()
            if self._window:
                self._window.destroy()
                # 清除引用，避免后续 show_bookshelf 等拿到失效对象
                self._window = None
            return True
        except Exception as e:
            logger.error(f"关闭窗口失败: {e}")
            return False

    def close_reader_window(self, book_name: str) -> bool:
        try:
            if getattr(self, '_edge_dock', None) is not None:
                self._edge_dock.on_window_closed('reader:' + book_name)
            with self._windows_lock:
                if book_name in self._reader_windows:
                    self._reader_windows[book_name].destroy()
                    del self._reader_windows[book_name]
            try:
                self.close_book(book_name)
            except Exception:
                logger.warning(f"关闭书籍失败: {book_name}")
            if self._window:
                try:
                    self._window.evaluate_js(
                        'if(typeof loadBooks==="function")'
                        'loadBooks().then(function(){'
                        'if(typeof loadStats==="function")loadStats(true);'
                        '});'
                    )
                except Exception:
                    pass
            return True
        except Exception as e:
            logger.warning(f"关闭阅读窗口异常 [{book_name}]: {e}")
            return False

    def move_main_window(self, dx: int, dy: int) -> bool:
        try:
            if self._window:
                self._window.move(self._window.x + dx, self._window.y + dy)
                from src.web import window_bounds
                from src.web.native_window import window_handle
                window_bounds.clamp_window(window_handle(self._window), fit_size=False)
            return True
        except Exception:
            return False

    def move_reader_window(self, book_name: str, dx: int, dy: int) -> bool:
        try:
            with self._windows_lock:
                if book_name in self._reader_windows:
                    w = self._reader_windows[book_name]
                    w.move(w.x + dx, w.y + dy)
                    from src.web import window_bounds
                    from src.web.native_window import window_handle
                    window_bounds.clamp_window(window_handle(w), fit_size=False)
            return True
        except Exception:
            return False

    def resize_reader_window(self, book_name: str, width: int, height: int) -> bool:
        try:
            with self._windows_lock:
                if book_name in self._reader_windows:
                    w = self._reader_windows[book_name]
                    w.resize(width, height)
                    from src.web import window_bounds
                    from src.web.native_window import window_handle
                    window_bounds.clamp_window(window_handle(w), fit_size=True)
            return True
        except Exception:
            return False

    def get_reader_window_size(self, book_name: str) -> Dict[str, int]:
        try:
            with self._windows_lock:
                if book_name in self._reader_windows:
                    w = self._reader_windows[book_name]
                    return {'width': w.width, 'height': w.height}
            return {'width': 500, 'height': 800}
        except Exception:
            return {'width': 500, 'height': 800}

    # ── 阅读窗原生拖动 / 贴边 ──

    def reader_native_window_support(self, book_name: str) -> Dict[str, bool]:
        from src.web.native_window import support
        with self._windows_lock:
            win = self._reader_windows.get(book_name)
        return support(win) if win is not None else {'drag': False, 'resize': False}

    def get_reader_window_geometry(self, book_name: str) -> Dict[str, int]:
        with self._windows_lock:
            w = self._reader_windows.get(book_name)
        if w is None:
            return {'x': 0, 'y': 0, 'width': 500, 'height': 800}
        try:
            return {'x': int(w.x), 'y': int(w.y), 'width': int(w.width), 'height': int(w.height)}
        except Exception:
            return {'x': 0, 'y': 0, 'width': 500, 'height': 800}

    def start_reader_window_drag(self, book_name: str) -> bool:
        from src.web.native_window import support, start_drag
        with self._windows_lock:
            w = self._reader_windows.get(book_name)
        if w is None or not support(w).get('drag'):
            return False
        self._edge_dock_begin('reader:' + book_name, w)
        ok = start_drag(w)
        if ok:
            self._edge_dock_settle('reader:' + book_name, w)
            self.save_reader_window_geometry(book_name)
        return ok

    def start_reader_window_resize(self, book_name: str) -> bool:
        from src.web.native_window import support, start_resize
        with self._windows_lock:
            w = self._reader_windows.get(book_name)
        if w is None or not support(w).get('resize'):
            return False
        dock = getattr(self, '_edge_dock', None)
        if dock is not None:
            dock.clear('reader:' + book_name, show=True)
        ok = start_resize(w, 'bottom-right')
        if ok:
            self._edge_dock_settle('reader:' + book_name, w)
            self.save_reader_window_geometry(book_name)
        return ok

    def finish_reader_window_drag(self, book_name: str) -> bool:
        with self._windows_lock:
            w = self._reader_windows.get(book_name)
        if w is None:
            return False
        self._edge_dock_settle('reader:' + book_name, w)
        self.save_reader_window_geometry(book_name)
        return True

    def save_reader_window_geometry(self, book_name: str) -> bool:
        try:
            with self._windows_lock:
                if book_name not in self._reader_windows:
                    return False
                w = self._reader_windows[book_name]
                geom_x, geom_y = w.x, w.y
                geom_w, geom_h = w.width, w.height
            all_geom = self._data_store.get_setting('reader_window_geometry', {})
            if not isinstance(all_geom, dict):
                all_geom = {}
            all_geom[book_name] = {'x': geom_x, 'y': geom_y, 'width': geom_w, 'height': geom_h}
            self._data_store.set_setting('reader_window_geometry', all_geom)
            self._save_deferred(delay=0.5)
            return True
        except Exception:
            return False

    def reset_reader_window_geometry(self, book_name: str) -> bool:
        from src.config import MAIN_WINDOW_HEIGHT
        try:
            with self._windows_lock:
                if book_name not in self._reader_windows:
                    return False
                w = self._reader_windows[book_name]
            all_geom = self._data_store.get_setting('reader_window_geometry', {})
            if isinstance(all_geom, dict) and book_name in all_geom:
                del all_geom[book_name]
                self._data_store.set_setting('reader_window_geometry', all_geom)
                self._save_immediate()
            rx, ry = 0, 0
            rw = max(320, int(MAIN_WINDOW_HEIGHT * 472 / 761))
            if self._window:
                try:
                    rx = self._window.x + self._window.width + 8
                    ry = self._window.y
                except Exception:
                    pass
            w.move(rx, ry)
            w.resize(rw, MAIN_WINDOW_HEIGHT)
            return True
        except Exception:
            return False

    def refresh_reader_settings(self) -> bool:
        try:
            with self._windows_lock:
                windows = list(self._reader_windows.items())
            for name, w in windows:
                try:
                    w.evaluate_js('setTimeout(function(){if(typeof refreshFromMain==="function")refreshFromMain();},50)')
                except Exception:
                    pass
            return True
        except Exception:
            return False

    def refresh_reader_shortcuts(self) -> bool:
        try:
            with self._windows_lock:
                windows = list(self._reader_windows.items())
            for name, w in windows:
                try:
                    w.evaluate_js('setTimeout(function(){if(typeof loadShortcutSettings==="function")loadShortcutSettings();},50)')
                except Exception:
                    pass
            return True
        except Exception:
            return False

    def toggle_reader_always_on_top(self, book_name: str) -> bool:
        try:
            with self._windows_lock:
                if book_name not in self._reader_windows:
                    return False
                w = self._reader_windows[book_name]
            # 获取当前置顶状态（通过检查按钮状态）
            current_state = self._data_store.get_setting('reader_always_on_top', {})
            if not isinstance(current_state, dict):
                current_state = {}
            is_on_top = current_state.get(book_name, False)
            new_state = not is_on_top
            # 设置窗口置顶（通过 WinForms Invoke 确保线程安全）
            self._set_window_on_top(w, new_state)
            # 保存状态
            current_state[book_name] = new_state
            self._data_store.set_setting('reader_always_on_top', current_state)
            self._save_deferred(delay=0.5)
            return new_state
        except Exception as e:
            logger.error(f"切换置顶状态失败: {e}")
            return False

    def get_reader_always_on_top(self, book_name: str) -> bool:
        try:
            current_state = self._data_store.get_setting('reader_always_on_top', {})
            if not isinstance(current_state, dict):
                current_state = {}
            return current_state.get(book_name, False)
        except Exception:
            return False

    def preview_reader_theme(self, colors: Dict[str, str]) -> bool:
        try:
            js = 'setTimeout(function(){if(typeof applyThemeDirect==="function")applyThemeDirect(' + json.dumps(colors) + ');},30)'
            with self._windows_lock:
                windows = list(self._reader_windows.items())
            for name, w in windows:
                try:
                    w.evaluate_js(js)
                except Exception:
                    pass
            try:
                note_js = 'setTimeout(function(){if(typeof applyNoteTheme==="function")applyNoteTheme(' + json.dumps(colors) + ');},30)'
                with self._windows_lock:
                    note_wins = list(self._note_editor_windows.items()) + list(self._note_viewer_windows.items())
                for nid, w in note_wins:
                    try:
                        w.evaluate_js(note_js)
                    except Exception:
                        pass
            except Exception:
                pass
            return True
        except Exception:
            return False

    def preview_typography(self, settings: Dict[str, Any]) -> bool:
        try:
            js = 'setTimeout(function(){if(typeof applyTypographyPreview==="function")applyTypographyPreview(' + json.dumps(settings) + ');},30)'
            with self._windows_lock:
                windows = list(self._reader_windows.items())
            for name, w in windows:
                try:
                    w.evaluate_js(js)
                except Exception:
                    pass
            return True
        except Exception:
            return False

    # ── 应用信息 ──

    def get_app_info(self) -> Dict[str, Any]:
        from src.config import (
            APP_DISPLAY_NAME, APP_VERSION, COPYRIGHT, get_version_text,
            AUTHOR_INFO,
        )
        return {
            'name': APP_DISPLAY_NAME,
            'version': APP_VERSION,
            'copyright': COPYRIGHT,
            'version_text': get_version_text(),
            'author_info': AUTHOR_INFO,
        }

    def get_logs(self, level: str = 'ALL', limit: int = 500, search: str = '') -> Dict[str, Any]:
        try:
            log_file = os.path.join(self._appdata_dir, 'cardread_web.log')
            if not os.path.isfile(log_file):
                return {'logs': [], 'total': 0, 'file': log_file}
            with open(log_file, 'r', encoding='utf-8', errors='replace') as f:
                lines = f.readlines()
            entries = []
            _LEVEL_RE = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3})\s*\|\s*(DEBUG|INFO|WARNING|ERROR|CRITICAL)\s*\|\s*(.+?):(.+)$')
            for line in reversed(lines):
                line = line.rstrip('\n\r')
                if not line:
                    continue
                m = _LEVEL_RE.match(line)
                if m:
                    entry = {
                        'time': m.group(1), 'level': m.group(2),
                        'source': m.group(3).strip(), 'message': m.group(4).strip(),
                    }
                else:
                    if entries and not line.startswith(('20', '19')):
                        entries[-1]['message'] += '\n' + line
                        continue
                    entry = {'time': '', 'level': 'INFO', 'source': '', 'message': line}
                if level and level != 'ALL' and entry['level'] != level:
                    continue
                if search and search.lower() not in entry['message'].lower() and search.lower() not in entry['source'].lower():
                    continue
                entries.append(entry)
                if len(entries) >= limit:
                    break
            entries.reverse()
            return {'logs': entries, 'total': len(entries), 'file': log_file}
        except Exception as e:
            logger.error(f"读取日志失败: {e}")
            return {'logs': [], 'total': 0, 'error': str(e)}

    def clear_logs(self) -> Dict[str, Any]:
        try:
            from src.utils.logging_config import (
                LOG_FILE_NAME, ERROR_LOG_FILE_NAME, configure_logging,
            )
            log_file = os.path.join(self._appdata_dir, LOG_FILE_NAME)
            error_log = os.path.join(self._appdata_dir, ERROR_LOG_FILE_NAME)
            skipped = []
            # loguru 持续占用日志文件句柄，Windows 上直接 open('w') 会 PermissionError
            # 方案：先 complete() 刷新缓冲，remove() 释放句柄，清空文件，再按统一配置重建 handler
            logger.complete()
            logger.remove()
            for f in [log_file, error_log]:
                if os.path.isfile(f):
                    try:
                        with open(f, 'w', encoding='utf-8') as fh:
                            fh.write('')
                    except OSError as e:
                        skipped.append(f"{f}: {e}")
            # 无论清空是否全部成功，都恢复 handler（配置与启动时同源，不再各自硬编码）
            configure_logging(self._appdata_dir)
            logger.info("日志已清空")
            return {'success': True, 'skipped': skipped}
        except Exception as e:
            from src.utils.logging_config import configure_logging
            try:
                configure_logging(self._appdata_dir)
            except Exception:
                pass
            return {'success': False, 'error': str(e)}
