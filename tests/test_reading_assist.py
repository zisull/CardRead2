"""保存原图的来源与体积限制测试"""
import os

import pytest

from src.web import api_reading_assist as assist
from src.web.api_reading_assist import ReadingAssistMixin


class _Api(ReadingAssistMixin):
    def __init__(self, root):
        self._dirs = {
            'books': str(root / 'book'),
            'cache': str(root / 'cache'),
            'imgs': str(root / 'imgs'),
        }
        for path in self._dirs.values():
            os.makedirs(path, exist_ok=True)


def _write(path, data=b'img'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)
    return path


def test_data_url_is_allowed(tmp_path):
    api = _Api(tmp_path)
    data, ext = api._read_image_source('data:image/png;base64,aW1n')
    assert data == b'img'
    assert ext == '.png'


def test_data_url_over_limit_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(assist, '_MAX_IMAGE_BYTES', 8)
    api = _Api(tmp_path)
    with pytest.raises(ValueError, match='超过'):
        api._read_image_source('data:image/png;base64,' + 'A' * 100)


def test_non_image_data_url_is_rejected(tmp_path):
    api = _Api(tmp_path)
    with pytest.raises(ValueError):
        api._read_image_source('data:text/html;base64,aGVsbG8=')


def test_local_file_inside_books_is_allowed(tmp_path):
    api = _Api(tmp_path)
    path = _write(os.path.join(api._dirs['books'], 'img.png'), b'book-img')
    data, ext = api._read_image_source(path)
    assert data == b'book-img'
    assert ext == '.png'


def test_local_file_outside_roots_is_rejected(tmp_path):
    api = _Api(tmp_path)
    outside = _write(str(tmp_path / 'secret.png'), b'secret')
    with pytest.raises(ValueError, match='书籍或缓存'):
        api._read_image_source(outside)


def test_file_url_with_remote_host_is_rejected(tmp_path):
    api = _Api(tmp_path)
    with pytest.raises(ValueError, match='远程文件'):
        api._read_image_source('file://example.com/secret.png')


def test_http_private_address_is_rejected(tmp_path):
    api = _Api(tmp_path)
    for url in ('http://127.0.0.1/a.png', 'http://192.168.1.1/a.png'):
        with pytest.raises(ValueError, match='内网'):
            api._read_image_source(url)


def test_public_http_address_is_allowed(tmp_path, monkeypatch):
    monkeypatch.setattr(
        assist.socket, 'getaddrinfo',
        lambda *args, **kwargs: [(2, 1, 6, '', ('93.184.216.34', 80))])
    api = _Api(tmp_path)
    # 只验证地址检查，不真正发请求
    assist._ensure_public_url('https://example.com/a.png')
