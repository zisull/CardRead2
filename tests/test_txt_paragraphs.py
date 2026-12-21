"""TXT 段落换行回归测试

用户反馈：实际阅读 TXT 时只有首行正常分段，后续段落全连成一段。
根因是 TxtParser._txt_to_html 只认空行分段，而常见中文 TXT 是每段一行、
段首缩进、段间没有空行——整章被 <br> 并进同一个 <p>。这里锁住逐段输出。
"""
from src.parsers.txt_parser import TxtParser
from src.web.api_reader import ReaderMixin


class TestTxtParagraphs:
    def test_indented_lines_become_separate_paragraphs(self):
        text = '第一章 开始\n\n    第一段。\n    第二段。\n    第三段。'
        html = TxtParser()._txt_to_html(text, '')
        assert html.count('<p>') == 3
        assert '<br>' not in html
        assert '<p>第一段。</p>' in html
        assert '<p>第二段。</p>' in html
        assert '<p>第三段。</p>' in html

    def test_fullwidth_indent_and_tab_also_start_paragraphs(self):
        text = '\u3000\u3000第一段。\n\u3000\u3000第二段。\n\t第三段。'
        html = TxtParser()._txt_to_html(text, '')
        assert html.count('<p>') == 3
        assert '<br>' not in html

    def test_blank_line_paragraphs_keep_their_line_breaks(self):
        # 空行分段、段内硬换行的老格式仍按 <br> 保持在一起
        text = '第一段第一行\n第一段第二行\n\n第二段'
        html = TxtParser()._txt_to_html(text, '')
        assert html == '<p>第一段第一行<br>第一段第二行</p>\n<p>第二段</p>'

    def test_sentence_end_lines_without_indent_also_become_paragraphs(self):
        text = '第一段内容。\n第二段内容！\n第三段内容？'
        html = TxtParser()._txt_to_html(text, '')
        assert html.count('<p>') == 3
        assert '<br>' not in html

    def test_chapter_title_still_rendered_as_heading(self):
        text = '第一章 开始\n\n    这是第一段。\n    这是第二段。'
        html = TxtParser()._txt_to_html(text, '第一章 开始')
        assert '<h2>第一章 开始</h2>' in html
        assert html.count('<p>') == 2

    def test_api_fallback_txt_html_also_splits_paragraphs(self):
        html = ReaderMixin._build_txt_html('    第一段。\n    第二段。')
        assert html.count('<p>') == 2
        assert '<br>' not in html
        assert '<p>第一段。</p>' in html

    def test_blank_or_empty_input_stays_empty(self):
        assert TxtParser()._txt_to_html('', '') == ''
        assert TxtParser()._txt_to_html('   \n\n  ', '') == ''
        assert ReaderMixin._build_txt_html('') == ''
