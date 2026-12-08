"""阅读辅助接口：划词查词、翻译与图片保存

设计要点：
- 查词完全离线，词典是 ECDICT（MIT）裁剪出的常用词子集，按需懒加载；
- 整句翻译默认不联网，只有用户点击「联网翻译」才请求公共接口，
  离线时仍可回退到逐词释义，避免把阅读功能绑死在网络上；
- 保存原图由后端统一处理 data:/http(s)/file: 来源，复用原生保存对话框。
"""
import base64
import binascii
import gzip
import ipaddress
import json
import os
import re
import socket
import threading
from bisect import bisect_left
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

from loguru import logger

from src.utils.file_utils import get_bundle_base_path

_DICT_REL_PATH = os.path.join('static', 'dict', 'ecdict_top.tsv.gz')
_MAX_LOOKUP_CHARS = 120
_MAX_TRANSLATE_CHARS = 1800
_MAX_IMAGE_BYTES = 40 * 1024 * 1024
_ONLINE_TIMEOUT = 8
_ONLINE_CHUNK = 450
_ONLINE_MAX_CHUNKS = 4

_IMAGE_MIME_EXT = {
    'image/jpeg': '.jpg',
    'image/jpg': '.jpg',
    'image/png': '.png',
    'image/gif': '.gif',
    'image/webp': '.webp',
    'image/bmp': '.bmp',
    'image/svg+xml': '.svg',
    'image/avif': '.avif',
}
_CJK_RE = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff]')
_WORD_RE = re.compile(r"^[A-Za-z][A-Za-z'\-]*(?:\s+[A-Za-z][A-Za-z'\-]*){0,3}$")
_SAFE_NAME_RE = re.compile(r'[^0-9A-Za-z._\- ]+')


