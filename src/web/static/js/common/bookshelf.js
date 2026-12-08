// ============================================================
// common/bookshelf.js —— 书架：加载/筛选/导入/打开/删除与右键菜单
// 由原 static/common.js 按职责拆分；仍是经典脚本，顶层函数保持全局可见，
// 供内联 onclick 与其它页面脚本直接调用，请勿改为 ES Module 或 IIFE。
// ============================================================

async function loadBooks() {
    try {
        books = await api().get_books();
        renderBookList();
    } catch (e) {
        showToast('加载书籍列表失败');
    }
}

async function loadDashboard() {
    try {
        const data = await api().get_dashboard_data();
        if (data && Array.isArray(data.books)) {
            books = data.books;
            renderBookList();
        } else {
            await loadBooks();
        }
        if (data && data.stats) {
            _cachedStats = data.stats;
            applyStats(data.stats);
        } else {
            await loadStats(true);
        }
    } catch (e) {
        try { await loadBooks(); } catch (e2) { showToast('加载书籍列表失败'); }
        try { await loadStats(true); } catch (e2) { /* ignore */ }
    }
}

function getFilteredBooks() {
    const searchEl = document.getElementById('searchInput');
    const formatEl = document.getElementById('filterFormat');
    const progressEl = document.getElementById('filterProgress');
    const sortEl = document.getElementById('sortBy');
    const tagEl = document.getElementById('filterTag');
    const favEl = document.getElementById('favFilter');
    const query = (searchEl ? searchEl.value : '').toLowerCase();
    const formatFilter = (formatEl ? formatEl.value : '').toUpperCase();
    const progressFilter = progressEl ? progressEl.value : '';
    const tagFilter = tagEl ? tagEl.value : '';
    const favoriteOnly = !!(favEl && favEl.classList.contains('active'));
    const sortBy = (sortEl ? sortEl.value : '') || 'recent';

    const filtered = books.filter(b => {
        if (query) {
            // 匹配 name/display_name（原逻辑，不分大小写）
            const nameMatch = b.name.toLowerCase().includes(query) || (b.display_name || '').toLowerCase().includes(query);
            // 匹配作者（书库增强字段）
            const authorMatch = (b.author || '').toLowerCase().includes(query);
            // 匹配拼音首字母（如「射雕英雄传」→ SDYXZ，输入 sdyxz 可命中）
            const initials = (b.pinyin_initials || '').toLowerCase();
            const initialsMatch = initials && initials.includes(query);
            // 匹配全拼音（如「射雕英雄传」→ shediaoyingxiongzhuan，输入 shediao 可命中）
            const fullPinyin = (b.pinyin_full || '').toLowerCase();
            const fullPinyinMatch = fullPinyin && fullPinyin.includes(query);
            if (!nameMatch && !authorMatch && !initialsMatch && !fullPinyinMatch) return false;
        }
        if (formatFilter && (b.format || 'TXT').toUpperCase() !== formatFilter) return false;
        if (favoriteOnly && !b.is_favorite) return false;
        if (tagFilter) {
            const tagIds = b.tag_ids || [];
            if (tagIds.indexOf(Number(tagFilter)) === -1) return false;
        }
        if (progressFilter) {
            // 手动状态优先；auto 时后端已按进度折算成 unread/reading/finished
            const status = b.status || 'unread';
            if (progressFilter === 'unread' && status !== 'unread') return false;
            if (progressFilter === 'reading' && status !== 'reading') return false;
            if (progressFilter === 'done' && status !== 'finished') return false;
        }
        return true;
    });

    filtered.sort((a, b) => {
        if (sortBy === 'name') {
            return (a.display_name || a.name).localeCompare(b.display_name || b.name, 'zh-CN');
        } else if (sortBy === 'progress') {
            return (parseInt(a.progress) || 0) - (parseInt(b.progress) || 0);
        } else if (sortBy === 'added') {
            return a.name.localeCompare(b.name, 'zh-CN');
        } else {
            const ta = a.last_read || '';
            const tb = b.last_read || '';
            if (ta && tb) return tb.localeCompare(ta);
            if (ta) return -1;
            if (tb) return 1;
            return (parseInt(b.progress) || 0) - (parseInt(a.progress) || 0);
        }
    });

    return filtered;
}

