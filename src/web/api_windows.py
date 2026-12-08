"""窗口控制与应用信息 Mixin

按职责拆分为三个 Mixin：
- HotkeyMixin:       老板键解析、全局热键、贴边隐藏
- WindowFrameMixin:  主窗口/阅读窗口几何、拖动、缩放
- AppInfoMixin:      应用信息、日志读取与清理

本模块只做聚合，保留 `WindowsMixin` 作为 Api 的统一入口。
"""
from src.web.api_app import AppInfoMixin
from src.web.api_hotkey import HotkeyMixin, parse_hotkey
from src.web.api_tray import TrayMixin
from src.web.api_window_frame import WindowFrameMixin

__all__ = ['WindowsMixin', 'parse_hotkey']


class WindowsMixin(TrayMixin, HotkeyMixin, WindowFrameMixin, AppInfoMixin):
    """窗口控制、托盘与应用信息的组合入口。"""
