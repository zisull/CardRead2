// ============================================================
// pages/card_note.js —— .cardnotes 悬浮卡片窗
// 经典脚本 + defer；编辑的是独立文件，不与便签库隐式同步。
// ============================================================
(function() {
    var CARD_COLORS = ['', '#e74c3c', '#f39c12', '#2ecc71', '#3498db', '#9b59b6'];
    var SAVE_DELAY = 800;
    var SAVE_TIMEOUT = 15000;

    var cardPath = '';
    var note = {};
    var style = {};
    var winState = {};
    var mode = 'readonly';
    var reason = '';
    var editable = false;
    var isEditing = false;
    var isOnTop = false;
    var dirty = false;
    var lastSaved = '';
    var saveTimer = null;
    var saveChain = Promise.resolve();

    var contentArea = document.getElementById('contentArea');
    var editArea = document.getElementById('editArea');
    var titleBar = document.getElementById('titleBar');
    var noteTitleEl = document.getElementById('noteTitle');
    var noticeEl = document.getElementById('cardNotice');
    var statusEl = document.getElementById('statusText');
    var colorDot = document.getElementById('colorDot');

    // ── 基础 ──

    function setStatus(text) {
        if (statusEl) statusEl.textContent = text;
    }

    function cardToast(msg) {
        var el = document.getElementById('toast');
        if (!el) return;
        el.textContent = msg;
        el.classList.add('show');
        clearTimeout(el._timer);
        el._timer = setTimeout(function() { el.classList.remove('show'); }, 2600);
    }

    function currentContent() {
        return isEditing ? editArea.value : (note.content || '');
    }

    function notePayload() {
        return {
            id: note.id || '', title: note.title || '',
            content: currentContent(), color: note.color || '',
            group: note.group || '', created_at: note.created_at || ''
        };
    }

    function snapshotOf(payload) {
        return JSON.stringify({
            id: payload.id || '', title: payload.title || '',
            content: payload.content || '', color: payload.color || '',
            group: payload.group || '', created_at: payload.created_at || ''
        });
    }

    function snapshot() {
        return snapshotOf(notePayload());
    }

    function applyFontStyle() {
        var root = document.documentElement.style;
        if (style.font_family) root.setProperty('--cardnote-font', style.font_family + ", 'Microsoft YaHei', sans-serif");
        if (style.font_size) root.setProperty('--cardnote-size', Math.max(9, Math.min(40, Number(style.font_size) || 13)) + 'px');
    }

    function applyColorDot() {
        if (!colorDot) return;
        var color = note.color || '';
        colorDot.style.background = CARD_COLORS.indexOf(color) > 0 ? color : 'var(--accent)';
    }

    // ── 渲染 ──

    function processCheckboxes() {
        var boxes = contentArea.querySelectorAll('input[type="checkbox"]');
        boxes.forEach(function(box, idx) {
            box.dataset.cbIndex = idx;
            box.style.cursor = 'pointer';
            box.onclick = handleCheckboxClick;
        });
    }

    function handleCheckboxClick(e) {
        if (!editable) return;
        var box = e.target;
        var idx = parseInt(box.dataset.cbIndex, 10);
        if (isNaN(idx)) return;
        var lines = (note.content || '').split('\n');
        var count = 0;
        for (var i = 0; i < lines.length; i++) {
            var match = lines[i].match(/^(\s*[-*+]\s+)\[([ xX])\](.*)/);
            if (!match) continue;
            if (count === idx) {
                lines[i] = match[1] + '[' + (box.checked ? 'x' : ' ') + ']' + match[3];
                note.content = lines.join('\n');
                scheduleSave();
                if (isEditing) editArea.value = note.content;
                break;
            }
            count++;
        }
    }

    async function renderMarkdown(text) {
        var html = '';
        try {
            html = await api().render_markdown(text || '');
        } catch (e) {
            html = '<pre>' + escapeHtml(text || '') + '</pre>';
        }
        contentArea.innerHTML = html || '';
        contentArea.querySelectorAll('pre code').forEach(function(block) {
            if (typeof hljs !== 'undefined' && !block.classList.contains('hljs')) {
                try { hljs.highlightElement(block); } catch (err) {}
            }
        });
        processCheckboxes();
    }

    function renderPlain(text) {
        contentArea.innerHTML = '<pre style="white-space:pre-wrap;word-break:break-word;background:transparent;border:none;padding:0;">'
            + escapeHtml(text || '') + '</pre>';
    }

    function renderCurrent() {
        if (!editable) {
            if (reason === 'unsupported_version') {
                renderMarkdown(note.content || '');
            } else {
                renderPlain(note.content || '');
            }
            return;
        }
        if (!note.content || !note.content.trim()) {
            contentArea.innerHTML = '<p style="color:var(--tip);opacity:0.5;font-size:12px;">空白便签，点右上角编辑。</p>';
            return;
        }
        renderMarkdown(note.content);
    }

    // ── 保存 ──

    function scheduleSave() {
        dirty = true;
        setStatus('未保存');
        clearTimeout(saveTimer);
        saveTimer = setTimeout(function() { persist(false); }, SAVE_DELAY);
    }

    // 所有保存串行执行：防抖保存、关闭前 flush、置顶写回不会互相抢状态
    function persist(force) {
        clearTimeout(saveTimer);
        saveTimer = null;
        saveChain = saveChain
            .then(function() { return doPersist(force); },
                  function() { return doPersist(force); })
            .catch(function(e) {
                dirty = true;
                setStatus('保存失败');
                cardToast('保存失败：' + describeError(e)
                    + '。窗口已保留，可点右上角“另存为”。');
                return false;
            });
        return saveChain;
    }

    function describeError(err) {
        if (!err) return '未知错误';
        if (typeof err === 'string') return err;
        return err.message || String(err);
    }

    async function doPersist(force) {
        if (!cardPath) {
            setStatus('保存失败');
            cardToast('没有可保存的文件路径，窗口已保留。');
            return false;
        }
        if (!editable) {
            setStatus('只读');
            return true;
        }
        var snap = snapshot();
        if (!force && snap === lastSaved) {
            dirty = false;
            setStatus('已保存');
            return true;
        }

        setStatus('保存中…');
        var payload = notePayload();
        var result = null;
        var timeoutId = null;
        try {
            var bridge = api();
            if (!bridge || typeof bridge.save_cardnote !== 'function') {
                throw new Error('保存服务未就绪');
            }
            var call = bridge.save_cardnote(cardPath, payload, style, winState);
            var timeout = new Promise(function(resolve) {
                timeoutId = setTimeout(function() {
                    resolve({ success: false, error: '保存超时' });
                }, SAVE_TIMEOUT);
            });
            result = await Promise.race([call, timeout]);
        } catch (e) {
            result = { success: false, error: describeError(e) };
        } finally {
            clearTimeout(timeoutId);
        }

        if (result && result.success) {
            note.content = payload.content;
            lastSaved = snapshotOf(payload);
            dirty = snapshot() !== lastSaved;
            if (dirty) {
                setStatus('未保存');
                scheduleSave();
            } else {
                setStatus('已保存');
            }
            return true;
        }

        if (result && result.readonly) {
            editable = false;
            mode = 'readonly';
            reason = 'readonly';
            isEditing = false;
            editArea.style.display = 'none';
            contentArea.style.display = '';
            document.getElementById('editBtn').style.display = 'none';
            document.getElementById('saveBtn').style.display = 'none';
            noticeEl.style.display = '';
            noticeEl.textContent = result.error || '文件只读，不会覆盖原文件';
            setStatus('只读');
            cardToast('文件只读，未保存。可点右上角“另存为”。');
            return false;
        }

        dirty = true;
        setStatus('保存失败');
        var message = (result && result.error) ? ('保存失败：' + result.error) : '保存失败';
        cardToast(message + '。窗口已保留，可点右上角“另存为”。');
        return false;
    }

    // ── 编辑 ──

    function toggleEdit() {
        if (!editable) return;
        if (isEditing) {
            saveAndPreview();
            return;
        }
        isEditing = true;
        editArea.value = note.content || '';
        contentArea.style.display = 'none';
        editArea.style.display = 'block';
        document.getElementById('editBtn').style.display = 'none';
        document.getElementById('saveBtn').style.display = '';
        editArea.focus();
    }

    async function saveAndPreview() {
        if (!isEditing) return;
        note.content = editArea.value;
        if (!note.title || note.title === '空白便签') {
            note.title = deriveTitle(note.content);
        }
        noteTitleEl.textContent = note.title || '便签';
        isEditing = false;
        editArea.style.display = 'none';
        contentArea.style.display = '';
        document.getElementById('editBtn').style.display = '';
        document.getElementById('saveBtn').style.display = 'none';
        renderCurrent();
        await persist(true);
    }

    function deriveTitle(text) {
        if (!text) return '空白便签';
        var lines = text.split('\n');
        for (var i = 0; i < lines.length; i++) {
            var line = lines[i].trim();
            if (!line) continue;
            var clean = line.replace(/^#+\s*/, '').trim();
            if (clean) return clean.substring(0, 40);
        }
        return '空白便签';
    }

    function setupTitleEdit() {
        noteTitleEl.addEventListener('dblclick', function() {
            if (!editable || isEditing) return;
            var input = document.createElement('input');
            input.type = 'text';
            input.value = note.title || '';
            input.style.cssText = 'flex:1;min-width:0;font-size:10px;color:var(--fg);background:var(--input-bg);border:1px solid var(--accent);border-radius:4px;padding:1px 5px;outline:none;';
            noteTitleEl.style.display = 'none';
            noteTitleEl.parentNode.insertBefore(input, noteTitleEl);
            input.focus();
            input.select();
            var done = false;
            function finish(commit) {
                if (done) return;
                done = true;
                if (commit) {
                    var value = input.value.trim();
                    if (value) note.title = value.substring(0, 40);
                    noteTitleEl.textContent = note.title || '便签';
                    try { api().set_cardnote_window_title(cardPath, note.title || '便签'); } catch (e) {}
                    scheduleSave();
                }
                input.remove();
                noteTitleEl.style.display = '';
            }
            input.addEventListener('keydown', function(e) {
                if (e.key === 'Enter') { e.preventDefault(); finish(true); }
                else if (e.key === 'Escape') { e.preventDefault(); finish(false); }
            });
            input.addEventListener('blur', function() { finish(true); });
        });
    }

    // ── 拖动 / 缩放 ──

    function setupDrag() {
        var dragging = false, jsDrag = false, nativeDrag = true;
        var lastX = 0, lastY = 0, dx = 0, dy = 0, throttle = null;

        function beginJsDrag(x, y) { jsDrag = true; lastX = x; lastY = y; dx = 0; dy = 0; }
        function onMove(e) {
            if (!jsDrag) return;
            dx += e.screenX - lastX;
            dy += e.screenY - lastY;
            lastX = e.screenX;
            lastY = e.screenY;
            if (!throttle) {
                throttle = requestAnimationFrame(function() {
                    if (dx || dy) api().move_cardnote_window(cardPath, dx, dy);
                    dx = 0; dy = 0; throttle = null;
                });
            }
        }
        function endGesture() {
            dragging = false; jsDrag = false;
            document.body.classList.remove('window-dragging');
            document.removeEventListener('mousemove', onMove);
            document.removeEventListener('mouseup', endGesture);
            if (throttle) { cancelAnimationFrame(throttle); throttle = null; }
            if (cardPath) { try { api().finish_cardnote_drag(cardPath); } catch (e) {} }
            dx = 0; dy = 0;
        }

        titleBar.addEventListener('dragstart', function(e) { e.preventDefault(); });
        titleBar.addEventListener('mousedown', function(e) {
            if (e.button !== 0) return;
            if (e.target.closest('.win-btn, button, input, textarea, select, a')) return;
            e.preventDefault();
            dragging = true;
            document.body.classList.add('window-dragging');
            document.addEventListener('mousemove', onMove);
            document.addEventListener('mouseup', endGesture);
            if (!nativeDrag) { beginJsDrag(e.screenX, e.screenY); return; }
            var sx = e.screenX, sy = e.screenY;
            Promise.resolve(api().start_cardnote_drag(cardPath)).then(function(ok) {
                if (ok) {
                    dragging = false;
                    document.body.classList.remove('window-dragging');
                } else if (dragging) {
                    nativeDrag = false;
                    beginJsDrag(sx, sy);
                }
            }).catch(function() {
                if (dragging) { nativeDrag = false; beginJsDrag(sx, sy); }
            });
        });
        window.addEventListener('blur', function() { if (dragging) endGesture(); });
    }

    function setupResize() {
        var handle = document.getElementById('resizeHandle');
        var resizing = false, startX = 0, startY = 0, startW = 0, startH = 0, throttle = null;
        handle.addEventListener('mousedown', async function(e) {
            e.preventDefault();
            e.stopPropagation();
            resizing = true;
            startX = e.screenX;
            startY = e.screenY;
            try {
                var size = await api().get_cardnote_window_size(cardPath);
                startW = size.width;
                startH = size.height;
            } catch (err) {
                startW = 360;
                startH = 480;
            }
        });
        document.addEventListener('mousemove', function(e) {
            if (!resizing) return;
            var w = Math.max(240, startW + (e.screenX - startX));
            var h = Math.max(220, startH + (e.screenY - startY));
            clearTimeout(throttle);
            throttle = setTimeout(function() { api().resize_cardnote_window(cardPath, w, h); }, 30);
        });
        document.addEventListener('mouseup', function() { resizing = false; });
    }

    // ── 窗口按钮 ──

    function setupPin() {
        var topBtn = document.getElementById('topBtn');
        topBtn.classList.toggle('active', isOnTop);
        topBtn.title = isOnTop ? '取消置顶' : '置顶窗口';
        topBtn.addEventListener('click', async function() {
            try {
                var state = await api().toggle_cardnote_on_top(cardPath);
                isOnTop = !!state;
                winState.always_on_top = isOnTop;
                topBtn.classList.toggle('active', isOnTop);
                topBtn.title = isOnTop ? '取消置顶' : '置顶窗口';
                persist(true);
            } catch (e) {}
        });
    }

    function setupColor() {
        colorDot.title = '切换颜色';
        colorDot.addEventListener('click', function() {
            if (!editable) return;
            var idx = CARD_COLORS.indexOf(note.color || '');
            idx = idx < 0 ? 0 : (idx + 1) % CARD_COLORS.length;
            note.color = CARD_COLORS[idx];
            applyColorDot();
            scheduleSave();
        });
    }

    function requestClose() {
        persist(true).then(function(ok) {
            if (!ok) {
                cardToast('窗口已保留，可重试保存或点右上角“另存为”。');
                return;
            }
            try { api().close_cardnote_window(cardPath); } catch (e) {}
        });
    }

    function setupClose() {
        document.getElementById('closeBtn').addEventListener('click', requestClose);
    }

    function setupEditButtons() {
        document.getElementById('editBtn').addEventListener('click', toggleEdit);
        document.getElementById('saveBtn').addEventListener('click', saveAndPreview);
        editArea.addEventListener('input', function() { scheduleSave(); });
        editArea.addEventListener('keydown', function(e) {
            if (e.key === 'Tab') {
                e.preventDefault();
                var start = editArea.selectionStart;
                var end = editArea.selectionEnd;
                editArea.value = editArea.value.substring(0, start) + '    ' + editArea.value.substring(end);
                editArea.selectionStart = editArea.selectionEnd = start + 4;
                scheduleSave();
            } else if (e.key === 'Escape') {
                e.preventDefault();
                saveAndPreview();
            }
        });
    }

    function setupSaveAs() {
        document.getElementById('saveAsBtn').addEventListener('click', async function() {
            var payload = {
                id: note.id || '', title: note.title || '',
                content: currentContent(), color: note.color || '',
                group: note.group || '', created_at: note.created_at || ''
            };
            var oldPath = cardPath;
            var result = null;
            try {
                result = await api().save_cardnote_as(oldPath, payload, style, winState);
            } catch (e) {
                result = { success: false, error: String(e) };
            }
            if (!result || !result.success) {
                cardToast((result && result.error) || '另存失败');
                return;
            }
            if (result.cancelled) return;
            cardPath = result.path || oldPath;
            note = payload;
            editable = true;
            mode = 'editable';
            reason = '';
            noticeEl.style.display = 'none';
            document.getElementById('editBtn').style.display = '';
            try { api().rebind_cardnote_window(oldPath, cardPath); } catch (e) {}
            lastSaved = snapshot();
            dirty = false;
            setStatus('已保存');
            cardToast('已另存为 ' + cardPath);
        });
    }

    function setupImport() {
        var modal = document.getElementById('importModal');
        function hide() { modal.classList.remove('active'); }
        async function run(modeName) {
            hide();
            var result = null;
            try {
                result = await api().import_cardnote_to_library(cardPath, modeName);
            } catch (e) {
                result = { success: false, error: String(e) };
            }
            if (result && result.success) {
                cardToast(result.action === 'updated' ? '已覆盖便签库中的便签' : '已导入便签库');
            } else {
                cardToast((result && result.error) || '导入失败');
            }
        }
        document.getElementById('importBtn').addEventListener('click', async function() {
            var result = null;
            try {
                result = await api().import_cardnote_to_library(cardPath);
            } catch (e) {
                result = { success: false, error: String(e) };
            }
            if (result && result.success) {
                cardToast(result.action === 'updated' ? '已覆盖便签库中的便签' : '已导入便签库');
                return;
            }
            if (result && result.conflict) {
                var text = document.getElementById('importModalText');
                if (text) {
                    text.textContent = '便签库中已存在「' + ((result.existing && result.existing.title) || '同名便签')
                        + '」。覆盖会更新原便签，另存会创建一条新便签。';
                }
                modal.classList.add('active');
                return;
            }
            cardToast((result && result.error) || '导入失败');
        });
        document.getElementById('importOverwriteBtn').addEventListener('click', function() { run('overwrite'); });
        document.getElementById('importCopyBtn').addEventListener('click', function() { run('copy'); });
        document.getElementById('importCancelBtn').addEventListener('click', hide);
        document.getElementById('importModal').addEventListener('click', function(e) {
            if (e.target === modal) hide();
        });
    }

    function setupLinks() {
        contentArea.addEventListener('click', function(e) {
            var link = e.target.closest('a');
            if (link && link.href) {
                e.preventDefault();
                e.stopPropagation();
                try { api().open_url_in_browser(link.href); } catch (err) {}
            }
        });
    }

    window.requestCardNoteClose = requestClose;

    // ── 入口 ──

    window.initCardNote = function(payload) {
        payload = payload || {};
        cardPath = payload.path || '';
        note = payload.note || {};
        style = payload.style || {};
        winState = payload.window || {};
        mode = payload.mode || 'readonly';
        reason = payload.reason || '';
        editable = mode === 'editable';
        isOnTop = !!winState.always_on_top;

        applyThemeVars(style);
        applyFontStyle();
        applyColorDot();
        noteTitleEl.textContent = note.title || '便签';
        document.title = (note.title || '便签') + ' · 便签卡片';

        if (!editable) {
            noticeEl.style.display = '';
            noticeEl.textContent = payload.message || '只读打开，不会覆盖原文件';
            document.getElementById('editBtn').style.display = 'none';
            document.getElementById('saveBtn').style.display = 'none';
            setStatus('只读');
        } else {
            noticeEl.style.display = 'none';
            setStatus('已保存');
        }

        setupDrag();
        setupResize();
        setupPin();
        setupColor();
        setupClose();
        setupEditButtons();
        setupSaveAs();
        setupImport();
        setupLinks();
        setupTitleEdit();
        renderCurrent();

        lastSaved = snapshot();
        dirty = false;
    };
})();
