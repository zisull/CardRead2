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
def env(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        tts_dir = os.path.join(tmp, 'tts_session')
        # 朗读音频目录指向临时目录，避免动到真实 AppData/Temp
        monkeypatch.setattr('src.web.api_tts.get_tts_temp_dir', lambda: tts_dir)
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
        # WebView2 不认 file://，每段必须带可播放的 http 地址
        assert r['segments'][0]['url'].startswith('http://127.0.0.1:')
        assert r['segments'][0]['url'].endswith('a.wav')
        assert r['media_base'].startswith('http://127.0.0.1:')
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
        tts_dir = os.path.join(tmp, 'tts_session')
        os.makedirs(tts_dir, exist_ok=True)
        open(os.path.join(tts_dir, 'x.wav'), 'wb').write(b'x')
        r = api.tts_clear_cache()
        assert r['success'] is True
        assert r['removed'] == 1

    def test_release_only_inside_session_dir(self, env):
        api, _, tmp = env
        tts_dir = os.path.join(tmp, 'tts_session')
        os.makedirs(tts_dir, exist_ok=True)
        inside = os.path.join(tts_dir, 'a.wav')
        outside = os.path.join(tmp, 'keep.txt')
        open(inside, 'wb').write(b'x')
        open(outside, 'wb').write(b'x')

        assert api.tts_release(inside)['success'] is True
        assert not os.path.exists(inside)
        # 目录外的文件一律拒绝删除
        api.tts_release(outside)
        assert os.path.exists(outside)

    def test_release_all(self, env):
        api, _, tmp = env
        tts_dir = os.path.join(tmp, 'tts_session')
        os.makedirs(tts_dir, exist_ok=True)
        for name in ('a.wav', 'b.wav'):
            open(os.path.join(tts_dir, name), 'wb').write(b'x')
        assert api.tts_release_all()['removed'] == 2
        assert not os.listdir(tts_dir)
