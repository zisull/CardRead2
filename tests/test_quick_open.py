"""桌面快速打开：路径解析、命名管道与注册命令测试

GUI 相关入口（main.py）不在测试范围内；这里覆盖可独立验证的纯逻辑与
Windows 命名管道往返。
"""
import os
import subprocess
import sys
import threading
import time
import uuid

import pytest

from src.core.quick_open import (
    QuickOpenServer,
    book_name_for_path,
    parse_cardnotes_paths,
    parse_open_paths,
    send_open_request,
)
from src.utils.file_association import build_launch_command, get_file_association_status

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_parse_open_paths_filters_and_dedupes(tmp_path):
    md = tmp_path / '第一章.md'
    txt = tmp_path / 'notes.txt'
    unsupported = tmp_path / 'cover.xyz'
    for path in (md, txt, unsupported):
        path.write_text('内容', encoding='utf-8')
    missing = tmp_path / 'missing.md'
    argv = [str(md), '--flag', str(txt), str(unsupported), str(missing), str(md), '']

    paths = parse_open_paths(argv)

    assert paths == [os.path.abspath(str(md)), os.path.abspath(str(txt))]


def test_parse_open_paths_strips_quotes(tmp_path):
    md = tmp_path / '带 空格.md'
    md.write_text('内容', encoding='utf-8')

    assert parse_open_paths([f'"{md}"']) == [os.path.abspath(str(md))]


def test_book_name_for_path_sanitizes_illegal_chars(tmp_path):
    assert book_name_for_path(
        os.path.join(str(tmp_path), '第一章：开始?.md')) == '第一章：开始_'
    assert book_name_for_path(
        os.path.join(str(tmp_path), '..hidden.md')) == 'hidden'


def test_parse_cardnotes_paths_only_accepts_cardnotes(tmp_path):
    card = tmp_path / '便签.cardnotes'
    md = tmp_path / 'book.md'
    card.write_text('{}', encoding='utf-8')
    md.write_text('内容', encoding='utf-8')

    assert parse_cardnotes_paths([str(card), str(md), '--flag']) == [
        os.path.abspath(str(card))]
    # 书籍解析不会把 .cardnotes 当成书
    assert parse_open_paths([str(card), str(md)]) == [os.path.abspath(str(md))]


def test_build_launch_command_frozen():
    command = build_launch_command(
        frozen=True, executable=r'C:\Apps\CardRead2.exe')
    assert command == r'"C:\Apps\CardRead2.exe" "%1"'


def test_build_launch_command_source():
    command = build_launch_command(
        frozen=False,
        executable=r'C:\venv\Scripts\pythonw.exe',
        main_script=r'C:\work\src\web\main.py',
    )
    assert command == r'"C:\venv\Scripts\pythonw.exe" "C:\work\src\web\main.py" "%1"'


def test_build_launch_command_detects_nuitka(monkeypatch):
    """Nuitka 没有 sys.frozen，只有 __compiled__；不能退回源码启动命令"""
    from src.utils import file_association

    monkeypatch.setattr(file_association, '_is_frozen', lambda: True)
    command = build_launch_command(executable=r'C:\Apps\CardRead2.exe')
    assert command == r'"C:\Apps\CardRead2.exe" "%1"'


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows 命名管道')
def test_pipe_roundtrip(tmp_path):
    md = tmp_path / '快速打开.md'
    md.write_text('内容', encoding='utf-8')
    address = r'\\.\pipe\cardread2_test_' + uuid.uuid4().hex
    received = []
    done = threading.Event()

    def _on_paths(paths):
        received.extend(paths)
        done.set()

    server = QuickOpenServer(_on_paths, address=address)
    assert server.start()
    try:
        assert send_open_request([str(md)], address=address) is True
        assert done.wait(5), '命名管道请求未被接收'
        assert received == [os.path.abspath(str(md))]
    finally:
        server.stop()


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows 命名管道')
def test_pipe_show_main_without_paths():
    address = r'\\.\pipe\cardread2_show_' + uuid.uuid4().hex
    shown = threading.Event()
    server = QuickOpenServer(lambda paths: None, address=address,
                             show_callback=shown.set)
    assert server.start()
    try:
        assert send_open_request([], address=address, show_main=True) is True
        assert shown.wait(5), '显示主窗请求未被接收'
    finally:
        server.stop()


def test_send_empty_paths_without_show_returns_false():
    assert send_open_request([]) is False


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows 命名管道')
def test_pipe_cross_process(tmp_path):
    """两个独立进程也必须能握手：默认随机 authkey 会导致转发永远失败"""
    md = tmp_path / '跨进程.md'
    md.write_text('内容', encoding='utf-8')
    ready = tmp_path / 'ready.txt'
    output = tmp_path / 'output.txt'
    address = r'\\.\pipe\cardread2_xproc_' + uuid.uuid4().hex
    code = f'''
import os, sys, time
sys.path.insert(0, {_PROJECT_ROOT!r})
from src.core.quick_open import QuickOpenServer

def cb(paths):
    with open({str(output)!r}, 'w', encoding='utf-8') as f:
        f.write('\\n'.join(paths))
    os._exit(0)

server = QuickOpenServer(cb, address={address!r})
if not server.start():
    os._exit(2)
with open({str(ready)!r}, 'w', encoding='utf-8') as f:
    f.write('ok')
time.sleep(20)
'''
    proc = subprocess.Popen([sys.executable, '-c', code],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    try:
        deadline = time.time() + 10
        while not ready.exists() and time.time() < deadline:
            time.sleep(0.05)
        assert ready.exists(), '子进程管道未就绪'

        assert send_open_request([str(md)], address=address) is True

        deadline = time.time() + 10
        while not output.exists() and time.time() < deadline:
            time.sleep(0.05)
        assert output.exists(), '子进程没有收到打开请求'
        assert output.read_text(encoding='utf-8').splitlines() == [
            os.path.abspath(str(md))]
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=5)


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows 命名管道')
def test_send_without_server_returns_false(tmp_path):
    md = tmp_path / '无人接收.md'
    md.write_text('内容', encoding='utf-8')
    address = r'\\.\pipe\cardread2_missing_' + uuid.uuid4().hex
    assert send_open_request([str(md)], address=address) is False


@pytest.mark.skipif(sys.platform == 'win32', reason='仅验证非 Windows 的降级返回')
def test_association_status_unsupported_platform():
    status = get_file_association_status()
    assert status['success'] is False
    assert status['registered'] is False
