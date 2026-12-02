"""小米 MiMo TTS 客户端测试

网络层用注入的 opener 模拟，覆盖：分段、WAV 长度修正、缓存命中、
鉴权/限流错误映射，避免测试真的去请求计费接口。
"""
import base64
import json
import os
import struct
import urllib.error

import pytest

from src.core.tts import (MiMoTTS, TTSError, clear_cache, normalize_wav,
                          split_text)


def make_wav(seconds=0.1, sample_rate=16000):
    frames = b'\x00\x00' * int(sample_rate * seconds)
    return (b'RIFF' + struct.pack('<I', 36 + len(frames)) + b'WAVEfmt ' +
            struct.pack('<IHHIIHH', 16, 1, 1, sample_rate, sample_rate * 2, 2, 16) +
            b'data' + struct.pack('<I', len(frames)) + frames)


def make_opener(audio, calls=None):
    payload = {'choices': [{'message': {'audio': {'data': base64.b64encode(audio).decode()}}}]}
    body = json.dumps(payload).encode()

    def opener(url, data, headers):
        if calls is not None:
            calls.append({'url': url, 'body': json.loads(data.decode()), 'headers': headers})
        return body
    return opener


class TestSplitText:
    def test_merges_short_sentences(self):
        """短句合并成一段，减少请求次数，也更自然"""
        assert split_text('第一句。第二句！第三句？') == ['第一句。第二句！第三句？']

    def test_splits_when_over_limit(self):
        chunks = split_text('第一句。第二句！第三句？', limit=4)
        assert chunks == ['第一句。', '第二句！', '第三句？']

    def test_each_chunk_within_limit(self):
        text = '，'.join(['这是一段很长的中文内容' * 3] * 10) + '。'
        chunks = split_text(text, limit=60)
        assert chunks
        assert max(len(c) for c in chunks) <= 60

    def test_long_sentence_without_punctuation_is_hard_cut(self):
        chunks = split_text('字' * 300, limit=120)
        assert max(len(c) for c in chunks) <= 120
        assert ''.join(chunks) == '字' * 300

    def test_empty(self):
        assert split_text('   ') == []
        assert split_text(None) == []


class TestNormalizeWav:
    def test_fixes_wrong_length_fields(self):
        wav = bytearray(make_wav(0.2))
        wav[4:8] = struct.pack('<I', 1)          # 故意写错 RIFF 长度
        data_pos = wav.find(b'data')
        wav[data_pos + 4:data_pos + 8] = struct.pack('<I', 0)

        fixed = normalize_wav(bytes(wav))

        assert struct.unpack('<I', fixed[4:8])[0] == len(fixed) - 8
        assert struct.unpack('<I', fixed[data_pos + 4:data_pos + 8])[0] == len(fixed) - data_pos - 8

    def test_rejects_non_wav(self):
        with pytest.raises(TTSError):
            normalize_wav(b'not a wav file at all' * 4)


class TestSynthesize:
    def _client(self, tmp_path, audio, calls=None, **kwargs):
        return MiMoTTS('https://api.example.com/v1', 'sk-test', 'mimo-v2.5-tts',
                       '茉莉', str(tmp_path), opener=make_opener(audio, calls), **kwargs)

    def test_writes_wav_and_returns_path(self, tmp_path):
        client = self._client(tmp_path, make_wav())
        path = client.synthesize('你好')
        assert os.path.isfile(path)
        assert path.endswith('.wav')
        assert os.path.getsize(path) > 44

    def test_same_text_hits_cache(self, tmp_path):
        calls = []
        client = self._client(tmp_path, make_wav(), calls)
        p1 = client.synthesize('同一段文字')
        p2 = client.synthesize('同一段文字')
        assert p1 == p2
        assert len(calls) == 1

    def test_voice_change_busts_cache(self, tmp_path):
        calls = []
        client = self._client(tmp_path, make_wav(), calls)
        client.synthesize('同一段文字')
        client.voice = '白桦'
        client.synthesize('同一段文字')
        assert len(calls) == 2

    def test_request_shape(self, tmp_path):
        calls = []
        client = self._client(tmp_path, make_wav(), calls)
        client.synthesize('朗读这句')
        sent = calls[0]
        assert sent['url'] == 'https://api.example.com/v1/chat/completions'
        assert sent['headers']['Authorization'] == 'Bearer sk-test'
        assert sent['body']['model'] == 'mimo-v2.5-tts'
        assert sent['body']['audio'] == {'format': 'wav', 'voice': '茉莉'}
        assert sent['body']['messages'][1] == {'role': 'assistant', 'content': '朗读这句'}

    def test_missing_key_fails_fast(self, tmp_path):
        client = MiMoTTS('https://x/v1', '', 'm', '茉莉', str(tmp_path))
        with pytest.raises(TTSError) as exc:
            client.synthesize('你好')
        assert 'API Key' in str(exc.value)

    def test_unauthorized_message(self, tmp_path):
        def opener(url, data, headers):
            raise urllib.error.HTTPError(url, 401, 'unauthorized', {}, None)
        client = MiMoTTS('https://x/v1', 'bad', 'm', '茉莉', str(tmp_path), opener=opener)
        with pytest.raises(TTSError) as exc:
            client.synthesize('你好')
        assert 'API Key' in str(exc.value)

    def test_rate_limit_message(self, tmp_path):
        def opener(url, data, headers):
            raise urllib.error.HTTPError(url, 429, 'too many', {}, None)
        client = MiMoTTS('https://x/v1', 'k', 'm', '茉莉', str(tmp_path), opener=opener)
        with pytest.raises(TTSError) as exc:
            client.synthesize('你好')
        assert '频繁' in str(exc.value)

    def test_synthesize_many_splits(self, tmp_path):
        calls = []
        client = self._client(tmp_path, make_wav(), calls)
        text = '第一段内容。' * 30
        segments = client.synthesize_many(text)
        assert len(segments) > 1
        assert len(calls) == len(segments)
        assert all(os.path.isfile(p) for p, _ in segments)


class TestClearCache:
    def test_removes_wav_only(self, tmp_path):
        (tmp_path / 'a.wav').write_bytes(b'x')
        (tmp_path / 'b.txt').write_text('keep')
        assert clear_cache(str(tmp_path)) == 1
        assert (tmp_path / 'b.txt').exists()
