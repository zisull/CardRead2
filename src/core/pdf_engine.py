"""PDF 阅读引擎

只负责「按页」提供 PDF 能力，不参与文本章节重排：
- 打开/关闭 pypdfium2 文档，读取页数与页面尺寸；
- 读取大纲（书签）并解析到页码；
- 按需把页面渲染成 PNG，落到本地缓存目录，交给 media_server 以 http 提供；
- 提供页文本读取，供导入阶段估算字数或后续检索使用。

首版不处理密码、OCR、文本重排、跨页段落合并；这些都在方案文档里明确为不做项。
"""
import hashlib
import os
import tempfile
import threading
from typing import Any, Dict, List, Optional

from loguru import logger

try:
    import pypdfium2 as _pdfium
except Exception:  # pragma: no cover
    _pdfium = None

# 前端按容器宽度请求渲染；按固定档位取整，避免缩放窗口时生成无限多缓存文件
PDF_RENDER_WIDTH_DEFAULT = 1200
PDF_RENDER_WIDTH_MIN = 600
PDF_RENDER_WIDTH_MAX = 2000
PDF_RENDER_WIDTH_STEP = 200

# PDFium 不是线程安全的，所有文档操作共用一把锁
_PDFIUM_LOCK = threading.RLock()


class _ChapterParserShim:
    """兼容 ReadingEngine.chapter_parser 的最小接口

    close_book / 清空书架 / 获取封面等旧路径会调用 chapter_parser，
    PDF 引擎没有文本章节，用这个壳子接住，避免在调用方到处判类型。
    """

    def __init__(self, engine: 'PdfEngine'):
        self._engine = engine

    def clear(self) -> None:
        self._engine.close()

    def get_cover_data(self) -> str:
        return ''

    def get_total_word_count(self) -> int:
        return self._engine.get_total_word_count()


