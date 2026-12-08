"""系统托盘 Mixin

托盘常驻、单击/菜单快速显示或隐藏窗口，以及“关闭主窗口时隐藏到托盘”。
窗口显示/隐藏复用老板键的隐藏状态，保证托盘与 F11 不会互相打架。
"""
from __future__ import annotations

import os
import threading
import time
from contextlib import suppress
from typing import Any, List, Optional

from loguru import logger


class TrayMixin:
    """托盘图标的启动/停止与菜单动作"""

    # ── 初始化 ──

    def _init_tray(self) -> None:
        self._tray = None
        self._tray_toggle_ts = 0.0
        self._quitting = False
        self._apply_tray_settings()

    def _apply_tray_settings(self) -> None:
        """按设置启停托盘图标；Windows 之外直接跳过。"""
        try:
            from src.web import tray_icon
            if not tray_icon.available():
                return
            enabled = bool(self._data_store.get_setting('tray_enabled', True))
            if enabled and self._tray is None:
                self._tray = tray_icon.TrayIcon(
                    callback=self._on_tray_command,
                    tooltip=self._tray_tooltip(),
                    icon_path=self._tray_icon_path(),
                )
                if not self._tray.start():
                    self._tray = None
                    logger.warning("托盘图标启动失败")
            elif not enabled and self._tray is not None:
                self._tray.stop()
                self._tray = None
        except Exception as e:  # noqa: BLE001
            logger.debug(f"初始化托盘失败: {e}")

    def _tray_tooltip(self) -> str:
        from src.config import APP_DISPLAY_NAME, APP_VERSION
        return f'{APP_DISPLAY_NAME} v{APP_VERSION}'

    def _tray_icon_path(self) -> Optional[str]:
        try:
            from src.utils.file_utils import get_bundle_base_path
            base = get_bundle_base_path(__file__)
            for candidate in (
                os.path.join(base, 'icon.ico'),
                os.path.join(base, '..', 'icon.ico'),
            ):
                if os.path.isfile(candidate):
                    return os.path.abspath(candidate)
        except Exception:
            pass
        return None

    # ── 托盘命令 ──

    def _on_tray_command(self, action: str) -> None:
        if action == 'quit':
            self.quit_app()
        elif action == 'show':
            self.show_main_from_tray()
        elif action == 'hide_all':
            self.hide_all_from_tray()
        elif action == 'toggle':
            # 左键单击/双击都会触发，做防抖避免一次点击切换两下
            now = time.time()
            # 老板键内部有 350ms 防抖，这里取 0.4s 覆盖双击与紧邻操作
            if now - self._tray_toggle_ts < 0.4:
                return
            self._tray_toggle_ts = now
            self.toggle_main_from_tray()

    # ── 窗口显示 / 隐藏 ──

    def _main_window_visible(self) -> bool:
        win = getattr(self, '_window', None)
        if win is None:
            return False
        try:
            import webview
            if win not in webview.windows:
                return False
        except Exception:
            pass
        try:
            from src.web.native_window import (
                is_window_minimized, is_window_visible, window_handle,
            )
            hwnd = window_handle(win)
            # 最小化时按“不可见”处理，托盘单击会还原而不是再次隐藏
            return is_window_visible(hwnd) and not is_window_minimized(hwnd)
        except Exception:
            return False

    def show_main_from_tray(self) -> bool:
        """恢复所有被隐藏的窗口；主窗已关闭则重建。"""
        if getattr(self, '_boss_hidden', False):
            self.boss_key_toggle()
            return True
        return bool(self.show_bookshelf())

    def hide_all_from_tray(self) -> bool:
        if not getattr(self, '_boss_hidden', False):
            self.boss_key_toggle()
        return True

    def toggle_main_from_tray(self) -> bool:
        if getattr(self, '_boss_hidden', False):
            return self.show_main_from_tray()
        if self._main_window_visible():
            return self.hide_all_from_tray()
        return self.show_main_from_tray()

    def _should_close_to_tray(self) -> bool:
        try:
            return (self._tray is not None
                    and bool(self._data_store.get_setting('tray_enabled', True))
                    and bool(self._data_store.get_setting('close_to_tray', True)))
        except Exception:
            return False

    # ── 退出 ──

    def quit_app(self) -> bool:
        """从托盘菜单彻底退出：销毁所有窗口，让 webview 主循环结束。"""
        if getattr(self, '_quitting', False):
            return True
        self._quitting = True
        try:
            if getattr(self, '_edge_dock', None) is not None:
                with suppress(Exception):
                    self._edge_dock.shutdown()
            with suppress(Exception):
                self._save_immediate()
            tray = getattr(self, '_tray', None)
            self._tray = None
            if tray is not None:
                with suppress(Exception):
                    tray.stop()

            import webview
            windows: List[Any] = list(getattr(webview, 'windows', []) or [])
            for win in windows:
                with suppress(Exception):
                    win.destroy()
            if not windows:
                os._exit(0)

            # destroy 偶尔会被正在进行的窗口操作卡住，兜底强制退出
            def _force_exit():
                time.sleep(2.0)
                os._exit(0)

            threading.Thread(target=_force_exit, name='tray-quit', daemon=True).start()
            return True
        except Exception as e:  # noqa: BLE001
            logger.error(f"退出应用失败: {e}")
            os._exit(0)
