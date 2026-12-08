"""解析器工厂模块

提供解析器的注册、查找和便捷访问。
使用装饰器注册模式，新增格式只需添加 @register_parser 装饰器即可。
"""
from typing import List, Optional

from .base_parser import BaseParser
from .registry import get_registry

# 导入即注册：各模块用 @register_parser 装饰器把解析器写进注册表，不能删
from . import (  # noqa: F401
    txt_parser, epub_parser, md_parser, mobi_parser, pdf_parser,
    docx_parser, html_parser, fb2_parser, cbz_parser, rtf_parser,
)

__all__ = [
    'ParserFactory', 'get_parser_for_file',
    # 让「导入即注册」的模块名进入 __all__，静态检查才不会把它当成无用导入
    'txt_parser', 'epub_parser', 'md_parser', 'mobi_parser', 'pdf_parser',
    'docx_parser', 'html_parser', 'fb2_parser', 'cbz_parser', 'rtf_parser',
]


class ParserFactory:
    """解析器工厂 - 管理所有已注册的解析器"""

    def __init__(self):
        self._parsers: List[BaseParser] = get_registry()

    def get_parser(self, file_path: str) -> Optional[BaseParser]:
        for parser in self._parsers:
            if parser.supports(file_path):
                return parser
        return None

    def get_supported_extensions(self) -> List[str]:
        extensions = []
        for parser in self._parsers:
            for ext in parser.extensions:
                if ext not in extensions:
                    extensions.append(ext)
        return extensions

    def is_supported(self, file_path: str) -> bool:
        return self.get_parser(file_path) is not None


_factory: Optional[ParserFactory] = None


def _get_factory() -> ParserFactory:
    global _factory
    if _factory is None:
        _factory = ParserFactory()
    return _factory


def get_parser_for_file(file_path: str) -> Optional[BaseParser]:
    return _get_factory().get_parser(file_path)
