"""WebDAV 客户端与同步冲突处理测试（不访问真实网络）"""
import json
import os

import pytest

from src.core.data_store import DataStore
from src.core.webdav_client import WebDAVClient, WebDAVError
from src.web.api_sync import SyncMixin


class _FakeWebDAV:
    """内存版 WebDAV，实现同步接口用到的方法"""

    def __init__(self):
        self.files = {}
        self.uploads = 0
        self.directories = []
        self.last_upload_args = {}

    def head(self, remote_path):
        item = self.files.get(remote_path)
        if not item:
            return {'exists': False, 'version': '', 'etag': '',
                    'last_modified': '', 'size': 0}
        return {'exists': True, 'version': item['version'],
                'etag': item['version'], 'last_modified': item['last_modified'],
                'size': len(item['data'])}

    def ensure_directory(self, remote_path):
        self.directories.append(remote_path)

    def upload(self, remote_path, data, **kwargs):
        self.uploads += 1
        self.last_upload_args = kwargs
        version = f'"v{self.uploads}"'
        self.files[remote_path] = {
            'data': data,
            'version': version,
            'last_modified': 'Mon, 01 Jan 2025 00:00:00 GMT',
        }
        return self.head(remote_path)

    def download(self, remote_path):
        item = self.files.get(remote_path)
        if not item:
            raise WebDAVError('云端没有备份文件', 404)
        return item['data']


class _FakeApi(SyncMixin):
    """只装配 SyncMixin 需要的最小宿主对象（不加载 pywebview）"""

    def __init__(self, root, books_dir):
        self._data_store = DataStore(os.path.join(root, 'config.toml'))
        self._data_store.load()
        self._dirs = {'books': books_dir}
        self._covers_path = os.path.join(root, 'covers')
        self._cover_cache = {}
        self._custom_cover_cache = {}
        self._preview_cache = {}
        self.invalidated = 0
        self.saved = 0

    def _covers_dir(self):
        os.makedirs(self._covers_path, exist_ok=True)
        return self._covers_path

    def _save_immediate(self):
        self.saved += 1

    def _invalidate_books_cache(self):
        self.invalidated += 1

    def close(self):
        self._data_store.close()


def _make_api(tmp_path):
    books_dir = tmp_path / 'book'
    books_dir.mkdir()
    return _FakeApi(str(tmp_path), str(books_dir))


def _add_book(api, name):
    path = os.path.join(api._dirs['books'], name + '.txt')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('正文')
    api._data_store.add_book({'name': name, 'file_path': path})


def test_client_ensure_directory_upload_download(monkeypatch):
    client = WebDAVClient('https://example.com/dav/')
    state = {}
    calls = []

    def fake_request(method, remote_path='', data=None, headers=None):
        calls.append((method, remote_path))
        if method == 'MKCOL':
            return 201, {}, b''
        if method == 'HEAD':
            item = state.get(remote_path)
            if not item:
                return 404, {}, b''
            return 200, {'ETag': item['etag'],
                         'Content-Length': str(len(item['data']))}, b''
        if method == 'PUT':
            state[remote_path] = {'data': data, 'etag': '"put-etag"'}
            return 201, {'ETag': '"put-etag"'}, b''
        if method == 'GET':
            return 200, {}, state[remote_path]['data']
        raise AssertionError(f'unexpected method {method}')

    monkeypatch.setattr(client, 'request', fake_request)
    client.ensure_directory('a/b/file.cdlb')
    assert [path for method, path in calls if method == 'MKCOL'] == ['a', 'a/b']

    assert client.head('a/b/file.cdlb')['exists'] is False
    info = client.upload('a/b/file.cdlb', b'payload')
    assert info['exists'] is True
    assert info['version'] == '"put-etag"'
    assert client.download('a/b/file.cdlb') == b'payload'


