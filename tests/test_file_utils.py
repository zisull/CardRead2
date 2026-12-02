"""文件工具测试

覆盖拖放导入遗留临时文件的清理逻辑。历史上 main.py 清理的是 appdata/books，
而导入时写入的是 appdata/book，目录名不一致导致残留文件永远清不掉。
"""
import os

from src.utils.file_utils import DRAG_TEMP_PREFIX, cleanup_drag_temp_files, get_books_dir


class TestCleanupDragTempFiles:
    def test_removes_only_drag_temp_files(self, temp_dir):
        for name in ('_drag_tmp_abc.txt', '_drag_tmp_def.epub', '正常书籍.txt'):
            with open(os.path.join(temp_dir, name), 'w', encoding='utf-8') as f:
                f.write('x')

        removed = cleanup_drag_temp_files(temp_dir)

        assert removed == 2
        assert sorted(os.listdir(temp_dir)) == ['正常书籍.txt']

    def test_missing_dir_returns_zero(self, temp_dir):
        assert cleanup_drag_temp_files(os.path.join(temp_dir, '不存在')) == 0

    def test_empty_dir_returns_zero(self, temp_dir):
        assert cleanup_drag_temp_files(temp_dir) == 0

    def test_keeps_subdirectory_named_like_temp(self, temp_dir):
        """只删文件，同名目录不能误删（目录里可能有用户数据）"""
        sub = os.path.join(temp_dir, DRAG_TEMP_PREFIX + 'dir')
        os.makedirs(sub)
        assert cleanup_drag_temp_files(temp_dir) == 0
        assert os.path.isdir(sub)


def test_books_dir_is_singular_book():
    """导入临时文件写在 appdata/book，清理必须指向同一个目录"""
    assert get_books_dir().replace('\\', '/').endswith('/book')
