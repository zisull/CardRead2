// 书籍信息加载、分块加载与上下滚动补载（由 reader.js 拆分）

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
                if (displayData.is_pdf || displayData.is_paged) {
                    if (displayData.is_pdf) {
                        isPdfMode = true;
                        pdfPageCount = Math.max(0, parseInt(displayData.page_count, 10) || 0);
                        pdfPageSizes = Array.isArray(displayData.page_sizes) ? displayData.page_sizes : [];
                        pdfOutline = Array.isArray(displayData.outline) ? displayData.outline : [];
                        pdfCurrentPage = Math.max(0, Math.min(pdfPageCount - 1,
                            parseInt(displayData.current_page, 10) || 0));
                        currentChapter = pdfCurrentPage;
                        chapterCount = pdfPageCount;
                    } else {
                        isPagedMode = true;
                        pagedPageCount = Math.max(0, parseInt(displayData.page_count, 10) || 0);
                        pagedPageSizes = Array.isArray(displayData.page_sizes) ? displayData.page_sizes : [];
                        pagedCurrentPage = Math.max(0, Math.min(pagedPageCount - 1,
                            parseInt(displayData.current_page, 10) || 0));
                        currentChapter = pagedCurrentPage;
                        chapterCount = pagedPageCount;
                    }
                    chapters = [];
                    savedPosition = displayData.scroll_percent || 0;
                    if (displayData.settings) readerSettings = displayData.settings;
                    _lastAppliedSettings = {};
                    renderToc();
                    updateNavButtons();
                    applyBackgroundImage(readerSettings);
                    if (isPdfMode) await initPdfReader(displayData);
                    else await initPagedReader(displayData);
                    return;
                }
                currentChapter = displayData.current_chapter;
                chapterCount = displayData.chapter_count;
                chapters = displayData.chapters || [];
                chapterWords = chapters.map(ch => Math.max(0, parseInt(ch.words, 10) || 0));
                totalWords = Math.max(0, parseInt(displayData.total_words, 10) || 0);
                buildWordOffsets();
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
            if (isPdfMode) return pdfPageRatio;
            if (isPagedMode) return pagedPageRatio;
            const c = $el.readerContent;
            if (!_chapterBounds || _chapterBounds.chapter !== currentChapter) {
                const anchor = document.getElementById('ch-' + currentChapter);
                if (!anchor) return 0;
                const nextAnchor = document.getElementById('ch-' + (currentChapter + 1));
                const top = anchor.offsetTop;
                const bottom = nextAnchor ? nextAnchor.offsetTop : c.scrollHeight;
                _chapterBounds = { chapter: currentChapter, top: top, bottom: bottom };
            }
            const chapterHeight = _chapterBounds.bottom - _chapterBounds.top;
            const scrollInChapter = Math.max(0, c.scrollTop - _chapterBounds.top);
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
                processRichContent();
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
                    updateProgress();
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
                    invalidateCache();
                    loadedEnd = r.end;
                    forceOpenDetails();
                    applyReaderSettings();
                    processCodeBlocks();
                    applyAnnotationHighlights();
                    processRichContent();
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
                    invalidateCache();
                    loadedStart = r.start;
                    forceOpenDetails();
                    applyReaderSettings();
                    processCodeBlocks();
                    applyAnnotationHighlights();
                    processRichContent();
                    requestAnimationFrame(() => {
                        c.scrollTop += c.scrollHeight - oldHeight;
                    });
                }
            } catch (e) {}
            isLoadingMore = false;
        }

        function checkLoadMore() {
            if (isPdfMode || isPagedMode || isLoadingMore) return;
            const c = $el.readerContent;
            if (c.scrollTop + c.clientHeight > c.scrollHeight - 1000 && loadedEnd < chapterCount) {
                loadMoreDown();
            }
            if (c.scrollTop < 1000 && loadedStart > 0) {
                loadMoreUp();
            }
        }

