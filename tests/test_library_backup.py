"""书库备份包的导出、校验与合并恢复测试"""
import io
import json
import os
import sqlite3
import zipfile

import pytest

from src.core.data_store import DataStore
from src.core.library_backup import BackupError, LibraryBackup

_PNG = (b'\x89PNG\r\n\x1a\n' + b'\x00' * 64)


def _make_store(root):
    store = DataStore(os.path.join(root, 'config.toml'))
    store.load()
    return store


def _write_file(path, text='hello'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    return path


def _set_last_read(db_path, book_name, value):
    conn = sqlite3.connect(db_path)
    conn.execute('UPDATE reading_progress SET last_read = ? WHERE book_name = ?',
                 (value, book_name))
    conn.commit()
    conn.close()


def _read_zip(path):
    with zipfile.ZipFile(path) as zf:
        return zf.namelist(), zf.read('manifest.json'), zf.read('library.json')


def test_fingerprint_is_stable_across_exports(tmp_path):
    root = tmp_path / 'src'
    root.mkdir()
    store = _make_store(str(root))
    try:
        store.add_book({'name': 'a', 'file_path': _write_file(str(root / 'a.txt'))})
    finally:
        store.close()
    helper = LibraryBackup(store.db_store.db_path, str(root / 'covers'),
                           app_version='0.0.9')
    first, stats = helper.library_fingerprint()
    second, _ = helper.library_fingerprint()
    _package, packaged, _ = helper.build_package_bytes()
    # 同一份书库多次导出：导出时间变化不能影响指纹
    assert first == second == packaged
    assert stats['books'] == 1


def test_export_restore_roundtrip(tmp_path):
    source_root = tmp_path / 'source'
    source_root.mkdir()
    books_dir = source_root / 'book'
    covers_dir = source_root / 'covers'
    book_file = _write_file(str(books_dir / 'alpha.txt'), '第一章 正文')
    cover_file = str(covers_dir / 'cover.png')
    os.makedirs(covers_dir, exist_ok=True)
    with open(cover_file, 'wb') as f:
        f.write(_PNG)

    store = _make_store(str(source_root))
    try:
        store.add_book({
            'name': 'alpha',
            'file_path': book_file,
            'total_chapters': 12,
            'word_count': 3456,
            'display_name': '阿尔法',
            'author': '作者甲',
            'description': '简介',
            'custom_cover': cover_file,
            'is_favorite': 1,
            'reading_status': 'finished',
        })
        tag = store.create_tag('科幻', '#123456')
        store.set_book_tags('alpha', [tag['id']])
        store.add_bookmark('alpha', {'chapter': 2, 'position': 10,
                                     'description': '关键位置',
                                     'time': '2025-01-01T00:00:00'})
        store.add_annotation('alpha', 2, '原文引用', occurrence=1,
                             note='我的批注', color='red')
        store.update_progress('alpha', 3, 42)
        _set_last_read(store.db_store.db_path, 'alpha', '2025-01-01T00:00:00')
        # 凭据只在本机配置，不应进入备份包
        store.set_setting('webdav_password', 'super-secret-password')
        store.save()
    finally:
        store.close()

    backup_path = str(tmp_path / 'library.cdlb')
    helper = LibraryBackup(
        os.path.join(str(source_root), 'cardread.db'), str(covers_dir),
        books_dir=str(books_dir), app_version='0.0.9')
    result = helper.export_to(backup_path)
    assert result['books'] == 1
    assert result['covers'] == 1

    names, manifest_raw, library_raw = _read_zip(backup_path)
    manifest = json.loads(manifest_raw)
    library = json.loads(library_raw)
    assert manifest['format'] == 'cardread-library-backup'
    assert manifest['counts']['books'] == 1
    assert library['books'][0]['metadata']['is_favorite'] == 1
    assert library['books'][0]['tags'][0]['name'] == '科幻'
    assert any(name.startswith('covers/') for name in names)
    assert 'super-secret-password' not in library_raw.decode('utf-8')
    with open(backup_path, 'rb') as f:
        assert b'super-secret-password' not in f.read()

    # 模拟换机：源书文件不在原位，但目标书库目录里有同名文件
    os.remove(book_file)
    target_root = tmp_path / 'target'
    target_books = target_root / 'book'
    target_cover_dir = target_root / 'covers'
    target_file = _write_file(str(target_books / 'alpha.txt'), '第一章 正文')
    target = _make_store(str(target_root))
    try:
        target_helper = LibraryBackup(
            target.db_store.db_path, str(target_cover_dir),
            books_dir=str(target_books), app_version='0.0.9')
        stats = target_helper.import_from(backup_path)
        assert stats['books_added'] == 1
        assert stats['missing_files'] == 0

        book = target.get_book('alpha')
        assert book['file_path'] == target_file
        assert book['display_name'] == '阿尔法'
        assert book['author'] == '作者甲'
        assert book['is_favorite'] == 1
        assert book['reading_status'] == 'finished'
        assert [t['name'] for t in target.get_book_tags('alpha')] == ['科幻']
        assert target.count_bookmarks('alpha') == 1
        assert target.count_annotations('alpha') == 1
        progress = target.get_progress('alpha')
        assert progress['chapter'] == 3
        assert progress['scroll_percent'] == 42
        assert book['custom_cover'] and os.path.isfile(book['custom_cover'])
        with open(book['custom_cover'], 'rb') as f:
            assert f.read() == _PNG
        assert target.get_setting('webdav_password') is None
    finally:
        target.close()


def test_merge_never_deletes_local_data(tmp_path):
    source_root = tmp_path / 'src'
    source_root.mkdir()
    source_books = source_root / 'book'
    source_file = _write_file(str(source_books / 'shared.txt'))
    source = _make_store(str(source_root))
    try:
        source.add_book({
            'name': 'shared',
            'file_path': source_file,
            'display_name': '备份显示名',
            'author': '',
            'is_favorite': 1,
            'reading_status': 'auto',
        })
        backup_tag = source.create_tag('科幻', '#abcdef')
        source.set_book_tags('shared', [backup_tag['id']])
        source.add_bookmark('shared', {'chapter': 1, 'position': 1,
                                       'description': 'shared'})
        source.add_annotation('shared', 1, '相同引用', note='备份批注')
        source.update_progress('shared', 2, 20)
        _set_last_read(source.db_store.db_path, 'shared', '2025-01-01T00:00:00')
        source.save()
    finally:
        source.close()

    backup_path = str(tmp_path / 'merge.cdlb')
    LibraryBackup(source.db_store.db_path, str(source_root / 'covers'),
                  books_dir=str(source_books)).export_to(backup_path)

    target_root = tmp_path / 'dst'
    target_root.mkdir()
    target_books = target_root / 'book'
    target_file = _write_file(str(target_books / 'shared.txt'))
    target = _make_store(str(target_root))
    try:
        target.add_book({
            'name': 'shared',
            'file_path': target_file,
            'display_name': '本机显示名',
            'author': '本机作者',
            'is_favorite': 0,
            'reading_status': 'reading',
        })
        target.add_book({
            'name': 'local-only',
            'file_path': _write_file(str(target_books / 'local-only.txt')),
        })
        local_tag = target.create_tag('本机标签')
        target.set_book_tags('shared', [local_tag['id']])
        target.add_bookmark('shared', {'chapter': 1, 'position': 1,
                                       'description': 'shared'})
        target.add_bookmark('shared', {'chapter': 2, 'position': 2,
                                       'description': 'local-only'})
        target.add_annotation('shared', 1, '相同引用', note='本机批注')
        target.add_annotation('shared', 2, '仅仅本机', note='')
        target.update_progress('shared', 9, 90)
        _set_last_read(target.db_store.db_path, 'shared', '2025-06-01T00:00:00')
    finally:
        target.close()

    target = _make_store(str(target_root))
    try:
        helper = LibraryBackup(target.db_store.db_path, str(target_root / 'covers'),
                               books_dir=str(target_books))
        stats = helper.import_from(backup_path)
        assert stats['books_merged'] == 1
        assert stats['bookmarks_added'] == 0  # 重复书签不重复插入
        assert stats['annotations_added'] == 0  # 相同引用+序号视为同一条

        book = target.get_book('shared')
        assert book['display_name'] == '本机显示名'   # 本机非空字段不被覆盖
        assert book['author'] == '本机作者'
        assert book['is_favorite'] == 1               # 收藏取并集
        assert book['reading_status'] == 'reading'    # 手动状态优先
        # 本机进度更新，不被备份的旧进度覆盖
        progress = target.get_progress('shared')
        assert progress['chapter'] == 9
        assert progress['last_read'] == '2025-06-01T00:00:00'

        assert target.count_bookmarks('shared') == 2
        assert target.count_annotations('shared') == 2
        assert target.has_book('local-only')
        tag_names = {t['name'] for t in target.get_book_tags('shared')}
        assert tag_names == {'本机标签', '科幻'}
    finally:
        target.close()


def test_missing_book_file_is_kept_as_metadata(tmp_path):
    root = tmp_path / 'src'
    root.mkdir()
    store = _make_store(str(root))
    try:
        store.add_book({'name': 'ghost', 'file_path': str(tmp_path / 'nope' / 'ghost.txt')})
    finally:
        store.close()
    backup_path = str(tmp_path / 'ghost.cdlb')
    LibraryBackup(store.db_store.db_path, str(root / 'covers')).export_to(backup_path)

    target_root = tmp_path / 'dst'
    target_root.mkdir()
    target = _make_store(str(target_root))
    try:
        stats = LibraryBackup(target.db_store.db_path,
                              str(target_root / 'covers')).import_from(backup_path)
        assert stats['books_added'] == 1
        assert stats['missing_files'] == 1
        # 记录仍在，书文件补回来后即可重新出现在书架
        assert target.get_book('ghost') is not None
    finally:
        target.close()


def test_tampered_package_is_rejected(tmp_path):
    root = tmp_path / 'src'
    root.mkdir()
    store = _make_store(str(root))
    try:
        store.add_book({'name': 'a', 'file_path': _write_file(str(root / 'a.txt'))})
    finally:
        store.close()
    backup_path = str(tmp_path / 'ok.cdlb')
    LibraryBackup(store.db_store.db_path, str(root / 'covers')).export_to(backup_path)

    names, manifest, _library = _read_zip(backup_path)
    tampered = str(tmp_path / 'bad.cdlb')
    with zipfile.ZipFile(tampered, 'w') as zf:
        zf.writestr('manifest.json', manifest)
        zf.writestr('library.json', b'{"books": []}')
        for name in names:
            if name.startswith('covers/'):
                with zipfile.ZipFile(backup_path) as src:
                    zf.writestr(name, src.read(name))

    target = _make_store(str(tmp_path / 'dst'))
    try:
        helper = LibraryBackup(target.db_store.db_path, str(tmp_path / 'covers'))
        with pytest.raises(BackupError):
            helper.import_from(tampered)
    finally:
        target.close()


def test_invalid_package_is_rejected(tmp_path):
    bad = tmp_path / 'not-a-backup.cdlb'
    bad.write_bytes(b'not a zip')
    helper = LibraryBackup(str(tmp_path / 'x.db'), str(tmp_path / 'covers'))
    with pytest.raises(BackupError):
        helper.import_from(str(bad))


def test_merge_fills_empty_book_metadata(tmp_path):
    source_root = tmp_path / 'src'
    source_root.mkdir()
    source_book = _write_file(str(source_root / 'book' / 'meta.txt'))
    source = _make_store(str(source_root))
    try:
        source.add_book({
            'name': 'meta',
            'file_path': source_book,
            'total_chapters': 12,
            'word_count': 3456,
            'file_size': 1234,
            'original_encoding': 'gbk',
            'current_encoding': 'utf-8',
            'last_modified': '2025-01-01T00:00:00',
        })
        source.save()
    finally:
        source.close()

    backup_path = str(tmp_path / 'meta.cdlb')
    LibraryBackup(source.db_store.db_path, str(source_root / 'covers'),
                  books_dir=str(source_root / 'book')).export_to(backup_path)

    target_root = tmp_path / 'dst'
    target_root.mkdir()
    target_book = _write_file(str(target_root / 'book' / 'meta.txt'))
    target = _make_store(str(target_root))
    try:
        target.add_book({
            'name': 'meta',
            'file_path': target_book,
            'total_chapters': 0,
            'word_count': 0,
            'file_size': 0,
            'original_encoding': '',
            'current_encoding': '',
            'last_modified': '',
        })
        helper = LibraryBackup(target.db_store.db_path, str(target_root / 'covers'),
                               books_dir=str(target_root / 'book'))
        helper.import_from(backup_path)

        book = target.get_book('meta')
        assert book['total_chapters'] == 12
        assert book['word_count'] == 3456
        assert book['file_size'] == 1234
        assert book['original_encoding'] == 'gbk'
        assert book['current_encoding'] == 'utf-8'
        assert book['last_modified'] == '2025-01-01T00:00:00'
        # 本机已有值不被覆盖
        assert book['file_path'] == target_book
    finally:
        target.close()


def test_merge_progress_compares_timezone_aware(tmp_path):
    source_root = tmp_path / 'src'
    source_root.mkdir()
    source = _make_store(str(source_root))
    try:
        source.add_book({'name': 'tz',
                         'file_path': _write_file(str(source_root / 'book' / 'tz.txt'))})
        source.update_progress('tz', 7, 70)
        _set_last_read(source.db_store.db_path, 'tz', '2025-01-01T00:00:00+00:00')
        source.save()
    finally:
        source.close()

    backup_path = str(tmp_path / 'tz.cdlb')
    LibraryBackup(source.db_store.db_path, str(source_root / 'covers'),
                  books_dir=str(source_root / 'book')).export_to(backup_path)

    target_root = tmp_path / 'dst'
    target_root.mkdir()
    target = _make_store(str(target_root))
    try:
        target.add_book({'name': 'tz',
                         'file_path': _write_file(str(target_root / 'book' / 'tz.txt'))})
        target.update_progress('tz', 1, 10)
        # 本机 +08:00 的 00:00 实际早于备份的 UTC 00:00，按字符串比较会误判
        _set_last_read(target.db_store.db_path, 'tz', '2025-01-01T00:00:00+08:00')
        LibraryBackup(target.db_store.db_path, str(target_root / 'covers'),
                      books_dir=str(target_root / 'book')).import_from(backup_path)

        progress = target.get_progress('tz')
        assert progress['chapter'] == 7
        assert progress['last_read'] == '2025-01-01T00:00:00+00:00'
    finally:
        target.close()


def test_cover_files_are_written_outside_write_transaction(tmp_path, monkeypatch):
    source_root = tmp_path / 'src'
    source_root.mkdir()
    covers_dir = source_root / 'covers'
    os.makedirs(covers_dir)
    cover_file = str(covers_dir / 'cover.png')
    with open(cover_file, 'wb') as f:
        f.write(_PNG)

    source = _make_store(str(source_root))
    try:
        source.add_book({'name': 'pictured',
                         'file_path': _write_file(str(source_root / 'book' / 'pictured.txt')),
                         'custom_cover': cover_file})
    finally:
        source.close()

    backup_path = str(tmp_path / 'cover.cdlb')
    LibraryBackup(source.db_store.db_path, str(covers_dir),
                  books_dir=str(source_root / 'book')).export_to(backup_path)

    target_root = tmp_path / 'dst'
    target_root.mkdir()
    target_covers = target_root / 'covers'
    target = _make_store(str(target_root))
    helper = LibraryBackup(target.db_store.db_path, str(target_covers),
                           books_dir=str(target_root / 'book'))
    original_connect = helper._connect

    def connect():
        conn = original_connect()
        helper._seen_conn = conn
        return conn

    monkeypatch.setattr(helper, '_connect', connect)

    real_open = open
    states = []
    covers_abs = os.path.abspath(str(target_covers))

    def traced_open(file, mode='r', *args, **kwargs):
        if (isinstance(file, str) and 'w' in mode
                and os.path.dirname(os.path.abspath(file)) == covers_abs):
            states.append(helper._seen_conn.in_transaction)
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr('builtins.open', traced_open)
    try:
        stats = helper.import_from(backup_path)
        assert stats['covers_restored'] == 1
        # 封面文件必须在 BEGIN IMMEDIATE 之前写完，不能占着写锁做文件 I/O
        assert states == [False]
    finally:
        target.close()
