"""前端静态资源与页面引用检查

pywebview 以 file:// 方式加载页面，任何路径写错或脚本顺序错乱都不会在构建期报错，
只会在运行时表现为空白页。这里把手工检查固化为测试：

1. HTML 里引用的本地 css/js 必须真实存在；
2. 四个布局首页的公共脚本顺序必须一致，且布局脚本最后加载；
3. 内联 on* 事件里调用的函数必须在脚本或页面内联脚本中定义；
4. 旧的 common.js 单文件拆分后不能残留引用。

注意：页面是经典脚本（非 ESM），靠全局函数互相调用，所以只能做“名字存在”级别的检查。
"""
import os
import re

STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          'src', 'web', 'static')

# 布局入口页，与 AVAILABLE_LAYOUTS 对应
LAYOUTS = ['nautical', 'elegant', 'gallery', 'vinyl']

# 公共脚本的固定顺序：先基础工具，再公共模块，最后布局脚本
EXPECTED_SCRIPTS = [
    'js/shared/utils.js',
    'js/common/core.js',
    'js/common/theme-runtime.js',
    'js/common/bookshelf.js',
    'js/common/library-extras.js',
    'js/common/logs.js',
    'js/common/settings.js',
    'js/common/bookmarks.js',
    'js/common/stats.js',
    'js/common/themes.js',
    'js/common/window.js',
    'js/common/search.js',
    'js/common/update.js',
    'js/common/notes.js',
    'js/common/partials.js',
    'js/common/settings-cards.js',
    'js/common/backup-sync.js',
    'js/shared/theme-physics.js',
    'js/shared/virtual-scroll.js',
]

# 内联事件里出现的浏览器内置对象/关键字，不是项目内函数
_INLINE_BUILTINS = {
    'if', 'for', 'while', 'switch', 'catch', 'return', 'typeof', 'new',
    'document', 'window', 'event', 'console', 'alert', 'confirm', 'prompt',
    'setTimeout', 'setInterval', 'clearTimeout', 'clearInterval',
    'parseInt', 'parseFloat', 'Number', 'String', 'Boolean', 'Array',
    'Object', 'JSON', 'Math', 'Date', 'RegExp', 'isNaN',
    'encodeURIComponent', 'decodeURIComponent', 'requestAnimationFrame',
    'getComputedStyle', 'open', 'api',
}


def _html_files():
    return [os.path.join(STATIC_DIR, name)
            for name in os.listdir(STATIC_DIR)
            if name.endswith('.html')]


def _read(path):
    with open(path, encoding='utf-8-sig', errors='ignore') as f:
        return f.read()


def _strip_ref(ref):
    """去掉 ?query 和 #hash，方便直接拼成磁盘路径。"""
    return ref.split('?', 1)[0].split('#', 1)[0]


def _local_refs(html, attr):
    pattern = re.compile(r'<[^>]+\b' + attr + r'="([^"]+)"', re.I)
    for ref in pattern.findall(html):
        if ref.startswith(('http://', 'https://', 'data:', 'mailto:', 'javascript:', '#')):
            continue
        yield ref


def test_local_assets_exist():
    missing = []
    for path in _html_files():
        base = os.path.dirname(path)
        html = _read(path)
        refs = list(_local_refs(html, 'src')) + list(_local_refs(html, 'href'))
        for ref in refs:
            target = os.path.join(base, _strip_ref(ref).replace('/', os.sep))
            if not os.path.isfile(target):
                missing.append(f'{os.path.basename(path)} -> {ref}')
    assert not missing, 'HTML 引用了不存在的本地资源：\n' + '\n'.join(missing)


def test_layout_script_order():
    for layout in LAYOUTS:
        path = os.path.join(STATIC_DIR, f'{layout}.html')
        html = _read(path)
        scripts = list(_local_refs(html, 'src'))
        expected = EXPECTED_SCRIPTS + [f'js/layouts/{layout}.js']
        assert scripts == expected, f'{layout}.html 脚本顺序不符：{scripts}'

        links = list(_local_refs(html, 'href'))
        assert links[:2] == ['css/common.css', 'css/pages.css'], layout
        assert links[2] == f'css/layouts/{layout}.css', layout


def test_index_is_plain_fallback():
    """index.html 只在布局页缺失时兜底，不能依赖任何脚本，否则会空白。"""
    html = _read(os.path.join(STATIC_DIR, 'index.html'))
    assert '<script' not in html.lower(), 'index.html 兜底页不应依赖脚本'
    assert '前端资源缺失' in html


