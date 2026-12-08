// CBZ 等分页图片阅读：惰性解压、前后预取、页码进度
//
// 仍是经典脚本，顶层函数供 reader-load / reader-progress / reader-toc 调用。
// 页面图片由后端从 zip 解压到缓存目录，经本地 media_server 以 URL 形式加载。

        function pagedPageTop(el) {
            const c = $el.readerContent;
            return el.getBoundingClientRect().top - c.getBoundingClientRect().top + c.scrollTop;
        }

        function pagedTitleForPage(page) {
            return '第 ' + (page + 1) + ' 页';
        }

        async function initPagedReader(data) {
            document.body.classList.add('paged-mode');
            $el.content.classList.add('paged-content');
            pagedPageCount = Math.max(0, parseInt(data.page_count, 10) || 0);
            pagedPageSizes = Array.isArray(data.page_sizes) ? data.page_sizes : [];
            pagedCurrentPage = Math.max(0, Math.min(pagedPageCount - 1,
                parseInt(data.current_page, 10) || 0));
            const savedRatio = Math.max(0, Math.min(1,
                (parseInt(data.scroll_percent, 10) || 0) / 100000));
            currentChapter = pagedCurrentPage;
            chapterCount = pagedPageCount;
            if ($el.prevBtn) $el.prevBtn.title = '上一页';
            if ($el.nextBtn) $el.nextBtn.title = '下一页';

            const wrap = document.createElement('div');
            wrap.className = 'paged-pages';
            const fragment = document.createDocumentFragment();
            for (let i = 0; i < pagedPageCount; i++) {
                const size = pagedPageSizes[i] || [1000, 1414];
                const w = Math.max(1, Number(size[0]) || 1000);
                const h = Math.max(1, Number(size[1]) || 1414);
                const pageEl = document.createElement('div');
                pageEl.className = 'paged-page';
                pageEl.dataset.page = String(i);
                pageEl.style.aspectRatio = w + ' / ' + h;
                pageEl.innerHTML = '<div class="paged-page-placeholder">第 ' + (i + 1) + ' 页</div>';
                fragment.appendChild(pageEl);
            }
            wrap.appendChild(fragment);
            $el.content.innerHTML = '';
            $el.content.appendChild(wrap);
            pagedPageEls = Array.from(wrap.children);

            setupPagedObserver();
            renderToc(true);
            updateChapterInfo();
            updateNavButtons();

            requestAnimationFrame(() => {
                const target = pagedPageEls[pagedCurrentPage];
                if (target) {
                    $el.readerContent.scrollTop = pagedPageTop(target) + savedRatio * target.offsetHeight;
                }
                detectPagedPage();
                updateProgress();
                prefetchPagedAround(pagedCurrentPage);
                hideLoading();
            });
        }

        function setupPagedObserver() {
            if (pagedObserver) pagedObserver.disconnect();
            if (!('IntersectionObserver' in window)) {
                pagedPageEls.forEach((_, i) => ensurePagedPage(i));
                return;
            }
            pagedObserver = new IntersectionObserver(entries => {
                entries.forEach(entry => {
                    if (entry.isIntersecting) {
                        ensurePagedPage(parseInt(entry.target.dataset.page, 10) || 0);
                    }
                });
            }, {root: $el.readerContent, rootMargin: '150% 0px 150% 0px', threshold: 0.01});
            pagedPageEls.forEach(el => pagedObserver.observe(el));
        }

        function ensurePagedPage(index, highPriority) {
            index = parseInt(index, 10);
            if (!(index >= 0 && index < pagedPageCount)) return;
            const el = pagedPageEls[index];
            if (!el || el.dataset.loaded === '1' || pagedRendering.has(index) || pagedQueued.has(index)) return;
            pagedQueued.add(index);
            if (highPriority) pagedRenderQueue.unshift(index);
            else pagedRenderQueue.push(index);
            pumpPagedQueue();
        }

        function pumpPagedQueue() {
            while (pagedRenderActive < 2 && pagedRenderQueue.length > 0) {
                const index = pagedRenderQueue.shift();
                pagedQueued.delete(index);
                if (pagedRendered.has(index) || pagedRendering.has(index)) continue;
                pagedRendering.add(index);
                pagedRenderActive++;
                api().get_paged_page(bookName, index, 1200).then(res => {
                    if (res && res.success && res.url) {
                        renderPagedPageImage(index, res.url);
                    } else {
                        showPagedPageError(index, (res && res.error) || '页面加载失败');
                    }
                }).catch(() => {
                    showPagedPageError(index, '页面加载失败');
                }).finally(() => {
                    pagedRendering.delete(index);
                    pagedRenderActive--;
                    pumpPagedQueue();
                });
            }
        }

        function renderPagedPageImage(index, url) {
            const el = pagedPageEls[index];
            if (!el) return;
            const placeholder = el.querySelector('.paged-page-placeholder');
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
                el.style.aspectRatio = '';
                pagedRendered.add(index);
            }, {once: true});
            img.addEventListener('error', () => {
                showPagedPageError(index, '图片加载失败');
            }, {once: true});
            img.src = url;
        }

        function showPagedPageError(index, message) {
            const el = pagedPageEls[index];
            if (!el) return;
            el.classList.add('error');
            el.innerHTML = '';
            const tip = document.createElement('div');
            tip.className = 'paged-page-error';
            tip.textContent = '第 ' + (index + 1) + ' 页加载失败，点击重试';
            tip.title = message || '';
            tip.addEventListener('click', () => {
                el.classList.remove('error');
                ensurePagedPage(index, true);
            });
            el.appendChild(tip);
        }

        function prefetchPagedAround(center) {
            const order = [center, center + 1, center - 1, center + 2, center - 2];
            for (let i = 0; i < order.length; i++) {
                ensurePagedPage(order[i], order[i] === center);
            }
        }

        function detectPagedPage() {
            if (!pagedPageEls.length) return;
            const c = $el.readerContent;
            const probe = c.scrollTop + 24;
            let lo = 0;
            let hi = pagedPageEls.length - 1;
            let found = 0;
            while (lo <= hi) {
                const mid = (lo + hi) >>> 1;
                if (pagedPageTop(pagedPageEls[mid]) <= probe) {
                    found = mid;
                    lo = mid + 1;
                } else {
                    hi = mid - 1;
                }
            }
            const el = pagedPageEls[found];
            const top = pagedPageTop(el);
            const height = el.offsetHeight || 1;
            pagedPageRatio = Math.max(0, Math.min(1, (probe - top) / height));
            pagedCurrentPage = found;
            if (found !== currentChapter) {
                currentChapter = found;
                renderToc();
                updateChapterInfo();
                updateNavButtons();
                prefetchPagedAround(found);
            }
        }

        function pagedGotoPage(page, ratio) {
            if (pagedPageCount <= 0) return;
            page = Math.max(0, Math.min(pagedPageCount - 1, parseInt(page, 10) || 0));
            ratio = Math.max(0, Math.min(1, Number(ratio) || 0));
            ensurePagedPage(page, true);
            const el = pagedPageEls[page];
            if (el) {
                $el.readerContent.scrollTop = pagedPageTop(el) + ratio * el.offsetHeight;
            }
            pagedCurrentPage = page;
            currentChapter = page;
            pagedPageRatio = ratio;
            renderToc();
            updateChapterInfo();
            updateNavButtons();
            updateProgress();
            prefetchPagedAround(page);
        }

        function pagedTocEntries() {
            return Array.from({length: pagedPageCount}, (_, i) => ({
                page: i, level: 1, title: pagedTitleForPage(i)
            }));
        }

        function renderPagedToc(force) {
            const el = document.getElementById('tocList');
            if (!el) return;
            const entries = pagedTocEntries();
            const key = 'paged:' + pagedPageCount;
            if (force || key !== _tocRenderKey || el.children.length !== entries.length) {
                _tocEntries = entries;
                _tocRenderKey = key;
                el.innerHTML = entries.map(entry =>
                    '<div class="toc-item toc-level-1" data-toc-idx="' + entry.page +
                    '" onclick="pagedGotoPage(' + entry.page + ',0);toggleToc()">' +
                    '<div class="toc-ch-title">' + escapeHtml(entry.title) + '</div></div>'
                ).join('');
            } else {
                _tocEntries = entries;
            }
            const count = document.getElementById('tocCount');
            if (count) count.textContent = pagedPageCount + '页';
            updatePagedTocActive();
        }

        function updatePagedTocActive() {
            const el = document.getElementById('tocList');
            if (!el || !_tocEntries.length) return;
            const active = Math.min(pagedCurrentPage, _tocEntries.length - 1);
            const items = el.children;
            for (let i = 0; i < items.length && i < _tocEntries.length; i++) {
                items[i].classList.toggle('active', i === active);
            }
        }

        function updatePagedHud(ratio) {
            if (!$el.progressHud) return;
            const pct = pagedPageCount > 0
                ? Math.max(0, Math.min(100, (pagedCurrentPage + ratio) / pagedPageCount * 100))
                : 0;
            const pctText = Math.round(pct) + '%';
            const title = pagedTitleForPage(pagedCurrentPage);
            const pageText = (pagedCurrentPage + 1) + '/' + pagedPageCount + '页';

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
            updatePagedTocActive();
        }

        function hidePagedTextTools() {
            document.querySelectorAll('[onclick="toggleSearch()"], #annoBtn, #ttsBtn')
                .forEach(el => { el.style.display = 'none'; });
            document.querySelectorAll('#ctxMenu .ctx-item').forEach(el => {
                const handler = el.getAttribute('onclick') || '';
                if (handler.indexOf("'search'") >= 0 || handler.indexOf("'autoread'") >= 0) {
                    el.style.display = 'none';
                }
            });
        }
