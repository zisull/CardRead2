"""PDF 首版支持测试

只锁住首版契约：页数建模、页面渲染缓存、扩展名白名单与本地媒体服务。
加密、OCR、文本重排等明确不做项不在测试范围内。
"""
import os
import threading
import urllib.request
from urllib.parse import urlparse

import pytest

from src.config import SUPPORTED_EXTENSIONS
from src.models.book import Book
from src.parsers.parser_factory import ParserFactory
from src.web.api_reader import ReaderMixin

pdfium = pytest.importorskip("pypdfium2")


def _make_pdf(path: str, sizes):
    doc = pdfium.PdfDocument.new()
    try:
        for width, height in sizes:
            doc.new_page(width, height)
        doc.save(path)
    finally:
        doc.close()


@pytest.fixture
def sample_pdf(tmp_path):
    path = str(tmp_path / 'sample.pdf')
    _make_pdf(path, [(200, 300), (300, 200), (200, 300)])
    return path


class TestPdfParser:
    def test_extension_is_registered(self):
        assert '.pdf' in SUPPORTED_EXTENSIONS
        assert ParserFactory().is_supported('book.pdf')

    def test_parse_models_pages(self, sample_pdf):
        parser = ParserFactory().get_parser(sample_pdf)
        result = parser.parse(sample_pdf)
        assert result.chapter_count == 3
        assert result.chapters[0].title == '第 1 页'
        # 无文字页面不虚构字数
        assert result.total_word_count == 0

    def test_inspect_file(self, sample_pdf):
        parser = ParserFactory().get_parser(sample_pdf)
        meta = parser.inspect_file(sample_pdf)
        assert meta['page_count'] == 3
        assert meta['word_count'] == 0

    def test_import_keeps_original_pdf(self, sample_pdf, tmp_path):
        from src.core.book_manager import BookManager
        books_dir = tmp_path / 'books'
        books_dir.mkdir()
        manager = BookManager(str(books_dir), data_store=None)
        book = manager.import_book(sample_pdf)
        assert book is not None
        assert book.total_chapters == 3
        assert book.file_path.lower().endswith('.pdf')
        assert os.path.isfile(book.file_path)


class TestPdfEngine:
    def test_load_and_sizes(self, sample_pdf, tmp_path):
        from src.core.pdf_engine import PdfEngine
        engine = PdfEngine(cache_dir=str(tmp_path / 'cache'))
        book = Book(name='sample', file_path=sample_pdf, word_count=0)
        assert engine.load_book(book) is True
        assert engine.chapter_count == 3
        sizes = engine.get_page_sizes()
        assert len(sizes) == 3
        assert sizes[0] == [200.0, 300.0]
        engine.close()
        assert engine.is_loaded is False

    def test_render_page_and_serve(self, sample_pdf, tmp_path):
        from src.core.pdf_engine import PdfEngine
        from src.core.media_server import ensure_server
        engine = PdfEngine(cache_dir=str(tmp_path / 'cache'))
        book = Book(name='sample', file_path=sample_pdf, word_count=0)
        assert engine.load_book(book) is True
        info = engine.render_page(0, 1200)
        assert info and os.path.isfile(info['path'])
        assert os.path.getsize(info['path']) > 0

        base = ensure_server(engine.page_dir)
        with urllib.request.urlopen(base + info['filename'], timeout=5) as response:
            assert response.status == 200
            assert response.headers['Content-Type'] == 'image/png'
            assert len(response.read()) > 0
        engine.close()

    def test_encrypted_or_broken_is_rejected(self, tmp_path):
        from src.core.pdf_engine import PdfEngine
        broken = tmp_path / 'broken.pdf'
        broken.write_bytes(b'%PDF-1.7 not really a pdf')
        engine = PdfEngine(cache_dir=str(tmp_path / 'cache'))
        book = Book(name='broken', file_path=str(broken))
        assert engine.load_book(book) is False
        assert engine.last_error


class _PagedEngine:
    is_pdf = True

    def __init__(self, root, key):
        self.page_root = root
        self._key = key

    def render_page(self, index, width):
        page_dir = os.path.join(self.page_root, 'pdf_pages', self._key)
        os.makedirs(page_dir, exist_ok=True)
        path = os.path.join(page_dir, '00000.png')
        with open(path, 'wb') as f:
            f.write(b'page')
        return {'path': path, 'filename': '00000.png', 'width': 1, 'height': 1}


class _PagedApi:
    _get_page_image = ReaderMixin._get_page_image

    def __init__(self, engines):
        self._engines_lock = threading.Lock()
        self._reading_engines = engines


def test_page_images_share_one_media_server(tmp_path):
    root = str(tmp_path / 'cache')
    api = _PagedApi({
        'a': _PagedEngine(root, 'book-a'),
        'b': _PagedEngine(root, 'book-b'),
    })
    first = api._get_page_image('a', 0, 1200, 'is_pdf', '未加载')
    second = api._get_page_image('b', 0, 1200, 'is_pdf', '未加载')
    assert first['success'] and second['success']
    # 不同书籍的页图都在同一个 cache 根下，必须复用同一个服务端口
    assert urlparse(first['url']).netloc == urlparse(second['url']).netloc
    assert '/pdf_pages/' in first['url']
