"""pywebview 入口文件

使用 pywebview 启动 CardRead 阅读器。
"""
import atexit
import os
import sys
import tempfile
import threading
import time

# 桌面右键/快捷方式可能直接以脚本路径启动（不经过 -m），此时把工作区根目录
# 放入 sys.path，保证后续 `from src...` 导入与 `-m src.web.main` 一致。
if not getattr(sys, 'frozen', False) and __package__ in (None, ''):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

# 进程状态常量
PROCESS_QUERY_LIMITED_INFORMATION = 0x0400
STILL_ACTIVE = 259

from src.utils.logging_config import configure_logging  # noqa: E402


def _get_file_this():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(sys.argv[0]))


def _detect_nuitka():
    return '__compiled__' in globals()


def _setup_dll_paths():
    base = _get_file_this()
    dll_dirs = []
    for candidate in (
        os.path.join(base, 'pythonnet', 'runtime'),
        os.path.join(base, 'pythonnet'),
        base,
    ):
        if os.path.isfile(os.path.join(candidate, 'Python.Runtime.dll')):
            dll_dirs.append(candidate)
    for candidate in (
        os.path.join(base, 'clr_loader', 'ffi', 'dlls'),
        os.path.join(base, 'clr_loader', 'ffi', 'dlls', 'amd64'),
    ):
        if os.path.isdir(candidate):
            dll_dirs.append(candidate)
    for d in dll_dirs:
        os.environ['PATH'] = d + os.pathsep + os.environ.get('PATH', '')
        if hasattr(os, 'add_dll_directory'):
            os.add_dll_directory(d)


_is_nuitka = _detect_nuitka()
_setup_dll_paths()

import webview
from loguru import logger

from src.config import APP_DISPLAY_NAME, APP_VERSION
from src.core.quick_open import (
    QuickOpenServer,
    parse_cardnotes_paths,
    parse_open_paths,
    send_open_request,
)
from src.utils.file_utils import get_appdata_dir, get_books_dir, get_bundle_base_path, cleanup_drag_temp_files
from src.web.api import Api, AVAILABLE_LAYOUTS
from src.web.webview_tweaks import enable_native_context_menu


_BASE_PATH = get_bundle_base_path(__file__)
_LOCK_FILE = os.path.join(tempfile.gettempdir(), 'cardread2.lock')
_lock_file_descriptor = None  # 用于存储文件描述符，以便在进程退出时关闭


def _is_process_running(pid: int) -> bool:
    if sys.platform == 'win32':
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)  # type: ignore[attr-defined]
            if handle:
                exit_code = ctypes.c_ulong()
                kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))  # type: ignore[attr-defined]
                kernel32.CloseHandle(handle)  # type: ignore[attr-defined]
                return exit_code.value == STILL_ACTIVE
        except Exception:
            pass
        return False
    else:
        try:
            os.kill(pid, 0)
            return True
        except (OSError, ProcessLookupError):
            return False


def _check_single_instance() -> bool:
    """检查是否已有实例运行，使用文件锁确保原子性。
    
    Returns:
        True 如果是第一个实例，False 如果已有实例运行
    """
    try:
        # 使用文件锁确保原子性
        if sys.platform == 'win32':
            return _check_single_instance_windows()
        else:
            return _check_single_instance_unix()
    except Exception as e:
        # 如果文件锁失败，回退到简单的 PID 检查
        logger.warning(f"文件锁失败，回退到PID检查: {e}")
        return _check_pid_file()


def _check_single_instance_windows() -> bool:
    """Windows 平台单实例检测，使用 msvcrt.locking()"""
    import msvcrt
    
    global _lock_file_descriptor
    lock_file = _LOCK_FILE + '.lock'
    try:
        # 尝试创建或打开锁文件
        fd = os.open(lock_file, os.O_CREAT | os.O_RDWR)
        try:
            # 尝试获取排他锁
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            # 锁获取成功，检查 PID 文件
            result = _check_pid_file()
            if result:
                # 将当前 PID 写入锁文件（用于调试）
                os.write(fd, str(os.getpid()).encode())
                # 保持文件描述符打开，以便锁一直持有
                _lock_file_descriptor = fd
            else:
                # 如果检查失败，关闭文件描述符
                os.close(fd)
            return result
        except OSError:
            # 无法获取锁，已有实例运行
            os.close(fd)
            return False
    except OSError:
        return False


def _check_single_instance_unix() -> bool:
    """Unix 平台单实例检测，使用 fcntl.flock()"""
    import fcntl
    
    global _lock_file_descriptor
    lock_file = _LOCK_FILE + '.lock'
    try:
        fd = open(lock_file, 'w')
        try:
            # 尝试获取排他锁（非阻塞）
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # 锁获取成功，检查 PID 文件
            result = _check_pid_file()
            if result:
                # 将当前 PID 写入锁文件（用于调试）
                fd.write(str(os.getpid()))
                fd.flush()
                # 保持文件描述符打开，以便锁一直持有
                _lock_file_descriptor = fd
            else:
                # 如果检查失败，关闭文件描述符
                fd.close()
            return result
        except (IOError, OSError):
            # 无法获取锁，已有实例运行
            fd.close()
            return False
    except OSError:
        return False


