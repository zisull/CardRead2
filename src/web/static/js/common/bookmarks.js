// ============================================================
// common/bookmarks.js —— 书签页：加载、渲染、跳转与删除
// 由原 static/common.js 按职责拆分；仍是经典脚本，顶层函数保持全局可见，
// 供内联 onclick 与其它页面脚本直接调用，请勿改为 ES Module 或 IIFE。
// ============================================================

async function loadBookmarks() {
    try {
        const bookmarks = await api().get_all_bookmarks();
        renderBookmarks(bookmarks);
    } catch (e) { showToast('加载书签失败'); }
}

function renderBookmarks(bookmarks) {
    const el = document.getElementById('bookmarkList');
    if (!bookmarks || bookmarks.length === 0) {
        el.innerHTML = '<div class="empty-state"><div class="icon">' + ICONS.bookmark + '</div><p>暂无书签</p></div>';
        return;
    }

    const groups = {};
    bookmarks.forEach(bm => {
        if (!groups[bm.book_name]) groups[bm.book_name] = [];
        groups[bm.book_name].push(bm);
    });

    // 使用数组和 join 优化字符串拼接
    const htmlParts = [];
    for (const bookName of Object.keys(groups)) {
        const items = groups[bookName];
        const [c1, c2] = getBookColor(bookName);
        const escapedBookName = escapeHtml(bookName);
        const escapedBookNameAttr = escapeAttr(bookName);
        
        htmlParts.push(`<div class="bookmark-group">`);
        htmlParts.push(`<div class="bookmark-group-title">`);
        htmlParts.push(`<span style="display:inline-block;width:14px;height:14px;border-radius:4px;background:linear-gradient(135deg,${c1},${c2});vertical-align:middle;"></span> `);
        htmlParts.push(`${escapedBookName}`);
        htmlParts.push(`<span class="bookmark-group-count">${items.length}</span>`);
        htmlParts.push(`</div>`);
        
        items.forEach(bm => {
            const timeStr = escapeHtml(bm.time || '');
            const desc = escapeHtml(bm.description || '无描述');
            const chapter = escapeHtml(bm.chapter || '未知章节');
            
            htmlParts.push(`<div class="bookmark-item" data-book-name="${escapedBookNameAttr}" data-bm-index="${bm.index}">`);
            htmlParts.push(`<div class="bookmark-icon">${ICONS.pin}</div>`);
            htmlParts.push(`<div class="bookmark-info">`);
            htmlParts.push(`<div class="bookmark-chapter">${chapter}</div>`);
            htmlParts.push(`<div class="bookmark-desc">${desc}</div>`);
            htmlParts.push(`</div>`);
            htmlParts.push(`<span class="bookmark-time">${timeStr}</span>`);
            htmlParts.push(`<button class="bookmark-del" data-book-name="${escapedBookNameAttr}" data-bm-index="${bm.index}" title="删除书签">✕</button>`);
            htmlParts.push(`</div>`);
        });
        htmlParts.push(`</div>`);
    }
    
    el.innerHTML = htmlParts.join('');
    el.querySelectorAll('.bookmark-item').forEach(item => {
        const name = item.dataset.bookName;
        const index = parseInt(item.dataset.bmIndex);
        item.addEventListener('click', () => gotoBookmark(name, index));
    });
    el.querySelectorAll('.bookmark-del').forEach(btn => {
        const name = btn.dataset.bookName;
        const index = parseInt(btn.dataset.bmIndex);
        btn.addEventListener('click', (e) => { e.stopPropagation(); removeBookmark(name, index); });
    });
}

async function gotoBookmark(bookName, index) {
    try {
        const loaded = await api().open_book(bookName);
        if (!loaded || !loaded.success) {
            showToast('打开书籍失败');
            return;
        }
        const r = await api().goto_bookmark(bookName, index);
        if (r && r.success) {
            await api().open_reader_window(bookName);
            showToast('已跳转到书签');
        } else {
            showToast('跳转书签失败');
        }
    } catch (e) { showToast('跳转书签失败'); }
}

async function removeBookmark(bookName, index) {
    showConfirm('删除书签', '确定要删除此书签吗？', async () => {
        try {
            const r = await api().remove_bookmark(bookName, index);
            if (r) {
                showToast('书签已删除');
                await loadBookmarks();
            } else {
                showToast('删除书签失败');
            }
        } catch (e) { showToast('删除书签失败'); }
    });
}