class PdfEngine:
    """PDF 阅读引擎（接口尽量贴近 ReadingEngine）"""

    is_pdf = True

    def __init__(self, cache_dir: Optional[str] = None):
        self._cache_dir = cache_dir or tempfile.gettempdir()
        self._doc = None
        self._book = None
        self._book_key = ''
        self._page_sizes: List[List[float]] = []
        self._outline: Optional[List[Dict[str, Any]]] = None
        self._word_count = 0
        self.last_error = ''
        self.current_chapter = 0
        self.chapter_parser = _ChapterParserShim(self)

    # ── 生命周期 ──

    @property
    def is_loaded(self) -> bool:
        return self._doc is not None

    @property
    def chapter_count(self) -> int:
        return len(self._doc) if self._doc is not None else 0

    def load_book(self, book, theme_colors: dict = None, chapter: int = 0,
                  position: int = 0) -> bool:
        self.close()
        if not book.file_exists():
            self.last_error = '文件不存在'
            return False
        if _pdfium is None:
            self.last_error = 'PDF 组件未安装，请先安装 pypdfium2'
            return False

        try:
            with _PDFIUM_LOCK:
                doc = _pdfium.PdfDocument(book.file_path, password=None)
            page_count = len(doc)
            if page_count <= 0:
                doc.close()
                self.last_error = 'PDF 没有可显示的页面，可能已加密或文件损坏'
                return False
        except Exception as e:
            message = str(e)
            if 'password' in message.lower() or 'encrypt' in message.lower():
                self.last_error = 'PDF 已加密，首版暂不支持需要密码的文档'
            else:
                self.last_error = f'无法读取 PDF: {message}'
            logger.warning(f"打开 PDF 失败: {book.file_path}: {e}")
            return False

        self._doc = doc
        self._book = book
        self._book_key = self._make_book_key(book.file_path)
        self._word_count = int(book.word_count or 0)
        self._outline = None
        self._page_sizes = []
        self.current_chapter = max(0, min(int(chapter or 0), page_count - 1))
        logger.info(f"PDF 已加载: {book.name} ({page_count} 页)")
        return True

    def load_chapter(self, index: int) -> bool:
        if not self.is_loaded:
            return False
        index = int(index)
        if index < 0 or index >= self.chapter_count:
            return False
        self.current_chapter = index
        return True

    def close(self) -> None:
        doc, self._doc = self._doc, None
        self._book = None
        self._book_key = ''
        self._page_sizes = []
        self._outline = None
        if doc is not None:
            try:
                with _PDFIUM_LOCK:
                    doc.close()
            except Exception as e:
                logger.debug(f"关闭 PDF 失败: {e}")

    def clear(self) -> None:
        self.close()

    # ── 兼容 ReadingEngine 的查询接口 ──

    def get_chapter_title(self, index: int = None) -> str:
        if index is None:
            index = self.current_chapter
        title = self.outline_title_for_page(index)
        return title or f"第 {index + 1} 页"

    def get_chapter_content(self, index: int = None) -> str:
        # 首版不把页面正文当章节文本使用，避免重排失真
        return ''

    def get_current_content(self) -> str:
        return ''

    def get_current_html(self) -> str:
        return ''

    def get_total_word_count(self) -> int:
        return self._word_count

    # ── 页面尺寸 / 大纲 ──

    def get_page_sizes(self) -> List[List[float]]:
        if self._page_sizes or not self.is_loaded:
            return self._page_sizes
        sizes: List[List[float]] = []
        with _PDFIUM_LOCK:
            for index in range(self.chapter_count):
                try:
                    width, height = self._doc.get_page_size(index)
                except Exception:
                    width, height = 595.0, 842.0
                if width <= 0 or height <= 0:
                    width, height = 595.0, 842.0
                sizes.append([round(float(width), 2), round(float(height), 2)])
        self._page_sizes = sizes
        return sizes

    def get_outline(self) -> List[Dict[str, Any]]:
        """返回 [{title, page, level}]，page 为零基页码"""
        if self._outline is not None:
            return self._outline
        if not self.is_loaded:
            return []
        entries: List[Dict[str, Any]] = []
        try:
            with _PDFIUM_LOCK:
                bookmarks = list(self._doc.get_toc())
        except Exception as e:
            logger.warning(f"读取 PDF 大纲失败: {e}")
            bookmarks = []

        for bookmark in bookmarks:
            try:
                title = (bookmark.get_title() or '').strip()
                dest = bookmark.get_dest()
                if dest is None:
                    continue
                page = dest.get_index()
                if page is None or page < 0 or page >= self.chapter_count:
                    continue
                entries.append({
                    'title': title or f"第 {page + 1} 页",
                    'page': int(page),
                    'level': max(0, int(getattr(bookmark, 'level', 0) or 0)),
                })
            except Exception:
                continue
        self._outline = entries
        return entries

    def outline_title_for_page(self, page: int) -> str:
        """取「最后一个起始页 <= 当前页」的大纲标题；无大纲返回空串"""
        best_title = ''
        best_page = -1
        for entry in self.get_outline():
            entry_page = int(entry.get('page', -1))
            if entry_page <= page and entry_page >= best_page:
                best_page = entry_page
                best_title = entry.get('title', '')
        return best_title

    # ── 页面渲染 ──

    @property
    def page_dir(self) -> str:
        """当前书籍的页面缓存目录（同时作为 media_server 的根目录）"""
        path = os.path.join(self._cache_dir, 'pdf_pages', self._book_key or 'unknown')
        os.makedirs(path, exist_ok=True)
        return path

    def render_page(self, index: int, width: int = PDF_RENDER_WIDTH_DEFAULT) -> Optional[Dict[str, Any]]:
        if not self.is_loaded:
            return None
        index = int(index)
        if index < 0 or index >= self.chapter_count:
            return None
        width = self._normalize_width(width)
        filename = f'{index:05d}_{width}.png'
        path = os.path.join(self.page_dir, filename)
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return {'path': path, 'filename': filename, 'page': index, 'width': width}

        image = None
        bitmap = None
        page = None
        with _PDFIUM_LOCK:
            try:
                page = self._doc[index]
                page_width, _ = page.get_size()
                scale = width / page_width if page_width > 0 else 1.5
                bitmap = page.render(scale=scale)
                image = bitmap.to_pil().convert('RGB')
                tmp_path = f'{path}.{os.getpid()}.{threading.get_ident()}.tmp'
                image.save(tmp_path, format='PNG')
                os.replace(tmp_path, path)
                return {
                    'path': path,
                    'filename': filename,
                    'page': index,
                    'width': image.width,
                    'height': image.height,
                }
            except Exception as e:
                logger.warning(f"渲染 PDF 页面失败: {index}: {e}")
                return None
            finally:
                for obj in (bitmap, page):
                    if obj is not None:
                        try:
                            obj.close()
                        except Exception:
                            pass
                if image is not None:
                    image.close()

    def get_page_text(self, index: int) -> str:
        if not self.is_loaded:
            return ''
        index = int(index)
        if index < 0 or index >= self.chapter_count:
            return ''
        page = textpage = None
        with _PDFIUM_LOCK:
            try:
                page = self._doc[index]
                textpage = page.get_textpage()
                return textpage.get_text_range() or ''
            except Exception:
                return ''
            finally:
                for obj in (textpage, page):
                    if obj is not None:
                        try:
                            obj.close()
                        except Exception:
                            pass

    # ── 内部工具 ──

    @staticmethod
    def _normalize_width(width: Any) -> int:
        try:
            value = int(width)
        except (TypeError, ValueError):
            value = PDF_RENDER_WIDTH_DEFAULT
        value = max(PDF_RENDER_WIDTH_MIN, min(PDF_RENDER_WIDTH_MAX, value))
        steps = round(value / PDF_RENDER_WIDTH_STEP)
        return max(PDF_RENDER_WIDTH_MIN,
                   min(PDF_RENDER_WIDTH_MAX, steps * PDF_RENDER_WIDTH_STEP))

    @staticmethod
    def _make_book_key(file_path: str) -> str:
        try:
            stat = os.stat(file_path)
            seed = f"{os.path.abspath(file_path)}|{stat.st_size}|{stat.st_mtime_ns}"
        except OSError:
            seed = os.path.abspath(file_path)
        return hashlib.md5(seed.encode('utf-8')).hexdigest()[:12]
