"""阅读统计测试

按天记账的关键点：进行中的会话要能定时结算（否则强退丢时长），
连续天数在「今天还没读」时不能直接显示 0。
"""
import os
import tempfile
from datetime import date, timedelta

import pytest

from src.core.data_store import DataStore
from src.web.api_stats import StatsMixin


class _StatsApi(StatsMixin):
    def __init__(self, store):
        self._data_store = store
        self.saved = 0

    def _save_immediate(self):
        self.saved += 1


@pytest.fixture
def store():
    with tempfile.TemporaryDirectory() as tmp:
        s = DataStore(os.path.join(tmp, 'config.toml'))
        s.load()
        try:
            yield s
        finally:
            s.close()


@pytest.fixture
def api(store):
    return _StatsApi(store)


def _today():
    return date.today().isoformat()


def _days_ago(n):
    return (date.today() - timedelta(days=n)).isoformat()


class TestSessionAccounting:
    def test_stop_session_records_today(self, store, monkeypatch):
        clock = {'t': 1000.0}
        monkeypatch.setattr('src.core.data_store.time.time', lambda: clock['t'])
        store.start_reading_session('书')
        clock['t'] = 1120.0
        store.stop_reading_session('书')

        assert store.get_reading_daily()[_today()] == 120
        assert store.get_reading_time_seconds() == 120

    def test_flush_keeps_session_alive(self, store, monkeypatch):
        clock = {'t': 1000.0}
        monkeypatch.setattr('src.core.data_store.time.time', lambda: clock['t'])
        store.start_reading_session('书')

        clock['t'] = 1060.0
        assert store.flush_reading_sessions() == 60
        assert store.get_reading_daily()[_today()] == 60
        # 会话没结束，还能继续累计
        clock['t'] = 1090.0
        store.stop_reading_session('书')
        assert store.get_reading_daily()[_today()] == 90
        assert store.get_active_sessions() == {}

    def test_no_double_count_after_flush(self, store, monkeypatch):
        clock = {'t': 1000.0}
        monkeypatch.setattr('src.core.data_store.time.time', lambda: clock['t'])
        store.start_reading_session('书')
        clock['t'] = 1100.0
        store.flush_reading_sessions()
        store.flush_reading_sessions()  # 同一时刻重复结算不应再加
        assert store.get_reading_daily()[_today()] == 100


class TestReadingStats:
    def test_series_has_full_window(self, api, store):
        store.db_store.add_reading_seconds(_today(), 600)
        r = api.get_reading_stats(7)

        assert len(r['series']) == 7
        assert r['series'][-1]['day'] == _today()
        assert r['today_seconds'] == 600
        assert r['today_minutes'] == 10

    def test_streak_counts_today_and_previous_days(self, api, store):
        for offset in range(3):
            store.db_store.add_reading_seconds(_days_ago(offset), 60)
        assert api.get_reading_stats(30)['streak_days'] == 3

    def test_streak_falls_back_to_yesterday(self, api, store):
        """今天还没读时，连续天数按到昨天为止算，不该直接归零"""
        for offset in (1, 2):
            store.db_store.add_reading_seconds(_days_ago(offset), 60)
        assert api.get_reading_stats(30)['streak_days'] == 2

    def test_gap_breaks_streak(self, api, store):
        store.db_store.add_reading_seconds(_today(), 60)
        store.db_store.add_reading_seconds(_days_ago(2), 60)
        assert api.get_reading_stats(30)['streak_days'] == 1

    def test_goal_defaults_and_clamps(self, api, store):
        assert api.get_reading_stats(7)['goal_minutes'] == 30
        assert api.set_daily_goal(45)['success'] is True
        assert api.get_reading_stats(7)['goal_minutes'] == 45
        assert api.set_daily_goal(1)['success'] is False
        assert api.set_daily_goal('abc')['success'] is False

    def test_clear_only_resets_daily(self, api, store):
        store.db_store.add_reading_seconds(_today(), 600)
        store._reading_time = 600
        assert api.clear_reading_stats()['success'] is True
        assert store.get_reading_daily() == {}
        assert store.get_reading_time_seconds() == 600
