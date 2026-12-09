"""Windows 当前用户级的 .md 右键打开注册

所有写入都在 HKCU\\Software\\Classes 下，无需管理员权限：
- SystemFileAssociations\\.md\\shell 增加「用紫苏阅读器打开」
- .md\\OpenWithProgids 增加稳定 ProgID，但不改 .md 默认程序
- Applications\\CardRead2.exe 提供 FriendlyAppName / DefaultIcon / command / SupportedTypes

源码运行时 command 指向当前工作区的 src/web/main.py，由 venv 的 pythonw.exe 启动；
打包运行（frozen）时直接指向 exe。
"""
import os
import sys
from contextlib import suppress
from pathlib import Path
from typing import Any, Dict, Optional

from loguru import logger

PROG_ID = 'CardRead2.Markdown'
MENU_TEXT = '用紫苏阅读器打开'
FRIENDLY_NAME = '紫苏阅读器'
TYPE_NAME = 'Markdown 文档'

_MD_KEY = r'Software\Classes\.md'
_MD_OPEN_WITH_KEY = _MD_KEY + r'\OpenWithProgids'
_SYSTEM_MD_KEY = r'Software\Classes\SystemFileAssociations\.md'
_MENU_KEY = _SYSTEM_MD_KEY + r'\shell\CardRead2'
_PROG_ID_KEY = 'Software\\Classes\\' + PROG_ID
_APP_KEY = r'Software\Classes\Applications\CardRead2.exe'

_SHCNE_ASSOCCHANGED = 0x08000000
_SHCNF_IDLIST = 0x0000


def _workspace_root() -> Path:
    # src/utils/file_association.py -> 工作区根目录
    return Path(__file__).resolve().parents[2]


def _pythonw_executable() -> str:
    exe = sys.executable
    if os.name == 'nt' and not exe.lower().endswith('pythonw.exe'):
        candidate = os.path.join(os.path.dirname(exe), 'pythonw.exe')
        if os.path.isfile(candidate):
            return candidate
    return exe


def build_launch_command(frozen: Optional[bool] = None,
                         executable: Optional[str] = None,
                         main_script: Optional[str] = None) -> str:
    """生成 shell\\open\\command 使用的启动命令

    参数仅用于测试；正常运行时按当前进程是源码还是打包自动选择。
    """
    if frozen is None:
        frozen = bool(getattr(sys, 'frozen', False))
    exe = executable or _pythonw_executable()
    if frozen:
        return f'"{exe}" "%1"'
    script = main_script or str(_workspace_root() / 'src' / 'web' / 'main.py')
    return f'"{exe}" "{script}" "%1"'


def _default_icon() -> str:
    if getattr(sys, 'frozen', False):
        return f'"{sys.executable}",0'
    icon = _workspace_root() / 'src' / 'icon.ico'
    if icon.is_file():
        return f'"{icon}"'
    return f'"{_pythonw_executable()}",0'


def _winreg():
    import winreg
    return winreg


def _set_default(root, path: str, value: str) -> None:
    winreg = _winreg()
    with winreg.CreateKeyEx(root, path, 0, winreg.KEY_WRITE) as key:
        winreg.SetValueEx(key, '', 0, winreg.REG_SZ, value)


def _read_default(root, path: str) -> str:
    winreg = _winreg()
    with winreg.OpenKey(root, path) as key:
        return str(winreg.QueryValueEx(key, '')[0])


def _has_value(root, path: str, name: str) -> bool:
    winreg = _winreg()
    try:
        with winreg.OpenKey(root, path) as key:
            winreg.QueryValueEx(key, name)
        return True
    except OSError:
        return False


def _delete_tree(root, path: str) -> None:
    winreg = _winreg()
    try:
        with winreg.OpenKey(root, path) as key:
            while True:
                try:
                    sub = winreg.EnumKey(key, 0)
                except OSError:
                    break
                _delete_tree(root, path + '\\' + sub)
    except FileNotFoundError:
        return
    except OSError:
        return
    with suppress(OSError):
        winreg.DeleteKey(root, path)


def _delete_value(root, path: str, name: str) -> None:
    winreg = _winreg()
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, name)
    except FileNotFoundError:
        pass
    except OSError:
        pass


