"""划线批注 Mixin

一条批注的位置由「原文 + 该章内第几次出现」确定，不存字符偏移：
章节重新渲染、缓存重建或解析器细节调整都会让偏移错位，原文+序号更稳。
"""
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from loguru import logger

_ALLOWED_COLORS = {'yellow', 'green', 'blue', 'pink', 'orange'}
_MAX_QUOTE = 2000
_MAX_NOTE = 2000


class AnnotationsMixin:
    """划线与批注"""

    def get_annotations(self, book_name: str, chapter: Optional[int] = None) -> List[Dict[str, Any]]:
        try:
            return self._data_store.get_annotations(book_name, chapter)
        except Exception as e:
            logger.error(f"获取批注失败: {e}")
            return []

    def add_annotation(self, book_name: str, chapter: int, quote: str,
                       occurrence: int = 0, note: str = '',
                       color: str = 'yellow') -> Dict[str, Any]:
        quote = (quote or '').strip('\r\n')
        if not quote.strip():
            return {'success': False, 'error': '未选中文字'}
        if len(quote) > _MAX_QUOTE:
            return {'success': False, 'error': f'选区过长（上限 {_MAX_QUOTE} 字）'}
        if len(note or '') > _MAX_NOTE:
            return {'success': False, 'error': f'批注过长（上限 {_MAX_NOTE} 字）'}
        if color not in _ALLOWED_COLORS:
            color = 'yellow'
        try:
            chapter = max(0, int(chapter))
            occurrence = max(0, min(int(occurrence), 10000))
        except (TypeError, ValueError):
            return {'success': False, 'error': '章节或位置无效'}
        if not self._book_manager.get_book(book_name):
            return {'success': False, 'error': '书籍不存在'}

        annotation_id = self._data_store.add_annotation(
            book_name, chapter, quote, occurrence, note or '', color)
        if annotation_id is None:
            return {'success': False, 'error': '保存失败'}
        self._save_deferred()
        return {'success': True, 'id': annotation_id}

    def update_annotation(self, annotation_id: int, note: Optional[str] = None,
                          color: Optional[str] = None) -> Dict[str, Any]:
        if note is not None and len(note) > _MAX_NOTE:
            return {'success': False, 'error': f'批注过长（上限 {_MAX_NOTE} 字）'}
        if color is not None and color not in _ALLOWED_COLORS:
            return {'success': False, 'error': '颜色无效'}
        try:
            ok = self._data_store.update_annotation(int(annotation_id), note, color)
        except (TypeError, ValueError):
            return {'success': False, 'error': '批注 ID 无效'}
        if ok:
            self._save_deferred()
        return {'success': bool(ok)}

    def remove_annotation(self, annotation_id: int) -> Dict[str, Any]:
        try:
            ok = self._data_store.remove_annotation(int(annotation_id))
        except (TypeError, ValueError):
            return {'success': False, 'error': '批注 ID 无效'}
        if ok:
            self._save_deferred()
        return {'success': bool(ok)}

    def export_annotations(self, book_name: str) -> Dict[str, Any]:
        """把一本书的划线批注导出为 Markdown（写到下载目录）"""
        try:
            items = self._data_store.get_annotations(book_name) or []
            if not items:
                return {'success': False, 'error': '这本书还没有划线或批注'}
            book = self._book_manager.get_book(book_name)
            title = book.get_display_name() if book else book_name

            lines = [f'# {title} · 划线批注', '',
                     f'> 导出时间：{datetime.now().strftime("%Y-%m-%d %H:%M")}', '']
            current_chapter = None
            for item in items:
                chapter = int(item.get('chapter', 0))
                if chapter != current_chapter:
                    current_chapter = chapter
                    lines += ['', f'## 第 {chapter + 1} 章', '']
                quote = (item.get('quote') or '').strip()
                lines.append('> ' + quote.replace('\n', '\n> '))
                note = (item.get('note') or '').strip()
                if note:
                    lines.append('')
                    lines.append('**批注**：' + note.replace('\n', ' '))
                lines.append('')
                lines.append('---')

            content = '\n'.join(lines) + '\n'
            safe_title = re.sub(r'[\\/:*?"<>|]', '_', title)[:40] or '批注'
            base_dir = Path(os.path.expanduser('~/Downloads'))
            if not base_dir.exists():
                base_dir = Path.home()
            file_path = base_dir / f'{safe_title}-批注-{datetime.now():%Y%m%d}.md'
            index = 1
            while file_path.exists():
                file_path = base_dir / f'{safe_title}-批注-{datetime.now():%Y%m%d}_{index}.md'
                index += 1
            file_path.write_text(content, encoding='utf-8')
            return {'success': True, 'path': str(file_path)}
        except Exception as e:
            logger.error(f"导出批注失败: {e}")
            return {'success': False, 'error': str(e)}