def _check_pid_file() -> bool:
    """检查 PID 文件，判断是否有实例运行"""
    try:
        if os.path.exists(_LOCK_FILE):
            with open(_LOCK_FILE, 'r') as f:
                old_pid = f.read().strip()
            if old_pid.isdigit() and _is_process_running(int(old_pid)):
                return False
            os.remove(_LOCK_FILE)
        with open(_LOCK_FILE, 'w') as f:
            f.write(str(os.getpid()))
        return True
    except OSError:
        try:
            os.remove(_LOCK_FILE)
        except OSError:
            return False
        try:
            with open(_LOCK_FILE, 'w') as f:
                f.write(str(os.getpid()))
        except OSError:
            return False
        return True


def _release_lock():
    """释放单实例锁文件。

    删除前校验锁文件内记录的 PID 是否等于当前进程 PID，
    避免 reset_app 启动新进程后，旧进程退出时误删新进程的锁文件。
    同时释放文件锁。
    """
    # 释放文件锁
    _release_file_lock()
    
    # 释放 PID 文件
    try:
        if not os.path.exists(_LOCK_FILE):
            return
        with open(_LOCK_FILE, 'r') as f:
            lock_pid_str = f.read().strip()
        # 仅当锁文件内 PID == 当前 PID 时才删除
        if lock_pid_str.isdigit() and int(lock_pid_str) == os.getpid():
            os.remove(_LOCK_FILE)
    except OSError:
        pass


def _release_file_lock():
    """释放文件锁"""
    global _lock_file_descriptor
    try:
        # 关闭文件描述符（如果存在）
        if _lock_file_descriptor is not None:
            try:
                os.close(_lock_file_descriptor)
            except OSError:
                pass
            _lock_file_descriptor = None
        
        # 删除锁文件
        lock_file = _LOCK_FILE + '.lock'
        if os.path.exists(lock_file):
            os.remove(lock_file)
    except OSError:
        pass


def setup_logging():
    configure_logging(get_appdata_dir())


def get_html_path(layout: str = 'nautical'):
    if layout not in AVAILABLE_LAYOUTS:
        layout = 'nautical'
    # 布局入口页统一放在 static/ 根目录，命名与布局 id 一致（layout.html）
    path = os.path.join(_BASE_PATH, 'static', f'{layout}.html')
    if not os.path.isfile(path):
        path = os.path.join(_BASE_PATH, 'static', 'nautical.html')
    if not os.path.isfile(path):
        # index.html 不在 AVAILABLE_LAYOUTS 中，仅作资源缺失时的兜底，不是可选布局
        path = os.path.join(_BASE_PATH, 'static', 'index.html')
    return path


def _cleanup_temp_files():
    """清理拖放导入遗留的临时文件

    目录必须与导入时写入的目录一致（get_books_dir() → appdata/book），
    否则残留文件永远清不掉。
    """
    try:
        removed = cleanup_drag_temp_files(get_books_dir())
        if removed:
            logger.info(f"已清理拖放导入临时文件 {removed} 个")
    except Exception as e:
        logger.warning(f"清理临时文件时出错: {e}")


def _forward_quick_open(paths, show_main: bool = False,
                        timeout: float = 2.0, attempts: int = 4) -> bool:
    """把打开请求交给已运行实例；启动中的实例可能还没就绪，短暂重试"""
    if sys.platform != 'win32':
        return False
    for attempt in range(max(1, attempts)):
        outcome = {'ok': False}

        def _send():
            outcome['ok'] = send_open_request(paths, show_main=show_main)

        worker = threading.Thread(target=_send, name='quick-open-forward', daemon=True)
        worker.start()
        worker.join(timeout)
        if outcome.get('ok'):
            return True
        if attempt < attempts - 1:
            time.sleep(0.4)
    return False


def _notify_forward_failed() -> None:
    """已有实例但请求无法送达时给出可见提示，避免用户以为文件没打开"""
    if sys.platform != 'win32':
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            None,
            '紫苏阅读器已在运行，但打开请求没有送达。\n'
            '请稍后重试；如果仍然无效，请从托盘菜单退出后重新打开。',
            APP_DISPLAY_NAME, 0x30)
    except Exception:
        pass


def should_start_hidden(quick_open_paths, card_paths, tray_active: bool) -> bool:
    """仅在“只打开卡片且托盘可用”时隐藏主窗，退出仍走托盘菜单。

    托盘不可用时隐藏主窗会让用户失去恢复入口，此时宁可显示主窗。
    """
    return bool(card_paths) and not quick_open_paths and bool(tray_active)


