"""RTF 格式解析器

用 striprtf（BSD-3-Clause）提取纯文本，再复用 TXT 的章节分割与渲染逻辑。
RTF 的字体、颜色等版式不保留，只保证正文可读、章节可导航。
"""
import os
from pathlib import Path
from typing import Dict, List

from loguru import logger

from src.utils.text_parser import TextParser

from .base_parser import BaseParser, ChapterData, ParseResult
from .registry import register_parser
from .txt_parser import TxtParser

try:
    from striprtf.striprtf import rtf_to_text
except Exception:  # pragma: no cover
    rtf_to_text = None


def _read_plain_text(file_path: str) -> str:
    if rtf_to_text is None:
        raise ValueError("RTF 组件未安装，请先安装 striprtf")
    # RTF 是 ASCII 控制字 + 按代码页转义的字节流，用 latin-1 保留原始字节映射，
    # 由 striprtf 依据 \ansicpg 与 \uN 还原字符
    with open(file_path, 'r', encoding='latin-1', errors='ignore') as f:
        raw = f.read()
    return rtf_to_text(raw, errors='ignore')


@register_parser
class RtfParser(BaseParser):
    """RTF 格式解析器"""

    @property
    def extensions(self) -> List[str]:
        return ['.rtf']

    def supports(self, file_path: str) -> bool:
        return Path(file_path).suffix.lower() in self.extensions

    def parse(self, file_path: str, colors: dict = None) -> ParseResult:
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"文件不存在: {file_path}")

        logger.debug(f"解析 RTF: {file_path}")
        text = _read_plain_text(file_path)
        if not text or not text.strip():
            raise ValueError("RTF 文件中没有找到可读内容")

        renderer = TxtParser()
        chapters = []
        for raw in TextParser.parse_chapters(text):
            title = TextParser.get_chapter_title(raw)
            chapters.append(ChapterData(
                title=title,
                content=raw,
                html_content=renderer._txt_to_html(raw, title),
            ))

        return ParseResult(
            title=Path(file_path).stem,
            chapters=chapters,
            encoding='utf-8',
        )

    @classmethod
    def inspect_file(cls, file_path: str) -> Dict[str, object]:
        text = _read_plain_text(file_path)
        content = text or ''
        chapters = [c for c in TextParser.parse_chapters(content) if c.strip()]
        words = len([c for c in content if not c.isspace()])
        return {
            'encoding': 'utf-8',
            'chapter_count': max(1, len(chapters)),
            'word_count': words,
        }
