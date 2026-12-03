"""小米 MiMo TTS 朗读接口

前端按段落来要音频：一次请求返回该段切分后的若干 WAV 地址，前端排队播放。
音频不做长期缓存——播完由前端调 tts_release 删除，下次重听重新合成。
"""
import os
from typing import Any, Dict, List, Optional

from loguru import logger

from src.core.media_server import ensure_server
from src.core.tts import (CACHE_MAX_BYTES, CACHE_MAX_AGE_DAYS, DEFAULT_BASE_URL,
                          DEFAULT_MODEL, DEFAULT_VOICE, MAX_TEXT_CHARS, MiMoTTS,
                          PRESET_VOICES, TTSError, cache_stats, clear_cache)
from src.utils.file_utils import get_tts_temp_dir

_KEY_SETTING = 'tts_api_key'
_VOICE_SETTING = 'tts_voice'
_MODEL_SETTING = 'tts_model'
_BASE_URL_SETTING = 'tts_base_url'

_ALLOWED_MODEL_PREFIX = 'mimo-'


class TTSMixin:
    """朗读相关的配置与合成接口"""

    # ── 配置 ──

    def _tts_cache_dir(self) -> str:
        return get_tts_temp_dir()

    def _tts_settings(self) -> Dict[str, str]:
        return {
            'api_key': str(self._data_store.get_setting(_KEY_SETTING, '') or ''),
            'voice': str(self._data_store.get_setting(_VOICE_SETTING, DEFAULT_VOICE) or DEFAULT_VOICE),
            'model': str(self._data_store.get_setting(_MODEL_SETTING, DEFAULT_MODEL) or DEFAULT_MODEL),
            'base_url': str(self._data_store.get_setting(_BASE_URL_SETTING, DEFAULT_BASE_URL) or DEFAULT_BASE_URL),
        }

    def get_tts_config(self) -> Dict[str, Any]:
        cfg = self._tts_settings()
        stats = cache_stats(self._tts_cache_dir())
        return {
            'success': True,
            'has_key': bool(cfg['api_key']),
            'voice': cfg['voice'],
            'model': cfg['model'],
            'base_url': cfg['base_url'],
            'voices': PRESET_VOICES,
            'default_voice': DEFAULT_VOICE,
            'cache': {
                'files': stats['files'],
                'mb': round(stats['bytes'] / 1048576, 1),
                'max_mb': round(CACHE_MAX_BYTES / 1048576),
                'max_age_days': CACHE_MAX_AGE_DAYS,
            },
        }

    def set_tts_config(self, api_key: Optional[str] = None, voice: Optional[str] = None,
                       model: Optional[str] = None, base_url: Optional[str] = None,
                       clear_key: bool = False) -> Dict[str, Any]:
        updates: Dict[str, str] = {}
        if clear_key:
            updates[_KEY_SETTING] = ''
        elif isinstance(api_key, str) and api_key.strip():
            key = api_key.strip()
            if len(key) > 200 or any(ch.isspace() for ch in key):
                return {'success': False, 'error': 'API Key 格式不正确'}
            updates[_KEY_SETTING] = key
        if voice is not None:
            voice = str(voice).strip()
            if not voice or len(voice) > 32:
                return {'success': False, 'error': '音色名称不合法'}
            updates[_VOICE_SETTING] = voice
        if model is not None:
            model = str(model).strip()
            if not model.startswith(_ALLOWED_MODEL_PREFIX) or len(model) > 60:
                return {'success': False, 'error': '模型名称不合法'}
            updates[_MODEL_SETTING] = model
        if base_url is not None:
            url = str(base_url).strip().rstrip('/')
            if not url.startswith(('http://', 'https://')) or len(url) > 300:
                return {'success': False, 'error': '接口地址必须以 http(s):// 开头'}
            updates[_BASE_URL_SETTING] = url
        if not updates:
            return {'success': False, 'error': '没有需要保存的配置'}
        self._data_store.update_settings(updates)
        self._save_immediate()
        logger.info(f"TTS 配置已更新: {sorted(updates)}")
        return {'success': True, **{k: v for k, v in self.get_tts_config().items() if k != 'voices'}}

    # ── 合成 ──

    def tts_synthesize(self, text: str) -> Dict[str, Any]:
        text = (text or '').strip()
        if not text:
            return {'success': False, 'error': '没有需要朗读的文字'}
        if len(text) > MAX_TEXT_CHARS:
            return {'success': False, 'error': f'单段文字过长（上限 {MAX_TEXT_CHARS} 字）'}
        cfg = self._tts_settings()
        if not cfg['api_key']:
            return {'success': False, 'error': '请先在设置里填写小米 MiMo API Key', 'need_key': True}
        cache_dir = self._tts_cache_dir()
        client = MiMoTTS(cfg['base_url'], cfg['api_key'], cfg['model'],
                         cfg['voice'], cache_dir)
        try:
            segments: List[Dict[str, str]] = [
                {'path': path, 'text': chunk}
                for path, chunk in client.synthesize_many(text)
            ]
        except TTSError as e:
            return {'success': False, 'error': str(e)}
        except Exception as e:
            logger.error(f"语音合成异常: {e}")
            return {'success': False, 'error': '语音合成失败'}
        # WebView2 会拒绝 file:// 的媒体加载，音频必须走回环 http 源
        base = ensure_server(cache_dir)
        for seg in segments:
            seg['url'] = base + os.path.basename(seg['path'])
        return {'success': True, 'segments': segments, 'voice': cfg['voice'],
                'media_base': base}

    def tts_clear_cache(self) -> Dict[str, Any]:
        try:
            removed = clear_cache(self._tts_cache_dir())
            return {'success': True, 'removed': removed}
        except Exception as e:
            logger.error(f"清理语音缓存失败: {e}")
            return {'success': False, 'error': '清理失败'}

    def tts_release(self, path: str) -> Dict[str, Any]:
        """播放完释放单段音频（只允许删会话临时目录里的文件）"""
        try:
            target = os.path.realpath(str(path or ''))
            root = os.path.realpath(self._tts_cache_dir())
            if not target.startswith(root + os.sep) or not os.path.isfile(target):
                return {'success': True, 'skipped': True}
            os.remove(target)
            return {'success': True}
        except FileNotFoundError:
            return {'success': True}
        except OSError as e:
            # Windows 上文件仍被 WebView 占用时会失败，留着由启动清空兜底
            logger.debug(f"释放音频失败: {e}")
            return {'success': False}

    def tts_release_all(self) -> Dict[str, Any]:
        """停止朗读时清掉本会话所有音频"""
        try:
            return {'success': True, 'removed': clear_cache(self._tts_cache_dir())}
        except OSError:
            return {'success': False}
    def tts_test(self) -> Dict[str, Any]:
        """设置页的「试听」：合成一句短文本"""
        return self.tts_synthesize('你好，这是朗读测试。')
