"""桌面快速打开：命令行路径解析与单实例命名管道转发

启动参数里的文件路径由入口负责解析；已有实例运行时，新进程把路径通过
Windows 命名管道交给已运行进程处理，避免重复启动整份应用。

管道只传 JSON 字符串，不使用 pickle；地址带当前用户名，仅本机可见。
"""
import getpass
import json
import os
import re
import sys
import threading
from typing import Callable, Iterable, List, Optional

from loguru import logger

from src.config import CARDNOTES_EXTENSION, SUPPORTED_EXTENSIONS

PIPE_PREFIX = 'cardread2_quickopen'
# 收发双方固定使用同一 authkey；不能用默认值——独立进程各自随机生成会握手失败
PIPE_AUTHKEY = b'cardread2_quick_open_v1'

_INVALID_BOOK_NAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def pipe_address() -> str:
    """当前用户的快速打开管道地址

    带上用户名，避免同一台机器上不同用户互相收到对方的打开请求。
    """
    try:
        user = getpass.getuser()
    except Exception:
        user = 'user'
    user = re.sub(r'[^\w.-]', '_', user or 'user')
    return rf'\\.\pipe\{PIPE_PREFIX}_{user}'


def _collect_paths(argv: Optional[Iterable[str]],
                   extensions: Iterable[str]) -> List[str]:
    allowed = {ext.lower() for ext in extensions}
    result: List[str] = []
    seen = set()
    for raw in argv or ():
        if not isinstance(raw, str):
            continue
        value = raw.strip().strip('"').strip("'")
        if not value or value.startswith('-'):
            continue
        try:
            full_path = os.path.abspath(os.path.expanduser(value))
        except (OSError, ValueError):
            continue
        if not os.path.isfile(full_path):
            continue
        if os.path.splitext(full_path)[1].lower() not in allowed:
            continue
        key = os.path.normcase(full_path)
        if key in seen:
            continue
        seen.add(key)
        result.append(full_path)
    return result


def parse_open_paths(argv: Optional[Iterable[str]]) -> List[str]:
    """从命令行参数里挑出真实存在的受支持书籍文件

    忽略 Python/应用自己的开关参数与不支持的文件；同一路径只保留一次。
    返回值均为绝对路径，顺序与传入顺序一致。
    """
    return _collect_paths(argv, SUPPORTED_EXTENSIONS)


def parse_cardnotes_paths(argv: Optional[Iterable[str]]) -> List[str]:
    """从命令行参数里挑出 .cardnotes 卡片文件"""
    return _collect_paths(argv, (CARDNOTES_EXTENSION,))


def book_name_for_path(path: str) -> str:
    """按导入流程同样的规则，从文件路径推导书架书名"""
    stem = os.path.splitext(os.path.basename(path))[0]
    return _INVALID_BOOK_NAME_RE.sub('_', stem).strip('. ')


def send_open_request(paths: List[str], address: Optional[str] = None,
                      show_main: bool = False) -> bool:
    """把打开请求发给已运行实例；连接失败返回 False，由调用方处理。

    无文件启动时用 show_main=True 让现有实例显示主窗口（进程常驻托盘时尤其需要）。
    """
    if sys.platform != 'win32' or (not paths and not show_main):
        return False
    try:
        from multiprocessing.connection import Client

        conn = Client(address or pipe_address(), family='AF_PIPE',
                      authkey=PIPE_AUTHKEY)
        try:
            payload = {'paths': list(paths or [])}
            if show_main:
                payload['show_main'] = True
            conn.send_bytes(
                json.dumps(payload, ensure_ascii=False).encode('utf-8'))
        finally:
            conn.close()
        return True
    except Exception as e:
        logger.debug(f"转发快速打开请求失败: {e}")
        return False


class QuickOpenServer:
    """命名管道监听线程

    callback(paths) 处理书籍文件，card_callback(paths) 处理 .cardnotes 卡片；
    show_callback() 处理“无文件启动，显示主窗口”的请求。
    回调都在独立线程里执行，导入大文件时不会阻塞后续请求的接收。
    """

    def __init__(self, callback: Callable[[List[str]], None],
                 address: Optional[str] = None,
                 card_callback: Optional[Callable[[List[str]], None]] = None,
                 show_callback: Optional[Callable[[], None]] = None) -> None:
        self._callback = callback
        self._card_callback = card_callback
        self._show_callback = show_callback
        self.address = address or pipe_address()
        self._listener = None
        self._thread: Optional[threading.Thread] = None
        self._stopped = threading.Event()

    def start(self) -> bool:
        if sys.platform != 'win32':
            logger.debug("非 Windows 平台不启动快速打开管道")
            return False
        try:
            from multiprocessing.connection import Listener

            self._listener = Listener(
                self.address, family='AF_PIPE', backlog=8,
                authkey=PIPE_AUTHKEY)
        except Exception as e:
            logger.warning(f"快速打开管道监听失败: {e}")
            return False
        self._thread = threading.Thread(
            target=self._serve, name='quick-open-pipe', daemon=True)
        self._thread.start()
        logger.info(f"快速打开管道已就绪: {self.address}")
        return True

    def _serve(self) -> None:
        while not self._stopped.is_set():
            try:
                conn = self._listener.accept()
            except Exception:
                if not self._stopped.is_set():
                    logger.debug("快速打开管道接收中断", exc_info=True)
                break
            try:
                raw = conn.recv_bytes()
            except Exception as e:
                logger.warning(f"读取快速打开请求失败: {e}")
                continue
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
            try:
                payload = json.loads(raw.decode('utf-8'))
                raw_paths = payload.get('paths') or []
                show_main = bool(payload.get('show_main'))
                books = parse_open_paths(raw_paths)
                cards = parse_cardnotes_paths(raw_paths)
            except Exception as e:
                logger.warning(f"快速打开请求格式无效: {e}")
                continue
            if show_main and self._show_callback is not None:
                threading.Thread(
                    target=self._invoke_show, daemon=True).start()
            if books:
                threading.Thread(
                    target=self._invoke, args=(self._callback, books),
                    daemon=True).start()
            if cards and self._card_callback is not None:
                threading.Thread(
                    target=self._invoke, args=(self._card_callback, cards),
                    daemon=True).start()

    def _invoke(self, callback: Callable[[List[str]], None],
                paths: List[str]) -> None:
        try:
            callback(paths)
        except Exception as e:
            logger.error(f"处理快速打开请求失败: {e}")

    def _invoke_show(self) -> None:
        try:
            self._show_callback()
        except Exception as e:
            logger.error(f"显示主窗口请求失败: {e}")

    def stop(self) -> None:
        self._stopped.set()
        listener = self._listener
        self._listener = None
        if listener is not None:
            try:
                listener.close()
            except Exception:
                pass
