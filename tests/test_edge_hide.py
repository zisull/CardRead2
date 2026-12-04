"""贴边隐藏：几何计算与状态机

不依赖真实窗口，注入假探针跑完整流程：吸附 → 缩回 → 唤回。
"""
from src.core.edge_hide import (EdgeHideController, collapsed_x, cursor_in_strip,
                                cursor_outside, detect_edge, expanded_x)

WORK = (0, 0, 1000, 800)


class FakeProbe:
    def __init__(self, rect, cursor, left=False, work=None):
        self._rect = rect
        self._cursor = cursor
        self._left = left
        self._work = work or WORK
        self.moves = []

    def rect(self):
        return self._rect

    def workarea(self):
        return self._work

    def set_work(self, work):
        self._work = work

    def cursor(self):
        return self._cursor

    def left_down(self):
        return self._left

    def move_x(self, x):
        left, top, right, bottom = self._rect
        width = right - left
        self._rect = (int(x), top, int(x) + width, bottom)
        self.moves.append(int(x))
        return True

    # 测试辅助
    def place(self, rect):
        self._rect = rect

    def cursor_to(self, xy):
        self._cursor = xy

    def hold(self, down):
        self._left = down


class TestGeometry:
    def test_detect_left(self):
        assert detect_edge((5, 100, 705, 700), WORK) == 'left'

    def test_detect_right(self):
        assert detect_edge((295, 100, 995, 700), WORK) == 'right'

    def test_detect_none_in_middle(self):
        assert detect_edge((500, 100, 900, 700), WORK) is None

    def test_detect_respects_margin(self):
        assert detect_edge((11, 100, 711, 700), WORK) == 'left'
        assert detect_edge((13, 100, 713, 700), WORK) is None

    def test_collapsed_x_right(self):
        assert collapsed_x((300, 100, 1000, 700), WORK, 'right') == 1000 - 8

    def test_collapsed_x_left(self):
        # 左边缩回：只留 8px 在屏幕内
        assert collapsed_x((0, 100, 700, 700), WORK, 'left') == 0 - 700 + 8

    def test_expanded_x(self):
        assert expanded_x((992, 100, 1692, 700), WORK, 'right') == 300
        assert expanded_x((-692, 100, 8, 700), WORK, 'left') == 0

    def test_cursor_in_strip(self):
        rect = (992, 100, 1692, 700)
        assert cursor_in_strip((996, 300), rect, WORK, 'right') is True
        assert cursor_in_strip((900, 300), rect, WORK, 'right') is False
        # 纵向超出窗口范围不算
        assert cursor_in_strip((996, 900), rect, WORK, 'right') is False

    def test_cursor_outside(self):
        rect = (300, 100, 1000, 700)
        assert cursor_outside((200, 300), rect) is True
        assert cursor_outside((500, 300), rect) is False
        assert cursor_outside((305, 305), rect) is False


