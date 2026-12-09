"""便签卡片文件（.cardnotes）读写与容错

单个 UTF-8 JSON 文件，字段固定为 format / version / note / style / window / source。
导出只是便签库的一次快照；双击打开后编辑的是文件本身，与便签库没有隐式同步。

读文件时永远不修改原文件：
- JSON 损坏 / 缺少 format / 编码异常 -> 纯文本只读
- version 高于当前支持 -> 只读（尽量展示已有的 note 内容）
保存时从原文档出发合并已知字段，未知字段原样保留。
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime
from typing import Any, Dict, Optional

from src.config import APP_DISPLAY_NAME, APP_VERSION, CARDNOTES_EXTENSION

FORMAT_NAME = 'cardnotes'
FORMAT_VERSION = 1

NOTE_FIELDS = ('id', 'title', 'content', 'color', 'group', 'created_at', 'updated_at')

_DEFAULT_STYLE: Dict[str, Any] = {
    'bg': '#0c0c14',
    'fg': '#e0d8f0',
    'accent': '#ff6ec7',
    'tip': '#8880a0',
    'font_family': 'Microsoft YaHei',
    'font_size': 13,
}
_DEFAULT_WINDOW: Dict[str, Any] = {
    'width': 360,
    'height': 480,
    'always_on_top': False,
}

READONLY_INVALID_JSON = 'invalid_json'
READONLY_MISSING_FORMAT = 'missing_format'
READONLY_UNSUPPORTED_VERSION = 'unsupported_version'
READONLY_BAD_ENCODING = 'bad_encoding'

_READONLY_MESSAGES = {
    READONLY_INVALID_JSON: '文件不是有效的卡片 JSON，已按纯文本只读打开（不会覆盖原文件）',
    READONLY_MISSING_FORMAT: '文件缺少 format 标记，已按纯文本只读打开（不会覆盖原文件）',
    READONLY_UNSUPPORTED_VERSION: '文件版本高于当前程序，已只读打开（不会覆盖原文件）',
    READONLY_BAD_ENCODING: '文件不是 UTF-8 编码，已按纯文本只读打开（不会覆盖原文件）',
}


def is_cardnotes_path(path: Any) -> bool:
    """扩展名是否为 .cardnotes（大小写不敏感）"""
    try:
        return os.path.splitext(str(path))[1].lower() == CARDNOTES_EXTENSION
    except (TypeError, ValueError):
        return False


def path_key(path: Any) -> str:
    """窗口去重与槽位使用的规范化路径"""
    return os.path.normcase(os.path.abspath(os.path.expanduser(str(path))))


def derive_title(content: str) -> str:
    """从正文推导标题，规则与便签库一致"""
    if not content:
        return '空白便签'
    for line in content.split('\n'):
        line = line.strip()
        if line:
            clean = line.lstrip('#').strip()
            if clean:
                return clean[:40]
    return '空白便签'


def default_style() -> Dict[str, Any]:
    return dict(_DEFAULT_STYLE)


def default_window() -> Dict[str, Any]:
    return dict(_DEFAULT_WINDOW)


def normalize_note(raw: Any) -> Dict[str, Any]:
    """只保留便签库已有字段，缺省值补齐。未知字段由原文档保留。"""
    data = raw if isinstance(raw, dict) else {}
    content = data.get('content')
    content = content if isinstance(content, str) else ''
    title = data.get('title')
    if not isinstance(title, str) or not title.strip():
        title = derive_title(content)
    return {
        'id': str(data.get('id') or ''),
        'title': title[:40],
        'content': content,
        'color': str(data.get('color') or ''),
        'group': str(data.get('group') or ''),
        'created_at': str(data.get('created_at') or ''),
        'updated_at': str(data.get('updated_at') or ''),
    }


def _clamp_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def normalize_style(raw: Any) -> Dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    style = default_style()
    for key in ('bg', 'fg', 'accent', 'tip', 'font_family'):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            style[key] = value.strip()
    style['font_size'] = _clamp_int(data.get('font_size'), style['font_size'], 9, 40)
    return style


def normalize_window(raw: Any) -> Dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    return {
        'width': _clamp_int(data.get('width'), _DEFAULT_WINDOW['width'], 240, 1600),
        'height': _clamp_int(data.get('height'), _DEFAULT_WINDOW['height'], 220, 1600),
        'always_on_top': bool(data.get('always_on_top', False)),
    }


def normalize_source(raw: Any) -> Dict[str, Any]:
    return dict(raw) if isinstance(raw, dict) else {}


def build_document(note: Any, style: Any = None, window: Any = None,
                   source: Any = None) -> Dict[str, Any]:
    """构造一份全新的卡片文档（导出/另存为使用）"""
    note_data = normalize_note(note)
    source_data = normalize_source(source)
    source_data.setdefault('app', APP_DISPLAY_NAME)
    source_data.setdefault('version', APP_VERSION)
    source_data.setdefault('exported_at', datetime.now().isoformat(timespec='seconds'))
    return {
        'format': FORMAT_NAME,
        'version': FORMAT_VERSION,
        'note': note_data,
        'style': normalize_style(style),
        'window': normalize_window(window),
        'source': source_data,
    }


def serialize_document(doc: Dict[str, Any]) -> str:
    return json.dumps(doc, ensure_ascii=False, indent=2) + '\n'


def merge_for_save(original_doc: Any, note: Any, style: Any = None,
                   window: Any = None) -> Dict[str, Any]:
    """在原文档基础上写回已知字段，保留全部未知字段"""
    doc = dict(original_doc) if isinstance(original_doc, dict) else {}
    doc['format'] = FORMAT_NAME
    doc['version'] = FORMAT_VERSION

    sections = (
        ('note', normalize_note(note)),
        ('style', normalize_style(style)),
        ('window', normalize_window(window)),
    )
    for name, values in sections:
        current = doc.get(name)
        current = dict(current) if isinstance(current, dict) else {}
        current.update(values)
        doc[name] = current
    if not isinstance(doc.get('source'), dict):
        doc['source'] = {}
    return doc


def _plain_note(text: str) -> Dict[str, Any]:
    return normalize_note({'title': derive_title(text), 'content': text,
                           'created_at': '', 'updated_at': ''})


def parse_text(text: str) -> Dict[str, Any]:
    """解析卡片文本，返回带 mode（editable/readonly）的结果"""
    result: Dict[str, Any] = {
        'ok': False,
        'mode': 'readonly',
        'reason': '',
        'error': '',
        'doc': None,
        'note': _plain_note(text),
        'style': default_style(),
        'window': default_window(),
        'source': {},
        'text': text,
    }
    raw = text.lstrip('\ufeff') if isinstance(text, str) else ''
    try:
        doc = json.loads(raw)
    except (ValueError, TypeError):
        result['reason'] = READONLY_INVALID_JSON
        result['error'] = _READONLY_MESSAGES[READONLY_INVALID_JSON]
        return result

    if not isinstance(doc, dict) or str(doc.get('format') or '').lower() != FORMAT_NAME:
        result['reason'] = READONLY_MISSING_FORMAT
        result['error'] = _READONLY_MESSAGES[READONLY_MISSING_FORMAT]
        result['doc'] = doc if isinstance(doc, dict) else None
        result['text'] = text
        return result

    result['doc'] = doc
    result['note'] = normalize_note(doc.get('note'))
    result['style'] = normalize_style(doc.get('style'))
    result['window'] = normalize_window(doc.get('window'))
    result['source'] = normalize_source(doc.get('source'))
    result['text'] = result['note'].get('content') or ''

    try:
        version = int(doc.get('version', FORMAT_VERSION))
    except (TypeError, ValueError):
        version = FORMAT_VERSION
    if version > FORMAT_VERSION:
        result['reason'] = READONLY_UNSUPPORTED_VERSION
        result['error'] = _READONLY_MESSAGES[READONLY_UNSUPPORTED_VERSION]
        return result

    result['ok'] = True
    result['mode'] = 'editable'
    result['reason'] = ''
    result['error'] = ''
    return result


def read_file(path: str) -> Dict[str, Any]:
    """读取 .cardnotes；文件不存在或不可读时返回 ok=False"""
    try:
        with open(path, 'rb') as f:
            data = f.read()
    except OSError as e:
        return {'ok': False, 'mode': 'readonly', 'reason': 'io_error',
                'error': f'无法读取文件: {e}', 'doc': None,
                'note': normalize_note({}), 'style': default_style(),
                'window': default_window(), 'source': {}, 'text': ''}

    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = data.decode('utf-8', errors='replace')
        result = parse_text(text)
        result['ok'] = False
        result['mode'] = 'readonly'
        result['reason'] = READONLY_BAD_ENCODING
        result['error'] = _READONLY_MESSAGES[READONLY_BAD_ENCODING]
        result['text'] = text
        return result
    result = parse_text(text)
    result['path'] = os.path.abspath(path)
    return result


def _atomic_write(path: str, data: bytes) -> None:
    """同目录临时文件 + os.replace，避免写一半损坏原文件"""
    directory = os.path.dirname(os.path.abspath(path)) or '.'
    fd, tmp_path = tempfile.mkstemp(prefix='.cardnotes-', suffix='.tmp', dir=directory)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    finally:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass


def write_if_changed(path: str, text: str) -> Dict[str, Any]:
    """原子写入；内容与现有文件一致时直接跳过，返回 changed=False"""
    try:
        data = text.encode('utf-8')
    except UnicodeEncodeError as e:
        return {'success': False, 'changed': False, 'error': f'内容无法编码: {e}'}
    try:
        with open(path, 'rb') as f:
            if f.read() == data:
                return {'success': True, 'changed': False, 'path': path}
    except FileNotFoundError:
        pass
    except OSError:
        # 读不了旧文件就照常尝试写入，让真正的写入错误暴露出来
        pass
    try:
        _atomic_write(path, data)
        return {'success': True, 'changed': True, 'path': path}
    except OSError as e:
        return {'success': False, 'changed': False, 'error': f'写入失败: {e}'}


def note_matches(left: Any, right: Any) -> bool:
    """比较会触发写盘的可编辑字段（忽略时间戳）"""
    a = normalize_note(left)
    b = normalize_note(right)
    for key in ('id', 'title', 'content', 'color', 'group', 'created_at'):
        if a.get(key) != b.get(key):
            return False
    return True


def save_file(path: str, note: Any, style: Any, window: Any,
              original: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """保存到可编辑的 .cardnotes；调用方需先确认原文件不是只读状态"""
    original_doc = original.get('doc') if isinstance(original, dict) else None
    updated_note = normalize_note(note)
    updated_note['updated_at'] = datetime.now().isoformat(timespec='seconds')
    doc = merge_for_save(original_doc, updated_note, style, window)
    result = write_if_changed(path, serialize_document(doc))
    result['note'] = updated_note
    result['doc'] = doc
    return result
