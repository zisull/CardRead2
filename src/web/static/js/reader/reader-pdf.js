// PDF 连续页面阅读：惰性渲染、前后预取、页码进度与大纲目录
//
// 仍是经典脚本，顶层函数供其它 reader-*.js 直接调用；不重排 PDF 文本，
// 页面由后端 pypdfium2 渲染成 PNG，经本地 media_server 以 URL 形式加载。

        function pdfPageTop(el) {
            const c = $el.readerContent;
            return el.getBoundingClientRect().top - c.getBoundingClientRect().top + c.scrollTop;
        }

        function pdfTitleForPage(page) {
            if (!pdfOutline.length) return '';
            let bestTitle = '';
            let bestPage = -1;
            for (let i = 0; i < pdfOutline.length; i++) {
                const entry = pdfOutline[i];
                if (entry.page <= page && entry.page >= bestPage) {
                    bestPage = entry.page;
                    bestTitle = entry.title || '';
                }
            }
            return bestTitle;
        }

        async function initPdfReader(data) {
            document.body.classList.add('pdf-mode');
            $el.content.classList.add('pdf-content');
            pdfPageCount = Math.max(0, parseInt(data.page_count, 10) || 0);
            pdfPageSizes = Array.isArray(data.page_sizes) ? data.page_sizes : [];
            pdfOutline = Array.isArray(data.outline) ? data.outline : [];
            pdfCurrentPage = Math.max(0, Math.min(pdfPageCount - 1,
                parseInt(data.current_page, 10) || 0));
            const savedRatio = Math.max(0, Math.min(1,
                (parseInt(data.scroll_percent, 10) || 0) / 100000));
            currentChapter = pdfCurrentPage;
            chapterCount = pdfPageCount;
            if ($el.prevBtn) $el.prevBtn.title = '上一页';
            if ($el.nextBtn) $el.nextBtn.title = '下一页';

            const wrap = document.createElement('div');
            wrap.className = 'pdf-pages';
            const fragment = document.createDocumentFragment();
            for (let i = 0; i < pdfPageCount; i++) {
                const size = pdfPageSizes[i] || [595, 842];
                const w = Math.max(1, Number(size[0]) || 595);
                const h = Math.max(1, Number(size[1]) || 842);
                const pageEl = document.createElement('div');
                pageEl.className = 'pdf-page';
                pageEl.dataset.page = String(i);
                pageEl.style.aspectRatio = w + ' / ' + h;
                pageEl.innerHTML = '<div class="pdf-page-placeholder">第 ' + (i + 1) + ' 页</div>';
                fragment.appendChild(pageEl);
            }
            wrap.appendChild(fragment);
            $el.content.innerHTML = '';
            $el.content.appendChild(wrap);
            pdfPageEls = Array.from(wrap.children);

            setupPdfObserver();
            setupPdfClickZones();
            renderToc(true);
            updateChapterInfo();
            updateNavButtons();

            requestAnimationFrame(() => {
                const target = pdfPageEls[pdfCurrentPage];
                if (target) {
                    $el.readerContent.scrollTop = pdfPageTop(target) + savedRatio * target.offsetHeight;
                }
                detectPdfPage();
                updateProgress();
                prefetchAround(pdfCurrentPage);
                hideLoading();
            });
        }

        function setupPdfObserver() {
            if (pdfObserver) pdfObserver.disconnect();
            if (!('IntersectionObserver' in window)) {
                pdfPageEls.forEach((_, i) => ensurePdfPage(i));
                return;
            }
            pdfObserver = new IntersectionObserver(entries => {
                entries.forEach(entry => {
                    if (entry.isIntersecting) {
                        ensurePdfPage(parseInt(entry.target.dataset.page, 10) || 0);
                    }
                });
            }, {root: $el.readerContent, rootMargin: '150% 0px 150% 0px', threshold: 0.01});
            pdfPageEls.forEach(el => pdfObserver.observe(el));
        }

        function setupPdfScrollTracking() {
            const c = $el.readerContent;
            c.addEventListener('scroll', () => {
                if (_pdfScrollTicking) return;
                _pdfScrollTicking = true;
                requestAnimationFrame(() => {
                    _pdfScrollTicking = false;
                    detectPdfPage();
                    updateProgress();
                });
            }, {passive: true});
            window.addEventListener('resize', () => {
                detectPdfPage();
                updateProgress();
            });
        }

        function setupPdfClickZones() {
            const c = $el.readerContent;
            let downX = -1;
            let downY = -1;
            c.addEventListener('mousedown', e => {
                if (e.button !== 0) return;
                downX = e.clientX;
                downY = e.clientY;
            });
            c.addEventListener('click', e => {
                if (e.target.closest('button') || e.target.closest('.side-panel') || e.target.closest('.ctx-menu')) return;
                if (downX < 0) return;
                const dx = Math.abs(e.clientX - downX);
                const dy = Math.abs(e.clientY - downY);
                downX = downY = -1;
                if (dx > 5 || dy > 5) return;
                const rect = c.getBoundingClientRect();
                const x = e.clientX - rect.left;
                if (x < rect.width * 0.15) {
                    if (c.scrollTop <= 5) pdfPrevPage();
                    else c.scrollBy({top: -c.clientHeight + 40, behavior: 'smooth'});
                } else if (x > rect.width * 0.85) {
                    if (c.scrollTop + c.clientHeight >= c.scrollHeight - 5) pdfNextPage();
                    else c.scrollBy({top: c.clientHeight - 40, behavior: 'smooth'});
                }
            });
        }

        function ensurePdfPage(index, highPriority) {
            index = parseInt(index, 10);
            if (!(index >= 0 && index < pdfPageCount)) return;
            const el = pdfPageEls[index];
            if (!el || el.dataset.loaded === '1' || pdfRendering.has(index) || pdfQueued.has(index)) return;
            pdfQueued.add(index);
            if (highPriority) pdfRenderQueue.unshift(index);
            else pdfRenderQueue.push(index);
            pumpPdfQueue();
        }

        function pumpPdfQueue() {
            while (pdfRenderActive < 2 && pdfRenderQueue.length > 0) {
                const index = pdfRenderQueue.shift();
                pdfQueued.delete(index);
                if (pdfRendered.has(index) || pdfRendering.has(index)) continue;
                pdfRendering.add(index);
                pdfRenderActive++;
                api().get_pdf_page(bookName, index, 1200).then(res => {
                    if (res && res.success && res.url) {
                        renderPdfPageImage(index, res.url);
                    } else {
                        showPdfPageError(index, (res && res.error) || '页面渲染失败');
                    }
                }).catch(() => {
                    showPdfPageError(index, '页面渲染失败');
                }).finally(() => {
                    pdfRendering.delete(index);
                    pdfRenderActive--;
                    pumpPdfQueue();
                });
            }
        }

        function renderPdfPageImage(index, url) {
            const el = pdfPageEls[index];
            if (!el) return;
            const placeholder = el.querySelector('.pdf-page-placeholder');
            if (placeholder) placeholder.remove();
            let img = el.querySelector('img');
            if (!img) {
                img = document.createElement('img');
                img.alt = '第 ' + (index + 1) + ' 页';
                el.appendChild(img);
            }
            img.addEventListener('load', () => {
                el.classList.add('loaded');
                el.dataset.loaded = '1';
                pdfRendered.add(index);
            }, {once: true});
            img.src = url;
        }

        function showPdfPageError(index, message) {
            const el = pdfPageEls[index];
            if (!el) return;
            el.classList.add('error');
            el.innerHTML = '';
            const tip = document.createElement('div');
            tip.className = 'pdf-page-error';
            tip.textContent = '第 ' + (index + 1) + ' 页加载失败，点击重试';
            tip.title = message || '';
            tip.addEventListener('click', () => {
                el.classList.remove('error');
                ensurePdfPage(index, true);
            });
            el.appendChild(tip);
        }

        function prefetchAround(center) {
            const order = [center, center + 1, center - 1, center + 2, center - 2];
            for (let i = 0; i < order.length; i++) {
                ensurePdfPage(order[i], order[i] === center);
            }
        }

        function detectPdfPage() {
            if (!pdfPageEls.length) return;
            const c = $el.readerContent;
            const probe = c.scrollTop + 24;
            let lo = 0;
            let hi = pdfPageEls.length - 1;
            let found = 0;
            while (lo <= hi) {
                const mid = (lo + hi) >>> 1;
                if (pdfPageTop(pdfPageEls[mid]) <= probe) {
                    found = mid;
                    lo = mid + 1;
                } else {
                    hi = mid - 1;
                }
            }
            const el = pdfPageEls[found];
            const top = pdfPageTop(el);
            const height = el.offsetHeight || 1;
            pdfPageRatio = Math.max(0, Math.min(1, (probe - top) / height));
            if (found !== currentChapter) {
                pdfCurrentPage = found;
                currentChapter = found;
                renderToc();
                updateChapterInfo();
                updateNavButtons();
                prefetchAround(found);
            } else {
                pdfCurrentPage = found;
            }
        }

        function pdfGotoPage(page, ratio) {
            if (pdfPageCount <= 0) return;
            page = Math.max(0, Math.min(pdfPageCount - 1, parseInt(page, 10) || 0));
            ratio = Math.max(0, Math.min(1, Number(ratio) || 0));
            ensurePdfPage(page, true);
            const el = pdfPageEls[page];
            if (el) {
                $el.readerContent.scrollTop = pdfPageTop(el) + ratio * el.offsetHeight;
            }
            pdfCurrentPage = page;
            currentChapter = page;
            pdfPageRatio = ratio;
            renderToc();
            updateChapterInfo();
            updateNavButtons();
            updateProgress();
            prefetchAround(page);
        }

        function pdfPrevPage() {
            if (pdfCurrentPage > 0) pdfGotoPage(pdfCurrentPage - 1, 0);
        }

        function pdfNextPage() {
            if (pdfCurrentPage < pdfPageCount - 1) pdfGotoPage(pdfCurrentPage + 1, 0);
        }

        function pdfTocEntries() {
            if (pdfOutline.length) {
                return pdfOutline.map(entry => ({
                    page: Math.max(0, Math.min(pdfPageCount - 1, parseInt(entry.page, 10) || 0)),
                    level: (parseInt(entry.level, 10) || 0) + 1,
                    title: entry.title || ('第 ' + ((parseInt(entry.page, 10) || 0) + 1) + ' 页')
                }));
            }
            return Array.from({length: pdfPageCount}, (_, i) => ({
                page: i, level: 1, title: '第 ' + (i + 1) + ' 页'
            }));
        }

        function renderPdfToc(force) {
            const el = document.getElementById('tocList');
            if (!el) return;
            const entries = pdfTocEntries();
            const key = 'pdf:' + pdfOutline.length + ':' + pdfPageCount;
            if (force || key !== _tocRenderKey || el.children.length !== entries.length) {
                _tocEntries = entries;
                _tocRenderKey = key;
                el.innerHTML = entries.map(entry => {
                    const level = Math.max(1, Math.min(6, entry.level || 1));
                    return '<div class="toc-item toc-level-' + level + '" data-toc-idx="' + entry.page +
                        '" onclick="pdfGotoPage(' + entry.page + ',0);toggleToc()">' +
                        '<div class="toc-ch-title">' + escapeHtml(entry.title) + '</div></div>';
                }).join('');
            } else {
                _tocEntries = entries;
            }
            const count = document.getElementById('tocCount');
            if (count) {
                count.textContent = pdfOutline.length
                    ? (entries.length + '项')
                    : (pdfPageCount + '页');
            }
            updatePdfTocActive();
        }

        function updatePdfTocActive() {
            const el = document.getElementById('tocList');
            if (!el || !_tocEntries.length) return;
            let active = 0;
            if (pdfOutline.length) {
                let bestPage = -1;
                for (let i = 0; i < _tocEntries.length; i++) {
                    if (_tocEntries[i].page <= pdfCurrentPage && _tocEntries[i].page >= bestPage) {
                        bestPage = _tocEntries[i].page;
                        active = i;
                    }
                }
            } else {
                active = Math.min(pdfCurrentPage, _tocEntries.length - 1);
            }
            const items = el.children;
            for (let i = 0; i < items.length && i < _tocEntries.length; i++) {
                items[i].classList.toggle('active', i === active);
            }
        }

        function updatePdfHud(ratio) {
            if (!$el.progressHud) return;
            const pct = pdfPageCount > 0
                ? Math.max(0, Math.min(100, (pdfCurrentPage + ratio) / pdfPageCount * 100))
                : 0;
            const pctText = Math.round(pct) + '%';
            const title = pdfTitleForPage(pdfCurrentPage) || ('第 ' + (pdfCurrentPage + 1) + ' 页');
            const pageText = (pdfCurrentPage + 1) + '/' + pdfPageCount + '页';

            if ($el.progressInfo && !_hudSeeking && pctText !== _hudLastPct) {
                $el.progressInfo.textContent = pctText;
                _hudLastPct = pctText;
            }
            if ($el.hudTitle && title !== _hudLastTitle) {
                $el.hudTitle.textContent = title;
                $el.hudTitle.title = title;
                _hudLastTitle = title;
            }
            if ($el.hudChapter && pageText !== _hudLastChapter) {
                $el.hudChapter.textContent = pageText;
                _hudLastChapter = pageText;
            }
            if ($el.hudSlider && !_hudSeeking) {
                const value = String(Math.round(pct * 10));
                if ($el.hudSlider.value !== value) $el.hudSlider.value = value;
            }
            updatePdfTocActive();
        }

        function hidePdfTextTools() {
            document.querySelectorAll('[onclick="toggleSearch()"], #bmBtn, #annoBtn, #ttsBtn')
                .forEach(el => { el.style.display = 'none'; });
            document.querySelectorAll('#ctxMenu .ctx-item').forEach(el => {
                const handler = el.getAttribute('onclick') || '';
                if (handler.indexOf("'bm'") >= 0 || handler.indexOf("'search'") >= 0 ||
                    handler.indexOf("'autoread'") >= 0) {
                    el.style.display = 'none';
                }
            });
        }
