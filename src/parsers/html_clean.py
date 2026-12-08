"""共享 HTML 正文清洗与章节切分

EPUB 之外的 HTML / XHTML / DOCX / FB2 也都产出 HTML，阅读器需要的是
「无脚本、无事件属性、结构近似正文」的片段。这里把原先只属于 EPUB 的
清洗规则集中起来，避免每种格式各写一份。

规则保持与 EPUB 一致：
- 去掉 script/style/link/iframe/object/embed；
- 去掉 style/class 与所有 on* 事件属性；
- 只含内联内容的 div 降级为 p；
- 删除空段落和多余的 br。
"""
import os
import re
from html import escape as html_escape
from typing import Dict, List, Optional, Tuple

from bs4 import BeautifulSoup

BLOCK_TAGS = frozenset({
    'p', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
    'ul', 'ol', 'li', 'table', 'pre', 'blockquote',
    'section', 'article', 'header', 'footer', 'nav',
    'aside', 'figure', 'figcaption', 'details', 'summary',
    'hr', 'dl', 'dt', 'dd',
})

_ACTIVE_TAGS = ('script', 'style', 'link', 'iframe', 'object', 'embed', 'noscript')
_HEADING_LEVELS = ('h1', 'h2', 'h3')
_SPLIT_MARKER = re.compile(r'__CARDREAD_SPLIT_(?:\d+|END)__')


def get_body(soup):
    return soup.find('body') or soup


def extract_text(soup) -> str:
    """从 HTML 提取纯文本（保留段落换行，压缩多余空行）"""
    for tag in soup.find_all(['script', 'style']):
        tag.decompose()

    text = soup.get_text(separator='\n')
    lines = []
    for line in text.split('\n'):
        stripped = line.strip()
        if stripped:
            lines.append(stripped)
        elif lines and lines[-1] != '':
            lines.append('')
    return '\n'.join(lines).strip()


def _strip_active(body) -> None:
    for tag in body.find_all(list(_ACTIVE_TAGS)):
        tag.decompose()


def _strip_attrs(body) -> None:
    for tag in body.find_all(True):
        for attr in list(tag.attrs):
            # 书籍文件本身可能内嵌事件处理器（onerror 等），渲染层不需要也不应执行
            if attr in ('style', 'class') or attr.lower().startswith('on'):
                del tag[attr]


def _rewrite_links(body, name_to_chapter: Optional[Dict[str, int]]) -> None:
    for a in body.find_all('a'):
        href = a.get('href', '').strip()
        # 无论来源格式，javascript: 链接都不能进入阅读器
        if href.lower().startswith('javascript:'):
            a.unwrap()
            continue
        if not name_to_chapter:
            continue
        if not href or href.startswith(('http://', 'https://', '#', 'mailto:')):
            continue
        parts = href.split('#', 1)
        file_part = parts[0]
        anchor_part = parts[1] if len(parts) > 1 else ''
        clean = file_part.removeprefix('./')
        idx = name_to_chapter.get(clean)
        if idx is None:
            idx = name_to_chapter.get(os.path.basename(clean))
        if idx is not None:
            a['href'] = f'#ch-{idx}' + (f'#{anchor_part}' if anchor_part else '')


def _normalize_divs(body) -> None:
    for div in body.find_all('div'):
        has_block = any(
            getattr(child, 'name', None) in BLOCK_TAGS
            for child in div.children
        )
        if not has_block:
            div.name = 'p'


def _is_block_sibling(node) -> bool:
    if node is None:
        return True
    return getattr(node, 'name', None) in BLOCK_TAGS


def _is_br(node) -> bool:
    return getattr(node, 'name', None) == 'br'


def clean_paragraphs(body) -> None:
    for p in body.find_all('p'):
        text = p.get_text(strip=True)
        if not text and not p.find('img'):
            p.decompose()

    for br in body.find_all('br'):
        prev = br.previous_sibling
        nxt = br.next_sibling
        if _is_block_sibling(prev) or _is_block_sibling(nxt):
            br.decompose()
            continue
        if _is_br(prev) or _is_br(nxt):
            br.decompose()

    for p in body.find_all('p'):
        children = list(p.children)
        if len(children) == 1 and _is_br(children[0]):
            p.decompose()


def prepare_body(soup, name_to_chapter: Optional[Dict[str, int]] = None):
    """执行完整清洗，返回 body 节点（就地修改 soup）"""
    body = get_body(soup)
    _strip_active(body)
    _strip_attrs(body)
    _rewrite_links(body, name_to_chapter)
    _normalize_divs(body)
    clean_paragraphs(body)
    return body


def body_html(soup, name_to_chapter: Optional[Dict[str, int]] = None) -> str:
    """返回清洗后的 body HTML 片段"""
    return str(prepare_body(soup, name_to_chapter)).strip()


def _choose_split_headings(body) -> List:
    """选一个合适的标题层级切章；没有可切层级时返回空列表"""
    for level in _HEADING_LEVELS:
        found = body.find_all(level)
        if len(found) >= 2:
            return found
    for level in _HEADING_LEVELS:
        first = body.find(level)
        if first is not None:
            return [first]
    return []


def _heading_text(node) -> str:
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


def _inner_html(body) -> str:
    return ''.join(str(child) for child in body.children).strip()


def _has_content(fragment: str) -> bool:
    soup = BeautifulSoup(fragment, 'html.parser')
    return bool(soup.get_text(strip=True)) or soup.find('img') is not None


def split_into_sections(soup, default_title: str = '正文',
                        name_to_chapter: Optional[Dict[str, int]] = None
                        ) -> List[Tuple[str, str]]:
    """按标题切分正文，返回 [(title, html), ...]

    切分依据依次为 h1 / h2 / h3：优先选择出现至少两次的最浅层级，
    否则用第一个标题做单章标题。切分后每个片段仍是可直接渲染的 HTML。
    """
    body = prepare_body(soup, name_to_chapter)
    headings = _choose_split_headings(body)
    if not headings:
        return [(default_title, _inner_html(body))]

    # 用纯文本占位符标记切点：Comment 节点 str() 后不带 <!-- -->，
    # 解析回来的 HTML 片段里无法识别，纯文本标记最稳。
    for index, heading in enumerate(headings):
        heading.insert_before(f'__CARDREAD_SPLIT_{index}__')
    body.append('__CARDREAD_SPLIT_END__')

    inner = _inner_html(body)
    parts = _SPLIT_MARKER.split(inner)
    prefix = parts[0].strip() if parts else ''

    sections: List[Tuple[str, str]] = []
    for index, heading in enumerate(headings):
        fragment = parts[index + 1].strip() if index + 1 < len(parts) else ''
        if index == 0 and prefix:
            fragment = prefix + fragment
        if not _has_content(fragment):
            continue
        title = _heading_text(heading) or default_title
        sections.append((title, fragment))

    if sections:
        return sections
    return [(default_title, prefix or _inner_html(body))]


def image_tag(data_url: str, alt: str = '') -> str:
    """生成阅读器可直接渲染的图片标签"""
    return f'<p><img src="{data_url}" alt="{html_escape(alt)}"></p>'
