"""新增文档格式解析测试

覆盖 DOCX / HTML / FB2 / CBZ / RTF 的正文、章节、图片与按页引擎契约。
夹具全部在临时目录生成，不依赖外部样本文件。
"""
import base64
import os
import threading
import urllib.request
import zipfile

import pytest

from src.config import (
    CBZ_EXTENSIONS, DOCX_EXTENSIONS, FB2_EXTENSIONS, HTML_EXTENSIONS,
    PRESERVED_BOOK_EXTENSIONS, RTF_EXTENSIONS, SUPPORTED_EXTENSIONS,
)
from src.core.cbz_engine import CbzEngine
from src.models.book import Book
from src.parsers import get_parser_for_file
from src.parsers.cbz_parser import CbzParser
from src.parsers.docx_parser import DocxParser
from src.parsers.fb2_parser import Fb2Parser
from src.parsers.html_parser import HtmlParser
from src.parsers.rtf_parser import RtfParser

PNG_1X1 = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='
)

W_NS = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'


# ── 夹具 ──

def _docx_paragraph(text: str, style: str = None) -> str:
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ''
    return f'<w:p>{ppr}<w:r><w:t>{text}</w:t></w:r></w:p>'


def make_docx(path: str) -> str:
    body = ''.join([
        _docx_paragraph('第一章 开始', 'Heading1'),
        _docx_paragraph('这是第一章正文。'),
        _docx_paragraph('第二章 发展', 'Heading1'),
        _docx_paragraph('这是第二章正文。'),
        '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>表格单元</w:t></w:r></w:p></w:tc></w:tr></w:tbl>',
    ])
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W_NS}"><w:body>{body}</w:body></w:document>'
    )
    styles = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:styles xmlns:w="{W_NS}">'
        '<w:style w:type="paragraph" w:styleId="Heading1">'
        '<w:name w:val="heading 1"/><w:pPr><w:outlineLvl w:val="0"/></w:pPr></w:style>'
        '</w:styles>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
        'officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-'
        'officedocument.wordprocessingml.styles+xml"/></Types>'
    )
    with zipfile.ZipFile(path, 'w') as zf:
        zf.writestr('[Content_Types].xml', content_types)
        zf.writestr('word/document.xml', document)
        zf.writestr('word/styles.xml', styles)
    return path


@pytest.fixture
def docx_file(tmp_path):
    return make_docx(str(tmp_path / 'sample.docx'))


@pytest.fixture
def html_file(tmp_path):
    with open(tmp_path / 'pic.png', 'wb') as f:
        f.write(PNG_1X1)
    html = """<!DOCTYPE html>
<html><head><title>网页书</title><script>alert('x')</script></head>
<body onload="bad()">
  <h1>第一章</h1>
  <p>第一章内容</p>
  <h1>第二章</h1>
  <p onclick="bad()">第二章内容</p>
  <img src="pic.png" onerror="bad()">
</body></html>"""
    path = tmp_path / 'sample.html'
    path.write_text(html, encoding='utf-8')
    return str(path)


@pytest.fixture
def fb2_file(tmp_path):
    payload = base64.b64encode(PNG_1X1).decode('ascii')
    xml = f"""<?xml version="1.0" encoding="utf-8"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"
             xmlns:l="http://www.w3.org/1999/xlink">
  <description><title-info>
    <book-title>测试之书</book-title>
    <coverpage><image l:href="#cover"/></coverpage>
  </title-info></description>
  <body>
    <section><title><p>第一章</p></title><p>正文一</p><image l:href="#pic"/></section>
    <section><title><p>第二章</p></title><p>正文二</p>
      <section><title><p>小节</p></title><p>嵌套内容</p></section>
    </section>
  </body>
  <binary id="pic" content-type="image/png">{payload}</binary>
  <binary id="cover" content-type="image/png">{payload}</binary>
</FictionBook>"""
    path = tmp_path / 'sample.fb2'
    path.write_text(xml, encoding='utf-8')
    return str(path)


@pytest.fixture
def cbz_file(tmp_path):
    path = tmp_path / 'comic.cbz'
    with zipfile.ZipFile(path, 'w') as zf:
        for name in ('page10.png', 'page2.png', 'page1.png'):
            zf.writestr(name, PNG_1X1)
        zf.writestr('readme.txt', 'not a page')
        zf.writestr('__MACOSX/._page1.png', b'junk')
    return str(path)


