"""HTML / HTM / XHTML 格式解析器

用 BeautifulSoup4 + lxml 读取单文件网页，正文清洗直接复用 EPUB 的共享规则
（html_clean），因此脚本、事件属性、空段落等处理与 EPUB 完全一致。

本地相对路径的图片会内嵌为 data URL：阅读窗口是 file:// 页面，直接引用
书籍目录下的相对路径会解析到阅读器自己的目录而失效。
"""
import base64
import mimetypes
import os
from html import escape as html_escape
from pathlib import Path
from typing import Dict, List
from urllib.parse import unquote

from bs4 import BeautifulSoup
from loguru import logger

from src.config import MAX_CHAPTER_IMAGE_TOTAL, MAX_EPUB_SINGLE_IMAGE

from . import html_clean
from .base_parser import BaseParser, ChapterData, ParseResult
from .registry import register_parser

_SCAN_SAMPLE = 512 * 1024


def _guess_mime(path: str) -> str:
    mime = mimetypes.guess_type(path)[0]
    return mime if mime and mime.startswith('image/') else 'image/png'


@register_parser
class HtmlParser(BaseParser):
    """HTML / HTM / XHTML 格式解析器"""

    @property
    def extensions(self) -> List[str]:
        return ['.html', '.htm', '.xhtml']

    def supports(self, file_path: str) -> bool:
        return Path(file_path).suffix.lower() in self.extensions

    def parse(self, file_path: str, colors: dict = None) -> ParseResult:
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"文件不存在: {file_path}")

        logger.debug(f"解析 HTML: {file_path}")
        with open(file_path, 'rb') as f:
            raw = f.read()
        if not raw.strip():
            raise ValueError("HTML 文件中没有找到可读内容")

        soup = BeautifulSoup(raw, 'lxml')
        self._inline_local_images(soup, os.path.dirname(os.path.abspath(file_path)))

        sections = html_clean.split_into_sections(soup, default_title=Path(file_path).stem)
        chapters = self._build_chapters(sections)
        if not chapters:
            raise ValueError("HTML 文件中没有找到可读内容")

        return ParseResult(
            title=Path(file_path).stem,
            chapters=chapters,
            encoding='utf-8',
        )

    @staticmethod
    def build_standalone_html(title: str, chapters: List[ChapterData]) -> str:
        """把解析结果重建成自包含 HTML

        单个 HTML 的图片通常是同目录的外部文件，导入时只复制 .html 会丢图。
        导入阶段已经把本地图片内嵌成 data URL，这里把它们落进一个文件，
        阅读时就不依赖原书籍目录。
        """
        body = '\n'.join(ch.html_content for ch in chapters if ch.html_content)
        return (
            '<!DOCTYPE html><html><head><meta charset="utf-8">'
            f'<title>{html_escape(title or "")}</title></head><body>'
            f'{body}</body></html>'
        )

    @staticmethod
    def _build_chapters(sections) -> List[ChapterData]:
        chapters = []
        for title, fragment in sections:
            text = html_clean.extract_text(BeautifulSoup(fragment, 'html.parser'))
            if not text and '<img' not in fragment:
                continue
            chapters.append(ChapterData(
                title=title or '正文',
                content=text,
                html_content=fragment,
            ))
        return chapters

    @staticmethod
    def _inline_local_images(soup, base_dir: str) -> None:
        total = 0
        for img in soup.find_all('img'):
            src = (img.get('src') or '').strip()
            if not src or src.startswith(('data:', 'http://', 'https://', '//')):
                continue
            if total >= MAX_CHAPTER_IMAGE_TOTAL:
                img.decompose()
                continue
            local_path = src.split('#', 1)[0].split('?', 1)[0]
            if local_path.startswith('file://'):
                local_path = local_path[7:]
            local_path = unquote(local_path)
            candidate = os.path.normpath(os.path.join(base_dir, local_path))
            if not os.path.isfile(candidate):
                continue
            try:
                size = os.path.getsize(candidate)
                if size > MAX_EPUB_SINGLE_IMAGE or total + size > MAX_CHAPTER_IMAGE_TOTAL:
                    logger.warning(f"HTML 图片过大，跳过: {src}")
                    img.decompose()
                    continue
                with open(candidate, 'rb') as f:
                    data = f.read()
                total += size
                encoded = base64.b64encode(data).decode('ascii')
                img['src'] = f'data:{_guess_mime(candidate)};base64,{encoded}'
            except OSError as e:
                logger.debug(f"读取 HTML 图片失败: {src}: {e}")

    @classmethod
    def inspect_file(cls, file_path: str) -> Dict[str, object]:
        """目录扫描用轻量元数据（大文件只采样开头，按体积换算字数）"""
        size = os.path.getsize(file_path)
        with open(file_path, 'rb') as f:
            raw = f.read(min(size, _SCAN_SAMPLE))
        soup = BeautifulSoup(raw, 'lxml')
        text = html_clean.extract_text(soup)
        words = len([c for c in text if not c.isspace()])
        if size > len(raw) and raw:
            words = int(words * size / len(raw))
        headings = 0
        for level in ('h1', 'h2'):
            count = len(soup.find_all(level))
            if count >= 2:
                headings = count
                break
            headings = headings or count
        return {
            'encoding': 'utf-8',
            'chapter_count': max(1, headings or 1),
            'word_count': words,
        }