class ReadingAssistMixin:
    """查词、翻译与原图保存"""

    # ── 离线词典 ──

    def _dict_path(self) -> str:
        base = get_bundle_base_path(__file__)
        candidates = [
            os.path.join(base, _DICT_REL_PATH),
            os.path.join(os.path.dirname(os.path.abspath(__file__)), _DICT_REL_PATH),
        ]
        for path in candidates:
            if os.path.isfile(path):
                return path
        return candidates[0]

    def _ensure_dict(self) -> Dict[str, Dict[str, str]]:
        if getattr(self, '_dict_entries', None) is not None:
            return self._dict_entries
        if not hasattr(self, '_dict_lock'):
            self._dict_lock = threading.Lock()
        with self._dict_lock:
            if getattr(self, '_dict_entries', None) is not None:
                return self._dict_entries
            entries: Dict[str, Dict[str, str]] = {}
            path = self._dict_path()
            try:
                with gzip.open(path, 'rt', encoding='utf-8') as f:
                    for line in f:
                        parts = line.rstrip('\n').split('\t')
                        if len(parts) < 3 or not parts[0]:
                            continue
                        word = parts[0]
                        entries[word.lower()] = {
                            'word': word,
                            'phonetic': parts[1],
                            'translation': parts[2],
                        }
            except FileNotFoundError:
                logger.warning(f"离线词典不存在: {path}")
            except Exception as e:
                logger.error(f"加载离线词典失败: {e}")
            self._dict_keys = sorted(entries)
            self._dict_entries = entries
        return entries

    def _dict_entry(self, word: str) -> Optional[Dict[str, str]]:
        entries = self._ensure_dict()
        key = (word or '').strip().lower()
        if not key:
            return None
        if key in entries:
            return entries[key]
        # 常见屈折变化回退（词典本身的 exchange 字段未收录在裁剪数据里）
        for suffix, repl in (('ies', 'y'), ('es', ''), ('s', ''), ('ing', ''),
                             ('ing', 'e'), ('ed', ''), ('ed', 'e'), ('er', ''),
                             ('est', ''), ('ly', '')):
            if len(key) > len(suffix) + 2 and key.endswith(suffix):
                base = key[:-len(suffix)] + repl
                if base in entries:
                    return entries[base]
                if suffix == 'ing' and key[:-3] + 'e' in entries:
                    return entries[key[:-3] + 'e']
        return None

    def _dict_suggestions(self, word: str, limit: int = 8) -> List[str]:
        self._ensure_dict()
        keys = getattr(self, '_dict_keys', [])
        if not keys or not word:
            return []
        word = word.lower()
        idx = bisect_left(keys, word)
        result = []
        for key in keys[idx:idx + limit]:
            if not key.startswith(word):
                break
            result.append(key)
        return result

    def lookup_word(self, text: str) -> Dict[str, Any]:
        """划词查词：英文查词条，中文按释义反查。"""
        raw = re.sub(r'\s+', ' ', str(text or '')).strip().strip('.,;:!?"\'“”‘’()[]{}<>')
        if not raw:
            return {'success': False, 'error': '没有选中文字'}
        if len(raw) > _MAX_LOOKUP_CHARS:
            raw = raw[:_MAX_LOOKUP_CHARS]

        if _CJK_RE.search(raw):
            return self._lookup_chinese(raw)
        if not _WORD_RE.match(raw):
            # 选中了带标点的整句，取第一个英文单词
            match = re.search(r"[A-Za-z][A-Za-z'\-]*", raw)
            if not match:
                return {'success': False, 'error': '没有可查询的英文单词'}
            raw = match.group(0)

        entry = self._dict_entry(raw)
        if entry:
            return {'success': True, 'found': True, 'source': 'offline', **entry,
                    'suggestions': self._dict_suggestions(raw)}
        return {'success': True, 'found': False, 'word': raw, 'source': 'offline',
                'suggestions': self._dict_suggestions(raw)}

    def _lookup_chinese(self, text: str) -> Dict[str, Any]:
        entries = self._ensure_dict()
        term = text.strip()
        hits = []
        for key in getattr(self, '_dict_keys', []):
            item = entries.get(key)
            if item and term in item['translation']:
                hits.append(item)
                if len(hits) >= 8:
                    break
        if hits:
            return {'success': True, 'found': True, 'source': 'offline',
                    'word': term, 'phonetic': '', 'translation': '',
                    'entries': hits, 'suggestions': []}
        return {'success': True, 'found': False, 'word': term, 'source': 'offline',
                'suggestions': []}

    # ── 翻译 ──

    def translate_text(self, text: str, online: bool = False) -> Dict[str, Any]:
        """整句/整段翻译。

        默认只用离线词典做逐词释义；online=True 时才访问公共翻译接口。
        """
        raw = re.sub(r'\s+', ' ', str(text or '')).strip()
        if not raw:
            return {'success': False, 'error': '没有选中文字'}
        if len(raw) > _MAX_TRANSLATE_CHARS:
            raw = raw[:_MAX_TRANSLATE_CHARS]

        single_word = ' ' not in raw
        if single_word or _WORD_RE.match(raw):
            entry = self._dict_entry(raw) if single_word else self._ensure_dict().get(raw.lower())
            if entry:
                return {'success': True, 'mode': 'dictionary', 'source': 'offline',
                        'word': entry['word'], 'phonetic': entry['phonetic'],
                        'translation': entry['translation']}

        glosses = self._gloss_words(raw)
        if not online:
            return {'success': True, 'mode': 'offline', 'source': 'offline',
                    'translation': '', 'glosses': glosses}

        try:
            translated = self._online_translate(raw)
            return {'success': True, 'mode': 'online', 'source': 'online',
                    'provider': 'MyMemory', 'translation': translated, 'glosses': glosses}
        except Exception as e:
            logger.warning(f"在线翻译失败: {e}")
            return {'success': True, 'mode': 'offline', 'source': 'offline',
                    'translation': '', 'glosses': glosses,
                    'online_error': '联网翻译失败，已回退到离线释义'}

    def _gloss_words(self, text: str, limit: int = 12) -> List[Dict[str, str]]:
        """离线逐词释义（去重，保留文中出现顺序）。"""
        entries = self._ensure_dict()
        seen = set()
        result = []
        for token in re.findall(r"[A-Za-z][A-Za-z'\-]{1,}", text):
            key = token.lower()
            if key in seen:
                continue
            seen.add(key)
            entry = entries.get(key)
            if not entry:
                continue
            result.append({'word': entry['word'], 'phonetic': entry['phonetic'],
                           'translation': entry['translation']})
            if len(result) >= limit:
                break
        return result

    def _online_translate(self, text: str) -> str:
        pair = 'zh-CN|en' if _CJK_RE.search(text) else 'en|zh-CN'
        pieces = self._split_chunks(text, _ONLINE_CHUNK)[:_ONLINE_MAX_CHUNKS]
        translated = []
        for piece in pieces:
            translated.append(self._mymemory(piece, pair))
        return ' '.join(t for t in translated if t)

    @staticmethod
    def _split_chunks(text: str, size: int) -> List[str]:
        chunks = []
        rest = text
        while rest:
            if len(rest) <= size:
                chunks.append(rest)
                break
            cut = max(rest.rfind('。', 0, size), rest.rfind('！', 0, size),
                      rest.rfind('？', 0, size), rest.rfind('. ', 0, size),
                      rest.rfind('; ', 0, size), rest.rfind(' ', 0, size))
            if cut < size // 2:
                cut = size
            chunks.append(rest[:cut + 1].strip())
            rest = rest[cut + 1:].strip()
        return [c for c in chunks if c]

    @staticmethod
    def _mymemory(text: str, pair: str) -> str:
        from urllib.parse import quote
        url = ('https://api.mymemory.translated.net/get?q=' + quote(text, safe='')
               + '&langpair=' + quote(pair, safe=''))
        req = Request(url, headers={'User-Agent': 'CardRead2/1.0 (offline-first reader)'})
        with urlopen(req, timeout=_ONLINE_TIMEOUT) as resp:
            data = json.loads(resp.read().decode('utf-8', 'replace'))
        status = data.get('responseStatus')
        if status not in (200, '200'):
            raise RuntimeError(f'接口返回 {status}')
        translated = (data.get('responseData') or {}).get('translatedText') or ''
        return _unescape_html(translated).strip()

    # ── 保存原图 ──

    def save_original_image(self, src: str, suggested_name: str = '') -> Dict[str, Any]:
        try:
            data, ext = self._read_image_source(src)
        except Exception as e:
            logger.warning(f"读取原图失败: {e}")
            return {'success': False, 'error': str(e) or '读取图片失败'}

        filename = _sanitize_filename(suggested_name or _name_from_src(src), ext)
        try:
            import webview
            window = self._image_dialog_window()
            if window is None:
                return {'success': False, 'error': '窗口不可用'}
            result = window.create_file_dialog(
                webview.FileDialog.SAVE,
                save_filename=filename,
                file_types=('图片 (*.png;*.jpg;*.jpeg;*.gif;*.webp;*.bmp;*.svg)',),
            )
            if not result:
                return {'success': True, 'cancelled': True}
            save_path = result if isinstance(result, str) else result[0]
            if not os.path.splitext(save_path)[1]:
                save_path += ext
            with open(save_path, 'wb') as f:
                f.write(data)
            return {'success': True, 'path': save_path}
        except Exception as e:
            logger.error(f"保存图片失败: {e}")
            return {'success': False, 'error': '保存失败'}

    def _image_dialog_window(self):
        windows = getattr(self, '_reader_windows', {}) or {}
        book = getattr(self, '_current_book', None)
        return windows.get(book) or getattr(self, '_window', None)

    def _local_image_roots(self) -> List[str]:
        """允许读取本地图片的根目录：书籍、缓存与图片资源目录"""
        dirs = getattr(self, '_dirs', {}) or {}
        roots = []
        for key in ('books', 'cache', 'imgs'):
            value = dirs.get(key)
            if value:
                roots.append(os.path.realpath(value))
        return roots

    def _read_local_image(self, path: str) -> Tuple[bytes, str]:
        target = os.path.realpath(path)
        if not any(target == root or target.startswith(root + os.sep)
                   for root in self._local_image_roots()):
            raise ValueError('只允许读取书籍或缓存目录内的图片')
        if not os.path.isfile(target):
            raise ValueError('图片文件不存在')
        if os.path.getsize(target) > _MAX_IMAGE_BYTES:
            raise ValueError('图片超过 40MB，已取消保存')
        with open(target, 'rb') as f:
            data = f.read(_MAX_IMAGE_BYTES + 1)
        if len(data) > _MAX_IMAGE_BYTES:
            raise ValueError('图片超过 40MB，已取消保存')
        return data, _ext_from_name(target)

    def _read_image_source(self, src: str) -> Tuple[bytes, str]:
        src = str(src or '').strip()
        if not src:
            raise ValueError('图片地址为空')
        if src.startswith('data:'):
            return _decode_data_url(src)
        if src.startswith(('http://', 'https://')):
            return _download_image(src)
        if src.startswith('file:'):
            parsed = urlparse(src)
            if parsed.netloc not in ('', 'localhost'):
                raise ValueError('不支持读取远程文件地址')
            path = unquote(parsed.path)
            if re.match(r'^/[A-Za-z]:', path):
                path = path[1:]
            return self._read_local_image(path)
        if os.path.isabs(src):
            return self._read_local_image(src)
        raise ValueError('不支持的图片地址')