@pytest.fixture
def rtf_file(tmp_path):
    path = tmp_path / 'sample.rtf'
    path.write_text(
        r'{\rtf1\ansi\deff0 {\fonttbl{\f0 Times;}}'
        r'Hello RTF world.\par Second line.\par}',
        encoding='ascii',
    )
    return str(path)


# ── 白名单与工厂 ──

class TestWhitelist:
    def test_new_extensions_are_supported_and_preserved(self):
        for group in (DOCX_EXTENSIONS, HTML_EXTENSIONS, FB2_EXTENSIONS,
                      CBZ_EXTENSIONS, RTF_EXTENSIONS):
            assert group <= SUPPORTED_EXTENSIONS
            assert group <= PRESERVED_BOOK_EXTENSIONS

    def test_factory_returns_format_parser(self):
        assert isinstance(get_parser_for_file('x.docx'), DocxParser)
        assert isinstance(get_parser_for_file('x.html'), HtmlParser)
        assert isinstance(get_parser_for_file('x.fb2'), Fb2Parser)
        assert isinstance(get_parser_for_file('x.cbz'), CbzParser)
        assert isinstance(get_parser_for_file('x.rtf'), RtfParser)


# ── DOCX ──

class TestDocxParser:
    def test_parse_chapters_and_table(self, docx_file):
        result = DocxParser().parse(docx_file)
        assert len(result.chapters) == 2
        assert result.chapters[0].title == '第一章 开始'
        assert '这是第一章正文' in result.chapters[0].content
        assert '<table' in result.chapters[1].html_content
        assert '表格单元' in result.chapters[1].content

    def test_inspect_file(self, docx_file):
        meta = DocxParser.inspect_file(docx_file)
        assert meta['chapter_count'] >= 1
        assert meta['word_count'] > 0

    def test_chapter_parser_integration(self, docx_file, tmp_path):
        """ParseResult / ChapterData 必须能被现有 ChapterParser 直接消费"""
        from src.core.chapter_parser import ChapterParser
        parser = ChapterParser(cache_dir=str(tmp_path / 'cache'))
        book = Book(name='sample', file_path=docx_file)
        ok, _ = parser.load_book(book)
        assert ok is True
        assert parser.chapter_count == 2
        assert '<h1' in parser.get_chapter_html(0)
        assert parser.get_chapter_title(0) == '第一章 开始'


# ── HTML / XHTML ──

class TestHtmlParser:
    def test_parse_cleans_and_splits(self, html_file):
        result = HtmlParser().parse(html_file)
        assert [c.title for c in result.chapters] == ['第一章', '第二章']
        joined = ''.join(c.html_content for c in result.chapters)
        assert '<script' not in joined.lower()
        assert 'onclick' not in joined.lower()
        assert 'onerror' not in joined.lower()
        assert 'data:image/png;base64,' in result.chapters[1].html_content

    def test_inspect_file(self, html_file):
        meta = HtmlParser.inspect_file(html_file)
        assert meta['chapter_count'] == 2
        assert meta['word_count'] > 0

    def test_xhtml_extension_is_supported(self, html_file, tmp_path):
        target = tmp_path / 'book.xhtml'
        with open(html_file, 'rb') as f:
            target.write_bytes(f.read())
        result = HtmlParser().parse(str(target))
        assert len(result.chapters) == 2

    def test_standalone_html_keeps_embedded_images(self, html_file, tmp_path):
        """导入后只保留一个 HTML 文件，图片必须已内嵌"""
        first = HtmlParser().parse(html_file)
        standalone = HtmlParser.build_standalone_html('sample', first.chapters)
        out = tmp_path / 'standalone.xhtml'
        out.write_text(standalone, encoding='utf-8')

        second = HtmlParser().parse(str(out))
        assert len(second.chapters) == 2
        assert 'data:image/png;base64,' in second.chapters[1].html_content


# ── FB2 ──

