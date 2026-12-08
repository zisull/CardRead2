"""PDF 格式解析器

首版只做「能读、能翻页、有进度、有目录」，因此这里不把 PDF 重排成文本章节：
- 解析阶段只取页数、元数据标题和采样字数，页面正文由 PdfEngine 按需渲染成图片；
- 每页生成一个空的 ChapterData，让书架的「章节数」直接等于页数；
- 字号、页眉页脚、多栏、扫描件等版式问题都交给原页面渲染，避免重排失真。

依赖 pypdfium2（Apache-2.0 / BSD-3-Clause）与 Pillow（MIT-CMU），均为宽松许可。
"""
import os
import re
from pathlib import Path
from typing import Dict, List

from loguru import logger

from .base_parser import BaseParser, ChapterData, ParseResult
from .registry import register_parser

try:
    import pypdfium2 as _pdfium
except Exception:  # pragma: no cover - 依赖缺失时让应用其余格式仍可启动
    _pdfium = None

# 导入时采样多少页估算字数；扫描件取不到文字时返回 0
_SAMPLE_PAGES = 6


def is_available() -> bool:
    """PDF 组件是否可用（打包/开发环境未装 pypdfium2 时为 False）"""
    return _pdfium is not None


def _require_pdfium():
    if _pdfium is None:
        raise ValueError("PDF 组件未安装，请先安装 pypdfium2")
    return _pdfium


def _open_document(file_path: str):
    pdfium = _require_pdfium()
    try:
        doc = pdfium.PdfDocument(file_path, password=None)
    except Exception as e:
        message = str(e).lower()
        if 'password' in message or 'encrypt' in message:
            raise ValueError("PDF 已加密，首版暂不支持需要密码的文档") from e
        raise ValueError(f"无法读取 PDF: {e}") from e
    if len(doc) <= 0:
        doc.close()
        raise ValueError("PDF 没有可显示的页面，可能已加密或文件损坏")
    return doc


def _page_text(doc, index: int) -> str:
    page = textpage = None
    try:
        page = doc[index]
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


def _sample_word_count(doc, page_count: int) -> int:
    """均匀采样若干页，按非空白字符数估算全书字数

    扫描件取不到文字，返回 0；书架显示 0 字不影响阅读。
    """
    if page_count <= 0:
        return 0
    if page_count == 1:
        indexes = [0]
    else:
        indexes = sorted({round(i * (page_count - 1) / (_SAMPLE_PAGES - 1))
                          for i in range(_SAMPLE_PAGES)})
    total = sampled = 0
    for index in indexes:
        text = _page_text(doc, index)
        if not text:
            continue
        total += len(re.sub(r'\s+', '', text))
        sampled += 1
    if sampled == 0:
        return 0
    return int(total / sampled * page_count)


def _metadata_title(doc) -> str:
    try:
        metadata = doc.get_metadata_dict(skip_empty=True)
    except Exception:
        return ''
    for key in ('Title', 'title'):
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ''


@register_parser
class PdfParser(BaseParser):
    """PDF 格式解析器（按页建模）"""

    @property
    def extensions(self) -> List[str]:
        return ['.pdf']

    def supports(self, file_path: str) -> bool:
        return Path(file_path).suffix.lower() in self.extensions

    def parse(self, file_path: str, colors: dict = None) -> ParseResult:
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"文件不存在: {file_path}")

        logger.debug(f"解析 PDF: {file_path}")
        doc = _open_document(file_path)
        try:
            page_count = len(doc)
            title = _metadata_title(doc) or Path(file_path).stem
            word_count = _sample_word_count(doc, page_count)
            # 空正文的页占位，章节数 = 页数；真正内容由阅读窗口按页渲染
            chapters = [ChapterData(title=f"第 {i + 1} 页", content="")
                        for i in range(page_count)]
            return ParseResult(
                title=title,
                chapters=chapters,
                encoding='binary',
                word_count_hint=word_count,
            )
        finally:
            doc.close()

    @classmethod
    def inspect_file(cls, file_path: str) -> Dict[str, object]:
        """目录扫描用轻量元数据：页数、估算字数、元数据标题"""
        doc = _open_document(file_path)
        try:
            page_count = len(doc)
            return {
                'page_count': page_count,
                'word_count': _sample_word_count(doc, page_count),
                'title': _metadata_title(doc),
            }
        finally:
            doc.close()
