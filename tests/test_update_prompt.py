"""更新提示与「跳过此版本」测试

用户跳过某个版本后，后端不应再推送 available（否则每次启动都弹窗/亮徽标），
但手动检查仍要能看到真实状态。
"""
import json
import os
import re
import tempfile

import pytest

from src.core.data_store import DataStore
from src.web.api_update import UpdateMixin


class _FakeUpdater:
    def __init__(self, status):
        self._status = status

    def status(self):
        return dict(self._status)


class _Window:
    def __init__(self):
        self.calls = []

    def evaluate_js(self, code):
        self.calls.append(code)


class _Api(UpdateMixin):
    def __init__(self, store, status=None):
        self._data_store = store
        self._fake = _FakeUpdater(status or {'phase': 'available', 'remote_version': '0.0.6',
                                             'local_version': '0.0.5', 'notes': '修了几个问题',
                                             'error': '', 'progress': 0})
        self._window = _Window()
        self.saved = 0

    def _updater_obj(self):
        return self._fake

    def _save_immediate(self):
        self.saved += 1


@pytest.fixture
def api():
    with tempfile.TemporaryDirectory() as tmp:
        store = DataStore(os.path.join(tmp, 'config.toml'))
        store.load()
        try:
            yield _Api(store)
        finally:
            store.close()


def test_status_marks_skipped(api):
    api.skip_update_version('0.0.6')
    st = api.get_update_status()
    assert st['skipped'] is True
    assert st['notes'] == '修了几个问题'


def test_skip_is_per_version(api):
    api.skip_update_version('0.0.6')
    api._fake._status['remote_version'] = '0.0.7'
    assert api.get_update_status()['skipped'] is False


def test_notify_suppressed_when_skipped(api):
    api.skip_update_version('0.0.6')
    api._notify_update_status()
    assert api._window.calls == []


def test_notify_contains_notes(api):
    api._notify_update_status()
    assert len(api._window.calls) == 1
    code = api._window.calls[0]
    match = re.search(r'onUpdateNotify\((\{.*\})\);', code)
    payload = json.loads(match.group(1))
    assert payload['notes'] == '修了几个问题'
    assert payload['phase'] == 'available'


def test_clear_skip(api):
    api.skip_update_version('0.0.6')
    api.skip_update_version('')
    assert api.get_update_status()['skipped'] is False
