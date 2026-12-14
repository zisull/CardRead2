"""书架与书籍操作 Mixin

提供书籍列表、封面、统计、导入、删除、重命名等接口。
"""
import base64
import hashlib
import json
import mimetypes
import os
import re
import shutil
import sys
import threading
import zipfile
from contextlib import suppress
from pathlib import Path
from typing import Any, Dict, List, Optional

from loguru import logger

from src.config import (
    CBZ_EXTENSIONS, COVER_EXTENSIONS, DOCX_EXTENSIONS, EPUB_EXTENSIONS,
    FB2_EXTENSIONS, HTML_EXTENSIONS, MARKDOWN_EXTENSIONS, MOBI_EXTENSIONS,
    PDF_EXTENSIONS, RTF_EXTENSIONS, SUPPORTED_EXTENSIONS, TEXT_EXTENSIONS,
)
from src.web.api_helpers import (
    _MAX_IMPORT_SIZE, _MAX_IMAGE_SIZE, _MAX_IMAGE_DATA_URL_SIZE,
    _get_cover_char, _get_pinyin_initials, _get_pinyin_full, _validate_book_name,
)
from src.core.base_chapter_parser import prune_cache_dir, prune_page_cache
from src.utils.decorators import handle_api_error


def _ext_pattern(extensions) -> str:
    """把扩展名集合转成 Windows 文件对话框的通配符串"""
    return ';'.join('*' + ext for ext in sorted(extensions))


