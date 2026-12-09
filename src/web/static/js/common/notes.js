// ============================================================
// common/notes.js —— 便签页：列表、搜索、分组、多选与增删改
// 由原 static/common.js 按职责拆分；仍是经典脚本，顶层函数保持全局可见，
// 供内联 onclick 与其它页面脚本直接调用，请勿改为 ES Module 或 IIFE。
// ============================================================

var _noteListData = [];
var _noteSelectedIds = new Set();
var _noteFilterGroup = '';
var _noteSearchQuery = '';

async function loadNotes() {
    try {
        if (_noteSearchQuery) {
            _noteListData = await api().search_notes(_noteSearchQuery);
        } else {
            _noteListData = await api().get_notes();
        }
        await loadNoteGroups();
        renderNotes();
    } catch (e) { showToast('加载便签失败'); }
}

async function loadNoteGroups() {
    try {
        var groups = await api().get_note_groups();
        var sel = document.getElementById('noteGroupFilter');
        if (!sel) return;
        var current = sel.value;
        var html = '<option value="">全部分组</option>';
        for (var i = 0; i < groups.length; i++) {
            html += '<option value="' + escapeHtml(groups[i]) + '">' + escapeHtml(groups[i]) + '</option>';
        }
        sel.innerHTML = html;
        sel.value = current;
    } catch (e) {}
}

function filterNotesByGroup() {
    var sel = document.getElementById('noteGroupFilter');
    _noteFilterGroup = sel ? sel.value : '';
    renderNotes();
}

function searchNotes() {
    var input = document.getElementById('noteSearchInput');
    _noteSearchQuery = input ? input.value : '';
    loadNotes();
}

function searchNotesKeydown(e) {
    if (e.key === 'Enter') {
        e.preventDefault();
        searchNotes();
    } else if (e.key === 'Escape') {
        var input = document.getElementById('noteSearchInput');
        if (input) { input.value = ''; }
        _noteSearchQuery = '';
        loadNotes();
    }
}

async function createNote() {
    try {
        var note = await api().create_note('');
        if (note && note.id) {
            _notesDirty = true;
            await api().open_note_editor(note.id);
            await loadNotes();
        }
    } catch (e) { showToast('创建便签失败'); }
}

async function addSampleNote() {
    try {
        await api().create_sample_note();
        _notesDirty = true;
        await loadNotes();
        showToast('示例便签已添加');
    } catch (e) { showToast('添加失败'); }
}

function toggleNoteSelectionByDrag(noteId, enabled) {
    if (enabled) {
        _noteSelectedIds.add(noteId);
    } else {
        _noteSelectedIds.delete(noteId);
    }
}

function initNoteDragSelect() {
    var list = document.getElementById('noteList');
    if (!list || list._dragSelectBound) {
        return;
    }
    list._dragSelectBound = true;
    var dragging = false;
    var dragMode = true;
    var lastTouchedId = null;
    list.addEventListener('pointerdown', function(e) {
        // 仅左键 + 按住 Ctrl 才进入拖拽多选，否则让点击事件正常冒泡（打开便签等）
        if (e.button !== 0 || !e.ctrlKey) {
            return;
        }
        var row = e.target.closest('.note-row');
        if (!row) {
            return;
        }
        // 点击 checkbox 时不进入拖拽多选，交由其自身 onclick 处理
        if (e.target.closest('input[type="checkbox"]')) {
            return;
        }
        dragging = true;
        dragMode = !_noteSelectedIds.has(row.dataset.noteId);
        lastTouchedId = row.dataset.noteId;
        _noteSelectedIds[dragMode ? 'add' : 'delete'](row.dataset.noteId);
        row.setPointerCapture && row.setPointerCapture(e.pointerId);
        renderNotes();
        e.preventDefault();
    });
    list.addEventListener('pointermove', function(e) {
        if (!dragging) {
            return;
        }
        // 拖拽过程中松开 Ctrl 则中止多选
        if (!e.ctrlKey) {
            return;
        }
        var row = e.target.closest('.note-row');
        if (!row || row.dataset.noteId === lastTouchedId) {
            return;
        }
        lastTouchedId = row.dataset.noteId;
        toggleNoteSelectionByDrag(row.dataset.noteId, dragMode);
        renderNotes();
    });
    var stopDrag = function() {
        dragging = false;
        lastTouchedId = null;
    };
    list.addEventListener('pointerup', stopDrag);
    list.addEventListener('pointercancel', stopDrag);
    list.addEventListener('pointerleave', stopDrag);
}

async function deleteNote(noteId) {
    showConfirm('删除便签', '确定要删除这个便签吗？\n此操作不可撤销。', async function() {
        try {
            var ok = await api().delete_note(noteId);
            if (ok) {
                _noteSelectedIds.delete(noteId);
                showToast('便签已删除');
                await loadNotes();
            } else {
                showToast('删除失败');
            }
        } catch (e) { showToast('删除失败'); }
    });
}

