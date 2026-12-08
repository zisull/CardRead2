"""DOCX 格式解析器

用 mammoth（BSD-2-Clause）把 Word 的语义结构转成 HTML：
标题变成 h1~h6、段落变成 p、列表和表格保持原结构，图片内嵌为 data URL。
不依赖 Word/LibreOffice 等外部二进制，也不做版式还原。

章节切分复用 html_clean：优先按 h1/h2 切，便于目录和进度 HUD 定位。
"""
import base64
import os
import re
import zipfile
from pathlib import Path
from typing import Dict, List, Optional

from bs4 import BeautifulSoup
from loguru import logger

from src.config import MAX_EPUB_SINGLE_IMAGE

from . import html_clean
from .base_parser import BaseParser, ChapterData, ParseResult
from .registry import register_parser

try:
    import mammoth
except Exception:  # pragma: no cover - 依赖缺失时其余格式仍可启动
    mammoth = None

_HEADING_STYLE_RE = re.compile(r'Heading\s*([1-6])', re.IGNORECASE)


def _convert_image(image) -> Dict[str, str]:
    """把 DOCX 内嵌图片转成 data URL；超过单图上限时跳过"""
    with image.open() as image_bytes:
        data = image_bytes.read()
    if not data or len(data) > MAX_EPUB_SINGLE_IMAGE:
        return {}
    mime = image.content_type or 'image/png'
    encoded = base64.b64encode(data).decode('ascii')
    return {'src': f'data:{mime};base64,{encoded}'}


@register_parser
class DocxParser(BaseParser):
    """DOCX 格式解析器"""

    @property
    def extensions(self) -> List[str]:
        return ['.docx']

    def supports(self, file_path: str) -> bool:
        return Path(file_path).suffix.lower() in self.extensions

    def parse(self, file_path: str, colors: dict = None) -> ParseResult:
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"文件不存在: {file_path}")
        if mammoth is None:
            raise ValueError("DOCX 组件未安装，请先安装 mammoth")

        logger.debug(f"解析 DOCX: {file_path}")
        try:
            with open(file_path, 'rb') as docx_file:
                result = mammoth.convert_to_html(
                    docx_file,
                    convert_image=mammoth.images.img_element(_convert_image),
                )
        except Exception as e:
            logger.error(f"转换 DOCX 失败: {e}")
            raise ValueError(f"无法读取 DOCX 文件: {e}") from e

        for message in result.messages:
            logger.debug(f"DOCX 转换提示: {message}")

        html = (result.value or '').strip()
        if not html:
            raise ValueError("DOCX 文件中没有找到可读内容")

        soup = BeautifulSoup(html, 'lxml')
        sections = html_clean.split_into_sections(soup, default_title='正文')
        chapters = self._build_chapters(sections)
        if not chapters:
            raise ValueError("DOCX 文件中没有找到可读内容")

        return ParseResult(
            title=Path(file_path).stem,
            chapters=chapters,
            encoding='utf-8',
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

    @classmethod
    def inspect_file(cls, file_path: str) -> Dict[str, object]:
        """目录扫描用的轻量元数据：不跑 mammoth，只读 document.xml 估算"""
        with zipfile.ZipFile(file_path, 'r') as zf:
            xml = zf.read('word/document.xml').decode('utf-8', errors='ignore')
        text = re.sub(r'<[^>]+>', ' ', xml)
        word_count = len([c for c in text if not c.isspace()])
        headings = len(_HEADING_STYLE_RE.findall(xml))
        return {
            'encoding': 'utf-8',
            'chapter_count': max(1, headings or 1),
            'word_count': word_count,
        }

    @classmethod
    def get_cover_image(cls, file_path: str) -> Optional[str]:
        """取 DOCX 里第一张图片作为封面（没有则返回空）"""
        try:
            if mammoth is None:
                return None
            with open(file_path, 'rb') as docx_file:
                result = mammoth.convert_to_html(
                    docx_file,
                    convert_image=mammoth.images.img_element(_convert_image),
                )
            soup = BeautifulSoup(result.value or '', 'html.parser')
            img = soup.find('img')
            src = img.get('src', '') if img else ''
            return src if src.startswith('data:') else None
        except Exception as e:
            logger.debug(f"提取 DOCX 封面失败: {e}")
            return None