class TestFb2Parser:
    def test_parse_sections_images_and_cover(self, fb2_file):
        result = Fb2Parser().parse(fb2_file)
        assert result.title == '测试之书'
        assert [c.title for c in result.chapters] == ['第一章', '第二章']
        assert 'data:image/png;base64,' in result.chapters[0].html_content
        assert '<h2>小节</h2>' in result.chapters[1].html_content
        assert '嵌套内容' in result.chapters[1].content
        assert result.cover_data.startswith('data:image/png;base64,')

    def test_inspect_file(self, fb2_file):
        meta = Fb2Parser.inspect_file(fb2_file)
        assert meta['chapter_count'] == 2
        # base64 图片不能被算进正文字数
        assert meta['word_count'] < 100


# ── CBZ ──

class TestCbzParser:
    def test_pages_are_naturally_sorted(self, cbz_file):
        result = CbzParser().parse(cbz_file)
        assert len(result.chapters) == 3
        assert result.chapters[0].title == '第 1 页'
        assert result.chapters[2].title == '第 3 页'

    def test_inspect_file(self, cbz_file):
        meta = CbzParser.inspect_file(cbz_file)
        assert meta['chapter_count'] == 3
        assert meta['word_count'] == 0

    def test_engine_extracts_page_on_demand(self, cbz_file, tmp_path):
        book = Book(name='comic', file_path=cbz_file)
        engine = CbzEngine(cache_dir=str(tmp_path / 'cache'))
        assert engine.load_book(book) is True
        assert engine.chapter_count == 3
        assert engine.get_page_sizes()[0] == [1.0, 1.0]

        info = engine.render_page(1)
        assert info is not None
        assert os.path.isfile(info['path'])
        assert info['filename'].startswith('00001')
        with open(info['path'], 'rb') as f:
            assert f.read() == PNG_1X1
        engine.close()

    def test_paged_api_serves_via_media_server(self, cbz_file, tmp_path):
        """api_reader 按页接口应返回本地 http 地址并能取到原图"""
        from src.web.api_reader import ReaderMixin

        book = Book(name='comic', file_path=cbz_file)
        engine = CbzEngine(cache_dir=str(tmp_path / 'cache'))
        assert engine.load_book(book) is True

        class _Api(ReaderMixin):
            pass

        api = _Api()
        api._reading_engines = {'comic': engine}
        api._engines_lock = threading.RLock()
        try:
            payload = api._get_paged_display_data('comic', engine, {'chapter': 1})
            assert payload['is_paged'] is True
            assert payload['page_count'] == 3

            result = api.get_paged_page('comic', 1)
            assert result['success'] is True
            with urllib.request.urlopen(result['url'], timeout=5) as response:
                assert response.status == 200
                assert response.read() == PNG_1X1
        finally:
            engine.close()

    def test_engine_skips_oversized_page(self, cbz_file, tmp_path, monkeypatch):
        book = Book(name='comic', file_path=cbz_file)
        engine = CbzEngine(cache_dir=str(tmp_path / 'cache'))
        assert engine.load_book(book) is True
        engine._page_sizes = [[1.0, 1.0]]

        class _HugeInfo:
            file_size = 10 ** 12

        def _no_read(self, name):
            raise AssertionError('超大页面不应被解压')

        monkeypatch.setattr(zipfile.ZipFile, 'getinfo', lambda self, name: _HugeInfo())
        monkeypatch.setattr(zipfile.ZipFile, 'read', _no_read)
        try:
            assert engine.render_page(0) is None
        finally:
            engine.close()

    def test_cover_prechecks_entry_size(self, cbz_file, monkeypatch):
        class _HugeInfo:
            file_size = 10 ** 12

        def _no_read(self, name):
            raise AssertionError('超大封面不应被读取')

        monkeypatch.setattr(zipfile.ZipFile, 'getinfo', lambda self, name: _HugeInfo())
        monkeypatch.setattr(zipfile.ZipFile, 'read', _no_read)
        assert CbzParser.get_cover_image(cbz_file) is None


# ── RTF ──

class TestRtfParser:
    def test_parse_plain_text(self, rtf_file):
        result = RtfParser().parse(rtf_file)
        assert len(result.chapters) >= 1
        text = ''.join(c.content for c in result.chapters)
        assert 'Hello RTF world.' in text
        assert 'Second line.' in text
        assert '<p>' in result.chapters[0].html_content

    def test_inspect_file(self, rtf_file):
        meta = RtfParser.inspect_file(rtf_file)
        assert meta['chapter_count'] >= 1
        assert meta['word_count'] > 0
