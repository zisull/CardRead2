"""源码文件行数守卫

单个代码文件不超过 1000 行，避免大文件拖累阅读和修改。
范围是 src/ 下的 Python / JavaScript / CSS / HTML；
vendor 目录是第三方库，不计入。
"""
import os

LIMIT = 1000
SUFFIXES = {'.py', '.js', '.css', '.html'}
EXCLUDE_DIRS = {'vendor', '__pycache__', 'node_modules'}
SRC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src')


def _line_count(path):
    with open(path, encoding='utf-8-sig', errors='ignore') as f:
        return sum(1 for _ in f)


def test_source_files_under_limit():
    offenders = []
    for dirpath, dirnames, filenames in os.walk(SRC_DIR):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS]
        for name in filenames:
            if os.path.splitext(name)[1].lower() not in SUFFIXES:
                continue
            path = os.path.join(dirpath, name)
            count = _line_count(path)
            if count > LIMIT:
                rel = os.path.relpath(path, SRC_DIR)
                offenders.append(f'{rel}: {count} 行')

    assert not offenders, (
        f'以下文件超过 {LIMIT} 行，请按职责拆分：\n' + '\n'.join(offenders)
    )
