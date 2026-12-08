// 滚动追踪、键盘快捷键、链接与选区分组、章节切换（由 reader.js 拆分）

        function setupScrollTracking() {
            if (isPdfMode) return;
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
                    if (isPdfMode || isPagedMode) { showToast('该格式暂不支持全文检索'); return; }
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
            if (isPdfMode) return;
            $el.content.addEventListener('click', e => {
                if (e.target.tagName === 'IMG' && e.target.closest('.text')) {
                    e.preventDefault();
                    openLightbox(e.target.src, e.target.alt);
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
            if (isPdfMode) { pdfPrevPage(); return; }
            if (currentChapter > 0) scrollToChapter(currentChapter - 1);
        }
        function nextChapter() {
            if (isPdfMode) { pdfNextPage(); return; }
            if (currentChapter < chapterCount - 1) scrollToChapter(currentChapter + 1);
        }
        function gotoChapter(i) {
            saveLastReadPos();
            if (isPdfMode) { pdfGotoPage(i, 0); toggleToc(); return; }
            scrollToChapter(i);
            toggleToc();
        }