def test_client_version_falls_back_to_modified_and_size(monkeypatch):
    client = WebDAVClient('https://example.com/dav')

    def fake_request(method, remote_path='', data=None, headers=None):
        return 200, {'Last-Modified': 'Mon, 01 Jan 2025 00:00:00 GMT',
                     'Content-Length': '12'}, b''

    monkeypatch.setattr(client, 'request', fake_request)
    info = client.head('backup.cdlb')
    assert info['exists'] is True
    assert info['version'] == 'Mon, 01 Jan 2025 00:00:00 GMT|12'


def test_client_upload_sends_conditional_headers(monkeypatch):
    client = WebDAVClient('https://example.com/dav')
    seen = {}

    def fake_request(method, remote_path='', data=None, headers=None):
        seen[method] = dict(headers or {})
        if method == 'PUT':
            return 201, {'ETag': '"new"'}, b''
        if method == 'HEAD':
            return 200, {'ETag': '"new"', 'Content-Length': '3'}, b''
        raise AssertionError(f'unexpected method {method}')

    monkeypatch.setattr(client, 'request', fake_request)
    client.upload('a.cdlb', b'abc', if_match='"old"')
    assert seen['PUT']['If-Match'] == '"old"'

    client.upload('b.cdlb', b'abc', if_none_match=True)
    assert seen['PUT']['If-None-Match'] == '*'


def test_client_upload_412_is_reported(monkeypatch):
    client = WebDAVClient('https://example.com/dav')
    monkeypatch.setattr(client, 'request', lambda *args, **kwargs: (412, {}, b''))
    with pytest.raises(WebDAVError) as info:
        client.upload('a.cdlb', b'abc', if_match='"old"')
    assert info.value.status == 412


def test_upload_uses_conditional_request(tmp_path):
    api = _make_api(tmp_path)
    fake = _FakeWebDAV()
    try:
        api.set_webdav_config('https://dav.example.com/dav', 'alice',
                              'p@ssw0rd', 'cardread/backup.cdlb')
        api._webdav_client = lambda: fake
        _add_book(api, 'alpha')

        first = api.webdav_upload()
        assert first['success'] is True
        # 远端不存在时必须用 If-None-Match: *，避免覆盖并发创建的备份
        assert fake.last_upload_args.get('if_none_match') is True

        second = api.webdav_upload(force=True)
        assert second['success'] is True
        # 已有备份时用 HEAD 看到的 ETag 做 If-Match
        assert fake.last_upload_args.get('if_match') == '"v1"'
    finally:
        api.close()


def test_client_rejects_non_http_url():
    with pytest.raises(WebDAVError):
        WebDAVClient('ftp://example.com/dav')


def test_client_test_connection_reports_auth_error(monkeypatch):
    client = WebDAVClient('https://example.com/dav')

    monkeypatch.setattr(client, 'request',
                        lambda *args, **kwargs: (401, {}, b''))
    with pytest.raises(WebDAVError):
        client.test_connection()

    monkeypatch.setattr(client, 'request',
                        lambda *args, **kwargs: (207, {'Server': 'nginx'}, b''))
    assert client.test_connection()['server'] == 'nginx'


def test_config_never_returns_password(tmp_path):
    api = _make_api(tmp_path)
    try:
        saved = api.set_webdav_config('https://dav.example.com/dav', 'alice',
                                      'p@ssw0rd', 'cardread/backup.cdlb')
        assert saved['success'] is True
        assert saved['has_password'] is True
        assert 'p@ssw0rd' not in json.dumps(saved)
        cfg = api.get_webdav_config()
        assert 'p@ssw0rd' not in json.dumps(cfg)
        # 密码仍按项目现有方式保存在本机配置设置里
        assert api._data_store.get_setting('webdav_password') == 'p@ssw0rd'
    finally:
        api.close()


