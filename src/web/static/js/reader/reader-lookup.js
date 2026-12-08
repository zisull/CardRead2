// 划词查词与翻译：离线词典优先，整句翻译按需联网

        const _lookup = {
            mode: 'lookup',
            info: null,
            title: '查词',
            plain: '',
            bound: false,
            token: 0
        };

        function _lookupPop() {
            return document.getElementById('lookupPop');
        }

        function _lookupBody() {
            return document.getElementById('lookupBody');
        }

        function _positionLookupPop(rect) {
            const pop = _lookupPop();
            if (!pop) return;
            const width = pop.offsetWidth || 300;
            const height = pop.offsetHeight || 180;
            const r = rect || { left: 80, right: 300, top: 120, bottom: 140, width: 220 };
            let left = r.left + r.width / 2 - width / 2;
            left = Math.max(8, Math.min(left, window.innerWidth - width - 8));
            let top = r.bottom + 8;
            if (top + height > window.innerHeight - 8) top = Math.max(8, r.top - height - 8);
            pop.style.left = left + 'px';
            pop.style.top = top + 'px';
        }

        function closeLookupPop() {
            const pop = _lookupPop();
            if (pop) pop.classList.remove('active');
            _lookup.info = null;
            _lookup.token++;
        }

        function _showLookup(title, html, rect) {
            const pop = _lookupPop();
            const body = _lookupBody();
            if (!pop || !body) return;
            const titleEl = document.getElementById('lookupTitle');
            if (titleEl) titleEl.textContent = title;
            body.innerHTML = html;
            pop.classList.add('active');
            _positionLookupPop(rect);
        }

        function lookupSelection(info) {
            if (!info || !info.quote) return;
            _lookup.mode = 'lookup';
            _lookup.info = info;
            _lookup.plain = '';
            const token = ++_lookup.token;
            _showLookup('查词', '<div class="lookup-loading">正在查询本地词库…</div>', info.rect);
            _runLookup(info.quote, token);
        }

        async function _runLookup(text, token) {
            try {
                const r = await api().lookup_word(text);
                if (token !== _lookup.token) return;
                _renderDictionary(r);
            } catch (e) {
                if (token !== _lookup.token) return;
                _showLookup('查词', '<div class="lookup-empty">查询失败</div>', _lookup.info && _lookup.info.rect);
            }
        }

        function _translationLines(text) {
            return String(text || '').split(/;\s*/).filter(Boolean)
                .map(function(line) { return '<div class="lookup-line">' + escapeHtml(line) + '</div>'; })
                .join('');
        }

        function _lookupSuggestions(words) {
            if (!words || !words.length) return '';
            return '<div class="lookup-sugg-title">相近词</div><div class="lookup-sugg">' +
                words.map(function(w) {
                    return '<span class="lookup-chip" data-action="word" data-word="' +
                        escapeAttr(w) + '">' + escapeHtml(w) + '</span>';
                }).join('') + '</div>';
        }

        function _renderDictionary(r) {
            if (!r || !r.success) {
                _showLookup('查词', '<div class="lookup-empty">' + escapeHtml((r && r.error) || '查询失败') + '</div>',
                    _lookup.info && _lookup.info.rect);
                return;
            }
            if (r.entries && r.entries.length) {
                _lookup.plain = r.entries.map(function(item) {
                    return item.word + (item.phonetic ? ' /' + item.phonetic + '/' : '') + '\n' + item.translation;
                }).join('\n\n');
                const html = '<div class="lookup-query">包含「' + escapeHtml(r.word) + '」的词条</div>' +
                    r.entries.map(function(item) {
                        return '<div class="lookup-entry">' +
                            '<div class="lookup-word">' + escapeHtml(item.word) + '</div>' +
                            (item.phonetic ? '<div class="lookup-phonetic">/' + escapeHtml(item.phonetic) + '/</div>' : '') +
                            '<div class="lookup-trans">' + _translationLines(item.translation) + '</div>' +
                            '</div>';
                    }).join('') +
                    '<div class="lookup-actions"><button class="lookup-btn" data-action="copy">复制全部</button></div>';
                _showLookup('查词', html, _lookup.info && _lookup.info.rect);
                return;
            }
            if (!r.found) {
                _lookup.plain = '';
                const html = '<div class="lookup-word">' + escapeHtml(r.word || '') + '</div>' +
                    '<div class="lookup-empty">本地词库未收录这个词</div>' +
                    _lookupSuggestions(r.suggestions);
                _showLookup('查词', html, _lookup.info && _lookup.info.rect);
                return;
            }
            _lookup.plain = r.word + (r.phonetic ? ' /' + r.phonetic + '/' : '') + '\n' + r.translation;
            const html = '<div class="lookup-word">' + escapeHtml(r.word) + '</div>' +
                (r.phonetic ? '<div class="lookup-phonetic">/' + escapeHtml(r.phonetic) + '/</div>' : '') +
                '<div class="lookup-trans">' + _translationLines(r.translation) + '</div>' +
                _lookupSuggestions(r.suggestions) +
                '<div class="lookup-actions"><button class="lookup-btn" data-action="copy">复制释义</button></div>';
            _showLookup('查词', html, _lookup.info && _lookup.info.rect);
        }

        function translateSelection(info) {
            if (!info || !info.quote) return;
            _lookup.mode = 'translate';
            _lookup.info = info;
            _lookup.plain = '';
            const token = ++_lookup.token;
            _showLookup('翻译', '<div class="lookup-loading">正在匹配离线词库…</div>', info.rect);
            _runTranslate(info.quote, false, token);
        }

        async function _runTranslate(text, online, token) {
            try {
                const r = await api().translate_text(text, !!online);
                if (token !== _lookup.token) return;
                _renderTranslation(r, online);
            } catch (e) {
                if (token !== _lookup.token) return;
                _showLookup('翻译', '<div class="lookup-empty">翻译失败</div>', _lookup.info && _lookup.info.rect);
            }
        }

        function _glossList(glosses) {
            if (!glosses || !glosses.length) return '';
            return '<div class="lookup-sugg-title">逐词释义</div>' + glosses.map(function(item) {
                return '<div class="lookup-gloss">' +
                    '<span class="lookup-gloss-word">' + escapeHtml(item.word) + '</span>' +
                    (item.phonetic ? '<span class="lookup-gloss-phonetic">/' + escapeHtml(item.phonetic) + '/</span>' : '') +
                    '<div class="lookup-gloss-trans">' + escapeHtml(item.translation) + '</div>' +
                    '</div>';
            }).join('');
        }

        function _renderTranslation(r, online) {
            if (!r || !r.success) {
                _showLookup('翻译', '<div class="lookup-empty">' + escapeHtml((r && r.error) || '翻译失败') + '</div>',
                    _lookup.info && _lookup.info.rect);
                return;
            }
            if (r.mode === 'dictionary') {
                _lookup.plain = r.word + (r.phonetic ? ' /' + r.phonetic + '/' : '') + '\n' + r.translation;
                const html = '<div class="lookup-word">' + escapeHtml(r.word) + '</div>' +
                    (r.phonetic ? '<div class="lookup-phonetic">/' + escapeHtml(r.phonetic) + '/</div>' : '') +
                    '<div class="lookup-trans">' + _translationLines(r.translation) + '</div>' +
                    '<div class="lookup-note">离线词典释义</div>' +
                    '<div class="lookup-actions"><button class="lookup-btn" data-action="copy">复制释义</button></div>';
                _showLookup('翻译', html, _lookup.info && _lookup.info.rect);
                return;
            }
            if (r.mode === 'online' && r.translation) {
                _lookup.plain = r.translation;
                const html = '<div class="lookup-result">' + escapeHtml(r.translation) + '</div>' +
                    '<div class="lookup-note">由 ' + escapeHtml(r.provider || '在线服务') + ' 提供</div>' +
                    _glossList(r.glosses) +
                    '<div class="lookup-actions"><button class="lookup-btn" data-action="copy">复制译文</button></div>';
                _showLookup('翻译', html, _lookup.info && _lookup.info.rect);
                return;
            }
            let html = '';
            if (r.online_error) html += '<div class="lookup-warn">' + escapeHtml(r.online_error) + '</div>';
            html += _glossList(r.glosses);
            if (!r.glosses || !r.glosses.length) {
                html += '<div class="lookup-empty">离线词库没有可用的逐词释义</div>';
            }
            if (!online) {
                html += '<div class="lookup-actions">' +
                    '<button class="lookup-btn primary" data-action="online">联网翻译</button>' +
                    '</div><div class="lookup-note">联网翻译会把选中文字发送到公共翻译接口</div>';
            }
            _showLookup('翻译', html, _lookup.info && _lookup.info.rect);
        }

        function lookupOnlineTranslate() {
            if (!_lookup.info || !_lookup.info.quote) return;
            const token = ++_lookup.token;
            _showLookup('翻译', '<div class="lookup-loading">正在联网翻译…</div>', _lookup.info.rect);
            _runTranslate(_lookup.info.quote, true, token);
        }

        function copyLookupText() {
            if (!_lookup.plain) return;
            copyToClipboard(_lookup.plain);
            showToast('已复制');
        }

        function _setupLookup() {
            const pop = _lookupPop();
            if (!pop || _lookup.bound) return;
            _lookup.bound = true;
            pop.addEventListener('click', function(e) {
                const target = e.target.closest('[data-action]');
                if (!target) return;
                const action = target.dataset.action;
                if (action === 'copy') copyLookupText();
                else if (action === 'online') lookupOnlineTranslate();
                else if (action === 'word' && target.dataset.word) {
                    const word = target.dataset.word;
                    if (_lookup.info) _lookup.info.quote = word;
                    const token = ++_lookup.token;
                    _showLookup('查词', '<div class="lookup-loading">正在查询…</div>', _lookup.info && _lookup.info.rect);
                    _runLookup(word, token);
                }
            });
            document.addEventListener('mousedown', function(e) {
                if (!pop.classList.contains('active')) return;
                if (pop.contains(e.target) || (e.target.closest && e.target.closest('#selBar'))) return;
                closeLookupPop();
            });
            document.addEventListener('keydown', function(e) {
                if (e.key === 'Escape' && pop.classList.contains('active')) closeLookupPop();
            });
            document.addEventListener('scroll', function(e) {
                if (!pop.classList.contains('active')) return;
                if (e.target && e.target.id === 'readerContent') closeLookupPop();
            }, true);
        }

        _setupLookup();
