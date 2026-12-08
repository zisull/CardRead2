"""文件操作工具模块

提供路径处理、目录管理等通用文件操作功能。
"""
import hashlib
import os
import sys
import tempfile
from pathlib import Path


def page_cache_key(file_path: str) -> str:
    """分页格式（PDF/CBZ）页图缓存目录的键

    路径、大小或修改时间任一变化都视为不同文件，旧页图缓存随之失效。
    """
    try:
        stat = os.stat(file_path)
        seed = f"{os.path.abspath(file_path)}|{stat.st_size}|{stat.st_mtime_ns}"
    except OSError:
        seed = os.path.abspath(file_path)
    return hashlib.md5(seed.encode('utf-8')).hexdigest()[:12]


def get_tts_temp_dir() -> str:
    """朗读音频的会话临时目录

    朗读不影响「听一遍」之外的用途，音频不常驻：启动时清空、播完即删。
    放系统临时目录而不是 AppData，卸载/崩溃后由系统兜底回收。
    """
    return os.path.join(tempfile.gettempdir(), 'cardread_tts')


def get_bundle_base_path(caller_file: str) -> str:
    """获取打包资源的基础路径。

    - PyInstaller onefile: sys._MEIPASS（临时解压目录）
    - Nuitka / 源码运行: 入口模块（__main__）所在目录

    Args:
        caller_file: 调用方模块的 __file__ 值（仅作为最终回退）

    Returns:
        资源基础目录的绝对路径
    """
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        return sys._MEIPASS
    main_module = sys.modules.get('__main__')
    if main_module and getattr(main_module, '__file__', None):
        return str(Path(main_module.__file__).resolve().parent)
    return str(Path(caller_file).resolve().parent)


def get_appdata_dir() -> str:
    """获取AppData目录下的Cardread Pro目录

    Returns:
        Cardread Pro目录路径
    """
    appdata = os.environ.get('APPDATA', str(Path.home()))
    return str(Path(appdata) / 'Cardread Pro')


def get_books_dir() -> str:
    """获取书籍存放目录（与 Api 初始化时使用的目录保持一致）

    注意目录名是单数 ``book``；历史上 main.py 的临时文件清理写成 ``books``，
    指向一个并不存在的目录，导致清理逻辑从未真正生效。
    """
    return os.path.join(get_appdata_dir(), 'book')


# 拖放导入时写入书籍目录的临时文件前缀，导入完成后由导入逻辑删除；
# 进程异常退出会留下残留，启动时统一回收
DRAG_TEMP_PREFIX = '_drag_tmp_'


def cleanup_drag_temp_files(books_dir: str) -> int:
    """清理拖放导入遗留的临时文件

    Args:
        books_dir: 书籍目录

    Returns:
        实际删除的文件数量；目录不存在或读取失败时返回 0
    """
    if not os.path.isdir(books_dir):
        return 0
    removed = 0
    try:
        entries = os.listdir(books_dir)
    except OSError:
        return 0
    for filename in entries:
        if not filename.startswith(DRAG_TEMP_PREFIX):
            continue
        filepath = os.path.join(books_dir, filename)
        try:
            if os.path.isfile(filepath):
                os.remove(filepath)
                removed += 1
        except OSError:
            continue
    return removed


def get_resource_dirs(base_dir: str) -> dict:
    """获取资源目录结构

    Args:
        base_dir: 基础目录路径

    Returns:
        包含各资源目录路径的字典
    """
    style_dir = str(Path(base_dir) / "style")

    dirs = {
        'base': base_dir,
        'style': style_dir,
        'fonts': str(Path(style_dir) / "fonts"),
        'books': str(Path(style_dir) / "books"),
        'imgs': str(Path(style_dir) / "imgs"),
        'theme': str(Path(style_dir) / "theme"),
    }

    return dirs


def ensure_dirs_exist(dirs: dict) -> None:
    """确保目录存在，不存在则创建

    Args:
        dirs: 目录路径字典
    """
    for dir_path in dirs.values():
        os.makedirs(dir_path, exist_ok=True)
