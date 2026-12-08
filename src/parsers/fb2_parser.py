"""FB2（FictionBook 2）格式解析器

用 lxml 直接读取 XML，把 FB2 语义映射成阅读器可渲染的 HTML：
- <section> 作为章节，嵌套 section 降级为小节标题；
- <title> 映射为 h2/h3…，<p>、<v> 映射为段落；
- <image l:href="#id"> 从文末 <binary> 解出 base64 data URL；
- 封面取 <coverpage> 引用的图片。

不使用外部转换工具，也不重新排版。
"""
import base64
import os
import re
from pathlib import Path
from typing import Dict, List, Optional

from bs4 import BeautifulSoup
from loguru import logger
from lxml import etree

from src.config import MAX_EPUB_SINGLE_IMAGE

from . import html_clean
from .base_parser import BaseParser, ChapterData, ParseResult
from .registry import register_parser

_INLINE_TAGS = {
    'emphasis': 'em',
    'strong': 'strong',
    'sub': 'sub',
    'sup': 'sup',
    'strikethrough': 's',
    'code': 'code',
    'style': 'span',
}
_CONTAINER_TAGS = {'epigraph', 'annotation', 'poem', 'stanza', 'cite', 'text-author'}


def _local(tag) -> str:
    if not isinstance(tag, str):
        return ''
    return etree.QName(tag).localname.lower()


def _attr(element, name: str) -> str:
    for key, value in element.attrib.items():
        if _local(key) == name:
            return value
    return ''


def _text(element) -> str:
    return re.sub(r'\s+', ' ', ''.join(element.itertext())).strip()


