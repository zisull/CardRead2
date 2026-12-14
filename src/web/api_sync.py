"""书库备份与 WebDAV 同步接口

前端设置页的「书库备份与同步」卡片调用这里的方法：
- 导出 / 恢复本地备份包（merge 语义，绝不删除本机数据）
- 保存 WebDAV 配置、测试连接、上传、下载

WebDAV 密码沿用项目现有的配置存储方式（TOML 设置项），只保存在本机；
get_webdav_config 不返回密码，备份包也只包含书库表，不包含任何设置项。
"""
import os
from datetime import datetime
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from loguru import logger

from src.config import APP_VERSION
from src.core.library_backup import BackupError, LibraryBackup
from src.core.webdav_client import WebDAVClient, WebDAVError

_URL_SETTING = 'webdav_url'
_USER_SETTING = 'webdav_username'
_PASSWORD_SETTING = 'webdav_password'
_REMOTE_SETTING = 'webdav_remote_path'
_LAST_ETAG_SETTING = 'webdav_last_etag'
_LAST_FP_SETTING = 'webdav_last_fingerprint'
_LAST_SYNC_SETTING = 'webdav_last_sync_at'

DEFAULT_REMOTE_PATH = 'cardread/library-backup.cdlb'
_MAX_REMOTE_PATH_LEN = 300


def _now_iso() -> str:
    return datetime.now().isoformat(timespec='seconds')


def _default_backup_name() -> str:
    return 'cardread-library-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '.cdlb'


