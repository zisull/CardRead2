"""书籍元数据校正测试

直接放进书籍目录的书由 scan_books_directory 按 50KB 采样估算章节数，
大文件会差出好几倍，而书架进度百分比正是用 chapter / total_chapters 计算的。
打开书籍时用解析器的真实结果校正一次，保证进度显示正确。
"""
import os
import tempfile

import pytest

from src.core.book_manager import BookManager
from src.core.data_store import DataStore


@pytest.fixture
def env():
    with tempfile.TemporaryDirectory() as tmp:
        books_dir = os.path.join(tmp, 'book')
        os.makedirs(books_dir)
        store = DataStore(os.path.join(tmp, 'config.toml'))
        store.load()
        manager = BookManager(books_dir=books_dir, data_store=store)
        try:
            yield manager, store, books_dir
        finally:
            store.close()


def _seed(store, name, chapters, words, books_dir):
    path = os.path.join(books_dir, name + '.txt')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('第一章\n正文')
    store.add_book({
        'name': name,
        'file_path': path,
        'total_chapters': chapters,
        'word_count': words,
    })
    return path


def test_corrects_estimated_chapter_count(env):
    manager, store, books_dir = env
    _seed(store, '书', 1, 0, books_dir)

    assert manager.sync_book_stats('书', 128, 45678) is True

    book = store.get_book('书')
    assert book['total_chapters'] == 128
    assert book['word_count'] == 45678


def test_only_chapters_when_word_count_not_given(env):
    manager, store, books_dir = env
    _seed(store, '书', 3, 999, books_dir)

    assert manager.sync_book_stats('书', 12) is True

    book = store.get_book('书')
    assert book['total_chapters'] == 12
    assert book['word_count'] == 999


def test_noop_when_already_correct(env):
    """元数据正确时不应每次开书都写库"""
    manager, store, books_dir = env
    _seed(store, '书', 12, 1000, books_dir)

    assert manager.sync_book_stats('书', 12, 1000) is False


def test_unknown_book_returns_false(env):
    manager, _, _ = env
    assert manager.sync_book_stats('不存在', 12, 100) is False


def test_invalid_chapter_count_is_ignored(env):
    """章节数为 0（解析失败）时不能把库里的正常值刷成 0"""
    manager, store, books_dir = env
    _seed(store, '书', 10, 1000, books_dir)

    assert manager.sync_book_stats('书', 0, 1000) is False
    assert store.get_book('书')['total_chapters'] == 10