async function openNoteEditor(noteId) {
    try {
        await api().open_note_editor(noteId);
    } catch (e) { showToast('打开编辑器失败'); }
}

async function openNoteViewer(noteId) {
    try {
        await api().open_note_viewer(noteId);
    } catch (e) { showToast('打开展示窗口失败'); }
}

async function duplicateNote(noteId) {
    try {
        var result = await api().duplicate_note(noteId);
        if (result && result.success !== false) {
            await loadNotes();
            showToast('已复制便签');
        } else {
            showToast(result && result.error ? result.error : '复制失败');
        }
    } catch (e) { showToast('复制便签失败'); }
}

async function exportNoteMd(noteId) {
    try {
        var result = await api().export_note_md(noteId);
        if (result && result.success) {
            showToast('已导出: ' + (result.path || ''));
        } else if (result && result.error && result.error !== '用户取消') {
            showToast(result.error);
        }
    } catch (e) { showToast('导出失败'); }
}

async function exportNoteCardnotes(noteId) {
    try {
        var result = await api().export_note_cardnotes(noteId);
        if (result && result.success) {
            if (!result.cancelled) showToast('已导出卡片: ' + (result.path || ''));
        } else if (result && result.error && result.error !== '用户取消') {
            showToast(result.error);
        }
    } catch (e) { showToast('导出卡片失败'); }
}

async function updateNoteGroup(noteId, group) {
    try {
        await api().update_note(noteId, null, null, null, group);
        await loadNotes();
    } catch (e) { showToast('更新分组失败'); }
}

function startEditNoteGroup(noteId, currentGroup) {
    var groupEl = document.getElementById('noteGroup_' + noteId);
    if (!groupEl) return;
    var renamed = false;
    var input = document.createElement('input');
    input.type = 'text';
    input.value = currentGroup || '';
    input.placeholder = '分组';
    input.style.cssText = 'font-size:10px;color:var(--fg);background:var(--input-bg);border:1px solid var(--accent);border-radius:4px;padding:1px 5px;outline:none;width:60px;box-sizing:border-box;';
    input.addEventListener('keydown', function(e) {
        if (e.key === 'Enter') {
            e.preventDefault();
            if (!renamed) { renamed = true; updateNoteGroup(noteId, input.value); }
        } else if (e.key === 'Escape') {
            e.preventDefault();
            renamed = true;
            renderNotes();
        }
    });
    input.addEventListener('blur', function() {
        if (!renamed) { renamed = true; updateNoteGroup(noteId, input.value); }
    });
    groupEl.innerHTML = '';
    groupEl.appendChild(input);
    input.focus();
    input.select();
}

function getFilteredNotes() {
    var list = _noteListData;
    if (_noteFilterGroup) {
        list = list.filter(function(n) { return (n.group || '') === _noteFilterGroup; });
    }
    var sortSel = document.getElementById('noteSortBy');
    var sortBy = sortSel ? sortSel.value : 'updated';
    if (sortBy === 'title') {
        list = list.slice().sort(function(a, b) {
            var ta = (a.title || '空白便签').toLowerCase();
            var tb = (b.title || '空白便签').toLowerCase();
            return ta < tb ? -1 : (ta > tb ? 1 : 0);
        });
    } else if (sortBy === 'created') {
        list = list.slice().sort(function(a, b) {
            var ca = a.created_at || '';
            var cb = b.created_at || '';
            return ca < cb ? 1 : (ca > cb ? -1 : 0);
        });
    }
    // 默认 updated 已由后端按 updated_at 倒序返回
    return list;
}

