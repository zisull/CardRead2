// 目录渲染与过滤、章节信息、进度更新、翻页动画（由 reader.js 拆分）

        let _tocEntries = [];
        let _tocRenderKey = '';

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
            const totalText = isPdfMode
                ? ((pdfOutline.length || pdfPageCount) + (pdfOutline.length ? '项' : '页'))
                : (isPagedMode ? (pagedPageCount + '页') : (chapters.length + '章'));
            document.getElementById('tocCount').textContent = query
                ? (visibleCount + '项')
                : totalText;
        }

        function buildTocEntries() {
            const entries = [];
            for (let i = 0; i < chapters.length; i++) {
                const ch = chapters[i] || {};
                entries.push({
                    chapter: i,
                    level: ch.level || 1,
                    title: ch.title || ('第' + (i + 1) + '章'),
                    preview: ch.preview || '',
                    anchor: '',
                    isChapter: true,
                });
                const headings = ch.headings || [];
                for (let j = 0; j < headings.length; j++) {
                    const h = headings[j];
                    entries.push({
                        chapter: i,
                        level: h.level || 2,
                        title: h.title || '',
                        preview: '',
                        anchor: h.anchor || '',
                        isChapter: false,
                    });
                }
            }
            return entries;
        }

        function renderToc(force) {
            if (isPdfMode) { renderPdfToc(force); return; }
            if (isPagedMode) { renderPagedToc(force); return; }
            const el = document.getElementById('tocList');
            if (!el) return;
            document.getElementById('tocCount').textContent = chapters.length + '章';
            const entries = buildTocEntries();
            const key = entries.length + ':' + chapters.length;
            if (force || key !== _tocRenderKey || el.children.length !== entries.length) {
                _tocEntries = entries;
                _tocRenderKey = key;
                el.innerHTML = entries.map((entry, idx) => {
                    const lvl = Math.max(1, Math.min(6, entry.level || 1));
                    const cls = 'toc-item toc-level-' + lvl + (entry.isChapter ? '' : ' toc-sub');
                    const handler = entry.isChapter
                        ? 'gotoChapter(' + entry.chapter + ')'
                        : 'gotoHeading(' + entry.chapter + ',\'' + entry.anchor + '\')';
                    return '<div class="' + cls + '" data-toc-idx="' + idx + '" onclick="' + handler + '">' +
                        '<div class="toc-ch-title">' + escapeHtml(entry.title) + '</div>' +
                        (entry.preview ? '<div class="toc-ch-preview">' + escapeHtml(entry.preview) + '</div>' : '') +
                        '</div>';
                }).join('');
            } else {
                _tocEntries = entries;
            }
            updateTocActive();
        }

        function updateTocActive() {
            const el = document.getElementById('tocList');
            if (!el || !_tocEntries.length) return;
            const items = el.children;
            for (let i = 0; i < items.length && i < _tocEntries.length; i++) {
                const entry = _tocEntries[i];
                items[i].classList.toggle('active', entry.isChapter && entry.chapter === currentChapter);
                items[i].classList.toggle('toc-sec-active',
                    !entry.isChapter && !!currentSectionAnchor && entry.anchor === currentSectionAnchor);
            }
        }

        async function gotoHeading(chapter, anchor) {
            saveLastReadPos();
            await scrollToChapter(chapter);
            const target = document.querySelector('[data-sec="' + anchor + '"]');
            if (target) $el.readerContent.scrollTop = target.offsetTop - 10;
            currentChapter = chapter;
            renderToc();
            updateChapterInfo();
            updateProgress();
            toggleToc();
        }

        function updateChapterInfo() {
            const el = $el.chapterInfo;
            if (isPdfMode) {
                el.textContent = pdfTitleForPage(pdfCurrentPage) || ('第 ' + (pdfCurrentPage + 1) + ' 页');
                return;
            }
            if (isPagedMode) {
                el.textContent = pagedTitleForPage(pagedCurrentPage);
                return;
            }
            const title = chapters[currentChapter] ? chapters[currentChapter].title : '';
            const text = title || ('第' + (currentChapter + 1) + '章');
            el.textContent = text;
        }
        function updateTime() {
            $el.timeInfo.textContent = new Date().toLocaleTimeString('zh-CN', {hour:'2-digit',minute:'2-digit'});
        }
        let _progressSaveTimer = null;
        function updateProgress() {
            if (chapterCount <= 0) {
                if ($el.progressInfo) $el.progressInfo.textContent = '0%';
                return;
            }
            const ratio = getChapterRatio();
            updateHud(ratio);
            if (bookName) {
                const chapterForSave = isPdfMode ? pdfCurrentPage
                    : (isPagedMode ? pagedCurrentPage : currentChapter);
                clearTimeout(_progressSaveTimer);
                _progressSaveTimer = setTimeout(() => {
                    api().update_reading_progress(bookName, chapterForSave, Math.round(ratio * 100000)).catch(() => {});
                }, 500);
            }
        }

        function updateNavButtons() {
            if (isPdfMode) {
                if ($el.prevBtn) $el.prevBtn.disabled = pdfCurrentPage <= 0;
                if ($el.nextBtn) $el.nextBtn.disabled = pdfCurrentPage >= pdfPageCount - 1;
                return;
            }
            if (isPagedMode) {
                if ($el.prevBtn) $el.prevBtn.disabled = pagedCurrentPage <= 0;
                if ($el.nextBtn) $el.nextBtn.disabled = pagedCurrentPage >= pagedPageCount - 1;
                return;
            }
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


