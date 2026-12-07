"""窗口几何纯计算测试

只测不依赖真实窗口的部分：夹取、贴边判断、收起位置。
Win32 查询/设置需要真实 HWND，留给手工验证。
"""
from src.web import window_bounds as wb

AREA = {'x': 0, 'y': 0, 'w': 1920, 'h': 1040}


class TestClampRect:
    def test_inside_untouched(self):
        rect = {'x': 100, 'y': 100, 'w': 800, 'h': 700}
        assert wb.clamp_rect(rect, AREA) == rect

    def test_left_top_pulled_back(self):
        rect = {'x': -120, 'y': -80, 'w': 800, 'h': 700}
        fixed = wb.clamp_rect(rect, AREA)
        assert (fixed['x'], fixed['y']) == (0, 0)

    def test_right_bottom_pulled_back(self):
        rect = {'x': 1800, 'y': 1000, 'w': 800, 'h': 700}
        fixed = wb.clamp_rect(rect, AREA)
        assert fixed['x'] == 1920 - 800
        assert fixed['y'] == 1040 - 700

    def test_position_only_keeps_oversized(self):
        rect = {'x': -50, 'y': -50, 'w': 2200, 'h': 1300}
        fixed = wb.clamp_rect(rect, AREA)
        assert fixed['w'] == 2200 and fixed['h'] == 1300
        assert (fixed['x'], fixed['y']) == (0, 0)

    def test_fit_size_shrinks_to_work_area(self):
        rect = {'x': -50, 'y': -50, 'w': 2200, 'h': 1300}
        fixed = wb.clamp_rect(rect, AREA, fit_size=True)
        assert (fixed['w'], fixed['h']) == (1920, 1040)
        assert (fixed['x'], fixed['y']) == (0, 0)


class TestDetectEdge:
    def test_left(self):
        assert wb.detect_edge({'x': 2, 'y': 300, 'w': 700, 'h': 600}, AREA) == 'left'

    def test_right(self):
        rect = {'x': 1920 - 700, 'y': 300, 'w': 700, 'h': 600}
        assert wb.detect_edge(rect, AREA) == 'right'

    def test_top(self):
        assert wb.detect_edge({'x': 500, 'y': 1, 'w': 700, 'h': 600}, AREA) == 'top'

    def test_not_docked(self):
        assert wb.detect_edge({'x': 500, 'y': 300, 'w': 700, 'h': 600}, AREA) is None

    def test_bottom_is_not_supported(self):
        rect = {'x': 500, 'y': 1040 - 600, 'w': 700, 'h': 600}
        assert wb.detect_edge(rect, AREA) is None

    def test_full_work_area_not_docked(self):
        rect = {'x': 0, 'y': 0, 'w': 1920, 'h': 1040}
        assert wb.detect_edge(rect, AREA) is None


class TestSnapAndHide:
    def test_snap_left_right_top(self):
        base = {'x': 3, 'y': 3, 'w': 700, 'h': 600}
        assert wb.snap_rect(base, AREA, 'left')['x'] == 0
        assert wb.snap_rect(base, AREA, 'right')['x'] == 1220
        assert wb.snap_rect(base, AREA, 'top')['y'] == 0

    def test_hidden_rect_leaves_peek(self):
        rect = {'x': 0, 'y': 0, 'w': 700, 'h': 600}
        assert wb.hidden_rect(rect, AREA, 'left', 6)['x'] == -694
        assert wb.hidden_rect(rect, AREA, 'right', 6)['x'] == 1914
        assert wb.hidden_rect(rect, AREA, 'top', 6)['y'] == -594


class TestNonWindows:
    def test_queries_return_none(self, monkeypatch):
        monkeypatch.setattr(wb.sys, 'platform', 'linux')
        assert wb.get_rect(0) is None
        assert wb.get_work_area(0) is None
        assert wb.set_rect(0, AREA) is False
        assert wb.is_topmost(0) is False
