"""老板键快捷键解析测试"""
import pytest

from src.web.api_windows import parse_hotkey


class TestParseHotkey:
    def test_default_f11(self):
        assert parse_hotkey('F11') == (0, 0x7A, 'F11')

    def test_modifiers_case_insensitive(self):
        assert parse_hotkey('ctrl+alt+f11') == (0x3, 0x7A, 'Ctrl+Alt+F11')

    def test_canonical_order(self):
        assert parse_hotkey('Shift+Ctrl+B') == (0x6, 0x42, 'Ctrl+Shift+B')

    def test_win_and_space(self):
        assert parse_hotkey('Win+Space') == (0x8, 0x20, 'Win+Space')

    def test_numpad(self):
        assert parse_hotkey('Ctrl+Num5') == (0x2, 0x65, 'Ctrl+Num5')

    def test_shift_function_key(self):
        assert parse_hotkey('Shift+F12') == (0x4, 0x7B, 'Shift+F12')

    def test_punctuation(self):
        assert parse_hotkey('Ctrl+Shift+-') == (0x6, 0xBD, 'Ctrl+Shift+-')

    def test_f24_allowed(self):
        assert parse_hotkey('F24') == (0, 0x87, 'F24')

    @pytest.mark.parametrize('bad', ['', '   ', 'Ctrl+', 'Ctrl+Alt', 'A', '1', 'Space',
                                     'Ctrl+Bogus', 'Ctrl+A+B', 'Escape', 'Shift+A'])
    def test_rejects_invalid_or_unsafe(self, bad):
        with pytest.raises(ValueError):
            parse_hotkey(bad)
