"""存储管理：占用统计 + 智能清理（后台任务 + 进度轮询）

划分原则：
- 可清理（再生性强）：朗读音频残留、运行日志、临时半成品、章节解析缓存
- 永不清理：书籍本体、配置、主题、字体、阅读数据（数据库）
- 全文索引只统计不清理：删掉要重建，属于「功能受损」换空间，不放进一键清理
"""
import os
import shutil
import threading
import time

from loguru import logger

from src.utils.file_utils import get_tts_temp_dir

_TEMP_SUFFIXES = ('.part', '.tmp')
_LOG_PREFIXES = ('cardread_web', 'cardread_error')
# 日志超过这个体积才建议清理，否则没必要动
LOG_RECOMMEND_BYTES = 5 * 1024 * 1024


def _tree_files(root, match=None):
    """遍历目录下所有文件（递归），返回 [(path, size)]"""
    result = []
    if not root or not os.path.isdir(root):
        return result
    for base, _dirs, names in os.walk(root):
        for name in names:
            path = os.path.join(base, name)
            if match and not match(name, path):
                continue
            try:
                result.append((path, os.path.getsize(path)))
            except OSError:
                continue
    return result


def _top_files(root, match):
    """只扫目录顶层（日志、索引这类都在根上）"""
    result = []
    if not root or not os.path.isdir(root):
        return result
    for entry in os.scandir(root):
        if not entry.is_file():
            continue
        try:
            if match(entry.name, entry.path):
                result.append((entry.path, entry.stat().st_size))
        except OSError:
            continue
    return result


