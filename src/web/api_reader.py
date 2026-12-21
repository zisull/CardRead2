"""阅读与书签 Mixin

提供打开书籍、章节导航、搜索、书签等接口。
"""
import json
import os
import re
import sys
import threading
from contextlib import suppress
from html import escape as html_escape, unescape as html_unescape
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from loguru import logger

from src.config import (
    CBZ_EXTENSIONS, DEFAULT_SETTINGS, MAIN_WINDOW_HEIGHT, PDF_EXTENSIONS,
    SEARCH_MAX_RESULTS_DEFAULT, SEARCH_MAX_RESULTS_LIMIT,
)
from src.core.cbz_engine import CbzEngine
from src.core.pdf_engine import PdfEngine
from src.core.reading_engine import ReadingEngine
from src.utils.file_utils import get_bundle_base_path
from src.utils.text_parser import TextParser
from src.parsers.txt_parser import _ends_with_sentence_mark
from src.web.api_helpers import _detect_chapter_level, _validate_book_name, ErrorCode
from src.web.webview_tweaks import enable_native_context_menu


_HEADING_TAG_RE = re.compile(r'<h([1-6])([^>]*)>(.*?)</h\1>', re.IGNORECASE | re.DOTALL)
_INLINE_TAG_RE = re.compile(r'<[^>]+>')
_HEADING_ID_ATTR_RE = re.compile(r'\bid\s*=', re.IGNORECASE)
_HEADING_CH_ATTR_RE = re.compile(r'\bdata-chapter\s*=', re.IGNORECASE)


def _heading_title(inner: str) -> str:
    """从标题标签内部的 HTML 片段提取纯文本"""
    text = _INLINE_TAG_RE.sub('', inner or '')
    return re.sub(r'\s+', ' ', html_unescape(text)).strip()


def _heading_anchor(chapter: int, order: int) -> str:
    return f'sec-{chapter}-{order}'


def _annotate_headings(html: str, chapter: int) -> str:
    """给 h1~h6 补上稳定锚点，供 HUD 与目录共同定位"""
    if not html:
        return html
    counter = [0]

    def replace(match):
        level, attrs, inner = match.group(1), match.group(2), match.group(3)
        order = counter[0]
        counter[0] += 1
        anchor = _heading_anchor(chapter, order)
        attrs = attrs or ''
        if not _HEADING_ID_ATTR_RE.search(attrs):
            attrs = f' id="{anchor}"' + attrs
        if not _HEADING_CH_ATTR_RE.search(attrs):
            attrs += f' data-chapter="{chapter}"'
        return f'<h{level}{attrs} data-sec="{anchor}">{inner}</h{level}>'

    return _HEADING_TAG_RE.sub(replace, html)


def _extract_headings(html: str, chapter: int) -> List[Dict[str, Any]]:
    """按 DOM 顺序提取章节内标题，锚点规则与 _annotate_headings 一致"""
    headings = []
    if not html:
        return headings
    for order, match in enumerate(_HEADING_TAG_RE.finditer(html)):
        title = _heading_title(match.group(3))
        if title:
            headings.append({
                'level': int(match.group(1)),
                'title': title,
                'anchor': _heading_anchor(chapter, order),
            })
    return headings


def _same_heading_text(a: str, b: str) -> bool:
    """忽略空白与大小写比较标题，避免章标题在小节目录里重复出现"""
    norm = lambda value: re.sub(r'\s+', '', value or '').lower()
    return norm(a) == norm(b)