def test_upload_conflict_then_force(tmp_path):
    api = _make_api(tmp_path)
    fake = _FakeWebDAV()
    try:
        api.set_webdav_config('https://dav.example.com/dav', 'alice',
                              'p@ssw0rd', 'cardread/backup.cdlb')
        api._webdav_client = lambda: fake
        _add_book(api, 'alpha')

        first = api.webdav_upload()
        assert first['success'] is True
        remote_path = first['remote']['path']
        assert remote_path in fake.files
        # 备份包不能带凭据
        assert b'p@ssw0rd' not in fake.files[remote_path]['data']

        fake.files[remote_path]['version'] = '"remote-changed"'
        conflict = api.webdav_upload()
        assert conflict['success'] is False
        assert conflict['conflict'] is True
        assert conflict['reason'] == 'remote_changed'
        assert '覆盖' in conflict['message']

        forced = api.webdav_upload(force=True)
        assert forced['success'] is True
        assert api._data_store.get_setting('webdav_last_etag') == '"v2"'
    finally:
        api.close()


def test_download_without_local_changes_needs_no_confirmation(tmp_path):
    api = _make_api(tmp_path)
    fake = _FakeWebDAV()
    try:
        api.set_webdav_config('https://dav.example.com/dav', 'alice',
                              'p@ssw0rd', 'cardread/backup.cdlb')
        api._webdav_client = lambda: fake
        _add_book(api, 'alpha')
        assert api.webdav_upload()['success'] is True

        # 上传后本机没有改动：下载应直接成功，不应误报冲突
        result = api.webdav_download()
        assert result['success'] is True
        assert not result.get('conflict')
        assert api._data_store.has_book('alpha')
    finally:
        api.close()


def test_download_conflict_then_merge_keeps_local_books(tmp_path):
    api = _make_api(tmp_path)
    fake = _FakeWebDAV()
    try:
        api.set_webdav_config('https://dav.example.com/dav', 'alice',
                              'p@ssw0rd', 'cardread/backup.cdlb')
        api._webdav_client = lambda: fake
        _add_book(api, 'alpha')
        assert api.webdav_upload()['success'] is True

        # 上传后本机又加了一本书：本地指纹变化，下载必须先确认
        _add_book(api, 'local-only')
        conflict = api.webdav_download()
        assert conflict['success'] is False
        assert conflict['conflict'] is True
        assert conflict['reason'] == 'local_changed'

        merged = api.webdav_download(force=True)
        assert merged['success'] is True
        assert merged['stats']['mode'] == 'merge'
        assert api._data_store.has_book('local-only')
        assert api._data_store.has_book('alpha')
        assert api.invalidated >= 1
    finally:
        api.close()


def test_first_download_with_local_data_requires_confirmation(tmp_path):
    source_root = tmp_path / 'source'
    source_root.mkdir()
    source = _make_api(source_root)
    try:
        _add_book(source, 'cloud-book')
        package, _fingerprint, _stats = source._library_backup().build_package_bytes()
    finally:
        source.close()

    target_root = tmp_path / 'target'
    target_root.mkdir()
    api = _make_api(target_root)
    fake = _FakeWebDAV()
    try:
        api.set_webdav_config('https://dav.example.com/dav', 'alice',
                              'p@ssw0rd', 'cardread/backup.cdlb')
        api._webdav_client = lambda: fake
        _add_book(api, 'local-book')
        fake.files['cardread/backup.cdlb'] = {
            'data': package,
            'version': '"cloud-v1"',
            'last_modified': 'Mon, 01 Jan 2025 00:00:00 GMT',
        }

        conflict = api.webdav_download()
        assert conflict['success'] is False
        assert conflict['reason'] == 'first_sync_merge'
        assert '合并' in conflict['message']

        merged = api.webdav_download(force=True)
        assert merged['success'] is True
        assert api._data_store.has_book('local-book')
        assert api._data_store.has_book('cloud-book')
    finally:
        api.close()


def test_download_without_remote_backup_reports_error(tmp_path):
    api = _make_api(tmp_path)
    fake = _FakeWebDAV()
    try:
        api.set_webdav_config('https://dav.example.com/dav', 'alice',
                              'p@ssw0rd', 'cardread/backup.cdlb')
        api._webdav_client = lambda: fake
        result = api.webdav_download()
        assert result['success'] is False
        assert '还没有书库备份' in result['error']
    finally:
        api.close()
