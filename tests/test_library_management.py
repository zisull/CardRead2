"""书库增强：字段迁移、标签、阅读状态与收藏的持久化测试"""
import os
import sqlite3
import tempfile
import threading

import pytest

from src.core.book_manager import BookManager
from src.core.data_store import DataStore
from src.models.book import Book
from src.utils.lru_cache import LRUCache
from src.web.api_books import BooksMixin


# 1x1 PNG，用来验证自定义封面的写入/读取/清除链路
_PNG_B64 = ('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhf'
            'DwAChwGA60e6kgAAAABJRU5ErkJggg==')


@pytest.fixture
def tmp_dir():
    with tempfile.TemporaryDirectory() as d:
        yield d


@pytest.fixture
def store(tmp_dir):
    s = DataStore(os.path.join(tmp_dir, 'test_config.toml'))
    s.load()
    try:
        yield s
    finally:
        s.close()


def _add_book(store, name='book'):
    store.add_book({
        'name': name,
        'file_path': os.path.join(os.path.dirname(store.config_file), name + '.txt'),
        'total_chapters': 10,
    })


class TestBookColumnMigration:
    def test_old_schema_is_migrated_without_losing_books(self, tmp_dir):
        db_path = os.path.join(tmp_dir, 'cardread.db')
        conn = sqlite3.connect(db_path)
        conn.execute("""
            CREATE TABLE books (
                name TEXT PRIMARY KEY,
                file_path TEXT NOT NULL,
                original_encoding TEXT DEFAULT 'utf-8',
                total_chapters INTEGER DEFAULT 0,
                file_size INTEGER DEFAULT 0,
                word_count INTEGER DEFAULT 0,
                added_time TEXT,
                last_modified TEXT,
                current_encoding TEXT,
                display_name TEXT
            )
        """)
        conn.execute(
            "INSERT INTO books (name, file_path, display_name) VALUES (?, ?, ?)",
            ('old', '/tmp/old.txt', '旧书'),
        )
        conn.commit()
        conn.close()

        s = DataStore(os.path.join(tmp_dir, 'test_config.toml'))
        s.load()
        try:
            book = s.get_book('old')
            assert book is not None
            assert book['display_name'] == '旧书'
            assert book['author'] == ''
            assert book['description'] == ''
            assert book['custom_cover'] == ''
            assert book['is_favorite'] == 0
            assert book['reading_status'] == 'auto'
        finally:
            s.close()


class TestTags:
    def test_tag_crud_and_assignment(self, store):
        _add_book(store, 'a')
        _add_book(store, 'b')

        tag = store.create_tag('科幻')
        assert tag and tag['name'] == '科幻'
        assert store.create_tag('科幻') is None  # 名称唯一

        assert store.set_book_tags('a', [tag['id']])
        tags_map = store.get_book_tags_map()
        assert [t['name'] for t in tags_map['a']] == ['科幻']
        assert store.get_tags()[0]['book_count'] == 1

        assert store.update_tag(tag['id'], '奇幻')
        assert store.get_book_tags('a')[0]['name'] == '奇幻'

        assert store.delete_tag(tag['id'])
        assert store.get_book_tags('a') == []

    def test_rename_and_remove_move_tags(self, store):
        _add_book(store, 'old')
        tag = store.create_tag('历史')
        store.set_book_tags('old', [tag['id']])

        assert store.rename_book('old', 'new', '/tmp/new.txt')
        assert [t['name'] for t in store.get_book_tags('new')] == ['历史']
        assert store.get_book_tags('old') == []

        assert store.remove_book('new')
        assert store.get_tags()[0]['book_count'] == 0


class TestLibraryFields:
    def test_favorite_status_and_metadata_persist(self, store):
        _add_book(store, 'book')
        assert store.update_book('book', {
            'is_favorite': 1,
            'reading_status': 'finished',
            'author': '作者',
            'description': '简介',
        })
        book = store.get_book('book')
        assert book['is_favorite'] == 1
        assert book['reading_status'] == 'finished'
        assert book['author'] == '作者'
        assert book['description'] == '简介'

    def test_reimport_keeps_user_fields(self, store):
        _add_book(store, 'book')
        store.update_book('book', {'is_favorite': 1, 'reading_status': 'reading',
                                   'display_name': '自定义名'})
        # 同一本书再次被扫描/导入时，只更新文件信息，不冲掉用户设置
        _add_book(store, 'book')
        book = store.get_book('book')
        assert book['is_favorite'] == 1
        assert book['reading_status'] == 'reading'
        assert book['display_name'] == '自定义名'


class _SerializeStub(BooksMixin):
    """只保留序列化所需依赖，避免构造完整 Api（不需要 webview）"""

    def __init__(self):
        self._custom_cover_cache = {}


