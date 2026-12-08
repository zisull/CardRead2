// Markdown 数学公式（KaTeX）与 Mermaid 图表：本地资源、按需懒加载

        const _rich = {
            running: false,
            again: false,
            katexPromise: null,
            mermaidPromise: null,
            mermaidReady: false,
            mermaidDark: null
        };

        function _loadOnce(id, tag, url) {
            return new Promise(function(resolve, reject) {
                const existing = document.getElementById(id);
                if (existing) {
                    if (existing.dataset.loaded === '1') { resolve(existing); return; }
                    existing.addEventListener('load', function() { resolve(existing); }, { once: true });
                    existing.addEventListener('error', function() { reject(new Error(url)); }, { once: true });
                    return;
                }
                const el = document.createElement(tag);
                el.id = id;
                if (tag === 'link') {
                    el.rel = 'stylesheet';
                    el.href = url;
                } else {
                    el.src = url;
                    el.defer = false;
                }
                el.addEventListener('load', function() { el.dataset.loaded = '1'; resolve(el); }, { once: true });
                el.addEventListener('error', function() { reject(new Error(url)); }, { once: true });
                document.head.appendChild(el);
            });
        }

        function _ensureKatex() {
            if (window.katex) return Promise.resolve();
            if (!_rich.katexPromise) {
                _rich.katexPromise = Promise.all([
                    _loadOnce('katexCss', 'link', 'vendor/katex/katex.min.css'),
                    _loadOnce('katexJs', 'script', 'vendor/katex/katex.min.js')
                ]);
            }
            return _rich.katexPromise;
        }

        function _ensureMermaid() {
            if (window.mermaid) {
                if (!_rich.mermaidReady) {
                    _initMermaid();
                    _rich.mermaidReady = true;
                }
                return Promise.resolve();
            }
            if (!_rich.mermaidPromise) {
                _rich.mermaidPromise = _loadOnce('mermaidJs', 'script', 'vendor/mermaid/mermaid.min.js')
                    .then(function() {
                        _initMermaid();
                        _rich.mermaidReady = true;
                    });
            }
            return _rich.mermaidPromise;
        }

        function _isDarkTheme() {
            const bg = getComputedStyle(document.documentElement).getPropertyValue('--bg').trim();
            return typeof isDarkColor === 'function' ? isDarkColor(bg) : true;
        }

        function _initMermaid() {
            if (!window.mermaid) return;
            _rich.mermaidDark = _isDarkTheme();
            window.mermaid.initialize({
                startOnLoad: false,
                securityLevel: 'strict',
                theme: _rich.mermaidDark ? 'dark' : 'default',
                fontFamily: 'inherit'
            });
        }

        // ── 数学公式 ──

        const _MATH_RE = /(?<!\\)\$\$([\s\S]+?)(?<!\\)\$\$|\\\[([\s\S]+?)\\\]|\\\(([\s\S]+?)\\\)|(?<!\\)\$([^$\n]+?)\$/g;

        function _looksLikeInlineMath(body) {
            if (!body || body.length > 160) return false;
            if (/^[\d.,\s]+$/.test(body)) return false;
            if (/[\\^_{}=<>]/.test(body)) return true;
            return !/\s/.test(body) && /[A-Za-z]/.test(body);
        }

        function _mathCandidate(container) {
            const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT, null);
            let node;
            while ((node = walker.nextNode())) {
                if (!node.nodeValue || node.nodeValue.indexOf('$') < 0 &&
                    node.nodeValue.indexOf('\\(') < 0 && node.nodeValue.indexOf('\\[') < 0) continue;
                const parent = node.parentElement;
                if (!parent || parent.closest('pre, code, script, style, textarea, .katex, .mermaid, .hljs')) continue;
                return true;
            }
            return false;
        }

        function _replaceTextRange(node, start, end, html) {
            const range = document.createRange();
            range.setStart(node, start);
            range.setEnd(node, end);
            range.deleteContents();
            const fragment = range.createContextualFragment(html);
            range.insertNode(fragment);
        }

        function _renderMathInNode(node) {
            if (!window.katex) return;
            const text = node.nodeValue;
            if (!text || text.indexOf('$') < 0 && text.indexOf('\\(') < 0 && text.indexOf('\\[') < 0) return;
            const matches = [];
            _MATH_RE.lastIndex = 0;
            let match;
            while ((match = _MATH_RE.exec(text))) {
                const display = match[1] != null || match[2] != null;
                const tex = match[1] != null ? match[1] : (match[2] != null ? match[2] : (match[3] != null ? match[3] : match[4]));
                if (tex == null) continue;
                if (!display && !_looksLikeInlineMath(tex)) continue;
                matches.push({ start: match.index, end: match.index + match[0].length, tex: tex, display: display });
            }
            for (let i = matches.length - 1; i >= 0; i--) {
                const item = matches[i];
                try {
                    const html = window.katex.renderToString(item.tex, {
                        displayMode: item.display,
                        throwOnError: true,
                        strict: false
                    });
                    _replaceTextRange(node, item.start, item.end, html);
                } catch (e) {
                    // 不是合法公式就保留原文，避免把货币符号等误渲染成红色报错
                }
            }
        }

        async function _renderMath(container) {
            if (!_mathCandidate(container)) return;
            try {
                await _ensureKatex();
            } catch (e) {
                return;
            }
            const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT, null);
            const nodes = [];
            let node;
            while ((node = walker.nextNode())) nodes.push(node);
            nodes.forEach(function(textNode) {
                if (!textNode.parentNode) return;
                const parent = textNode.parentElement;
                if (!parent || parent.closest('pre, code, script, style, textarea, .katex, .mermaid, .hljs')) return;
                try { _renderMathInNode(textNode); } catch (e) {}
            });
        }

        // ── Mermaid ──

        async function _renderMermaid(container) {
            const blocks = Array.prototype.slice.call(
                container.querySelectorAll('pre.mermaid:not([data-processed])')
            );
            if (!blocks.length) return;
            try {
                await _ensureMermaid();
            } catch (e) {
                return;
            }
            blocks.forEach(function(block) {
                if (!block.dataset.mermaidSrc) block.dataset.mermaidSrc = block.textContent;
            });
            try {
                await window.mermaid.run({ nodes: blocks, suppressErrors: true });
                blocks.forEach(function(block) { block.classList.remove('mermaid-error'); });
            } catch (e) {
                blocks.forEach(function(block) {
                    if (!block.querySelector('svg')) {
                        block.classList.add('mermaid-error');
                        block.title = '图表语法有误，已保留原始内容';
                    }
                });
            }
        }

        async function refreshMermaidTheme() {
            if (!_rich.mermaidReady || !window.mermaid || !$el.content) return;
            const dark = _isDarkTheme();
            if (dark === _rich.mermaidDark) return;
            const blocks = Array.prototype.slice.call(_el_blocks());
            if (!blocks.length) return;
            _rich.mermaidDark = dark;
            window.mermaid.initialize({
                startOnLoad: false,
                securityLevel: 'strict',
                theme: dark ? 'dark' : 'default',
                fontFamily: 'inherit'
            });
            blocks.forEach(function(block) {
                block.innerHTML = '';
                block.textContent = block.dataset.mermaidSrc || '';
                block.removeAttribute('data-processed');
            });
            await _renderMermaid($el.content);
        }

        function _el_blocks() {
            return $el.content ? $el.content.querySelectorAll('pre.mermaid[data-mermaid-src]') : [];
        }

        async function processRichContent() {
            if (_rich.running) { _rich.again = true; return; }
            _rich.running = true;
            try {
                const container = $el.content;
                if (container) {
                    await _renderMath(container);
                    await _renderMermaid(container);
                }
            } finally {
                _rich.running = false;
                if (_rich.again) {
                    _rich.again = false;
                    setTimeout(processRichContent, 0);
                }
            }
        }