function renderNotes() {
    var el = document.getElementById('noteList');
    var countEl = document.getElementById('noteCount');
    if (!el) return;

    var filtered = getFilteredNotes();
    var suffix = '';
    if (_noteSearchQuery) suffix += ' 搜索:' + _noteSearchQuery;
    if (_noteFilterGroup) suffix += ' [' + _noteFilterGroup + ']';
    if (countEl) countEl.textContent = filtered.length + ' 条' + suffix;

    if (filtered.length === 0) {
        el.innerHTML = '<div style="text-align:center;padding:60px 20px;color:var(--fg3);"><div style="font-size:40px;margin-bottom:12px;opacity:0.5;">' + ICONS.note + '</div><div style="font-size:13px;">' + (_noteSearchQuery ? '未找到匹配的便签' : '暂无便签') + '</div><div style="font-size:11px;margin-top:6px;opacity:0.6;">' + (_noteSearchQuery ? '换个关键词试试' : '点击「新建」或「示例」开始') + '</div></div>';
        return;
    }

    var parts = [];
    for (var i = 0; i < filtered.length; i++) {
        var note = filtered[i];
        var group = note.group || '';
        var selected = _noteSelectedIds.has(note.id);
        var title = escapeHtml(note.title || '空白便签');
        var preview = escapeHtml((note.content || '').substring(0, 200).replace(/^#+\s*/gm, '').replace(/[*_`~\[\]()]/g, '').substring(0, 80));
        var time = note.updated_at ? note.updated_at.replace('T', ' ').substring(0, 16) : '';

        parts.push('<div class="note-row' + (selected ? ' selected' : '') + '" data-note-id="' + note.id + '">');
        parts.push('<input type="checkbox" ' + (selected ? 'checked' : '') + ' onclick="event.stopPropagation();toggleNoteSelect(\'' + note.id + '\')" style="accent-color:var(--accent);flex-shrink:0;cursor:pointer;">');
        parts.push('<div style="flex:1;min-width:0;overflow:hidden;" onclick="openNoteEditor(\'' + note.id + '\')">');
        parts.push('<div class="note-row-title" id="noteTitle_' + note.id + '" ondblclick="event.stopPropagation();startEditNoteTitle(\'' + note.id + '\',\'' + escapeAttr(note.title || '空白便签') + '\')" title="双击编辑标题">' + title + '</div>');
        parts.push('<div class="note-row-preview">' + preview + '</div>');
        parts.push('</div>');
        parts.push('<div class="note-row-group" id="noteGroup_' + note.id + '" ondblclick="event.stopPropagation();startEditNoteGroup(\'' + note.id + '\',\'' + escapeAttr(group) + '\')" title="双击编辑分组">');
        if (group) {
            parts.push('<span class="note-row-group-tag">' + escapeHtml(group) + '</span>');
        } else {
            parts.push('<span style="font-size:10px;color:var(--fg3);opacity:0.3;">分组</span>');
        }
        parts.push('</div>');
        parts.push('<span class="note-row-time">' + escapeHtml(time) + '</span>');
        parts.push('<div style="display:flex;gap:4px;flex-shrink:0;">');
        parts.push('<button class="note-action-btn" onclick="event.stopPropagation();openNoteViewer(\'' + note.id + '\')" title="桌面展示">📌</button>');
        parts.push('<button class="note-action-btn" onclick="event.stopPropagation();duplicateNote(\'' + note.id + '\')" title="复制便签">📋</button>');
        parts.push('<button class="note-action-btn" onclick="event.stopPropagation();exportNoteMd(\'' + note.id + '\')" title="导出为 .md">💾</button>');
        parts.push('<button class="note-action-btn" onclick="event.stopPropagation();exportNoteCardnotes(\'' + note.id + '\')" title="导出为卡片文件 (.cardnotes)">🗂️</button>');
        parts.push('<button class="note-action-btn-danger" onclick="event.stopPropagation();deleteNote(\'' + note.id + '\')" title="删除">🗑️</button>');
        parts.push('</div>');
        parts.push('</div>');
    }
    el.innerHTML = parts.join('');
}

function toggleNoteSelect(noteId) {
    var row = document.querySelector('[data-note-id="' + noteId + '"]');
    if (!row) {
        if (_noteSelectedIds.has(noteId)) {
            _noteSelectedIds.delete(noteId);
        } else {
            _noteSelectedIds.add(noteId);
        }
        renderNotes();
        return;
    }
    var cb = row.querySelector('input[type="checkbox"]');
    if (_noteSelectedIds.has(noteId)) {
        _noteSelectedIds.delete(noteId);
        row.classList.remove('selected');
        if (cb) cb.checked = false;
    } else {
        _noteSelectedIds.add(noteId);
        row.classList.add('selected');
        if (cb) cb.checked = true;
    }
}

async function renameNote(noteId, newTitle) {
    try {
        var result = await api().update_note(noteId, null, null, newTitle);
        if (result && result.success) {
            await loadNotes();
        }
    } catch (e) { showToast('重命名失败'); }
}

function startEditNoteTitle(noteId, currentTitle) {
    var titleEl = document.getElementById('noteTitle_' + noteId);
    if (!titleEl) return;
    var renamed = false;
    var input = document.createElement('input');
    input.type = 'text';
    input.value = currentTitle;
    input.style.cssText = 'font-size:13px;font-weight:500;color:var(--fg);background:var(--input-bg);border:1px solid var(--accent);border-radius:4px;padding:1px 5px;outline:none;width:100%;box-sizing:border-box;';
    input.addEventListener('keydown', function(e) {
        if (e.key === 'Enter') {
            e.preventDefault();
            if (!renamed) { renamed = true; renameNote(noteId, input.value); }
        } else if (e.key === 'Escape') {
            e.preventDefault();
            renamed = true;
            renderNotes();
        }
    });
    input.addEventListener('blur', function() {
        if (!renamed) { renamed = true; renameNote(noteId, input.value); }
    });
    titleEl.innerHTML = '';
    titleEl.appendChild(input);
    input.focus();
    input.select();
}
