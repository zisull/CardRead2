"""`.cardnotes` 文件格式：读写、容错与字段保留"""
import json
import os
import threading

from src.core import card_notes as cn
from src.web.api_card_notes import CardNotesMixin


def _valid_doc(**overrides):
    doc = cn.build_document(
        {'id': 'n1', 'title': '标题', 'content': '# 正文', 'color': '',
         'group': '默认', 'created_at': '2026-01-01T00:00:00',
         'updated_at': '2026-01-01T00:00:00'},
        {'bg': '#111111', 'fg': '#eeeeee', 'accent': '#ff6ec7', 'tip': '#888888',
         'font_family': 'Microsoft YaHei', 'font_size': 14},
        {'width': 360, 'height': 480, 'always_on_top': False},
        {'app': 'Cardread Pro', 'version': '0.0.9'},
    )
    doc.update(overrides)
    return doc


def test_build_and_parse_roundtrip(tmp_path):
    doc = _valid_doc()
    path = tmp_path / 'demo.cardnotes'
    path.write_text(cn.serialize_document(doc), encoding='utf-8')

    parsed = cn.read_file(str(path))

    assert parsed['ok'] is True
    assert parsed['mode'] == 'editable'
    assert parsed['reason'] == ''
    assert parsed['note']['content'] == '# 正文'
    assert parsed['note']['title'] == '标题'
    assert parsed['style']['accent'] == '#ff6ec7'
    assert parsed['window']['width'] == 360
    assert parsed['source']['app'] == 'Cardread Pro'
    assert set(parsed['note']) == set(cn.NOTE_FIELDS)


def test_invalid_json_opens_as_plain_text_readonly(tmp_path):
    path = tmp_path / 'broken.cardnotes'
    raw = '{not valid json'
    path.write_text(raw, encoding='utf-8')

    parsed = cn.read_file(str(path))

    assert parsed['ok'] is False
    assert parsed['mode'] == 'readonly'
    assert parsed['reason'] == cn.READONLY_INVALID_JSON
    assert parsed['note']['content'] == raw
    # 原文件绝不修改
    assert path.read_text(encoding='utf-8') == raw


def test_missing_format_is_readonly(tmp_path):
    path = tmp_path / 'nodoc.cardnotes'
    path.write_text(json.dumps({'note': {'content': 'hi'}}), encoding='utf-8')

    parsed = cn.read_file(str(path))

    assert parsed['mode'] == 'readonly'
    assert parsed['reason'] == cn.READONLY_MISSING_FORMAT


def test_high_version_is_readonly():
    doc = _valid_doc()
    doc['version'] = cn.FORMAT_VERSION + 1

    parsed = cn.parse_text(cn.serialize_document(doc))

    assert parsed['ok'] is False
    assert parsed['mode'] == 'readonly'
    assert parsed['reason'] == cn.READONLY_UNSUPPORTED_VERSION
    assert parsed['note']['content'] == '# 正文'


def test_bad_encoding_is_readonly(tmp_path):
    path = tmp_path / 'gbk.cardnotes'
    path.write_bytes('中文'.encode('gbk'))

    parsed = cn.read_file(str(path))

    assert parsed['mode'] == 'readonly'
    assert parsed['reason'] == cn.READONLY_BAD_ENCODING


def test_save_preserves_unknown_fields(tmp_path):
    path = tmp_path / 'keep.cardnotes'
    doc = _valid_doc(extra_top='保留我')
    doc['note']['custom_note'] = {'a': 1}
    doc['style']['custom_style'] = 'keep'
    doc['window']['custom_window'] = 42
    doc['source']['custom_source'] = 'keep'
    path.write_text(cn.serialize_document(doc), encoding='utf-8')

    parsed = cn.read_file(str(path))
    result = cn.save_file(
        str(path),
        {'id': 'n1', 'title': '新标题', 'content': '新正文', 'color': '#fff',
         'group': '', 'created_at': '2026-01-01T00:00:00'},
        {'bg': '#222222', 'fg': '#ffffff', 'accent': '#00ff00', 'tip': '#999999',
         'font_family': 'Arial', 'font_size': 16},
        {'width': 400, 'height': 500, 'always_on_top': True},
        original=parsed,
    )

    assert result['success'] is True
    saved = json.loads(path.read_text(encoding='utf-8'))
    assert saved['extra_top'] == '保留我'
    assert saved['note']['custom_note'] == {'a': 1}
    assert saved['style']['custom_style'] == 'keep'
    assert saved['window']['custom_window'] == 42
    assert saved['source']['custom_source'] == 'keep'
    assert saved['note']['content'] == '新正文'
    assert saved['style']['font_size'] == 16
    assert saved['window']['width'] == 400


