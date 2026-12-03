"""贴边隐藏接口

默认关闭。开启后窗口拖到屏幕左右边缘会自动吸附、鼠标离开一段时间自动缩回，
只在屏幕上留 8px 把手，鼠标移上去立即展开。

状态机在 src/core/edge_hide.py，这里只负责：生命周期、设置持久化、通知前端。
"""
import threading
import time
from typing import Any, Dict, Optional

from loguru import logger

from src.core.edge_hide import EdgeHideController, make_probe
from src.web.native_window import window_handle

DEFAULT_DELAY_MS = 1200


def _safe_eval(window, script: str) -> None:
    """在独立线程里调前端；失败不影响状态机"""
    try:
        window.evaluate_js(script)
    except Exception as e:
        logger.debug(f"贴边状态通知失败: {e}")


class EdgeMixin:
    """竖屏贴边隐藏（左右）"""

    # ── 生命周期 ──

    def _init_edge_hide(self, window) -> bool:
        """在窗口句柄可用之后再挂状态机

        main.py 是在 create_window 之后立刻调用的，那时 WinForms 的 Form 还没
        真正创建，Handle 拿不到；这里用后台线程等一会儿，避免功能直接失效。
        """
        def _boot():
            for _ in range(40):          # 最多等 10 秒
                hwnd = window_handle(window)
                probe = make_probe(hwnd)
                if probe is not None:
                    self._start_edge_controller(probe)
                    return
                time.sleep(0.25)
            logger.debug("贴边隐藏初始化失败：始终拿不到窗口句柄")

        threading.Thread(target=_boot, name='edge-hide-boot', daemon=True).start()
        return True

    def _start_edge_controller(self, probe) -> None:
        enabled = bool(self._data_store.get_setting('edge_hide_enabled', False))
        delay = self._data_store.get_setting('edge_hide_delay', DEFAULT_DELAY_MS)
        try:
            delay = int(delay)
        except (TypeError, ValueError):
            delay = DEFAULT_DELAY_MS
        controller = EdgeHideController(probe=probe, enabled=enabled, delay_ms=delay,
                                        on_collapsed=self._edge_notify_frontend)
        self._edge_controller = controller
        controller.start()
        logger.debug(f"贴边隐藏已初始化: enabled={enabled} delay={delay}ms")

    def _edge_controller_ref(self) -> Optional[EdgeHideController]:
        return getattr(self, '_edge_controller', None)

    def _edge_notify_frontend(self, collapsed: bool, edge: Optional[str]) -> None:
        window = getattr(self, '_window', None)
        if window is None:
            return
        flag = 'true' if collapsed else 'false'
        script = ("document.body.classList.toggle('edge-collapsed', " + flag + ");"
                  "document.body.dataset.edge = '" + (edge or '') + "';")
        threading.Thread(target=_safe_eval, args=(window, script), daemon=True).start()

    # ── 对外接口 ──

    def get_edge_hide(self) -> Dict[str, Any]:
        ctl = self._edge_controller_ref()
        if ctl is None:
            return {'success': True, 'available': False,
                    'enabled': False, 'delay_ms': DEFAULT_DELAY_MS,
                    'edge': None, 'collapsed': False}
        state = ctl.state()
        return {'success': True, 'available': True, **state}

    def set_edge_hide(self, enabled: bool, delay_ms: Optional[int] = None) -> Dict[str, Any]:
        ctl = self._edge_controller_ref()
        if ctl is None:
            return {'success': False, 'error': '当前环境不支持贴边隐藏'}
        ctl.configure(enabled=bool(enabled), delay_ms=delay_ms)
        try:
            self._data_store.set_setting('edge_hide_enabled', bool(enabled))
            if delay_ms is not None:
                self._data_store.set_setting('edge_hide_delay', ctl.delay_ms)
            self._save_immediate()
        except Exception as e:
            logger.warning(f"保存贴边设置失败: {e}")
        state = ctl.state()
        return {'success': True, 'available': True, **state}

    def edge_hide_action(self, action: str) -> Dict[str, Any]:
        """手动缩回 / 展开，供设置页与自检使用"""
        ctl = self._edge_controller_ref()
        if ctl is None:
            return {'success': False, 'error': '当前环境不支持贴边隐藏'}
        if action == 'collapse':
            ctl.collapse()
        elif action == 'expand':
            ctl.expand()
        elif action == 'snap':
            # 立刻跑一次判断，省得等轮询
            ctl.tick(force=True)
        else:
            return {'success': False, 'error': f'未知操作: {action}'}
        return {'success': True, **ctl.state()}