class ReaderMixin:
    """阅读与书签操作"""

    # ── 打开/关闭书籍 ──

    def open_book(self, book_name: str) -> Dict[str, Any]:
        try:
            if not _validate_book_name(book_name):
                return {'success': False, 'error': '无效的书名'}
            book = self._book_manager.get_book(book_name)
            if not book:
                with self._windows_lock:
                    if book_name in self._reader_windows:
                        with suppress(Exception):
                            self._reader_windows[book_name].evaluate_js(
                                'document.getElementById("contentArea").textContent="未找到书籍";'
                                'if(typeof hideLoading==="function")hideLoading();'
                            )
                return {'success': False, 'error': '未找到书籍', 'code': ErrorCode.BOOK_NOT_FOUND}
            with self._engines_lock:
                if book_name not in self._reading_engines:
                    ext = os.path.splitext(book.file_path)[1].lower()
                    if ext in PDF_EXTENSIONS:
                        engine = PdfEngine(cache_dir=self._dirs.get('cache'))
                    elif ext in CBZ_EXTENSIONS:
                        engine = CbzEngine(cache_dir=self._dirs.get('cache'))
                    else:
                        engine = ReadingEngine(cache_dir=self._dirs.get('cache'))
                    theme_colors = self._get_theme_colors()
                    if not engine.load_book(book, theme_colors=theme_colors):
                        error = getattr(engine, 'last_error', '') or '无法加载书籍'
                        return {'success': False, 'error': error, 'code': ErrorCode.PARSE_ERROR}
                    progress_data = self._data_store.get_progress(book_name)
                    chapter = progress_data.get('chapter', 0) if progress_data else 0
                    if not engine.load_chapter(chapter):
                        engine.chapter_parser.clear()
                        return {'success': False, 'error': '无法加载章节', 'code': ErrorCode.PARSE_ERROR}
                    self._sync_book_stats(book_name, engine)
                    self._reading_engines[book_name] = engine
                    self._current_book = book_name
                    self._data_store.start_reading_session(book_name)
                    self._index_book_async(book_name, engine)
            return {'success': True}
        except Exception as e:
            return {'success': False, 'error': str(e)}

    def _sync_book_stats(self, book_name: str, engine: ReadingEngine) -> None:
        """用解析出的真实结果校正扫描入库时估算的章节数/字数

        章节数对得上就认为元数据可信，不再遍历全书统计字数（大书有成本）。
        失败只记录警告，不能影响打开书籍。
        """
        try:
            chapter_count = engine.chapter_count
            book = self._book_manager.get_book(book_name)
            needs_fix = (book is None
                         or (book.total_chapters or 0) != chapter_count
                         or not (book.word_count or 0))
            word_count = engine.chapter_parser.get_total_word_count() if needs_fix else None
            if self._book_manager.sync_book_stats(book_name, chapter_count, word_count):
                self._invalidate_books_cache()
        except Exception as e:
            logger.warning(f"校正书籍元数据失败: {book_name}: {e}")

    def _index_book_async(self, book_name: str, engine: ReadingEngine):
        if getattr(engine, 'is_pdf', False) or getattr(engine, 'is_paged', False):
            # PDF 首版与漫画页都没有可检索文本
            logger.debug(f"分页格式跳过文本索引: {book_name}")
            return

        def _do_index():
            try:
                if not engine.is_loaded:
                    return
                expected_count = engine.chapter_count
                if expected_count <= 0:
                    return
                if self._search_index.is_indexed(book_name):
                    indexed_count = self._search_index.get_indexed_chapter_count(book_name)
                    if indexed_count == expected_count:
                        return
                chapters = []
                for i in range(expected_count):
                    # 后台索引期间用户可能关书，clear() 之后取到的全是空内容；
                    # 继续写入会把已有索引删成 0 章，搜索永久失效
                    if not engine.is_loaded:
                        logger.info(f"搜索索引中止（书籍已关闭）: {book_name}")
                        return
                    content = engine.get_chapter_content(i)
                    chapters.append(content or '')
                if not engine.is_loaded:
                    logger.info(f"搜索索引中止（书籍已关闭）: {book_name}")
                    return
                self._search_index.index_book(book_name, chapters)
                logger.info(f"搜索索引创建完成: {book_name}")
            except Exception as e:
                logger.warning(f"搜索索引创建失败: {book_name}: {e}")
        threading.Thread(target=_do_index, daemon=True).start()

    def open_reader_window(self, book_name: str) -> bool:
        import webview
        try:
            with self._windows_lock:
                if book_name in self._reader_windows:
                    w = self._reader_windows[book_name]
                    with suppress(Exception):
                        w.evaluate_js('window.focus()')
                    return True
            self._current_book = book_name
            _base = get_bundle_base_path(__file__)
            reader_html = os.path.join(_base, 'static', 'reader.html')
            if not os.path.exists(reader_html):
                return False
            abs_path = os.path.abspath(reader_html)
            reader_url = 'file:///' + abs_path.replace('\\', '/')
            saved = self._data_store.get_setting('reader_window_geometry', {})
            geom = saved.get(book_name, {}) if isinstance(saved, dict) else {}
            if geom:
                rx = geom.get('x', 0)
                ry = geom.get('y', 0)
                rw = geom.get('width', 496)
            else:
                rx, ry = 0, 0
                rw = 496
                if self._window:
                    with suppress(Exception):
                        rx = self._window.x + self._window.width + 8
                        ry = self._window.y
            rh = MAIN_WINDOW_HEIGHT
            if not geom and self._window:
                with suppress(Exception):
                    rw = max(320, int(MAIN_WINDOW_HEIGHT * 472 / 761))
            # 检查是否之前已设为置顶
            all_on_top = self._data_store.get_setting('reader_always_on_top', {})
            was_on_top = isinstance(all_on_top, dict) and all_on_top.get(book_name, False)
            reader_window = webview.create_window(
                title=f'📖 {book_name}',
                url=reader_url,
                js_api=self,
                x=rx, y=ry,
                width=rw, height=rh,
                min_size=(320, 450),
                resizable=True,
                text_select=True,
                frameless=True,
                easy_drag=False,
                background_color='#0c0c14',
                on_top=was_on_top
            )
            with self._windows_lock:
                self._reader_windows[book_name] = reader_window
            enable_native_context_menu(reader_window)
            # 上次保存的位置可能落在已拔掉的显示器上，就绪后拉回可见区域
            from src.web.native_window import clamp_when_ready
            clamp_when_ready(reader_window)
            return True
        except Exception as e:
            logger.error(f"打开阅读窗口失败: {e}")
            return False

    def get_current_book_name(self) -> str:
        return self._current_book or ''

    def _get_reader_meta(self, engine) -> Dict[str, Any]:
        """章节字数与标题锚点

        目录和阅读 HUD 都从这里取同一份锚点数据。结果缓存在引擎实例上，
        避免窗口重新聚焦（refreshFromMain）时反复扫描全书。
        """
        count = engine.chapter_count
        cached = getattr(engine, '_reader_meta', None)
        if isinstance(cached, dict) and cached.get('chapter_count') == count:
            return cached

        chapters_meta = []
        total_words = 0
        for i in range(count):
            title = engine.get_chapter_title(i)
            content = engine.get_chapter_content(i) or ''
            words = TextParser.count_characters(content)
            total_words += words
            html = engine.chapter_parser.get_chapter_html(i) or ''
            headings = _extract_headings(html, i)
            level = headings[0]['level'] if headings else _detect_chapter_level(title)
            nested = headings
            if headings and _same_heading_text(headings[0]['title'], title):
                nested = headings[1:]
            chapters_meta.append({
                'title': title,
                'level': level,
                'words': words,
                'headings': nested,
            })

        meta = {
            'chapter_count': count,
            'total_words': total_words,
            'chapters': chapters_meta,
        }
        try:
            engine._reader_meta = meta
        except Exception:
            pass
        return meta

    @staticmethod
    def _reader_settings_payload(all_settings: Dict[str, Any]) -> Dict[str, Any]:
        return {
            'font_family': all_settings.get('font_family', DEFAULT_SETTINGS['font_family']),
            'font_size': all_settings.get('font_size', DEFAULT_SETTINGS['font_size']),
            'line_spacing': all_settings.get('line_spacing', DEFAULT_SETTINGS['line_spacing']),
            'paragraph_spacing': all_settings.get('paragraph_spacing', DEFAULT_SETTINGS.get('paragraph_spacing', 20)),
            'text_indent': all_settings.get('text_indent', DEFAULT_SETTINGS.get('text_indent', 2)),
            'auto_next_chapter_enabled': all_settings.get('auto_next_chapter_enabled', DEFAULT_SETTINGS['auto_next_chapter_enabled']),
            'page_turn_speed': all_settings.get('page_turn_speed', 200),
            'reader_bg_image': all_settings.get('reader_bg_image', all_settings.get('background_image', '')),
            'reader_bg_opacity': all_settings.get('reader_bg_opacity', all_settings.get('background_opacity', 0.08)),
        }

    def _get_paged_display_data(self, book_name: str, engine,
                                progress_data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """PDF/CBZ 分页格式只返回页数、页面尺寸、大纲和当前页，不返回文本章节"""
        page_count = engine.chapter_count
        chapter = progress_data.get('chapter', 0) if progress_data else 0
        try:
            page = int(chapter)
        except (TypeError, ValueError):
            page = 0
        page = max(0, min(page, page_count - 1)) if page_count > 0 else 0
        scroll_percent = progress_data.get('scroll_percent', 0) if progress_data else 0
        return {
            'success': True,
            'book_name': book_name,
            'is_pdf': bool(getattr(engine, 'is_pdf', False)),
            'is_paged': bool(getattr(engine, 'is_paged', False)),
            'chapter_title': engine.get_chapter_title(page),
            'current_chapter': page,
            'current_page': page,
            'chapter_count': page_count,
            'page_count': page_count,
            'page_sizes': engine.get_page_sizes(),
            'outline': engine.get_outline(),
            'scroll_percent': scroll_percent if scroll_percent > 0 else 0,
        }

    def _get_book_display_data(self, book_name: str) -> Dict[str, Any]:
        paged_payload = None
        with self._engines_lock:
            if book_name not in self._reading_engines:
                return {'success': False, 'error': '书籍未加载'}
            engine = self._reading_engines[book_name]
            progress_data = self._data_store.get_progress(book_name)
            if getattr(engine, 'is_pdf', False) or getattr(engine, 'is_paged', False):
                paged_payload = self._get_paged_display_data(book_name, engine, progress_data)
            else:
                chapter_count = engine.chapter_count
                meta = self._get_reader_meta(engine)
                content = engine.get_current_content()
                html = engine.get_current_html()
                chapter_title = engine.get_chapter_title()
                current_chapter = engine.current_chapter
        all_settings = self._data_store.get_all_settings()
        settings = self._reader_settings_payload(all_settings)
        if paged_payload is not None:
            paged_payload['settings'] = settings
            return paged_payload
        scroll_percent = progress_data.get('scroll_percent', 0) if progress_data else 0
        return {
            'success': True,
            'book_name': book_name,
            'chapter_title': chapter_title,
            'content': content,
            'html': html,
            'current_chapter': current_chapter,
            'chapter_count': chapter_count,
            'total_words': meta['total_words'],
            'chapters': meta['chapters'],
            'scroll_percent': scroll_percent if scroll_percent > 0 else 0,
            'settings': settings,
        }

    def _get_page_image(self, book_name: str, page_index: int, width: int,
                        page_flag: str, not_loaded_error: str) -> Dict[str, Any]:
        try:
            with self._engines_lock:
                engine = self._reading_engines.get(book_name)
            if not engine or not getattr(engine, page_flag, False):
                return {'success': False, 'error': not_loaded_error}
            info = engine.render_page(int(page_index), width)
            if not info:
                return {'success': False, 'error': '页面加载失败'}
            from src.core.media_server import ensure_server
            # 所有分页页图都挂在同一个 cache 根下，共享一个回环服务；
            # 若按 engine.page_dir 建服务，打开过的每本书都会留下线程与端口。
            root = engine.page_root
            base = ensure_server(root)
            rel = os.path.relpath(info['path'], root).replace(os.sep, '/')
            return {
                'success': True,
                'page': int(page_index),
                'url': base + quote(rel),
                'width': info.get('width', 0),
                'height': info.get('height', 0),
            }
        except Exception as e:
            logger.error(f"获取页面失败: {e}")
            return {'success': False, 'error': str(e)}

    def get_pdf_page(self, book_name: str, page_index: int,
                     width: int = 1200) -> Dict[str, Any]:
        """按需渲染 PDF 页面，返回本地 http 地址

        页面 PNG 落在缓存目录，由 loopback media_server 提供，
        前端只拿 URL，不把 base64 塞进 HTML。
        """
        return self._get_page_image(book_name, page_index, width, 'is_pdf', 'PDF 未加载')

    def get_paged_page(self, book_name: str, page_index: int,
                       width: int = 1200) -> Dict[str, Any]:
        """按需解压 CBZ 页面并返回本地 http 地址"""
        return self._get_page_image(book_name, page_index, width, 'is_paged', '分页书籍未加载')

    def get_book_display_data(self, book_name: str) -> Dict[str, Any]:
        return self._get_book_display_data(book_name)

    @staticmethod
    def _build_txt_html(content: str) -> str:
        if not content:
            return ''
        parts = []
        group = []

        def flush_group():
            if group:
                parts.append('<p>' + '<br>'.join(html_escape(ln) for ln in group) + '</p>')
                group.clear()

        for line in content.split('\n'):
            stripped = line.strip()
            if not stripped:
                flush_group()
                continue
            # 同 TxtParser._txt_to_html：段首缩进或上一行句末标点即视为新段落
            if group and (line[:1].isspace() or _ends_with_sentence_mark(group[-1])):
                flush_group()
            group.append(stripped)

        flush_group()
        return '\n'.join(parts) if parts else ''

    # ── 章节导航 ──

    def get_chapters_range(self, book_name: str, start: int, count: int) -> Dict[str, Any]:
        try:
            # 锁内仅取 engine 引用和校验，锁外执行 HTML 生成，避免阻塞其他引擎操作
            with self._engines_lock:
                if book_name not in self._reading_engines:
                    return {'success': False, 'error': '书籍未加载', 'code': ErrorCode.BOOK_NOT_FOUND}
                engine = self._reading_engines[book_name]
                if getattr(engine, 'is_pdf', False) or getattr(engine, 'is_paged', False):
                    return {'success': False, 'error': 'PDF/分页格式使用按页接口'}
                total = engine.chapter_count
            start = max(0, min(start, total - 1))
            end = min(start + count, total)
            parts = []
            for i in range(start, end):
                html = engine.chapter_parser.get_chapter_html(i)
                title = engine.get_chapter_title(i)
                anchor = f'<div class="ch-anchor" data-chapter="{i}" id="ch-{i}"></div>'
                if html:
                    parts.append(anchor + _annotate_headings(html, i))
                else:
                    content = engine.get_chapter_content(i)
                    header = f'<h2 class="ch-title" data-chapter="{i}">{title}</h2>'
                    generated = header + self._build_txt_html(content)
                    engine.chapter_parser.set_chapter_html(i, generated)
                    parts.append(anchor + _annotate_headings(generated, i))
            return {
                'success': True,
                'html': '\n<hr class="ch-sep">\n'.join(parts),
                'start': start, 'end': end, 'total': total,
            }
        except Exception as e:
            logger.error(f"获取章节范围失败: {e}")
            return {'success': False, 'error': str(e)}

    def search_in_book(self, book_name: str, query: str, max_results: int = SEARCH_MAX_RESULTS_DEFAULT) -> Dict[str, Any]:
        try:
            if not query or not query.strip():
                return {'success': True, 'results': [], 'total': 0}
            with self._engines_lock:
                current_engine = self._reading_engines.get(book_name)
            if current_engine is not None and (getattr(current_engine, 'is_pdf', False)
                                               or getattr(current_engine, 'is_paged', False)):
                return {'success': False, 'error': '该格式暂不支持全文检索',
                        'results': [], 'total': 0}
            max_results = min(max(1, max_results), SEARCH_MAX_RESULTS_LIMIT)
            if self._search_index.is_indexed(book_name):
                results = self._search_index.search(query, book_name, max_results)
                # 索引已建好时空结果就是「书中确实没有」，不能再退回逐章正则扫描：
                # 那会把全书重新渲染一遍（数百章、秒级），却仍然一无所获
                total = len(results)
                if total >= max_results:
                    total = self._search_index.count(query, book_name)
                return {'success': True, 'results': results, 'total': total}
            # 尚未索引：锁内取 engine 引用，锁外执行正则扫描，避免持锁阻塞翻页等操作
            with self._engines_lock:
                if book_name not in self._reading_engines:
                    return {'success': False, 'error': '书籍未加载'}
                engine = self._reading_engines[book_name]
                chapter_count = engine.chapter_count
            pattern = re.compile(re.escape(query), re.IGNORECASE)
            results = []
            total_matches = 0
            for i in range(chapter_count):
                content = engine.get_chapter_content(i)
                if not content:
                    continue
                for match in pattern.finditer(content):
                    total_matches += 1
                    if len(results) < max_results:
                        idx = match.start()
                        start = max(0, idx - 20)
                        end = min(len(content), idx + len(query) + 20)
                        context = content[start:end]
                        results.append({'chapter': i, 'position': idx, 'context': context})
            # 顺手补建索引，下一次检索即可走 FTS
            self._index_book_async(book_name, engine)
            return {'success': True, 'results': results, 'total': total_matches}
        except Exception as e:
            logger.error(f"全文检索失败: {e}")
            return {'success': False, 'error': str(e)}

    # ── 跨书检索（书架级） ──

    def search_all_books(self, query: str, per_book: int = 5, max_books: int = 30) -> Dict[str, Any]:
        """在整个书架已建立的 FTS 索引里搜索，按书分组返回

        只搜「已索引」的书：未索引的书需要完整解析一遍，不能在一次点击里同步做。
        返回未索引数量，前端据此提示用户建索引。
        """
        q = (query or '').strip()
        empty = {'success': True, 'query': q, 'groups': [], 'total': 0,
                 'indexed_books': 0, 'unindexed_books': 0}
        if not q:
            return empty
        try:
            books = self._book_manager.get_all_books_list()
            display_names = {b.name: b.get_display_name() for b in books}
            indexed = self._search_index.indexed_book_names()
            # 多取一些：按相关度排序后要按书分组截断，只取 per_book*max_books 会漏掉后段书
            hits = self._search_index.search(q, None, max(50, per_book * max_books * 2))
            groups: List[Dict[str, Any]] = []
            by_name: Dict[str, Dict[str, Any]] = {}
            for hit in hits:
                name = hit.get('book_name')
                # 索引里可能残留已删书籍的记录
                if name not in display_names:
                    continue
                group = by_name.get(name)
                if group is None:
                    if len(groups) >= max_books:
                        continue
                    group = {'book_name': name,
                             'display_name': display_names[name],
                             'count': 0, 'hits': []}
                    by_name[name] = group
                    groups.append(group)
                group['count'] += 1
                if len(group['hits']) < per_book:
                    group['hits'].append({'chapter': hit.get('chapter', 0),
                                          'context': hit.get('context', '')})
            return {'success': True, 'query': q, 'groups': groups,
                    'total': sum(g['count'] for g in groups),
                    'indexed_books': len(indexed & set(display_names)),
                    'unindexed_books': sum(
                        1 for b in books
                        if b.name not in indexed
                        and os.path.splitext(b.file_path)[1].lower()
                        not in (PDF_EXTENSIONS | CBZ_EXTENSIONS))}
        except Exception as e:
            logger.error(f"跨书检索失败: {e}")
            return {**empty, 'success': False, 'error': str(e)}

    def open_search_result(self, book_name: str, chapter: int, query: str = '') -> Dict[str, Any]:
        """从跨书检索结果跳进阅读器：打开书、定位章节、尽量滚到命中处"""
        try:
            if not self._book_manager.get_book(book_name):
                return {'success': False, 'error': '书籍不存在'}
            opened = self.open_book(book_name)
            if not opened.get('success'):
                return opened
            chapter = max(0, int(chapter))
            data = self.get_chapter(book_name, chapter)
            if not data.get('success'):
                return data
            self.open_reader_window(book_name)
            with self._windows_lock:
                window = self._reader_windows.get(book_name)
            if window is not None:
                payload = json.dumps({'chapter': chapter, 'query': query or ''})
                with suppress(Exception):
                    window.evaluate_js(f'window.jumpToText && window.jumpToText({payload})')
            return {'success': True}
        except Exception as e:
            logger.error(f"打开检索结果失败: {e}")
            return {'success': False, 'error': str(e)}

    def _index_job(self) -> Dict[str, Any]:
        """全库索引任务的共享状态（惰性创建，避免 Api.__init__ 多一处初始化）"""
        if not hasattr(self, '_index_job_state'):
            self._index_job_state = {
                'running': False, 'total': 0, 'done': 0, 'current': '', 'error': ''}
            self._index_job_lock = threading.Lock()
        return self._index_job_state

    def start_index_all(self) -> Dict[str, Any]:
        """为尚未索引的书籍后台建索引，供跨书检索使用"""
        state = self._index_job()
        with self._index_job_lock:
            if state['running']:
                return {'success': False, 'error': '已有索引任务在进行'}
            pending = [b for b in self._book_manager.get_all_books_list()
                       if os.path.splitext(b.file_path)[1].lower()
                       not in (PDF_EXTENSIONS | CBZ_EXTENSIONS)
                       and not self._search_index.is_indexed(b.name)]
            state.update(running=True, total=len(pending), done=0, current='', error='')
        if not pending:
            state['running'] = False
            return {'success': True, 'total': 0}

        def _run():
            try:
                for book in pending:
                    if not state['running']:
                        break
                    state['current'] = book.name
                    engine = ReadingEngine(cache_dir=self._dirs.get('cache'))
                    try:
                        if engine.load_book(book):
                            chapters = [engine.get_chapter_content(i) or ''
                                        for i in range(engine.chapter_count)]
                            if chapters and not self._search_index.index_book(book.name, chapters):
                                logger.warning(f"索引失败: {book.name}")
                    except Exception as e:
                        logger.warning(f"索引 {book.name} 失败: {e}")
                    finally:
                        engine.chapter_parser.clear()
                        state['done'] += 1
            finally:
                state['running'] = False
                state['current'] = ''

        threading.Thread(target=_run, daemon=True).start()
        return {'success': True, 'total': len(pending)}

    def cancel_index_all(self) -> Dict[str, Any]:
        state = self._index_job()
        state['running'] = False
        return {'success': True}

    def get_index_job_status(self) -> Dict[str, Any]:
        state = self._index_job()
        return {
            'running': state['running'], 'total': state['total'],
            'done': state['done'], 'current': state['current'], 'error': state['error'],
            'indexed_books': len(self._search_index.indexed_book_names()),
        }

    def get_chapter_previews(self, book_name: str) -> List[Dict[str, str]]:
        try:
            if book_name in self._preview_cache:
                return self._preview_cache[book_name]
            with self._engines_lock:
                if book_name not in self._reading_engines:
                    return []
                engine = self._reading_engines[book_name]
                if getattr(engine, 'is_pdf', False) or getattr(engine, 'is_paged', False):
                    return []
                meta = self._get_reader_meta(engine)
                result = []
                for i in range(engine.chapter_count):
                    title = engine.get_chapter_title(i)
                    preview = TextParser.get_chapter_preview(engine.get_chapter_content(i) or '')
                    result.append({
                        'title': title,
                        'preview': preview,
                        'level': meta['chapters'][i]['level'],
                    })
                self._preview_cache[book_name] = result
                return result
        except Exception as e:
            logger.error(f"获取章节预览失败: {e}")
            return []

    def get_chapter(self, book_name: str, chapter_index: int) -> Dict[str, Any]:
        try:
            with self._engines_lock:
                if book_name not in self._reading_engines:
                    return {'success': False, 'error': '书籍未加载', 'code': ErrorCode.BOOK_NOT_FOUND}
                engine = self._reading_engines[book_name]
                if not engine.load_chapter(chapter_index):
                    return {'success': False, 'error': '无法加载章节', 'code': ErrorCode.PARSE_ERROR}
                self._current_book = book_name
                content = engine.get_current_content()
                html = engine.get_current_html()
                chapter_title = engine.get_chapter_title()
            self._data_store.update_progress(book_name, chapter_index, 0)
            self._save_deferred()
            return {
                'success': True, 'chapter_title': chapter_title,
                'content': content, 'html': html, 'current_chapter': chapter_index
            }
        except Exception as e:
            logger.error(f"获取章节失败: {e}")
            return {'success': False, 'error': str(e)}

    def prev_chapter(self, book_name: str) -> Dict[str, Any]:
        with self._engines_lock:
            if book_name not in self._reading_engines:
                return {'success': False, 'error': '书籍未加载'}
            engine = self._reading_engines[book_name]
            current = engine.current_chapter
        if current > 0:
            return self.get_chapter(book_name, current - 1)
        return {'success': False, 'error': '已经是第一章'}

    def next_chapter(self, book_name: str) -> Dict[str, Any]:
        with self._engines_lock:
            if book_name not in self._reading_engines:
                return {'success': False, 'error': '书籍未加载'}
            engine = self._reading_engines[book_name]
            current = engine.current_chapter
            chapter_count = engine.chapter_count
        if current < chapter_count - 1:
            return self.get_chapter(book_name, current + 1)
        return {'success': False, 'error': '已经是最后一章'}

    def update_reading_progress(self, book_name: str, chapter: int, scroll_percent: int) -> bool:
        try:
            self._data_store.update_progress(book_name, chapter, scroll_percent)
            self._save_deferred()
            return True
        except Exception as e:
            logger.error(f"更新阅读进度失败: {e}")
            return False

    def close_book(self, book_name: str) -> bool:
        try:
            with self._engines_lock:
                if book_name in self._reading_engines:
                    engine = self._reading_engines[book_name]
                    engine.chapter_parser.clear()
                    del self._reading_engines[book_name]
                    self._preview_cache.pop(book_name, None)
                    if self._current_book == book_name:
                        self._current_book = None
                    self._data_store.stop_reading_session(book_name)
                    self._save_immediate()
                    self._invalidate_books_cache()
                    return True
            return False
        except Exception as e:
            logger.error(f"关闭书籍失败: {e}")
            return False

    def continue_reading(self) -> Dict[str, Any]:
        last_read = self._data_store.get_last_read_book()
        if last_read:
            return self.open_book(last_read)
        return {'success': False, 'error': '没有阅读记录'}

    def reset_app(self) -> bool:
        try:
            with self._windows_lock:
                for name, w in list(self._reader_windows.items()):
                    with suppress(Exception):
                        w.destroy()
                self._reader_windows.clear()
            with self._engines_lock:
                engine_names = list(self._reading_engines.keys())
            for book_name in engine_names:
                self.close_book(book_name)

            import subprocess, tempfile, json
            with suppress(Exception):
                self._data_store.close()

            lock_file = os.path.join(tempfile.gettempdir(), 'cardread2.lock')
            with suppress(OSError):
                if os.path.exists(lock_file):
                    os.remove(lock_file)

            appdata_dir = getattr(self, '_appdata_dir', None) or os.path.dirname(os.path.dirname(self._data_store.config_file))
            exe_path = os.path.abspath(sys.argv[0])
            if exe_path.lower().endswith('.exe'):
                restart_cmd = f'start "" {json.dumps(exe_path)}'
                wait_name = os.path.basename(exe_path)
            else:
                python_exe = sys.executable
                if os.name == 'nt':
                    candidate = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
                    if os.path.exists(candidate):
                        python_exe = candidate
                restart_cmd = f'start "" {json.dumps(python_exe)} {json.dumps(exe_path)}'
                wait_name = os.path.basename(sys.executable)

            bat_path = os.path.join(tempfile.gettempdir(), f'cardread_reset_{os.getpid()}.bat')
            bat = f'''@echo off
chcp 65001 >nul
set "APPDIR={appdata_dir}"
set "LOCKFILE={lock_file}"
set "WAITNAME={wait_name}"
timeout /t 1 /nobreak >nul
for /l %%i in (1,1,30) do (
    tasklist /fi "imagename eq %WAITNAME%" | find /i "%WAITNAME%" >nul
    if errorlevel 1 goto cleanup
    timeout /t 1 /nobreak >nul
)
:cleanup
if exist "%LOCKFILE%" del /f /q "%LOCKFILE%" >nul 2>nul
if exist "%APPDIR%" rmdir /s /q "%APPDIR%" >nul 2>nul
for /l %%i in (1,1,20) do (
    if not exist "%APPDIR%" goto restart
    timeout /t 1 /nobreak >nul
    rmdir /s /q "%APPDIR%" >nul 2>nul
)
:restart
{restart_cmd}
del /f /q "%~f0" >nul 2>nul
'''
            with open(bat_path, 'w', encoding='utf-8') as f:
                f.write(bat)
            logger.info(f"重置应用脚本: {bat_path}")
            subprocess.Popen(['cmd.exe', '/c', bat_path], cwd=tempfile.gettempdir(), close_fds=True)
            if self._window:
                with suppress(Exception):
                    self._window.destroy()
            return True
        except Exception as e:
            logger.error(f"重置应用失败: {e}")
            return False

    # ── 书签 ──

    def add_bookmark(self, book_name: str, chapter: int, position: int, description: str) -> bool:
        try:
            bookmark_data = {'chapter': chapter, 'position': position, 'description': description}
            self._data_store.add_bookmark(book_name, bookmark_data)
            self._save_deferred()
            return True
        except Exception as e:
            logger.error(f"添加书签失败: {e}")
            return False

    def get_bookmarks(self, book_name: str) -> List[Dict[str, Any]]:
        try:
            return self._data_store.get_bookmarks(book_name)
        except Exception as e:
            logger.error(f"获取书签失败: {e}")
            return []

    def get_all_bookmarks(self) -> List[Dict[str, Any]]:
        try:
            result = []
            all_bookmarks = self._data_store.get_all_bookmarks()
            for name, bookmarks in all_bookmarks.items():
                for i, bm in enumerate(bookmarks):
                    result.append({
                        'book_name': name, 'index': i, 'chapter': bm.get('chapter', 0),
                        'position': bm.get('position', 0), 'description': bm.get('description', ''), 'time': bm.get('time', ''),
                    })
            result.sort(key=lambda x: x.get('time', ''), reverse=True)
            return result
        except Exception as e:
            logger.error(f"获取全部书签失败: {e}")
            return []

    def remove_bookmark(self, book_name: str, index: int) -> bool:
        try:
            result = self._data_store.remove_bookmark(book_name, index)
            if result:
                self._save_deferred()
            return result
        except Exception as e:
            logger.error(f"删除书签失败: {e}")
            return False

    def update_bookmark(self, book_name: str, index: int, description: str) -> bool:
        try:
            result = self._data_store.update_bookmark(book_name, index, description)
            if result:
                self._save_deferred()
            return result
        except Exception as e:
            logger.error(f"更新书签失败: {e}")
            return False

    def remove_bookmarks(self, book_name: str, indices: List[int]) -> bool:
        try:
            removed = 0
            for idx in sorted(indices, reverse=True):
                if self._data_store.remove_bookmark(book_name, idx):
                    removed += 1
            if removed > 0:
                self._save_deferred()
            return removed > 0
        except Exception as e:
            logger.error(f"批量删除书签失败: {e}")
            return False

    def goto_bookmark(self, book_name: str, index: int) -> Dict[str, Any]:
        try:
            bookmarks = self._data_store.get_bookmarks(book_name)
            if index >= len(bookmarks):
                return {'success': False, 'error': '书签不存在'}
            bookmark = bookmarks[index]
            chapter = int(bookmark.get('chapter', 0))
            position = int(bookmark.get('position', 0))
            result = self.get_chapter(book_name, chapter)
            if result.get('success'):
                result['scroll_percent'] = position
                self._data_store.update_progress(book_name, chapter, position)
                self._save_deferred()
            with self._windows_lock:
                has_window = book_name in self._reader_windows
                w = self._reader_windows[book_name] if has_window else None
            if has_window and w is not None:
                try:
                    # 后端只调前端暴露的函数，JS 逻辑留在阅读窗口前端脚本维护
                    ch_json = json.dumps(chapter)
                    pos_json = json.dumps(position)
                    w.evaluate_js(
                        f'if(typeof window.gotoBookmark==="function")'
                        f'window.gotoBookmark({ch_json},{pos_json});'
                    )
                    w.evaluate_js('window.focus()')
                except Exception:
                    pass
            return result
        except Exception as e:
            logger.error(f"跳转书签失败: {e}")
            return {'success': False, 'error': str(e)}
