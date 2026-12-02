"""小米 MiMo 语音合成客户端

接口与 TAILIVE 里已验证的调用方式保持一致：OpenAI 兼容的
POST {base_url}/chat/completions
- 鉴权：Authorization: Bearer <api key>
- 正文放在 role=assistant 的消息里，role=user 放朗读风格描述
- audio.voice 选预置音色（茉莉/冰糖/苏打/白桦 等）
- 返回 choices[0].message.audio.data（base64 WAV）

合成分段 + 磁盘缓存：同一段文字同一音色只请求一次，避免重复计费。
"""
import base64
import hashlib
import json
import os
import re
import threading
import urllib.error
import urllib.request

DEFAULT_BASE_URL = 'https://api.xiaomimimo.com/v1'
DEFAULT_MODEL = 'mimo-v2.5-tts'
DEFAULT_VOICE = '茉莉'
DEFAULT_STYLE = '自然朗读，语速适中，句间适当停顿。'

# 每段字数上限：太长会让单次请求变慢、失败重试代价高，也让前端等待更久
SEGMENT_CHARS = 120
MAX_TEXT_CHARS = 6000

PRESET_VOICES = [
    {'id': '茉莉', 'label': '茉莉 · 女声 甜润'},
    {'id': '冰糖', 'label': '冰糖 · 女声 清亮'},
    {'id': '苏打', 'label': '苏打 · 男声'},
    {'id': '白桦', 'label': '白桦 · 男声 沉稳'},
    {'id': 'Mia', 'label': 'Mia · 英文女声'},
    {'id': 'Milo', 'label': 'Milo · 英文男声'},
]

_SENTENCE_SPLIT = re.compile(r'(?<=[。！？!?；;\n])')


class TTSError(Exception):
    """语音合成失败，message 直接给用户看"""


def split_text(text: str, limit: int = SEGMENT_CHARS):
    """把正文切成适合单次合成的短句

    先按句末标点切，再按长度合并；单句超长时优先在逗号处断开，实在没有标点才硬切。
    """
    text = re.sub(r'[ \t\r\f\v]+', ' ', (text or '')).strip()
    if not text:
        return []
    sentences = [s.strip() for s in _SENTENCE_SPLIT.split(text) if s and s.strip()]
    chunks = []
    buffer = ''
    for sentence in sentences:
        if len(buffer) + len(sentence) <= limit:
            buffer += sentence
            continue
        if buffer:
            chunks.append(buffer)
            buffer = ''
        rest = sentence
        while len(rest) > limit:
            cut = limit
            for sep in ('，', ',', '、', '：', ':'):
                pos = rest.rfind(sep, 0, limit)
                if pos >= limit // 3:
                    cut = pos + 1
                    break
            chunks.append(rest[:cut])
            rest = rest[cut:]
        buffer = rest
    if buffer:
        chunks.append(buffer)
    return [c for c in (s.strip() for s in chunks) if c]


def normalize_wav(data: bytes) -> bytes:
    """校正 RIFF/data 长度字段

    模型返回的 WAV 偶发出现长度字段与实际字节数不一致，Chromium 会因此拒绝播放。
    """
    if len(data) < 44 or data[0:4] != b'RIFF' or data[8:12] != b'WAVE':
        raise TTSError('语音接口返回的不是有效 WAV')
    offset = 12
    data_offset = -1
    while offset + 8 <= len(data):
        tag = data[offset:offset + 4]
        size = int.from_bytes(data[offset + 4:offset + 8], 'little')
        content = offset + 8
        if tag == b'data':
            data_offset = content
            break
        offset = content + size + (size % 2)
    if data_offset < 0:
        raise TTSError('语音数据缺少音频段')
    fixed = bytearray(data)
    fixed[4:8] = (len(data) - 8).to_bytes(4, 'little')
    fixed[data_offset - 4:data_offset] = (len(data) - data_offset).to_bytes(4, 'little')
    return bytes(fixed)


