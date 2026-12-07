"""应用信息与日志读取 Mixin

从 api_windows.py 拆出。
"""
import os
import re
from typing import Any, Dict

from loguru import logger


class AppInfoMixin:
    """应用信息与日志读取/清理"""

    # ── 应用信息 ──

    def get_app_info(self) -> Dict[str, Any]:
        from src.config import (
            APP_DISPLAY_NAME, APP_VERSION, COPYRIGHT, get_version_text,
            AUTHOR_INFO,
        )
        return {
            'name': APP_DISPLAY_NAME,
            'version': APP_VERSION,
            'copyright': COPYRIGHT,
            'version_text': get_version_text(),
            'author_info': AUTHOR_INFO,
        }

    def get_logs(self, level: str = 'ALL', limit: int = 500, search: str = '') -> Dict[str, Any]:
        try:
            log_file = os.path.join(self._appdata_dir, 'cardread_web.log')
            if not os.path.isfile(log_file):
                return {'logs': [], 'total': 0, 'file': log_file}
            with open(log_file, 'r', encoding='utf-8', errors='replace') as f:
                lines = f.readlines()
            entries = []
            _LEVEL_RE = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3})\s*\|\s*(DEBUG|INFO|WARNING|ERROR|CRITICAL)\s*\|\s*(.+?):(.+)$')
            for line in reversed(lines):
                line = line.rstrip('\n\r')
                if not line:
                    continue
                m = _LEVEL_RE.match(line)
                if m:
                    entry = {
                        'time': m.group(1), 'level': m.group(2),
                        'source': m.group(3).strip(), 'message': m.group(4).strip(),
                    }
                else:
                    if entries and not line.startswith(('20', '19')):
                        entries[-1]['message'] += '\n' + line
                        continue
                    entry = {'time': '', 'level': 'INFO', 'source': '', 'message': line}
                if level and level != 'ALL' and entry['level'] != level:
                    continue
                if search and search.lower() not in entry['message'].lower() and search.lower() not in entry['source'].lower():
                    continue
                entries.append(entry)
                if len(entries) >= limit:
                    break
            entries.reverse()
            return {'logs': entries, 'total': len(entries), 'file': log_file}
        except Exception as e:
            logger.error(f"读取日志失败: {e}")
            return {'logs': [], 'total': 0, 'error': str(e)}

    def clear_logs(self) -> Dict[str, Any]:
        try:
            from src.utils.logging_config import (
                LOG_FILE_NAME, ERROR_LOG_FILE_NAME, configure_logging,
            )
            log_file = os.path.join(self._appdata_dir, LOG_FILE_NAME)
            error_log = os.path.join(self._appdata_dir, ERROR_LOG_FILE_NAME)
            skipped = []
            # loguru 持续占用日志文件句柄，Windows 上直接 open('w') 会 PermissionError
            # 方案：先 complete() 刷新缓冲，remove() 释放句柄，清空文件，再按统一配置重建 handler
            logger.complete()
            logger.remove()
            for f in [log_file, error_log]:
                if os.path.isfile(f):
                    try:
                        with open(f, 'w', encoding='utf-8') as fh:
                            fh.write('')
                    except OSError as e:
                        skipped.append(f"{f}: {e}")
            # 无论清空是否全部成功，都恢复 handler（配置与启动时同源，不再各自硬编码）
            configure_logging(self._appdata_dir)
            logger.info("日志已清空")
            return {'success': True, 'skipped': skipped}
        except Exception as e:
            from src.utils.logging_config import configure_logging
            try:
                configure_logging(self._appdata_dir)
            except Exception:
                pass
            return {'success': False, 'error': str(e)}
