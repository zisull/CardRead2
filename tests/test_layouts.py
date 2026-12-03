"""首页布局注册表测试

「国风韵」(flow) 已下线：注册表、静态文件、已保存设置三处都要一致，
否则老用户升级后会打开一个不存在的布局。
"""
import os
import tempfile

import pytest

from src.core.data_store import DataStore
from src.web.api_helpers import AVAILABLE_LAYOUTS, LAYOUTS_META
from src.web.api_themes import ThemesMixin

STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          'src', 'web', 'static')


class _Api(ThemesMixin):
    def __init__(self, store):
        self._data_store = store
        self._appdata_dir = os.path.dirname(store.config_file)

    def _save_immediate(self):
        self._data_store.save()


@pytest.fixture
def api():
    with tempfile.TemporaryDirectory() as tmp:
        store = DataStore(os.path.join(tmp, 'read_config.toml'))
        store.load()
        try:
            yield _Api(store)
        finally:
            store.close()


class TestLayoutRegistry:
    def test_flow_removed(self):
        assert 'flow' not in AVAILABLE_LAYOUTS
        assert not os.path.exists(os.path.join(STATIC_DIR, 'flow.html'))

    def test_every_layout_has_page(self):
        for layout in AVAILABLE_LAYOUTS:
            assert os.path.isfile(os.path.join(STATIC_DIR, f'{layout}.html')), layout

    def test_meta_matches_registry(self):
        meta_ids = {item['id'] for item in LAYOUTS_META}
        assert meta_ids == AVAILABLE_LAYOUTS

    def test_default_layout(self, api):
        assert api.get_home_layout() == 'nautical'

    def test_removed_layout_falls_back(self, api):
        api._data_store.set_setting('home_layout', 'flow')
        assert api.get_home_layout() == 'nautical'
        # 同时把设置改正，避免每次都走回退分支
        assert api._data_store.get_setting('home_layout') == 'nautical'

    def test_invalid_layout_rejected(self, api):
        assert api.set_home_layout('flow')['success'] is False
