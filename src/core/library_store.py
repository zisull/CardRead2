"""书库增强数据访问

书籍标签属于书库维度的附加数据，单独放在这里，避免 db_store.py 继续膨胀。
本类作为 DbStore 的混入使用，依赖 DbStore 提供 `_lock` 与 `_get_conn()`。
"""
import sqlite3
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from loguru import logger


class LibraryStoreMixin:
    """标签与书籍-标签关联的数据库读写"""

    def get_tags(self) -> List[Dict[str, Any]]:
        """获取全部标签及其书籍数量"""
        with self._lock:
            conn = self._get_conn()
            rows = conn.execute("""
                SELECT t.id, t.name, t.color, COUNT(bt.book_name) AS book_count
                FROM tags t
                LEFT JOIN book_tags bt ON bt.tag_id = t.id
                GROUP BY t.id
                ORDER BY t.name COLLATE NOCASE
            """).fetchall()
            return [dict(row) for row in rows]

    def create_tag(self, name: str, color: str = '') -> Optional[Dict[str, Any]]:
        """新建标签；名称重复时返回 None"""
        tag_name = (name or '').strip()
        if not tag_name:
            return None
        with self._lock:
            try:
                conn = self._get_conn()
                cur = conn.execute(
                    "INSERT INTO tags (name, color, created_at) VALUES (?, ?, ?)",
                    (tag_name, color or '', datetime.now().isoformat(timespec='seconds')),
                )
                conn.commit()
                return {'id': int(cur.lastrowid), 'name': tag_name,
                        'color': color or '', 'book_count': 0}
            except sqlite3.IntegrityError:
                return None
            except Exception as e:
                logger.error(f"新建标签失败: {e}")
                return None

    def update_tag(self, tag_id: int, name: str, color: str = '') -> bool:
        """重命名标签或修改颜色；名称冲突返回 False"""
        tag_name = (name or '').strip()
        if not tag_name:
            return False
        with self._lock:
            try:
                conn = self._get_conn()
                cur = conn.execute(
                    "UPDATE tags SET name = ?, color = ? WHERE id = ?",
                    (tag_name, color or '', int(tag_id)),
                )
                conn.commit()
                return cur.rowcount > 0
            except sqlite3.IntegrityError:
                return False
            except Exception as e:
                logger.error(f"更新标签失败: {e}")
                return False

    def delete_tag(self, tag_id: int) -> bool:
        """删除标签，并解除其与所有书籍的关联"""
        with self._lock:
            try:
                conn = self._get_conn()
                conn.execute("DELETE FROM book_tags WHERE tag_id = ?", (int(tag_id),))
                cur = conn.execute("DELETE FROM tags WHERE id = ?", (int(tag_id),))
                conn.commit()
                return cur.rowcount > 0
            except Exception as e:
                logger.error(f"删除标签失败: {e}")
                return False

    def get_book_tags_map(self) -> Dict[str, List[Dict[str, Any]]]:
        """获取全部书籍的标签，按书籍名分组"""
        with self._lock:
            conn = self._get_conn()
            rows = conn.execute("""
                SELECT bt.book_name, t.id, t.name, t.color
                FROM book_tags bt
                JOIN tags t ON t.id = bt.tag_id
                ORDER BY t.name COLLATE NOCASE
            """).fetchall()
            result: Dict[str, List[Dict[str, Any]]] = {}
            for row in rows:
                item = dict(row)
                book_name = item.pop('book_name')
                result.setdefault(book_name, []).append(item)
            return result

    def get_book_tags(self, book_name: str) -> List[Dict[str, Any]]:
        """获取单本书的标签"""
        with self._lock:
            conn = self._get_conn()
            rows = conn.execute("""
                SELECT t.id, t.name, t.color
                FROM book_tags bt
                JOIN tags t ON t.id = bt.tag_id
                WHERE bt.book_name = ?
                ORDER BY t.name COLLATE NOCASE
            """, (book_name,)).fetchall()
            return [dict(row) for row in rows]

    def set_book_tags(self, book_name: str, tag_ids: Iterable[int]) -> bool:
        """覆盖式设置某本书的标签集合"""
        clean_ids = []
        for value in tag_ids or []:
            try:
                tag_id = int(value)
            except (TypeError, ValueError):
                continue
            if tag_id > 0 and tag_id not in clean_ids:
                clean_ids.append(tag_id)
        with self._lock:
            try:
                conn = self._get_conn()
                valid = set()
                if clean_ids:
                    placeholders = ','.join('?' * len(clean_ids))
                    valid = {
                        row['id'] for row in conn.execute(
                            f"SELECT id FROM tags WHERE id IN ({placeholders})", clean_ids
                        ).fetchall()
                    }
                conn.execute("DELETE FROM book_tags WHERE book_name = ?", (book_name,))
                if valid:
                    conn.executemany(
                        "INSERT OR IGNORE INTO book_tags (book_name, tag_id) VALUES (?, ?)",
                        [(book_name, tag_id) for tag_id in clean_ids if tag_id in valid],
                    )
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"设置书籍标签失败: {e}")
                return False
