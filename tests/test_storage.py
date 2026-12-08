"""存储管理测试：占用分类、智能勾选、清理动作与进度"""
import os
import time

import pytest

from src.core.base_chapter_parser import prune_page_cache
from src.utils.file_utils import page_cache_key
from src.web.api_storage import StorageMixin


class _Api(StorageMixin):
    def __init__(self, base):
        self._appdata_dir = base
        self._dirs = {
            'base': base,
            'cache': os.path.join(base, 'cache'),
            'books': os.path.join(base, 'book'),
            'style': os.path.join(base, 'style'),
        }


@pytest.fixture
def env(tmp_path, monkeypatch):
    base = str(tmp_path)
    for sub in ('cache', 'book', 'style'):
        os.makedirs(os.path.join(base, sub), exist_ok=True)
    tts_dir = str(tmp_path / 'tts_session')
    os.makedirs(tts_dir, exist_ok=True)
    monkeypatch.setattr('src.web.api_storage.get_tts_temp_dir', lambda: tts_dir)
    api = _Api(base)
    return api, tts_dir


def _write(path, size):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(b'x' * size)


class TestOverview:
    def test_classifies_items(self, env, tmp_path):
        api, tts_dir = env
        _write(os.path.join(tts_dir, 'a.wav'), 1000)
        _write(os.path.join(str(tmp_path), 'cardread_web.log'), 500)
        _write(os.path.join(str(tmp_path), 'cache', 'x.cache.gz'), 300)
        _write(os.path.join(str(tmp_path), 'book', 'book.md'), 700)

        data = api.get_storage_overview()
        assert data['success'] is True
        items = {it['key']: it for it in data['items']}
        assert items['tts']['bytes'] == 1000
        assert items['logs']['bytes'] == 500
        assert items['parse_cache']['files'] == 1
        assert items['books']['bytes'] == 700
        assert data['total_bytes'] == 2500

    def test_books_never_cleanable(self, env, tmp_path):
        api, _ = env
        _write(os.path.join(str(tmp_path), 'book', 'a.md'), 100)
        items = {it['key']: it for it in api.get_storage_overview()['items']}
        assert items['books']['cleanable'] is False
        assert items['books']['recommended'] is False
        assert items['index']['cleanable'] is False

    def test_tts_recommended_when_present(self, env, tmp_path):
        api, tts_dir = env
        items = {it['key']: it for it in api.get_storage_overview()['items']}
        assert items['tts']['recommended'] is False
        _write(os.path.join(tts_dir, 'a.wav'), 100)
        items = {it['key']: it for it in api.get_storage_overview()['items']}
        assert items['tts']['recommended'] is True

    def test_small_logs_not_recommended(self, env, tmp_path):
        api, _ = env
        _write(os.path.join(str(tmp_path), 'cardread_web.log'), 1024)
        items = {it['key']: it for it in api.get_storage_overview()['items']}
        assert items['logs']['recommended'] is False

    def test_page_images_counted_as_parse_cache(self, env, tmp_path):
        api, _ = env
        _write(os.path.join(str(tmp_path), 'cache', 'pdf_pages', 'a', '00001.png'), 400)
        _write(os.path.join(str(tmp_path), 'cache', 'cbz_pages', 'b', '00001.jpg'), 600)
        items = {it['key']: it for it in api.get_storage_overview()['items']}
        assert items['parse_cache']['files'] == 2
        assert items['parse_cache']['bytes'] == 1000


class TestClean:
    def _wait(self, api, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            p = api.get_clean_progress()
            if not p['running']:
                return p
            time.sleep(0.02)
        raise AssertionError('清理超时')

    def test_clean_selected_only(self, env, tmp_path):
        api, tts_dir = env
        wav = os.path.join(tts_dir, 'a.wav')
        log = os.path.join(str(tmp_path), 'cardread_web.log')
        parsed = os.path.join(str(tmp_path), 'cache', 'x.cache.gz')
        for p in (wav, log, parsed):
            _write(p, 500)

        assert api.start_smart_clean(['tts'])['success'] is True
        progress = self._wait(api)
        assert progress['percent'] == 100
        assert progress['freed'] == 500
        assert not os.path.exists(wav)
        assert os.path.exists(log) and os.path.exists(parsed)

    def test_clean_default_skips_small_logs(self, env, tmp_path):
        api, tts_dir = env
        _write(os.path.join(tts_dir, 'a.wav'), 500)
        log = os.path.join(str(tmp_path), 'cardread_web.log')
        _write(log, 100)

        api.start_smart_clean()
        self._wait(api)
        assert os.path.exists(log)  # 日志太小，不在一键清理范围

    def test_progress_reports_after(self, env, tmp_path):
        api, tts_dir = env
        _write(os.path.join(tts_dir, 'a.wav'), 400)
        _write(os.path.join(tts_dir, 'b.wav'), 600)
        api.start_smart_clean(['tts'])
        p = self._wait(api)
        assert p['before'] == 1000
        assert p['after'] == 0
        assert p['freed'] == 1000

    def test_nothing_to_clean(self, env):
        api, _ = env
        r = api.start_smart_clean(['tts'])
        assert r['success'] is True
        assert r.get('nothing') is True

    def test_concurrent_clean_rejected(self, env, tmp_path):
        api, tts_dir = env
        for i in range(30):
            _write(os.path.join(tts_dir, f'{i}.wav'), 1000)
        api.start_smart_clean(['tts'])
        again = api.start_smart_clean(['tts'])
        assert again['success'] is False
        self._wait(api)

    def test_reset_tts_session(self, env, tmp_path):
        api, tts_dir = env
        _write(os.path.join(tts_dir, 'a.wav'), 100)
        api._reset_tts_session()
        assert not os.path.exists(os.path.join(tts_dir, 'a.wav'))

    def test_clean_page_images(self, env, tmp_path):
        api, _ = env
        page = os.path.join(str(tmp_path), 'cache', 'pdf_pages', 'a', '00001.png')
        _write(page, 700)
        api.start_smart_clean(['parse_cache'])
        self._wait(api)
        assert not os.path.exists(page)


class TestPrunePageCache:
    def test_removes_stale_book_dirs(self, tmp_path):
        book = tmp_path / 'book.txt'
        book.write_text('x', encoding='utf-8')
        cache = tmp_path / 'cache'
        keep = cache / 'pdf_pages' / page_cache_key(str(book)) / '00001.png'
        stale_pdf = cache / 'pdf_pages' / 'deadbeef0000' / '00001.png'
        stale_cbz = cache / 'cbz_pages' / 'deadbeef0000' / '00001.jpg'
        for path in (keep, stale_pdf, stale_cbz):
            _write(str(path), 100)

        removed = prune_page_cache(str(cache), [str(book)])
        assert removed == 2
        assert keep.exists()
        assert not stale_pdf.exists()
        assert not stale_cbz.exists()
