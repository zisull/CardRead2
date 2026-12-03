"""小米 MiMo 语音合成客户端

接口与 TAILIVE 里已验证的调用方式保持一致：OpenAI 兼容的
POST {base_url}/chat/completions
- 鉴权：Authorization: Bearer <api key>
- 正文放在 role=assistant 的消息里，role=user 放朗读风格描述
- audio.voice 选预置音色（茉莉/冰糖/苏打/白桦 等）
- 返回 choices[0].message.audio.data（base64 WAV）

合成分段：一段正文按句切开逐段合成，前端排队播放。音频不常驻——
落在会话临时目录里，播完由前端触发删除，下次重听重新合成。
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

# ── 缓存治理 ──
# 一段 120 字的 WAV 约 1.2MB，一章两三千万字节都很正常，必须自动回收，
# 否则读完几本书就是几个 G。策略：按总容量 + 存活天数双限，超出时按最久未用淘汰。
CACHE_MAX_BYTES = 300 * 1024 * 1024
CACHE_MAX_AGE_DAYS = 30
# 合成中断留下的 .part 半成品，超过这个时间就清掉
PART_MAX_AGE_SECONDS = 3600
# 淘汰目标水位：一次清理到上限的 80%，避免每写一个文件就扫一遍目录
CACHE_TRIM_RATIO = 0.8
# 两次自动清理之间的最小间隔（秒），目录大时 scandir 也不便宜
_PRUNE_INTERVAL_SECONDS = 90.0
_last_prune = {}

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
        _maybe_prune(self.cache_dir, keep=path)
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
        if not name.endswith(('.wav', '.part')):
            continue
        try:
            os.remove(os.path.join(cache_dir, name))
            removed += 1
        except OSError:
            continue
    return removed


def cache_stats(cache_dir: str) -> dict:
    """统计当前缓存占用（给设置页显示用）"""
    files, total = 0, 0
    if os.path.isdir(cache_dir):
        for entry in os.scandir(cache_dir):
            if entry.is_file() and entry.name.endswith('.wav'):
                files += 1
                try:
                    total += entry.stat().st_size
                except OSError:
                    continue
    return {'files': files, 'bytes': total}


def prune_cache(cache_dir: str, max_bytes: int = CACHE_MAX_BYTES,
                max_age_days: int = CACHE_MAX_AGE_DAYS,
                keep: str = '') -> int:
    """按「存活天数 + 总容量」回收缓存，返回删除的文件数

    Args:
        cache_dir: 缓存目录
        max_bytes: 缓存总容量上限
        max_age_days: 超过这个天数没被使用的音频直接删
        keep: 不参与淘汰的文件（刚写入的那个）
    """
    if not os.path.isdir(cache_dir):
        return 0
    import time as _time
    now = _time.time()
    age_limit = max_age_days * 86400
    entries = []
    removed = 0

    for entry in os.scandir(cache_dir):
        if not entry.is_file():
            continue
        name = entry.name
        is_wav = name.endswith('.wav')
        is_part = name.endswith('.part')
        if not (is_wav or is_part):
            continue
        try:
            st = entry.stat()
        except OSError:
            continue
        # 半成品：合成被中断留下的，放一段时间没人接手就删
        if is_part:
            if now - st.st_mtime > PART_MAX_AGE_SECONDS:
                try:
                    os.remove(entry.path)
                    removed += 1
                except OSError:
                    pass
            continue
        if keep and entry.path == keep:
            entries.append((st.st_mtime, st.st_size, entry.path))
            continue
        if now - st.st_mtime > age_limit:
            try:
                os.remove(entry.path)
                removed += 1
                continue
            except OSError:
                pass
        entries.append((st.st_mtime, st.st_size, entry.path))

    total = sum(size for _, size, _ in entries)
    if total <= max_bytes:
        return removed

    # 超限：最久未用的先删，直到降回水位线（刚写入的那个留到最后）
    target = int(max_bytes * CACHE_TRIM_RATIO)
    for _, size, path in sorted(entries, key=lambda e: e[0]):
        if total <= target:
            break
        if keep and path == keep:
            continue
        try:
            os.remove(path)
            total -= size
            removed += 1
        except OSError:
            continue
    return removed


def _maybe_prune(cache_dir: str, keep: str = '') -> None:
    """节流版 prune：间隔内只跑一次，失败不影响朗读"""
    import time as _time
    now = _time.time()
    if now - _last_prune.get(cache_dir, 0) < _PRUNE_INTERVAL_SECONDS:
        return
    _last_prune[cache_dir] = now
    try:
        prune_cache(cache_dir, keep=keep)
    except OSError:
        pass
