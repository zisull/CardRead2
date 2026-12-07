// ============================================================
// common/search.js —— 全库检索页与后台建索引
// 由原 static/common.js 按职责拆分；仍是经典脚本，顶层函数保持全局可见，
// 供内联 onclick 与其它页面脚本直接调用，请勿改为 ES Module 或 IIFE。
// ============================================================

// ── 全库检索（跨书） ──
// 后端只搜已建 FTS 索引的书，未索引的书要整本解析一遍，不能在一次点击里同步做，
// 所以这里既显示覆盖范围，也提供后台建索引的入口与进度。
let _saTimer = null;
let _saJobTimer = null;
let _saQuery = '';

function initSearchPage() {
    if (document.getElementById('pageSearch')) return;
    const nav = document.querySelector('.nav-links');
    const shelf = document.getElementById('pageShelf');
    if (!shelf || !shelf.parentElement) return;

    const panel = document.createElement('div');
    panel.className = 'page-panel';
    panel.id = 'pageSearch';
    panel.innerHTML =
        '<div class="sa-wrap">' +
        '<div class="sa-head"><span class="sa-title">🔎 全库检索</span>' +
        '<input id="saInput" class="sa-input" type="text" placeholder="输入人名、台词或任意句子，搜遍整个书架…">' +
        '<button class="btn btn-ghost" id="saGo">搜索</button></div>' +
        '<div class="sa-hint" id="saHint">已索引的书籍才会出现在结果里。</div>' +
        '<div class="sa-results" id="saResults"></div>' +
        '</div>';
    shelf.parentElement.appendChild(panel);

    if (nav) {
        const link = document.createElement('a');
        link.dataset.page = 'search';
        link.textContent = '全库';
        link.addEventListener('click', function() { navTo('search'); });
        const statsLink = nav.querySelector('[data-page="stats"]');
        nav.insertBefore(link, statsLink || null);
    }

    const input = document.getElementById('saInput');
    input.addEventListener('input', function() {
        clearTimeout(_saTimer);
        _saTimer = setTimeout(function() { runSearchAll(); }, 350);
    });
    input.addEventListener('keydown', function(e) {
        if (e.key === 'Enter') { clearTimeout(_saTimer); runSearchAll(); }
    });
    document.getElementById('saGo').addEventListener('click', function() { runSearchAll(); });
    document.getElementById('saResults').addEventListener('click', function(e) {
        const hit = e.target.closest('.sa-hit');
        if (!hit) return;
        openSearchHit(hit.dataset.book, Number(hit.dataset.chapter), _saQuery);
    });
}

async function runSearchAll() {
    if (!api()) return;
    const input = document.getElementById('saInput');
    const box = document.getElementById('saResults');
    if (!input || !box) return;
    const q = input.value.trim();
    _saQuery = q;
    if (!q) {
        box.innerHTML = '';
        return;
    }
    box.innerHTML = '<div class="sa-empty">检索中…</div>';
    try {
        const r = await api().search_all_books(q, 5, 30);
        if (_saQuery !== q) return;  // 输入已变，丢弃过期结果
        _renderSearchAll(r);
    } catch (e) {
        box.innerHTML = '<div class="sa-empty">检索失败</div>';
    }
}

function _renderSearchAll(r) {
    const box = document.getElementById('saResults');
    const hint = document.getElementById('saHint');
    if (!box || !hint) return;
    const indexed = Number(r.indexed_books) || 0;
    const unindexed = Number(r.unindexed_books) || 0;
    if (unindexed > 0) {
        hint.innerHTML = '已索引 ' + indexed + ' 本，还有 <b>' + unindexed + '</b> 本未索引 ' +
            (r.indexing ? '<span class="sa-job">正在建立索引…</span>'
                        : '<button class="sa-idx-btn" onclick="startIndexAll()">为全部书籍建立索引</button>');
    } else if (indexed > 0) {
        hint.textContent = '全库 ' + indexed + ' 本均已建立索引';
    } else {
        hint.innerHTML = '书架还没有索引 <button class="sa-idx-btn" onclick="startIndexAll()">立即建立索引</button>';
    }

    if (!r.groups || !r.groups.length) {
        box.innerHTML = '<div class="sa-empty">没有找到「' + escapeHtml(r.query || '') + '」</div>';
        return;
    }
    box.innerHTML = r.groups.map(function(g) {
        const hits = g.hits.map(function(h) {
            return '<div class="sa-hit" data-book="' + escapeAttr(g.book_name) + '" data-chapter="' + (h.chapter || 0) + '">' +
                '<span class="sa-ch">第 ' + ((h.chapter || 0) + 1) + ' 章</span>' +
                '<span class="sa-ctx">' + escapeHtml(h.context || '') + '</span></div>';
        }).join('');
        return '<div class="sa-group"><div class="sa-book"><span class="sa-book-name">' +
            escapeHtml(g.display_name || g.book_name) + '</span><span class="sa-book-count">' +
            g.count + ' 处</span></div>' + hits + '</div>';
    }).join('');
}

async function openSearchHit(bookName, chapter, query) {
    try {
        const r = await api().open_search_result(bookName, chapter, query || '');
        if (!r || !r.success) showToast((r && r.error) || '打开失败');
    } catch (e) { showToast('打开失败'); }
}

async function startIndexAll() {
    if (!api()) return;
    try {
        const r = await api().start_index_all();
        if (!r || !r.success) { showToast((r && r.error) || '无法启动索引'); return; }
        showToast('开始建立索引，共 ' + r.total + ' 本');
        if (_saJobTimer) clearInterval(_saJobTimer);
        const tick = async function() {
            let st = null;
            try { st = await api().get_index_job_status(); } catch (e) { return; }
            const hint = document.getElementById('saHint');
            if (hint && st && st.running) {
                hint.innerHTML = '正在建立索引 ' + st.done + '/' + st.total +
                    '：' + escapeHtml(st.current || '') ;
            }
            if (!st || !st.running) {
                clearInterval(_saJobTimer);
                _saJobTimer = null;
                runSearchAll();
            }
        };
        _saJobTimer = setInterval(tick, 1000);
        tick();
    } catch (e) { showToast('无法启动索引'); }
}