def test_reader_bottom_status_bar_structure():
    """阅读进度必须是底栏内的常驻状态条，不能再出现悬浮卡片"""
    html = _read(os.path.join(STATIC_DIR, 'reader.html'))
    assert 'progress-hud' not in html
    assert 'id="bottomBar"' in html
    assert 'id="statusStrip"' in html
    assert 'onclick="toggleToc()"' in html
    assert 'id="hudSlider"' in html

    css = _read(os.path.join(STATIC_DIR, 'css', 'pages', 'reader.css'))
    assert '.bottom-bar' in css
    assert 'grid-template-rows' not in css
    assert '@media (max-width: 429px)' in css
    assert '@media (max-width: 379px)' in css
    assert '@media (max-width: 339px)' in css


def test_no_legacy_common_js():
    assert not os.path.isfile(os.path.join(STATIC_DIR, 'js', 'common.js'))
    for path in _html_files():
        html = _read(path)
        assert 'js/common.js' not in html, os.path.basename(path)


def _defined_functions(paths):
    names = set()
    patterns = [
        re.compile(r'(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\('),
        re.compile(r'(?:var|let|const)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:function|\()'),
        re.compile(r'([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?function'),
        re.compile(r'window\.([A-Za-z_$][\w$]*)\s*='),
    ]
    for path in paths:
        text = _read(path)
        for pattern in patterns:
            names.update(pattern.findall(text))
    return names


def _inline_script(html):
    """取出没有 src 的内联 <script> 内容。"""
    return '\n'.join(re.findall(r'<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>',
                                html, re.I | re.S))


def _called_names(code):
    """提取裸函数调用名（排除 obj.method(...)）。"""
    pattern = re.compile(r'(?<![\w$.])([A-Za-z_$][\w$]*)\s*\(')
    return set(pattern.findall(code))


def test_inline_handlers_resolve():
    js_files = []
    for root, _, files in os.walk(os.path.join(STATIC_DIR, 'js')):
        js_files.extend(os.path.join(root, name) for name in files if name.endswith('.js'))
    defined = _defined_functions(js_files)

    unresolved = []
    checked = set()
    for path in _html_files():
        html = _read(path)
        defined_in_page = _defined_functions_from_text(_inline_script(html))
        handlers = re.findall(r'\son[a-z]+\s*=\s*"([^"]*)"', html, re.I)
        for handler in handlers:
            for name in _called_names(handler):
                if name in _INLINE_BUILTINS:
                    continue
                checked.add(name)
                if name not in defined and name not in defined_in_page:
                    unresolved.append(f'{os.path.basename(path)}: {name}()')
    # 防止正则失效导致“什么都没检查也算通过”
    assert len(handlers) > 0 and len(checked) >= 10, '未解析到内联事件处理函数'
    assert not unresolved, '内联事件调用了未定义的函数：\n' + '\n'.join(sorted(set(unresolved)))


def _defined_functions_from_text(text):
    names = set()
    patterns = [
        re.compile(r'(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\('),
        re.compile(r'(?:var|let|const)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:function|\()'),
    ]
    for pattern in patterns:
        names.update(pattern.findall(text))
    return names


def test_reader_lite_mode_switch():
    """轻阅版只靠 body class 收敛控件，必须能一键切回"""
    html = _read(os.path.join(STATIC_DIR, 'reader.html'))
    assert 'id="ctxLite"' in html
    assert "ctxAction('lite', event)" in html
    assert html.count('win-btn tool-btn') >= 5

    css = _read(os.path.join(STATIC_DIR, 'css', 'pages', 'reader-lite.css'))
    assert 'body.lite-reader .title-bar .tool-btn' in css
    assert 'body.lite-reader .bottom-bar' in css
    assert 'display: none' in css

    base_css = ' '.join(_read(
        os.path.join(STATIC_DIR, 'css', 'pages', 'reader.css')).split())
    assert '.hud-pct { display: none;' in base_css
    assert '.hud-chapter {' in base_css
    assert '.hud-chapter { display: none; }' not in base_css
    assert '.status-seek { flex: 1 1 auto; width: auto; min-width: 48px;' in base_css
    assert '#hudSlider::-webkit-slider-runnable-track { height: 2px;' in base_css
    assert 'height: 4px; }' in base_css

    js = _read(os.path.join(STATIC_DIR, 'js', 'reader', 'reader-window.js'))
    assert 'function applyLiteMode' in js
    assert 'function toggleLiteMode' in js
    assert 'reader_lite_mode' in js
