"""便签卡片（.cardnotes）窗口、保存与导入 Mixin

- 导出：便签库 -> 单文件 JSON 快照
- 打开：只创建悬浮卡片窗，编辑的是文件本身
- 导入：显式动作，冲突时由前端让用户选择
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from contextlib import suppress
from datetime import datetime
from typing import Any, Dict, List, Optional

from loguru import logger

from src.config import APP_DISPLAY_NAME, APP_VERSION
from src.core import card_notes as cn
from src.utils.file_utils import get_bundle_base_path
from src.web.webview_tweaks import enable_native_context_menu

_SLOT_SETTING = 'cardnotes_window_slot'


def _desktop_dir() -> str:
    home = os.path.expanduser('~')
    desktop = os.path.join(home, 'Desktop')
    return desktop if os.path.isdir(desktop) else home


def _safe_filename(title: str) -> str:
    clean = ''.join(c for c in (title or '便签') if c not in r'\\/:*?"<>|')[:40]
    return (clean.strip() or '便签') + cn.CARDNOTES_EXTENSION


def _later_destroy(win) -> None:
    win._programmatic_close = True
    timer = threading.Timer(0.15, lambda w=win: _safe_destroy(w))
    # 关闭后进程可能马上退出，守护线程避免拖住解释器
    timer.daemon = True
    timer.start()


def _safe_destroy(win) -> None:
    with suppress(Exception):
        win.destroy()


class CardNotesMixin:
    """卡片窗与 .cardnotes 文件操作"""

    def _init_card_notes(self) -> None:
        self._cardnote_windows: Dict[str, Any] = {}
        self._cardnote_on_top: Dict[str, bool] = {}
        # 防止同一文件的两次并发请求各建一个窗口
        self._cardnote_opening: set = set()

    # ── 打开 ──

    def open_cardnotes_paths(self, paths: List[str]) -> Dict[str, Any]:
        """打开一批 .cardnotes；同一文件只聚焦已有窗口"""
        results = [self.open_cardnotes_window(path) for path in paths or []]
        return {'success': any(r.get('success') for r in results),
                'results': results}

    def open_cardnotes_window(self, path: str) -> Dict[str, Any]:
        import webview

        if not path or not os.path.isfile(path):
            return {'success': False, 'error': '文件不存在'}
        key = cn.path_key(path)

        with self._windows_lock:
            existing = self._cardnote_windows.get(key)
        if existing is not None:
            try:
                if existing in webview.windows:
                    self._focus_cardnote_window(existing)
                    return {'success': True, 'focused': True, 'path': path}
            except Exception:
                pass
            with self._windows_lock:
                self._cardnote_windows.pop(key, None)
                self._cardnote_on_top.pop(key, None)

        with self._windows_lock:
            if key in self._cardnote_opening:
                return {'success': True, 'opening': True, 'path': path}
            self._cardnote_opening.add(key)
        try:
            return self._create_cardnote_window(path, key)
        finally:
            with self._windows_lock:
                self._cardnote_opening.discard(key)

    def _create_cardnote_window(self, path: str, key: str) -> Dict[str, Any]:
        import webview

        parsed = cn.read_file(path)
        if not parsed.get('ok') and not parsed.get('text') and parsed.get('reason') == 'io_error':
            return {'success': False, 'error': parsed.get('error') or '读取失败'}
        payload = self._cardnote_payload(path, parsed)
        geom = self._cardnote_geometry(payload)

        base = get_bundle_base_path(__file__)
        html_path = os.path.join(base, 'static', 'card_note.html')
        if not os.path.isfile(html_path):
            logger.error(f"卡片窗 HTML 不存在: {html_path}")
            return {'success': False, 'error': '卡片窗资源缺失'}
        url = 'file:///' + os.path.abspath(html_path).replace('\\', '/')

        win = webview.create_window(
            title='🗂️ ' + (payload['note'].get('title') or '便签'),
            url=url,
            js_api=self,
            width=geom['width'],
            height=geom['height'],
            x=geom.get('x'),
            y=geom.get('y'),
            min_size=(240, 220),
            resizable=True,
            text_select=True,
            frameless=True,
            easy_drag=False,
            background_color=payload['style'].get('bg', '#0c0c14'),
            on_top=bool(payload['window'].get('always_on_top')),
            hidden=bool(getattr(self, '_boss_hidden', False)),
        )
        if win is None:
            return {'success': False, 'error': '卡片窗口创建失败'}
        win._cardnotes_path = key
        enable_native_context_menu(win)

        def on_loaded():
            with suppress(Exception):
                win.evaluate_js(
                    'if(typeof initCardNote==="function")'
                    f'initCardNote({json.dumps(payload, ensure_ascii=False)});'
                )
            win._cardnote_ready = True

        def on_closing():
            # 自定义关闭按钮会先保存再走 close_cardnote_window；
            # Alt+F4 / 系统关闭则先取消关闭，让前端 flush 后再来关一次。
            # 本回调在 UI 线程同步执行，evaluate_js 必须放到独立线程，避免卡死。
            if getattr(win, '_programmatic_close', False):
                return True
            if getattr(self, '_quitting', False):
                return True
            if not getattr(win, '_cardnote_ready', False):
                return True
            now = time.time()
            if now - getattr(win, '_cardnote_close_ts', 0.0) < 1.2:
                return False
            win._cardnote_close_ts = now

            def _ask():
                with suppress(Exception):
                    win.evaluate_js(
                        'if(typeof requestCardNoteClose==="function")'
                        'requestCardNoteClose();'
                    )

            threading.Thread(target=_ask, name='cardnote-flush-close',
                             daemon=True).start()
            return False

        def on_closed():
            with self._windows_lock:
                for k, w in list(self._cardnote_windows.items()):
                    if w is win:
                        self._cardnote_windows.pop(k, None)
                        self._cardnote_on_top.pop(k, None)

        win.events.loaded += on_loaded
        win.events.closing += on_closing
        win.events.closed += on_closed
        if geom.get('x') is not None:
            from src.web.native_window import clamp_when_ready
            clamp_when_ready(win)

        with self._windows_lock:
            self._cardnote_windows[key] = win
            self._cardnote_on_top[key] = bool(payload['window'].get('always_on_top'))
        logger.info(f"已打开便签卡片: {path}")
        return {'success': True, 'focused': False, 'path': path}

    def _focus_cardnote_window(self, win) -> None:
        if getattr(self, '_boss_hidden', False):
            return
        with suppress(Exception):
            win.restore()
        with suppress(Exception):
            win.show()
        with suppress(Exception):
            win.evaluate_js('window.focus()')

    def has_cardnote_windows(self) -> bool:
        with self._windows_lock:
            return bool(self._cardnote_windows)

    def _cardnote_payload(self, path: str, parsed: Dict[str, Any]) -> Dict[str, Any]:
        style = parsed.get('style') or {}
        if not isinstance(style, dict) or not style:
            style = self._cardnote_default_style()
        else:
            merged = self._cardnote_default_style()
            merged.update(style)
            style = merged
        note = parsed.get('note') or cn.normalize_note({})
        if parsed.get('mode') != 'editable':
            note = dict(note)
            note['content'] = parsed.get('text') or note.get('content') or ''
        return {
            'path': os.path.abspath(path),
            'mode': parsed.get('mode') or 'readonly',
            'reason': parsed.get('reason') or '',
            'message': parsed.get('error') or '',
            'note': note,
            'style': style,
            'window': parsed.get('window') or cn.default_window(),
            'source': parsed.get('source') or {},
        }

    def _cardnote_default_style(self) -> Dict[str, Any]:
        style = cn.default_style()
        try:
            theme = self._theme_manager.get_current_theme()
            style.update({
                'bg': theme.get('bg', style['bg']),
                'fg': theme.get('fg', style['fg']),
                'accent': theme.get('accent', style['accent']),
                'tip': theme.get('tip', style['tip']),
                'font_family': self._data_store.get_setting(
                    'font_family', style['font_family']) or style['font_family'],
            })
        except Exception:
            pass
        return style

    def _cardnote_geometry(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        slot = self._data_store.get_setting(_SLOT_SETTING, {}) or {}
        if not isinstance(slot, dict):
            slot = {}
        window = payload.get('window') or {}
        width = slot.get('width') or window.get('width') or 360
        height = slot.get('height') or window.get('height') or 480
        try:
            width = max(240, min(1600, int(width)))
            height = max(220, min(1600, int(height)))
        except (TypeError, ValueError):
            width, height = 360, 480
        x = slot.get('x')
        y = slot.get('y')
        return {
            'width': width,
            'height': height,
            'x': int(x) if x is not None else None,
            'y': int(y) if y is not None else None,
        }

    # ── 保存 ──

    def save_cardnote(self, path: str, note: Dict[str, Any],
                      style: Optional[Dict[str, Any]] = None,
                      window: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """防抖写回：内容不变不写盘；只读文件拒绝覆盖"""
        parsed = cn.read_file(path)
        if parsed.get('reason') == 'io_error':
            return {'success': False, 'error': parsed.get('error') or '文件不存在'}
        if parsed.get('mode') != 'editable':
            return {'success': False, 'readonly': True,
                    'error': parsed.get('error') or '只读文件，不能覆盖原文件'}

        incoming = cn.normalize_note(note)
        current_style = parsed.get('style') or cn.default_style()
        current_window = parsed.get('window') or cn.default_window()
        style = style if isinstance(style, dict) else current_style
        window = window if isinstance(window, dict) else current_window

        if (cn.note_matches(parsed.get('note'), incoming)
                and cn.normalize_style(style) == cn.normalize_style(current_style)
                and cn.normalize_window(window) == cn.normalize_window(current_window)):
            return {'success': True, 'changed': False, 'path': path,
                    'note': parsed.get('note')}

        result = cn.save_file(path, incoming, style, window, original=parsed)
        if not result.get('success'):
            logger.warning(f"保存便签卡片失败 [{path}]: {result.get('error')}")
            return {'success': False, 'error': result.get('error') or '写入失败'}
        key = cn.path_key(path)
        self._cardnote_on_top[key] = bool(cn.normalize_window(window).get('always_on_top'))
        self._remember_cardnote_slot(path)
        return {'success': True, 'changed': result.get('changed', True),
                'path': path, 'note': result.get('note')}

    def save_cardnote_as(self, path: str, note: Dict[str, Any],
                         style: Optional[Dict[str, Any]] = None,
                         window: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """选择新位置另存为；只读/损坏文件也会写出一份全新有效文档"""
        import webview

        note_data = cn.normalize_note(note)
        filename = _safe_filename(note_data.get('title'))
        owner = self._cardnote_owner(path)
        if owner is None:
            return {'success': False, 'error': '没有可用的文件对话框'}
        try:
            result = owner.create_file_dialog(
                webview.FileDialog.SAVE,
                directory=_desktop_dir(),
                save_filename=filename,
                file_types=('便签卡片 (*.cardnotes)', '所有文件 (*.*)'),
            )
        except Exception as e:
            return {'success': False, 'error': f'打开保存对话框失败: {e}'}
        if not result:
            return {'success': True, 'cancelled': True}
        target = result if isinstance(result, str) else result[0]
        if not cn.is_cardnotes_path(target):
            target += cn.CARDNOTES_EXTENSION

        parsed = cn.read_file(path)
        if parsed.get('mode') != 'editable' and cn.path_key(target) == cn.path_key(path):
            return {'success': False, 'error': '不能覆盖只读原文件，请选择其它文件名'}
        if parsed.get('mode') == 'editable':
            write = cn.save_file(target, note_data, style, window, original=parsed)
        else:
            doc = cn.build_document(
                note_data, style, window,
                {'app': APP_DISPLAY_NAME, 'version': APP_VERSION,
                 'note_id': note_data.get('id') or '',
                 'exported_at': datetime.now().isoformat(timespec='seconds')})
            write = cn.write_if_changed(target, cn.serialize_document(doc))
            write['note'] = note_data
        if not write.get('success'):
            return {'success': False, 'error': write.get('error') or '写入失败'}
        return {'success': True, 'path': os.path.abspath(target),
                'changed': write.get('changed', True)}

    def rebind_cardnote_window(self, old_path: str, new_path: str) -> bool:
        old_key = cn.path_key(old_path)
        new_key = cn.path_key(new_path)
        with self._windows_lock:
            win = self._cardnote_windows.pop(old_key, None)
            if win is None:
                return False
            win._cardnotes_path = new_key
            self._cardnote_windows[new_key] = win
            if old_key in self._cardnote_on_top:
                self._cardnote_on_top[new_key] = self._cardnote_on_top.pop(old_key)
        return True

    def set_cardnote_window_title(self, path: str, title: str) -> bool:
        win = self._cardnote_window(path)
        if win is None:
            return False
        with suppress(Exception):
            win.set_title('🗂️ ' + (title or '便签'))
            return True
        return False

    def _notify_notes_changed(self) -> None:
        """主窗口存在时让便签页重新拉取，避免导入后列表还是旧的"""
        win = getattr(self, '_window', None)
        if win is None:
            return
        with suppress(Exception):
            win.evaluate_js(
                'if(typeof _notesDirty!=="undefined"){_notesDirty=true;}'
                'if(typeof loadNotes==="function"&&document.getElementById("pageNotes")'
                '&&document.getElementById("pageNotes").classList.contains("active")){loadNotes();}'
            )

    def get_cardnote(self, path: str) -> Dict[str, Any]:
        parsed = cn.read_file(path)
        if parsed.get('reason') == 'io_error':
            return {'success': False, 'error': parsed.get('error') or '读取失败'}
        return {'success': True, 'payload': self._cardnote_payload(path, parsed)}

    # ── 窗口行为 ──

    def _cardnote_window(self, path: str):
        with self._windows_lock:
            return self._cardnote_windows.get(cn.path_key(path))

    def _cardnote_owner(self, path: str):
        win = self._cardnote_window(path)
        if win is not None:
            return win
        return getattr(self, '_window', None)

    def start_cardnote_drag(self, path: str) -> bool:
        from src.web.native_window import start_drag, support
        win = self._cardnote_window(path)
        if win is None or not support(win).get('drag'):
            return False
        ok = start_drag(win)
        if ok:
            self._remember_cardnote_slot(path)
        return ok

    def finish_cardnote_drag(self, path: str) -> bool:
        self._remember_cardnote_slot(path)
        return True

    def move_cardnote_window(self, path: str, dx: int, dy: int) -> bool:
        win = self._cardnote_window(path)
        if win is None:
            return False
        with suppress(Exception):
            win.move(win.x + dx, win.y + dy)
            return True
        return False

    def get_cardnote_window_size(self, path: str) -> Dict[str, int]:
        win = self._cardnote_window(path)
        if win is not None:
            with suppress(Exception):
                return {'width': int(win.width), 'height': int(win.height)}
        return {'width': 360, 'height': 480}

    def resize_cardnote_window(self, path: str, width: int, height: int) -> bool:
        win = self._cardnote_window(path)
        if win is None:
            return False
        try:
            win.resize(max(240, int(width)), max(220, int(height)))
            self._remember_cardnote_slot(path)
            return True
        except Exception:
            return False

    def _remember_cardnote_slot(self, path: str) -> bool:
        win = self._cardnote_window(path)
        if win is None:
            return False
        try:
            slot = {'x': int(win.x), 'y': int(win.y),
                    'width': int(win.width), 'height': int(win.height)}
        except Exception:
            return False
        self._data_store.set_setting(_SLOT_SETTING, slot)
        self._save_deferred(delay=0.5)
        return True

    def toggle_cardnote_on_top(self, path: str) -> bool:
        key = cn.path_key(path)
        win = self._cardnote_window(path)
        if win is None:
            return False
        try:
            new_state = not bool(self._cardnote_on_top.get(key, False))
            self._set_window_on_top(win, new_state)
            self._cardnote_on_top[key] = new_state
            return new_state
        except Exception as e:
            logger.debug(f"切换卡片置顶失败: {e}")
            return False

    def close_cardnote_window(self, path: str) -> bool:
        key = cn.path_key(path)
        with self._windows_lock:
            win = self._cardnote_windows.pop(key, None)
            self._cardnote_on_top.pop(key, None)
        if win is None:
            return False
        self._remember_cardnote_slot_before_remove(win)
        _later_destroy(win)
        return True

    def _remember_cardnote_slot_before_remove(self, win) -> None:
        try:
            self._data_store.set_setting(_SLOT_SETTING, {
                'x': int(win.x), 'y': int(win.y),
                'width': int(win.width), 'height': int(win.height)})
            self._save_deferred(delay=0.5)
        except Exception:
            pass

    def close_all_cardnote_windows(self) -> None:
        with self._windows_lock:
            wins = list(self._cardnote_windows.values())
            self._cardnote_windows.clear()
            self._cardnote_on_top.clear()
        for win in wins:
            self._remember_cardnote_slot_before_remove(win)
            _later_destroy(win)

    # ── 导出 / 导入便签库 ──

    def export_note_cardnotes(self, note_id: str) -> Dict[str, Any]:
        import webview

        note = self.get_note(note_id)
        if not note:
            return {'success': False, 'error': '便签不存在'}
        owner = getattr(self, '_window', None)
        if owner is None:
            return {'success': False, 'error': '主窗口不可用'}
        style = self._cardnote_default_style()
        window = self._cardnote_geometry({'window': cn.default_window()})
        source = {'app': APP_DISPLAY_NAME, 'version': APP_VERSION,
                  'note_id': note_id,
                  'exported_at': datetime.now().isoformat(timespec='seconds')}
        doc = cn.build_document(note, style,
                                {'width': window['width'],
                                 'height': window['height'],
                                 'always_on_top': False}, source)
        try:
            result = owner.create_file_dialog(
                webview.FileDialog.SAVE,
                directory=_desktop_dir(),
                save_filename=_safe_filename(note.get('title') or '便签'),
                file_types=('便签卡片 (*.cardnotes)', '所有文件 (*.*)'),
            )
        except Exception as e:
            return {'success': False, 'error': f'打开保存对话框失败: {e}'}
        if not result:
            return {'success': True, 'cancelled': True}
        target = result if isinstance(result, str) else result[0]
        if not cn.is_cardnotes_path(target):
            target += cn.CARDNOTES_EXTENSION
        write = cn.write_if_changed(target, cn.serialize_document(doc))
        if not write.get('success'):
            return {'success': False, 'error': write.get('error') or '写入失败'}
        logger.info(f"便签已导出为卡片: {target}")
        return {'success': True, 'path': os.path.abspath(target)}

    def import_cardnote_to_library(self, path: str,
                                   mode: str = 'ask') -> Dict[str, Any]:
        """把卡片内容显式导入便签库；冲突时返回 conflict 交给前端选择"""
        parsed = cn.read_file(path)
        if parsed.get('reason') == 'io_error':
            return {'success': False, 'error': parsed.get('error') or '读取失败'}
        incoming = dict(parsed.get('note') or cn.normalize_note({}))
        note_id = incoming.get('id') or ''
        existing = self._data_store.get_note(note_id) if note_id else None
        now = datetime.now().isoformat(timespec='seconds')

        if existing and mode == 'ask':
            return {'success': False, 'conflict': True,
                    'existing': existing, 'incoming': incoming}

        if existing and mode == 'overwrite':
            ok = self._data_store.update_note(note_id, {
                'title': incoming.get('title') or cn.derive_title(incoming.get('content', '')),
                'content': incoming.get('content', ''),
                'color': incoming.get('color', ''),
                'group': incoming.get('group', ''),
                'updated_at': now,
            })
            if not ok:
                return {'success': False, 'error': '更新便签失败'}
            self._invalidate_notes_cache()
            self._notify_notes_changed()
            return {'success': True, 'action': 'updated',
                    'note': self._data_store.get_note(note_id)}

        action = 'created'
        if existing or not note_id:
            note_id = uuid.uuid4().hex[:8]
            if existing:
                action = 'copied'
        new_note = {
            'id': note_id,
            'title': incoming.get('title') or cn.derive_title(incoming.get('content', '')),
            'content': incoming.get('content', ''),
            'color': incoming.get('color', ''),
            'group': incoming.get('group', ''),
            'created_at': incoming.get('created_at') or now,
            'updated_at': now,
        }
        if not self._data_store.add_note(new_note):
            return {'success': False, 'error': '写入便签库失败'}
        self._invalidate_notes_cache()
        self._notify_notes_changed()
        return {'success': True, 'action': action, 'note': new_note}
