// 章节跳转、进度保存与恢复、当前章节识别（由 reader.js 拆分）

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

