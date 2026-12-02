"""划线批注测试

位置用「原文 + 第几次出现」表达，所以增删查、改名迁移、删书级联、导出
都要覆盖，避免批注变成孤儿数据。
"""
import os
import tempfile

import pytest

from src.core.book_manager import BookManager
from src.core.data_store import DataStore
from src.web.api_annotations import AnnotationsMixin


class _Api(AnnotationsMixin):
    def __init__(self, store, manager):
        self._data_store = store
        self._book_manager = manager
        self.saved = 0

    def _save_deferred(self, delay=5.0):
        self.saved += 1


@pytest.fixture
def env():
    with tempfile.TemporaryDirectory() as tmp:
        books_dir = os.path.join(tmp, 'book')
        os.makedirs(books_dir)
        store = DataStore(os.path.join(tmp, 'config.toml'))
        store.load()
        manager = BookManager(books_dir=books_dir, data_store=store)
        api = _Api(store, manager)
        try:
            yield api, manager, store, books_dir, tmp
        finally:
            store.close()


def _book(store, books_dir, name):
    path = os.path.join(books_dir, name + '.txt')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('第一章\n正文')
    store.add_book({'name': name, 'file_path': path})
    return path


class TestCrud:
    def test_add_and_list(self, env):
        api, manager, store, books_dir, _ = env
        _book(store, books_dir, '书')

        r = api.add_annotation('书', 2, '杨过', occurrence=1, note='备注')
        assert r['success'] is True

        items = api.get_annotations('书')
        assert len(items) == 1
        assert items[0]['quote'] == '杨过'
        assert items[0]['occurrence'] == 1
        assert items[0]['note'] == '备注'
        assert items[0]['color'] == 'yellow'

    def test_chapter_filter(self, env):
        api, manager, store, books_dir, _ = env
        _book(store, books_dir, '书')
        api.add_annotation('书', 0, 'a')
        api.add_annotation('书', 3, 'b')

        assert len(api.get_annotations('书', 0)) == 1
        assert len(api.get_annotations('书', 3)) == 1
        assert len(api.get_annotations('书')) == 2

    def test_empty_quote_rejected(self, env):
        api, manager, store, books_dir, _ = env
        _book(store, books_dir, '书')
        assert api.add_annotation('书', 0, '   ')['success'] is False

    def test_overlong_quote_rejected(self, env):
        api, manager, store, books_dir, _ = env
        _book(store, books_dir, '书')
        assert api.add_annotation('书', 0, '字' * 2001)['success'] is False

    def test_unknown_book_rejected(self, env):
        api, _, _, _, _ = env
        assert api.add_annotation('没有这本书', 0, '原文')['success'] is False

    def test_invalid_color_falls_back(self, env):
        api, manager, store, books_dir, _ = env
        _book(store, books_dir, '书')
        api.add_annotation('书', 0, '原文', color='neon')
        assert api.get_annotations('书')[0]['color'] == 'yellow'

    def test_update_note_and_color(self, env):
        api, manager, store, books_dir, _ = env
        _book(store, books_dir, '书')
        anno_id = api.add_annotation('书', 0, '原文')['id']

        assert api.update_annotation(anno_id, note='想起一句', color='blue')['success'] is True
        item = api.get_annotations('书')[0]
        assert item['note'] == '想起一句'
        assert item['color'] == 'blue'

    def test_remove(self, env):
        api, manager, store, books_dir, _ = env
        _book(store, books_dir, '书')
        anno_id = api.add_annotation('书', 0, '原文')['id']
        assert api.remove_annotation(anno_id)['success'] is True
        assert api.get_annotations('书') == []


class TestCascade:
    def test_rename_keeps_annotations(self, env):
        api, manager, store, books_dir, _ = env
        _book(store, books_dir, '原名')
        api.add_annotation('原名', 0, '原文')

        assert manager.rename_book('原名', '新名') == '新名'
        assert api.get_annotations('原名') == []
        assert len(api.get_annotations('新名')) == 1

    def test_delete_book_removes_annotations(self, env):
        api, manager, store, books_dir, _ = env
        _book(store, books_dir, '书')
        api.add_annotation('书', 0, '原文')

        assert store.remove_book('书') is True
        assert store.count_annotations() == 0

    def test_orphans_cleaned_on_open(self, env):
        api, manager, store, books_dir, tmp = env
        _book(store, books_dir, '书')
        api.add_annotation('书', 0, '原文')
        conn = store.db_store._get_conn()
        conn.execute("DELETE FROM books WHERE name = '书'")
        conn.commit()

        cfg = os.path.join(tmp, 'config.toml')
        store.close()
        reopened = DataStore(cfg)
        reopened.load()
        try:
            assert reopened.count_annotations() == 0
        finally:
            reopened.close()


class TestExport:
    def test_export_to_markdown(self, env, monkeypatch):
        api, manager, store, books_dir, tmp = env
        _book(store, books_dir, '书')
        api.add_annotation('书', 0, '第一段原文', note='写得真好')
        api.add_annotation('书', 2, '第三章原文')

        downloads = os.path.join(tmp, 'Downloads')
        os.makedirs(downloads)
        monkeypatch.setattr('src.web.api_annotations.os.path.expanduser',
                            lambda p: downloads)

        r = api.export_annotations('书')

        assert r['success'] is True
        text = open(r['path'], encoding='utf-8').read()
        assert '第一段原文' in text
        assert '写得真好' in text
        assert '## 第 3 章' in text

    def test_export_empty_book(self, env):
        api, manager, store, books_dir, _ = env
        _book(store, books_dir, '书')
        assert api.export_annotations('书')['success'] is False
