// ============================================================
// common/library-extras.js —— 书库增强：标签 / 收藏 / 阅读状态 / 元数据与封面
// 经典脚本，顶层函数保持全局可见，供内联 onclick 与其它页面脚本调用。
// 依赖 bookshelf.js 的 books / loadDashboard / hideContextMenu 等全局符号。
// ============================================================

let libraryTags = [];
let _editingBookName = null;
let _pendingCover = null;          // { base64, filename, dataUrl }
let _pendingCoverClear = false;

// ── 渲染辅助（供四个布局的卡片/行复用） ──

function bookIconText(book) {
    if (!book) return '?';
    return book.cover ? '' : (book.cover_char || '?');
}

function bookCoverStyle(book, c1, c2) {
    if (book && book.cover) {
        var url = String(book.cover).replace(/'/g, '%27');
        return "background-image:url('" + url + "');background-size:cover;background-position:center;";
    }
    return 'background:linear-gradient(135deg,' + c1 + ',' + c2 + ')';
}

function applyBookCoverToElement(el, book, c1, c2) {
    if (!el) return;
    if (book && book.cover) {
        el.style.background = '';
        el.style.backgroundImage = "url('" + String(book.cover).replace(/'/g, '%27') + "')";
        el.style.backgroundSize = 'cover';
        el.style.backgroundPosition = 'center';
        el.textContent = '';
    } else {
        el.style.backgroundImage = '';
        el.style.background = 'linear-gradient(135deg,' + c1 + ',' + c2 + ')';
        el.textContent = book ? (book.cover_char || '?') : '?';
    }
}

function tagColor(tag) {
    if (tag && /^#[0-9a-fA-F]{6}$/.test(tag.color || '')) return tag.color;
    var name = (tag && tag.name) || '';
    var h = 0;
    for (var i = 0; i < name.length; i++) h = ((h << 5) - h + name.charCodeAt(i)) | 0;
    h = Math.abs(h) % 360;
    return 'hsl(' + h + ',55%,58%)';
}

function bookTagsHtml(book, max) {
    var tags = (book && book.tags) || [];
    if (!tags.length) return '';
    var limit = max || 3;
    var parts = tags.slice(0, limit).map(function (tag) {
        return '<span class="bk-tag" style="color:' + tagColor(tag) + '">' + escapeHtml(tag.name) + '</span>';
    });
    if (tags.length > limit) {
        parts.push('<span class="bk-tag bk-tag-more">+' + (tags.length - limit) + '</span>');
    }
    return '<span class="bk-tags">' + parts.join('') + '</span>';
}

function bookBadgesHtml(book) {
    var out = '';
    if (book && book.is_favorite) out += '<span class="bk-fav" title="已收藏">★</span>';
    // 自动状态已由进度百分比体现，仅在用户手动指定状态时额外标注，避免每本书都挂标签
    if (book && book.reading_status && book.reading_status !== 'auto' && book.status_label) {
        out += '<span class="bk-status bk-status-' + escapeAttr(book.status || 'unread') + '">' +
            escapeHtml(book.status_label) + '</span>';
    }
    return out ? '<span class="bk-badges">' + out + '</span>' : '';
}

function bookStatusUpper(book) {
    var s = book && book.status;
    if (s === 'finished') return 'COMPLETE';
    if (s === 'unread') return 'PENDING';
    return 'ACTIVE';
}

function bookStatusShort(book) {
    var s = book && book.status;
    if (s === 'finished') return 'DONE';
    if (s === 'unread') return 'NEW';
    return 'ING';
}

function bookStatusColor(book) {
    var s = book && book.status;
    if (s === 'finished') return 'var(--success)';
    if (s === 'unread') return 'var(--warning)';
    return 'var(--accent)';
}

function bookStatusBg(book) {
    var s = book && book.status;
    if (s === 'finished') return 'rgba(0,184,148,0.15)';
    if (s === 'unread') return 'rgba(253,203,110,0.15)';
    return 'rgba(var(--accent-rgb,100,150,255),0.15)';
}

// ── 初始化：注入筛选控件、右键菜单与弹窗 ──

function _injectLibraryControls() {
    var sortEl = document.getElementById('sortBy');
    if (!sortEl) return;
    var anchor = document.getElementById('filterTag');
    if (!anchor) {
        sortEl.insertAdjacentHTML('beforebegin',
            '<select class="filter-select" id="filterTag" onchange="filterBooks()" title="按标签筛选"><option value="">全部标签</option></select>' +
            '<button class="filter-select" id="favFilter" onclick="toggleFavoriteFilter()" title="只看收藏">★</button>'
        );
    }
    var progressEl = document.getElementById('filterProgress');
    if (progressEl && progressEl.options[0]) progressEl.options[0].textContent = '全部状态';
}

function _injectContextMenuItems() {
    var menu = document.getElementById('contextMenu');
    if (!menu || document.getElementById('menuFav')) return;
    var firstDivider = menu.querySelector('.context-menu-divider');
    if (!firstDivider) return;
    firstDivider.insertAdjacentHTML('beforebegin',
        '<div class="context-menu-item" id="menuFav" onclick="toggleFavoriteFromContext()">☆ 收藏</div>' +
        '<div class="context-menu-item" onclick="openTagsFromContext()">🏷️ 标签...</div>' +
        '<div class="context-menu-item" onclick="openStatusFromContext()">📊 阅读状态...</div>' +
        '<div class="context-menu-item" onclick="openMetadataFromContext()">🖼️ 编辑信息与封面...</div>' +
        '<div class="context-menu-item" onclick="openTagManager()">🏷️ 管理标签...</div>' +
        '<div class="context-menu-divider"></div>'
    );
}

function _injectModals() {
    if (document.getElementById('bookMetaModal')) return;
    document.body.insertAdjacentHTML('beforeend',
        '<div class="modal-overlay" id="bookMetaModal">' +
        '<div class="modal" style="max-width:460px;">' +
        '<h2 id="bookMetaTitle">编辑书籍信息</h2>' +
        '<div id="bookMetaBody">' +
        '<label class="modal-input-label">显示名称</label>' +
        '<input class="modal-input" id="bookMetaName" maxlength="100" placeholder="留空则使用文件名">' +
        '<label class="modal-input-label" style="margin-top:10px;">作者</label>' +
        '<input class="modal-input" id="bookMetaAuthor" maxlength="100" placeholder="作者（可选）">' +
        '<label class="modal-input-label" style="margin-top:10px;">简介</label>' +
        '<textarea class="modal-input" id="bookMetaDesc" rows="3" maxlength="2000" placeholder="简介（可选）"></textarea>' +
        '<label class="modal-input-label" style="margin-top:12px;">自定义封面</label>' +
        '<div class="cover-editor">' +
        '<div class="cover-preview" id="bookMetaCover"></div>' +
        '<div class="cover-editor-actions">' +
        '<input class="cover-file-input" type="file" id="bookMetaCoverFile" accept="image/png,image/jpeg,image/gif,image/bmp,image/webp" onchange="onBookCoverSelected(this)">' +
        '<button class="btn btn-ghost" onclick="clearPendingBookCover()">移除封面</button>' +
        '</div></div>' +
        '</div>' +
        '<div class="modal-actions" style="margin-top:16px;">' +
        '<button class="btn btn-ghost" onclick="closeBookMetaModal()">取消</button>' +
        '<button class="btn btn-accent" onclick="saveBookMeta()">保存</button>' +
        '</div></div></div>' +

        '<div class="modal-overlay" id="bookTagsModal">' +
        '<div class="modal" style="max-width:420px;">' +
        '<h2>书籍标签</h2>' +
        '<div id="bookTagsBody"></div>' +
        '<div class="tag-add-row" style="margin-top:10px;">' +
        '<input class="modal-input" id="bookTagNewInput" maxlength="30" placeholder="新建标签...">' +
        '<button class="btn btn-ghost" onclick="createTagFromBookModal()">新建</button>' +
        '</div>' +
        '<div class="modal-actions" style="margin-top:16px;">' +
        '<button class="btn btn-ghost" onclick="closeBookTagsModal()">取消</button>' +
        '<button class="btn btn-accent" onclick="saveBookTags()">保存</button>' +
        '</div></div></div>' +

        '<div class="modal-overlay" id="bookStatusModal">' +
        '<div class="modal" style="max-width:360px;">' +
        '<h2>阅读状态</h2>' +
        '<div class="status-options" id="bookStatusBody"></div>' +
        '<p class="tag-empty" style="margin-top:8px;">「跟随进度」按阅读进度自动显示未读/阅读中/已读；手动选择后始终使用手动状态。</p>' +
        '<div class="modal-actions" style="margin-top:16px;">' +
        '<button class="btn btn-ghost" onclick="closeBookStatusModal()">取消</button>' +
        '<button class="btn btn-accent" onclick="saveBookStatus()">保存</button>' +
        '</div></div></div>' +

        '<div class="modal-overlay" id="tagManagerModal">' +
        '<div class="modal" style="max-width:420px;">' +
        '<h2>标签管理</h2>' +
        '<div class="tag-manager-list" id="tagManagerList"></div>' +
        '<div class="tag-add-row">' +
        '<input class="modal-input" id="tagNewInput" maxlength="30" placeholder="新建标签...">' +
        '<button class="btn btn-ghost" onclick="createTagFromManager()">新建</button>' +
        '</div>' +
        '<div class="modal-actions" style="margin-top:16px;">' +
        '<button class="btn btn-ghost" onclick="closeTagManager()">关闭</button>' +
        '</div></div></div>'
    );
}

function initLibraryExtras() {
    _injectLibraryControls();
    _injectContextMenuItems();
    _injectModals();
}

// ── 标签数据与筛选 ──

async function refreshLibraryTags() {
    if (!api()) return;
    try {
        libraryTags = (await api().get_tags()) || [];
    } catch (e) {
        libraryTags = [];
    }
    populateTagFilter();
    var manager = document.getElementById('tagManagerModal');
    if (manager && manager.classList.contains('active')) renderTagManager();
}

function populateTagFilter() {
    var sel = document.getElementById('filterTag');
    if (!sel) return;
    var current = sel.value;
    var options = ['<option value="">全部标签</option>'];
    libraryTags.forEach(function (tag) {
        options.push('<option value="' + tag.id + '">' + escapeHtml(tag.name) + ' (' + (tag.book_count || 0) + ')</option>');
    });
    sel.innerHTML = options.join('');
    sel.value = current;
    if (sel.value !== current) sel.value = '';
}

function toggleFavoriteFilter() {
    var btn = document.getElementById('favFilter');
    if (!btn) return;
    btn.classList.toggle('active');
    renderBookList();
}

async function reloadLibrary() {
    _shelfDirty = true;
    try {
        await loadDashboard();
    } catch (e) {
        try { await loadBooks(); } catch (e2) { /* ignore */ }
    }
    await refreshLibraryTags();
}

// ── 收藏 / 状态 / 标签 右键操作 ──

function toggleFavoriteFromContext() {
    var name = contextMenuBook;
    hideContextMenu();
    if (!name) return;
    var book = books.find(function (b) { return b.name === name; });
    var next = !(book && book.is_favorite);
    api().set_book_favorite(name, next).then(function (r) {
        if (r && r.success) {
            showToast(next ? '已收藏' : '已取消收藏');
            reloadLibrary();
        } else {
            showToast((r && r.error) || '操作失败');
        }
    }).catch(function () { showToast('操作失败'); });
}

function openTagsFromContext() {
    var name = contextMenuBook;
    hideContextMenu();
    if (name) openBookTags(name);
}

function openStatusFromContext() {
    var name = contextMenuBook;
    hideContextMenu();
    if (name) openBookStatus(name);
}

function openMetadataFromContext() {
    var name = contextMenuBook;
    hideContextMenu();
    if (name) openBookMetadata(name);
}

// ── 标签编辑（单本书） ──

async function openBookTags(bookName) {
    _editingBookName = bookName;
    await refreshLibraryTags();
    var book = books.find(function (b) { return b.name === bookName; });
    _renderBookTagsBody(bookName, (book && book.tag_ids) || []);
    document.getElementById('bookTagNewInput').value = '';
    document.getElementById('bookTagsModal').classList.add('active');
}

function _renderBookTagsBody(bookName, checkedIds) {
    var box = document.getElementById('bookTagsBody');
    if (!box) return;
    if (!libraryTags.length) {
        box.innerHTML = '<p class="tag-empty">还没有标签，先在下方新建一个。</p>';
        return;
    }
    var checked = {};
    (checkedIds || []).forEach(function (id) { checked[String(id)] = true; });
    box.innerHTML = libraryTags.map(function (tag) {
        var isChecked = checked[String(tag.id)] ? ' checked' : '';
        return '<label class="tag-check"><input type="checkbox" value="' + tag.id + '"' + isChecked + '>' +
            '<span class="tag-dot" style="background:' + tagColor(tag) + '"></span>' +
            escapeHtml(tag.name) + '</label>';
    }).join('');
}

function closeBookTagsModal() {
    document.getElementById('bookTagsModal').classList.remove('active');
    _editingBookName = null;
}

async function saveBookTags() {
    if (!_editingBookName) return;
    var ids = [];
    document.querySelectorAll('#bookTagsBody input[type="checkbox"]:checked').forEach(function (el) {
        ids.push(Number(el.value));
    });
    try {
        var r = await api().set_book_tags(_editingBookName, ids);
        if (r && r.success) {
            showToast('标签已更新');
            closeBookTagsModal();
            reloadLibrary();
        } else {
            showToast((r && r.error) || '保存失败');
        }
    } catch (e) { showToast('保存失败'); }
}

async function createTagFromBookModal() {
    var input = document.getElementById('bookTagNewInput');
    var name = (input.value || '').trim();
    if (!name) { showToast('标签名不能为空'); return; }
    var checked = [];
    document.querySelectorAll('#bookTagsBody input[type="checkbox"]:checked').forEach(function (el) {
        checked.push(Number(el.value));
    });
    try {
        var r = await api().create_tag(name, '');
        if (!r || !r.success) { showToast((r && r.error) || '创建失败'); return; }
        input.value = '';
        await refreshLibraryTags();
        checked.push(r.tag.id);
        _renderBookTagsBody(_editingBookName, checked);
    } catch (e) { showToast('创建失败'); }
}

// ── 阅读状态编辑 ──

const BOOK_STATUS_OPTIONS = [
    { value: 'auto', label: '跟随进度（自动）' },
    { value: 'unread', label: '未读' },
    { value: 'reading', label: '阅读中' },
    { value: 'finished', label: '已读' },
];

function openBookStatus(bookName) {
    _editingBookName = bookName;
    var book = books.find(function (b) { return b.name === bookName; });
    var current = (book && book.reading_status) || 'auto';
    var box = document.getElementById('bookStatusBody');
    box.innerHTML = BOOK_STATUS_OPTIONS.map(function (opt) {
        var checked = opt.value === current ? ' checked' : '';
        return '<label class="status-option"><input type="radio" name="bookStatusRadio" value="' + opt.value + '"' + checked + '>' +
            opt.label + '</label>';
    }).join('');
    document.getElementById('bookStatusModal').classList.add('active');
}

function closeBookStatusModal() {
    document.getElementById('bookStatusModal').classList.remove('active');
    _editingBookName = null;
}

async function saveBookStatus() {
    if (!_editingBookName) return;
    var el = document.querySelector('#bookStatusBody input[name="bookStatusRadio"]:checked');
    if (!el) return;
    try {
        var r = await api().set_reading_status(_editingBookName, el.value);
        if (r && r.success) {
            showToast('阅读状态已更新');
            closeBookStatusModal();
            reloadLibrary();
        } else {
            showToast((r && r.error) || '保存失败');
        }
    } catch (e) { showToast('保存失败'); }
}

// ── 标签管理 ──

function openTagManager() {
    if (typeof hideContextMenu === 'function') hideContextMenu();
    refreshLibraryTags().then(function () {
        renderTagManager();
        document.getElementById('tagNewInput').value = '';
        document.getElementById('tagManagerModal').classList.add('active');
    });
}

function closeTagManager() {
    document.getElementById('tagManagerModal').classList.remove('active');
}

function renderTagManager() {
    var box = document.getElementById('tagManagerList');
    if (!box) return;
    if (!libraryTags.length) {
        box.innerHTML = '<p class="tag-empty">还没有标签，在下方新建一个。</p>';
        return;
    }
    box.innerHTML = libraryTags.map(function (tag) {
        return '<div class="tag-manager-row">' +
            '<span class="tag-dot" style="background:' + tagColor(tag) + '"></span>' +
            '<span class="tag-manager-name">' + escapeHtml(tag.name) + '</span>' +
            '<span class="tag-manager-count">' + (tag.book_count || 0) + ' 本</span>' +
            '<button class="tag-mini-btn" onclick="renameTagPrompt(' + tag.id + ')">重命名</button>' +
            '<button class="tag-mini-btn danger" onclick="deleteTagConfirm(' + tag.id + ')">删除</button>' +
            '</div>';
    }).join('');
}

async function createTagFromManager() {
    var input = document.getElementById('tagNewInput');
    var name = (input.value || '').trim();
    if (!name) { showToast('标签名不能为空'); return; }
    try {
        var r = await api().create_tag(name, '');
        if (!r || !r.success) { showToast((r && r.error) || '创建失败'); return; }
        input.value = '';
        await refreshLibraryTags();
        renderTagManager();
    } catch (e) { showToast('创建失败'); }
}

function renameTagPrompt(tagId) {
    var tag = libraryTags.find(function (t) { return t.id === tagId; });
    if (!tag) return;
    showPrompt('重命名标签', '请输入新的标签名称：', tag.name, async function (value) {
        if (value === null || value === undefined) return;
        var name = value.trim();
        if (!name) { showToast('标签名不能为空'); return; }
        try {
            var r = await api().update_tag(tagId, name, tag.color || '');
            if (r && r.success) {
                await refreshLibraryTags();
                renderTagManager();
                showToast('标签已重命名');
            } else {
                showToast((r && r.error) || '重命名失败');
            }
        } catch (e) { showToast('重命名失败'); }
    });
}

function deleteTagConfirm(tagId) {
    var tag = libraryTags.find(function (t) { return t.id === tagId; });
    if (!tag) return;
    showConfirm('删除标签', '确定删除标签「' + tag.name + '」吗？\n\n书籍不会被删除，只会解除该标签。', async function () {
        try {
            var r = await api().delete_tag(tagId);
            if (r && r.success) {
                await refreshLibraryTags();
                renderTagManager();
                reloadLibrary();
                showToast('标签已删除');
            } else {
                showToast((r && r.error) || '删除失败');
            }
        } catch (e) { showToast('删除失败'); }
    });
}

// ── 元数据与自定义封面 ──

function openBookMetadata(bookName) {
    var book = books.find(function (b) { return b.name === bookName; });
    if (!book) { showToast('未找到书籍'); return; }
    _editingBookName = bookName;
    _pendingCover = null;
    _pendingCoverClear = false;
    document.getElementById('bookMetaTitle').textContent = (book.display_name || book.name) + ' — 编辑信息';
    document.getElementById('bookMetaName').value = book.display_name || '';
    document.getElementById('bookMetaAuthor').value = book.author || '';
    document.getElementById('bookMetaDesc').value = book.description || '';
    document.getElementById('bookMetaCoverFile').value = '';
    _setCoverPreview(book.cover || '', book);
    document.getElementById('bookMetaModal').classList.add('active');
}

function _setCoverPreview(dataUrl, book) {
    var box = document.getElementById('bookMetaCover');
    if (dataUrl) {
        box.style.background = '';
        box.textContent = '';
        box.innerHTML = '<img src="' + escapeAttr(dataUrl) + '" alt="封面">';
        return;
    }
    var colors = book ? getBookColor(book.name) : ['#666', '#888'];
    box.innerHTML = '';
    box.style.background = 'linear-gradient(135deg,' + colors[0] + ',' + colors[1] + ')';
    box.textContent = book ? (book.cover_char || '?') : '?';
}

function closeBookMetaModal() {
    document.getElementById('bookMetaModal').classList.remove('active');
    _editingBookName = null;
    _pendingCover = null;
    _pendingCoverClear = false;
}

function onBookCoverSelected(input) {
    var file = input.files && input.files[0];
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) {
        showToast('图片不能超过5MB');
        input.value = '';
        return;
    }
    var reader = new FileReader();
    reader.onload = function () {
        var result = String(reader.result || '');
        var comma = result.indexOf(',');
        if (comma < 0) { showToast('读取图片失败'); return; }
        _pendingCover = {
            base64: result.substring(comma + 1),
            filename: file.name,
            dataUrl: result,
        };
        _pendingCoverClear = false;
        _setCoverPreview(result, null);
    };
    reader.onerror = function () { showToast('读取图片失败'); };
    reader.readAsDataURL(file);
}

function clearPendingBookCover() {
    _pendingCover = null;
    _pendingCoverClear = true;
    var book = books.find(function (b) { return b.name === _editingBookName; });
    _setCoverPreview('', book);
    document.getElementById('bookMetaCoverFile').value = '';
}

async function saveBookMeta() {
    if (!_editingBookName) return;
    var name = _editingBookName;
    var payload = {
        display_name: document.getElementById('bookMetaName').value,
        author: document.getElementById('bookMetaAuthor').value,
        description: document.getElementById('bookMetaDesc').value,
    };
    try {
        var r = await api().update_book_metadata(name, payload);
        if (!r || !r.success) { showToast((r && r.error) || '保存失败'); return; }
        if (_pendingCover) {
            var cr = await api().set_book_cover(name, _pendingCover.base64, _pendingCover.filename);
            if (!cr || !cr.success) { showToast((cr && cr.error) || '封面保存失败'); return; }
        } else if (_pendingCoverClear) {
            var dr = await api().clear_book_cover(name);
            if (!dr || !dr.success) { showToast((dr && dr.error) || '封面清除失败'); return; }
        }
        showToast('书籍信息已保存');
        closeBookMetaModal();
        reloadLibrary();
    } catch (e) { showToast('保存失败'); }
}

// ── 启动挂载 ──

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initLibraryExtras);
} else {
    initLibraryExtras();
}
window.addEventListener('pywebviewready', function () { refreshLibraryTags(); });