class StorageMixin:
    """设置页「存储与清理」的数据与动作"""

    # ── 路径 ──

    def _tts_session_dir(self) -> str:
        return get_tts_temp_dir()

    def _reset_tts_session(self) -> None:
        """启动时清掉上一次运行残留的朗读音频"""
        try:
            shutil.rmtree(self._tts_session_dir(), ignore_errors=True)
        except OSError:
            pass

    # ── 分类扫描 ──

    def _scan_tts(self):
        root = self._tts_session_dir()
        return _tree_files(root, lambda name, path: name.endswith(('.wav', '.part')))

    def _scan_logs(self):
        return _top_files(self._appdata_dir, lambda name, path: name.startswith(_LOG_PREFIXES))

    def _scan_temp(self):
        appdata = self._appdata_dir
        cache = self._dirs.get('cache') or os.path.join(appdata, 'cache')
        items = _top_files(appdata, lambda name, path: name.endswith(_TEMP_SUFFIXES)
                           or name.startswith('_drag_tmp_'))
        items += _tree_files(cache, lambda name, path: name.endswith('.part'))
        return items

    def _scan_parse_cache(self):
        cache = self._dirs.get('cache') or os.path.join(self._appdata_dir, 'cache')
        items = _tree_files(cache, lambda name, path: name.endswith('.cache.gz'))
        # 分页阅读的页图会长期留在 cache 下，同样属于可再生的解析产物
        for sub in ('pdf_pages', 'cbz_pages'):
            items += _tree_files(os.path.join(cache, sub))
        return items

    def _scan_index(self):
        return _top_files(self._appdata_dir, lambda name, path: name.startswith('search_index.db'))

    def _scan_books(self):
        books = self._dirs.get('books') or os.path.join(self._appdata_dir, 'book')
        return _tree_files(books)

    def _collect(self):
        """一次性收集各分类的文件清单（清理时复用同一份快照）"""
        return {
            'tts': self._scan_tts(),
            'logs': self._scan_logs(),
            'temp': self._scan_temp(),
            'parse_cache': self._scan_parse_cache(),
            'index': self._scan_index(),
            'books': self._scan_books(),
        }

    # ── 对外接口 ──

    def get_storage_overview(self) -> dict:
        snapshot = self._collect()
        total = 0
        items = []
        meta = {
            'tts': ('朗读音频', '播完即删，这里只是异常退出留下的残留', True, True),
            'logs': ('运行日志', '排查问题用，日志较多时建议清理', False, True),
            'temp': ('临时文件', '导入/解析中断留下的半成品', False, True),
            'parse_cache': ('章节与页面缓存', '删掉下次打开书会重新解析 / 渲染（会慢一点）', False, True),
            'books': ('书籍文件', '你的书，永远不动', False, False),
            'index': ('全文检索索引', '删掉需重建，不放进一键清理', False, False),
        }
        for key in ('tts', 'logs', 'temp', 'parse_cache', 'books', 'index'):
            files = snapshot[key]
            size = sum(s for _, s in files)
            label, desc, always, cleanable = meta[key]
            if key == 'logs' and size < LOG_RECOMMEND_BYTES:
                recommended = False
            elif key == 'tts':
                recommended = size > 0
            else:
                recommended = cleanable and size > 0
            items.append({
                'key': key,
                'label': label,
                'desc': desc,
                'bytes': size,
                'files': len(files),
                'cleanable': cleanable,
                'recommended': bool(recommended),
                'preselected': bool(recommended),
            })
            total += size

        try:
            usage = shutil.disk_usage(self._appdata_dir)
            disk = {'free': usage.free, 'total': usage.total}
        except OSError:
            disk = {'free': 0, 'total': 0}

        return {
            'success': True,
            'total_bytes': total,
            'disk': disk,
            'items': items,
            'cleaning': bool(getattr(self, '_clean_state', {}).get('running')),
        }

    def _clean_state_lock(self):
        lock = getattr(self, '_clean_lock', None)
        if lock is None:
            lock = threading.Lock()
            self._clean_lock = lock
        return lock

    def start_smart_clean(self, keys=None) -> dict:
        """按分类清理；keys 为空则清理所有建议项"""
        with self._clean_state_lock():
            state = getattr(self, '_clean_state', None)
            if state and state.get('running'):
                return {'success': False, 'error': '正在清理中'}

            snapshot = self._collect()
            meta = {
                'tts': '朗读音频', 'logs': '运行日志',
                'temp': '临时文件', 'parse_cache': '章节解析缓存',
            }
            if keys:
                selected = [k for k in keys if k in meta and snapshot.get(k)]
            else:
                selected = [k for k in meta
                            if snapshot.get(k) and (k != 'logs'
                                                    or sum(s for _, s in snapshot['logs']) >= LOG_RECOMMEND_BYTES)]
            plan = [(k, snapshot[k]) for k in selected]
            total = sum(size for _, files in plan for _, size in files)
            before = sum(size for files in snapshot.values() for _, size in files)

            state = {
                'running': True, 'percent': 0, 'current': '',
                'freed': 0, 'failed': 0, 'total_bytes': total,
                'before': before, 'after': before, 'error': '',
                'started_at': time.time(), 'finished_at': 0,
            }
            self._clean_state = state

        if not plan or total == 0:
            with self._clean_state_lock():
                self._clean_state['running'] = False
                self._clean_state['percent'] = 100
                self._clean_state['finished_at'] = time.time()
                self._clean_state['current'] = ''
            return {'success': True, 'nothing': True}

        thread = threading.Thread(target=self._run_clean, args=(plan, total, before),
                                  name='smart-clean', daemon=True)
        thread.start()
        return {'success': True, 'planned_bytes': total}

    def _run_clean(self, plan, total, before):
        freed = failed = 0
        for key, files in plan:
            with self._clean_state_lock():
                self._clean_state['current'] = _label_of(key)
            for path, size in files:
                try:
                    os.remove(path)
                    freed += size
                except FileNotFoundError:
                    pass
                except OSError as e:
                    failed += 1
                    logger.debug(f"清理失败 {path}: {e}")
                with self._clean_state_lock():
                    self._clean_state['freed'] = freed
                    self._clean_state['failed'] = failed
                    if total:
                        self._clean_state['percent'] = min(99, int(freed * 100 / total))

        # 清空朗读音频目录本身（残留空目录）
        try:
            shutil.rmtree(self._tts_session_dir(), ignore_errors=True)
        except OSError:
            pass

        with self._clean_state_lock():
            after = max(before - freed, 0)
            self._clean_state.update({
                'running': False, 'percent': 100, 'current': '',
                'freed': freed, 'failed': failed, 'after': after,
                'finished_at': time.time(),
            })
        logger.info(f"智能清理完成：释放 {freed / 1048576:.1f} MB，失败 {failed} 个")

    def get_clean_progress(self) -> dict:
        state = getattr(self, '_clean_state', None)
        if not state:
            return {'success': True, 'running': False, 'percent': 0, 'freed': 0}
        return {'success': True, **{k: state[k] for k in
                                    ('running', 'percent', 'current', 'freed',
                                     'failed', 'total_bytes', 'before', 'after', 'error')}}


_LABELS = {'tts': '朗读音频', 'logs': '运行日志', 'temp': '临时文件', 'parse_cache': '章节与页面缓存'}


def _label_of(key):
    return _LABELS.get(key, key)