class MiMoTTS:
    """最小可用的 MiMo TTS 客户端（同步，调用方负责放到后台线程或不阻塞 UI）"""

    def __init__(self, base_url: str, api_key: str, model: str, voice: str,
                 cache_dir: str, style: str = DEFAULT_STYLE,
                 timeout: float = 30.0, opener=None):
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip('/')
        self.api_key = api_key or ''
        self.model = model or DEFAULT_MODEL
        self.voice = voice or DEFAULT_VOICE
        self.style = style or DEFAULT_STYLE
        self.cache_dir = cache_dir
        self.timeout = timeout
        self._opener = opener or self._http_post

    # ── 网络 ──

    def _http_post(self, url: str, body: bytes, headers: dict) -> bytes:
        req = urllib.request.Request(url, data=body, headers=headers, method='POST')
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return resp.read()

    def _request_audio(self, text: str) -> bytes:
        if not self.api_key:
            raise TTSError('尚未填写小米 MiMo API Key')
        payload = {
            'model': self.model,
            'messages': [
                {'role': 'user', 'content': self.style},
                {'role': 'assistant', 'content': text},
            ],
            'audio': {'format': 'wav', 'voice': self.voice},
        }
        headers = {
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {self.api_key}',
        }
        try:
            raw = self._opener(f'{self.base_url}/chat/completions',
                               json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                               headers)
        except urllib.error.HTTPError as e:
            raise TTSError(self._http_error_message(e.code)) from e
        except urllib.error.URLError as e:
            raise TTSError(f'连不上语音接口：{e.reason}') from e
        except TimeoutError as e:
            raise TTSError('语音接口超时，请稍后重试') from e

        try:
            data = json.loads(raw)
        except (ValueError, TypeError) as e:
            raise TTSError('语音接口返回内容无法解析') from e
        audio_b64 = (data.get('choices') or [{}])[0].get('message', {}).get('audio', {}).get('data')
        if not audio_b64:
            message = ''
            try:
                message = data.get('base_resp', {}).get('status_msg', '')
            except AttributeError:
                pass
            raise TTSError(f'语音接口未返回音频{"：" + message if message else ""}')
        try:
            return normalize_wav(base64.b64decode(audio_b64))
        except (ValueError, TypeError) as e:
            raise TTSError('语音数据解码失败') from e

    @staticmethod
    def _http_error_message(code: int) -> str:
        if code in (401, 403):
            return 'API Key 无效或没有语音权限'
        if code == 402:
            return '账户余额不足'
        if code == 429:
            return '请求太频繁，请稍后重试'
        if 500 <= code < 600:
            return '语音服务暂时不可用，请稍后重试'
        return f'语音接口请求失败（HTTP {code}）'

    # ── 缓存 ──

    def cache_path(self, text: str) -> str:
        key = hashlib.sha256(f'{self.model}|{self.voice}|{self.style}|{text}'.encode('utf-8')).hexdigest()[:24]
        return os.path.join(self.cache_dir, key + '.wav')

    def synthesize(self, text: str) -> str:
        """合成一段文字，返回本地 WAV 路径（命中缓存则直接返回）"""
        text = (text or '').strip()
        if not text:
            raise TTSError('没有需要朗读的文字')
        os.makedirs(self.cache_dir, exist_ok=True)
        path = self.cache_path(text)
        if os.path.isfile(path) and os.path.getsize(path) > 44:
            return path
        audio = self._request_audio(text)
        # 临时名带线程号：同一段文字被并发请求时不至于互相覆盖半成品
        tmp = f'{path}.{os.getpid()}.{threading.get_ident()}.part'
        with open(tmp, 'wb') as f:
            f.write(audio)
        os.replace(tmp, path)
        return path

    def synthesize_many(self, text: str):
        """按句切分后逐段合成，返回 [(路径, 文本)]；中途失败抛 TTSError"""
        chunks = split_text(text)
        if not chunks:
            raise TTSError('没有需要朗读的文字')
        result = []
        for chunk in chunks:
            result.append((self.synthesize(chunk), chunk))
        return result


def clear_cache(cache_dir: str) -> int:
    """清空语音缓存，返回删除的文件数"""
    if not os.path.isdir(cache_dir):
        return 0
    removed = 0
    for name in os.listdir(cache_dir):
        if not name.endswith('.wav'):
            continue
        try:
            os.remove(os.path.join(cache_dir, name))
            removed += 1
        except OSError:
            continue
    return removed