@register_parser
class Fb2Parser(BaseParser):
    """FB2 格式解析器"""

    @property
    def extensions(self) -> List[str]:
        return ['.fb2']

    def supports(self, file_path: str) -> bool:
        return Path(file_path).suffix.lower() in self.extensions

    def parse(self, file_path: str, colors: dict = None) -> ParseResult:
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"文件不存在: {file_path}")

        logger.debug(f"解析 FB2: {file_path}")
        root = self._read_xml(file_path)
        binaries = self._read_binaries(root)
        title = self._book_title(root) or Path(file_path).stem

        chapters: List[ChapterData] = []
        for body in self._main_bodies(root):
            sections = [child for child in body if _local(child.tag) == 'section']
            if sections:
                for section in sections:
                    chapters.append(self._chapter_from_section(section, binaries, len(chapters)))
            else:
                fragment = self._render_blocks(body, binaries, 2)
                if fragment.strip():
                    chapters.append(self._make_chapter('正文', fragment))

        if not chapters:
            raise ValueError("FB2 文件中没有找到可读内容")

        return ParseResult(
            title=title,
            chapters=chapters,
            encoding='utf-8',
            cover_data=self._cover(root, binaries),
        )

    # ── XML 读取 ──

    @staticmethod
    def _read_xml(file_path: str):
        parser = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)
        try:
            return etree.parse(file_path, parser).getroot()
        except (etree.XMLSyntaxError, OSError) as e:
            raise ValueError(f"无法读取 FB2 文件: {e}") from e

    @staticmethod
    def _main_bodies(root) -> list:
        bodies = [child for child in root if _local(child.tag) == 'body']
        if not bodies:
            return []
        main = [b for b in bodies if _attr(b, 'name').lower() != 'notes']
        return main or bodies

    @staticmethod
    def _book_title(root) -> str:
        for info in root.iter():
            if _local(info.tag) != 'title-info':
                continue
            for child in info:
                if _local(child.tag) == 'book-title':
                    title = _text(child)
                    if title:
                        return title
        return ''

    # ── 图片 ──

    @staticmethod
    def _read_binaries(root) -> Dict[str, str]:
        binaries: Dict[str, str] = {}
        for element in root.iter():
            if _local(element.tag) != 'binary':
                continue
            binary_id = _attr(element, 'id')
            payload = (element.text or '').strip()
            if not binary_id or not payload:
                continue
            try:
                data = base64.b64decode(payload, validate=False)
            except (ValueError, TypeError):
                continue
            if not data or len(data) > MAX_EPUB_SINGLE_IMAGE:
                continue
            mime = _attr(element, 'content-type') or 'image/jpeg'
            binaries[binary_id] = f'data:{mime};base64,{payload}'
        return binaries

    @staticmethod
    def _cover(root, binaries: Dict[str, str]) -> str:
        for element in root.iter():
            if _local(element.tag) != 'coverpage':
                continue
            for child in element:
                if _local(child.tag) == 'image':
                    href = _attr(child, 'href').lstrip('#')
                    if href in binaries:
                        return binaries[href]
        return ''

    def _image(self, element, binaries: Dict[str, str]) -> str:
        href = _attr(element, 'href').lstrip('#')
        return binaries.get(href, '')

    # ── 章节与渲染 ──

    def _chapter_from_section(self, section, binaries: Dict[str, str], index: int) -> ChapterData:
        title = self._section_title(section) or f"第{index + 1}节"
        fragment = self._render_section(section, binaries, 1)
        return self._make_chapter(title, fragment)

    @staticmethod
    def _make_chapter(title: str, fragment: str) -> ChapterData:
        text = html_clean.extract_text(BeautifulSoup(fragment, 'html.parser'))
        return ChapterData(title=title, content=text, html_content=fragment)

    @staticmethod
    def _section_title(section) -> str:
        for child in section:
            if _local(child.tag) != 'title':
                continue
            parts = [_text(paragraph) for paragraph in child
                     if _local(paragraph.tag) == 'p']
            title = ' '.join(part for part in parts if part)
            if title:
                return title
        return ''

    def _render_section(self, section, binaries: Dict[str, str], level: int) -> str:
        heading_level = min(max(level, 1), 6)
        parts = []
        for child in section:
            name = _local(child.tag)
            if name == 'title':
                title_html = '<br>'.join(
                    self._render_inline(paragraph, binaries)
                    for paragraph in child if _local(paragraph.tag) == 'p'
                )
                if title_html:
                    parts.append(f'<h{heading_level}>{title_html}</h{heading_level}>')
            elif name == 'section':
                parts.append(self._render_section(child, binaries, heading_level + 1))
            else:
                parts.append(self._render_block(child, binaries, heading_level))
        return ''.join(part for part in parts if part)

    def _render_blocks(self, parent, binaries: Dict[str, str], level: int) -> str:
        return ''.join(self._render_block(child, binaries, level) for child in parent)

    def _render_block(self, element, binaries: Dict[str, str], level: int) -> str:
        name = _local(element.tag)
        if name == 'p' or name == 'v':
            return f'<p>{self._render_inline(element, binaries)}</p>'
        if name == 'subtitle':
            heading_level = min(max(level, 1), 6)
            return f'<h{heading_level}>{self._render_inline(element, binaries)}</h{heading_level}>'
        if name == 'image':
            src = self._image(element, binaries)
            return f'<p><img src="{src}" alt=""></p>' if src else ''
        if name == 'empty-line':
            return '<p><br></p>'
        if name == 'table':
            return f'<table>{self._render_blocks(element, binaries, level)}</table>'
        if name == 'tr':
            return f'<tr>{self._render_blocks(element, binaries, level)}</tr>'
        if name in ('td', 'th'):
            return f'<{name}>{self._render_inline(element, binaries)}</{name}>'
        if name in _CONTAINER_TAGS:
            return self._render_blocks(element, binaries, level)
        if name == 'section':
            return self._render_section(element, binaries, level + 1)
        return ''

    def _render_inline(self, element, binaries: Dict[str, str]) -> str:
        parts = []
        if element.text:
            parts.append(self._escape(element.text))
        for child in element:
            name = _local(child.tag)
            if name == 'image':
                src = self._image(child, binaries)
                if src:
                    parts.append(f'<img src="{src}" alt="">')
            elif name == 'a':
                href = _attr(child, 'href')
                inner = self._render_inline(child, binaries)
                if href.startswith('#'):
                    parts.append(f'<a href="{self._escape(href)}">{inner}</a>')
                else:
                    parts.append(inner)
            elif name in _INLINE_TAGS:
                tag = _INLINE_TAGS[name]
                parts.append(f'<{tag}>{self._render_inline(child, binaries)}</{tag}>')
            else:
                parts.append(self._render_inline(child, binaries))
            if child.tail:
                parts.append(self._escape(child.tail))
        return ''.join(parts)

    @staticmethod
    def _escape(text: str) -> str:
        return (text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;'))

    @classmethod
    def inspect_file(cls, file_path: str) -> Dict[str, object]:
        """目录扫描用轻量元数据：章节数 + 正文字数（跳过 base64 图片）"""
        root = cls._read_xml(file_path)
        sections = sum(
            1 for body in cls._main_bodies(root)
            for child in body if _local(child.tag) == 'section'
        )
        words = 0
        for element in root.iter():
            if _local(element.tag) == 'binary':
                continue
            for chunk in (element.text, element.tail):
                if chunk:
                    words += len([c for c in chunk if not c.isspace()])
        return {
            'encoding': 'utf-8',
            'chapter_count': max(1, sections or 1),
            'word_count': words,
        }

    def get_cover_image(self, file_path: str) -> Optional[str]:
        try:
            root = self._read_xml(file_path)
            return self._cover(root, self._read_binaries(root)) or None
        except Exception as e:
            logger.debug(f"提取 FB2 封面失败: {e}")
            return None