def _notify_shell() -> None:
    if sys.platform != 'win32':
        return
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(
            _SHCNE_ASSOCCHANGED, _SHCNF_IDLIST, None, None)
    except Exception as e:
        logger.warning(f"通知资源管理器刷新文件关联失败: {e}")


def register_file_association() -> Dict[str, Any]:
    """注册或修复 .md 右键菜单（幂等，可重复调用）"""
    if sys.platform != 'win32':
        return {'success': False, 'registered': False, 'error': '仅支持 Windows'}
    try:
        winreg = _winreg()
        root = winreg.HKEY_CURRENT_USER
        command = build_launch_command()
        icon = _default_icon()

        with winreg.CreateKeyEx(root, _APP_KEY, 0, winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, 'FriendlyAppName', 0, winreg.REG_SZ, FRIENDLY_NAME)
            winreg.SetValueEx(key, 'DefaultIcon', 0, winreg.REG_SZ, icon)
        _set_default(root, _APP_KEY + r'\shell\open\command', command)
        with winreg.CreateKeyEx(root, _APP_KEY + r'\SupportedTypes',
                                0, winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, '.md', 0, winreg.REG_SZ, '')

        _set_default(root, _PROG_ID_KEY, TYPE_NAME)
        _set_default(root, _PROG_ID_KEY + r'\DefaultIcon', icon)
        _set_default(root, _PROG_ID_KEY + r'\shell\open\command', command)

        with winreg.CreateKeyEx(root, _MD_OPEN_WITH_KEY, 0, winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, PROG_ID, 0, winreg.REG_NONE, b'')

        _set_default(root, _MENU_KEY, MENU_TEXT)
        with winreg.CreateKeyEx(root, _MENU_KEY, 0, winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, 'Icon', 0, winreg.REG_SZ, icon)
        _set_default(root, _MENU_KEY + r'\command', command)

        _notify_shell()
        logger.info(f"已注册 .md 右键打开: {command}")
        return {'success': True, 'registered': True, 'command': command,
                'menu_text': MENU_TEXT}
    except Exception as e:
        logger.error(f"注册 .md 右键打开失败: {e}")
        return {'success': False, 'registered': False, 'error': str(e)}


def remove_file_association() -> Dict[str, Any]:
    """移除本应用写入的 .md 右键与 OpenWith 项，不影响其它程序"""
    if sys.platform != 'win32':
        return {'success': False, 'registered': False, 'error': '仅支持 Windows'}
    try:
        winreg = _winreg()
        root = winreg.HKEY_CURRENT_USER
        _delete_tree(root, _MENU_KEY)
        _delete_tree(root, _PROG_ID_KEY)
        _delete_tree(root, _APP_KEY)
        _delete_value(root, _MD_OPEN_WITH_KEY, PROG_ID)
        _notify_shell()
        logger.info("已移除 .md 右键打开注册")
        return {'success': True, 'registered': False}
    except Exception as e:
        logger.error(f"移除 .md 右键打开失败: {e}")
        return {'success': False, 'registered': False, 'error': str(e)}


def get_file_association_status() -> Dict[str, Any]:
    """检查注册项是否完整且仍指向当前工作区"""
    if sys.platform != 'win32':
        return {'success': False, 'registered': False, 'error': '仅支持 Windows'}
    try:
        winreg = _winreg()
        root = winreg.HKEY_CURRENT_USER
        command = build_launch_command()
        menu_text = ''
        with suppress(OSError):
            menu_text = _read_default(root, _MENU_KEY)
        registered = (
            menu_text == MENU_TEXT
            and _read_default(root, _MENU_KEY + r'\command') == command
            and _read_default(root, _PROG_ID_KEY + r'\shell\open\command') == command
            and _read_default(root, _APP_KEY + r'\shell\open\command') == command
            and _has_value(root, _MD_OPEN_WITH_KEY, PROG_ID)
        )
        return {'success': True, 'registered': registered,
                'command': command, 'menu_text': MENU_TEXT}
    except OSError as e:
        return {'success': True, 'registered': False,
                'command': build_launch_command(), 'menu_text': MENU_TEXT,
                'detail': str(e)}
