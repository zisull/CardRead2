// 主题与排版应用、代码块高亮、背景图、加载遮罩（由 reader.js 拆分）

        function _applyThemeVars(theme) {
            const result = applyThemeVars(theme);
            const r = document.documentElement.style;
            const dark = result.dark;

            const btnNormal = dark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.06)';
            const btnHover = dark ? 'rgba(255,255,255,0.14)' : 'rgba(0,0,0,0.12)';
            r.setProperty('--btn-normal', btnNormal);
            r.setProperty('--btn-hover', btnHover);
            r.setProperty('--scroll-thumb', dark ? 'rgba(255,255,255,0.12)' : 'rgba(0,0,0,0.15)');
            r.setProperty('--panel-shadow', dark ? 'rgba(0,0,0,0.5)' : 'rgba(0,0,0,0.15)');

            if (typeof readerSettings !== 'undefined' && readerSettings) {
                applyBackgroundImage(readerSettings);
            } else {
                document.body.style.background = '';
                var card = document.querySelector('.card');
                if (card) card.style.background = '';
            }
            if (typeof refreshMermaidTheme === 'function') refreshMermaidTheme();
        }

        async function loadTheme() {
            try {
                const theme = await api().get_current_theme();
                _applyThemeVars(theme);
                updateThemeToggleIcon();
            } catch (e) {}
        }


        function applyThemeDirect(colors) {
            const bg = colors.bg || '#0c0c14';
            const fg = colors.fg || '#e0d8f0';
            const accent = colors.accent || '#ff6ec7';
            const tip = colors.tip || '#8880a0';
            const font_color = colors.font_color || fg;
            const dark = isDarkColor(bg);
            const secondary = dark ? lightenColor(bg, 0.06) : darkenColor(bg, 0.03);
            _applyThemeVars({
                bg, fg, accent, tip, font_color, secondary,
                card_bg: dark ? lightenColor(bg, 0.04) : darkenColor(bg, 0.01),
                border: dark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.1)',
            });
        }

        function updateThemeToggleIcon() {
            const bg = getComputedStyle(document.documentElement).getPropertyValue('--bg').trim();
            const el = document.getElementById('themeToggle');
            if (!el) return;
            if (isDarkColor(bg)) {
                el.innerHTML = '<svg viewBox="0 0 24 24"><path d="M21 12.79A9 9 0 0 1 11.21 3a7 7 0 1 0 9.79 9.79z"/></svg>';
            } else {
                el.innerHTML = '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3" stroke-width="2" stroke-linecap="round"/><line x1="12" y1="21" x2="12" y2="23" stroke-width="2" stroke-linecap="round"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64" stroke-width="2" stroke-linecap="round"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78" stroke-width="2" stroke-linecap="round"/><line x1="1" y1="12" x2="3" y2="12" stroke-width="2" stroke-linecap="round"/><line x1="21" y1="12" x2="23" y2="12" stroke-width="2" stroke-linecap="round"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36" stroke-width="2" stroke-linecap="round"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22" stroke-width="2" stroke-linecap="round"/></svg>';
            }
        }

        async function toggleDarkLight() {
            try {
                const next = await api().get_next_theme_name();
                const theme = await api().set_theme(next);
                if (theme && theme.bg) {
                    _applyThemeVars(theme);
                    updateThemeToggleIcon();
                    applyBackgroundImage(readerSettings);
                }
            } catch (e) {}
        }

        let _cachedAnchors = null;
        let _cachedAnchorTops = null;
        let _cachedLineHeight = 0;
        let _sectionMarks = null;

        function invalidateCache() {
            _cachedAnchors = null;
            _cachedAnchorTops = null;
            _cachedLineHeight = 0;
            _sectionMarks = null;
            _chapterBounds = null;
            _tocPreviewsLoaded = false;
        }

        function appendAnchorsFrom(container) {
            if (_cachedAnchors) {
                const newAnchors = container.querySelectorAll('.ch-anchor');
                newAnchors.forEach(a => _cachedAnchors.push(a));
            }
            _cachedAnchorTops = null;
        }

        function getAnchors() {
            if (!_cachedAnchors) {
                _cachedAnchors = Array.from($el.content.querySelectorAll('.ch-anchor'));
            }
            return _cachedAnchors;
        }

        function getAnchorTops() {
            if (!_cachedAnchorTops) {
                _cachedAnchorTops = getAnchors().map(a => a.offsetTop);
            }
            return _cachedAnchorTops;
        }

        function getCachedLineHeight() {
            if (!_cachedLineHeight) {
                _cachedLineHeight = parseFloat(getComputedStyle($el.content).lineHeight) || 24;
            }
            return _cachedLineHeight;
        }

        let isResizing = false;

        function addCopyBtn(pre, codeEl) {
            if (pre.querySelector('.code-copy-btn')) return;
            const btn = document.createElement('button');
            btn.className = 'code-copy-btn';
            btn.textContent = '复制';
            btn.onclick = function(e) {
                e.stopPropagation();
                copyToClipboard(codeEl.textContent);
                btn.textContent = '已复制';
                btn.classList.add('copied');
                setTimeout(() => { btn.textContent = '复制'; btn.classList.remove('copied'); }, 1500);
            };
            pre.appendChild(btn);
        }

        function highlightBlock(block) {
            if (block.classList.contains('hljs') || typeof hljs === 'undefined') return;
            try {
                if (block.className && block.className.includes('language-')) {
                    hljs.highlightElement(block);
                } else {
                    block.classList.add('language-python');
                    hljs.highlightElement(block);
                }
            } catch (e) {}
        }

        function processCodeBlocks() {
            const blocks = $el.content.querySelectorAll('pre code');
            blocks.forEach(block => {
                const pre = block.parentElement;
                if (pre && pre.tagName === 'PRE') {
                    addCopyBtn(pre, block);
                    highlightBlock(block);
                }
            });
        }

        function forceOpenDetails() {
            $el.content.querySelectorAll('details').forEach(function(d) {
                d.setAttribute('open', '');
            });
        }

        function applyBackgroundImage(settings) {
            const img = (settings && (settings.reader_bg_image || settings.background_image)) || '';
            const opacity = settings ? (settings.reader_bg_opacity ?? settings.background_opacity) : null;
            if (img) {
                api().get_image_data_url(img).then(function(dataUrl) {
                    if (dataUrl) {
                        const cs = getComputedStyle(document.documentElement);
                        const bgHex = cs.getPropertyValue('--bg').trim();
                        document.body.style.background = bgHex + ' url(' + dataUrl + ') center/cover no-repeat fixed';
                        const card = document.querySelector('.card');
                        if (card) {
                            const r = parseInt(bgHex.replace('#','').substring(0,2), 16) || 12;
                            const g = parseInt(bgHex.replace('#','').substring(2,4), 16) || 12;
                            const b = parseInt(bgHex.replace('#','').substring(4,6), 16) || 20;
                            const op = (opacity != null) ? (1 - opacity) : 0.85;
                            card.style.background = 'rgba(' + r + ',' + g + ',' + b + ',' + op + ')';
                        }
                    } else {
                        document.body.style.background = '';
                        const card = document.querySelector('.card');
                        if (card) card.style.background = '';
                    }
                }).catch(function() {
                    document.body.style.background = '';
                    const card = document.querySelector('.card');
                    if (card) card.style.background = '';
                });
            } else {
                document.body.style.background = '';
                const card = document.querySelector('.card');
                if (card) card.style.background = '';
            }
        }

        function showLoading() {
            const el = document.getElementById('loadingOverlay');
            if (el) el.classList.remove('hidden');
        }
        function hideLoading() {
            const el = document.getElementById('loadingOverlay');
            if (el) el.classList.add('hidden');
        }
        function updateLoadingProgress(text, pct) {
            const t = document.getElementById('loadingText');
            const b = document.getElementById('loadingBar');
            if (t) t.textContent = text;
            if (b) b.style.width = (pct || 0) + '%';
        }