class TestSerialization:
    def _book(self, **kwargs):
        return Book(name='book', file_path='/tmp/book.txt', total_chapters=10, **kwargs)

    def test_auto_status_follows_progress(self):
        stub = _SerializeStub()
        no_progress = stub._serialize_single_book(self._book(), None, [])
        assert no_progress['status'] == 'unread'
        assert no_progress['status_label'] == '未读'

        early = stub._serialize_single_book(
            self._book(), {'chapter': 0, 'scroll_percent': 0, 'last_read': ''}, [])
        assert early['status'] == 'reading'

        done = stub._serialize_single_book(
            self._book(), {'chapter': 9, 'scroll_percent': 0, 'last_read': ''}, [])
        assert done['status'] == 'finished'

    def test_manual_status_overrides_progress(self):
        stub = _SerializeStub()
        book = self._book(reading_status='finished')
        info = stub._serialize_single_book(book, {'chapter': 1, 'last_read': ''}, [])
        assert info['status'] == 'finished'

        book = self._book(reading_status='unread')
        info = stub._serialize_single_book(book, {'chapter': 1, 'last_read': ''}, [])
        assert info['status'] == 'unread'

    def test_tags_and_favorite_are_serialized(self):
        stub = _SerializeStub()
        info = stub._serialize_single_book(
            self._book(is_favorite=True), None, [{'id': 3, 'name': '科幻', 'color': ''}])
        assert info['is_favorite'] is True
        assert info['tag_ids'] == [3]
        assert info['tags'][0]['name'] == '科幻'


class _LibraryApi(BooksMixin):
    """书库增强接口的集成测试桩：不需要 webview，但使用真实 DataStore/BookManager"""

    def __init__(self, root):
        self._dirs = {
            'books': os.path.join(root, 'books'),
            'imgs': os.path.join(root, 'imgs'),
            'cache': os.path.join(root, 'cache'),
        }
        for path in self._dirs.values():
            os.makedirs(path, exist_ok=True)
        self._data_store = DataStore(os.path.join(root, 'config.toml'))
        self._data_store.load()
        self._book_manager = BookManager(self._dirs['books'], data_store=self._data_store)
        self._books_cache = None
        self._books_cache_dirty = True
        self._cached_stats_from_books = None
        self._cover_cache = LRUCache(capacity=10)
        self._preview_cache = LRUCache(capacity=10)
        self._custom_cover_cache = {}
        self._reading_engines = {}
        self._engines_lock = threading.RLock()


class TestLibraryApiIntegration:
    def _api(self, root):
        api = _LibraryApi(root)
        book_path = os.path.join(api._dirs['books'], 'book.txt')
        with open(book_path, 'w', encoding='utf-8') as f:
            f.write('第一章\n正文')
        api._data_store.add_book({
            'name': 'book', 'file_path': book_path, 'total_chapters': 10,
        })
        return api

    def test_metadata_favorite_status_and_tags(self, tmp_dir):
        api = self._api(tmp_dir)
        try:
            assert api.update_book_metadata('book', {
                'display_name': '显示名', 'author': '作者', 'description': '简介',
            })['success']
            assert api.set_book_favorite('book', True)['success']
            assert api.set_reading_status('book', 'finished')['success']
            assert not api.set_reading_status('book', 'bogus')['success']

            tag = api.create_tag('科幻')['tag']
            assert api.set_book_tags('book', [tag['id']])['success']

            info = api.get_books()[0]
            assert info['display_name'] == '显示名'
            assert info['author'] == '作者'
            assert info['is_favorite'] is True
            assert info['status'] == 'finished'
            assert info['tag_ids'] == [tag['id']]

            assert api.update_tag(tag['id'], '奇幻')['success']
            assert api.get_tags()[0]['name'] == '奇幻'
            assert api.delete_tag(tag['id'])['success']
            assert api.get_books()[0]['tag_ids'] == []
        finally:
            api._data_store.close()

    def test_custom_cover_roundtrip(self, tmp_dir):
        api = self._api(tmp_dir)
        try:
            r = api.set_book_cover('book', _PNG_B64, 'cover.png')
            assert r['success'] and r['cover'].startswith('data:image/png')
            cover_path = api._data_store.get_book('book')['custom_cover']
            assert cover_path and os.path.isfile(cover_path)

            assert api.get_books()[0]['cover'].startswith('data:image/png')
            assert api.get_book_cover('book')['cover'].startswith('data:image/png')

            assert api.clear_book_cover('book')['success']
            assert not os.path.exists(cover_path)
            assert api.get_books()[0]['cover'] == ''
            assert api.get_book_cover('book')['success'] is False
        finally:
            api._data_store.close()

    def test_shared_custom_cover_is_not_deleted(self, tmp_dir):
        api = self._api(tmp_dir)
        other_path = os.path.join(api._dirs['books'], 'other.txt')
        with open(other_path, 'w', encoding='utf-8') as f:
            f.write('另一本')
        api._data_store.add_book({
            'name': 'other', 'file_path': other_path, 'total_chapters': 1,
        })
        try:
            assert api.set_book_cover('book', _PNG_B64, 'cover.png')['success']
            assert api.set_book_cover('other', _PNG_B64, 'cover.png')['success']
            book_cover = api._data_store.get_book('book')['custom_cover']
            other_cover = api._data_store.get_book('other')['custom_cover']
            assert book_cover == other_cover  # 内容哈希相同，共用同一文件

            assert api.clear_book_cover('book')['success']
            # 另一本书仍引用该封面，文件必须保留
            assert os.path.isfile(book_cover)
            assert api.get_book_cover('other')['success'] is True

            assert api.clear_book_cover('other')['success']
            assert not os.path.exists(book_cover)
        finally:
            api._data_store.close()