class SyncMixin:
    """书库备份、恢复与 WebDAV 同步"""

    # ── 内部工具 ──

    def _library_backup(self) -> LibraryBackup:
        return LibraryBackup(
            self._data_store.db_store.db_path,
            self._covers_dir(),
            self._dirs.get('books', ''),
            app_version=APP_VERSION,
        )

    def _after_library_changed(self) -> None:
        """恢复/下载后清空书库、封面与预览缓存"""
        try:
            self._invalidate_books_cache()
        except Exception:
            pass
        self._cover_cache.clear()
        self._custom_cover_cache.clear()
        try:
            self._preview_cache.clear()
        except Exception:
            pass

    def _dialog_window(self):
        """取可用的窗口用于文件对话框；主窗已销毁时抛出可读错误"""
        import webview
        window = getattr(self, '_window', None)
        if window is not None:
            try:
                if window in webview.windows:
                    return window
            except Exception:
                pass
        raise BackupError('主窗口不可用，请先打开书架后再试')

    def _select_save_path(self, filename: str) -> Optional[str]:
        import webview
        result = self._dialog_window().create_file_dialog(
            webview.FileDialog.SAVE,
            save_filename=filename,
            file_types=('书库备份包 (*.cdlb)', 'Zip 压缩包 (*.zip)'),
        )
        if not result:
            return None
        path = result if isinstance(result, str) else result[0]
        if not os.path.splitext(path)[1]:
            path += '.cdlb'
        return path

    def _select_open_path(self) -> Optional[str]:
        import webview
        result = self._dialog_window().create_file_dialog(
            webview.FileDialog.OPEN,
            file_types=('书库备份包 (*.cdlb;*.zip)', '所有文件 (*.*)'),
        )
        if not result:
            return None
        return result if isinstance(result, str) else result[0]

    # ── 本地备份 / 恢复 ──

    def export_library_backup(self) -> Dict[str, Any]:
        """选择保存位置并导出备份包"""
        try:
            path = self._select_save_path(_default_backup_name())
            if not path:
                return {'success': True, 'cancelled': True}
            result = self._library_backup().export_to(path)
            logger.info(f"书库备份已导出: {path}（{result.get('books', 0)} 本）")
            return {
                'success': True,
                'path': path,
                'message': f"已导出 {result.get('books', 0)} 本书的书库数据",
                **result,
            }
        except BackupError as e:
            return {'success': False, 'error': str(e)}
        except Exception as e:
            logger.error(f"导出书库备份失败: {e}")
            return {'success': False, 'error': '导出备份失败'}

    def restore_library_backup(self, file_path: Optional[str] = None,
                               mode: str = 'merge') -> Dict[str, Any]:
        """从备份包恢复（合并，不删除本机数据）"""
        try:
            path = file_path or self._select_open_path()
            if not path:
                return {'success': True, 'cancelled': True}
            result = self._library_backup().import_from(path, mode=mode)
            self._after_library_changed()
            logger.info(f"书库备份已恢复: {path} -> {result}")
            return {
                'success': True,
                'path': path,
                'message': self._restore_message(result),
                **result,
            }
        except BackupError as e:
            return {'success': False, 'error': str(e)}
        except Exception as e:
            logger.error(f"恢复书库备份失败: {e}")
            return {'success': False, 'error': '恢复备份失败'}

    @staticmethod
    def _restore_message(stats: Dict[str, Any]) -> str:
        parts = [f"新增 {stats.get('books_added', 0)} 本",
                 f"合并 {stats.get('books_merged', 0)} 本"]
        if stats.get('bookmarks_added'):
            parts.append(f"书签 +{stats['bookmarks_added']}")
        if stats.get('annotations_added'):
            parts.append(f"批注 +{stats['annotations_added']}")
        if stats.get('progress_restored'):
            parts.append(f"进度 {stats['progress_restored']} 条")
        if stats.get('covers_restored'):
            parts.append(f"封面 {stats['covers_restored']} 张")
        if stats.get('missing_files'):
            parts.append(f"{stats['missing_files']} 本书文件暂不在本机")
        return '恢复完成：' + '，'.join(parts)

    # ── WebDAV 配置 ──

    def get_webdav_config(self) -> Dict[str, Any]:
        return {
            'success': True,
            'url': str(self._data_store.get_setting(_URL_SETTING, '') or ''),
            'username': str(self._data_store.get_setting(_USER_SETTING, '') or ''),
            'has_password': bool(self._data_store.get_setting(_PASSWORD_SETTING, '')),
            'remote_path': self._webdav_remote_path(),
            'default_remote_path': DEFAULT_REMOTE_PATH,
            'last_sync_at': str(self._data_store.get_setting(_LAST_SYNC_SETTING, '') or ''),
            'last_etag': str(self._data_store.get_setting(_LAST_ETAG_SETTING, '') or ''),
        }

    def set_webdav_config(self, url: Optional[str] = None,
                          username: Optional[str] = None,
                          password: Optional[str] = None,
                          remote_path: Optional[str] = None,
                          clear_password: bool = False) -> Dict[str, Any]:
        """保存 WebDAV 配置；密码留空表示保持原值"""
        updates: Dict[str, Any] = {}
        reset_sync_state = False
        try:
            if url is not None:
                normalized_url = str(url).strip().rstrip('/')
                parsed = urlparse(normalized_url)
                if normalized_url and (parsed.scheme not in ('http', 'https')
                                       or not parsed.netloc):
                    return {'success': False, 'error': '服务器地址必须以 http:// 或 https:// 开头'}
                if len(normalized_url) > 500:
                    return {'success': False, 'error': '服务器地址过长'}
                if normalized_url != str(self._data_store.get_setting(_URL_SETTING, '') or ''):
                    reset_sync_state = True
                updates[_URL_SETTING] = normalized_url
            if username is not None:
                new_user = str(username).strip()[:200]
                old_user = str(self._data_store.get_setting(_USER_SETTING, '') or '')
                if new_user != old_user:
                    reset_sync_state = True
                updates[_USER_SETTING] = new_user
            if remote_path is not None:
                normalized_path = self._normalize_remote_path(remote_path)
                if normalized_path != self._webdav_remote_path():
                    reset_sync_state = True
                updates[_REMOTE_SETTING] = normalized_path
            if clear_password:
                updates[_PASSWORD_SETTING] = ''
            elif isinstance(password, str) and password:
                if len(password) > 500:
                    return {'success': False, 'error': '密码过长'}
                updates[_PASSWORD_SETTING] = password
            if reset_sync_state:
                updates.update({
                    _LAST_ETAG_SETTING: '',
                    _LAST_FP_SETTING: '',
                    _LAST_SYNC_SETTING: '',
                })
            if not updates:
                return {'success': False, 'error': '没有需要保存的配置'}
            self._data_store.update_settings(updates)
            self._save_immediate()
            logger.info(f"WebDAV 配置已更新: {sorted(updates)}")
            return {'success': True, **self.get_webdav_config()}
        except ValueError as e:
            return {'success': False, 'error': str(e)}
        except Exception as e:
            logger.error(f"保存 WebDAV 配置失败: {e}")
            return {'success': False, 'error': '保存配置失败'}

    @staticmethod
    def _normalize_remote_path(path: Any) -> str:
        text = str(path or '').strip().replace('\\', '/').strip('/')
        if not text:
            return DEFAULT_REMOTE_PATH
        parts = [part for part in text.split('/') if part not in ('', '.')]
        if any(part == '..' for part in parts) or len(text) > _MAX_REMOTE_PATH_LEN:
            raise ValueError('云端路径不合法')
        return '/'.join(parts)

    def _webdav_remote_path(self) -> str:
        raw = self._data_store.get_setting(_REMOTE_SETTING, '')
        try:
            return self._normalize_remote_path(raw) if raw else DEFAULT_REMOTE_PATH
        except ValueError:
            return DEFAULT_REMOTE_PATH

    def _webdav_client(self) -> WebDAVClient:
        url = str(self._data_store.get_setting(_URL_SETTING, '') or '').strip()
        if not url:
            raise WebDAVError('请先填写并保存 WebDAV 服务器地址')
        return WebDAVClient(
            url,
            str(self._data_store.get_setting(_USER_SETTING, '') or ''),
            str(self._data_store.get_setting(_PASSWORD_SETTING, '') or ''),
        )

    # ── WebDAV 动作 ──

    def test_webdav_connection(self) -> Dict[str, Any]:
        try:
            info = self._webdav_client().test_connection()
            return {'success': True, 'message': '连接成功', **info}
        except WebDAVError as e:
            return {'success': False, 'error': str(e)}
        except Exception as e:
            logger.error(f"WebDAV 连接测试失败: {e}")
            return {'success': False, 'error': '连接测试失败'}

    def webdav_upload(self, force: bool = False) -> Dict[str, Any]:
        """上传当前书库到云端；远端已变化时返回 conflict，需 force 确认"""
        try:
            client = self._webdav_client()
            remote_path = self._webdav_remote_path()
            remote = client.head(remote_path)
            last_etag = str(self._data_store.get_setting(_LAST_ETAG_SETTING, '') or '')
            if remote.get('exists') and not force:
                remote_version = str(remote.get('version') or '')
                if not last_etag:
                    return self._remote_conflict(
                        remote, 'remote_exists',
                        '云端已存在备份文件，本机尚未与它同步；继续上传会覆盖云端。')
                if remote_version != last_etag:
                    return self._remote_conflict(
                        remote, 'remote_changed',
                        '云端备份已被其它设备更新；继续上传会覆盖云端较新的备份。')

            helper = self._library_backup()
            package, fingerprint, stats = helper.build_package_bytes()
            client.ensure_directory(remote_path)
            # 把刚才 HEAD 看到的版本带进 PUT：即使中间被其它设备更新，也会以 412 失败
            uploaded = client.upload(
                remote_path, package,
                if_match=str(remote.get('etag') or ''),
                if_none_match=not remote.get('exists'),
                if_unmodified_since=str(remote.get('last_modified') or ''),
            )
            version = str(uploaded.get('version') or remote.get('version') or '')
            synced_at = _now_iso()
            self._data_store.update_settings({
                _LAST_ETAG_SETTING: version,
                _LAST_FP_SETTING: fingerprint,
                _LAST_SYNC_SETTING: synced_at,
            })
            self._save_immediate()
            logger.info(f"书库已上传 WebDAV: {remote_path}（{len(package)} 字节）")
            return {
                'success': True,
                'message': f"已上传 {stats.get('books', 0)} 本书的书库数据",
                'bytes': len(package),
                'remote': self._public_remote(remote_path, uploaded),
                'synced_at': synced_at,
                'stats': stats,
            }
        except (WebDAVError, BackupError) as e:
            return {'success': False, 'error': str(e), 'status': getattr(e, 'status', None)}
        except Exception as e:
            logger.error(f"上传书库到 WebDAV 失败: {e}")
            return {'success': False, 'error': '上传失败'}

    def webdav_download(self, force: bool = False) -> Dict[str, Any]:
        """下载云端备份并合并到本机；本机自上次同步后有改动时返回 conflict"""
        try:
            client = self._webdav_client()
            remote_path = self._webdav_remote_path()
            remote = client.head(remote_path)
            if not remote.get('exists'):
                return {'success': False, 'error': '云端还没有书库备份，请先上传一次'}

            helper = self._library_backup()
            local_fingerprint, local_stats = helper.library_fingerprint()
            last_fingerprint = str(
                self._data_store.get_setting(_LAST_FP_SETTING, '') or '')
            if not force and last_fingerprint and local_fingerprint != last_fingerprint:
                return {
                    'success': False,
                    'conflict': True,
                    'reason': 'local_changed',
                    'message': '本机书库自上次同步后已有改动；继续下载会与云端数据合并。'
                               '本机书籍与批注不会被删除，但较新的阅读进度可能来自云端。',
                    'local': {'books': local_stats.get('books', 0)},
                    'remote': self._public_remote(remote_path, remote),
                }
            if not force and not last_fingerprint and local_stats.get('books', 0) > 0:
                return {
                    'success': False,
                    'conflict': True,
                    'reason': 'first_sync_merge',
                    'message': '本机已有书库且尚未与云端同步；继续下载会按合并方式导入。'
                               '不删除本机书籍，阅读进度取较新的一条。',
                    'local': {'books': local_stats.get('books', 0)},
                    'remote': self._public_remote(remote_path, remote),
                }

            data = client.download(remote_path)
            stats = helper.import_bytes(data, mode='merge')
            self._after_library_changed()
            new_fingerprint, _new_stats = helper.library_fingerprint()
            synced_at = _now_iso()
            version = str(remote.get('version') or '')
            if not version:
                version = str(client.head(remote_path).get('version') or '')
            self._data_store.update_settings({
                _LAST_ETAG_SETTING: version,
                _LAST_FP_SETTING: new_fingerprint,
                _LAST_SYNC_SETTING: synced_at,
            })
            self._save_immediate()
            logger.info(f"已从 WebDAV 合并书库: {remote_path} -> {stats}")
            return {
                'success': True,
                'message': self._restore_message(stats),
                'bytes': len(data),
                'remote': self._public_remote(remote_path, remote),
                'synced_at': synced_at,
                'stats': stats,
            }
        except (WebDAVError, BackupError) as e:
            return {'success': False, 'error': str(e), 'status': getattr(e, 'status', None)}
        except Exception as e:
            logger.error(f"从 WebDAV 下载书库失败: {e}")
            return {'success': False, 'error': '下载失败'}

    # ── 冲突信息 ──

    @staticmethod
    def _public_remote(remote_path: str, info: Dict[str, Any]) -> Dict[str, Any]:
        return {
            'path': remote_path,
            'exists': bool(info.get('exists')),
            'size': int(info.get('size') or 0),
            'last_modified': str(info.get('last_modified') or ''),
            'version': str(info.get('version') or ''),
        }

    def _remote_conflict(self, remote: Dict[str, Any], reason: str,
                         message: str) -> Dict[str, Any]:
        return {
            'success': False,
            'conflict': True,
            'reason': reason,
            'message': message,
            'remote': self._public_remote(self._webdav_remote_path(), remote),
        }