async function addBooks() {
    try {
        const paths = await api().open_file_dialog();
        if (paths && paths.length > 0) await importBooks(paths);
    } catch (e) { showToast('打开文件对话框失败'); }
}

async function importBooks(paths) {
    try {
        setStatus('正在导入 ' + paths.length + ' 本书籍...');
        var r = await api().import_books(paths);
        var added = (r && r.added) || 0;
        var errors = (r && r.errors) || [];
        var skipped = (r && r.skipped) || [];
        if (added > 0) {
            showToast('成功添加 ' + added + ' 本书籍' + (skipped.length > 0 ? '（跳过 ' + skipped.length + ' 本）' : ''));
            _cachedStats = null; _shelfDirty = true; _bookmarkDirty = true;
            await loadDashboard();
        } else if (errors.length > 0) {
            showToast('导入失败: ' + errors[0]);
        } else {
            showToast('未添加任何书籍');
        }
        setStatus('就绪');
    } catch (e) { showToast('导入异常'); setStatus('就绪'); }
}

async function openBook(name) {
    try {
        setStatus('正在打开书籍...');
        lastOpenedBook = name;
        const [, r] = await Promise.all([
            api().open_reader_window(name),
            api().open_book(name)
        ]);
        if (!r.success) showToast(r.error || '打开失败');
        else showToast('已打开：' + name);
        setStatus('就绪');
        renderBookList();
    } catch (e) { showToast('打开失败: ' + (e.message || e)); setStatus('就绪'); }
}

async function deleteBook(name) {
    showConfirm('确认删除', '确定要删除「' + name + '」吗？\n\n注意：此操作将删除书籍文件和相关数据。', async () => {
        try {
            const r = await api().delete_book(name);
            if (r) { showToast('已删除：' + name); _cachedStats = null; _shelfDirty = true; _bookmarkDirty = true; await loadDashboard(); }
            else showToast('删除失败（可能正在阅读中）');
        } catch (e) { showToast('删除失败'); }
    });
}

async function resetApp() {
    showConfirm('确认重置', '确定要重置应用吗？\n\n此操作将清除以下所有数据：\n• 所有阅读进度\n• 所有书签\n• 所有个性化设置\n\n书籍文件将保留，重启后自动加载。\n\n此操作不可撤销！', async () => {
        try {
            showToast('正在重置并重启...');
            await api().reset_app();
        } catch (e) { }
    });
}

function showContextMenu(e, name) {
    e.preventDefault();
    contextMenuBook = name;
    const m = document.getElementById('contextMenu');
    m.classList.add('active');

    // 菜单项会随书库增强增减，位置按实际尺寸计算，避免超出屏幕
    var x = e.clientX;
    var y = e.clientY;
    var menuWidth = m.offsetWidth || 180;
    var menuHeight = m.offsetHeight || 340;

    if (x + menuWidth > window.innerWidth) {
        x = window.innerWidth - menuWidth - 10;
    }
    if (y + menuHeight > window.innerHeight) {
        y = window.innerHeight - menuHeight - 10;
    }

    m.style.left = x + 'px';
    m.style.top = y + 'px';

    // 更新菜单项状态
    var book = books.find(b => b.name === name);
    if (book) {
        var progressItem = m.querySelector('[data-action="progress"]');
        if (progressItem) {
            progressItem.style.display = book.progress === '100%' ? 'none' : '';
        }
        var favItem = document.getElementById('menuFav');
        if (favItem) favItem.textContent = book.is_favorite ? '★ 取消收藏' : '☆ 收藏';
    }
}
function hideContextMenu() { document.getElementById('contextMenu').classList.remove('active'); contextMenuBook = null; }
function openBookFromContext() { if (contextMenuBook) openBook(contextMenuBook); hideContextMenu(); }
function openBookDirFromContext() { if (contextMenuBook) { api().open_book_directory(contextMenuBook).catch(() => {}); } hideContextMenu(); }
function copyBookName() {
    if (contextMenuBook) {
        try { navigator.clipboard.writeText(contextMenuBook); showToast('已复制：' + contextMenuBook); }
        catch (e) { showToast('复制失败'); }
    }
    hideContextMenu();
}
function copyBookPath() {
    if (contextMenuBook) {
        var book = books.find(b => b.name === contextMenuBook);
        if (book && book.file_path) {
            try { navigator.clipboard.writeText(book.file_path); showToast('已复制文件路径'); }
            catch (e) { showToast('复制失败'); }
        }
    }
    hideContextMenu();
}
function deleteBookFromContext() { if (contextMenuBook) deleteBook(contextMenuBook); hideContextMenu(); }
function clearBookshelfFromContext() { hideContextMenu(); clearBookshelf(); }

