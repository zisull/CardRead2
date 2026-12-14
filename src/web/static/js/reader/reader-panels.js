// 目录/书签面板开关与书签增删改排序（由 reader.js 拆分）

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
            if ($el.tocPanel.classList.contains('active') && !_tocPreviewsLoaded && !isPdfMode) {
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
            // 分页格式没有章节锚点，按页码 + 页内比例直接跳转
            if (isPdfMode || isPagedMode) {
                const pageRatio = Math.max(0, Math.min(1, (ratio || 0) / 100000));
                if (isPdfMode) pdfGotoPage(chapter, pageRatio);
                else pagedGotoPage(chapter, pageRatio);
                return;
            }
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
                const desc = isPdfMode
                    ? (pdfTitleForPage(currentChapter) || ('第 ' + (currentChapter + 1) + ' 页'))
                    : (isPagedMode
                        ? pagedTitleForPage(currentChapter)
                        : (chapters[currentChapter] ? chapters[currentChapter].title : '第' + (currentChapter + 1) + '章'));
                const r = await api().add_bookmark(bookName, currentChapter, ratio, desc);
                showToast(r ? '已添加书签' : '添加失败');
                if ($el.bmPanel.classList.contains('active')) {
                    renderBookmarks();
                }
            } catch (e) { showToast('添加失败'); }
        }