def _run_app(quick_open_paths, card_paths, owns_lock: bool) -> None:
    setup_logging()

    # 清理残留的临时文件
    _cleanup_temp_files()
    _is_pyinstaller = getattr(sys, 'frozen', False)
    _mode = 'Nuitka' if _is_nuitka else ('PyInstaller' if _is_pyinstaller else '源码')
    logger.info(f"启动 | v{APP_VERSION} | {_mode}")

    api = Api()

    layout = api.get_home_layout()
    html_path = get_html_path(layout)
    logger.info(f"布局: {layout}")

    if not os.path.isfile(html_path):
        logger.error(f"HTML文件不存在: {html_path}")

    # 上次调整过的窗口尺寸沿用，避免每次启动都回到 1200×800
    win_size = api.get_saved_main_window_size()
    geom = api.get_saved_main_window_geometry()
    start_hidden = should_start_hidden(
        quick_open_paths, card_paths, getattr(api, '_tray', None) is not None)
    create_kwargs = dict(
        title=f'{APP_DISPLAY_NAME} v{APP_VERSION}',
        url=html_path,
        js_api=api,
        width=win_size['width'],
        height=win_size['height'],
        min_size=(900, 650),
        resizable=True,
        text_select=True,
        frameless=True,
        easy_drag=False,
        background_color='#0c0c14',
        hidden=start_hidden,
    )
    if geom.get('x') is not None and geom.get('y') is not None:
        create_kwargs['x'] = geom['x']
        create_kwargs['y'] = geom['y']
    window = webview.create_window(**create_kwargs)

    api._window = window
    enable_native_context_menu(window)
    # 屏幕变化/上次坐标越界时，窗口就绪后夹回当前显示器可视区域
    from src.web.native_window import clamp_when_ready
    clamp_when_ready(window)

    api.start_update_watchdog()

    # 常驻管道：后启动的进程把文件路径/显示主窗请求转发到这里
    pipe_server = QuickOpenServer(
        api.handle_quick_open_paths,
        card_callback=api.open_cardnotes_paths,
        show_callback=api.show_bookshelf,
    )
    pipe_server.start()

    def _open_initial_files():
        try:
            if quick_open_paths:
                result = api.handle_quick_open_paths(quick_open_paths)
                logger.info(f"启动文件已处理: {result}")
            cards_opened = False
            if card_paths:
                result = api.open_cardnotes_paths(card_paths)
                cards_opened = bool(result.get('success'))
                logger.info(f"启动卡片文件已处理: {result}")
            # 卡片全部打不开时不能让主窗一直藏着，否则用户看不到任何反馈
            if start_hidden and not cards_opened and not api.has_cardnote_windows():
                api.show_bookshelf()
        except Exception as e:
            logger.error(f"启动文件打开失败: {e}")
            if start_hidden:
                api.show_bookshelf()

    try:
        if quick_open_paths or card_paths:
            webview.start(_open_initial_files, debug=False)
        else:
            webview.start(debug=False)
    except Exception as e:
        logger.error(f"webview启动失败: {e}")
        raise
    finally:
        pipe_server.stop()
        api.close_all_cardnote_windows()
        api.close_all_note_windows()
        # 朗读音频不常驻，退出时一并清掉
        try:
            api.tts_release_all()
        except Exception as e:
            logger.debug(f"清理朗读音频失败: {e}")
        for name in list(api._data_store.get_active_sessions().keys()):
            api._data_store.stop_reading_session(name)
        api._save_immediate()
        # 关闭搜索索引连接，防止资源泄漏
        if hasattr(api, '_search_index') and api._search_index:
            api._search_index.close()
        if owns_lock:
            _release_lock()


def main():
    raw_paths = sys.argv[1:]
    quick_open_paths = parse_open_paths(raw_paths)
    card_paths = parse_cardnotes_paths(raw_paths)
    launch_paths = quick_open_paths + card_paths

    owns_lock = _check_single_instance()
    if not owns_lock:
        if launch_paths:
            if _forward_quick_open(launch_paths):
                logger.info("已把打开请求转交给现有实例")
                return
            logger.error("已有实例运行但转发打开请求失败，已放弃启动第二个实例")
            _notify_forward_failed()
            return
        # 无文件启动：让现有实例把主窗口显示出来（托盘/卡片模式下尤其需要）
        if _forward_quick_open([], show_main=True):
            logger.info("已请求现有实例显示主窗口")
            return
        logger.warning("检测到已有实例运行，退出")
        return

    # 注册清理函数，确保进程退出时释放文件锁
    atexit.register(_release_file_lock)
    _run_app(quick_open_paths, card_paths, owns_lock)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        import traceback
        _crash_log = os.path.join(os.environ.get('APPDATA', os.path.expanduser('~')), 'Cardread Pro', 'crash.log')
        try:
            os.makedirs(os.path.dirname(_crash_log), exist_ok=True)
            with open(_crash_log, 'w', encoding='utf-8') as f:
                traceback.print_exc(file=f)
        except OSError:
            pass
        raise


