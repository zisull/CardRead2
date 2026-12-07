// ============================================================
// common/core.js —— 基础状态、启动引导与通用工具（弹窗/导航/状态栏/应用信息）
// 由原 static/common.js 按职责拆分；仍是经典脚本，顶层函数保持全局可见，
// 供内联 onclick 与其它页面脚本直接调用，请勿改为 ES Module 或 IIFE。
// ============================================================

let books = [];
let currentTheme = {};
let settings = {};
let contextMenuBook = null;
let lastOpenedBook = null;
let confirmCallback = null;
let allThemeData = [];
let customThemesList = [];
let customThemeColors = null;
let heroBookName = null;
let _cachedStats = null;
let _shelfDirty = true;
let _bookmarkDirty = true;
let _notesDirty = true;

// 搜索历史（最近 10 条）
let _searchHistory = [];
try { _searchHistory = JSON.parse(localStorage.getItem('cardread_search_history') || '[]'); } catch(e) { _searchHistory = []; }

document.addEventListener('DOMContentLoaded', function() {
    document.body.style.opacity = '0';
    document.body.style.transition = 'opacity 0.3s ease';
    requestAnimationFrame(function() {
        document.body.style.opacity = '1';
    });
    // 注入公共页面模板（设置页/日志页/说明页），消除 5 个 layout 的重复 HTML
    renderPartials();
});


// 书名哈希 → HSL 动态生成颜色，永不重复（取代 12 组硬编码 NEON_COLORS）
function getBookColor(name) {
    let h = 0;
    for (let i = 0; i < name.length; i++) h = ((h << 5) - h + name.charCodeAt(i)) | 0;
    h = Math.abs(h) % 360;
    const s1 = 55 + (h % 25);  // 55%-80% 饱和度
    const l1 = 55 + (h % 15);  // 55%-70% 亮度
    const h2 = (h + 30) % 360; // 第二色偏移 30 度
    const s2 = s1 + 5;
    const l2 = l1 + 8;
    function hslToHex(h, s, l) {
        s /= 100; l /= 100;
        const c = (1 - Math.abs(2 * l - 1)) * s;
        const x = c * (1 - Math.abs((h / 60) % 2 - 1));
        const m = l - c / 2;
        let r, g, b;
        if (h < 60) { r = c; g = x; b = 0; }
        else if (h < 120) { r = x; g = c; b = 0; }
        else if (h < 180) { r = 0; g = c; b = x; }
        else if (h < 240) { r = 0; g = x; b = c; }
        else if (h < 300) { r = x; g = 0; b = c; }
        else { r = c; g = 0; b = x; }
        const toHex = v => Math.round((v + m) * 255).toString(16).padStart(2, '0');
        return '#' + toHex(r) + toHex(g) + toHex(b);
    }
    return [hslToHex(h, s1, l1), hslToHex(h2, s2, l2)];
}
function getStatusColor(pctNum) {
    if (pctNum >= 100) return ['#00b894','#55efc4'];
    if (pctNum > 0) return ['#5b86e5','#36d1dc'];
    return ['#666','#888'];
}
function getBookChar(name) {
    if (!name) return '?';
    for (var i = 0; i < name.length; i++) {
        var ch = name.charAt(i);
        if (/[\u4e00-\u9fff\u3400-\u4dbf]/.test(ch)) return ch;
        if (/[a-zA-Z]/.test(ch)) return ch.toUpperCase();
        if (/[0-9]/.test(ch)) return ch;
    }
    return name.charAt(0) || '?';
}
function _fmtTimeDetail(iso) {
    if (!iso) return '';
    var s = String(iso).replace('T', ' ');
    var dot = s.indexOf('.');
    return dot > 0 ? s.substring(0, dot) : s;
}
function highlightMatch(text, query) {
    if (!query) return escapeHtml(text);
    var escaped = escapeHtml(text);
    var q = escapeHtml(query);
    var re = new RegExp('(' + q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ')', 'gi');
    return escaped.replace(re, '<mark class="search-hl">$1</mark>');
}
function getProgressColor(pct) {
    var p = Math.max(0, Math.min(100, pct));
    var hue = Math.round(180 + p * 1.5);
    return 'hsl(' + hue + ',60%,55%)';
}
function getProgressTextColor(pct) {
    var accent = (typeof currentTheme !== 'undefined' && currentTheme.accent) ? currentTheme.accent : '#2878b8';
    var hsl = hexToHsl(accent);
    var p = Math.max(0, Math.min(100, pct));
    var sat = Math.round(Math.min(hsl.s, 60));
    var lightness = 55 - p * 0.10;
    return 'hsl(' + Math.round(hsl.h) + ',' + sat + '%,' + lightness + '%)';
}