class BooksMixin:
    """书架与书籍操作"""

    # ── 书架列表 ──

    def _invalidate_books_cache(self) -> None:
        self._books_cache_dirty = True
        self._cached_stats_from_books = None

    def _prune_parse_cache(self, allow_empty: bool = False) -> None:
        """回收书架上已不存在书籍的章节解析缓存

        缓存文件名派生源文件绝对路径，删书/改名后旧文件再也不会被命中，
        不加回收的话 cache 目录只增不减。

        Args:
            allow_empty: 书架为空时是否仍然清空整个缓存目录。默认不清空，
                避免把「书架暂时读不出来」误判成「一本书都没有」而全删。
        """
        try:
            paths = [b.file_path for b in self._book_manager.get_all_books_list()]
            if not paths and not allow_empty:
                return
            removed = prune_cache_dir(self._dirs.get('cache'), paths)
            removed += prune_page_cache(self._dirs.get('cache'), paths)
            if removed:
                logger.info(f"已清理解析与页面缓存 {removed} 项")
        except Exception as e:
            logger.warning(f"清理解析缓存失败: {e}")

    def get_books(self) -> List[Dict[str, Any]]:
        if not self._books_cache_dirty and self._books_cache is not None:
            return self._books_cache
        books = self._get_all_books()
        result, skipped_no_file, stats = self._serialize_books(books)
        self._books_cache = result
        self._books_cache_dirty = False
        self._cached_stats_from_books = stats
        logger.debug(f"返回 {len(result)} 本书 (书架共 {len(books)} 本, 跳过: {skipped_no_file})")
        return result

    def _get_all_books(self) -> list:
        books = self._book_manager.get_all_books_list()
        if not books:
            try:
                new_count = self._book_manager.scan_books_directory()
                if new_count > 0:
                    self._save_immediate()
                    books = self._book_manager.get_all_books_list()
            except Exception as e:
                logger.error(f"兜底扫描失败: {e}")
        return books

    def _serialize_books(self, books: list) -> tuple:
        result = []
        skipped_no_file = 0
        stats_total_chapters = 0
        stats_word_count_sum = 0
        stats_total_progress = 0
        stats_books_with_progress = 0
        # 一次取全量进度，替代每本书两次 get_progress 查询（书架 N 本 → 2N 次查询）
        all_progress = self._data_store.get_all_progress()
        # 标签同理：一次取全量映射，避免逐本查询
        tags_map = self._data_store.get_book_tags_map()
        for book in books:
            try:
                if not book.file_exists():
                    skipped_no_file += 1
                    logger.debug(f"跳过文件不存在: {book.name} -> {book.file_path}")
                    continue
                progress_data = all_progress.get(book.name)
                book_info = self._serialize_single_book(
                    book, progress_data, tags_map.get(book.name, []))
                if book_info:
                    result.append(book_info)
                    stats_total_chapters += book_info.get('chapters', 0)
                    stats_word_count_sum += book_info.get('word_count', 0)
                    # 累计进度百分比，避免 get_stats 重复遍历计算
                    total_chapters = book.total_chapters or 0
                    if total_chapters > 0 and progress_data:
                        chapter = progress_data.get('chapter', 0)
                        stats_total_progress += min(100, int((chapter + 1) / total_chapters * 100))
                        stats_books_with_progress += 1
            except Exception as e:
                logger.warning(f"序列化书籍失败 [{book.name}]: {e}")
                continue
        stats = {
            'total_books': len(books),
            'total_chapters': stats_total_chapters,
            'word_count_sum': stats_word_count_sum,
            'progress_percent': int(stats_total_progress / stats_books_with_progress) if stats_books_with_progress > 0 else 0,
        }
        return result, skipped_no_file, stats

    def _serialize_single_book(self, book, progress_data: Optional[Dict[str, Any]],
                               tags: Optional[List[Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
        has_progress = progress_data is not None
        word_count = book.word_count or 0
        if word_count >= 10000:
            word_count_text = f"{word_count / 10000:.1f}万"
        elif word_count >= 1000:
            word_count_text = f"{word_count / 1000:.1f}千"
        else:
            word_count_text = str(word_count)
        total_chapters = book.total_chapters or 0
        if has_progress and total_chapters > 0:
            chapter = progress_data.get('chapter', 0)
            percent = min(100, int((chapter + 1) / total_chapters * 100))
            progress_text = f"{percent}%"
        else:
            progress_text = "未读"
        display_name = book.get_display_name()
        status, status_label = self._resolve_reading_status(book, progress_data, progress_text)
        return {
            'name': book.name,
            'display_name': display_name,
            'cover_char': _get_cover_char(display_name),
            'cover': self._get_custom_cover_data_url(book.custom_cover),
            'pinyin_initials': _get_pinyin_initials(display_name),
            'pinyin_full': _get_pinyin_full(display_name),
            'chapters': total_chapters,
            'size': book.get_display_size(),
            'word_count': word_count,
            'word_count_text': word_count_text,
            'progress': progress_text,
            'file_path': book.file_path,
            'format': os.path.splitext(book.file_path)[1].upper().lstrip('.') or 'TXT',
            'last_read': progress_data.get('last_read', '') if has_progress else '',
            'author': book.author or '',
            'description': book.description or '',
            'is_favorite': bool(book.is_favorite),
            'reading_status': book.reading_status or 'auto',
            'status': status,
            'status_label': status_label,
            'tags': tags or [],
            'tag_ids': [tag['id'] for tag in (tags or [])],
        }

    _STATUS_LABELS = {
        'unread': '未读',
        'reading': '阅读中',
        'finished': '已读',
    }

    def _resolve_reading_status(self, book, progress_data: Optional[Dict[str, Any]],
                                progress_text: str) -> tuple:
        """计算生效阅读状态

        手动状态优先；「auto」时跟随进度：无进度=未读，进度 100%=已读，其余=阅读中。
        这样既允许用户手动纠正状态，又不会让旧数据在升级后全部变成未读。
        """
        manual = (book.reading_status or 'auto').strip()
        if manual in self._STATUS_LABELS:
            return manual, self._STATUS_LABELS[manual]
        percent = 0
        try:
            percent = int(str(progress_text).rstrip('%'))
        except (TypeError, ValueError):
            percent = 0
        if not progress_data:
            return 'unread', self._STATUS_LABELS['unread']
        if percent >= 100:
            return 'finished', self._STATUS_LABELS['finished']
        return 'reading', self._STATUS_LABELS['reading']

    # ── 自定义封面 ──

    def _covers_dir(self) -> str:
        path = os.path.join(self._dirs['imgs'], 'covers')
        os.makedirs(path, exist_ok=True)
        return path

    def _get_custom_cover_data_url(self, cover_path: str) -> str:
        """读取自定义封面并转 data URL，按路径 + mtime 缓存"""
        if not cover_path:
            return ''
        try:
            mtime = os.path.getmtime(cover_path)
        except OSError:
            return ''
        cached = self._custom_cover_cache.get(cover_path)
        if cached and cached[0] == mtime:
            return cached[1]
        data_url = self.get_image_data_url(cover_path)
        if not data_url:
            return ''
        self._custom_cover_cache[cover_path] = (mtime, data_url)
        return data_url

    def _delete_custom_cover_file(self, cover_path: str) -> None:
        """只允许删除 covers 目录内的自定义封面，避免误删用户图片

        自定义封面按内容哈希命名，同一张图可能被多本书共用；仍有引用时保留文件。
        """
        if not cover_path:
            return
        covers_dir = os.path.realpath(self._covers_dir())
        target = os.path.realpath(cover_path)
        if not target.startswith(covers_dir + os.sep):
            return
        target_key = os.path.normcase(target)
        try:
            for book in self._book_manager.get_all_books_list():
                other = getattr(book, 'custom_cover', '') or ''
                if other and os.path.normcase(os.path.realpath(other)) == target_key:
                    return
        except Exception as e:
            logger.warning(f"检查封面引用失败，保留文件 {cover_path}: {e}")
            return
        with suppress(OSError):
            os.remove(target)
        self._custom_cover_cache.pop(cover_path, None)

    # ── 封面 ──

    def get_book_cover(self, book_name: str) -> Dict[str, Any]:
        try:
            book = self._book_manager.get_book(book_name)
            # 自定义封面优先于 EPUB 内嵌封面，保证书库与阅读器看到的是同一张图
            if book and book.custom_cover:
                custom = self._get_custom_cover_data_url(book.custom_cover)
                if custom:
                    return {'success': True, 'cover': custom}
            if book_name in self._cover_cache:
                cached = self._cover_cache[book_name]
                return {'success': bool(cached), 'cover': cached}
            with self._engines_lock:
                if book_name in self._reading_engines:
                    engine = self._reading_engines[book_name]
                    cover_data = engine.chapter_parser.get_cover_data()
                    self._cover_cache[book_name] = cover_data or ''
                    if cover_data:
                        return {'success': True, 'cover': cover_data}
            if not book or not book.file_exists():
                self._cover_cache[book_name] = ''
                return {'success': False, 'cover': ''}
            if Path(book.file_path).suffix.lower() not in COVER_EXTENSIONS:
                self._cover_cache[book_name] = ''
                return {'success': False, 'cover': ''}
            from src.parsers.registry import get_registry
            for parser in get_registry():
                if hasattr(parser, 'get_cover_image') and parser.supports(book.file_path):
                    try:
                        cover_data = parser.get_cover_image(book.file_path)
                        if cover_data:
                            self._cover_cache[book_name] = cover_data
                            return {'success': True, 'cover': cover_data}
                    except Exception as e:
                        logger.warning(f"EpubParser.get_cover_image 失败: {e}")
                    break
            with zipfile.ZipFile(book.file_path, 'r') as zf:
                candidates = []
                for entry in zf.namelist():
                    el = entry.lower()
                    if el.endswith(('.jpg', '.jpeg', '.png', '.webp', '.gif')):
                        candidates.append(entry)
                for entry in candidates:
                    el = entry.lower()
                    if 'cover' in el or 'title' in el:
                        img_data = zf.read(entry)
                        if img_data and len(img_data) < _MAX_IMAGE_SIZE:
                            mime = mimetypes.guess_type(el)[0] or 'image/jpeg'
                            b64 = base64.b64encode(img_data).decode('ascii')
                            cover = f'data:{mime};base64,{b64}'
                            self._cover_cache[book_name] = cover
                            return {'success': True, 'cover': cover}
                for entry in candidates:
                    img_data = zf.read(entry)
                    if img_data and len(img_data) < _MAX_IMAGE_SIZE:
                        mime = mimetypes.guess_type(entry.lower())[0] or 'image/jpeg'
                        b64 = base64.b64encode(img_data).decode('ascii')
                        cover = f'data:{mime};base64,{b64}'
                        self._cover_cache[book_name] = cover
                        return {'success': True, 'cover': cover}
            self._cover_cache[book_name] = ''
            return {'success': False, 'cover': ''}
        except (OSError, KeyError, zipfile.BadZipFile):
            # FB2/HTML 等非压缩包格式在兜底的 zip 分支会抛 BadZipFile，
            # 没有封面只应返回失败，不能让异常穿透到前端
            return {'success': False, 'cover': ''}

    # ── 统计 ──

    @handle_api_error(
        default_return={'total_books': 0, 'total_chapters': 0, 'reading_time': '0秒', 'progress_percent': 0, 'last_read_book': None, 'last_read_time': ''},
        error_message="获取统计数据失败"
    )
    def get_stats(self) -> Dict[str, Any]:
        if self._cached_stats_from_books is not None:
            total_books = self._cached_stats_from_books['total_books']
            total_chapters = self._cached_stats_from_books['total_chapters']
            progress_percent = self._cached_stats_from_books.get('progress_percent', 0)
        else:
            books = self._book_manager.get_all_books_list()
            total_books = len(books)
            # 单次遍历 + 一次性批量取进度，避免每本书两次 file_exists 与一次 get_progress
            all_progress = self._data_store.get_all_progress()
            total_chapters = 0
            total_progress = 0
            books_with_progress = 0
            for book in books:
                try:
                    if not book.file_exists():
                        continue
                    book_chapters = book.total_chapters or 0
                    total_chapters += book_chapters
                    if book_chapters > 0:
                        progress_data = all_progress.get(book.name)
                        if progress_data:
                            chapter = progress_data.get('chapter', 0)
                            total_progress += min(100, int((chapter + 1) / book_chapters * 100))
                            books_with_progress += 1
                except Exception:
                    continue
            progress_percent = int(total_progress / books_with_progress) if books_with_progress > 0 else 0
        reading_time_display = self._data_store.get_reading_time_display()
        last_read_book = self._data_store.get_last_read_book()
        last_read_time = ''
        if last_read_book:
            progress_data = self._data_store.get_progress(last_read_book)
            if progress_data and progress_data.get('last_read'):
                try:
                    from datetime import datetime
                    dt = datetime.fromisoformat(progress_data['last_read'])
                    last_read_time = dt.strftime('%m-%d %H:%M')
                except (ValueError, TypeError):
                    last_read_time = progress_data['last_read']
        return {
            'total_books': total_books,
            'total_chapters': total_chapters,
            'reading_time': reading_time_display,
            'progress_percent': progress_percent,
            'last_read_book': last_read_book,
            'last_read_time': last_read_time,
        }

    @handle_api_error(
        default_return={'books': [], 'stats': {'total_books': 0, 'total_chapters': 0, 'reading_time': '0秒', 'progress_percent': 0, 'last_read_book': None, 'last_read_time': ''}},
        error_message="获取仪表盘数据失败"
    )
    def get_dashboard_data(self) -> Dict[str, Any]:
        books_list = self.get_books()
        stats = self.get_stats()
        return {'books': books_list, 'stats': stats}

    # ── 文件对话框 ──

    @handle_api_error(default_return=[], error_message="文件对话框错误")
    def open_file_dialog(self) -> List[str]:
        import webview
        result = self._window.create_file_dialog(
            webview.FileDialog.OPEN,
            allow_multiple=True,
            file_types=(
                f'支持格式 ({_ext_pattern(SUPPORTED_EXTENSIONS)})',
                f'文本文件 ({_ext_pattern(TEXT_EXTENSIONS)})',
                f'Markdown ({_ext_pattern(MARKDOWN_EXTENSIONS)})',
                f'EPUB ({_ext_pattern(EPUB_EXTENSIONS)})',
                f'MOBI ({_ext_pattern(MOBI_EXTENSIONS)})',
                f'PDF ({_ext_pattern(PDF_EXTENSIONS)})',
                f'DOCX ({_ext_pattern(DOCX_EXTENSIONS)})',
                f'HTML ({_ext_pattern(HTML_EXTENSIONS)})',
                f'FB2 ({_ext_pattern(FB2_EXTENSIONS)})',
                f'CBZ 漫画 ({_ext_pattern(CBZ_EXTENSIONS)})',
                f'RTF ({_ext_pattern(RTF_EXTENSIONS)})',
                '所有文件 (*.*)',
            ),
        )
        if not result:
            return []
        return list(result) if isinstance(result, (list, tuple)) else [result]

    def open_image_dialog(self, target: str = 'background') -> Dict[str, Any]:
        try:
            import hashlib
            import webview
            result = self._window.create_file_dialog(
                webview.FileDialog.OPEN,
                file_types=(
                    '图片文件 (*.png;*.jpg;*.jpeg;*.gif;*.bmp;*.webp)',
                    '所有文件 (*.*)',
                ),
            )
            if not result:
                return {'success': False, 'cancelled': True}
            source = result if isinstance(result, str) else result[0]
            if not os.path.isfile(source):
                return {'success': False, 'error': '图片文件不存在'}
            size = os.path.getsize(source)
            if size > _MAX_IMAGE_DATA_URL_SIZE:
                return {'success': False, 'error': '图片不能超过10MB'}
            extension = Path(source).suffix.lower()
            if extension not in {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp'}:
                return {'success': False, 'error': '不支持的图片格式'}
            safe_target = target if target in {'home', 'reader', 'notes'} else 'background'
            digest = hashlib.sha256(Path(source).read_bytes()).hexdigest()[:16]
            os.makedirs(self._dirs['imgs'], exist_ok=True)
            destination = os.path.join(self._dirs['imgs'], f'{safe_target}_{digest}{extension}')
            if os.path.abspath(source) != os.path.abspath(destination):
                shutil.copy2(source, destination)
            data_url = self.get_image_data_url(destination)
            if not data_url:
                with suppress(OSError):
                    if os.path.abspath(source) != os.path.abspath(destination):
                        os.remove(destination)
                return {'success': False, 'error': '图片读取失败'}
            return {'success': True, 'path': destination, 'data_url': data_url}
        except Exception as e:
            logger.error(f"图片对话框错误: {e}")
            return {'success': False, 'error': '选择图片失败'}

    def get_image_data_url(self, file_path: str) -> Optional[str]:
        try:
            if not os.path.isfile(file_path):
                return None
            if os.path.getsize(file_path) > _MAX_IMAGE_DATA_URL_SIZE:
                return None
            mime = mimetypes.guess_type(file_path)[0] or 'image/png'
            with open(file_path, 'rb') as f:
                data = base64.b64encode(f.read()).decode('utf-8')
            return f'data:{mime};base64,{data}'
        except Exception as e:
            logger.error(f"读取图片失败: {e}")
            return None

    # ── 书籍操作 ──

    def import_books(self, file_paths: List[str]) -> Dict[str, Any]:
        logger.info(f"导入 {len(file_paths)} 个文件")
        added_count = 0
        errors = []
        skipped = []
        for file_path in file_paths:
            try:
                if os.path.isfile(file_path):
                    file_size = os.path.getsize(file_path)
                    if file_size > _MAX_IMPORT_SIZE:
                        errors.append(f"{os.path.basename(file_path)}: 文件过大（{file_size // 1024 // 1024}MB），限制200MB")
                        continue
                    book_name = Path(file_path).stem
                    if self._book_manager.has_book(book_name):
                        skipped.append(os.path.basename(file_path))
                        errors.append(f"{os.path.basename(file_path)}: 书籍已存在（同名）")
                        continue
                    book = self._book_manager.import_book(file_path)
                    if book:
                        added_count += 1
                    else:
                        errors.append(f"{os.path.basename(file_path)}: 解析失败，格式可能不支持")
                else:
                    errors.append(f"{os.path.basename(file_path)}: 文件不存在")
            except UnicodeDecodeError:
                errors.append(f"{os.path.basename(file_path)}: 编码识别失败")
            except OSError as e:
                errors.append(f"{os.path.basename(file_path)}: {str(e)}")
            except Exception as e:
                logger.error(f"导入书籍异常 [{file_path}]: {type(e).__name__}: {e}")
                errors.append(f"{os.path.basename(file_path)}: 导入异常 {type(e).__name__}")
        if added_count > 0:
            self._save_immediate()
            self._invalidate_books_cache()
        return {'added': added_count, 'total': len(file_paths), 'errors': errors, 'skipped': skipped}

    def import_books_async(self, file_paths: List[str]) -> Dict[str, Any]:
        import uuid as _uuid
        task_id = str(_uuid.uuid4())[:8]

        def _do_import():
            try:
                result = self.import_books(file_paths)
                logger.info(f"异步导入完成 [{task_id}]: {result}")
                if self._window:
                    try:
                        self._window.evaluate_js(f"window.onImportComplete && window.onImportComplete('{task_id}', {json.dumps(result)})")
                    except Exception:
                        pass
            except Exception as e:
                logger.error(f"异步导入失败 [{task_id}]: {e}")

        threading.Thread(target=_do_import, daemon=True).start()
        return {'task_id': task_id, 'status': 'started', 'total': len(file_paths)}

    def import_book_from_content(self, filename: str, content_base64: str) -> Dict[str, Any]:
        try:
            if not _validate_book_name(Path(filename).stem):
                return {'added': 0, 'errors': [f"{filename}: 无效的文件名"], 'skipped': []}
            raw = base64.b64decode(content_base64)
            if len(raw) > _MAX_IMPORT_SIZE:
                return {'added': 0, 'errors': [f"{filename}: 文件过大，限制200MB"], 'skipped': []}
            safe_name = Path(filename).stem
            ext = Path(filename).suffix.lower()
            if ext not in SUPPORTED_EXTENSIONS:
                return {'added': 0, 'errors': [f"{filename}: 不支持的格式"], 'skipped': []}
            if self._book_manager.has_book(safe_name):
                return {'added': 0, 'errors': [f"{filename}: 书籍已存在（同名）"], 'skipped': [filename]}
            
            # 使用 tempfile 创建临时文件，确保在函数结束时自动清理
            import tempfile
            with tempfile.NamedTemporaryFile(
                dir=self._dirs['books'],
                prefix='_drag_tmp_',
                suffix=ext,
                delete=False
            ) as tmp_file:
                tmp_path = tmp_file.name
                tmp_file.write(raw)
            
            try:
                book = self._book_manager.import_book(tmp_path, book_name_override=safe_name)
            finally:
                # 确保临时文件被删除
                if os.path.isfile(tmp_path):
                    with suppress(OSError):
                        os.remove(tmp_path)
            
            if book:
                self._save_immediate()
                self._invalidate_books_cache()
                return {'added': 1, 'errors': [], 'skipped': []}
            return {'added': 0, 'errors': [f"{filename}: 解析失败"], 'skipped': []}
        except Exception as e:
            logger.error(f"拖放导入失败: {e}")
            return {'added': 0, 'errors': [f"{filename}: {e}"], 'skipped': []}

    def delete_book(self, book_name: str) -> bool:
        try:
            if not _validate_book_name(book_name):
                return False
            with self._engines_lock:
                if book_name in self._reading_engines:
                    return False
            with self._windows_lock:
                if book_name in self._reader_windows:
                    with suppress(Exception):
                        self._reader_windows[book_name].destroy()
                        del self._reader_windows[book_name]
            book = self._book_manager.get_book(book_name)
            custom_cover = book.custom_cover if book else ''
            if book and book.file_exists():
                abs_books_dir = os.path.abspath(self._dirs['books'])
                abs_file_path = os.path.abspath(book.file_path)
                if not abs_file_path.startswith(abs_books_dir + os.sep):
                    logger.warning(f"拒绝删除书架目录外的文件: {book.file_path}")
                    return False
                with suppress(OSError):
                    os.remove(book.file_path)
            if self._book_manager.remove_book(book_name):
                # 书签与阅读进度已在 remove_book 的同一事务内级联删除
                self._cover_cache.pop(book_name, None)
                self._preview_cache.pop(book_name, None)
                self._delete_custom_cover_file(custom_cover)
                # 清理搜索索引，避免 DB 残留膨胀 + 搜索返回已删书籍的无效结果
                with suppress(Exception):
                    self._search_index.remove_book(book_name)
                self._prune_parse_cache()
                self._save_immediate()
                self._invalidate_books_cache()
                return True
            return False
        except Exception as e:
            logger.error(f"删除书籍失败: {e}")
            return False

    def clear_bookshelf(self) -> Dict[str, Any]:
        """清空整个书架：删除所有书籍文件 + 阅读进度 + 书签 + 搜索索引 + 解析缓存。

        Returns:
            {'success': bool, 'deleted_files': int, 'error': str}
        """
        try:
            # 1. 关闭所有阅读器窗口
            with self._windows_lock:
                for name, w in list(self._reader_windows.items()):
                    with suppress(Exception):
                        w.destroy()
                self._reader_windows.clear()

            # 2. 关闭所有阅读引擎，释放资源
            with self._engines_lock:
                engine_names = list(self._reading_engines.keys())
            for book_name in engine_names:
                with suppress(Exception):
                    engine = self._reading_engines.get(book_name)
                    if engine:
                        engine.chapter_parser.clear()
                with self._engines_lock:
                    self._reading_engines.pop(book_name, None)
                with suppress(Exception):
                    self._data_store.stop_reading_session(book_name)
            self._current_book = None

            # 3. 清空书籍物理文件 + books 表（书签与阅读进度在同一事务内级联删除）
            deleted_files = self._book_manager.clear_all_books(delete_files=True)

            # 4. 清空封面/预览缓存 + 章节解析缓存
            with suppress(Exception):
                self._cover_cache.clear()
                self._preview_cache.clear()
            with suppress(Exception):
                self._custom_cover_cache.clear()
                shutil.rmtree(self._covers_dir(), ignore_errors=True)
            self._prune_parse_cache(allow_empty=True)

            # 5. 清空搜索索引（DELETE 不回收页，VACUUM 才能把 DB 还给磁盘）
            with suppress(Exception):
                self._search_index.clear_all()
                self._search_index.vacuum()

            # 6. 保存并失效书架缓存
            self._save_immediate()
            self._invalidate_books_cache()

            logger.info(f"书架已清空，删除物理文件 {deleted_files} 个")
            return {'success': True, 'deleted_files': deleted_files}
        except Exception as e:
            logger.error(f"清空书架失败: {e}")
            return {'success': False, 'deleted_files': 0, 'error': str(e)}

    def rename_book(self, old_name: str, new_name: str) -> Dict[str, Any]:
        try:
            if not _validate_book_name(old_name):
                return {'success': False, 'error': '无效的原书名'}
            if not new_name or not new_name.strip():
                return {'success': False, 'error': '新书名不能为空'}
            if len(new_name.strip()) > 100:
                return {'success': False, 'error': '新书名不能超过100个字符'}
            with self._engines_lock:
                if old_name in self._reading_engines:
                    return {'success': False, 'error': '书籍正在阅读中，无法重命名'}
            renamed = self._book_manager.rename_book(old_name, new_name)
            if renamed:
                # 书签与阅读进度已在 rename_book 的同一事务内迁移；
                # 后续内存结构必须以「实际生效书名」为键，而非用户原始输入（非法字符会被清洗）
                with self._windows_lock:
                    if old_name in self._reader_windows:
                        self._reader_windows[renamed] = self._reader_windows.pop(old_name)
                if old_name in self._preview_cache:
                    self._preview_cache[renamed] = self._preview_cache.pop(old_name)
                if old_name in self._cover_cache:
                    self._cover_cache[renamed] = self._cover_cache.pop(old_name)
                # 删除旧书名的搜索索引（FTS5 不支持 UPDATE 文档），新书名打开时自动重建
                with suppress(Exception):
                    self._search_index.remove_book(old_name)
                # 源路径变了，旧路径的解析缓存永远不会再命中
                self._prune_parse_cache()
                self._save_immediate()
                self._invalidate_books_cache()
                return {'success': True, 'new_name': renamed}
            return {'success': False, 'error': '重命名失败，名称可能已存在'}
        except Exception as e:
            logger.error(f"重命名书籍失败: {e}")
            return {'success': False, 'error': str(e)}

    def set_display_name(self, book_name: str, new_display_name: str) -> Dict[str, Any]:
        try:
            if not _validate_book_name(book_name):
                return {'success': False, 'error': '无效的书名'}
            if not new_display_name or not new_display_name.strip():
                return {'success': False, 'error': '显示名称不能为空'}
            if len(new_display_name) > 100:
                return {'success': False, 'error': '显示名称不能超过100个字符'}
            book = self._book_manager.get_book(book_name)
            if not book:
                return {'success': False, 'error': '书籍不存在'}
            clean_name = new_display_name.strip()
            if self._data_store.update_book(book_name, {'display_name': clean_name}):
                self._invalidate_books_cache()
                return {'success': True}
            return {'success': False, 'error': '更新失败'}
        except Exception as e:
            logger.error(f"设置显示名称失败: {e}")
            return {'success': False, 'error': str(e)}

    def open_book_directory(self, book_name: str) -> bool:
        try:
            book = self._book_manager.get_book(book_name)
            if book and book.file_exists():
                import subprocess
                normalized = os.path.normpath(book.file_path)
                if sys.platform == 'win32':
                    subprocess.Popen(['explorer', '/select,', normalized])
                elif sys.platform == 'darwin':
                    subprocess.Popen(['open', '-R', normalized])
                else:
                    subprocess.Popen(['xdg-open', os.path.dirname(normalized)])
                return True
            return False
        except Exception as e:
            logger.error(f"打开目录失败: {e}")
            return False

    # ── 书库增强：标签 / 收藏 / 阅读状态 / 元数据 / 封面 ──

    _COVER_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp'}
    _READING_STATUSES = {'auto', 'unread', 'reading', 'finished'}

    def _invalidate_book_caches(self, book_name: Optional[str] = None) -> None:
        """书籍展示数据变化后失效书架缓存；指定书名时一并失效封面/预览缓存"""
        self._invalidate_books_cache()
        if book_name:
            self._cover_cache.pop(book_name, None)
            self._preview_cache.pop(book_name, None)

    def get_tags(self) -> List[Dict[str, Any]]:
        return self._data_store.get_tags()

    def create_tag(self, name: str, color: str = '') -> Dict[str, Any]:
        tag_name = (name or '').strip()
        if not tag_name:
            return {'success': False, 'error': '标签名不能为空'}
        if len(tag_name) > 30:
            return {'success': False, 'error': '标签名不能超过30个字符'}
        if color and not re.match(r'^#[0-9a-fA-F]{6}$', color):
            color = ''
        tag = self._data_store.create_tag(tag_name, color)
        if not tag:
            return {'success': False, 'error': '标签已存在或创建失败'}
        return {'success': True, 'tag': tag}

    def update_tag(self, tag_id: int, name: str, color: str = '') -> Dict[str, Any]:
        tag_name = (name or '').strip()
        if not tag_name:
            return {'success': False, 'error': '标签名不能为空'}
        if len(tag_name) > 30:
            return {'success': False, 'error': '标签名不能超过30个字符'}
        if color and not re.match(r'^#[0-9a-fA-F]{6}$', color):
            color = ''
        if not self._data_store.update_tag(tag_id, tag_name, color):
            return {'success': False, 'error': '标签不存在或名称重复'}
        self._invalidate_books_cache()
        return {'success': True}

    def delete_tag(self, tag_id: int) -> Dict[str, Any]:
        if not self._data_store.delete_tag(tag_id):
            return {'success': False, 'error': '标签不存在'}
        self._invalidate_books_cache()
        return {'success': True}

    def set_book_tags(self, book_name: str, tag_ids: List[int]) -> Dict[str, Any]:
        if not self._book_manager.has_book(book_name):
            return {'success': False, 'error': '书籍不存在'}
        if not self._data_store.set_book_tags(book_name, tag_ids or []):
            return {'success': False, 'error': '保存标签失败'}
        self._invalidate_book_caches(book_name)
        return {'success': True}

    def set_book_favorite(self, book_name: str, favorite: bool) -> Dict[str, Any]:
        if not self._book_manager.has_book(book_name):
            return {'success': False, 'error': '书籍不存在'}
        if not self._data_store.update_book(book_name, {'is_favorite': 1 if favorite else 0}):
            return {'success': False, 'error': '更新收藏失败'}
        self._invalidate_book_caches(book_name)
        return {'success': True, 'is_favorite': bool(favorite)}

    def set_reading_status(self, book_name: str, status: str) -> Dict[str, Any]:
        if status not in self._READING_STATUSES:
            return {'success': False, 'error': '无效的阅读状态'}
        if not self._book_manager.has_book(book_name):
            return {'success': False, 'error': '书籍不存在'}
        if not self._data_store.update_book(book_name, {'reading_status': status}):
            return {'success': False, 'error': '更新阅读状态失败'}
        self._invalidate_book_caches(book_name)
        return {'success': True}

    def update_book_metadata(self, book_name: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        """编辑显示名、作者与简介；空显示名表示回退到文件名"""
        if not self._book_manager.has_book(book_name):
            return {'success': False, 'error': '书籍不存在'}
        if not isinstance(updates, dict):
            return {'success': False, 'error': '参数错误'}

        clean: Dict[str, Any] = {}
        if 'display_name' in updates:
            display_name = str(updates.get('display_name') or '').strip()
            if len(display_name) > 100:
                return {'success': False, 'error': '显示名称不能超过100个字符'}
            clean['display_name'] = display_name or None
        if 'author' in updates:
            author = str(updates.get('author') or '').strip()
            if len(author) > 100:
                return {'success': False, 'error': '作者不能超过100个字符'}
            clean['author'] = author
        if 'description' in updates:
            description = str(updates.get('description') or '').strip()
            if len(description) > 2000:
                return {'success': False, 'error': '简介不能超过2000个字符'}
            clean['description'] = description
        if not clean:
            return {'success': False, 'error': '没有可保存的字段'}
        if not self._data_store.update_book(book_name, clean):
            return {'success': False, 'error': '保存失败'}
        self._invalidate_book_caches(book_name)
        return {'success': True}

    def set_book_cover(self, book_name: str, content_base64: str,
                       filename: str = '') -> Dict[str, Any]:
        """保存前端 FileReader 传来的自定义封面"""
        book = self._book_manager.get_book(book_name)
        if not book:
            return {'success': False, 'error': '书籍不存在'}
        ext = Path(filename or '').suffix.lower()
        if ext not in self._COVER_EXTENSIONS:
            return {'success': False, 'error': '不支持的图片格式'}
        try:
            raw = base64.b64decode(content_base64 or '')
        except Exception:
            return {'success': False, 'error': '图片数据无效'}
        if not raw:
            return {'success': False, 'error': '图片数据为空'}
        if len(raw) > _MAX_IMAGE_SIZE:
            return {'success': False, 'error': '图片不能超过5MB'}
        digest = hashlib.sha256(raw).hexdigest()[:16]
        destination = os.path.join(self._covers_dir(), f'{digest}{ext}')
        try:
            if not os.path.isfile(destination):
                with open(destination, 'wb') as f:
                    f.write(raw)
        except OSError as e:
            logger.error(f"写入自定义封面失败: {e}")
            return {'success': False, 'error': '保存封面失败'}

        old_cover = book.custom_cover
        if not self._data_store.update_book(book_name, {'custom_cover': destination}):
            return {'success': False, 'error': '保存封面失败'}
        if old_cover and old_cover != destination:
            self._delete_custom_cover_file(old_cover)
        self._invalidate_book_caches(book_name)
        return {'success': True, 'cover': self._get_custom_cover_data_url(destination),
                'path': destination}

    def clear_book_cover(self, book_name: str) -> Dict[str, Any]:
        book = self._book_manager.get_book(book_name)
        if not book:
            return {'success': False, 'error': '书籍不存在'}
        old_cover = book.custom_cover
        if not self._data_store.update_book(book_name, {'custom_cover': ''}):
            return {'success': False, 'error': '清除封面失败'}
        self._delete_custom_cover_file(old_cover)
        self._invalidate_book_caches(book_name)
        return {'success': True}