def test_write_if_changed_skips_identical_content(tmp_path):
    path = tmp_path / 'same.cardnotes'
    text = cn.serialize_document(_valid_doc())

    first = cn.write_if_changed(str(path), text)
    mtime = os.path.getmtime(path)
    second = cn.write_if_changed(str(path), text)

    assert first == {'success': True, 'changed': True, 'path': str(path)}
    assert second['success'] is True
    assert second['changed'] is False
    assert os.path.getmtime(path) == mtime
    assert not [n for n in os.listdir(tmp_path) if n.startswith('.cardnotes-')]


def test_note_matches_ignores_timestamps():
    a = cn.normalize_note({'id': '1', 'title': 't', 'content': 'c',
                           'created_at': 'x', 'updated_at': 'old'})
    b = dict(a, updated_at='new')
    assert cn.note_matches(a, b) is True
    assert cn.note_matches(a, dict(b, content='other')) is False


def test_default_style_and_window_are_normalized():
    assert cn.normalize_style({'font_size': 999})['font_size'] == 40
    assert cn.normalize_window({'width': 1, 'height': 99999})['width'] == 240
    assert cn.normalize_window({'height': 99999})['height'] == 1600


class _FakeStore:
    def __init__(self):
        self.notes = {}

    def get_note(self, note_id):
        return self.notes.get(note_id)

    def add_note(self, note):
        self.notes[note['id']] = dict(note)
        return True

    def update_note(self, note_id, updates):
        if note_id not in self.notes:
            return False
        self.notes[note_id].update(updates)
        return True


class _DummyCardApi(CardNotesMixin):
    def __init__(self):
        self._data_store = _FakeStore()
        self._window = None
        self._windows_lock = threading.RLock()
        self._init_card_notes()

    def _invalidate_notes_cache(self):
        pass


def test_import_conflict_and_choices(tmp_path):
    path = tmp_path / 'dup.cardnotes'
    path.write_text(cn.serialize_document(_valid_doc()), encoding='utf-8')
    api = _DummyCardApi()

    first = api.import_cardnote_to_library(str(path))
    assert first['success'] is True
    assert first['action'] == 'created'
    assert first['note']['id'] == 'n1'

    conflict = api.import_cardnote_to_library(str(path))
    assert conflict['success'] is False
    assert conflict['conflict'] is True
    assert conflict['existing']['id'] == 'n1'

    overwrite = api.import_cardnote_to_library(str(path), mode='overwrite')
    assert overwrite['success'] is True
    assert overwrite['action'] == 'updated'
    assert len(api._data_store.notes) == 1

    copy = api.import_cardnote_to_library(str(path), mode='copy')
    assert copy['success'] is True
    assert copy['action'] == 'copied'
    assert copy['note']['id'] != 'n1'
    assert len(api._data_store.notes) == 2


def test_save_refuses_readonly_file(tmp_path):
    path = tmp_path / 'broken.cardnotes'
    path.write_text('not json', encoding='utf-8')
    api = _DummyCardApi()

    result = api.save_cardnote(str(path), {'content': '新的内容'})

    assert result['success'] is False
    assert result.get('readonly') is True
    assert path.read_text(encoding='utf-8') == 'not json'


def test_save_unchanged_skips_write(tmp_path):
    path = tmp_path / 'same.cardnotes'
    path.write_text(cn.serialize_document(_valid_doc()), encoding='utf-8')
    parsed = cn.read_file(str(path))
    api = _DummyCardApi()
    mtime = os.path.getmtime(path)

    result = api.save_cardnote(
        str(path), parsed['note'], parsed['style'], parsed['window'])

    assert result['success'] is True
    assert result['changed'] is False
    assert os.path.getmtime(path) == mtime


def test_should_start_hidden_only_for_card_launch_with_tray():
    from src.web.main import should_start_hidden

    assert should_start_hidden([], ['a.cardnotes'], True) is True
    assert should_start_hidden(['book.md'], ['a.cardnotes'], True) is False
    assert should_start_hidden([], ['a.cardnotes'], False) is False
    assert should_start_hidden([], [], True) is False
