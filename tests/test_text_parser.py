"""TextParser 模块测试"""
from src.utils.text_parser import TextParser


class TestTextParser:
    """TextParser 测试类"""
    
    def test_parse_chapters_empty(self):
        """测试空内容"""
        result = TextParser.parse_chapters("")
        assert result == [""]
    
    def test_parse_chapters_single(self):
        """测试单个章节"""
        content = "这是第一章的内容"
        result = TextParser.parse_chapters(content)
        assert len(result) == 1
        assert result[0] == content
    
    def test_parse_chapters_multiple(self):
        """测试多个章节"""
        content = "第一章 开始\n\n内容1\n\n第二章 继续\n\n内容2"
        result = TextParser.parse_chapters(content)
        assert len(result) == 2
        assert "第一章" in result[0]
        assert "第二章" in result[1]
    
    def test_is_chapter_title_chinese(self):
        """测试中文章节标题识别"""
        assert TextParser.is_chapter_title("第一章 开始") is True
        assert TextParser.is_chapter_title("第1章 开始") is True
        assert TextParser.is_chapter_title("序章") is True
        assert TextParser.is_chapter_title("终章") is True
    
    def test_is_chapter_title_english(self):
        """测试英文章节标题识别"""
        assert TextParser.is_chapter_title("Chapter 1") is True
        assert TextParser.is_chapter_title("CHAPTER 1") is True
    
    def test_is_chapter_title_invalid(self):
        """测试无效章节标题"""
        assert TextParser.is_chapter_title("") is False
        assert TextParser.is_chapter_title("普通文本") is False
        assert TextParser.is_chapter_title("a" * 100) is False
    
    def test_get_chapter_title(self):
        """测试获取章节标题"""
        content = "第一章 开始\n\n这是内容"
        title = TextParser.get_chapter_title(content)
        assert title == "第一章 开始"
    
    def test_get_chapter_title_long(self):
        """测试长标题截断"""
        content = "a" * 100
        title = TextParser.get_chapter_title(content, max_length=20)
        assert len(title) == 20
    
    def test_count_characters(self):
        """测试字符统计"""
        assert TextParser.count_characters("hello") == 5
        assert TextParser.count_characters("hello world") == 10  # 不排除空格
        assert TextParser.count_characters("hello world", exclude_whitespace=True) == 10
    
    def test_count_characters_empty(self):
        """测试空字符串统计"""
        assert TextParser.count_characters("") == 0
        assert TextParser.count_characters(None) == 0

    def test_is_chapter_title_accepts_common_variants(self):
        for line in ('第一章：初见', '第一章初见', '第一回 大战', '卷三 风起',
                     '番外一', '番外篇：日常', '正文 第一章', 'Chapter 12: The End',
                     '一、总则'):
            assert TextParser.is_chapter_title(line) is True, line

    def test_is_chapter_title_rejects_body_sentences(self):
        """正文句子不能因为「第X章/正文/结局/一、」开头就被当成章节名"""
        for line in ('第一回合他就被打倒在地',
                     '第一章的内容非常精彩。',
                     '第一章的内容很精彩',
                     '第一章就此拉开序幕',
                     '正文写得很好，值得一读。',
                     '结局总是出人意料',
                     '卷二的内容还没写完',
                     '一、他其实并不想去',
                     'Chapter 1 is about a boy.'):
            assert TextParser.is_chapter_title(line) is False, line

    def test_parse_chapters_does_not_split_body_lines(self):
        content = ("第一章 开始\n第一回合他就被打倒在地\n"
                   "正文写得很好，值得一读。\n结局总是出人意料\n")
        assert len(TextParser.parse_chapters(content)) == 1


class TestTxtParagraphs:
    """TXT 一行一段时不能被合并成一个 <p>（“一章只有一段”）"""

    def test_each_line_becomes_paragraph(self):
        from src.parsers.txt_parser import TxtParser
        text = "第一章 开始\n他推开门。\n那人抬起头。\n“你来了。”她说。\n"
        html = TxtParser()._txt_to_html(text, '第一章 开始')
        assert html.count('<p>') == 3
        assert '<br>' not in html

    def test_indented_wrapped_line_joins_previous_paragraph(self):
        from src.parsers.txt_parser import TxtParser
        text = "第一章 开始\n　　第一段写到一半，\n接着写完。\n　　第二段。\n"
        html = TxtParser()._txt_to_html(text, '第一章 开始')
        assert html.count('<p>') == 2
        assert '第一段写到一半，接着写完。' in html
