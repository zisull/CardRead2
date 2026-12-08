"""CBZ 阅读引擎

与 PDF 的按页模型一致：章节数 = 页数，页面内容不进入文本章节。
CBZ 的每一页是压缩包里的图片，打开时只记录条目名；滚动到哪一页就把
那一页解压到缓存目录，再交给 media_server 以本地 http URL 提供。
"""
import os
import tempfile
import threading
import zipfile
from io import BytesIO
from typing import Any, Dict, List, Optional

from loguru import logger

from src.parsers.cbz_parser import IMAGE_EXTENSIONS, list_page_names
from src.utils.file_utils import page_cache_key

try:
    # imagesize 是纯 Python 的 MIT 依赖，只读图片头，不引入 Pillow
    import imagesize
except Exception:  # pragma: no cover
    imagesize = None

# 解压并写文件不是 CPU 密集型，但同一本书可能被前后页并发请求
_EXTRACT_LOCK = threading.RLock()

_DEFAULT_SIZE = (1000.0, 1414.0)

# 单页解压后的上限：正常扫描页远小于这个值，超过则视为异常压缩包
_MAX_PAGE_BYTES = 40 * 1024 * 1024


class _ChapterParserShim:
    """兼容 ReadingEngine.chapter_parser 的最小接口"""

    def __init__(self, engine: 'CbzEngine'):
        self._engine = engine

    def clear(self) -> None:
        self._engine.close()

    def get_cover_data(self) -> str:
        return ''

    def get_total_word_count(self) -> int:
        return 0


class CbzEngine:
    """CBZ 漫画阅读引擎（接口尽量贴近 ReadingEngine）"""

    is_paged = True

    def __init__(self, cache_dir: Optional[str] = None):
        self._cache_dir = cache_dir or tempfile.gettempdir()
        self._zip: Optional[zipfile.ZipFile] = None
        self._book = None
        self._book_key = ''
        self._names: List[str] = []
        self._page_sizes: List[List[float]] = []
        self.current_chapter = 0
        self.last_error = ''
        self.chapter_parser = _ChapterParserShim(self)

    # ── 生命周期 ──

    @property
    def is_loaded(self) -> bool:
        return self._zip is not None

    @property
    def chapter_count(self) -> int:
        return len(self._names)

    def load_book(self, book, theme_colors: dict = None, chapter: int = 0,
                  position: int = 0) -> bool:
        self.close()
        if not book.file_exists():
            self.last_error = '文件不存在'
            return False
        try:
            zf = zipfile.ZipFile(book.file_path, 'r')
            names = list_page_names(zf)
        except (zipfile.BadZipFile, OSError) as e:
            self.last_error = f'无法读取 CBZ: {e}'
            logger.warning(f"打开 CBZ 失败: {book.file_path}: {e}")
            return False
        if not names:
            zf.close()
            self.last_error = 'CBZ 压缩包中没有找到图片页面'
            return False

        self._zip = zf
        self._book = book
        self._book_key = page_cache_key(book.file_path)
        self._names = names
        self._page_sizes = []
        self.current_chapter = max(0, min(int(chapter or 0), len(names) - 1))
        logger.info(f"CBZ 已加载: {book.name} ({len(names)} 页)")
        return True

    def load_chapter(self, index: int) -> bool:
        if not self.is_loaded:
            return False
        try:
            index = int(index)
        except (TypeError, ValueError):
            index = 0
        # 进度可能来自页数更多的旧版本，夹取而不是拒绝打开
        self.current_chapter = max(0, min(index, self.chapter_count - 1))
        return True

    def close(self) -> None:
        zf, self._zip = self._zip, None
        self._book = None
        self._book_key = ''
        self._names = []
        self._page_sizes = []
        if zf is not None:
            try:
                zf.close()
            except Exception as e:
                logger.debug(f"关闭 CBZ 失败: {e}")

    def clear(self) -> None:
        self.close()

    # ── 兼容 ReadingEngine 的查询接口 ──

    def get_chapter_title(self, index: int = None) -> str:
        if index is None:
            index = self.current_chapter
        if 0 <= index < len(self._names):
            return f"第 {index + 1} 页"
        return ''

    def get_chapter_content(self, index: int = None) -> str:
        return ''

    def get_current_content(self) -> str:
        return ''

    def get_current_html(self) -> str:
        return ''

    def get_total_word_count(self) -> int:
        return 0

    def get_outline(self) -> List[Dict[str, Any]]:
        return []

    # ── 页面尺寸 / 解压 ──

    def get_page_sizes(self) -> List[List[float]]:
        if self._page_sizes or not self.is_loaded:
            return self._page_sizes
        sizes: List[List[float]] = []
        for name in self._names:
            sizes.append(self._image_size(name))
        self._page_sizes = sizes
        return sizes

    def _image_size(self, name: str) -> List[float]:
        if imagesize is None:
            return list(_DEFAULT_SIZE)
        # 先只解压头部：常见 JPEG/PNG/WebP/BMP 的尺寸信息都在前 64KB，
        # 失败再退回整页读取，避免打开大漫画时一次性解压全部图片。
        for read_all in (False, True):
            try:
                if read_all:
                    if self._zip.getinfo(name).file_size > _MAX_PAGE_BYTES:
                        logger.warning(f"CBZ 页面解压后过大，已跳过: {name}")
                        continue
                    data = self._zip.read(name)
                else:
                    with self._zip.open(name) as f:
                        data = f.read(64 * 1024)
                width, height = imagesize.get(BytesIO(data))
                if width > 0 and height > 0:
                    return [float(width), float(height)]
            except Exception:
                continue
        logger.debug(f"读取 CBZ 页面尺寸失败: {name}")
        return list(_DEFAULT_SIZE)

    @property
    def page_root(self) -> str:
        """所有书籍页图缓存的公共根目录（media_server 以它为根共享一个服务）"""
        return self._cache_dir

    @property
    def page_dir(self) -> str:
        path = os.path.join(self.page_root, 'cbz_pages', self._book_key or 'unknown')
        os.makedirs(path, exist_ok=True)
        return path

    def render_page(self, index: int, width: int = 1200) -> Optional[Dict[str, Any]]:
        """把指定页解压到缓存目录，返回文件名与原始像素尺寸"""
        if not self.is_loaded:
            return None
        index = int(index)
        if index < 0 or index >= self.chapter_count:
            return None
        name = self._names[index]
        ext = os.path.splitext(name)[1].lower()
        if ext not in IMAGE_EXTENSIONS:
            ext = '.jpg'
        filename = f'{index:05d}{ext}'
        path = os.path.join(self.page_dir, filename)
        size = self.get_page_sizes()[index]

        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return {'path': path, 'filename': filename, 'page': index,
                    'width': size[0], 'height': size[1]}

        with _EXTRACT_LOCK:
            try:
                if self._zip.getinfo(name).file_size > _MAX_PAGE_BYTES:
                    logger.warning(f"CBZ 页面解压后过大，已跳过: {name}")
                    return None
                data = self._zip.read(name)
                if len(data) > _MAX_PAGE_BYTES:
                    logger.warning(f"CBZ 页面解压后过大，已跳过: {name}")
                    return None
                tmp_path = f'{path}.{os.getpid()}.{threading.get_ident()}.tmp'
                with open(tmp_path, 'wb') as f:
                    f.write(data)
                os.replace(tmp_path, path)
                return {'path': path, 'filename': filename, 'page': index,
                        'width': size[0], 'height': size[1]}
            except Exception as e:
                logger.warning(f"解压 CBZ 页面失败: {name}: {e}")
                return None
