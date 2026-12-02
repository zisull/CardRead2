"""阅读统计 Mixin

统计页需要的按天曲线、连续天数与每日目标。数据来源是 reading_daily 表
（按天累计秒数），不是 TOML 里的累计总时长——后者只有一个数字，
画不出趋势，也没法判断今天读没读。
"""
from datetime import date, timedelta
from typing import Any, Dict

from loguru import logger

GOAL_SETTING = 'daily_goal_minutes'
DEFAULT_GOAL_MINUTES = 30


class StatsMixin:
    """阅读统计与目标"""

    def _daily_goal_minutes(self) -> int:
        raw = self._data_store.get_setting(GOAL_SETTING, DEFAULT_GOAL_MINUTES)
        try:
            return max(5, min(int(raw), 720))
        except (TypeError, ValueError):
            return DEFAULT_GOAL_MINUTES

    def get_reading_stats(self, days: int = 30) -> Dict[str, Any]:
        """返回最近 N 天的阅读曲线、连续天数与今日目标进度"""
        try:
            days = max(7, min(int(days), 365))
        except (TypeError, ValueError):
            days = 30

        # 进行中的会话先结算，否则今日数据要等关书才出现
        try:
            self._data_store.flush_reading_sessions()
        except Exception as e:
            logger.debug(f"结算阅读会话失败: {e}")

        daily = self._data_store.get_reading_daily()
        today = date.today()
        series = []
        for offset in range(days - 1, -1, -1):
            day = (today - timedelta(days=offset)).isoformat()
            series.append({'day': day, 'seconds': int(daily.get(day, 0))})

        today_seconds = series[-1]['seconds'] if series else 0
        # 今天还没读时从昨天开始数，避免凌晨打开统计就显示 0 天
        cursor = today if daily.get(today.isoformat(), 0) > 0 else today - timedelta(days=1)
        streak = 0
        while daily.get(cursor.isoformat(), 0) > 0:
            streak += 1
            cursor -= timedelta(days=1)

        return {
            'success': True,
            'days': days,
            'series': series,
            'today_seconds': today_seconds,
            'today_minutes': today_seconds // 60,
            'goal_minutes': self._daily_goal_minutes(),
            'streak_days': streak,
            'total_seconds': sum(int(v) for v in daily.values()),
            'total_display': self._data_store.get_reading_time_display(),
            'max_day_seconds': max((d['seconds'] for d in series), default=0),
            'active_days': sum(1 for d in series if d['seconds'] > 0),
        }

    def set_daily_goal(self, minutes: int) -> Dict[str, Any]:
        try:
            minutes = int(minutes)
        except (TypeError, ValueError):
            return {'success': False, 'error': '目标必须是分钟数'}
        if not (5 <= minutes <= 720):
            return {'success': False, 'error': '每日目标需在 5 - 720 分钟之间'}
        self._data_store.set_setting(GOAL_SETTING, minutes)
        self._save_immediate()
        return {'success': True, 'goal_minutes': minutes}

    def clear_reading_stats(self) -> Dict[str, Any]:
        """只清空按天曲线，不动累计总时长与阅读进度"""
        ok = self._data_store.db_store.clear_reading_daily()
        return {'success': bool(ok)}
