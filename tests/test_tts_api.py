"""TTS 接口测试

真实网络被替换成假客户端，只验证配置校验、缺 Key 时的提示与返回结构。
"""
import os
import tempfile

import pytest

from src.core.data_store import DataStore
from src.web.api_tts import TTSMixin


class _Api(TTSMixin):
    def __init__(self, store, dirs):
        self._data_store = store
        self._dirs = dirs
        self._appdata_dir = dirs['base']
        self.saved = 0

    def _save_immediate(self):
        self.saved += 1


@pytest.fixture
def env():
    with tempfile.TemporaryDirectory() as tmp:
        store = DataStore(os.path.join(tmp, 'config.toml'))
        store.load()
        api = _Api(store, {'base': tmp, 'cache': os.path.join(tmp, 'cache')})
        try:
            yield api, store, tmp
        finally:
            store.close()


class TestConfig:
    def test_defaults_without_key(self, env):
        api, _, _ = env
        cfg = api.get_tts_config()
        assert cfg['has_key'] is False
        assert cfg['voice'] == '茉莉'
        assert cfg['model'] == 'mimo-v2.5-tts'
        assert cfg['voices']

    def test_save_key_and_voice(self, env):
        api, _, _ = env
        r = api.set_tts_config(api_key='sk-abc', voice='白桦')
        assert r['success'] is True
        assert r['has_key'] is True
        assert api.get_tts_config()['voice'] == '白桦'

    def test_rejects_whitespace_key(self, env):
        api, _, _ = env
        assert api.set_tts_config(api_key='sk abc')['success'] is False

    def test_rejects_bad_base_url(self, env):
        api, _, _ = env
        assert api.set_tts_config(base_url='api.example.com')['success'] is False

    def test_rejects_bad_model(self, env):
        api, _, _ = env
        assert api.set_tts_config(model='gpt-4o')['success'] is False

    def test_clear_key(self, env):
        api, _, _ = env
        api.set_tts_config(api_key='sk-abc')
        api.set_tts_config(clear_key=True)
        assert api.get_tts_config()['has_key'] is False

    def test_empty_update_rejected(self, env):
        api, _, _ = env
        assert api.set_tts_config()['success'] is False


class TestSynthesize:
    def test_requires_key(self, env):
        api, _, _ = env
        r = api.tts_synthesize('你好')
        assert r['success'] is False
        assert r.get('need_key') is True

    def test_rejects_overlong_text(self, env):
        api, _, _ = env
        api.set_tts_config(api_key='sk-abc')
        assert api.tts_synthesize('字' * 6001)['success'] is False

    def test_success_returns_segments(self, env, monkeypatch):
        api, _, tmp = env
        api.set_tts_config(api_key='sk-abc')

        class FakeClient:
            def __init__(self, *args, **kwargs):
                self.args = args

            def synthesize_many(self, text):
                return [(os.path.join(tmp, 'a.wav'), '第一段'), (os.path.join(tmp, 'b.wav'), '第二段')]

        monkeypatch.setattr('src.web.api_tts.MiMoTTS', FakeClient)
        r = api.tts_synthesize('第一段。第二段。')

        assert r['success'] is True
        assert len(r['segments']) == 2
        assert r['segments'][0]['path'].endswith('a.wav')
        assert r['voice'] == '茉莉'

    def test_tts_error_is_returned(self, env, monkeypatch):
        api, _, _ = env
        api.set_tts_config(api_key='sk-abc')

        class FakeClient:
            def __init__(self, *args, **kwargs):
                pass

            def synthesize_many(self, text):
                from src.core.tts import TTSError
                raise TTSError('API Key 无效或没有语音权限')

        monkeypatch.setattr('src.web.api_tts.MiMoTTS', FakeClient)
        r = api.tts_synthesize('你好')
        assert r['success'] is False
        assert 'API Key' in r['error']

    def test_clear_cache(self, env):
        api, _, tmp = env
        os.makedirs(os.path.join(tmp, 'cache', 'tts'), exist_ok=True)
        open(os.path.join(tmp, 'cache', 'tts', 'x.wav'), 'wb').write(b'x')
        r = api.tts_clear_cache()
        assert r['success'] is True
        assert r['removed'] == 1
