// 章节跳转、进度保存与恢复、当前章节识别（由 reader.js 拆分）

        async function scrollToChapter(ch, fromTTS) {
            if (isPdfMode) { pdfGotoPage(ch, 0); return; }
            if (isPagedMode) { pagedGotoPage(ch, 0); return; }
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
            if (isPdfMode) {
                _lastReadPos = {
                    page: pdfCurrentPage,
                    ratio: pdfPageRatio,
                    title: pdfTitleForPage(pdfCurrentPage) || ('第 ' + (pdfCurrentPage + 1) + ' 页')
                };
                updateLastReadBtn();
                return;
            }
            if (isPagedMode) {
                _lastReadPos = {
                    page: pagedCurrentPage,
                    ratio: pagedPageRatio,
                    title: pagedTitleForPage(pagedCurrentPage)
                };
                updateLastReadBtn();
                return;
            }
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
            if (isPdfMode) {
                pdfGotoPage(target.page, target.ratio || 0);
                showToast('已返回: ' + target.title);
                return;
            }
            if (isPagedMode) {
                pagedGotoPage(target.page, target.ratio || 0);
                showToast('已返回: ' + target.title);
                return;
            }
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
            if (isPdfMode) { detectPdfPage(); return; }
            if (isPagedMode) { detectPagedPage(); return; }
            const anchors = getAnchors();
            const tops = getAnchorTops();
            if (anchors.length === 0) return;
            const scrollTop = $el.readerContent.scrollTop + 80;
            let lo = 0, hi = anchors.length - 1;
            let detected = 0;
            while (lo <= hi) {
                const mid = (lo + hi) >>> 1;
                if (tops[mid] <= scrollTop) {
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

        // ── 底部沉浸式状态条（标题 / 进度 / 跳转一体） ──

        let _hudSeeking = false;
        let _hudLastPct = '';
        let _hudLastTitle = '';
        let _hudLastChapter = '';
        let _hudLastFill = -1;

        function buildWordOffsets() {
            wordOffsets = [0];
            let sum = 0;
            for (let i = 0; i < chapterWords.length; i++) {
                sum += Math.max(0, chapterWords[i] || 0);
                wordOffsets.push(sum);
            }
            if (sum > 0) totalWords = sum;
            else wordOffsets = [];
        }

        function getGlobalPercent(ratio) {
            if (totalWords > 0 && wordOffsets.length > currentChapter + 1) {
                const words = chapterWords[currentChapter] || 0;
                const weighted = wordOffsets[currentChapter] + words * ratio;
                return Math.max(0, Math.min(100, weighted / totalWords * 100));
            }
            if (chapterCount <= 0) return 0;
            return Math.max(0, Math.min(100, (currentChapter + ratio) / chapterCount * 100));
        }

        function getSectionMarks() {
            if (_sectionMarks) return _sectionMarks;
            if (!$el.content) return [];
            const domSecs = {};
            $el.content.querySelectorAll('[data-sec]').forEach(function (node) {
                domSecs[node.dataset.sec] = node;
            });
            const marks = [];
            for (let i = 0; i < chapterCount; i++) {
                const chapterAnchor = document.getElementById('ch-' + i);
                if (!chapterAnchor) continue;
                const ch = chapters[i] || {};
                marks.push({
                    top: chapterAnchor.offsetTop,
                    chapter: i,
                    title: ch.title || ('第' + (i + 1) + '章'),
                    anchor: '',
                    level: 0,
                });
                const headings = ch.headings || [];
                for (let j = 0; j < headings.length; j++) {
                    const h = headings[j];
                    const node = domSecs[h.anchor];
                    if (!node) continue;
                    marks.push({
                        top: node.offsetTop,
                        chapter: i,
                        title: h.title || ch.title || '',
                        anchor: h.anchor || '',
                        level: h.level || 0,
                    });
                }
            }
            marks.sort(function (a, b) { return a.top - b.top || (a.anchor ? 1 : -1); });
            _sectionMarks = marks;
            return marks;
        }

        function findSectionMark(probe) {
            const marks = getSectionMarks();
            let lo = 0, hi = marks.length - 1, found = null;
            while (lo <= hi) {
                const mid = (lo + hi) >>> 1;
                if (marks[mid].top <= probe) {
                    found = marks[mid];
                    lo = mid + 1;
                } else {
                    hi = mid - 1;
                }
            }
            return found;
        }

        function setupProgressHud() {
            if (!$el.statusStrip) return;
            let resizeTimer = null;
            function refreshMarksSoon() {
                clearTimeout(resizeTimer);
                resizeTimer = setTimeout(function () {
                    _sectionMarks = null;
                    _chapterBounds = null;
                    _cachedAnchorTops = null;
                    updateProgress();
                }, 120);
            }
            window.addEventListener('resize', refreshMarksSoon);
            if (window.ResizeObserver && $el.content) {
                new ResizeObserver(refreshMarksSoon).observe($el.content);
            }
        }

        function setSeekFill(pct) {
            const rounded = Math.max(0, Math.min(100, Math.round(pct)));
            if (rounded === _hudLastFill || !$el.hudSlider) return;
            _hudLastFill = rounded;
            $el.hudSlider.style.setProperty('--seek', rounded + '%');
        }

        function syncHudSlider(pct) {
            if (!$el.hudSlider || _hudSeeking) return;
            // 只在整数百分比变化时写 DOM：滚动时避免每帧触发样式计算
            const rounded = Math.round(pct);
            const value = String(Math.max(0, Math.min(1000, rounded * 10)));
            if ($el.hudSlider.value !== value) $el.hudSlider.value = value;
            setSeekFill(rounded);
        }

        function previewHudSeek(value) {
            _hudSeeking = true;
            const pct = Math.max(0, Math.min(100, Number(value) / 10));
            if ($el.progressInfo) $el.progressInfo.textContent = Math.round(pct) + '%';
            setSeekFill(pct);
        }

        function commitHudSeek(value) {
            _hudSeeking = false;
            const pct = Math.max(0, Math.min(100, Number(value) / 10));
            seekToPercent(pct);
        }

        async function seekToPercent(pct) {
            if (chapterCount <= 0) return;
            if (isPdfMode) {
                const pos = pct / 100 * pdfPageCount;
                const page = Math.min(pdfPageCount - 1, Math.floor(pos));
                pdfGotoPage(page, Math.max(0, Math.min(1, pos - page)));
                return;
            }
            if (isPagedMode) {
                const pos = pct / 100 * pagedPageCount;
                const page = Math.min(pagedPageCount - 1, Math.floor(pos));
                pagedGotoPage(page, Math.max(0, Math.min(1, pos - page)));
                return;
            }
            let targetChapter = 0;
            let ratio = pct / 100;
            if (totalWords > 0 && wordOffsets.length > 1) {
                const targetWord = pct / 100 * totalWords;
                let lo = 0, hi = wordOffsets.length - 1;
                while (lo + 1 < hi) {
                    const mid = (lo + hi) >>> 1;
                    if (wordOffsets[mid] <= targetWord) lo = mid;
                    else hi = mid;
                }
                targetChapter = Math.min(chapterCount - 1, lo);
                const words = chapterWords[targetChapter] || 0;
                ratio = words > 0 ? (targetWord - wordOffsets[targetChapter]) / words : 0;
            } else {
                const pos = pct / 100 * chapterCount;
                targetChapter = Math.min(chapterCount - 1, Math.floor(pos));
                ratio = pos - targetChapter;
            }
            ratio = Math.max(0, Math.min(1, ratio));
            saveLastReadPos();
            await scrollToChapter(targetChapter);
            const anchor = document.getElementById('ch-' + targetChapter);
            if (anchor) {
                const nextAnchor = document.getElementById('ch-' + (targetChapter + 1));
                const chapterBottom = nextAnchor ? nextAnchor.offsetTop : $el.readerContent.scrollHeight;
                const chapterHeight = chapterBottom - anchor.offsetTop;
                $el.readerContent.scrollTop = anchor.offsetTop + ratio * chapterHeight;
            }
            currentChapter = targetChapter;
            renderToc();
            updateChapterInfo();
            updateProgress();
        }

        function updateHud(ratio) {
            if (!$el.hudTitle) return;
            if (isPdfMode) { updatePdfHud(ratio); return; }
            if (isPagedMode) { updatePagedHud(ratio); return; }
            const pct = getGlobalPercent(ratio);
            const pctText = Math.round(pct) + '%';
            let title = '';
            let anchor = '';
            const mark = findSectionMark($el.readerContent.scrollTop + 80);
            if (mark) {
                title = mark.title;
                anchor = mark.anchor || '';
            }
            if (!title) {
                const chapter = chapters[currentChapter];
                title = chapter ? chapter.title : ('第' + (currentChapter + 1) + '章');
            }
            const chapterText = (currentChapter + 1) + '/' + chapterCount + '章';
            if ($el.progressInfo && !_hudSeeking && pctText !== _hudLastPct) {
                $el.progressInfo.textContent = pctText;
                _hudLastPct = pctText;
            }
            if ($el.hudTitle && title !== _hudLastTitle) {
                $el.hudTitle.textContent = title;
                $el.hudTitle.title = title;
                _hudLastTitle = title;
            }
            if ($el.hudChapter && chapterText !== _hudLastChapter) {
                $el.hudChapter.textContent = chapterText;
                _hudLastChapter = chapterText;
            }
            syncHudSlider(pct);
            if (anchor !== currentSectionAnchor) {
                currentSectionAnchor = anchor;
                updateTocActive();
            }
        }

