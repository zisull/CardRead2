"""原生窗口能力测试

不做真实拖拽（需要物理按键状态），只锁住「取句柄」和「平台判定」这两层，
它们出错会直接导致拖动/缩放回落或失效。
"""
import sys

from src.web import native_window


class _IntPtr:
    """模拟 .NET 的 IntPtr：不能直接 int()，要走 ToInt64"""

    def __init__(self, value):
        self._value = value

    def ToInt64(self):
        return self._value


class _Form:
    def __init__(self, handle):
        self.Handle = handle


class _Native:
    def __init__(self, handle):
        self.Handle = _IntPtr(handle)


class _Window:
    def __init__(self, native):
        self.native = native


class TestWindowHandle:
    def test_form_style_native(self):
        # pywebview 在 Windows 上把 native 设成 BrowserForm 本体
        assert native_window.window_handle(_Window(_Native(0x1234))) == 0x1234

    def test_edgechrome_style_native(self):
        # 某些版本给的是包装对象，句柄在 .form 上
        wrapper = type('Edge', (), {'form': _Form(_IntPtr(0x5678))})()
        assert native_window.window_handle(_Window(wrapper)) == 0x5678

    def test_missing_native(self):
        assert native_window.window_handle(_Window(None)) == 0
        assert native_window.window_handle(object()) == 0

    def test_broken_handle(self):
        class Boom:
            @property
            def Handle(self):
                raise RuntimeError('窗口已销毁')

        assert native_window.window_handle(_Window(Boom())) == 0

    def test_zero_handle_ignored(self):
        assert native_window.window_handle(_Window(_Native(0))) == 0


class TestSupport:
    def test_true_on_windows_with_handle(self):
        w = _Window(_Native(0x99))
        if sys.platform == 'win32':
            assert native_window.support(w) == {'drag': True, 'resize': True}

    def test_false_without_handle(self):
        assert native_window.support(_Window(None)) == {'drag': False, 'resize': False}

    def test_false_on_other_platform(self, monkeypatch):
        monkeypatch.setattr(native_window.sys, 'platform', 'linux')
        assert native_window.support(_Window(_Native(0x99)))['drag'] is False

    def test_drag_noop_without_handle(self):
        assert native_window.start_drag(_Window(None)) is False
        assert native_window.start_resize(_Window(None)) is False

    def test_unknown_edge_falls_back_to_bottom_right(self):
        # 未知角度不能抛异常，按右下角处理（无句柄时仍返回 False）
        assert native_window.start_resize(_Window(None), 'nonsense') is False
