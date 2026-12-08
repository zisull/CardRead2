// 划线批注：选区、渲染、编辑、导出（由 reader.js 拆分）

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
                    } else if (act === 'lookup') {
                        hideSelectionBar();
                        lookupSelection(info);
                    } else if (act === 'translate') {
                        hideSelectionBar();
                        translateSelection(info);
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