def _decode_data_url(src: str) -> Tuple[bytes, str]:
    match = re.match(r'^data:([^;,]+)((?:;[^,]*)?),(.*)$', src, re.S)
    if not match:
        raise ValueError('图片数据格式不正确')
    mime = (match.group(1) or 'image/png').lower()
    if not mime.startswith('image/'):
        raise ValueError('只支持图片数据')
    meta = (match.group(2) or '').lower()
    payload = match.group(3)
    if 'base64' in meta:
        # 先按 base64 膨胀率预估，避免超大字符串一次性解码进内存
        if len(payload) > _MAX_IMAGE_BYTES * 4 // 3 + 8:
            raise ValueError('图片超过 40MB，已取消保存')
        try:
            data = base64.b64decode(payload, validate=False)
        except (binascii.Error, ValueError):
            raise ValueError('图片数据解码失败')
    else:
        try:
            data = unquote(payload).encode('utf-8')
        except ValueError:
            raise ValueError('图片数据解码失败')
    if len(data) > _MAX_IMAGE_BYTES:
        raise ValueError('图片超过 40MB，已取消保存')
    return data, _IMAGE_MIME_EXT.get(mime, '.png')


def _ensure_public_url(url: str) -> None:
    """拒绝内网/回环/保留地址，避免保存图片被用来探测本地或内网"""
    parsed = urlparse(str(url or ''))
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise ValueError('只支持 http(s) 图片地址')
    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    try:
        infos = socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
    except OSError:
        raise ValueError('无法解析图片地址')
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            raise ValueError('图片地址不合法')
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            raise ValueError('不允许访问内网或本机地址')


