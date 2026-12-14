"""书库备份与恢复

备份包是单个 zip 文件，内容分三部分：
- manifest.json：格式标识、schema 版本、创建时间、条目统计与 library.json 的 SHA-256
- library.json：书目、标签、收藏/阅读状态、进度、书签、批注与封面引用
- covers/<sha256>.<ext>：自定义封面的原始字节（不包含书籍文件本身）

恢复采用「合并」语义，明确且保守：
- 绝不删除本机已有的书籍、书签、批注、进度、标签或封面；
- 同名书籍只补空字段；收藏取并集；手动阅读状态优先于备份的 auto；
- 阅读进度取 last_read 较新的一条；
- 书签按 (章节, 位置, 描述) 去重，批注按 (章节, 原文, 序号) 去重后追加；
- 标签按名称（不区分大小写）复用或新建，并合并书籍关联。

凭据（WebDAV 密码等）只存在本机 TOML 配置里，本模块从不读取或写入设置，
因此不会进入备份包。
"""
import hashlib
import io
import json
import os
import re
import sqlite3
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger

BACKUP_FORMAT = 'cardread-library-backup'
SCHEMA_VERSION = 1

_MAX_COVER_BYTES = 10 * 1024 * 1024
_MAX_TOTAL_COVER_BYTES = 512 * 1024 * 1024
_MAX_LIBRARY_BYTES = 64 * 1024 * 1024
_MAX_PACKAGE_BYTES = 512 * 1024 * 1024
_MAX_JSON_ENTRIES = 200000

_COVER_NAME_RE = re.compile(r'^covers/[0-9a-f]{64}(\.[A-Za-z0-9]{1,8})?$')
_BOOK_COLUMNS = (
    'name', 'file_path', 'original_encoding', 'total_chapters', 'file_size',
    'word_count', 'added_time', 'last_modified', 'current_encoding',
    'display_name', 'author', 'description', 'custom_cover', 'is_favorite',
    'reading_status',
)
_METADATA_FIELDS = (
    'file_path', 'original_encoding', 'total_chapters', 'file_size',
    'word_count', 'added_time', 'last_modified', 'current_encoding',
    'display_name', 'author', 'description', 'is_favorite', 'reading_status',
)
_ALLOWED_STATUS = {'auto', 'unread', 'reading', 'finished'}


class BackupError(Exception):
    """备份包无效或恢复失败"""


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec='seconds')


def _parse_time(value: Any) -> Optional[datetime]:
    """解析 ISO 时间；离线时间视为本机时区，便于跨设备比较

    备份可能来自不同时区（带 +08:00 / Z），直接按字符串比较会得出错误的新旧。
    """
    text = _as_text(value).strip()
    if not text:
        return None
    if text.endswith(('Z', 'z')):
        text = text[:-1] + '+00:00'
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return parsed


def _canonical_json(data: Any) -> bytes:
    """稳定序列化，用于指纹与校验和（同一份数据永远得到同一串字节）"""
    return json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
    ).encode('utf-8')


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# 指纹只代表「书库内容」。导出时间与程序版本每次导出都可能变化，若算进指纹，
# 同一份书库会得到不同指纹，导致 WebDAV 下载被误判为「本机有改动」。
_FINGERPRINT_EXCLUDED_KEYS = ('created_at', 'app_version')


def _fingerprint_of(library: Dict[str, Any]) -> str:
    content = {key: value for key, value in library.items()
               if key not in _FINGERPRINT_EXCLUDED_KEYS}
    return _sha256(_canonical_json(content))