class TestStateMachine:
    def _controller(self, probe, enabled=True, delay_ms=1000):
        return EdgeHideController(probe=probe, enabled=enabled, delay_ms=delay_ms)

    def test_snaps_when_near_edge(self):
        probe = FakeProbe((295, 100, 995, 700), (500, 300))
        ctl = self._controller(probe)
        ctl.tick(0.0)          # 首帧只记位置
        ctl.tick(0.3)          # 稳定后吸附
        assert ctl.edge == 'right'
        assert probe.moves == [300]      # 对齐到 work_right - width

    def test_no_snap_in_middle(self):
        probe = FakeProbe((400, 100, 1100, 700), (500, 300))
        ctl = self._controller(probe)
        ctl.tick(0.0)
        ctl.tick(0.3)
        assert ctl.edge is None
        assert probe.moves == []

    def test_collapses_after_delay_outside(self):
        probe = FakeProbe((300, 100, 1000, 700), (500, 300))
        ctl = self._controller(probe, delay_ms=1000)
        ctl.edge = 'right'
        ctl.tick(0.0)                       # 记录位置
        probe.cursor_to((100, 300))         # 鼠标离开窗口
        ctl.tick(0.3)                       # 开始计时
        ctl.tick(1.0)                       # 还没到 1s
        assert ctl.collapsed is False
        ctl.tick(1.5)                       # 超过 delay，缩回
        assert ctl.collapsed is True
        assert probe.moves[-1] == 992       # 只剩 8px

    def test_does_not_collapse_when_cursor_inside(self):
        probe = FakeProbe((300, 100, 1000, 700), (500, 300))
        ctl = self._controller(probe, delay_ms=500)
        ctl.edge = 'right'
        ctl.tick(0.0)
        for t in (0.3, 1.0, 3.0):
            ctl.tick(t)
        assert ctl.collapsed is False

    def test_expands_when_cursor_enters_strip(self):
        probe = FakeProbe((992, 100, 1692, 700), (500, 300))
        ctl = self._controller(probe)
        ctl.edge = 'right'
        ctl.collapsed = True
        probe.cursor_to((996, 300))         # 落在把手上
        ctl.tick(0.0)                       # 首帧只记位置（缩回也算一次移动）
        ctl.tick(0.4)                       # 稳定后唤回
        assert ctl.collapsed is False
        assert probe.moves[-1] == 300       # 回到展开位置

    def test_ignores_everything_while_mouse_down(self):
        probe = FakeProbe((295, 100, 995, 700), (100, 300), left=True)
        ctl = self._controller(probe)
        ctl.tick(0.0)
        ctl.tick(0.3)
        assert ctl.edge is None
        assert probe.moves == []

    def test_waits_for_settle_after_move(self):
        probe = FakeProbe((295, 100, 995, 700), (500, 300))
        ctl = self._controller(probe)
        ctl.tick(0.0)
        ctl.tick(0.05)      # 位置刚变，还没稳定
        assert probe.moves == []
        ctl.tick(0.4)
        assert probe.moves == [300]

    def test_leaving_edge_clears_state(self):
        probe = FakeProbe((300, 100, 1000, 700), (500, 300))
        ctl = self._controller(probe)
        ctl.edge = 'right'
        probe.place((200, 100, 900, 700))   # 被拖离右边缘
        ctl.tick(0.0)
        ctl.tick(0.3)
        assert ctl.edge is None

    def test_disabled_does_nothing(self):
        probe = FakeProbe((295, 100, 995, 700), (500, 300))
        ctl = self._controller(probe, enabled=False)
        assert ctl.tick(0.0) is False
        assert ctl.tick(0.3) is False
        assert probe.moves == []

    def test_disable_expands_immediately(self):
        probe = FakeProbe((992, 100, 1692, 700), (500, 300))
        ctl = self._controller(probe)
        ctl.edge = 'right'
        ctl.collapsed = True
        ctl.configure(enabled=False)
        assert ctl.collapsed is False
        assert probe.moves[-1] == 300

    def test_delay_clamped(self):
        ctl = self._controller(FakeProbe((0, 0, 10, 10), (0, 0)))
        ctl.configure(delay_ms=10)
        assert ctl.delay_ms == 300
        ctl.configure(delay_ms=99999)
        assert ctl.delay_ms == 5000

    def test_on_collapsed_callback(self):
        events = []
        probe = FakeProbe((300, 100, 1000, 700), (500, 300))
        ctl = EdgeHideController(probe=probe, enabled=True, delay_ms=300,
                                 on_collapsed=lambda c, e: events.append((c, e)))
        ctl.edge = 'right'
        ctl.tick(0.0)
        probe.cursor_to((100, 300))
        ctl.tick(0.3)
        ctl.tick(0.8)
        assert (True, 'right') in events