class _PublicRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _ensure_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download_image(url: str) -> Tuple[bytes, str]:
    _ensure_public_url(url)
    req = Request(url, headers={'User-Agent': 'CardRead2/1.0 (offline-first reader)'})
    opener = build_opener(_PublicRedirectHandler())
    with opener.open(req, timeout=_ONLINE_TIMEOUT) as resp:
        _ensure_public_url(resp.geturl())
        ctype = (resp.headers.get('Content-Type') or '').split(';')[0].strip().lower()
        if ctype and not ctype.startswith('image/'):
            raise ValueError('远程地址返回的不是图片')
        data = resp.read(_MAX_IMAGE_BYTES + 1)
    if len(data) > _MAX_IMAGE_BYTES:
        raise ValueError('图片超过 40MB，已取消保存')
    ext = _IMAGE_MIME_EXT.get(ctype) or _ext_from_name(urlparse(url).path)
    return data, ext


def _ext_from_name(name: str) -> str:
    ext = os.path.splitext(urlparse(str(name)).path)[1].lower()
    if ext in ('.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.svg', '.avif'):
        return ext
    return '.png'


def _name_from_src(src: str) -> str:
    if src.startswith(('http://', 'https://', 'file:')):
        return os.path.basename(unquote(urlparse(src).path)) or 'image'
    return 'image'


def _sanitize_filename(name: str, ext: str) -> str:
    base = _SAFE_NAME_RE.sub('_', str(name or '').strip()).strip('._ ')
    base = base[:60] or 'image'
    if not base.lower().endswith(ext):
        base += ext
    return base


def _unescape_html(text: str) -> str:
    from html import unescape
    return unescape(text)