def _as_text(value: Any, default: str = '') -> str:
    if value is None:
        return default
    return str(value)


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_cover_ext(path: str) -> str:
    ext = os.path.splitext(path or '')[1].lower()
    if ext in {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.svg'}:
        return ext
    return '.img'


def _reading_status(value: Any) -> str:
    status = _as_text(value) or 'auto'
    return status if status in _ALLOWED_STATUS else 'auto'


class LibraryBackup:
    """书库备份包的构建、校验与合并恢复"""

    def __init__(self, db_path: str, covers_dir: str,
                 books_dir: str = '', app_version: str = ''):
        self.db_path = db_path
        self.covers_dir = covers_dir
        self.books_dir = books_dir
        self.app_version = app_version

    # ==================== 导出 ====================

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA busy_timeout=15000')
        return conn

    def _read_cover(self, cover_path: str) -> Tuple[Optional[bytes], str]:
        """读取自定义封面，返回 (字节, 扩展名)；失败返回 (None, '')"""
        if not cover_path:
            return None, ''
        try:
            if not os.path.isfile(cover_path):
                return None, ''
            if os.path.getsize(cover_path) > _MAX_COVER_BYTES:
                logger.warning(f"跳过超大封面: {cover_path}")
                return None, ''
            with open(cover_path, 'rb') as f:
                return f.read(), _safe_cover_ext(cover_path)
        except OSError as e:
            logger.warning(f"读取封面失败 {cover_path}: {e}")
            return None, ''

    def build_library(self) -> Tuple[Dict[str, Any], Dict[str, bytes], Dict[str, Any]]:
        """读取数据库并组装可移植的 library 数据与封面字节"""
        conn = self._connect()
        try:
            books = [dict(row) for row in conn.execute(
                f"SELECT {', '.join(_BOOK_COLUMNS)} FROM books ORDER BY name"
            ).fetchall()]
            tags = [dict(row) for row in conn.execute(
                "SELECT name, color, created_at FROM tags ORDER BY name COLLATE NOCASE"
            ).fetchall()]
            tag_rows = conn.execute("""
                SELECT bt.book_name, t.name, t.color
                FROM book_tags bt JOIN tags t ON t.id = bt.tag_id
                ORDER BY t.name COLLATE NOCASE
            """).fetchall()
            bookmark_rows = conn.execute("""
                SELECT book_name, chapter, position, description, time
                FROM bookmarks ORDER BY book_name, chapter, position, id
            """).fetchall()
            annotation_rows = conn.execute("""
                SELECT book_name, chapter, quote, occurrence, note, color, created_at
                FROM annotations ORDER BY book_name, chapter, occurrence, id
            """).fetchall()
            progress_rows = conn.execute("""
                SELECT book_name, chapter, scroll_percent, last_read
                FROM reading_progress ORDER BY book_name
            """).fetchall()
        finally:
            conn.close()

        tags_map: Dict[str, List[Dict[str, str]]] = {}
        for row in tag_rows:
            tags_map.setdefault(row['book_name'], []).append(
                {'name': row['name'], 'color': row['color'] or ''})
        bookmarks_map: Dict[str, List[Dict[str, Any]]] = {}
        for row in bookmark_rows:
            bookmarks_map.setdefault(row['book_name'], []).append({
                'chapter': _as_int(row['chapter']),
                'position': _as_int(row['position']),
                'description': row['description'] or '',
                'time': row['time'] or '',
            })
        annotations_map: Dict[str, List[Dict[str, Any]]] = {}
        for row in annotation_rows:
            annotations_map.setdefault(row['book_name'], []).append({
                'chapter': _as_int(row['chapter']),
                'quote': row['quote'] or '',
                'occurrence': _as_int(row['occurrence']),
                'note': row['note'] or '',
                'color': row['color'] or 'yellow',
                'created_at': row['created_at'] or '',
            })
        progress_map = {row['book_name']: {
            'chapter': _as_int(row['chapter']),
            'scroll_percent': _as_int(row['scroll_percent']),
            'last_read': row['last_read'] or '',
        } for row in progress_rows}

        covers: Dict[str, bytes] = {}
        cover_refs: Dict[str, str] = {}
        covers_missing = 0
        total_cover_bytes = 0
        for book in books:
            raw_path = book.get('custom_cover') or ''
            if not raw_path:
                continue
            data, ext = self._read_cover(raw_path)
            if not data:
                covers_missing += 1
                continue
            if total_cover_bytes + len(data) > _MAX_TOTAL_COVER_BYTES:
                covers_missing += 1
                continue
            arcname = f'covers/{_sha256(data)}{ext}'
            covers[arcname] = data
            cover_refs[book['name']] = arcname
            total_cover_bytes += len(data)

        books_out = []
        for book in books:
            name = _as_text(book.get('name'))
            if not name:
                continue
            metadata = {field: book.get(field) for field in _METADATA_FIELDS}
            # 只保存文件名，不把本机绝对路径写进备份包：书籍文件统一在书库目录下，
            # 恢复时按目标书库目录重新拼接，备份才能真正跨机器使用。
            metadata['file_path'] = os.path.basename(
                _as_text(metadata.get('file_path')))
            books_out.append({
                'name': name,
                'metadata': metadata,
                'cover': cover_refs.get(name, ''),
                'tags': tags_map.get(name, []),
                'bookmarks': bookmarks_map.get(name, []),
                'annotations': annotations_map.get(name, []),
                'progress': progress_map.get(name),
            })

        library = {
            'schema': SCHEMA_VERSION,
            'created_at': _now_iso(),
            'app_version': self.app_version,
            'tags': [{'name': t.get('name'), 'color': t.get('color') or '',
                      'created_at': t.get('created_at') or ''} for t in tags],
            'books': books_out,
        }
        stats = {
            'books': len(books_out),
            'tags': len(tags),
            'bookmarks': sum(len(v) for v in bookmarks_map.values()),
            'annotations': sum(len(v) for v in annotations_map.values()),
            'covers': len(covers),
            'covers_missing': covers_missing,
        }
        return library, covers, stats

    def build_package_bytes(self) -> Tuple[bytes, str, Dict[str, Any]]:
        """在内存中构建完整备份包，返回 (字节, 指纹, 统计)"""
        library, covers, stats = self.build_library()
        payload = _canonical_json(library)
        if len(payload) > _MAX_LIBRARY_BYTES:
            raise BackupError('书库数据过大，无法生成备份包')
        fingerprint = _fingerprint_of(library)
        manifest = self._build_manifest(payload, stats)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
            zf.writestr('manifest.json', _canonical_json(manifest))
            zf.writestr('library.json', payload)
            for arcname, data in covers.items():
                zf.writestr(arcname, data)
        return buffer.getvalue(), fingerprint, stats

    def _build_manifest(self, payload: bytes, stats: Dict[str, Any]) -> Dict[str, Any]:
        return {
            'format': BACKUP_FORMAT,
            'schema': SCHEMA_VERSION,
            'app_version': self.app_version,
            'created_at': _now_iso(),
            'counts': stats,
            'library_sha256': _sha256(payload),
        }

    def export_to(self, path: str) -> Dict[str, Any]:
        """导出到指定路径（先写 .part 再原子替换，避免留下半个包）"""
        if not path:
            raise BackupError('没有指定备份文件路径')
        data, _fingerprint, stats = self.build_package_bytes()
        directory = os.path.dirname(os.path.abspath(path))
        if directory and not os.path.isdir(directory):
            raise BackupError('备份目录不存在')
        tmp_path = path + '.part'
        try:
            with open(tmp_path, 'wb') as f:
                f.write(data)
            os.replace(tmp_path, path)
        except OSError as e:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except OSError:
                pass
            raise BackupError(f'写入备份文件失败: {e}') from e
        result = {'path': path, 'bytes': len(data), **stats}
        return result

    def library_fingerprint(self) -> Tuple[str, Dict[str, Any]]:
        """计算当前书库内容指纹（忽略导出时间与程序版本）"""
        library, _covers, stats = self.build_library()
        return _fingerprint_of(library), stats

    # ==================== 读取与校验 ====================

    def read_package(self, source) -> Tuple[Dict[str, Any], Dict[str, bytes]]:
        """读取并校验备份包；source 可以是路径或 bytes"""
        if isinstance(source, (bytes, bytearray)):
            if len(source) > _MAX_PACKAGE_BYTES:
                raise BackupError('备份包过大')
            stream = io.BytesIO(bytes(source))
            close_stream = False
        else:
            if not os.path.isfile(source):
                raise BackupError('备份文件不存在')
            if os.path.getsize(source) > _MAX_PACKAGE_BYTES:
                raise BackupError('备份包过大')
            stream = open(source, 'rb')
            close_stream = True
        try:
            with zipfile.ZipFile(stream) as zf:
                return self._read_zip(zf)
        except zipfile.BadZipFile as e:
            raise BackupError('不是有效的书库备份包（zip 损坏）') from e
        except OSError as e:
            raise BackupError(f'读取备份包失败: {e}') from e
        finally:
            if close_stream:
                stream.close()

    def _read_zip(self, zf: zipfile.ZipFile) -> Tuple[Dict[str, Any], Dict[str, bytes]]:
        names = zf.namelist()
        if len(names) != len(set(names)):
            raise BackupError('备份包内存在重名条目')
        if 'manifest.json' not in names or 'library.json' not in names:
            raise BackupError('备份包缺少 manifest.json 或 library.json')

        manifest_info = zf.getinfo('manifest.json')
        if manifest_info.file_size > _MAX_LIBRARY_BYTES:
            raise BackupError('manifest 过大')
        try:
            manifest = json.loads(zf.read('manifest.json').decode('utf-8'))
        except (ValueError, UnicodeDecodeError) as e:
            raise BackupError('manifest.json 解析失败') from e
        if not isinstance(manifest, dict) or manifest.get('format') != BACKUP_FORMAT:
            raise BackupError('不是 Cardread 书库备份包')
        if _as_int(manifest.get('schema')) > SCHEMA_VERSION:
            raise BackupError('备份包版本比当前程序新，无法恢复')

        library_info = zf.getinfo('library.json')
        if library_info.file_size > _MAX_LIBRARY_BYTES:
            raise BackupError('书库数据过大')
        payload = zf.read('library.json')
        expected = _as_text(manifest.get('library_sha256'))
        if expected and _sha256(payload) != expected:
            raise BackupError('备份包校验失败（内容可能被修改或损坏）')
        try:
            library = json.loads(payload.decode('utf-8'))
        except (ValueError, UnicodeDecodeError) as e:
            raise BackupError('library.json 解析失败') from e
        if not isinstance(library, dict) or not isinstance(library.get('books'), list):
            raise BackupError('书库数据结构不正确')
        if _as_int(library.get('schema'), SCHEMA_VERSION) > SCHEMA_VERSION:
            raise BackupError('书库数据版本比当前程序新，无法恢复')
        if len(library['books']) > _MAX_JSON_ENTRIES:
            raise BackupError('书库条目过多')

        covers: Dict[str, bytes] = {}
        total = 0
        for info in zf.infolist():
            if info.is_dir() or not info.filename.startswith('covers/'):
                continue
            if not _COVER_NAME_RE.match(info.filename):
                raise BackupError(f'备份包包含非法封面路径: {info.filename}')
            if info.file_size > _MAX_COVER_BYTES:
                raise BackupError(f'封面过大: {info.filename}')
            total += info.file_size
            if total > _MAX_TOTAL_COVER_BYTES:
                raise BackupError('备份包内封面总量过大')
            data = zf.read(info.filename)
            if _sha256(data) != os.path.basename(info.filename).split('.')[0]:
                raise BackupError(f'封面校验失败: {info.filename}')
            covers[info.filename] = data
        return library, covers

    # ==================== 合并恢复 ====================

    def import_from(self, source, mode: str = 'merge') -> Dict[str, Any]:
        """从路径或字节恢复；目前只支持 merge（绝不删除本机数据）"""
        if mode != 'merge':
            raise BackupError('当前仅支持合并恢复（不会删除本机书籍）')
        library, covers = self.read_package(source)
        return self._merge(library, covers)

    def import_bytes(self, data: bytes, mode: str = 'merge') -> Dict[str, Any]:
        return self.import_from(data, mode=mode)

    def _merge(self, library: Dict[str, Any], covers: Dict[str, bytes]) -> Dict[str, Any]:
        stats = {
            'mode': 'merge',
            'books_total': 0,
            'books_added': 0,
            'books_merged': 0,
            'books_skipped': 0,
            'tags_added': 0,
            'tag_links_added': 0,
            'bookmarks_added': 0,
            'annotations_added': 0,
            'progress_restored': 0,
            'covers_restored': 0,
            'missing_files': 0,
        }
        entries = library.get('books') or []
        stats['books_total'] = len(entries)

        conn = self._connect()
        conn.isolation_level = None
        # 事务内新建的封面文件；回滚时一并删除，避免留下无引用的孤儿文件
        created_covers: List[str] = []
        try:
            # 封面文件先落盘，再进短写事务；大包/慢盘时不会长时间持有写锁
            existing_books = {
                row['name']: dict(row)
                for row in conn.execute('SELECT * FROM books').fetchall()
            }
            cover_plan = self._prepare_cover_files(
                entries, existing_books, covers, created_covers)
            conn.execute('BEGIN IMMEDIATE')
            existing_books = {
                row['name']: dict(row)
                for row in conn.execute('SELECT * FROM books').fetchall()
            }
            tag_cache = self._load_tag_cache(conn)

            for tag in library.get('tags') or []:
                if isinstance(tag, dict):
                    self._ensure_tag(conn, tag.get('name'), tag.get('color', ''),
                                     tag_cache, stats)

            for entry in entries:
                if not isinstance(entry, dict):
                    stats['books_skipped'] += 1
                    continue
                name = _as_text(entry.get('name')).strip()
                metadata = entry.get('metadata')
                if not name or not isinstance(metadata, dict):
                    stats['books_skipped'] += 1
                    continue
                existing = existing_books.get(name)
                if existing is None:
                    self._insert_book(conn, name, metadata, stats)
                    existing = {
                        row['name']: dict(row) for row in conn.execute(
                            'SELECT * FROM books WHERE name = ?', (name,)
                        ).fetchall()
                    }.get(name)
                    existing_books[name] = existing
                else:
                    self._merge_book(conn, name, existing, metadata, stats)

                self._merge_tags_for_book(conn, name, entry.get('tags'), tag_cache, stats)
                self._merge_bookmarks(conn, name, entry.get('bookmarks'), stats)
                self._merge_annotations(conn, name, entry.get('annotations'), stats)
                self._merge_progress(conn, name, entry.get('progress'), stats)
                self._apply_cover(conn, name, cover_plan.get(name), stats)

            conn.execute('COMMIT')
        except Exception:
            try:
                conn.execute('ROLLBACK')
            except sqlite3.Error:
                pass
            for path in set(created_covers):
                try:
                    if os.path.isfile(path):
                        os.remove(path)
                except OSError:
                    pass
            raise
        finally:
            conn.close()
        return stats

    @staticmethod
    def _load_tag_cache(conn: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
        return {
            _as_text(row['name']).strip().lower(): {
                'id': int(row['id']), 'name': row['name'], 'color': row['color'] or ''}
            for row in conn.execute('SELECT id, name, color FROM tags').fetchall()
        }

    def _ensure_tag(self, conn: sqlite3.Connection, name: Any, color: Any,
                    cache: Dict[str, Dict[str, Any]], stats: Dict[str, Any]) -> Optional[int]:
        tag_name = _as_text(name).strip()
        if not tag_name:
            return None
        key = tag_name.lower()
        cached = cache.get(key)
        if cached:
            new_color = _as_text(color).strip()
            if new_color and not cached.get('color'):
                conn.execute('UPDATE tags SET color = ? WHERE id = ?',
                             (new_color, cached['id']))
                cached['color'] = new_color
            return cached['id']
        cur = conn.execute(
            "INSERT INTO tags (name, color, created_at) VALUES (?, ?, ?)",
            (tag_name, _as_text(color).strip(), _now_iso()),
        )
        tag_id = int(cur.lastrowid)
        cache[key] = {'id': tag_id, 'name': tag_name, 'color': _as_text(color).strip()}
        stats['tags_added'] += 1
        return tag_id

    def _resolve_file_path(self, metadata: Dict[str, Any]) -> str:
        raw = _as_text(metadata.get('file_path')).strip()
        if not raw:
            return ''
        # 新备份包只存文件名；旧包可能带绝对路径，仍兼容
        if os.path.isabs(raw) and os.path.isfile(raw):
            return raw
        if self.books_dir:
            candidate = os.path.join(self.books_dir, os.path.basename(raw))
            if os.path.isfile(candidate):
                return candidate
            if not os.path.isabs(raw):
                # 书籍还没拷进来：先指向目标书库目录，补回文件后即可命中
                return candidate
        return raw

    def _insert_book(self, conn: sqlite3.Connection, name: str,
                     metadata: Dict[str, Any], stats: Dict[str, Any]) -> None:
        file_path = self._resolve_file_path(metadata)
        if not file_path or not os.path.isfile(file_path):
            stats['missing_files'] += 1
        conn.execute(f"""
            INSERT INTO books ({', '.join(_BOOK_COLUMNS)})
            VALUES ({', '.join('?' for _ in _BOOK_COLUMNS)})
        """, (
            name,
            file_path,
            _as_text(metadata.get('original_encoding'), 'utf-8') or 'utf-8',
            _as_int(metadata.get('total_chapters')),
            _as_int(metadata.get('file_size')),
            _as_int(metadata.get('word_count')),
            _as_text(metadata.get('added_time')) or _now_iso(),
            _as_text(metadata.get('last_modified')) or None,
            _as_text(metadata.get('current_encoding')) or None,
            _as_text(metadata.get('display_name')) or None,
            _as_text(metadata.get('author')),
            _as_text(metadata.get('description')),
            '',
            _as_int(metadata.get('is_favorite')),
            _reading_status(metadata.get('reading_status')),
        ))
        stats['books_added'] += 1

    def _merge_book(self, conn: sqlite3.Connection, name: str,
                    existing: Dict[str, Any], metadata: Dict[str, Any],
                    stats: Dict[str, Any]) -> None:
        updates: Dict[str, Any] = {}
        existing_path = _as_text(existing.get('file_path'))
        if not existing_path or not os.path.isfile(existing_path):
            resolved = self._resolve_file_path(metadata)
            if resolved and os.path.isfile(resolved):
                updates['file_path'] = resolved
        for field in ('display_name', 'author', 'description',
                      'original_encoding', 'current_encoding', 'last_modified'):
            if not _as_text(existing.get(field)).strip() and _as_text(metadata.get(field)).strip():
                updates[field] = _as_text(metadata.get(field))
        # 旧库/扫描失败时统计值可能为 0，恢复时应补全，否则书架进度与字数一直错误
        for field in ('total_chapters', 'word_count', 'file_size'):
            if not _as_int(existing.get(field)) and _as_int(metadata.get(field)):
                updates[field] = _as_int(metadata.get(field))
        if _as_int(metadata.get('is_favorite')) and not _as_int(existing.get('is_favorite')):
            updates['is_favorite'] = 1
        if (_as_text(existing.get('reading_status')) or 'auto') == 'auto':
            backup_status = _reading_status(metadata.get('reading_status'))
            if backup_status != 'auto':
                updates['reading_status'] = backup_status
        if updates:
            assignments = ', '.join(f'{field} = ?' for field in updates)
            conn.execute(f'UPDATE books SET {assignments} WHERE name = ?',
                         list(updates.values()) + [name])
        stats['books_merged'] += 1

    def _merge_tags_for_book(self, conn: sqlite3.Connection, name: str, tags: Any,
                             cache: Dict[str, Dict[str, Any]],
                             stats: Dict[str, Any]) -> None:
        if not isinstance(tags, list):
            return
        for tag in tags:
            if isinstance(tag, str):
                tag_name, color = tag, ''
            elif isinstance(tag, dict):
                tag_name, color = tag.get('name'), tag.get('color', '')
            else:
                continue
            tag_id = self._ensure_tag(conn, tag_name, color, cache, stats)
            if tag_id is None:
                continue
            cur = conn.execute(
                'INSERT OR IGNORE INTO book_tags (book_name, tag_id) VALUES (?, ?)',
                (name, tag_id),
            )
            if cur.rowcount:
                stats['tag_links_added'] += 1

    def _merge_bookmarks(self, conn: sqlite3.Connection, name: str,
                         bookmarks: Any, stats: Dict[str, Any]) -> None:
        if not isinstance(bookmarks, list) or not bookmarks:
            return
        existing = {
            (_as_int(row['chapter']), _as_int(row['position']), row['description'] or '')
            for row in conn.execute(
                'SELECT chapter, position, description FROM bookmarks WHERE book_name = ?',
                (name,),
            ).fetchall()
        }
        for item in bookmarks:
            if not isinstance(item, dict):
                continue
            key = (_as_int(item.get('chapter')), _as_int(item.get('position')),
                   _as_text(item.get('description')))
            if key in existing:
                continue
            conn.execute("""
                INSERT INTO bookmarks (book_name, chapter, position, description, time)
                VALUES (?, ?, ?, ?, ?)
            """, (name, key[0], key[1], key[2],
                  _as_text(item.get('time')) or _now_iso()))
            existing.add(key)
            stats['bookmarks_added'] += 1

    def _merge_annotations(self, conn: sqlite3.Connection, name: str,
                           annotations: Any, stats: Dict[str, Any]) -> None:
        if not isinstance(annotations, list) or not annotations:
            return
        existing = {
            (_as_int(row['chapter']), row['quote'] or '', _as_int(row['occurrence']))
            for row in conn.execute(
                'SELECT chapter, quote, occurrence FROM annotations WHERE book_name = ?',
                (name,),
            ).fetchall()
        }
        for item in annotations:
            if not isinstance(item, dict):
                continue
            quote = _as_text(item.get('quote'))
            if not quote:
                continue
            key = (_as_int(item.get('chapter')), quote, _as_int(item.get('occurrence')))
            if key in existing:
                continue
            conn.execute("""
                INSERT INTO annotations
                    (book_name, chapter, quote, occurrence, note, color, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (name, key[0], key[1], key[2],
                  _as_text(item.get('note')),
                  _as_text(item.get('color')) or 'yellow',
                  _as_text(item.get('created_at')) or _now_iso()))
            existing.add(key)
            stats['annotations_added'] += 1

    def _merge_progress(self, conn: sqlite3.Connection, name: str,
                        progress: Any, stats: Dict[str, Any]) -> None:
        if not isinstance(progress, dict):
            return
        chapter = _as_int(progress.get('chapter'))
        scroll = _as_int(progress.get('scroll_percent'))
        last_read = _as_text(progress.get('last_read'))
        row = conn.execute(
            'SELECT chapter, scroll_percent, last_read FROM reading_progress WHERE book_name = ?',
            (name,),
        ).fetchone()
        if row is None:
            conn.execute("""
                INSERT INTO reading_progress (book_name, chapter, scroll_percent, last_read)
                VALUES (?, ?, ?, ?)
            """, (name, chapter, scroll, last_read or _now_iso()))
            stats['progress_restored'] += 1
            return
        if not last_read:
            return
        current = _as_text(row['last_read'])
        backup_time = _parse_time(last_read)
        current_time = _parse_time(current)
        if backup_time is None and current_time is None:
            newer = last_read > current
        elif backup_time is None:
            newer = False
        elif current_time is None:
            newer = True
        else:
            newer = backup_time > current_time
        if newer:
            conn.execute("""
                UPDATE reading_progress SET chapter = ?, scroll_percent = ?, last_read = ?
                WHERE book_name = ?
            """, (chapter, scroll, last_read, name))
            stats['progress_restored'] += 1

    def _prepare_cover_files(self, entries: Any, existing_books: Dict[str, Dict[str, Any]],
                             covers: Dict[str, bytes],
                             created: Optional[List[str]] = None) -> Dict[str, str]:
        """在写事务外把需要恢复的封面落盘，返回 {书名: 目标路径}

        文件 I/O 可能很慢，放在 BEGIN IMMEDIATE 之后会长时间占住写锁，
        导致阅读进度等并发写入等待超时。新落盘的文件记进 created，
        供调用方在事务回滚时清理。
        """
        plan: Dict[str, str] = {}
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name = _as_text(entry.get('name')).strip()
            ref = _as_text(entry.get('cover'))
            data = covers.get(ref)
            if not name or not data:
                continue
            current = _as_text((existing_books.get(name) or {}).get('custom_cover'))
            if current and os.path.isfile(current):
                continue
            destination = os.path.join(self.covers_dir, 'backup_' + os.path.basename(ref))
            try:
                os.makedirs(self.covers_dir, exist_ok=True)
                if not os.path.isfile(destination):
                    with open(destination, 'wb') as f:
                        f.write(data)
                    if created is not None:
                        created.append(destination)
                plan[name] = destination
            except OSError as e:
                logger.warning(f"恢复封面失败 {name}: {e}")
        return plan

    def _apply_cover(self, conn: sqlite3.Connection, name: str, destination: Optional[str],
                     stats: Dict[str, Any]) -> None:
        """短事务内只更新封面引用；事务内再检查一次，避免覆盖并发写入的新封面"""
        if not destination:
            return
        row = conn.execute('SELECT custom_cover FROM books WHERE name = ?', (name,)).fetchone()
        current = _as_text(row['custom_cover']) if row else ''
        if current and os.path.isfile(current):
            return
        conn.execute('UPDATE books SET custom_cover = ? WHERE name = ?',
                     (destination, name))
        stats['covers_restored'] += 1