class TestMaximized:
    def test_maximized_does_not_collapse(self):
        probe = FakeProbe(WORK, (500, 300))
        ctl = EdgeHideController(probe=probe, enabled=True, delay_ms=300)
        ctl.edge = 'right'
        probe.cursor_to((5000, 5000))   # 鼠标在屏幕外
        ctl.tick(0.0)
        ctl.tick(0.4)
        ctl.tick(2.0)
        assert ctl.collapsed is False
        assert probe.moves == []

    def test_maximized_expands_if_already_collapsed(self):
        probe = FakeProbe(WORK, (500, 300))
        ctl = EdgeHideController(probe=probe, enabled=True)
        ctl.edge = 'right'
        ctl.collapsed = True
        ctl.tick(0.0)
        ctl.tick(0.4)
        assert ctl.collapsed is False


class TestMultiMonitor:
    def test_expands_on_original_monitor(self):
        """缩回后窗口大部分在屏幕外，不能因为 MonitorFromWindow 飘到隔壁屏就换边"""
        probe = FakeProbe((300, 100, 1000, 700), (500, 300))
        ctl = EdgeHideController(probe=probe, enabled=True, delay_ms=300)
        ctl.edge = 'right'
        ctl.tick(0.0, force=True)          # 锁定当前屏
        ctl.collapse()
        assert probe.rect()[0] == 992

        # 模拟判到第二块屏（右移 1000）
        probe.set_work((1000, 0, 2000, 800))
        probe.cursor_to((996, 300))
        ctl.tick(0.5, force=True)
        assert ctl.collapsed is False
        # 回到第一块屏的展开位置 300；若误用第二块屏会算成 2000-700=1300
        assert probe.rect()[0] == 300


class TestMultiWindowControllers:
    """EdgeMixin 要给主窗口 + 每个阅读窗口各挂一份状态机"""

    class _FakeWindow:
        def __init__(self, tag):
            self.tag = tag

    def _mixin(self):
        from src.web.api_edge import EdgeMixin
        obj = type('M', (EdgeMixin,), {})()
        obj._data_store = type('DS', (), {
            'get_setting': lambda self, k, d=None: d,
            'set_setting': lambda self, k, v: None,
        })()
        obj._save_immediate = lambda: None
        obj._window = self._FakeWindow('main')
        return obj

    def test_two_windows_have_separate_controllers(self):
        obj = self._mixin()
        w1 = self._FakeWindow('main')
        w2 = self._FakeWindow('reader')
        obj._window = w1
        obj._start_edge_controller(w1, FakeProbe((0, 0, 500, 400), (250, 200)))
        obj._start_edge_controller(w2, FakeProbe((0, 0, 300, 400), (150, 200)))
        assert len(obj._edge_controllers()) == 2
        assert obj._edge_controller_ref() is obj._edge_controllers()[id(w1)][1]

    def test_set_edge_hide_applies_to_all_windows(self):
        obj = self._mixin()
        w1, w2 = self._FakeWindow('main'), self._FakeWindow('reader')
        obj._window = w1
        obj._start_edge_controller(w1, FakeProbe((0, 0, 500, 400), (250, 200)))
        obj._start_edge_controller(w2, FakeProbe((0, 0, 300, 400), (150, 200)))
        obj.set_edge_hide(True, 2500)
        for _, ctl in obj._edge_controllers().values():
            assert ctl.enabled is True
            assert ctl.delay_ms == 2500

    def test_stop_removes_only_that_window(self):
        obj = self._mixin()
        w1, w2 = self._FakeWindow('main'), self._FakeWindow('reader')
        obj._window = w1
        obj._start_edge_controller(w1, FakeProbe((0, 0, 500, 400), (250, 200)))
        obj._start_edge_controller(w2, FakeProbe((0, 0, 300, 400), (150, 200)))
        obj._stop_edge_hide(w2)
        assert len(obj._edge_controllers()) == 1
        assert id(w1) in obj._edge_controllers()