function showConfirm(title, msg, cb) {
    document.getElementById('confirmTitle').textContent = title;
    document.getElementById('confirmMessage').innerHTML = escapeHtml(msg).replace(/\n/g, '<br>');
    confirmCallback = cb;
    document.getElementById('confirmModal').classList.add('active');
}
function closeConfirm() { document.getElementById('confirmModal').classList.remove('active'); confirmCallback = null; }
function confirmAction() { if (confirmCallback) confirmCallback(); closeConfirm(); }

let promptCallback = null;
function showPrompt(title, label, defaultValue, cb) {
    document.getElementById('promptTitle').textContent = title;
    document.getElementById('promptLabel').textContent = label;
    const input = document.getElementById('promptInput');
    input.value = defaultValue || '';
    promptCallback = cb;
    document.getElementById('promptModal').classList.add('active');
    setTimeout(() => { input.focus(); input.select(); }, 50);
}
function closePrompt() { document.getElementById('promptModal').classList.remove('active'); promptCallback = null; }
function promptConfirmAction() {
    const val = document.getElementById('promptInput').value;
    if (promptCallback) promptCallback(val);
    closePrompt();
}

function navTo(page) {
    document.querySelectorAll('.nav-links a').forEach(a => a.classList.remove('active'));
    document.querySelectorAll('.page-panel').forEach(p => p.classList.remove('active'));
    const sb = document.getElementById('sidebar');
    if (sb) sb.style.display = page === 'shelf' ? '' : 'none';
    var themeBox = document.getElementById('themePhysics');
    if (page !== 'settings' && themeBox && themeBox._physicsPause) themeBox._physicsPause();
    var link = document.querySelector('.nav-links a[data-page="' + page + '"]');
    var panel = document.getElementById('page' + page.charAt(0).toUpperCase() + page.slice(1));
    if (link && panel) {
        link.classList.add('active');
        panel.classList.add('active');
        if (page === 'shelf' && _shelfDirty) { _shelfDirty = false; loadBooks(); }
        if (page === 'settings') {
            if (typeof _loadTtsCardValues === 'function') _loadTtsCardValues();
            if (typeof _loadStorageCard === 'function') _loadStorageCard();
            if (typeof _loadWindowCard === 'function') _loadWindowCard();
            renderThemeGrid();
            renderLayoutSelector();
            if (typeof loadFontList === 'function') loadFontList();
            var tb = document.getElementById('themePhysics');
            if (tb && tb._physicsResume) tb._physicsResume();
        }
        if (page === 'bookmark' && _bookmarkDirty) { _bookmarkDirty = false; loadBookmarks(); }
        if (page === 'notes' && _notesDirty) { _notesDirty = false; loadNotes(); }
        if (page === 'stats') loadStatsPage();
        if (page === 'log') { loadLogs(); toggleLogAutoRefresh(); _setupLogScrollFollow(); }
    }
}


function setStatus(text) { document.getElementById('statusText').textContent = text; }

async function loadAppInfo() {
    try {
        const info = await api().get_app_info();
        const el = document.getElementById('copyrightText');
        if (el) {
            el.textContent = info.copyright;
            el.style.cursor = 'pointer';
            el.title = '双击访问主页';
            el.addEventListener('dblclick', function() {
                api().open_url_in_browser(info.author_homepage_url || 'https://space.bilibili.com/210900168');
            });
        }
        document.getElementById('versionText').textContent = info.version_text;

        const authorCard = document.getElementById('guideAuthorCard');
        if (authorCard && info.author_info) {
            authorCard.innerHTML = info.author_info.map(function(item) {
                if (item.url) {
                    return '<div>▪ ' + escapeHtml(item.label) + '：<span onclick="api().open_url_in_browser(\'' + item.url.replace(/'/g, "\\'") + '\')" style="color:var(--accent);cursor:pointer;text-decoration:underline;">' + escapeHtml(item.value) + '</span></div>';
                }
                return '<div>▪ ' + escapeHtml(item.label) + '：' + escapeHtml(item.value) + '</div>';
            }).join('');
        }
    } catch (e) { showToast('加载应用信息失败'); }
    try { initUpdateUi(); } catch (e) { /* 更新徽标不影响主流程 */ }
}