async function clearBookshelf() {
    showConfirm('清空书架', '确定要清空整个书架吗？\n\n此操作将不可撤销地删除：\n• 所有书籍文件\n• 所有阅读进度\n• 所有书签\n\n请谨慎操作！', async () => {
        try {
            setStatus('正在清空书架...');
            const r = await api().clear_bookshelf();
            if (r && r.success) {
                showToast('书架已清空' + (r.deleted_files > 0 ? `（删除 ${r.deleted_files} 个文件）` : ''));
                _cachedStats = null;
                _shelfDirty = true;
                _bookmarkDirty = true;
                await loadDashboard();
            } else {
                showToast('清空书架失败：' + (r && r.error ? r.error : '未知错误'));
            }
            setStatus('就绪');
        } catch (e) {
            showToast('清空书架失败: ' + (e.message || e));
            setStatus('就绪');
        }
    });
}
function renameBookFromContext() {
    if (!contextMenuBook) { hideContextMenu(); return; }
    const bookName = contextMenuBook;
    hideContextMenu();
    const book = books.find(b => b.name === bookName);
    const currentName = book ? (book.display_name || book.name) : bookName;
    showPrompt('重命名', '请输入新的书籍名称：', currentName, async function(newName) {
        if (newName === null || newName === undefined) return;
        if (!newName.trim()) { showToast('名称不能为空'); return; }
        if (newName.trim() === bookName) { return; }
        try {
            // 调用 rename_book 同步重命名书名与物理文件名
            const r = await api().rename_book(bookName, newName.trim());
            if (r.success) {
                _shelfDirty = true;
                await loadDashboard();
            } else {
                showToast(r.error || '重命名失败');
            }
        } catch (e) { showToast('重命名失败'); }
    });
}

function showBookDetailFromContext() {
    if (!contextMenuBook) { hideContextMenu(); return; }
    const bookName = contextMenuBook;
    hideContextMenu();
    const book = books.find(b => b.name === bookName);
    if (!book) { showToast('未找到书籍'); return; }
    const displayName = escapeHtml(book.display_name || book.name);
    const fileName = escapeHtml(book.name + '.' + (book.format || 'txt').toLowerCase());
    const fileSize = escapeHtml(book.size || '未知');
    const format = escapeHtml(book.format || 'TXT');
    const chapters = escapeHtml(String(book.chapters || 0));
    const wordCount = escapeHtml(book.word_count_text || '0');
    const lastRead = escapeHtml(book.last_read ? _fmtTimeDetail(book.last_read) : '尚未阅读');
    const progress = escapeHtml(book.progress || '未读');
    const author = escapeHtml(book.author || '未填写');
    const status = escapeHtml(book.status_label || '未读');
    const favorite = book.is_favorite ? '★ 已收藏' : '未收藏';
    const tagsText = escapeHtml((book.tags || []).map(t => t.name).join('、') || '无');
    const body = document.getElementById('detailBody');
    body.innerHTML =
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">文件名</span><span>' + fileName + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">文件大小</span><span>' + fileSize + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">格式</span><span>' + format + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">章节数</span><span>' + chapters + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">总字数</span><span>' + wordCount + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">作者</span><span>' + author + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">阅读状态</span><span>' + status + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">收藏</span><span>' + favorite + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">标签</span><span>' + tagsText + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">最后阅读</span><span>' + lastRead + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">阅读进度</span><span>' + progress + '</span></div>';
    document.getElementById('detailTitle').textContent = displayName + ' — 详情';
    document.getElementById('detailModal').classList.add('active');
}
function closeDetailModal() { document.getElementById('detailModal').classList.remove('active'); }
