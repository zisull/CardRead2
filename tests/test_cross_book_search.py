"""跨书检索测试

跨书检索只覆盖已建索引的书，未索引的书必须如实计入 unindexed_books，
否则用户会以为「搜不到」是书里没有。
"""
import os
import tempfile

import pytest

from src.core.book_manager import BookManager
from src.core.data_store import DataStore
from src.core.search_index import SearchIndex
from src.web.api_reader import ReaderMixin


@pytest.fixture
def env():
    with tempfile.TemporaryDirectory() as tmp:
        books_dir = os.path.join(tmp, 'book')
        os.makedirs(books_dir)
        store = DataStore(os.path.join(tmp, 'config.toml'))
        store.load()
        manager = BookManager(books_dir=books_dir, data_store=store)
        index = SearchIndex(os.path.join(tmp, 'index.db'))
        api = ReaderMixin()
        api._book_manager = manager
        api._search_index = index
        try:
            yield api, manager, store, index, books_dir
        finally:
            index.close()
            store.close()


def _book(store, books_dir, name, display_name=None):
    path = os.path.join(books_dir, name + '.txt')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('第一章\n正文')
    store.add_book({'name': name, 'file_path': path, 'display_name': display_name})


def test_groups_results_by_book(env):
    api, manager, store, index, books_dir = env
    _book(store, books_dir, 'a', display_name='甲书')
    _book(store, books_dir, 'b')
    index.index_book('a', ['杨过在绝情谷', '小龙女走了'])
    index.index_book('b', ['杨过与郭靖'])

    r = api.search_all_books('杨过')

    assert r['success'] is True
    assert r['total'] == 2
    names = [g['book_name'] for g in r['groups']]
    assert set(names) == {'a', 'b'}
    assert r['groups'][names.index('a')]['display_name'] == '甲书'
    assert r['unindexed_books'] == 0


def test_unindexed_books_are_counted(env):
    api, manager, store, index, books_dir = env
    _book(store, books_dir, 'a')
    _book(store, books_dir, 'b')
    index.index_book('a', ['杨过'])

    r = api.search_all_books('杨过')

    assert r['indexed_books'] == 1
    assert r['unindexed_books'] == 1


def test_deleted_book_leftovers_are_skipped(env):
    """索引里残留已删书籍的记录时不能出现在结果里"""
    api, manager, store, index, books_dir = env
    _book(store, books_dir, 'a')
    index.index_book('ghost', ['杨过'])

    r = api.search_all_books('杨过')

    assert r['groups'] == []
    assert r['unindexed_books'] == 1


def test_hits_limited_per_book(env):
    api, manager, store, index, books_dir = env
    _book(store, books_dir, 'a')
    index.index_book('a', ['杨过', '杨过', '杨过'])

    r = api.search_all_books('杨过', per_book=2)

    assert len(r['groups'][0]['hits']) == 2
    assert r['groups'][0]['count'] == 3


def test_empty_query_returns_empty(env):
    api, _, _, _, _ = env
    assert api.search_all_books('   ')['groups'] == []
