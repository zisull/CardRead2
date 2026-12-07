// 朗读：段落切分、预取、逐段播放与高亮（由 reader.js 拆分）

        // ── 朗读（小米 MiMo TTS） ──
        // 按「段落 → 句段」两级排队：后端把段落切成 ≤120 字的片段并缓存 WAV，
        // 前端逐段播放，播完自动续下一段/下一章，并提前预取下一段。
        let _ttsActive = false;
        let _ttsToken = 0;
        let _ttsBlocks = [];
        let _ttsIndex = 0;
        let _ttsAudio = null;
        let _ttsPrefetch = new Map();

        function _ttsFileUrl(path) {
            const normalized = String(path || '').replace(/\\/g, '/');
            return normalized.charAt(0) === '/' ? 'file://' + encodeURI(normalized)
                                                : 'file:///' + encodeURI(normalized);
        }

        function _ttsAudioEl() {
            if (!_ttsAudio) {
                _ttsAudio = new Audio();
                _ttsAudio.preload = 'auto';
            }
            return _ttsAudio;
        }

        function _chapterBlocks(chapter) {
            const anchor = document.getElementById('ch-' + chapter);
            if (!anchor) return [];
            const endAnchor = document.getElementById('ch-' + (chapter + 1));
            const blocks = [];
            const push = function(el) {
                if (el.closest('pre')) return;
                const text = (el.textContent || '').replace(/\s+/g, ' ').trim();
                if (text) blocks.push({ el: el, text: text });
            };
            let node = anchor.nextSibling;
            while (node && node !== endAnchor) {
                if (node.nodeType === 1) {
                    if (node.matches('p, li, blockquote, h2, h3, h4')) {
                        push(node);
                    } else {
                        const inner = node.querySelectorAll('p, li, blockquote, h2, h3, h4');
                        if (inner.length) {
                            inner.forEach(push);
                        } else {
                            push(node);
                        }
                    }
                }
                node = node.nextSibling;
            }
            return blocks;
        }

        function _setTtsBadge(text, active) {
            const badge = document.getElementById('ttsBadge');
            const label = document.getElementById('ttsBadgeText');
            if (!badge) return;
            if (label && text) label.textContent = text;
            badge.classList.toggle('active', !!active);
            const btn = document.getElementById('ttsBtn');
            if (btn) btn.classList.toggle('active', !!active);
        }

        function _clearTtsHighlight() {
            $el.content.querySelectorAll('.tts-current').forEach(function(el) {
                el.classList.remove('tts-current');
            });
        }

        function _releaseSegment(seg) {
            // 音频不常驻：这段播完就让后端删掉，下次重听重新合成
            if (!seg || !seg.path) return;
            try {
                if (api() && api().tts_release) api().tts_release(seg.path);
            } catch (e) {}
        }

        function stopTTS() {
            _ttsActive = false;
            _ttsToken++;
            _ttsPrefetch.clear();
            const audio = _ttsAudioEl();
            try { audio.pause(); } catch (e) {}
            audio.removeAttribute('src');
            try {
                if (api() && api().tts_release_all) api().tts_release_all();
            } catch (e) {}
            _clearTtsHighlight();
            _setTtsBadge('', false);
        }
        function _ttsStop() { stopTTS(); }

        function toggleTTS() {
            if (_ttsActive) { stopTTS(); return; }
            startTTS();
        }

        function _firstVisibleBlockIndex(blocks) {
            // 从「当前看得见的第一段」开始读：以视口顶部稍下的锚线为准，
            // 优先选跨过锚线的那段；若可见段都很窄（都止于锚线之上），退回第一个可见段
            if (!blocks.length) return 0;
            const vh = window.innerHeight || document.documentElement.clientHeight || 800;
            const anchor = Math.min(120, vh * 0.2);
            let firstVisible = -1;
            for (let i = 0; i < blocks.length; i++) {
                const el = blocks[i].el;
                if (!el || !el.getBoundingClientRect) continue;
                const rect = el.getBoundingClientRect();
                if (rect.bottom <= 0) continue;
                if (firstVisible < 0 && rect.top < vh) firstVisible = i;
                // 必须在视口内且跨过锚线：否则会选到屏幕下方还没出现的段
                if (rect.bottom > anchor && rect.top < vh) return i;
            }
            if (firstVisible >= 0) return firstVisible;
            // 全都滚到视口上方（章末附近）：退到最后一个仍可见的段
            for (let i = blocks.length - 1; i >= 0; i--) {
                const el = blocks[i].el;
                if (!el || !el.getBoundingClientRect) continue;
                if (el.getBoundingClientRect().top < vh) return i;
            }
            return 0;
        }

        async function startTTS() {
            _ttsToken++;
            const token = _ttsToken;
            _ttsActive = true;
            _ttsPrefetch.clear();
            _ttsBlocks = _chapterBlocks(currentChapter);
            if (!_ttsBlocks.length) {
                showToast('本章没有可朗读的文字');
                stopTTS();
                return;
            }
            _setTtsBadge('🔊 准备朗读…', true);
            _ttsIndex = _firstVisibleBlockIndex(_ttsBlocks);
            if (_ttsIndex > 0) showToast('从当前可见段落开始朗读');
            await _playBlock(token);
        }

        function _prefetchBlock(index) {
            if (index < 0 || index >= _ttsBlocks.length || _ttsPrefetch.has(index)) return;
            const block = _ttsBlocks[index];
            if (!block) return;
            const task = api().tts_synthesize(block.text).catch(function() { return null; });
            _ttsPrefetch.set(index, task);
        }

        async function _playBlock(token) {
            if (token !== _ttsToken) return;
            if (_ttsIndex >= _ttsBlocks.length) {
                // 本章读完：按设置自动续下一章
                if (currentChapter + 1 >= chapterCount) {
                    showToast('已经读完最后一章');
                    stopTTS();
                    return;
                }
                await scrollToChapter(currentChapter + 1, true);
                if (token !== _ttsToken) return;
                _ttsBlocks = _chapterBlocks(currentChapter);
                _ttsPrefetch.clear();
                _ttsIndex = 0;
                if (!_ttsBlocks.length) { _playBlock(token); return; }
            }
            const block = _ttsBlocks[_ttsIndex];
            _clearTtsHighlight();
            if (block.el) {
                block.el.classList.add('tts-current');
                block.el.scrollIntoView({ block: 'center', behavior: 'smooth' });
            }
            _setTtsBadge('🔊 朗读中…', true);

            let result = null;
            try {
                const task = _ttsPrefetch.get(_ttsIndex);
                _ttsPrefetch.delete(_ttsIndex);
                result = task ? await task : await api().tts_synthesize(block.text);
            } catch (e) {
                result = null;
            }
            if (token !== _ttsToken) return;
            if (!result || !result.success) {
                showToast((result && result.error) || '朗读失败');
                stopTTS();
                return;
            }
            _prefetchBlock(_ttsIndex + 1);
            _playSegments(token, result.segments || [], 0);
        }

        function _playSegments(token, segments, index) {
            if (token !== _ttsToken) return;
            if (index >= segments.length) {
                _ttsIndex++;
                _playBlock(token);
                return;
            }
            const audio = _ttsAudioEl();
            const seg = segments[index] || {};
            audio.onended = function() {
                _releaseSegment(seg);
                _playSegments(token, segments, index + 1);
            };
            audio.onerror = function() {
                if (token !== _ttsToken) return;
                const code = audio.error ? audio.error.code : 0;
                showToast('音频播放失败（' + code + '），已停止朗读');
                stopTTS();
            };
            // 后端给的是回环 http 地址（WebView2 不认 file://），老逻辑兜底
            audio.src = seg.url || _ttsFileUrl(seg.path);
            const played = audio.play();
            if (played && played.catch) {
                played.catch(function() {
                    if (token !== _ttsToken) return;
                    showToast('播放被系统拒绝，请点击页面后重试');
                    stopTTS();
                });
            }
        }

        document.addEventListener('keydown', function(e) {
            if (e.key === 'Escape' && _ttsActive) stopTTS();
        });
