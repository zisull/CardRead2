"""书籍管理模块

负责书籍的导入、删除、验证和书架管理。
"""
import os
import re
import shutil
from pathlib import Path
from typing import List, Optional, Dict, Any

from loguru import logger

from src.models.book import Book
from src.parsers.parser_factory import get_parser_for_file
from src.utils.text_parser import TextParser
from src.utils.encoding import EncodingDetector
from src.config import (
    CBZ_EXTENSIONS, DOCX_EXTENSIONS, EPUB_EXTENSIONS, FB2_EXTENSIONS,
    HTML_EXTENSIONS, MARKDOWN_EXTENSIONS, MOBI_EXTENSIONS, PDF_EXTENSIONS,
    PRESERVED_BOOK_EXTENSIONS, RTF_EXTENSIONS, SCAN_SAMPLE_SIZE,
    SUPPORTED_EXTENSIONS,
)

_INSPECT_EXTENSIONS = (DOCX_EXTENSIONS | HTML_EXTENSIONS | FB2_EXTENSIONS |
                       CBZ_EXTENSIONS | RTF_EXTENSIONS)


class BookManager:
    """书籍管理器

    负责书籍的增删改查和文件验证。
    使用 DataStore（数据库）存储书籍数据。

    Attributes:
        books_dir: 书籍存放目录
        data_store: 数据存储管理器
    """

    def __init__(self, books_dir: str, data_store=None):
        """初始化书籍管理器

        Args:
            books_dir: 书籍存放目录
            data_store: DataStore 实例，用于数据库操作
        """
        self.books_dir = books_dir
        self.data_store = data_store
        self._encoding_detector = EncodingDetector()

    def import_book(self, file_path: str, book_name_override: Optional[str] = None) -> Optional[Book]:
        """导入书籍

        根据文件格式采用不同策略：
        - TXT 等文本格式：转码为 UTF-8 TXT 存档
        - EPUB/MD 等格式：保留原格式文件存档

        Args:
            file_path: 文件路径
            book_name_override: 指定书名（如拖拽上传时临时文件名无意义，需传入真实文件名）

        Returns:
            Book 对象，失败返回 None
        """
        if not Path(file_path).is_file():
            logger.warning(f"[导入] 文件不存在: {file_path}")
            return None

        # 规范化源文件路径
        abs_file_path = str(Path(file_path).resolve())

        # 优先使用覆盖书名（拖拽上传场景），否则从文件路径推导
        raw_name = book_name_override if book_name_override is not None else Path(file_path).stem
        book_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', raw_name).strip('. ')
        ext = Path(file_path).suffix.lower()

        if self.has_book(book_name):
            logger.debug(f"[导入] 书籍已存在: {book_name}")
            return self.get_book(book_name)

        parser = get_parser_for_file(file_path)
        if not parser:
            logger.warning(f"[导入] 无匹配解析器: {file_path}")
            return None

        try:
            result = parser.parse(file_path)

            # 统一使用文件名作为书名，不使用解析器标题覆盖
            noise = {'未知', 'unknown', 'untitled', 'null', 'none', '正文', '内容'}
            parsed_title = (result.title or '').strip()
            if parsed_title and parsed_title.lower() in noise:
                logger.debug(f"[导入] 忽略解析器噪声标题: {parsed_title}")

            # 计算目标路径
            if ext in PRESERVED_BOOK_EXTENSIONS:
                dest_path = str(Path(self.books_dir) / (book_name + ext))
            else:
                dest_path = str(Path(self.books_dir) / (book_name + ".txt"))

            # 规范化路径并验证
            dest_path = str(Path(dest_path).resolve())
            abs_books_dir = str(Path(self.books_dir).resolve())

            # 验证目标路径在允许的目录范围内
            if not dest_path.startswith(abs_books_dir + os.sep):
                logger.warning(f"[导入] 目标路径超出允许范围: {dest_path}")
                return None

            # 处理文件名冲突
            if Path(dest_path).exists():
                stem = Path(dest_path).stem
                suffix = Path(dest_path).suffix
                parent = Path(dest_path).parent
                counter = 1
                while Path(parent / f"{stem}_{counter}{suffix}").exists():
                    counter += 1
                dest_path = str(parent / f"{stem}_{counter}{suffix}")

            # 复制或写入文件
            if ext in HTML_EXTENSIONS and hasattr(parser, 'build_standalone_html'):
                # HTML 的图片是同目录外部文件，只复制 .html 会丢图；
                # 写入已内嵌图片的自包含版本，阅读时不再依赖原目录。
                with open(dest_path, 'w', encoding='utf-8') as f:
                    f.write(parser.build_standalone_html(book_name, result.chapters))
            elif ext in PRESERVED_BOOK_EXTENSIONS:
                shutil.copy2(abs_file_path, dest_path)
            else:
                with open(dest_path, 'w', encoding='utf-8') as f:
                    f.write(result.all_content)

            file_size = Path(dest_path).stat().st_size

            from datetime import datetime
            book_data = {
                'name': book_name,
                'file_path': str(Path(dest_path).resolve()),
                'original_encoding': result.encoding,
                'total_chapters': result.chapter_count,
                'file_size': file_size,
                'word_count': result.total_word_count,
                'added_time': datetime.now().isoformat(),
            }

            if self.data_store and not self.data_store.add_book(book_data):
                # 文件已落盘但入库失败：交给下面的 except 清理文件，不能返回"成功"
                raise RuntimeError('写入书库数据库失败')

            book = Book.from_dict(book_name, book_data)
            logger.info(f"导入成功: {book_name}")
            return book

        except Exception as e:
            if 'dest_path' in locals() and Path(dest_path).exists():
                try:
                    os.remove(dest_path)
                except OSError:
                    pass
            logger.error(f"导入失败: {book_name}: {type(e).__name__}: {e}")
            return None

    def rename_book(self, old_name: str, new_name: str) -> Optional[str]:
        """重命名书籍（物理文件 + 记录 + 书签/进度，同一本书的关联数据一并迁移）

        Args:
            old_name: 原书名
            new_name: 期望的新书名，内部会清洗非法字符

        Returns:
            实际生效的书名（可能与传入不同）；失败返回 None
        """
        book = self.get_book(old_name)
        if not book or old_name == new_name:
            return None
        clean_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', new_name).strip('. ')
        if not clean_name or self.has_book(clean_name):
            return None
        old_path = book.file_path
        ext = Path(old_path).suffix
        new_path = str(Path(self.books_dir) / (clean_name + ext))
        if Path(new_path).exists():
            return None
        try:
            os.rename(old_path, new_path)
        except OSError:
            return None

        if self.data_store:
            if not self.data_store.rename_book(old_name, clean_name, new_path):
                # 库内更新失败则回滚物理文件名，避免文件与记录指向不一致
                try:
                    os.rename(new_path, old_path)
                except OSError:
                    logger.error(f"重命名回滚失败，文件已改名但记录未更新: {new_path} -> {old_path}")
                return None
        return clean_name

    def remove_book(self, name: str, delete_file: bool = False) -> bool:
        """移除书籍

        Args:
            name: 书籍名称
            delete_file: 是否删除文件

        Returns:
            是否移除成功
        """
        book = self.get_book(name)
        if not book:
            return False

        if delete_file and book.file_exists():
            try:
                os.remove(book.file_path)
            except OSError:
                pass

        if self.data_store:
            return self.data_store.remove_book(name)
        return False

    def clear_all_books(self, delete_files: bool = True) -> int:
        """清空所有书籍

        Args:
            delete_files: 是否同时删除书籍物理文件

        Returns:
            实际删除的物理文件数量
        """
        deleted_files = 0
        if delete_files:
            books = self.get_all_books_list()
            for book in books:
                if book.file_exists():
                    try:
                        os.remove(book.file_path)
                        deleted_files += 1
                    except OSError as e:
                        logger.warning(f"删除书籍文件失败 [{book.name}]: {e}")
        if self.data_store:
            self.data_store.clear_all_books()
        return deleted_files

    def get_book(self, name: str) -> Optional[Book]:
        """获取书籍

        Args:
            name: 书籍名称

        Returns:
            Book 对象，不存在返回 None
        """
        if self.data_store:
            data = self.data_store.get_book(name)
            if data:
                return Book.from_dict(name, data)
        return None

    def get_all_books_list(self) -> List[Book]:
        """获取所有书籍列表

        Returns:
            书籍列表
        """
        if self.data_store:
            books_data = self.data_store.get_books()
            return [Book.from_dict(d['name'], d) for d in books_data]
        return []

    def get_book_names(self) -> List[str]:
        """获取所有书籍名称

        Returns:
            书籍名称列表
        """
        if self.data_store:
            books_data = self.data_store.get_books()
            return [d['name'] for d in books_data]
        return []

    def has_book(self, name: str) -> bool:
        """检查书籍是否存在

        Args:
            name: 书籍名称

        Returns:
            是否存在
        """
        if self.data_store:
            return self.data_store.has_book(name)
        return False

    def update_book(self, name: str, updates: Dict[str, Any]) -> bool:
        """更新书籍信息

        Args:
            name: 书籍名称
            updates: 要更新的字段

        Returns:
            是否更新成功
        """
        if self.data_store:
            return self.data_store.update_book(name, updates)
        return False

    def sync_book_stats(self, name: str, chapter_count: int,
                        word_count: Optional[int] = None) -> bool:
        """用真实解析结果校正库内的章节数与字数

        直接丢进书籍目录的书由 scan_books_directory 按 50KB 采样估算元数据，
        章节数是「样本章节数 × 体积倍数」，大文件能差出好几倍；而书架进度百分比
        正是用 chapter / total_chapters 算的，估错就会长期显示错误进度。
        打开书籍时解析器已经拿到真实结果，顺手校正一次即可，此后不再重算。

        Args:
            name: 书籍名称
            chapter_count: 解析出的真实章节数
            word_count: 解析出的真实字数；为 None 时只校正章节数

        Returns:
            是否写入了校正结果
        """
        if not self.data_store or chapter_count <= 0:
            return False
        book = self.get_book(name)
        if not book:
            return False

        updates: Dict[str, Any] = {}
        if chapter_count != (book.total_chapters or 0):
            updates['total_chapters'] = chapter_count
        if word_count and word_count > 0 and word_count != (book.word_count or 0):
            updates['word_count'] = word_count
        if not updates:
            return False

        try:
            if not self.update_book(name, updates):
                return False
            logger.info(f"已校正书籍元数据: {name} {updates}")
            return True
        except Exception as e:
            logger.warning(f"校正书籍元数据失败: {name}: {e}")
            return False

    _SCAN_SAMPLE_SIZE = SCAN_SAMPLE_SIZE
    _SCAN_EPUB_SAMPLE_ITEMS = 5

    def _lightweight_scan_file(self, filepath: str, ext: str) -> dict:
        file_size = os.path.getsize(filepath)
        if ext in EPUB_EXTENSIONS:
            return self._lightweight_scan_epub(filepath)
        if ext in MOBI_EXTENSIONS:
            return self._lightweight_scan_mobi(filepath)
        if ext in PDF_EXTENSIONS:
            return self._lightweight_scan_pdf(filepath)
        if ext in _INSPECT_EXTENSIONS:
            return self._lightweight_scan_structured(filepath)
        return self._lightweight_scan_text(filepath, file_size, ext)

    def _lightweight_scan_pdf(self, filepath: str) -> dict:
        """PDF 只取页数与采样字数，不把全书拆成文本章节"""
        from src.parsers.pdf_parser import PdfParser
        meta = PdfParser.inspect_file(filepath)
        return {
            'encoding': 'binary',
            'chapter_count': max(1, int(meta.get('page_count') or 1)),
            'word_count': int(meta.get('word_count') or 0),
        }

    @staticmethod
    def _lightweight_scan_structured(filepath: str) -> dict:
        """DOCX/HTML/FB2/CBZ/RTF 交给各自解析器的轻量 inspect_file"""
        parser = get_parser_for_file(filepath)
        if parser is not None and hasattr(parser, 'inspect_file'):
            try:
                meta = parser.inspect_file(filepath)
                return {
                    'encoding': meta.get('encoding', 'utf-8'),
                    'chapter_count': max(1, int(meta.get('chapter_count') or 1)),
                    'word_count': int(meta.get('word_count') or 0),
                }
            except Exception as e:
                logger.debug(f"轻量扫描失败 {filepath}: {e}")
        return {'encoding': 'utf-8', 'chapter_count': 1, 'word_count': 0}

    def _lightweight_scan_mobi(self, filepath: str) -> dict:
        """轻量扫描 MOBI 文件元数据"""
        try:
            import mobi
            tempdir, extracted_path = mobi.extract(filepath)
            ext = Path(extracted_path).suffix.lower()
            try:
                if ext == '.epub':
                    return self._lightweight_scan_epub(extracted_path)
                else:
                    # HTML 格式，按文件大小估算
                    with open(extracted_path, 'r', encoding='utf-8', errors='ignore') as f:
                        text = f.read()
                    word_count = len([c for c in text if not c.isspace()])
                    # 按 h1/h2/h3 估算章节数
                    import re
                    headings = re.findall(r'<h[123][^>]*>', text, re.IGNORECASE)
                    chapter_count = max(1, len(headings))
                    return {'encoding': 'utf-8', 'word_count': word_count, 'chapter_count': chapter_count}
            finally:
                import shutil
                if tempdir and os.path.exists(tempdir):
                    shutil.rmtree(tempdir, ignore_errors=True)
        except Exception as e:
            logger.debug(f"MOBI 轻量扫描失败: {e}")
            return {'encoding': 'utf-8', 'word_count': 0, 'chapter_count': 1}

    def _lightweight_scan_epub(self, filepath: str) -> dict:
        import zipfile
        with zipfile.ZipFile(filepath, 'r') as zf:
            doc_names = [
                n for n in zf.namelist()
                if n.lower().endswith(('.xhtml', '.html', '.htm'))
            ]
            chapter_count = max(1, len(doc_names))

            word_count = 0
            sampled = 0
            for name in doc_names[:self._SCAN_EPUB_SAMPLE_ITEMS]:
                try:
                    data = zf.read(name)
                    text = data.decode('utf-8', errors='ignore')
                    text = re.sub(r'<[^>]+>', ' ', text)
                    word_count += len([c for c in text if not c.isspace()])
                    sampled += 1
                except Exception:
                    continue

        if sampled > 0 and len(doc_names) > sampled:
            word_count = int(word_count / sampled * len(doc_names))

        return {'encoding': 'utf-8', 'chapter_count': chapter_count, 'word_count': word_count}

    def _lightweight_scan_text(self, filepath: str, file_size: int, ext: str) -> dict:
        sample_size = min(file_size, self._SCAN_SAMPLE_SIZE)

        with open(filepath, 'rb') as f:
            raw = f.read(sample_size)

        if not raw:
            return {'encoding': 'utf-8', 'chapter_count': 1, 'word_count': 0}

        # 复用已读的 raw bytes 检测编码，避免二次打开文件
        encoding = self._encoding_detector.detect_from_bytes(raw)

        try:
            sample_text = raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            sample_text = raw.decode('utf-8', errors='ignore')
            encoding = 'utf-8'

        if ext in MARKDOWN_EXTENSIONS:
            chapter_count = sum(
                1 for line in sample_text.split('\n')
                if re.match(r'^#{1,6}\s+\S', line.strip())
            )
        else:
            chapter_count = sum(
                1 for line in sample_text.split('\n')
                if TextParser.is_chapter_title(line.strip())
            )

        sample_word_count = len([c for c in sample_text if not c.isspace()])

        if sample_size < file_size:
            ratio = file_size / sample_size
            word_count = int(sample_word_count * ratio)
            if chapter_count > 0:
                chapter_count = max(1, int(chapter_count * ratio))
        else:
            word_count = sample_word_count

        if chapter_count < 1:
            chapter_count = 1

        return {'encoding': encoding, 'chapter_count': chapter_count, 'word_count': word_count}

    def scan_books_directory(self) -> int:
        """扫描 books 目录，自动发现并注册目录中已有但书架中没有的书籍

        Returns:
            新发现并注册的书籍数量
        """
        if not Path(self.books_dir).is_dir():
            logger.warning(f"[扫描] 目录不存在: {self.books_dir}")
            return 0

        existing_paths = set()
        if self.data_store:
            for book_data in self.data_store.get_books():
                existing_paths.add(book_data.get('file_path', ''))
        
        new_count = 0

        for filename in os.listdir(self.books_dir):
            filepath = str(Path(self.books_dir) / filename)
            if not Path(filepath).is_file():
                continue
            ext = Path(filename).suffix.lower()
            if ext not in SUPPORTED_EXTENSIONS:
                continue
            abs_filepath = str(Path(filepath).resolve())
            if abs_filepath in existing_paths:
                continue

            try:
                meta = self._lightweight_scan_file(filepath, ext)

                book_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', Path(filepath).stem).strip('. ')

                if self.has_book(book_name):
                    continue

                file_size = Path(filepath).stat().st_size
                from datetime import datetime
                book_data = {
                    'name': book_name,
                    'file_path': abs_filepath,
                    'original_encoding': meta.get('encoding', 'utf-8'),
                    'total_chapters': meta.get('chapter_count', 1),
                    'file_size': file_size,
                    'word_count': meta.get('word_count', 0),
                    'added_time': datetime.now().isoformat(),
                }
                
                if self.data_store:
                    self.data_store.add_book(book_data)
                new_count += 1
            except Exception as e:
                logger.warning(f"[扫描] 解析失败 {filename}: {e}")

        if new_count > 0:
            logger.info(f"扫描完成: 新增 {new_count} 本")
        return new_count
