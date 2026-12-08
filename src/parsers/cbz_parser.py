"""CBZ（漫画压缩包）格式解析器

CBZ 本质是一个装满图片的 zip（CBR 需要外部 RAR 二进制，不在支持范围）。
解析阶段只列出页面，不把图片读进内存；阅读窗口通过 CbzEngine 按需解压
单页图片，再由本地 media_server 以 http 提供，避免 base64 撑大缓存。
"""
import base64
import mimetypes
import os
import re
import zipfile
from pathlib import Path
from typing import Dict, List, Optional

from loguru import logger

from src.config import MAX_IMAGE_SIZE

from .base_parser import BaseParser, ChapterData, ParseResult
from .registry import register_parser

IMAGE_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp')


def natural_key(name: str):
    return [int(part) if part.isdigit() else part.lower()
            for part in re.split(r'(\d+)', name)]


def list_page_names(zf: zipfile.ZipFile) -> List[str]:
    """按自然顺序返回压缩包内的图片条目"""
    names = []
    for name in zf.namelist():
        if name.endswith('/'):
            continue
        if '__MACOSX' in name:
            continue
        basename = os.path.basename(name)
        if not basename or basename.startswith('.'):
            continue
        if Path(basename).suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        names.append(name)
    names.sort(key=natural_key)
    return names


@register_parser
class CbzParser(BaseParser):
    """CBZ 漫画格式解析器（按页建模）"""

    @property
    def extensions(self) -> List[str]:
        return ['.cbz']

    def supports(self, file_path: str) -> bool:
        return Path(file_path).suffix.lower() in self.extensions

    def parse(self, file_path: str, colors: dict = None) -> ParseResult:
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"文件不存在: {file_path}")

        logger.debug(f"解析 CBZ: {file_path}")
        try:
            with zipfile.ZipFile(file_path, 'r') as zf:
                names = list_page_names(zf)
        except (zipfile.BadZipFile, OSError) as e:
            raise ValueError(f"无法读取 CBZ 文件: {e}") from e

        if not names:
            raise ValueError("CBZ 压缩包中没有找到图片页面")

        chapters = [ChapterData(title=f"第 {i + 1} 页", content="")
                    for i in range(len(names))]
        return ParseResult(
            title=Path(file_path).stem,
            chapters=chapters,
            encoding='binary',
        )

    @classmethod
    def inspect_file(cls, file_path: str) -> Dict[str, object]:
        with zipfile.ZipFile(file_path, 'r') as zf:
            pages = len(list_page_names(zf))
        return {
            'encoding': 'binary',
            'chapter_count': max(1, pages),
            'word_count': 0,
        }

    @classmethod
    def get_cover_image(cls, file_path: str) -> Optional[str]:
        """第一张图片作为封面（超过封面大小上限则跳过）"""
        try:
            with zipfile.ZipFile(file_path, 'r') as zf:
                names = list_page_names(zf)
                if not names:
                    return None
                # 先看解压后声明大小，避免为一张超大封面把整条数据读进内存
                if zf.getinfo(names[0]).file_size >= MAX_IMAGE_SIZE:
                    return None
                data = zf.read(names[0])
                if not data or len(data) >= MAX_IMAGE_SIZE:
                    return None
                mime = mimetypes.guess_type(names[0])[0] or 'image/jpeg'
                return f'data:{mime};base64,{base64.b64encode(data).decode("ascii")}'
        except Exception as e:
            logger.debug(f"提取 CBZ 封面失败: {e}")
            return None
