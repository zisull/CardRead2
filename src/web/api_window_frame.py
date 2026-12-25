"""窗口几何、拖动缩放与阅读窗口管理 Mixin

从 api_windows.py 拆出。
"""
import json
import os
import sys
from contextlib import suppress
from typing import Any, Dict

from loguru import logger
from src.web.webview_tweaks import enable_native_context_menu


class WindowFrameMixin:
    """主窗口与阅读窗口的几何、拖动、缩放"""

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
        # 最大化时拖动会先还原，避免窗口被“钉”在最大化位置
        was_maximized = bool(getattr(self, '_is_maximized', False))
        self._edge_dock_begin('main', self._window)
        ok = start_drag(self._window)
        if ok:
            if was_maximized:
                self._is_maximized = False
            self.save_main_window_geometry()
        # 无论成功与否都要 settle：开始拖动时已把 dragging 置 True，
        # 中途失败（句柄失效等）不 settle 会让贴边状态永久卡在“拖动中”
        self._edge_dock_settle('main', self._window)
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
        ok = start_resize(self._window, edge, min_size=(900, 650))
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
        # 托盘常驻：点 × 只隐藏窗口，真正退出走托盘菜单
        if self._should_close_to_tray():
            try:
                self.save_main_window_geometry()
            except Exception:
                pass
            self.hide_all_from_tray()
            return True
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
            self.save_reader_window_geometry(book_name)
        # 同主窗口：拖动没跑完也要 settle，避免贴边状态卡在 dragging
        self._edge_dock_settle('reader:' + book_name, w)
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
        ok = start_resize(w, 'bottom-right', min_size=(320, 450))
        if ok:
            self._edge_dock_settle('reader:' + book_name, w)
            self.save_reader_window_geometry(book_name)
        return ok

    def toggle_reader_maximize(self, book_name: str) -> bool:
        """切换阅读窗最大化状态（标题栏双击 / 最大化按钮共用）"""
        from src.web import window_bounds as wb
        from src.web.native_window import window_handle
        with self._windows_lock:
            w = self._reader_windows.get(book_name)
        if w is None:
            return False
        try:
            if wb.is_zoomed(window_handle(w)):
                w.restore()
                return False
            w.maximize()
            return True
        except Exception as e:  # noqa: BLE001
            logger.debug(f"切换阅读窗最大化失败: {e}")
            return False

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
