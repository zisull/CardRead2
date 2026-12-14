// 书内检索：本地匹配、全文检索与高亮定位（由 reader.js 拆分）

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
                if (isPdfMode) {
                    pdfGotoPage(chapter, Math.max(0, Math.min(1, (position || 0) / 100000)));
                    return;
                }
                if (isPagedMode) {
                    pagedGotoPage(chapter, Math.max(0, Math.min(1, (position || 0) / 100000)));
                    return;
                }
                scrollToChapter(chapter).then(function() {
                    jumpToBookmark(chapter, position);
                });
            }, 100);
        };

        // 暴露给后端 open_search_result 调用：定位到指定章节并尽量滚到关键词处。
        // 窗口刚创建时 init 可能还没跑完，这里自带重试，避免 evaluate_js 早于初始化。
        let _pendingJump = null;
