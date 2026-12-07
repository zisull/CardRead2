        let bookName = '';
        let currentChapter = 0;
        let chapterCount = 0;
        let chapters = [];
        let autoReadSpeed = 0;
        let autoReadTimer = null;
        let autoReadBadgeTimer = null;
        let savedPosition = 0;
        let readerSettings = {};
        let isDragging = false;
        let _gestureActive = false;
        document.addEventListener('mousedown', function () { _gestureActive = true; }, true);
        document.addEventListener('mouseup', function () { _gestureActive = false; }, true);
        let shortcutSettings = { scroll_up: 'ArrowUp', scroll_down: 'ArrowDown', scroll_lines: 5, prev_chapter: '', next_chapter: '' };
        let loadedStart = 0;
        let loadedEnd = 0;
        let isLoadingMore = false;
        let _lastReadPos = null;
        // 每次加载的章节数量（向下滚动时加载更多章节的批次大小）
        const CHUNK_SIZE = 20;
        // 自动阅读速度范围
        const MIN_AUTO_READ_SPEED = -20;
        const MAX_AUTO_READ_SPEED = 20;
        // 时间更新间隔（毫秒）
        const TIME_UPDATE_INTERVAL = 60000;

        const $el = {
            content: null,
            readerContent: null,
            bookTitle: null,
            progressInfo: null,
            chapterInfo: null,
            timeInfo: null,
            tocPanel: null,
            bmPanel: null,
            autoReadBadge: null,
            prevBtn: null,
            nextBtn: null,
            bgOverlay: null
        };

        function openLightbox(src) {
            document.getElementById('lbImg').src = src;
            document.getElementById('imgLightbox').classList.add('active');
        }
        function closeLightbox() {
            document.getElementById('imgLightbox').classList.remove('active');
            document.getElementById('lbImg').src = '';
        }

        async function init() {
            $el.content = document.getElementById('contentArea');
            $el.readerContent = document.getElementById('readerContent');
            $el.bookTitle = document.getElementById('bookTitle');
            $el.progressInfo = document.getElementById('progressInfo');
            $el.chapterInfo = document.getElementById('chapterInfo');
            $el.timeInfo = document.getElementById('timeInfo');
            $el.tocPanel = document.getElementById('tocPanel');
            $el.bmPanel = document.getElementById('bmPanel');
            $el.autoReadBadge = document.getElementById('autoReadBadge');
            $el.prevBtn = document.getElementById('prevBtn');
            $el.nextBtn = document.getElementById('nextBtn');
            $el.bgOverlay = document.getElementById('bgOverlay');

            try { bookName = await api().get_current_book_name(); } catch (e) {}
            if (!bookName) { $el.content.textContent = '未指定书籍'; return; }

            await Promise.all([loadTheme(), loadShortcutSettings(), loadBookData()]);
            loadCustomFonts();
            setupScrollTracking();
            setupKeyboard();
            setupContextMenu();
            setupLinkHandler();
            setupDrag();
            setupResize();
            setupSelectionBar();
            _setupAnnoPanel();
            loadAnnotations();
            updateTime();
            setInterval(updateTime, TIME_UPDATE_INTERVAL);
            loadAlwaysOnTopState();
            document.addEventListener('visibilitychange', function() {
                if (!document.hidden) refreshFromMain();
            });
        }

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
        let _cachedLineHeight = 0;

        function invalidateCache() {
            _cachedAnchors = null;
            _cachedLineHeight = 0;
            _tocPreviewsLoaded = false;
        }

        function appendAnchorsFrom(container) {
            if (_cachedAnchors) {
                const newAnchors = container.querySelectorAll('.ch-anchor');
                newAnchors.forEach(a => _cachedAnchors.push(a));
            }
        }

        function getAnchors() {
            if (!_cachedAnchors) {
                _cachedAnchors = Array.from($el.content.querySelectorAll('.ch-anchor'));
            }
            return _cachedAnchors;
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

        async function loadBookData() {
            showLoading();
            updateLoadingProgress('正在获取书籍信息...', 5);
            try {
                let displayData = null;
                let pollDelay = 200;
                for (let i = 0; i < 10; i++) {
                    displayData = await api().get_book_display_data(bookName);
                    if (displayData.success) break;
                    updateLoadingProgress('正在解析书籍...', 5 + Math.min(i * 4, 30));
                    await new Promise(r => setTimeout(r, pollDelay));
                    pollDelay = Math.min(pollDelay * 1.4, 1000);
                }
                if (!displayData || !displayData.success) { $el.content.textContent = (displayData && displayData.error) || '打开失败'; hideLoading(); return; }
                $el.bookTitle.textContent = '📖 ' + (bookName.length > 10 ? bookName.slice(0,10)+'…' : bookName);
                currentChapter = displayData.current_chapter;
                chapterCount = displayData.chapter_count;
                chapters = displayData.chapters;
                savedPosition = displayData.scroll_percent || 0;
                if (displayData.settings) readerSettings = displayData.settings;
                _lastAppliedSettings = {};
                renderToc();
                updateNavButtons();
                applyBackgroundImage(readerSettings);
                updateLoadingProgress('正在生成全文...', 10);
                await initChunkedLoad();
            } catch (e) {
                $el.content.textContent = '加载失败';
                hideLoading();
            }
        }

        function getChapterRatio() {
            const anchor = document.getElementById('ch-' + currentChapter);
            if (!anchor) return 0;
            const c = $el.readerContent;
            const nextAnchor = document.getElementById('ch-' + (currentChapter + 1));
            const chapterBottom = nextAnchor ? nextAnchor.offsetTop : c.scrollHeight;
            const chapterHeight = chapterBottom - anchor.offsetTop;
            const scrollInChapter = Math.max(0, c.scrollTop - anchor.offsetTop);
            return chapterHeight > 0 ? Math.min(1, scrollInChapter / chapterHeight) : 0;
        }

        async function initChunkedLoad() {
            const savedChapter = currentChapter;
            const savedRatio = (savedPosition > 0 && savedPosition <= 100000) ? savedPosition / 100000 : 0;
            const start = Math.max(0, savedChapter - Math.floor(CHUNK_SIZE / 2));
            const count = CHUNK_SIZE;
            updateLoadingProgress('正在加载章节...', 20);
            try {
                const r = await api().get_chapters_range(bookName, start, count);
                if (!r.success) { $el.content.textContent = r.error || '加载失败'; hideLoading(); return; }
                updateLoadingProgress('正在渲染页面...', 90);
                const fragment = document.createRange().createContextualFragment('<div class="full-text">' + r.html + '</div>');
                $el.content.innerHTML = '';
                $el.content.appendChild(fragment);
                $el.content.classList.remove('chapter-fade');
                void $el.content.offsetWidth;
                $el.content.classList.add('chapter-fade');
                loadedStart = r.start;
                loadedEnd = r.end;
                chapterCount = r.total;
                invalidateCache();
                forceOpenDetails();
                applyReaderSettings();
                processCodeBlocks();
                applyAnnotationHighlights();
                updateChapterInfo();
                if (savedChapter > 0 || savedRatio > 0) {
                    updateLoadingProgress('正在恢复阅读位置...', 96);
                    setTimeout(() => {
                        const anchor = document.getElementById('ch-' + savedChapter);
                        if (anchor) {
                            currentChapter = savedChapter;
                            const nextAnchor = document.getElementById('ch-' + (savedChapter + 1));
                            const chapterBottom = nextAnchor ? nextAnchor.offsetTop : $el.readerContent.scrollHeight;
                            const chapterHeight = chapterBottom - anchor.offsetTop;
                            $el.readerContent.scrollTop = anchor.offsetTop + savedRatio * chapterHeight;
                            renderToc();
                            updateChapterInfo();
                        }
                        savedPosition = 0;
                        updateProgress();
                        hideLoading();
                    }, 200);
                } else {
                    hideLoading();
                }
            } catch (e) {
                $el.content.textContent = '加载失败';
                hideLoading();
            }
        }

        async function loadMoreDown() {
            if (isLoadingMore || loadedEnd >= chapterCount) return;
            isLoadingMore = true;
            const start = loadedEnd;
            const count = Math.min(CHUNK_SIZE, chapterCount - start);
            try {
                const r = await api().get_chapters_range(bookName, start, count);
                if (r.success && r.html) {
                    const ft = $el.content.querySelector('.full-text');
                    if (ft) {
                        const wrapper = document.createElement('div');
                        wrapper.innerHTML = '<hr class="ch-sep">' + r.html;
                        appendAnchorsFrom(wrapper);
                        ft.appendChild(wrapper);
                    }
                    loadedEnd = r.end;
                    forceOpenDetails();
                    applyReaderSettings();
                    processCodeBlocks();
                    applyAnnotationHighlights();
                }
            } catch (e) {}
            isLoadingMore = false;
        }

        async function loadMoreUp() {
            if (isLoadingMore || loadedStart <= 0) return;
            isLoadingMore = true;
            const c = $el.readerContent;
            const oldHeight = c.scrollHeight;
            const start = Math.max(0, loadedStart - CHUNK_SIZE);
            const count = loadedStart - start;
            try {
                const r = await api().get_chapters_range(bookName, start, count);
                if (r.success && r.html) {
                    const ft = $el.content.querySelector('.full-text');
                    if (ft) {
                        const fragment = document.createRange().createContextualFragment(r.html + '<hr class="ch-sep">');
                        const wrapper = document.createElement('div');
                        wrapper.appendChild(fragment);
                        appendAnchorsFrom(wrapper);
                        ft.prepend(wrapper);
                    }
                    loadedStart = r.start;
                    forceOpenDetails();
                    applyReaderSettings();
                    processCodeBlocks();
                    applyAnnotationHighlights();
                    requestAnimationFrame(() => {
                        c.scrollTop += c.scrollHeight - oldHeight;
                    });
                }
            } catch (e) {}
            isLoadingMore = false;
        }

        function checkLoadMore() {
            if (isLoadingMore) return;
            const c = $el.readerContent;
            if (c.scrollTop + c.clientHeight > c.scrollHeight - 1000 && loadedEnd < chapterCount) {
                loadMoreDown();
            }
            if (c.scrollTop < 1000 && loadedStart > 0) {
                loadMoreUp();
            }
        }

        async function scrollToChapter(ch, fromTTS) {
            // 手动换章时停止朗读，避免声音还停在上一章
            if (!fromTTS && _ttsActive) stopTTS();
            const anchor = document.getElementById('ch-' + ch);
            if (anchor) {
                $el.readerContent.scrollTop = anchor.offsetTop - 10;
                currentChapter = ch;
                renderToc();
                updateChapterInfo();
            } else if (!isLoadingMore) {
                isLoadingMore = true;
                const start = Math.max(0, ch - Math.floor(CHUNK_SIZE / 2));
                const count = CHUNK_SIZE;
                try {
                    const r = await api().get_chapters_range(bookName, start, count);
                    if (r.success && r.html) {
                        $el.content.innerHTML = '<div class="full-text">' + r.html + '</div>';
                        loadedStart = r.start;
                        loadedEnd = r.end;
                        invalidateCache();
                        forceOpenDetails();
                        applyReaderSettings();
                        processCodeBlocks();
                        applyAnnotationHighlights();
                        const a = document.getElementById('ch-' + ch);
                        if (a) {
                            $el.readerContent.scrollTop = a.offsetTop - 10;
                            currentChapter = ch;
                            renderToc();
                            updateChapterInfo();
                        }
                    }
                } catch (e) {}
                isLoadingMore = false;
            }
        }

        function saveLastReadPos() {
            if (chapterCount <= 0) return;
            const ratio = getChapterRatio();
            _lastReadPos = {
                chapter: currentChapter,
                scrollTop: $el.readerContent.scrollTop,
                ratio: ratio,
                title: chapters[currentChapter] ? chapters[currentChapter].title : ('第' + (currentChapter + 1) + '章')
            };
            updateLastReadBtn();
        }

        async function restoreLastReadPos() {
            if (!_lastReadPos) return;
            const target = _lastReadPos;
            _lastReadPos = null;
            updateLastReadBtn();
            await scrollToChapter(target.chapter);
            const anchor = document.getElementById('ch-' + target.chapter);
            if (anchor) {
                const nextAnchor = document.getElementById('ch-' + (target.chapter + 1));
                const chapterBottom = nextAnchor ? nextAnchor.offsetTop : $el.readerContent.scrollHeight;
                const chapterHeight = chapterBottom - anchor.offsetTop;
                $el.readerContent.scrollTop = anchor.offsetTop + target.ratio * chapterHeight;
                currentChapter = target.chapter;
                renderToc();
                updateChapterInfo();
                updateProgress();
            }
            showToast('已返回: ' + target.title);
        }

        function updateLastReadBtn() {
            const btn = document.getElementById('lastReadBtn');
            if (!btn) return;
            if (_lastReadPos) {
                btn.classList.add('visible');
                const textSpan = btn.querySelector('span:first-child');
                if (textSpan) textSpan.title = '返回: ' + _lastReadPos.title;
            } else {
                btn.classList.remove('visible');
            }
        }

        function dismissLastReadBtn(e) {
            e.stopPropagation();
            _lastReadPos = null;
            updateLastReadBtn();
        }

        function detectCurrentChapter() {
            const anchors = getAnchors();
            if (anchors.length === 0) return;
            const scrollTop = $el.readerContent.scrollTop + 80;
            let lo = 0, hi = anchors.length - 1;
            let detected = 0;
            while (lo <= hi) {
                const mid = (lo + hi) >>> 1;
                if (anchors[mid].offsetTop <= scrollTop) {
                    detected = parseInt(anchors[mid].dataset.chapter);
                    lo = mid + 1;
                } else {
                    hi = mid - 1;
                }
            }
            if (detected !== currentChapter) {
                currentChapter = detected;
                renderToc();
                updateChapterInfo();
            }
        }

        async function loadShortcutSettings() {
            try {
                const sc = await api().get_shortcut_settings();
                if (sc) {
                    shortcutSettings.scroll_up = sc.scroll_up || 'ArrowUp';
                    shortcutSettings.scroll_down = sc.scroll_down || 'ArrowDown';
                    shortcutSettings.scroll_lines = sc.scroll_lines != null ? sc.scroll_lines : 5;
                    shortcutSettings.prev_chapter = sc.prev_chapter || '';
                    shortcutSettings.next_chapter = sc.next_chapter || '';
                }
            } catch (e) {}
        }

        function matchShortcut(e, pattern) {
            if (!pattern) return false;
            const parts = pattern.split('+').map(s => s.trim().toLowerCase());
            const key = e.key.length === 1 ? e.key.toUpperCase().toLowerCase() : e.key.toLowerCase();
            const hasCtrl = parts.includes('ctrl');
            const hasAlt = parts.includes('alt');
            const hasShift = parts.includes('shift');
            const hasMeta = parts.includes('meta');
            const mainKey = parts.find(p => !['ctrl','alt','shift','meta'].includes(p));
            if (hasCtrl !== e.ctrlKey) return false;
            if (hasAlt !== e.altKey) return false;
            if (hasShift !== e.shiftKey) return false;
            if (hasMeta !== e.metaKey) return false;
            if (mainKey && mainKey !== key) return false;
            return true;
        }

        let _lastAppliedSettings = {};
        function applyReaderSettings() {
            const el = $el.content;
            const r = document.documentElement.style;
            const s = readerSettings;
            let needInvalidate = false;
            if (s.font_family && s.font_family !== _lastAppliedSettings.font_family) { el.style.fontFamily = s.font_family; _lastAppliedSettings.font_family = s.font_family; }
            if (s.font_size && s.font_size !== _lastAppliedSettings.font_size) { el.style.fontSize = s.font_size + 'px'; _lastAppliedSettings.font_size = s.font_size; needInvalidate = true; }
            if (s.line_spacing && s.line_spacing !== _lastAppliedSettings.line_spacing) { el.style.lineHeight = s.line_spacing; _lastAppliedSettings.line_spacing = s.line_spacing; needInvalidate = true; }
            if (s.font_color && s.font_color !== _lastAppliedSettings.font_color) {
                el.style.color = s.font_color;
                r.setProperty('--font-color', s.font_color);
                _lastAppliedSettings.font_color = s.font_color;
            }
            const ps = s.paragraph_spacing;
            if (ps != null && ps !== _lastAppliedSettings.paragraph_spacing) { r.setProperty('--p-margin', ps + 'px'); _lastAppliedSettings.paragraph_spacing = ps; }
            const ti = s.text_indent;
            if (ti != null && ti !== _lastAppliedSettings.text_indent) { r.setProperty('--p-indent', ti > 0 ? ti + 'em' : '0'); _lastAppliedSettings.text_indent = ti; }
            if (needInvalidate) invalidateCache();
        }

        function applyTypographyPreview(s) {
            const el = $el.content;
            const r = document.documentElement.style;
            if (s.font_size || s.line_spacing) invalidateCache();
            if (s.font_family) { el.style.fontFamily = s.font_family; readerSettings.font_family = s.font_family; }
            if (s.font_size) { el.style.fontSize = s.font_size + 'px'; readerSettings.font_size = s.font_size; }
            if (s.line_spacing) { el.style.lineHeight = s.line_spacing; readerSettings.line_spacing = s.line_spacing; }
            if (s.font_color) {
                el.style.color = s.font_color;
                r.setProperty('--font-color', s.font_color);
                readerSettings.font_color = s.font_color;
            }
            if (s.paragraph_spacing != null) { r.setProperty('--p-margin', s.paragraph_spacing + 'px'); readerSettings.paragraph_spacing = s.paragraph_spacing; }
            if (s.text_indent != null) { r.setProperty('--p-indent', s.text_indent > 0 ? s.text_indent + 'em' : '0'); readerSettings.text_indent = s.text_indent; }
            if (s.reader_bg_image !== undefined) {
                readerSettings.reader_bg_image = s.reader_bg_image;
            }
            if (s.background_opacity != null || s.reader_bg_opacity != null) {
                readerSettings.reader_bg_opacity = s.reader_bg_opacity ?? s.background_opacity;
            }
            if (s.reader_bg_image !== undefined || s.background_opacity != null || s.reader_bg_opacity != null) {
                applyBackgroundImage(readerSettings);
            }
        }

        function refreshFromMain() {
            api().get_current_theme().then(function(theme) {
                _applyThemeVars(theme);
                updateThemeToggleIcon();
                if (bookName && chapterCount > 0) {
                    return api().get_book_display_data(bookName);
                }
                return null;
            }).then(function(data) {
                if (data && data.settings) {
                    readerSettings = data.settings;
                    applyReaderSettings();
                    applyBackgroundImage(readerSettings);
                }
            }).catch(function() {});
        }

        function loadCustomFonts() {
            api().get_custom_fonts().then(function(fonts) {
                if (!fonts || fonts.length === 0) return;
                let styleEl = document.getElementById('customFontStyles');
                if (!styleEl) {
                    styleEl = document.createElement('style');
                    styleEl.id = 'customFontStyles';
                    document.head.appendChild(styleEl);
                }
                let css = '';
                for (const f of fonts) {
                    css += '@font-face{font-family:"' + f.name + '";src:url("file:///' + f.path.replace(/\\/g, '/') + '");}\n';
                }
                styleEl.textContent = css;
            }).catch(function() {});
        }

        function filterToc() {
            const query = (document.getElementById('tocSearch').value || '').toLowerCase();
            const items = document.getElementById('tocList').children;
            let visibleCount = 0;
            for (let i = 0; i < items.length; i++) {
                const title = items[i].querySelector('.toc-ch-title');
                const text = title ? title.textContent.toLowerCase() : '';
                const match = !query || text.includes(query);
                items[i].style.display = match ? '' : 'none';
                if (match) visibleCount++;
            }
            document.getElementById('tocCount').textContent = visibleCount + '章';
        }

        function renderToc() {
            const el = document.getElementById('tocList');
            document.getElementById('tocCount').textContent = chapters.length + '章';
            const items = el.children;
            if (items.length === chapters.length) {
                for (let i = 0; i < items.length; i++) {
                    const item = items[i];
                    const isActive = i === currentChapter;
                    if (isActive && !item.classList.contains('active')) {
                        item.classList.add('active');
                        if (!item.querySelector('.toc-indicator')) {
                            const ind = document.createElement('div');
                            ind.className = 'toc-indicator';
                            item.prepend(ind);
                        }
                        item.querySelector('.toc-ch-title').style.color = '#fff';
                    } else if (!isActive && item.classList.contains('active')) {
                        item.classList.remove('active');
                        const ind = item.querySelector('.toc-indicator');
                        if (ind) ind.remove();
                        item.querySelector('.toc-ch-title').style.color = '';
                    }
                }
            } else {
                el.innerHTML = chapters.map((ch, i) => {
                    const lvl = (ch.level && ch.level > 1) ? ' toc-level-' + ch.level : '';
                    return '<div class="toc-item' + lvl + ' ' + (i === currentChapter ? 'active' : '') + '" onclick="gotoChapter(' + i + ')">' +
                    (i === currentChapter ? '<div class="toc-indicator"></div>' : '') +
                    '<div class="toc-ch-title">' + escapeHtml(ch.title) + '</div>' +
                    '<div class="toc-ch-preview">' + escapeHtml(ch.preview) + '</div></div>';
                }).join('');
            }
        }

        function updateChapterInfo() {
            const el = $el.chapterInfo;
            const title = chapters[currentChapter] ? chapters[currentChapter].title : '';
            const text = title || ('第' + (currentChapter + 1) + '章');
            el.textContent = text;
        }
        function updateTime() {
            $el.timeInfo.textContent = new Date().toLocaleTimeString('zh-CN', {hour:'2-digit',minute:'2-digit'});
        }
        let _progressSaveTimer = null;
        function updateProgress() {
            if (chapterCount <= 0) { $el.progressInfo.textContent = '0%'; return; }
            const ratio = getChapterRatio();
            const pct = Math.min(100, Math.round(((currentChapter + ratio) / chapterCount) * 100));
            $el.progressInfo.textContent = (currentChapter + 1) + '/' + chapterCount + '章 ' + pct + '%';
            if (bookName) {
                clearTimeout(_progressSaveTimer);
                _progressSaveTimer = setTimeout(() => {
                    api().update_reading_progress(bookName, currentChapter, Math.round(ratio * 100000)).catch(() => {});
                }, 500);
            }
        }

        function updateNavButtons() {
            if ($el.prevBtn) $el.prevBtn.disabled = currentChapter <= 0;
            if ($el.nextBtn) $el.nextBtn.disabled = currentChapter >= chapterCount - 1;
        }

        let _isFlipping = false;

        function showPageFlip(direction) {
            if (_isFlipping) return false;

            const container = $el.readerContent;
            const content = $el.content;
            const pageHeight = container.clientHeight - 40;
            const originScrollTop = container.scrollTop;
            const targetScrollTop = direction === 'down'
                ? originScrollTop + pageHeight
                : originScrollTop - pageHeight;

            if (direction === 'down') {
                if (originScrollTop + container.clientHeight >= container.scrollHeight - 5) return false;
            } else {
                if (originScrollTop <= 5) return false;
            }

            _isFlipping = true;
            const outY = direction === 'down' ? '-14px' : '14px';
            const inY = direction === 'down' ? '14px' : '-14px';

            content.style.transition = 'transform 0.12s cubic-bezier(0.4,0,1,1), opacity 0.12s ease-in';
            content.style.transform = 'translateY(' + outY + ')';
            content.style.opacity = '0.3';

            function onOutEnd(e) {
                if (e.propertyName !== 'transform') return;
                content.removeEventListener('transitionend', onOutEnd);
                container.scrollTop = targetScrollTop;
                content.style.transition = 'none';
                content.style.transform = 'translateY(' + inY + ')';
                content.offsetHeight;
                content.style.transition = 'transform 0.14s cubic-bezier(0,0,0.2,1), opacity 0.14s ease-out';
                content.style.transform = 'translateY(0)';
                content.style.opacity = '1';
                content.addEventListener('transitionend', onInEnd);
            }

            function onInEnd(e) {
                if (e.propertyName !== 'transform') return;
                content.removeEventListener('transitionend', onInEnd);
                content.style.transition = '';
                content.style.transform = '';
                content.style.opacity = '';
                _isFlipping = false;
                detectCurrentChapter();
                updateProgress();
                checkLoadMore();
            }

            content.addEventListener('transitionend', onOutEnd);

            return true;
        }


        function setupScrollTracking() {
            const c = $el.readerContent;
            let ticking = false;
            let _mouseDownX = -1;
            let _mouseDownY = -1;
            c.addEventListener('scroll', () => {
                if (ticking) return;
                ticking = true;
                requestAnimationFrame(() => {
                    ticking = false;
                    if (!_isFlipping) {
                        detectCurrentChapter();
                        updateProgress();
                        checkLoadMore();
                        if (_lastReadPos && _lastReadPos.chapter === currentChapter) {
                            const anchor = document.getElementById('ch-' + currentChapter);
                            if (anchor) {
                                const nextAnchor = document.getElementById('ch-' + (currentChapter + 1));
                                const chapterBottom = nextAnchor ? nextAnchor.offsetTop : c.scrollHeight;
                                const chapterHeight = chapterBottom - anchor.offsetTop;
                                const curRatio = chapterHeight > 0 ? (c.scrollTop - anchor.offsetTop) / chapterHeight : 0;
                                if (Math.abs(curRatio - _lastReadPos.ratio) < 0.05) {
                                    _lastReadPos = null;
                                    updateLastReadBtn();
                                }
                            }
                        }
                    }
                });
            });
            c.addEventListener('wheel', e => {
                if (isDragging || _isFlipping) { e.preventDefault(); return; }
                if (e.ctrlKey && e.altKey) {
                    e.preventDefault();
                    const delta = e.deltaY > 0 ? -1 : 1;
                    const cur = readerSettings.font_size || 14;
                    const next = Math.max(10, Math.min(30, cur + delta));
                    if (next !== cur) {
                        readerSettings.font_size = next;
                        $el.content.style.fontSize = next + 'px';
                        invalidateCache();
                        showToast('字体: ' + next + 'px');
                        try { api().update_settings({ font_size: next }); } catch (ex) {}
                    }
                    return;
                }
                if (e.ctrlKey) {
                    e.preventDefault();
                    adjustAutoReadSpeed(e.deltaY > 0 ? 0.25 : -0.25);
                    return;
                }
            }, {passive: false});
            c.addEventListener('mousedown', e => {
                if (e.button !== 0) return;
                _mouseDownX = e.clientX;
                _mouseDownY = e.clientY;
            });
            c.addEventListener('click', e => {
                if (e.target.closest('button') || e.target.closest('.ctx-menu') || e.target.closest('.side-panel')) return;
                if (_mouseDownX < 0) return;
                const dx = Math.abs(e.clientX - _mouseDownX);
                const dy = Math.abs(e.clientY - _mouseDownY);
                _mouseDownX = -1;
                _mouseDownY = -1;
                if (dx > 5 || dy > 5) return;
                const rect = c.getBoundingClientRect();
                const x = e.clientX - rect.left;
                const w = rect.width;
                const isLeft = x < w * 0.15;
                const isRight = x > w * 0.85;
                if (!isLeft && !isRight) return;
                if (_isFlipping) return;
                e.preventDefault();
                e.stopPropagation();
                if (isLeft) {
                    if (c.scrollTop <= 5) prevChapter();
                    else showPageFlip('up');
                } else {
                    if (c.scrollTop + c.clientHeight >= c.scrollHeight - 5) nextChapter();
                    else showPageFlip('down');
                }
            });
        }

        function setupKeyboard() {
            document.addEventListener('keydown', e => {
                if (!bookName) return;
                if (e.key === 'Escape') {
                    closeLightbox();
                    stopAutoReading();
                    $el.tocPanel.classList.remove('active');
                    $el.bmPanel.classList.remove('active');
                    document.getElementById('ctxMenu').classList.remove('active');
                    if (document.getElementById('searchBar').classList.contains('active')) {
                        closeSearch();
                    }
                    return;
                }
                if ((e.ctrlKey || e.metaKey) && e.key === 'f') {
                    e.preventDefault();
                    toggleSearch();
                    return;
                }

                const sc = shortcutSettings;
                const lines = sc.scroll_lines || 5;

                if (matchShortcut(e, sc.prev_chapter)) { e.preventDefault(); prevChapter(); return; }
                if (matchShortcut(e, sc.next_chapter)) { e.preventDefault(); nextChapter(); return; }

                if (e.key === 'PageUp' || e.key === 'ArrowLeft') {
                    e.preventDefault();
                    const c = $el.readerContent;
                    if (c.scrollTop <= 5) { prevChapter(); }
                    else { showPageFlip('up'); }
                    return;
                }
                if (e.key === 'PageDown' || e.key === 'ArrowRight' || e.key === ' ') {
                    e.preventDefault();
                    const c = $el.readerContent;
                    if (c.scrollTop + c.clientHeight >= c.scrollHeight - 5) { nextChapter(); }
                    else { showPageFlip('down'); }
                    return;
                }

                if (matchShortcut(e, sc.scroll_up)) {
                    e.preventDefault();
                    const c = $el.readerContent;
                    if (c.scrollTop <= 5) { prevChapter(); }
                    else { scrollLines(-lines); }
                    return;
                }
                if (matchShortcut(e, sc.scroll_down)) {
                    e.preventDefault();
                    const c = $el.readerContent;
                    if (c.scrollTop + c.clientHeight >= c.scrollHeight - 5) { nextChapter(); }
                    else { scrollLines(lines); }
                    return;
                }

                if (e.key === 'ArrowUp' && e.ctrlKey) {
                    e.preventDefault();
                    adjustAutoReadSpeed(-0.25);
                    return;
                }
                if (e.key === 'ArrowDown' && e.ctrlKey) {
                    e.preventDefault();
                    adjustAutoReadSpeed(0.25);
                    return;
                }

                if (e.key === 'ArrowUp' && !matchShortcut(e, sc.scroll_up)) {
                    e.preventDefault();
                    const c = $el.readerContent;
                    if (c.scrollTop <= 5) { prevChapter(); }
                    else { scrollLines(-5); }
                    return;
                }
                if (e.key === 'ArrowDown' && !matchShortcut(e, sc.scroll_down)) {
                    e.preventDefault();
                    const c = $el.readerContent;
                    if (c.scrollTop + c.clientHeight >= c.scrollHeight - 5) { nextChapter(); }
                    else { scrollLines(5); }
                    return;
                }
            });
        }

        function setupLinkHandler() {
            $el.content.addEventListener('click', e => {
                if (e.target.tagName === 'IMG' && e.target.closest('.text')) {
                    e.preventDefault();
                    openLightbox(e.target.src);
                    return;
                }
                const link = e.target.closest('a');
                if (link && link.href) {
                    e.preventDefault();
                    e.stopPropagation();
                    const href = link.getAttribute('href') || '';
                    if (href.startsWith('#')) {
                        saveLastReadPos();
                        const parts = href.slice(1).split('#');
                        const chId = parts[0];
                        const subAnchor = parts[1] || '';
                        const target = document.getElementById(chId);
                        if (target) {
                            $el.readerContent.scrollTop = target.offsetTop - 10;
                            if (subAnchor) {
                                const sub = document.getElementById(subAnchor) || document.querySelector('[name="' + subAnchor + '"]');
                                if (sub) $el.readerContent.scrollTop = sub.offsetTop - 10;
                            }
                        } else {
                            const m = chId.match(/^ch-(\d+)$/);
                            if (m) scrollToChapter(parseInt(m[1]));
                        }
                    } else if (/\.x?html/i.test(href)) {
                        showToast('内部链接暂不支持跳转');
                    } else {
                        api().open_url_in_browser(link.href);
                    }
                }
            });
        }

        function scrollLines(n) {
            $el.readerContent.scrollTop += n * getCachedLineHeight();
        }

        function prevChapter() {
            if (currentChapter > 0) scrollToChapter(currentChapter - 1);
        }
        function nextChapter() {
            if (currentChapter < chapterCount - 1) scrollToChapter(currentChapter + 1);
        }
        function gotoChapter(i) {
            saveLastReadPos();
            scrollToChapter(i);
            toggleToc();
        }

        function showChapterTip(msg) {
            showToast(msg);
        }

        let _tocPreviewsLoaded = false;
        async function toggleToc() {
            $el.bmPanel.classList.remove('active');
            var _annoP = document.getElementById('annoPanel');
            if (_annoP) _annoP.classList.remove('active');
            $el.tocPanel.classList.toggle('active');
            if (!$el.tocPanel.classList.contains('active')) {
                const searchInput = document.getElementById('tocSearch');
                if (searchInput) { searchInput.value = ''; filterToc(); }
            }
            if ($el.tocPanel.classList.contains('active') && !_tocPreviewsLoaded) {
                _tocPreviewsLoaded = true;
                try {
                    const previews = await api().get_chapter_previews(bookName);
                    if (previews && previews.length === chapters.length) {
                        for (let i = 0; i < chapters.length; i++) {
                            chapters[i].preview = previews[i].preview || '';
                            if (previews[i].level) chapters[i].level = previews[i].level;
                        }
                        document.getElementById('tocList').innerHTML = '';
                        renderToc();
                    }
                } catch (e) {}
            }
        }

        let _bmSortOrder = 'time-desc';
        let _bmRawData = [];

        function toggleBookmarks() {
            $el.tocPanel.classList.remove('active');
            var _annoP = document.getElementById('annoPanel');
            if (_annoP) _annoP.classList.remove('active');
            $el.bmPanel.classList.toggle('active');
            if ($el.bmPanel.classList.contains('active')) {
                renderBookmarks();
            }
        }

        function sortBookmarks() {
            _bmSortOrder = document.getElementById('bmSortSelect').value;
            _renderSortedBookmarks();
        }

        function _renderSortedBookmarks() {
            const list = document.getElementById('bmList');
            const count = document.getElementById('bmCount');
            if (!_bmRawData || _bmRawData.length === 0) {
                count.textContent = '0个';
                document.getElementById('bmToolbar').style.display = 'none';
                list.innerHTML = '<div class="bm-empty"><span class="bm-empty-icon">🔖</span>暂无书签<br>点击上方按钮添加</div>';
                return;
            }
            document.getElementById('bmToolbar').style.display = '';
            count.textContent = _bmRawData.length + '个';

            let sorted = _bmRawData.slice();
            if (_bmSortOrder === 'time-asc') {
                sorted.sort((a, b) => (a.time || '').localeCompare(b.time || ''));
            } else if (_bmSortOrder === 'chapter-asc') {
                sorted.sort((a, b) => a.chapter - b.chapter || a.position - b.position);
            } else {
                sorted.sort((a, b) => (b.time || '').localeCompare(a.time || ''));
            }

            list.innerHTML = sorted.map(bm => {
                const ratio = bm.position != null ? bm.position : 0;
                const pct = Math.round(ratio / 100000 * 100);
                const time = bm.time || '';
                const title = bm.description || ('第' + (bm.chapter + 1) + '章');
                return '<div class="bm-item" data-bm-idx="' + bm._origIdx + '" onclick="jumpToBookmark(' + bm.chapter + ',' + ratio + ')">' +
                    '<input type="checkbox" class="bm-cb" onclick="event.stopPropagation()" data-bm-idx="' + bm._origIdx + '">' +
                    '<div class="bm-title" style="padding-left:18px;">' + escapeHtml(title) + '</div>' +
                    '<div class="bm-meta" style="padding-left:18px;">' +
                    '<span class="bm-pos">📍 ' + pct + '%</span>' +
                    '<span class="bm-time">' + escapeHtml(time) + '</span>' +
                    '</div>' +
                    '<button class="bm-edit" onclick="event.stopPropagation();startEditBookmark(' + bm._origIdx + ',this)" title="编辑">✎</button>' +
                    '<button class="bm-del" onclick="event.stopPropagation();deleteBookmark(' + bm._origIdx + ')" title="删除">✕</button>' +
                    '</div>';
            }).join('');
        }

        async function renderBookmarks() {
            const list = document.getElementById('bmList');
            const count = document.getElementById('bmCount');
            try {
                const marks = await api().get_bookmarks(bookName);
                if (!marks || marks.length === 0) {
                    _bmRawData = [];
                    count.textContent = '0个';
                    document.getElementById('bmToolbar').style.display = 'none';
                    list.innerHTML = '<div class="bm-empty"><span class="bm-empty-icon">🔖</span>暂无书签<br>点击上方按钮添加</div>';
                    return;
                }
                _bmRawData = marks.map((bm, i) => ({ ...bm, _origIdx: i }));
                _renderSortedBookmarks();
            } catch (e) {
                count.textContent = '0个';
                document.getElementById('bmToolbar').style.display = 'none';
                list.innerHTML = '<div class="bm-empty"><span class="bm-empty-icon">⚠</span>加载失败</div>';
            }
        }

        function startEditBookmark(index, btnEl) {
            const item = btnEl.closest('.bm-item');
            const titleEl = item.querySelector('.bm-title');
            const currentText = _bmRawData.find(b => b._origIdx === index);
            const desc = currentText ? (currentText.description || '') : '';
            titleEl.innerHTML = '<input type="text" class="bm-edit-input" value="' + escapeHtml(desc) + '">';
            const input = titleEl.querySelector('input');
            input.focus();
            input.select();
            const save = async () => {
                const newDesc = input.value.trim();
                if (newDesc && newDesc !== desc) {
                    try {
                        const ok = await api().update_bookmark(bookName, index, newDesc);
                        if (ok) {
                            showToast('已更新书签');
                            await renderBookmarks();
                        } else {
                            showToast('更新失败');
                            titleEl.textContent = desc;
                        }
                    } catch (e) { showToast('更新失败'); titleEl.textContent = desc; }
                } else {
                    titleEl.textContent = desc;
                }
            };
            input.addEventListener('blur', save);
            input.addEventListener('keydown', e => {
                if (e.key === 'Enter') { e.preventDefault(); input.blur(); }
                if (e.key === 'Escape') { input.value = desc; input.blur(); }
            });
        }

        function toggleSelectAllBookmarks() {
            const cbs = document.querySelectorAll('#bmList .bm-cb');
            if (!cbs.length) return;
            const allChecked = Array.from(cbs).every(cb => cb.checked);
            cbs.forEach(cb => { cb.checked = !allChecked; cb.style.opacity = '1'; });
        }

        async function batchDeleteBookmarks() {
            const cbs = document.querySelectorAll('#bmList .bm-cb:checked');
            if (!cbs.length) { showToast('请先选择书签'); return; }
            const indices = Array.from(cbs).map(cb => parseInt(cb.dataset.bmIdx)).sort((a, b) => b - a);
            try {
                const ok = await api().remove_bookmarks(bookName, indices);
                if (ok) {
                    showToast('已删除 ' + indices.length + ' 个书签');
                    await renderBookmarks();
                } else {
                    showToast('删除失败');
                }
            } catch (e) { showToast('删除失败'); }
        }

        async function jumpToBookmark(chapter, ratio) {
            saveLastReadPos();
            toggleBookmarks();
            await scrollToChapter(chapter);
            const anchor = document.getElementById('ch-' + chapter);
            if (anchor) {
                // 使用更精确的定位方法
                const nextAnchor = document.getElementById('ch-' + (chapter + 1));
                const chapterBottom = nextAnchor ? nextAnchor.offsetTop : $el.readerContent.scrollHeight;
                const chapterHeight = chapterBottom - anchor.offsetTop;
                
                // 计算目标滚动位置
                const targetScrollTop = anchor.offsetTop + (ratio / 100000) * chapterHeight;
                
                // 使用平滑滚动到目标位置
                $el.readerContent.scrollTo({
                    top: targetScrollTop,
                    behavior: 'instant' // 使用 instant 而不是 smooth，避免动画延迟
                });
                
                currentChapter = chapter;
                renderToc();
                updateChapterInfo();
                updateProgress();
            }
        }

        async function deleteBookmark(index) {
            try {
                const ok = await api().remove_bookmark(bookName, index);
                if (ok) {
                    showToast('已删除书签');
                    renderBookmarks();
                } else {
                    showToast('删除失败');
                }
            } catch (e) { showToast('删除失败'); }
        }

        async function addBookmark() {
            try {
                const ratio = Math.round(getChapterRatio() * 100000);
                const desc = chapters[currentChapter] ? chapters[currentChapter].title : '第' + (currentChapter + 1) + '章';
                const r = await api().add_bookmark(bookName, currentChapter, ratio, desc);
                showToast(r ? '已添加书签' : '添加失败');
                if ($el.bmPanel.classList.contains('active')) {
                    renderBookmarks();
                }
            } catch (e) { showToast('添加失败'); }
        }

        function adjustAutoReadSpeed(delta) {
            let newSpeed;
            if (autoReadSpeed === 0 && delta > 0) {
                newSpeed = 1;
            } else if (autoReadSpeed === 0 && delta < 0) {
                newSpeed = -1;
            } else {
                newSpeed = Math.round((autoReadSpeed + delta) * 100) / 100;
                newSpeed = Math.max(MIN_AUTO_READ_SPEED, Math.min(MAX_AUTO_READ_SPEED, newSpeed));
            }
            if (newSpeed === autoReadSpeed) return;
            autoReadSpeed = newSpeed;
            if (autoReadSpeed === 0) {
                stopAutoReading();
                return;
            }
            const b = $el.autoReadBadge;
            b.classList.add('active');
            const dir = autoReadSpeed > 0 ? '↓' : '↑';
            b.textContent = '🤖 速度:' + autoReadSpeed + ' ' + dir + ' | Esc停止';
            if (autoReadBadgeTimer) clearTimeout(autoReadBadgeTimer);
            autoReadBadgeTimer = setTimeout(() => { b.classList.remove('active'); }, 5000);
            if (!autoReadTimer) {
                let lastTime = 0;
                function tick(now) {
                    if (autoReadSpeed === 0) { autoReadTimer = null; return; }
                    if (now - lastTime >= 25) {
                        lastTime = now;
                        const c = $el.readerContent;
                        const step = autoReadSpeed * 2;
                        if (step < 0) {
                            if (c.scrollTop <= -step) { stopAutoReading(); prevChapter(); return; }
                            c.scrollTop += step;
                        } else {
                            if (c.scrollTop >= c.scrollHeight - c.clientHeight - step) { stopAutoReading(); nextChapter(); return; }
                            c.scrollTop += step;
                        }
                        detectCurrentChapter();
                        updateProgress();
                        checkLoadMore();
                    }
                    autoReadTimer = requestAnimationFrame(tick);
                }
                autoReadTimer = requestAnimationFrame(tick);
            }
        }
        function stopAutoReading() {
            autoReadSpeed = 0;
            if (autoReadBadgeTimer) { clearTimeout(autoReadBadgeTimer); autoReadBadgeTimer = null; }
            $el.autoReadBadge.classList.remove('active');
            if (autoReadTimer) { cancelAnimationFrame(autoReadTimer); autoReadTimer = null; }
        }

        async function minimizeWindow() { try { await api().minimize_window(); } catch (e) {} }
        async function toggleMaximize() {
            try {
                const m = await api().toggle_maximize();
                const btn = document.getElementById('maxBtn');
                if (btn) btn.textContent = m ? '❐' : '□';
            } catch (e) {}
        }
        async function closeReader() {
            if (bookName) { try { await api().close_reader_window(bookName); } catch (e) {} }
        }

        async function toggleAlwaysOnTop() {
            if (!bookName) return;
            try {
                const newState = await api().toggle_reader_always_on_top(bookName);
                const btn = document.getElementById('topBtn');
                if (btn) {
                    if (newState) {
                        btn.classList.add('active');
                        btn.title = '取消置顶';
                        showToast('窗口已置顶');
                    } else {
                        btn.classList.remove('active');
                        btn.title = '置顶窗口';
                        showToast('已取消置顶');
                    }
                }
            } catch (e) {
                showToast('切换置顶失败');
            }
        }

        async function loadAlwaysOnTopState() {
            if (!bookName) return;
            try {
                const isOnTop = await api().get_reader_always_on_top(bookName);
                const btn = document.getElementById('topBtn');
                if (btn && isOnTop) {
                    btn.classList.add('active');
                    btn.title = '取消置顶';
                }
            } catch (e) {}
        }


        window.addEventListener('beforeunload', () => {
            if (bookName) {
                api().save_reader_window_geometry(bookName).catch(() => {});
            }
        });

        function setupDrag() {
            const titleBar = document.getElementById('titleBar');
            let dragging = false, lastX = 0, lastY = 0;
            let _dragThrottle = null, dx = 0, dy = 0;
            let nativeDrag = false;
            let nativeDragDone = true;

            try {
                api().reader_native_window_support(bookName).then(function (s) {
                    nativeDrag = !!(s && s.drag);
                }).catch(function () { nativeDrag = false; });
            } catch (e) { nativeDrag = false; }

            function beginJsDrag(x, y) {
                dragging = true; isDragging = true;
                lastX = x; lastY = y; dx = 0; dy = 0;
            }

            titleBar.addEventListener('mousedown', function (e) {
                if (e.target.closest('.win-btn')) return;
                e.preventDefault();
                isDragging = true;
                if (!nativeDrag) { beginJsDrag(e.screenX, e.screenY); return; }

                const sx = e.screenX, sy = e.screenY;
                let origin = null;
                nativeDragDone = false;
                try {
                    api().get_reader_window_geometry(bookName).then(function (g) { origin = g; }).catch(function () {});
                    api().start_reader_window_drag(bookName).then(function (ok) {
                        nativeDragDone = true;
                        isDragging = false;
                        if (ok) { try { api().save_reader_window_geometry(bookName).catch(function () {}); } catch (e2) {} }
                    }).catch(function () { nativeDragDone = true; isDragging = false; });
                } catch (err) {
                    nativeDrag = false;
                    beginJsDrag(sx, sy);
                    return;
                }
                // 系统没接管时退回逐帧移动
                setTimeout(function () {
                    if (!_gestureActive || dragging || !nativeDragDone) return;
                    api().get_reader_window_geometry(bookName).then(function (pos) {
                        if (!origin || !pos) return;
                        if (Math.abs(pos.x - origin.x) + Math.abs(pos.y - origin.y) < 3) {
                            nativeDrag = false;
                            beginJsDrag(sx, sy);
                        }
                    }).catch(function () {});
                }, 350);
            });

            document.addEventListener('mousemove', e => {
                if (!dragging) return;
                dx += e.screenX - lastX; dy += e.screenY - lastY;
                lastX = e.screenX; lastY = e.screenY;
                if (!_dragThrottle) {
                    _dragThrottle = requestAnimationFrame(() => {
                        if (bookName && (dx || dy)) api().move_reader_window(bookName, dx, dy);
                        dx = 0; dy = 0;
                        _dragThrottle = null;
                    });
                }
            });
            document.addEventListener('mouseup', () => {
                if (dragging) {
                    dragging = false;
                    isDragging = false;
                    if (bookName) {
                        api().finish_reader_window_drag(bookName).catch(function () {});
                        api().save_reader_window_geometry(bookName).catch(function () {});
                    }
                }
                isDragging = false;
            });
        }

        function setupResize() {
            const handle = document.getElementById('resizeHandle');
            let resizing = false, startX = 0, startY = 0, startW = 0, startH = 0;
            let _resizeThrottle = null;
            let nativeResize = false;
            let nativeResizeDone = true;

            try {
                api().reader_native_window_support(bookName).then(function (s) {
                    nativeResize = !!(s && s.resize);
                }).catch(function () { nativeResize = false; });
            } catch (e) { nativeResize = false; }

            function beginJsResize(size, sx, sy) {
                resizing = true; isResizing = true;
                startX = sx; startY = sy;
                startW = (size && size.width) || 500;
                startH = (size && size.height) || 800;
            }

            handle.addEventListener('mousedown', async function (e) {
                e.preventDefault(); e.stopPropagation();
                isResizing = true;
                const sx = e.screenX, sy = e.screenY;
                if (!nativeResize) {
                    const size = await api().get_reader_window_size(bookName);
                    beginJsResize(size, sx, sy);
                    return;
                }
                let origin = null;
                nativeResizeDone = false;
                try {
                    origin = await api().get_reader_window_size(bookName);
                    api().start_reader_window_resize(bookName).then(function (ok) {
                        nativeResizeDone = true;
                        isResizing = false;
                        if (ok) { try { api().save_reader_window_geometry(bookName).catch(function () {}); } catch (e2) {} }
                    }).catch(function () { nativeResizeDone = true; isResizing = false; });
                } catch (err) {
                    nativeResize = false;
                    nativeResizeDone = true;
                    const size = await api().get_reader_window_size(bookName);
                    beginJsResize(size, sx, sy);
                    return;
                }
                setTimeout(function () {
                    if (!_gestureActive || resizing || !nativeResizeDone) return;
                    api().get_reader_window_size(bookName).then(function (now) {
                        if (!origin || !now) return;
                        if (now.width === origin.width && now.height === origin.height) {
                            nativeResize = false;
                            beginJsResize(now, sx, sy);
                        }
                    }).catch(function () {});
                }, 350);
            });

            document.addEventListener('mousemove', e => {
                if (!resizing) return;
                const w = Math.max(300, startW + (e.screenX - startX));
                const h = Math.max(400, startH + (e.screenY - startY));
                clearTimeout(_resizeThrottle);
                _resizeThrottle = setTimeout(() => {
                    api().resize_reader_window(bookName, w, h);
                }, 30);
            });
            document.addEventListener('mouseup', () => {
                if (resizing) {
                    resizing = false;
                    isResizing = false;
                    if (bookName) {
                        api().finish_reader_window_drag(bookName).catch(function () {});
                        api().save_reader_window_geometry(bookName).catch(function () {});
                    }
                }
                isResizing = false;
            });
        }

        let _ctxSelectedText = '';

        function setupContextMenu() {
            const menu = document.getElementById('ctxMenu');
            const content = $el.readerContent;
            content.addEventListener('contextmenu', e => {
                e.preventDefault();
                _ctxSelectedText = window.getSelection().toString().trim();
                const copyItem = document.getElementById('ctxCopy');
                const copySep = document.getElementById('ctxCopySep');
                if (_ctxSelectedText) {
                    copyItem.style.display = '';
                    copySep.style.display = '';
                } else {
                    copyItem.style.display = 'none';
                    copySep.style.display = 'none';
                }
                menu.style.left = Math.min(e.clientX, window.innerWidth - 180) + 'px';
                menu.style.top = Math.min(e.clientY, window.innerHeight - 200) + 'px';
                menu.classList.add('active');
            });
            document.addEventListener('click', e => {
                if (!menu.contains(e.target)) menu.classList.remove('active');
            });
        }

        function ctxAction(action) {
            document.getElementById('ctxMenu').classList.remove('active');
            switch (action) {
                case 'copy':
                    if (_ctxSelectedText) {
                        copyToClipboard(_ctxSelectedText);
                        _ctxSelectedText = '';
                    }
                    break;
                case 'toc': toggleToc(); break;
                case 'bm': toggleBookmarks(); break;
                case 'search': toggleSearch(); break;
                case 'autoread': adjustAutoReadSpeed(0.25); break;
                case 'bookshelf': api().show_bookshelf(); break;
                case 'reset': resetWindowSize(); break;
            }
        }

        function copyToClipboard(text) {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(text).then(() => {
                    showToast('已复制到剪贴板');
                }).catch(() => {
                    fallbackCopy(text);
                });
            } else {
                fallbackCopy(text);
            }
        }

        function fallbackCopy(text) {
            const textarea = document.createElement('textarea');
            textarea.value = text;
            textarea.style.cssText = 'position:fixed;left:-9999px;top:-9999px;opacity:0';
            document.body.appendChild(textarea);
            textarea.select();
            try {
                document.execCommand('copy');
                showToast('已复制到剪贴板');
            } catch (e) {
                showToast('复制失败');
            }
            document.body.removeChild(textarea);
        }

        async function resetWindowSize() {
            try {
                await api().reset_reader_window_geometry(bookName);
                showToast('已重置窗口大小');
            } catch (e) {}
        }

        let _searchMatches = [];
        let _searchIndex = -1;
        let _fullTextResults = [];
        let _searchDebounce = null;

        function toggleSearch() {
            const bar = document.getElementById('searchBar');
            if (bar.classList.contains('active')) {
                closeSearch();
            } else {
                bar.classList.add('active');
                const input = document.getElementById('searchInput');
                input.focus();
                input.select();
            }
        }

        function closeSearch() {
            const bar = document.getElementById('searchBar');
            bar.classList.remove('active');
            clearSearchHighlights();
            document.getElementById('searchInput').value = '';
            document.getElementById('searchCount').textContent = '';
            document.getElementById('searchHint').textContent = '';
            document.getElementById('searchResults').classList.remove('active');
            document.getElementById('searchResults').innerHTML = '';
            _searchMatches = [];
            _searchIndex = -1;
            _fullTextResults = [];
        }

        function clearSearchHighlights() {
            const container = $el.content;
            container.querySelectorAll('.search-highlight').forEach(el => {
                const parent = el.parentNode;
                if (parent) {
                    while (el.firstChild) {
                        parent.insertBefore(el.firstChild, el);
                    }
                    parent.removeChild(el);
                    parent.normalize();
                }
            });
        }

        function doSearch() {
            clearTimeout(_searchDebounce);
            clearSearchHighlights();
            _searchMatches = [];
            _searchIndex = -1;
            _fullTextResults = [];

            const query = document.getElementById('searchInput').value;
            const resultsEl = document.getElementById('searchResults');
            const hintEl = document.getElementById('searchHint');

            if (!query) {
                document.getElementById('searchCount').textContent = '';
                hintEl.textContent = '';
                resultsEl.classList.remove('active');
                resultsEl.innerHTML = '';
                return;
            }

            const isFullText = document.getElementById('searchFullText').checked;
            if (isFullText) {
                hintEl.textContent = '搜索中...';
                document.getElementById('searchCount').textContent = '';
                resultsEl.classList.remove('active');
                resultsEl.innerHTML = '';
                _searchDebounce = setTimeout(() => doFullTextSearch(query), 300);
            } else {
                hintEl.textContent = '';
                resultsEl.classList.remove('active');
                resultsEl.innerHTML = '';
                doLocalSearch(query);
            }
        }

        function doLocalSearch(query) {
            const container = $el.content;
            const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT, null, false);
            const textNodes = [];
            while (walker.nextNode()) {
                textNodes.push(walker.currentNode);
            }

            const lowerQuery = query.toLowerCase();
            textNodes.forEach(node => {
                const text = node.textContent;
                const lowerText = text.toLowerCase();
                let pos = 0;
                const matches = [];
                while (pos < lowerText.length) {
                    const idx = lowerText.indexOf(lowerQuery, pos);
                    if (idx === -1) break;
                    matches.push(idx);
                    pos = idx + 1;
                }
                if (matches.length === 0) return;

                const parent = node.parentNode;
                const frag = document.createDocumentFragment();
                let lastEnd = 0;
                matches.forEach(start => {
                    if (start > lastEnd) {
                        frag.appendChild(document.createTextNode(text.slice(lastEnd, start)));
                    }
                    const mark = document.createElement('span');
                    mark.className = 'search-highlight';
                    mark.textContent = text.slice(start, start + query.length);
                    frag.appendChild(mark);
                    _searchMatches.push(mark);
                    lastEnd = start + query.length;
                });
                if (lastEnd < text.length) {
                    frag.appendChild(document.createTextNode(text.slice(lastEnd)));
                }
                parent.replaceChild(frag, node);
            });

            if (_searchMatches.length > 0) {
                _searchIndex = 0;
                _searchMatches[0].classList.add('current');
                scrollToSearchMatch(0);
            }
            updateSearchCount();
        }

        async function doFullTextSearch(query) {
            const resultsEl = document.getElementById('searchResults');
            const hintEl = document.getElementById('searchHint');
            const countEl = document.getElementById('searchCount');

            try {
                const result = await api().search_in_book(bookName, query, 200);
                if (!result.success) {
                    hintEl.textContent = '搜索失败';
                    return;
                }

                _fullTextResults = result.results || [];
                const total = result.total || 0;

                if (_fullTextResults.length === 0) {
                    hintEl.textContent = '无匹配';
                    countEl.textContent = '';
                    resultsEl.classList.remove('active');
                    resultsEl.innerHTML = '';
                    return;
                }

                const displayCount = _fullTextResults.length;
                const limitedText = total > displayCount ? ` (显示前${displayCount}条)` : '';
                hintEl.textContent = `共${total}处匹配${limitedText}`;
                countEl.textContent = '';

                const escapedQuery = query.replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
                resultsEl.innerHTML = _fullTextResults.map((r, i) => {
                    const ctx = r.context.replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
                    const highlighted = ctx.replace(new RegExp(escapedQuery.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi'), m => '<mark>' + m + '</mark>');
                    const chTitle = chapters[r.chapter] ? chapters[r.chapter].title : '第' + (r.chapter + 1) + '章';
                    return '<div class="search-result-item" onclick="goToSearchResult(' + i + ')">' +
                        '<div class="search-result-chapter">' + escapeHtml(chTitle) + '</div>' +
                        '<div class="search-result-context">' + highlighted + '</div></div>';
                }).join('');
                resultsEl.classList.add('active');
            } catch (e) {
                hintEl.textContent = '搜索失败';
            }
        }

        async function goToSearchResult(index) {
            if (index < 0 || index >= _fullTextResults.length) return;
            saveLastReadPos();
            const r = _fullTextResults[index];
            const ch = r.chapter;
            const pos = r.position;

            document.getElementById('searchResults').classList.remove('active');

            await scrollToChapter(ch);
            const content = $el.content;
            const text = content.textContent;
            const query = document.getElementById('searchInput').value;

            if (query) {
                doLocalSearch(query);
                if (_searchMatches.length > 0) {
                    let bestIndex = 0;
                    let bestDist = Infinity;
                    _searchMatches.forEach((el, i) => {
                        const dist = Math.abs(el.offsetTop - 0);
                        if (dist < bestDist) {
                            bestDist = dist;
                            bestIndex = i;
                        }
                    });
                    _searchMatches.forEach(el => el.classList.remove('current'));
                    _searchIndex = bestIndex;
                    _searchMatches[_searchIndex].classList.add('current');
                    scrollToSearchMatch(_searchIndex);
                    updateSearchCount();
                }
            }
        }

        function updateSearchCount() {
            const el = document.getElementById('searchCount');
            const isFullText = document.getElementById('searchFullText').checked;
            if (isFullText) return;
            if (_searchMatches.length === 0) {
                el.textContent = document.getElementById('searchInput').value ? '无匹配' : '';
            } else {
                el.textContent = (_searchIndex + 1) + '/' + _searchMatches.length;
            }
        }

        function scrollToSearchMatch(index) {
            if (index < 0 || index >= _searchMatches.length) return;
            const el = _searchMatches[index];
            const container = $el.readerContent;
            const elTop = el.offsetTop;
            const elBottom = elTop + el.offsetHeight;
            if (elTop < container.scrollTop || elBottom > container.scrollTop + container.clientHeight) {
                container.scrollTop = elTop - container.clientHeight / 3;
            }
        }

        function searchNext() {
            if (_searchMatches.length === 0) return;
            _searchMatches[_searchIndex].classList.remove('current');
            _searchIndex = (_searchIndex + 1) % _searchMatches.length;
            _searchMatches[_searchIndex].classList.add('current');
            scrollToSearchMatch(_searchIndex);
            updateSearchCount();
        }

        function searchPrev() {
            if (_searchMatches.length === 0) return;
            _searchMatches[_searchIndex].classList.remove('current');
            _searchIndex = (_searchIndex - 1 + _searchMatches.length) % _searchMatches.length;
            _searchMatches[_searchIndex].classList.add('current');
            scrollToSearchMatch(_searchIndex);
            updateSearchCount();
        }

        // 暴露给后端 goto_bookmark 调用（后端不再拼接 JS，逻辑留在前端维护）
        window.gotoBookmark = function(chapter, position) {
            setTimeout(function() {
                scrollToChapter(chapter).then(function() {
                    jumpToBookmark(chapter, position);
                });
            }, 100);
        };

        // 暴露给后端 open_search_result 调用：定位到指定章节并尽量滚到关键词处。
        // 窗口刚创建时 init 可能还没跑完，这里自带重试，避免 evaluate_js 早于初始化。
        let _pendingJump = null;
        function _runPendingJump(attempt) {
            const p = _pendingJump;
            if (!p) return;
            if (!bookName || !chapterCount || !$el.readerContent) {
                if (attempt > 60) { _pendingJump = null; return; }
                setTimeout(function() { _runPendingJump(attempt + 1); }, 250);
                return;
            }
            _pendingJump = null;
            const chapter = Math.max(0, Math.min(Number(p.chapter) || 0, chapterCount - 1));
            scrollToChapter(chapter).then(function() {
                setTimeout(function() {
                    const anchor = document.getElementById('ch-' + chapter);
                    const query = String(p.query || '');
                    if (query && anchor) {
                        // 先把光标放到章节开头，再用浏览器原生查找定位；
                        // 直接 window.find 会从上次选区继续，可能命中相邻章节
                        try {
                            const range = document.createRange();
                            range.setStart(anchor, 0);
                            range.collapse(true);
                            const sel = window.getSelection();
                            sel.removeAllRanges();
                            sel.addRange(range);
                            window.find(query, false, false, true, false, false, false);
                        } catch (e) {}
                    } else if (anchor) {
                        $el.readerContent.scrollTop = anchor.offsetTop - 10;
                    }
                    showToast('已定位到检索结果');
                }, 150);
            });
        }
        window.jumpToText = function(payload) {
            if (!payload) return;
            _pendingJump = payload;
            _runPendingJump(0);
        };

        window.addEventListener('pywebviewready', init);

        // ── 划线批注 ──
        // 位置 = 原文 + 该章内第几次出现。选区端点在 DOM 里的字符偏移只在
        // 「本次渲染」内有效，所以存库前换成原文与序号，重新渲染后再按原文找回来。
        let _annotations = [];
        let _selInfo = null;
        let _annoEditingId = null;
        let _pendingSelection = null;

        function _chapterTextNodes(chapter) {
            const anchor = document.getElementById('ch-' + chapter);
            if (!anchor) return null;
            const nodes = [];
            const endAnchor = document.getElementById('ch-' + (chapter + 1));
            let node = anchor.nextSibling;
            while (node && node !== endAnchor) {
                if (node.nodeType === 3) {
                    nodes.push(node);
                } else if (node.nodeType === 1) {
                    const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT, null);
                    let textNode;
                    while ((textNode = walker.nextNode())) nodes.push(textNode);
                }
                node = node.nextSibling;
            }
            return nodes;
        }

        function _chapterPlainText(chapter) {
            const nodes = _chapterTextNodes(chapter);
            if (!nodes) return '';
            return nodes.map(function(n) { return n.textContent; }).join('');
        }

        function _chapterOfNode(node) {
            let chapter = -1;
            const anchors = $el.content.querySelectorAll('.ch-anchor');
            for (let i = 0; i < anchors.length; i++) {
                const anchor = anchors[i];
                if (anchor.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING) {
                    chapter = Number(anchor.dataset.chapter);
                } else {
                    break;
                }
            }
            return chapter;
        }

        function _indexAtPoint(nodes, node, offset) {
            if (node.nodeType !== 3) {
                // 端点落在元素节点上时退化为取其后第一个文本节点开头
                const child = node.childNodes[offset];
                if (!child) return -1;
                const walker = document.createTreeWalker(child, NodeFilter.SHOW_TEXT, null);
                const first = walker.nextNode();
                if (!first) return -1;
                node = first;
                offset = 0;
            }
            let total = 0;
            for (let i = 0; i < nodes.length; i++) {
                if (nodes[i] === node) return total + offset;
                total += nodes[i].textContent.length;
            }
            return -1;
        }

        function _countOccurrences(text, quote, before) {
            let count = 0;
            let idx = text.indexOf(quote);
            while (idx >= 0 && idx < before) {
                count++;
                idx = text.indexOf(quote, idx + 1);
            }
            return count;
        }

        function _findOccurrence(text, quote, occurrence) {
            let idx = -1;
            let from = 0;
            for (let k = 0; k <= occurrence; k++) {
                idx = text.indexOf(quote, from);
                if (idx < 0) return -1;
                from = idx + 1;
            }
            return idx;
        }

        function _clearAnnotationMarks() {
            if (!$el.content) return;
            const marks = Array.prototype.slice.call($el.content.querySelectorAll('mark.anno-mark'));
            // 从内层往外拆：先处理嵌套的 mark，避免父节点先被移除后子节点失联
            for (let i = marks.length - 1; i >= 0; i--) {
                const mark = marks[i];
                if (!mark.parentNode) continue;
                const parent = mark.parentNode;
                while (mark.firstChild) parent.insertBefore(mark.firstChild, mark);
                parent.removeChild(mark);
                parent.normalize();
            }
        }

        function _wrapTextRange(nodes, start, end, anno) {
            const segments = [];
            let pos = 0;
            for (let i = 0; i < nodes.length; i++) {
                const node = nodes[i];
                const len = node.textContent.length;
                const s = Math.max(start, pos);
                const e = Math.min(end, pos + len);
                if (e > s) segments.push({ node: node, start: s - pos, end: e - pos });
                pos += len;
                if (pos >= end) break;
            }
            for (let i = segments.length - 1; i >= 0; i--) {
                const seg = segments[i];
                if (!seg.node.parentNode || seg.end <= seg.start) continue;
                const range = document.createRange();
                range.setStart(seg.node, seg.start);
                range.setEnd(seg.node, seg.end);
                const mark = document.createElement('mark');
                mark.className = 'anno-mark anno-c-' + (anno.color || 'yellow') + (anno.note ? ' has-note' : '');
                mark.dataset.annoId = String(anno.id);
                mark.title = anno.note ? ('批注：' + anno.note) : '点击查看这条划线';
                try { range.surroundContents(mark); } catch (e) {}
            }
        }

        function _applyOneAnnotation(anno) {
            const nodes = _chapterTextNodes(anno.chapter);
            if (!nodes || !nodes.length || !anno.quote) return;
            const text = nodes.map(function(n) { return n.textContent; }).join('');
            const idx = _findOccurrence(text, anno.quote, anno.occurrence || 0);
            if (idx < 0) return;
            _wrapTextRange(nodes, idx, idx + anno.quote.length, anno);
        }

        function applyAnnotationHighlights() {
            if (!$el.content || !loadedEnd) return;
            _clearAnnotationMarks();
            if (!_annotations.length) return;
            _annotations.forEach(function(anno) {
                if (anno.chapter < loadedStart || anno.chapter >= loadedEnd) return;
                try { _applyOneAnnotation(anno); } catch (e) {}
            });
        }

        async function loadAnnotations() {
            if (!bookName) return;
            try {
                _annotations = await api().get_annotations(bookName) || [];
            } catch (e) {
                _annotations = [];
            }
            applyAnnotationHighlights();
            const panel = document.getElementById('annoPanel');
            if (panel && panel.classList.contains('active')) renderAnnotations();
        }

        function _normalizeSelection() {
            const sel = window.getSelection();
            if (!sel || !sel.rangeCount || sel.isCollapsed) return null;
            const range = sel.getRangeAt(0);
            if (!$el.content || !$el.content.contains(range.commonAncestorContainer)) return null;
            const startChapter = _chapterOfNode(range.startContainer);
            const endChapter = _chapterOfNode(range.endContainer);
            // 跨章节的选区不处理：一条批注只能挂在一章上
            if (startChapter < 0 || startChapter !== endChapter) return null;
            const nodes = _chapterTextNodes(startChapter);
            if (!nodes || !nodes.length) return null;
            const startIdx = _indexAtPoint(nodes, range.startContainer, range.startOffset);
            const endIdx = _indexAtPoint(nodes, range.endContainer, range.endOffset);
            if (startIdx < 0 || endIdx < 0 || endIdx <= startIdx) return null;
            const text = nodes.map(function(n) { return n.textContent; }).join('');
            let quote = text.slice(startIdx, endIdx);
            if (!quote.trim()) return null;
            if (quote.trim().length > 2000) return { tooLong: true };
            // 掐掉首尾空白，但保留中间原文（含换行），保证与原书能对上
            const lead = quote.length - quote.replace(/^\s+/, '').length;
            const trail = quote.length - quote.replace(/\s+$/, '').length;
            const begin = startIdx + lead;
            quote = text.slice(begin, endIdx - trail);
            if (!quote) return null;
            return {
                chapter: startChapter,
                quote: quote,
                occurrence: _countOccurrences(text, quote, begin),
                rect: range.getBoundingClientRect()
            };
        }

        function _refreshSelectionBar() {
            const bar = document.getElementById('selBar');
            if (!bar) return;
            const info = _normalizeSelection();
            if (!info || info.tooLong) {
                _selInfo = null;
                bar.classList.remove('active');
                return;
            }
            _selInfo = info;
            bar.classList.add('active');
            const rect = info.rect;
            const width = bar.offsetWidth || 180;
            let left = rect.left + rect.width / 2 - width / 2;
            left = Math.max(8, Math.min(left, window.innerWidth - width - 8));
            let top = rect.top - 44;
            if (top < 40) top = rect.bottom + 8;
            bar.style.left = left + 'px';
            bar.style.top = top + 'px';
        }

        function hideSelectionBar() {
            const bar = document.getElementById('selBar');
            if (bar) bar.classList.remove('active');
        }

        function setupSelectionBar() {
            const bar = document.getElementById('selBar');
            if (!bar || bar.dataset.bound) return;
            bar.dataset.bound = '1';
            // 按住按钮时不破坏选区，否则 mouseup 之后拿不到 range
            bar.addEventListener('mousedown', function(e) { e.preventDefault(); });
            bar.querySelectorAll('button').forEach(function(btn) {
                btn.addEventListener('click', function() {
                    const info = _selInfo;
                    if (!info) return;
                    const act = btn.dataset.act;
                    if (act === 'copy') {
                        copyToClipboard(info.quote);
                        hideSelectionBar();
                    } else if (act === 'highlight') {
                        createAnnotation(info, '', 'yellow');
                    } else if (act === 'note') {
                        openAnnoPop(info, null);
                    }
                });
            });
            document.addEventListener('mouseup', function(e) {
                if (e.target.closest && (e.target.closest('#selBar') || e.target.closest('#annoPop'))) return;
                setTimeout(_refreshSelectionBar, 20);
            });
            document.addEventListener('scroll', hideSelectionBar, true);
            document.addEventListener('keydown', function(e) {
                if (e.key === 'Escape') { hideSelectionBar(); closeAnnoPop(); }
            });
            $el.content.addEventListener('click', function(e) {
                const mark = e.target.closest('mark.anno-mark');
                if (!mark) return;
                const id = Number(mark.dataset.annoId);
                const anno = _annotations.find(function(a) { return a.id === id; });
                if (!anno) return;
                const panel = document.getElementById('annoPanel');
                if (!panel.classList.contains('active')) toggleAnnotations();
                const item = document.querySelector('.anno-item[data-anno-id="' + id + '"]');
                if (item) item.scrollIntoView({ block: 'nearest' });
            });
        }

        async function createAnnotation(info, note, color) {
            try {
                const r = await api().add_annotation(bookName, info.chapter, info.quote,
                    info.occurrence, note || '', color || 'yellow');
                if (!r || !r.success) {
                    showToast((r && r.error) || '保存失败');
                    return false;
                }
                hideSelectionBar();
                await loadAnnotations();
                return true;
            } catch (e) {
                showToast('保存失败');
                return false;
            }
        }

        function openAnnoPop(info, anno) {
            _pendingSelection = info;
            _annoEditingId = anno ? anno.id : null;
            document.getElementById('annoPopTitle').textContent = anno ? '编辑批注' : '写批注';
            const textarea = document.getElementById('annoPopText');
            textarea.value = anno ? (anno.note || '') : '';
            const pop = document.getElementById('annoPop');
            pop.classList.add('active');
            const rect = info && info.rect ? info.rect : { left: 200, right: 460, top: 200, bottom: 220, width: 260 };
            let left = Math.max(8, Math.min(rect.left + rect.width / 2 - 130, window.innerWidth - 276));
            let top = rect.bottom + 10;
            if (top + 190 > window.innerHeight) top = Math.max(8, rect.top - 200);
            pop.style.left = left + 'px';
            pop.style.top = top + 'px';
            hideSelectionBar();
            setTimeout(function() { textarea.focus(); }, 50);
        }

        function closeAnnoPop() {
            const pop = document.getElementById('annoPop');
            if (pop) pop.classList.remove('active');
            _pendingSelection = null;
            _annoEditingId = null;
        }

        async function saveAnnoNote() {
            const note = document.getElementById('annoPopText').value.trim();
            if (_annoEditingId != null) {
                try {
                    const r = await api().update_annotation(_annoEditingId, note, null);
                    if (r && r.success) {
                        closeAnnoPop();
                        await loadAnnotations();
                        renderAnnotations();
                        showToast('批注已更新');
                    } else {
                        showToast((r && r.error) || '保存失败');
                    }
                } catch (e) { showToast('保存失败'); }
                return;
            }
            if (!_pendingSelection) { closeAnnoPop(); return; }
            const ok = await createAnnotation(_pendingSelection, note);
            if (ok) {
                closeAnnoPop();
                showToast(note ? '已添加批注' : '已划线');
            }
        }

        function toggleAnnotations() {
            $el.tocPanel.classList.remove('active');
            $el.bmPanel.classList.remove('active');
            const panel = document.getElementById('annoPanel');
            panel.classList.toggle('active');
            if (panel.classList.contains('active')) renderAnnotations();
        }

        function renderAnnotations() {
            const list = document.getElementById('annoList');
            if (!list) return;
            document.getElementById('annoCount').textContent = _annotations.length + '条';
            if (!_annotations.length) {
                list.innerHTML = '<div class="anno-empty">还没有划线<br>选中正文文字即可划线或写批注</div>';
                return;
            }
            list.innerHTML = _annotations.map(function(anno) {
                const chapter = chapters[anno.chapter];
                const title = chapter && chapter.title ? chapter.title : ('第' + (anno.chapter + 1) + '章');
                return '<div class="anno-item" data-anno-id="' + anno.id + '">' +
                    '<div class="anno-quote">' + escapeHtml(anno.quote) + '</div>' +
                    (anno.note ? '<div class="anno-note">' + escapeHtml(anno.note) + '</div>' : '') +
                    '<div class="anno-meta"><span>' + escapeHtml(title) + '</span><span class="spacer"></span>' +
                    '<span class="anno-act" data-act="note">编辑</span>' +
                    '<span class="anno-act danger" data-act="del">删除</span></div></div>';
            }).join('');
        }

        async function jumpToAnnotation(anno) {
            if (!anno) return;
            await scrollToChapter(anno.chapter);
            setTimeout(function() {
                const mark = $el.content.querySelector('mark[data-anno-id="' + anno.id + '"]');
                if (mark) {
                    mark.scrollIntoView({ block: 'center' });
                    mark.classList.add('anno-flash');
                    setTimeout(function() { mark.classList.remove('anno-flash'); }, 1200);
                } else {
                    showToast('这段文字在当前版本里找不到了');
                }
            }, 150);
        }

        async function deleteAnnotation(id) {
            try {
                const r = await api().remove_annotation(id);
                if (r && r.success) {
                    await loadAnnotations();
                    renderAnnotations();
                    showToast('已删除');
                } else {
                    showToast((r && r.error) || '删除失败');
                }
            } catch (e) { showToast('删除失败'); }
        }

        async function exportAnnotations() {
            try {
                const r = await api().export_annotations(bookName);
                showToast(r && r.success ? ('已导出：' + r.path) : ((r && r.error) || '导出失败'));
            } catch (e) { showToast('导出失败'); }
        }

        function _setupAnnoPanel() {
            const list = document.getElementById('annoList');
            if (!list || list.dataset.bound) return;
            list.dataset.bound = '1';
            list.addEventListener('click', function(e) {
                const item = e.target.closest('.anno-item');
                if (!item) return;
                const id = Number(item.dataset.annoId);
                const anno = _annotations.find(function(a) { return a.id === id; });
                if (!anno) return;
                const act = e.target.dataset.act;
                if (act === 'del') {
                    e.stopPropagation();
                    deleteAnnotation(id);
                } else if (act === 'note') {
                    e.stopPropagation();
                    openAnnoPop({ rect: item.getBoundingClientRect() }, anno);
                } else {
                    jumpToAnnotation(anno);
                }
            });
        }

        // ── 朗读（小米 MiMo TTS） ──
        // 按「段落 → 句段」两级排队：后端把段落切成 ≤120 字的片段并缓存 WAV，
        // 前端逐段播放，播完自动续下一段/下一章，并提前预取下一段。
        let _ttsActive = false;
        let _ttsToken = 0;
        let _ttsBlocks = [];
        let _ttsIndex = 0;
        let _ttsAudio = null;
        let _ttsPrefetch = new Map();

        function _ttsFileUrl(path) {
            const normalized = String(path || '').replace(/\\/g, '/');
            return normalized.charAt(0) === '/' ? 'file://' + encodeURI(normalized)
                                                : 'file:///' + encodeURI(normalized);
        }

        function _ttsAudioEl() {
            if (!_ttsAudio) {
                _ttsAudio = new Audio();
                _ttsAudio.preload = 'auto';
            }
            return _ttsAudio;
        }

        function _chapterBlocks(chapter) {
            const anchor = document.getElementById('ch-' + chapter);
            if (!anchor) return [];
            const endAnchor = document.getElementById('ch-' + (chapter + 1));
            const blocks = [];
            const push = function(el) {
                if (el.closest('pre')) return;
                const text = (el.textContent || '').replace(/\s+/g, ' ').trim();
                if (text) blocks.push({ el: el, text: text });
            };
            let node = anchor.nextSibling;
            while (node && node !== endAnchor) {
                if (node.nodeType === 1) {
                    if (node.matches('p, li, blockquote, h2, h3, h4')) {
                        push(node);
                    } else {
                        const inner = node.querySelectorAll('p, li, blockquote, h2, h3, h4');
                        if (inner.length) {
                            inner.forEach(push);
                        } else {
                            push(node);
                        }
                    }
                }
                node = node.nextSibling;
            }
            return blocks;
        }

        function _setTtsBadge(text, active) {
            const badge = document.getElementById('ttsBadge');
            const label = document.getElementById('ttsBadgeText');
            if (!badge) return;
            if (label && text) label.textContent = text;
            badge.classList.toggle('active', !!active);
            const btn = document.getElementById('ttsBtn');
            if (btn) btn.classList.toggle('active', !!active);
        }

        function _clearTtsHighlight() {
            $el.content.querySelectorAll('.tts-current').forEach(function(el) {
                el.classList.remove('tts-current');
            });
        }

        function _releaseSegment(seg) {
            // 音频不常驻：这段播完就让后端删掉，下次重听重新合成
            if (!seg || !seg.path) return;
            try {
                if (api() && api().tts_release) api().tts_release(seg.path);
            } catch (e) {}
        }

        function stopTTS() {
            _ttsActive = false;
            _ttsToken++;
            _ttsPrefetch.clear();
            const audio = _ttsAudioEl();
            try { audio.pause(); } catch (e) {}
            audio.removeAttribute('src');
            try {
                if (api() && api().tts_release_all) api().tts_release_all();
            } catch (e) {}
            _clearTtsHighlight();
            _setTtsBadge('', false);
        }
        function _ttsStop() { stopTTS(); }

        function toggleTTS() {
            if (_ttsActive) { stopTTS(); return; }
            startTTS();
        }

        function _firstVisibleBlockIndex(blocks) {
            // 从「当前看得见的第一段」开始读：以视口顶部稍下的锚线为准，
            // 优先选跨过锚线的那段；若可见段都很窄（都止于锚线之上），退回第一个可见段
            if (!blocks.length) return 0;
            const vh = window.innerHeight || document.documentElement.clientHeight || 800;
            const anchor = Math.min(120, vh * 0.2);
            let firstVisible = -1;
            for (let i = 0; i < blocks.length; i++) {
                const el = blocks[i].el;
                if (!el || !el.getBoundingClientRect) continue;
                const rect = el.getBoundingClientRect();
                if (rect.bottom <= 0) continue;
                if (firstVisible < 0 && rect.top < vh) firstVisible = i;
                // 必须在视口内且跨过锚线：否则会选到屏幕下方还没出现的段
                if (rect.bottom > anchor && rect.top < vh) return i;
            }
            if (firstVisible >= 0) return firstVisible;
            // 全都滚到视口上方（章末附近）：退到最后一个仍可见的段
            for (let i = blocks.length - 1; i >= 0; i--) {
                const el = blocks[i].el;
                if (!el || !el.getBoundingClientRect) continue;
                if (el.getBoundingClientRect().top < vh) return i;
            }
            return 0;
        }

        async function startTTS() {
            _ttsToken++;
            const token = _ttsToken;
            _ttsActive = true;
            _ttsPrefetch.clear();
            _ttsBlocks = _chapterBlocks(currentChapter);
            if (!_ttsBlocks.length) {
                showToast('本章没有可朗读的文字');
                stopTTS();
                return;
            }
            _setTtsBadge('🔊 准备朗读…', true);
            _ttsIndex = _firstVisibleBlockIndex(_ttsBlocks);
            if (_ttsIndex > 0) showToast('从当前可见段落开始朗读');
            await _playBlock(token);
        }

        function _prefetchBlock(index) {
            if (index < 0 || index >= _ttsBlocks.length || _ttsPrefetch.has(index)) return;
            const block = _ttsBlocks[index];
            if (!block) return;
            const task = api().tts_synthesize(block.text).catch(function() { return null; });
            _ttsPrefetch.set(index, task);
        }

        async function _playBlock(token) {
            if (token !== _ttsToken) return;
            if (_ttsIndex >= _ttsBlocks.length) {
                // 本章读完：按设置自动续下一章
                if (currentChapter + 1 >= chapterCount) {
                    showToast('已经读完最后一章');
                    stopTTS();
                    return;
                }
                await scrollToChapter(currentChapter + 1, true);
                if (token !== _ttsToken) return;
                _ttsBlocks = _chapterBlocks(currentChapter);
                _ttsPrefetch.clear();
                _ttsIndex = 0;
                if (!_ttsBlocks.length) { _playBlock(token); return; }
            }
            const block = _ttsBlocks[_ttsIndex];
            _clearTtsHighlight();
            if (block.el) {
                block.el.classList.add('tts-current');
                block.el.scrollIntoView({ block: 'center', behavior: 'smooth' });
            }
            _setTtsBadge('🔊 朗读中…', true);

            let result = null;
            try {
                const task = _ttsPrefetch.get(_ttsIndex);
                _ttsPrefetch.delete(_ttsIndex);
                result = task ? await task : await api().tts_synthesize(block.text);
            } catch (e) {
                result = null;
            }
            if (token !== _ttsToken) return;
            if (!result || !result.success) {
                showToast((result && result.error) || '朗读失败');
                stopTTS();
                return;
            }
            _prefetchBlock(_ttsIndex + 1);
            _playSegments(token, result.segments || [], 0);
        }

        function _playSegments(token, segments, index) {
            if (token !== _ttsToken) return;
            if (index >= segments.length) {
                _ttsIndex++;
                _playBlock(token);
                return;
            }
            const audio = _ttsAudioEl();
            const seg = segments[index] || {};
            audio.onended = function() {
                _releaseSegment(seg);
                _playSegments(token, segments, index + 1);
            };
            audio.onerror = function() {
                if (token !== _ttsToken) return;
                const code = audio.error ? audio.error.code : 0;
                showToast('音频播放失败（' + code + '），已停止朗读');
                stopTTS();
            };
            // 后端给的是回环 http 地址（WebView2 不认 file://），老逻辑兜底
            audio.src = seg.url || _ttsFileUrl(seg.path);
            const played = audio.play();
            if (played && played.catch) {
                played.catch(function() {
                    if (token !== _ttsToken) return;
                    showToast('播放被系统拒绝，请点击页面后重试');
                    stopTTS();
                });
            }
        }

        document.addEventListener('keydown', function(e) {
            if (e.key === 'Escape' && _ttsActive) stopTTS();
        });
