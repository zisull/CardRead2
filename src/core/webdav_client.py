"""极简 WebDAV 客户端

只依赖标准库（urllib），覆盖书库同步需要的四件事：
测试连接、读取远端文件信息、PUT 上传、GET 下载。

不引入第三方 WebDAV 库，避免额外依赖与许可证问题；Basic Auth 口令只在
内存中拼进请求头，不写日志、不进入备份包。
"""
import base64
import re
import socket
from typing import Dict, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, build_opener

_MAX_RESPONSE_BYTES = 512 * 1024 * 1024
_PROP_BODY = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<d:propfind xmlns:d="DAV:"><d:prop>'
    '<d:resourcetype/><d:getetag/><d:getlastmodified/><d:getcontentlength/>'
    '</d:prop></d:propfind>'
).encode('utf-8')
_TAG_RE = {
    'etag': re.compile(r'<[^>]*getetag[^>]*>(.*?)</[^>]*getetag>', re.S | re.I),
    'modified': re.compile(r'<[^>]*getlastmodified[^>]*>(.*?)</[^>]*getlastmodified>', re.S | re.I),
    'length': re.compile(r'<[^>]*getcontentlength[^>]*>(.*?)</[^>]*getcontentlength>', re.S | re.I),
}


class WebDAVError(Exception):
    """WebDAV 操作失败（网络、认证或服务端返回非预期状态）"""

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


def _version_key(headers: Dict[str, str]) -> str:
    """用 ETag 或 Last-Modified + 大小作为远端版本标识"""
    etag = (headers.get('ETag') or headers.get('Etag') or '').strip()
    if etag:
        return etag
    modified = (headers.get('Last-Modified') or headers.get('last-modified') or '').strip()
    length = (headers.get('Content-Length') or headers.get('content-length') or '').strip()
    if modified or length:
        return f'{modified}|{length}'
    return ''


def _header(headers: Dict[str, str], name: str) -> str:
    for key, value in headers.items():
        if key.lower() == name.lower():
            return str(value or '')
    return ''


