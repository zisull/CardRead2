"""数据库存储模块

使用 SQLite 存储书籍、书签、阅读进度、便签等业务数据。
基础配置（设置项）仍使用 TOML 存储。
"""
import sqlite3
import threading
from contextlib import suppress
from datetime import datetime
from typing import Dict, Any, List, Optional

from loguru import logger

from src.core.library_store import LibraryStoreMixin


class DbStore(LibraryStoreMixin):
    """数据库存储管理器

    统一管理书籍、书签、阅读进度、便签的数据库读写。
    使用 threading.RLock 保护共享数据，支持多线程并发访问。

    Attributes:
        db_path: 数据库文件路径
    """

    def __init__(self, db_path: str):
        """初始化数据库存储

        Args:
            db_path: 数据库文件路径
        """
        self.db_path = db_path
        self._lock = threading.RLock()
        self._local = threading.local()
        # 各线程连接一并登记，close() 时统一关闭；否则其它线程的连接
        # 永远不会释放，切换数据库文件时旧文件也会一直被占用
        self._connections: List[sqlite3.Connection] = []
        # close() 时递增；各线程缓存的连接带自己的代次，代次过期说明连接已被关闭
        self._conn_generation = 0
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        """获取当前线程的数据库连接"""
        cached = getattr(self._local, 'conn', None)
        if cached is not None and getattr(self._local, 'conn_gen', None) == self._conn_generation:
            return cached
        # check_same_thread=False 只为让 close() 能跨线程关闭连接，
        # 每个线程仍独占自己的连接，读写都在 self._lock 内进行
        conn = sqlite3.connect(self.db_path, timeout=10, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        self._local.conn = conn
        self._local.conn_gen = self._conn_generation
        with self._lock:
            self._connections.append(conn)
        return conn

    def _init_db(self) -> None:
        """初始化数据库表结构"""
        with self._lock:
            conn = self._get_conn()
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS books (
                    name TEXT PRIMARY KEY,
                    file_path TEXT NOT NULL,
                    original_encoding TEXT DEFAULT 'utf-8',
                    total_chapters INTEGER DEFAULT 0,
                    file_size INTEGER DEFAULT 0,
                    word_count INTEGER DEFAULT 0,
                    added_time TEXT,
                    last_modified TEXT,
                    current_encoding TEXT,
                    display_name TEXT
                );

                -- 书库增强：标签为全局字典，book_tags 记录书籍与标签的多对多关系。
                -- 外键约束未开启，删书/改名时由 DbStore 在同一事务内显式维护。
                CREATE TABLE IF NOT EXISTS tags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    color TEXT DEFAULT '',
                    created_at TEXT
                );

                CREATE TABLE IF NOT EXISTS book_tags (
                    book_name TEXT NOT NULL,
                    tag_id INTEGER NOT NULL,
                    PRIMARY KEY (book_name, tag_id)
                );

                CREATE INDEX IF NOT EXISTS idx_book_tags_tag ON book_tags(tag_id);

                CREATE TABLE IF NOT EXISTS bookmarks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    book_name TEXT NOT NULL,
                    chapter INTEGER NOT NULL,
                    position INTEGER NOT NULL,
                    description TEXT DEFAULT '',
                    time TEXT,
                    FOREIGN KEY (book_name) REFERENCES books(name) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_bookmarks_book ON bookmarks(book_name);

                -- 划线批注：位置用「原文 + 该章节内第几次出现」描述。
                -- 不存字符偏移，是因为偏移会随章节重新渲染/解析细节变化而错位，
                -- 原文+序号对同一份书源是稳定的，也便于导出时直接引用。
                CREATE TABLE IF NOT EXISTS annotations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    book_name TEXT NOT NULL,
                    chapter INTEGER NOT NULL,
                    quote TEXT NOT NULL,
                    occurrence INTEGER NOT NULL DEFAULT 0,
                    note TEXT DEFAULT '',
                    color TEXT DEFAULT 'yellow',
                    created_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_annotations_book ON annotations(book_name, chapter);

                CREATE TABLE IF NOT EXISTS reading_progress (
                    book_name TEXT PRIMARY KEY,
                    chapter INTEGER DEFAULT 0,
                    scroll_percent INTEGER DEFAULT 0,
                    last_read TEXT,
                    FOREIGN KEY (book_name) REFERENCES books(name) ON DELETE CASCADE
                );

                -- 按天累计的阅读秒数：累计总时长只有一个数字，画不出趋势与连续天数，
                -- 因此单独按天记账（只增不改，删书也不回收）
                CREATE TABLE IF NOT EXISTS reading_daily (
                    day TEXT PRIMARY KEY,
                    seconds INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS notes (
                    id TEXT PRIMARY KEY,
                    title TEXT DEFAULT '',
                    content TEXT DEFAULT '',
                    color TEXT DEFAULT '',
                    `group` TEXT DEFAULT '',
                    created_at TEXT,
                    updated_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_notes_updated ON notes(updated_at);
            """)
            self._ensure_book_columns(conn)
            # 旧版本删书时不级联子表（外键约束一直未开启），残留的孤儿书签/进度行
            # 既占空间又会让「有书签的书」列表出现已删除的书名，启动时一次性清掉
            orphans = 0
            for table in ('bookmarks', 'reading_progress', 'annotations', 'book_tags'):
                orphans += conn.execute(
                    f"DELETE FROM {table} WHERE book_name NOT IN (SELECT name FROM books)"
                ).rowcount
            if orphans:
                logger.info(f"已清理孤儿书签/进度记录: {orphans} 条")
            conn.commit()

    def _ensure_book_columns(self, conn: sqlite3.Connection) -> None:
        """为旧库补齐书库增强字段

        只做 ADD COLUMN，已有数据保持原值；新增列都带默认值，旧书读出来即
        「跟随进度 / 未收藏 / 无自定义封面」，不会因为迁移丢书。
        """
        existing = {row['name'] for row in conn.execute("PRAGMA table_info(books)")}
        columns = {
            'author': "TEXT DEFAULT ''",
            'description': "TEXT DEFAULT ''",
            'custom_cover': "TEXT DEFAULT ''",
            'is_favorite': "INTEGER NOT NULL DEFAULT 0",
            'reading_status': "TEXT NOT NULL DEFAULT 'auto'",
        }
        for name, ddl in columns.items():
            if name in existing:
                continue
            conn.execute(f"ALTER TABLE books ADD COLUMN {name} {ddl}")
            logger.info(f"数据库迁移: books 新增字段 {name}")

    def close(self) -> None:
        """关闭所有线程的数据库连接（当前线程先做一次 checkpoint）"""
        with self._lock:
            current = getattr(self._local, 'conn', None)
            if current is not None:
                try:
                    current.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                except Exception:
                    pass
            for conn in self._connections:
                if conn is current:
                    continue
                try:
                    conn.close()
                except Exception:
                    pass
            if current is not None:
                try:
                    current.close()
                except Exception:
                    pass
                self._local.conn = None
            self._connections.clear()
            # 其它线程的 thread-local 仍握着已关闭的连接，靠代次让它们下次重建
            self._conn_generation += 1

    # ==================== 书籍操作 ====================

    def get_books(self) -> List[Dict[str, Any]]:
        """获取所有书籍"""
        with self._lock:
            conn = self._get_conn()
            rows = conn.execute("SELECT * FROM books ORDER BY added_time DESC").fetchall()
            return [dict(row) for row in rows]

    def get_book(self, name: str) -> Optional[Dict[str, Any]]:
        """获取指定书籍"""
        with self._lock:
            conn = self._get_conn()
            row = conn.execute("SELECT * FROM books WHERE name = ?", (name,)).fetchone()
            return dict(row) if row else None

    def add_book(self, book_data: Dict[str, Any]) -> bool:
        """添加书籍

        Args:
            book_data: 书籍数据字典，必须包含 name 字段
        """
        with self._lock:
            try:
                conn = self._get_conn()
                # 用 UPSERT 而不是 INSERT OR REPLACE：REPLACE 会先删后插，
                # 已存在的书再次被扫描/导入时会丢掉显示名、标签、收藏与封面设置。
                conn.execute("""
                    INSERT INTO books 
                    (name, file_path, original_encoding, total_chapters, file_size, 
                     word_count, added_time, last_modified, current_encoding, display_name,
                     author, description, custom_cover, is_favorite, reading_status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(name) DO UPDATE SET
                        file_path = excluded.file_path,
                        original_encoding = excluded.original_encoding,
                        total_chapters = excluded.total_chapters,
                        file_size = excluded.file_size,
                        word_count = excluded.word_count,
                        last_modified = excluded.last_modified,
                        current_encoding = excluded.current_encoding
                """, (
                    book_data.get('name'),
                    book_data.get('file_path', ''),
                    book_data.get('original_encoding', 'utf-8'),
                    book_data.get('total_chapters', 0),
                    book_data.get('file_size', 0),
                    book_data.get('word_count', 0),
                    book_data.get('added_time', datetime.now().isoformat()),
                    book_data.get('last_modified'),
                    book_data.get('current_encoding'),
                    book_data.get('display_name'),
                    book_data.get('author', ''),
                    book_data.get('description', ''),
                    book_data.get('custom_cover', ''),
                    1 if book_data.get('is_favorite') else 0,
                    book_data.get('reading_status', 'auto') or 'auto'
                ))
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"添加书籍失败: {e}")
                return False

    def update_book(self, name: str, updates: Dict[str, Any]) -> bool:
        """更新书籍信息

        Args:
            name: 书籍名称
            updates: 要更新的字段字典
        """
        with self._lock:
            try:
                allowed_fields = {'file_path', 'original_encoding', 'total_chapters', 
                                  'file_size', 'word_count', 'added_time', 'last_modified',
                                  'current_encoding', 'display_name', 'author', 'description',
                                  'custom_cover', 'is_favorite', 'reading_status'}
                filtered = {k: v for k, v in updates.items() if k in allowed_fields}
                if not filtered:
                    return False
                
                set_clause = ', '.join(f"{k} = ?" for k in filtered)
                values = list(filtered.values()) + [name]
                
                conn = self._get_conn()
                conn.execute(f"UPDATE books SET {set_clause} WHERE name = ?", values)
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"更新书籍失败: {e}")
                return False

    def remove_book(self, name: str) -> bool:
        """移除书籍记录，并在同一事务内级联删除其书签与阅读进度

        不依赖 PRAGMA foreign_keys：books 走 INSERT OR REPLACE 更新，
        开启外键后 REPLACE 会隐式删掉父子行（书签/进度被抹），故在此显式级联。
        """
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("DELETE FROM bookmarks WHERE book_name = ?", (name,))
                conn.execute("DELETE FROM reading_progress WHERE book_name = ?", (name,))
                conn.execute("DELETE FROM annotations WHERE book_name = ?", (name,))
                conn.execute("DELETE FROM book_tags WHERE book_name = ?", (name,))
                conn.execute("DELETE FROM books WHERE name = ?", (name,))
                conn.commit()
                return True
            except Exception as e:
                with suppress(Exception):
                    conn.rollback()
                logger.error(f"移除书籍失败: {e}")
                return False

    def rename_book(self, old_name: str, new_name: str, new_file_path: str) -> bool:
        """重命名书籍，并在同一事务内迁移其书签与阅读进度

        替代「remove_book + add_book」两步写法：后者在中途失败时会让书籍从库中消失。

        Args:
            old_name: 原书名
            new_name: 新书名
            new_file_path: 新的文件路径（调用方已完成物理改名）

        Returns:
            是否全部成功；失败时事务回滚，库内数据保持原样
        """
        with self._lock:
            conn = self._get_conn()
            try:
                # 不显式 BEGIN：交由 sqlite3 的隐式事务，全部语句共用一个事务，commit 前失败可整体回滚
                # 目标名若残留孤儿进度行（无对应书籍记录）会撞主键，先清掉，等价于旧代码的 INSERT OR REPLACE
                conn.execute("DELETE FROM reading_progress WHERE book_name = ?", (new_name,))
                conn.execute("DELETE FROM book_tags WHERE book_name = ?", (new_name,))
                cur = conn.execute("UPDATE books SET name = ?, file_path = ? WHERE name = ?",
                                   (new_name, new_file_path, old_name))
                if cur.rowcount != 1:
                    conn.rollback()
                    logger.error(f"重命名书籍失败: 未找到原记录 {old_name}")
                    return False
                conn.execute("UPDATE bookmarks SET book_name = ? WHERE book_name = ?",
                             (new_name, old_name))
                conn.execute("UPDATE reading_progress SET book_name = ? WHERE book_name = ?",
                             (new_name, old_name))
                conn.execute("UPDATE annotations SET book_name = ? WHERE book_name = ?",
                             (new_name, old_name))
                conn.execute("UPDATE book_tags SET book_name = ? WHERE book_name = ?",
                             (new_name, old_name))
                conn.commit()
                return True
            except Exception as e:
                with suppress(Exception):
                    conn.rollback()
                logger.error(f"重命名书籍失败: {old_name} -> {new_name}: {e}")
                return False

    def clear_all_books(self) -> bool:
        """清空所有书籍记录，并在同一事务内级联删除全部书签与阅读进度"""
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("DELETE FROM bookmarks")
                conn.execute("DELETE FROM reading_progress")
                conn.execute("DELETE FROM annotations")
                conn.execute("DELETE FROM book_tags")
                conn.execute("DELETE FROM books")
                conn.commit()
                return True
            except Exception as e:
                with suppress(Exception):
                    conn.rollback()
                logger.error(f"清空书籍失败: {e}")
                return False

    def has_book(self, name: str) -> bool:
        """检查书籍是否存在"""
        with self._lock:
            conn = self._get_conn()
            row = conn.execute("SELECT 1 FROM books WHERE name = ?", (name,)).fetchone()
            return row is not None

    # ==================== 书签操作 ====================

    def get_bookmarks(self, book_name: str) -> List[Dict[str, Any]]:
        """获取书籍的所有书签"""
        with self._lock:
            conn = self._get_conn()
            rows = conn.execute(
                "SELECT * FROM bookmarks WHERE book_name = ? ORDER BY chapter, position",
                (book_name,)
            ).fetchall()
            return [dict(row) for row in rows]

    def get_all_bookmarks(self) -> Dict[str, List[Dict[str, Any]]]:
        """获取所有书签，按书籍分组"""
        with self._lock:
            conn = self._get_conn()
            rows = conn.execute(
                "SELECT * FROM bookmarks ORDER BY book_name, chapter, position"
            ).fetchall()
            result: Dict[str, List[Dict[str, Any]]] = {}
            for row in rows:
                row_dict = dict(row)
                book_name = row_dict.pop('book_name')
                if book_name not in result:
                    result[book_name] = []
                result[book_name].append(row_dict)
            return result

    def add_bookmark(self, book_name: str, bookmark_data: Dict[str, Any]) -> bool:
        """添加书签"""
        with self._lock:
            try:
                conn = self._get_conn()
                conn.execute("""
                    INSERT INTO bookmarks (book_name, chapter, position, description, time)
                    VALUES (?, ?, ?, ?, ?)
                """, (
                    book_name,
                    bookmark_data.get('chapter', 0),
                    bookmark_data.get('position', 0),
                    bookmark_data.get('description', ''),
                    bookmark_data.get('time', datetime.now().isoformat())
                ))
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"添加书签失败: {e}")
                return False

    def update_bookmark(self, book_name: str, index: int, description: str) -> bool:
        """更新书签描述"""
        with self._lock:
            try:
                conn = self._get_conn()
                row = conn.execute("""
                    SELECT id FROM bookmarks 
                    WHERE book_name = ? 
                    ORDER BY chapter, position 
                    LIMIT 1 OFFSET ?
                """, (book_name, index)).fetchone()
                if row:
                    conn.execute(
                        "UPDATE bookmarks SET description = ? WHERE id = ?",
                        (description, row['id'])
                    )
                    conn.commit()
                    return True
                return False
            except Exception as e:
                logger.error(f"更新书签失败: {e}")
                return False

    def remove_bookmark(self, book_name: str, index: int) -> bool:
        """移除书签"""
        with self._lock:
            try:
                conn = self._get_conn()
                row = conn.execute("""
                    SELECT id FROM bookmarks 
                    WHERE book_name = ? 
                    ORDER BY chapter, position 
                    LIMIT 1 OFFSET ?
                """, (book_name, index)).fetchone()
                if row:
                    conn.execute("DELETE FROM bookmarks WHERE id = ?", (row['id'],))
                    conn.commit()
                    return True
                return False
            except Exception as e:
                logger.error(f"移除书签失败: {e}")
                return False

    def remove_book_bookmarks(self, book_name: str) -> bool:
        """移除书籍的所有书签"""
        with self._lock:
            try:
                conn = self._get_conn()
                conn.execute("DELETE FROM bookmarks WHERE book_name = ?", (book_name,))
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"移除书籍书签失败: {e}")
                return False

    def clear_all_bookmarks(self) -> bool:
        """清空所有书签"""
        with self._lock:
            try:
                conn = self._get_conn()
                conn.execute("DELETE FROM bookmarks")
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"清空书签失败: {e}")
                return False

    def count_bookmarks(self, book_name: Optional[str] = None) -> int:
        """统计书签数量"""
        with self._lock:
            conn = self._get_conn()
            if book_name:
                row = conn.execute(
                    "SELECT COUNT(*) as cnt FROM bookmarks WHERE book_name = ?",
                    (book_name,)
                ).fetchone()
            else:
                row = conn.execute("SELECT COUNT(*) as cnt FROM bookmarks").fetchone()
            return row['cnt'] if row else 0

    def get_bookmark_book_names(self) -> List[str]:
        """获取有书签的书籍名称"""
        with self._lock:
            conn = self._get_conn()
            rows = conn.execute(
                "SELECT DISTINCT book_name FROM bookmarks"
            ).fetchall()
            return [row['book_name'] for row in rows]

    # ==================== 划线批注 ====================

    def add_annotation(self, book_name: str, chapter: int, quote: str,
                       occurrence: int = 0, note: str = '',
                       color: str = 'yellow') -> Optional[int]:
        """新增划线/批注，返回自增 id；失败返回 None"""
        with self._lock:
            try:
                conn = self._get_conn()
                cur = conn.execute("""
                    INSERT INTO annotations
                        (book_name, chapter, quote, occurrence, note, color, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (book_name, int(chapter), quote, int(occurrence),
                      note, color, datetime.now().isoformat(timespec='seconds')))
                conn.commit()
                return int(cur.lastrowid)
            except Exception as e:
                logger.error(f"添加批注失败: {e}")
                return None

    def get_annotations(self, book_name: str, chapter: Optional[int] = None) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            if chapter is None:
                rows = conn.execute(
                    "SELECT * FROM annotations WHERE book_name = ? "
                    "ORDER BY chapter, occurrence, id", (book_name,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM annotations WHERE book_name = ? AND chapter = ? "
                    "ORDER BY occurrence, id", (book_name, int(chapter))
                ).fetchall()
            return [dict(row) for row in rows]

    def update_annotation(self, annotation_id: int, note: Optional[str] = None,
                          color: Optional[str] = None) -> bool:
        updates: Dict[str, Any] = {}
        if note is not None:
            updates['note'] = note
        if color is not None:
            updates['color'] = color
        if not updates:
            return False
        with self._lock:
            try:
                conn = self._get_conn()
                set_clause = ', '.join(f"{k} = ?" for k in updates)
                cur = conn.execute(
                    f"UPDATE annotations SET {set_clause} WHERE id = ?",
                    list(updates.values()) + [int(annotation_id)]
                )
                conn.commit()
                return cur.rowcount > 0
            except Exception as e:
                logger.error(f"更新批注失败: {e}")
                return False

    def remove_annotation(self, annotation_id: int) -> bool:
        with self._lock:
            try:
                conn = self._get_conn()
                cur = conn.execute("DELETE FROM annotations WHERE id = ?", (int(annotation_id),))
                conn.commit()
                return cur.rowcount > 0
            except Exception as e:
                logger.error(f"删除批注失败: {e}")
                return False

    def remove_book_annotations(self, book_name: str) -> bool:
        with self._lock:
            try:
                conn = self._get_conn()
                conn.execute("DELETE FROM annotations WHERE book_name = ?", (book_name,))
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"清空书籍批注失败: {e}")
                return False

    def count_annotations(self, book_name: Optional[str] = None) -> int:
        with self._lock:
            conn = self._get_conn()
            if book_name:
                row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM annotations WHERE book_name = ?", (book_name,)
                ).fetchone()
            else:
                row = conn.execute("SELECT COUNT(*) AS cnt FROM annotations").fetchone()
            return row['cnt'] if row else 0

    # ==================== 阅读进度操作 ====================

    def get_progress(self, book_name: str) -> Optional[Dict[str, Any]]:
        """获取书籍的阅读进度"""
        with self._lock:
            conn = self._get_conn()
            row = conn.execute(
                "SELECT * FROM reading_progress WHERE book_name = ?",
                (book_name,)
            ).fetchone()
            return dict(row) if row else None

    def get_all_progress(self) -> Dict[str, Dict[str, Any]]:
        """获取所有阅读进度"""
        with self._lock:
            conn = self._get_conn()
            rows = conn.execute("SELECT * FROM reading_progress").fetchall()
            return {row['book_name']: dict(row) for row in rows}

    def update_progress(self, book_name: str, chapter: int, scroll_percent: int) -> bool:
        """更新阅读进度"""
        with self._lock:
            try:
                conn = self._get_conn()
                conn.execute("""
                    INSERT OR REPLACE INTO reading_progress 
                    (book_name, chapter, scroll_percent, last_read)
                    VALUES (?, ?, ?, ?)
                """, (book_name, chapter, scroll_percent,
                      datetime.now().astimezone().isoformat(timespec='seconds')))
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"更新阅读进度失败: {e}")
                return False

    def remove_progress(self, book_name: str) -> bool:
        """移除阅读进度"""
        with self._lock:
            try:
                conn = self._get_conn()
                conn.execute(
                    "DELETE FROM reading_progress WHERE book_name = ?",
                    (book_name,)
                )
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"移除阅读进度失败: {e}")
                return False

    def clear_all_progress(self) -> bool:
        """清空所有阅读进度"""
        with self._lock:
            try:
                conn = self._get_conn()
                conn.execute("DELETE FROM reading_progress")
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"清空阅读进度失败: {e}")
                return False

    def get_last_read_book(self) -> Optional[str]:
        """获取最近阅读的书籍"""
        with self._lock:
            conn = self._get_conn()
            row = conn.execute("""
                SELECT book_name FROM reading_progress 
                ORDER BY last_read DESC LIMIT 1
            """).fetchone()
            return row['book_name'] if row else None

    # ==================== 阅读统计 ====================

    def add_reading_seconds(self, day: str, seconds: int) -> bool:
        """把一段阅读时长累加到指定日期（本地时区的 YYYY-MM-DD）"""
        if not day or seconds <= 0:
            return False
        with self._lock:
            try:
                conn = self._get_conn()
                conn.execute("""
                    INSERT INTO reading_daily (day, seconds) VALUES (?, ?)
                    ON CONFLICT(day) DO UPDATE SET seconds = seconds + excluded.seconds
                """, (day, int(seconds)))
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"累计阅读时长失败: {e}")
                return False

    def get_reading_daily(self) -> Dict[str, int]:
        """获取按天累计的阅读秒数 {YYYY-MM-DD: seconds}"""
        with self._lock:
            try:
                conn = self._get_conn()
                rows = conn.execute("SELECT day, seconds FROM reading_daily").fetchall()
                return {row['day']: int(row['seconds'] or 0) for row in rows}
            except Exception as e:
                logger.error(f"读取阅读统计失败: {e}")
                return {}

    def clear_reading_daily(self) -> bool:
        with self._lock:
            try:
                conn = self._get_conn()
                conn.execute("DELETE FROM reading_daily")
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"清空阅读统计失败: {e}")
                return False


    # ==================== 便签操作 ====================

    def get_notes(self) -> List[Dict[str, Any]]:
        """获取所有便签"""
        with self._lock:
            conn = self._get_conn()
            rows = conn.execute(
                "SELECT * FROM notes ORDER BY updated_at DESC"
            ).fetchall()
            return [dict(row) for row in rows]

    def get_note(self, note_id: str) -> Optional[Dict[str, Any]]:
        """获取指定便签"""
        with self._lock:
            conn = self._get_conn()
            row = conn.execute(
                "SELECT * FROM notes WHERE id = ?", (note_id,)
            ).fetchone()
            return dict(row) if row else None

    def add_note(self, note_data: Dict[str, Any]) -> bool:
        """添加便签"""
        with self._lock:
            try:
                conn = self._get_conn()
                now = datetime.now().isoformat(timespec='seconds')
                conn.execute("""
                    INSERT INTO notes (id, title, content, color, `group`, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (
                    note_data.get('id'),
                    note_data.get('title', ''),
                    note_data.get('content', ''),
                    note_data.get('color', ''),
                    note_data.get('group', ''),
                    note_data.get('created_at', now),
                    note_data.get('updated_at', now)
                ))
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"添加便签失败: {e}")
                return False

    def update_note(self, note_id: str, updates: Dict[str, Any]) -> bool:
        """更新便签"""
        with self._lock:
            try:
                allowed_fields = {'title', 'content', 'color', 'group', 'updated_at'}
                filtered = {k: v for k, v in updates.items() if k in allowed_fields}
                if not filtered:
                    return False
                
                if 'updated_at' not in filtered:
                    filtered['updated_at'] = datetime.now().isoformat(timespec='seconds')
                
                set_parts = []
                values = []
                for k, v in filtered.items():
                    if k == 'group':
                        set_parts.append("`group` = ?")
                    else:
                        set_parts.append(f"{k} = ?")
                    values.append(v)
                
                set_clause = ', '.join(set_parts)
                values.append(note_id)
                
                conn = self._get_conn()
                conn.execute(f"UPDATE notes SET {set_clause} WHERE id = ?", values)
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"更新便签失败: {e}")
                return False

    def remove_note(self, note_id: str) -> bool:
        """移除便签"""
        with self._lock:
            try:
                conn = self._get_conn()
                conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"移除便签失败: {e}")
                return False

    def remove_notes(self, note_ids: List[str]) -> int:
        """批量移除便签

        Returns:
            成功移除的数量
        """
        if not note_ids:
            return 0
        with self._lock:
            try:
                conn = self._get_conn()
                placeholders = ','.join('?' * len(note_ids))
                cursor = conn.execute(
                    f"DELETE FROM notes WHERE id IN ({placeholders})",
                    note_ids
                )
                conn.commit()
                return cursor.rowcount
            except Exception as e:
                logger.error(f"批量移除便签失败: {e}")
                return 0

    def clear_notes(self) -> bool:
        """清空所有便签"""
        with self._lock:
            try:
                conn = self._get_conn()
                conn.execute("DELETE FROM notes")
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"清空便签失败: {e}")
                return False

    def search_notes(self, query: str) -> List[Dict[str, Any]]:
        """搜索便签"""
        with self._lock:
            conn = self._get_conn()
            escaped = query.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
            pattern = f"%{escaped}%"
            rows = conn.execute("""
                SELECT * FROM notes 
                WHERE title LIKE ? ESCAPE '\\' OR content LIKE ? ESCAPE '\\' OR `group` LIKE ? ESCAPE '\\'
                ORDER BY updated_at DESC
            """, (pattern, pattern, pattern)).fetchall()
            return [dict(row) for row in rows]

    # ==================== 数据迁移 ====================

    def migrate_from_toml(self, toml_data: Dict[str, Any]) -> bool:
        """从 TOML 数据迁移到数据库

        Args:
            toml_data: TOML 配置文件的数据字典
        """
        with self._lock:
            try:
                # 迁移书籍数据
                bookshelf = toml_data.get('bookshelf', {})
                books = bookshelf.get('books', {})
                for name, book_data in books.items():
                    book_data['name'] = name
                    self.add_book(book_data)
                
                # 迁移书签数据
                bookmarks = toml_data.get('bookmarks', {})
                for book_name, bm_list in bookmarks.items():
                    for bm_data in bm_list:
                        self.add_bookmark(book_name, bm_data)
                
                # 迁移阅读进度
                progress = toml_data.get('reading_progress', {})
                for book_name, prog_data in progress.items():
                    self.update_progress(
                        book_name,
                        prog_data.get('chapter', 0),
                        prog_data.get('scroll_percent', prog_data.get('position', 0))
                    )
                
                # 迁移便签
                notes = toml_data.get('notes', [])
                if isinstance(notes, list):
                    for note_data in notes:
                        if isinstance(note_data, dict) and note_data.get('id'):
                            self.add_note(note_data)
                
                logger.info(f"数据迁移完成: {len(books)} 本书, {len(notes)} 条便签")
                return True
            except Exception as e:
                logger.error(f"数据迁移失败: {e}")
                return False

    def has_data(self) -> bool:
        """检查数据库是否有数据"""
        with self._lock:
            conn = self._get_conn()
            book_count = conn.execute("SELECT COUNT(*) as cnt FROM books").fetchone()['cnt']
            return book_count > 0
