"""桌面快速打开 Mixin

接收命令行参数或命名管道转发的文件路径：走现有导入流程进书架，
随后打开阅读窗口。同一文件（按文件名）已导入时直接打开，不重复入库。

注册表相关方法只做薄封装，实际逻辑在 src.utils.file_association，
便于单独测试且不把 winreg 依赖带进 Api 主体。
"""
import os
import threading
from typing import Any, Dict, List

from loguru import logger

from src.core.quick_open import book_name_for_path, parse_open_paths
from src.utils.file_association import (
    get_cardnotes_association_status,
    get_file_association_status,
    register_cardnotes_association,
    register_file_association,
    remove_cardnotes_association,
    remove_file_association,
)


class QuickOpenMixin:
    """快速打开与 .md 右键关联"""

    def _quick_open_mutex(self) -> threading.RLock:
        lock = getattr(self, '_quick_open_lock', None)
        if lock is None:
            lock = threading.RLock()
            self._quick_open_lock = lock
        return lock

    # ── 打开文件 ──

    def handle_quick_open_paths(self, paths: List[str]) -> Dict[str, Any]:
        """导入并打开一批文件；供启动流程与命名管道共用"""
        targets = parse_open_paths(paths or [])
        result: Dict[str, Any] = {
            'success': False, 'opened': [], 'imported': 0, 'errors': [],
        }
        if not targets:
            result['errors'].append('没有可打开的文件')
            return result

        with self._quick_open_mutex():
            for path in targets:
                try:
                    name = book_name_for_path(path)
                    if not name:
                        result['errors'].append(f'{os.path.basename(path)}: 无效的文件名')
                        continue
                    existed = self._book_manager.has_book(name)
                    if not existed:
                        imported = self.import_books([path])
                        if not imported.get('added') and not imported.get('skipped'):
                            errors = imported.get('errors') or []
                            result['errors'].extend(
                                errors or [f'{os.path.basename(path)}: 导入失败'])
                            continue
                        result['imported'] += 1
                    opened = self.open_book(name)
                    if not opened.get('success'):
                        result['errors'].append(
                            f'{os.path.basename(path)}: {opened.get("error") or "打开失败"}')
                        continue
                    if not self.open_reader_window(name):
                        result['errors'].append(f'{os.path.basename(path)}: 阅读窗口打开失败')
                        continue
                    result['opened'].append(name)
                except Exception as e:
                    logger.error(f"快速打开失败 [{path}]: {e}")
                    result['errors'].append(f'{os.path.basename(path)}: {e}')

        result['success'] = bool(result['opened'])
        if result['success']:
            logger.info(
                f"快速打开完成: 打开 {len(result['opened'])} 个，"
                f"新导入 {result['imported']} 个")
        else:
            logger.warning(f"快速打开未成功: {result['errors']}")
        return result

    # ── .md 右键注册 ──

    def get_md_association_status(self) -> Dict[str, Any]:
        return get_file_association_status()

    def register_md_association(self) -> Dict[str, Any]:
        return register_file_association()

    def remove_md_association(self) -> Dict[str, Any]:
        return remove_file_association()

    # ── .cardnotes 默认关联 ──

    def get_cardnotes_association_status(self) -> Dict[str, Any]:
        return get_cardnotes_association_status()

    def register_cardnotes_association(self) -> Dict[str, Any]:
        return register_cardnotes_association()

    def remove_cardnotes_association(self) -> Dict[str, Any]:
        return remove_cardnotes_association()