class WebDAVClient:
    """面向单个服务器的基础 WebDAV 客户端"""

    def __init__(self, base_url: str, username: str = '', password: str = '',
                 timeout: int = 20):
        raw = (base_url or '').strip()
        parsed = urlparse(raw)
        if parsed.scheme not in ('http', 'https') or not parsed.netloc:
            raise WebDAVError('服务器地址必须以 http:// 或 https:// 开头')
        self.base_url = raw.rstrip('/')
        self.username = username or ''
        self.password = password or ''
        self.timeout = max(5, int(timeout or 20))

    # ── 基础请求 ──

    def _url(self, remote_path: str = '') -> str:
        segments = [seg for seg in str(remote_path or '').strip('/').split('/') if seg]
        encoded = '/'.join(quote(seg, safe='') for seg in segments)
        return self.base_url + ('/' + encoded if encoded else '')

    def _auth_headers(self) -> Dict[str, str]:
        if not self.username and not self.password:
            return {}
        token = base64.b64encode(
            f'{self.username}:{self.password}'.encode('utf-8')).decode('ascii')
        return {'Authorization': 'Basic ' + token}

    def request(self, method: str, remote_path: str = '', data: Optional[bytes] = None,
                headers: Optional[Dict[str, str]] = None) -> Tuple[int, Dict[str, str], bytes]:
        """执行请求；网络错误抛 WebDAVError，HTTP 错误以状态码返回"""
        request_headers = {'User-Agent': 'CardRead2/1.0 (library sync)'}
        request_headers.update(self._auth_headers())
        if headers:
            request_headers.update(headers)
        request = Request(self._url(remote_path), data=data,
                          headers=request_headers, method=method.upper())
        try:
            with build_opener().open(request, timeout=self.timeout) as response:
                body = response.read(_MAX_RESPONSE_BYTES)
                return int(response.status), dict(response.headers), body
        except HTTPError as e:
            try:
                body = e.read(64 * 1024)
            except Exception:
                body = b''
            return int(e.code), dict(e.headers or {}), body
        except (socket.timeout, TimeoutError) as e:
            raise WebDAVError('连接 WebDAV 服务器超时') from e
        except URLError as e:
            reason = getattr(e, 'reason', e)
            raise WebDAVError(f'无法连接 WebDAV 服务器: {reason}') from e
        except OSError as e:
            raise WebDAVError(f'网络请求失败: {e}') from e

    # ── 连接测试 ──

    def test_connection(self) -> Dict[str, str]:
        """验证地址与账号；优先 PROPFIND，服务器不支持时退回 HEAD"""
        status, headers, _body = self.request(
            'PROPFIND', '', data=_PROP_BODY,
            headers={'Depth': '0', 'Content-Type': 'application/xml; charset=utf-8'})
        if status in (200, 207):
            return {'server': _header(headers, 'Server'), 'status': str(status)}
        if status in (401, 403):
            raise WebDAVError('认证失败，请检查用户名和密码', status)
        if status in (405, 501):
            head_status, head_headers, _ = self.request('HEAD', '')
            if 200 <= head_status < 400:
                return {'server': _header(head_headers, 'Server'), 'status': str(head_status)}
            if head_status in (401, 403):
                raise WebDAVError('认证失败，请检查用户名和密码', head_status)
            raise WebDAVError(f'服务器返回 HTTP {head_status}', head_status)
        if status == 404:
            raise WebDAVError('服务器地址不存在（404），请检查路径', status)
        raise WebDAVError(f'连接测试失败（HTTP {status}）', status)

    # ── 远端文件信息 ──

    def head(self, remote_path: str) -> Dict[str, object]:
        """返回 {exists, version, etag, last_modified, size}；404 视为不存在"""
        status, headers, _ = self.request('HEAD', remote_path)
        if status == 404:
            return {'exists': False, 'version': '', 'etag': '',
                    'last_modified': '', 'size': 0}
        if status in (405, 501):
            return self._propfind_entry(remote_path)
        if status in (401, 403):
            raise WebDAVError('认证失败，请检查用户名和密码', status)
        if status >= 400:
            raise WebDAVError(f'读取云端备份信息失败（HTTP {status}）', status)
        try:
            size = int(_header(headers, 'Content-Length') or 0)
        except ValueError:
            size = 0
        return {
            'exists': True,
            'version': _version_key(headers),
            'etag': _header(headers, 'ETag').strip(),
            'last_modified': _header(headers, 'Last-Modified').strip(),
            'size': size,
        }

    def _propfind_entry(self, remote_path: str) -> Dict[str, object]:
        status, headers, body = self.request(
            'PROPFIND', remote_path, data=_PROP_BODY,
            headers={'Depth': '0', 'Content-Type': 'application/xml; charset=utf-8'})
        if status == 404:
            return {'exists': False, 'version': '', 'etag': '',
                    'last_modified': '', 'size': 0}
        if status in (401, 403):
            raise WebDAVError('认证失败，请检查用户名和密码', status)
        if status not in (200, 207):
            raise WebDAVError(f'读取云端备份信息失败（HTTP {status}）', status)
        text = body.decode('utf-8', 'replace')
        # 保留 ETag 两侧的引号：If-Match 必须使用带引号的 entity-tag，
        # 剥掉引号会被服务端判为不匹配（412）
        etag = (self._match(text, 'etag') or '').strip()
        modified = (self._match(text, 'modified') or '').strip()
        length = self._match(text, 'length') or '0'
        try:
            size = int(length)
        except ValueError:
            size = 0
        version = etag or f'{modified}|{size}'
        return {'exists': True, 'version': version, 'etag': etag,
                'last_modified': modified, 'size': size}

    @staticmethod
    def _match(text: str, key: str) -> str:
        match = _TAG_RE[key].search(text)
        return match.group(1) if match else ''

    # ── 目录与传输 ──

    def ensure_directory(self, remote_path: str) -> None:
        """逐级 MKCOL；已存在的目录（405）忽略"""
        parts = [part for part in str(remote_path or '').strip('/').split('/') if part]
        current = ''
        for part in parts[:-1]:
            current = f'{current}/{part}' if current else part
            status, _headers, _body = self.request('MKCOL', current)
            if status in (200, 201, 204, 301, 405):
                continue
            if status in (401, 403):
                raise WebDAVError('没有创建云端目录的权限', status)
            raise WebDAVError(f'创建云端目录失败（HTTP {status}）', status)

    def upload(self, remote_path: str, data: bytes, if_match: str = '',
               if_none_match: bool = False, if_unmodified_since: str = '') -> Dict[str, object]:
        """条件 PUT：防止 HEAD 与 PUT 之间被其它设备静默覆盖"""
        headers = {'Content-Type': 'application/octet-stream'}
        if if_match:
            headers['If-Match'] = if_match
        elif if_none_match:
            headers['If-None-Match'] = '*'
        if if_unmodified_since and not if_match:
            headers['If-Unmodified-Since'] = if_unmodified_since
        status, response_headers, _body = self.request(
            'PUT', remote_path, data=data, headers=headers)
        if status == 412:
            raise WebDAVError('云端备份已被其它设备更新，上传已取消', status)
        if status in (401, 403):
            raise WebDAVError('认证失败或没有写入权限', status)
        if status not in (200, 201, 204):
            raise WebDAVError(f'上传失败（HTTP {status}）', status)
        info = self.head(remote_path)
        if not info.get('version'):
            info['version'] = _version_key(response_headers)
        if not info.get('size'):
            info['size'] = len(data)
        return info

    def download(self, remote_path: str) -> bytes:
        status, headers, body = self.request('GET', remote_path)
        if status == 404:
            raise WebDAVError('云端没有备份文件', status)
        if status in (401, 403):
            raise WebDAVError('认证失败或没有读取权限', status)
        if status >= 400:
            raise WebDAVError(f'下载失败（HTTP {status}）', status)
        try:
            declared = int(_header(headers, 'Content-Length') or 0)
        except ValueError:
            declared = 0
        if declared > _MAX_RESPONSE_BYTES:
            raise WebDAVError('云端备份文件过大', status)
        if len(body) >= _MAX_RESPONSE_BYTES:
            raise WebDAVError('云端备份文件过大或下载不完整', status)
        return body
