// 目录渲染与过滤、章节信息、进度更新、翻页动画（由 reader.js 拆分）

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
            document.getElementById('tocCount').textContent = visibleCount + '章';
        }

        function renderToc() {
            const el = document.getElementById('tocList');
            document.getElementById('tocCount').textContent = chapters.length + '章';
            const items = el.children;
            if (items.length === chapters.length) {
                for (let i = 0; i < items.length; i++) {
                    const item = items[i];
                    const isActive = i === currentChapter;
                    if (isActive && !item.classList.contains('active')) {
                        item.classList.add('active');
                        if (!item.querySelector('.toc-indicator')) {
                            const ind = document.createElement('div');
                            ind.className = 'toc-indicator';
                            item.prepend(ind);
                        }
                        item.querySelector('.toc-ch-title').style.color = '#fff';
                    } else if (!isActive && item.classList.contains('active')) {
                        item.classList.remove('active');
                        const ind = item.querySelector('.toc-indicator');
                        if (ind) ind.remove();
                        item.querySelector('.toc-ch-title').style.color = '';
                    }
                }
            } else {
                el.innerHTML = chapters.map((ch, i) => {
                    const lvl = (ch.level && ch.level > 1) ? ' toc-level-' + ch.level : '';
                    return '<div class="toc-item' + lvl + ' ' + (i === currentChapter ? 'active' : '') + '" onclick="gotoChapter(' + i + ')">' +
                    (i === currentChapter ? '<div class="toc-indicator"></div>' : '') +
                    '<div class="toc-ch-title">' + escapeHtml(ch.title) + '</div>' +
                    '<div class="toc-ch-preview">' + escapeHtml(ch.preview) + '</div></div>';
                }).join('');
            }
        }

        function updateChapterInfo() {
            const el = $el.chapterInfo;
            const title = chapters[currentChapter] ? chapters[currentChapter].title : '';
            const text = title || ('第' + (currentChapter + 1) + '章');
            el.textContent = text;
        }
        function updateTime() {
            $el.timeInfo.textContent = new Date().toLocaleTimeString('zh-CN', {hour:'2-digit',minute:'2-digit'});
        }
        let _progressSaveTimer = null;
        function updateProgress() {
            if (chapterCount <= 0) { $el.progressInfo.textContent = '0%'; return; }
            const ratio = getChapterRatio();
            const pct = Math.min(100, Math.round(((currentChapter + ratio) / chapterCount) * 100));
            $el.progressInfo.textContent = (currentChapter + 1) + '/' + chapterCount + '章 ' + pct + '%';
            if (bookName) {
                clearTimeout(_progressSaveTimer);
                _progressSaveTimer = setTimeout(() => {
                    api().update_reading_progress(bookName, currentChapter, Math.round(ratio * 100000)).catch(() => {});
                }, 500);
            }
        }

        function updateNavButtons() {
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


