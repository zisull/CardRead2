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

// 主题应用节流标记
let _themeApplyPending = false;
let _themeApplyArgs = null;

function _applyThemeVars(bg, fg, accent, tip, secondary) {
    // 使用 requestAnimationFrame 节流，避免频繁 DOM 操作
    _themeApplyArgs = { bg, fg, accent, tip, secondary };
    if (!_themeApplyPending) {
        _themeApplyPending = true;
        requestAnimationFrame(() => {
            _themeApplyPending = false;
            if (_themeApplyArgs) {
                _doApplyThemeVars(_themeApplyArgs.bg, _themeApplyArgs.fg, _themeApplyArgs.accent, _themeApplyArgs.tip, _themeApplyArgs.secondary);
                _themeApplyArgs = null;
            }
        });
    }
}

function _doApplyThemeVars(bg, fg, accent, tip, secondary) {
    const r = document.documentElement.style;
    const dark = isDarkColor(bg);
    const cardAlpha = dark ? 'rgba(255,255,255,0.03)' : 'rgba(0,0,0,0.03)';
    const cardBorderAlpha = dark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.08)';
    const cardHoverAlpha = dark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.05)';
    const fg3 = dark ? lightenColor(tip, 0.3) : darkenColor(tip, 0.2);
    const accent2 = dark ? lightenColor(accent, 0.3) : darkenColor(accent, 0.2);
    const cardBg = dark ? lightenColor(bg, 0.03) : darkenColor(bg, 0.02);
    const borderColor = dark ? lightenColor(bg, 0.08) : darkenColor(bg, 0.06);
    const shadowColor = dark ? 'rgba(0,0,0,0.4)' : 'rgba(0,0,0,0.08)';
    const inputBg = dark ? lightenColor(bg, 0.05) : darkenColor(bg, 0.02);

    r.setProperty('--bg', bg);
    r.setProperty('--bg2', secondary);
    r.setProperty('--fg', fg);
    r.setProperty('--fg2', tip);
    r.setProperty('--tip', tip);
    r.setProperty('--fg3', fg3);
    r.setProperty('--accent', accent);
    r.setProperty('--accent2', accent2);
    r.setProperty('--card', cardAlpha);
    r.setProperty('--card-border', cardBorderAlpha);
    r.setProperty('--card-hover', cardHoverAlpha);
    r.setProperty('--card-bg', cardBg);
    r.setProperty('--border', borderColor);
    r.setProperty('--shadow', shadowColor);
    r.setProperty('--input-bg', inputBg);
    r.setProperty('--secondary', secondary);
    r.setProperty('--font-color', fg);
    r.setProperty('--success', '#00b894');
    r.setProperty('--warning', '#fdcb6e');
    r.setProperty('--danger', '#e74c3c');
    r.setProperty('--danger-rgb', '231,76,60');
    r.setProperty('--warning-rgb', '243,156,18');

    const glowR = parseInt(accent.slice(1,3),16);
    const glowG = parseInt(accent.slice(3,5),16);
    const glowB = parseInt(accent.slice(5,7),16);
    r.setProperty('--accent-rgb', glowR+','+glowG+','+glowB);
    r.setProperty('--highlight', 'rgba('+glowR+','+glowG+','+glowB+',0.12)');
    r.setProperty('--code-bg', dark ? lightenColor(bg, 0.08) : darkenColor(bg, 0.04));
    r.setProperty('--code-color', dark ? lightenColor(fg, 0.1) : darkenColor(fg, 0.1));
    r.setProperty('--glow-color', 'rgba('+glowR+','+glowG+','+glowB+',0.3)');
    const appEl = document.querySelector('.app');
    if (appEl) {
        appEl.style.setProperty('--glow',
            'radial-gradient(circle, rgba('+glowR+','+glowG+','+glowB+',0.06), transparent 70%)');
    }

    const heroSection = document.querySelector('.hero-section');
    if (heroSection) {
        heroSection.style.background = dark
            ? 'linear-gradient(135deg, rgba('+glowR+','+glowG+','+glowB+',0.1), rgba('+glowR+','+glowG+','+glowB+',0.05))'
            : 'linear-gradient(135deg, rgba('+glowR+','+glowG+','+glowB+',0.06), rgba('+glowR+','+glowG+','+glowB+',0.03))';
        heroSection.style.borderColor = 'rgba('+glowR+','+glowG+','+glowB+',0.15)';
    }

    if (typeof homeBgPath !== 'undefined' && homeBgPath && homeBgDataUrl) {
        const opacityEl = document.getElementById('homeBgOpacity');
        const opacity = opacityEl ? parseInt(opacityEl.value) / 100 : 0.5;
        document.body.style.background = bg + ' url(' + homeBgDataUrl + ') center/cover no-repeat fixed';
        const app = document.getElementById('appRoot');
        if (app) {
            const r2 = parseInt(bg.slice(1,3),16) || 12;
            const g2 = parseInt(bg.slice(3,5),16) || 12;
            const b2 = parseInt(bg.slice(5,7),16) || 20;
            app.style.background = 'rgba(' + r2 + ',' + g2 + ',' + b2 + ',' + (1 - opacity) + ')';
        }
    } else {
        document.body.style.background = '';
        const app = document.getElementById('appRoot');
        if (app) app.style.background = '';
    }
}

async function loadTheme() {
    try {
        currentTheme = await api().get_current_theme();
        const bg = currentTheme.bg || '#0c0c14';
        const fg = currentTheme.fg || '#e0d8f0';
        const accent = currentTheme.accent || '#ff6ec7';
        const tip = currentTheme.tip || '#8880a0';
        const secondary = currentTheme.secondary || '#161620';
        _applyThemeVars(bg, fg, accent, tip, secondary);
    } catch (e) { showToast('加载主题失败'); }
}
function previewThemeColors(colors) {
    const bg = colors.bg;
    const fg = colors.fg;
    const accent = colors.accent;
    const tip = colors.tip || mixHex(fg, bg, 0.5);
    const dark = isDarkColor(bg);
    const secondary = dark ? lightenColor(bg, 0.06) : darkenColor(bg, 0.03);
    _applyThemeVars(bg, fg, accent, tip, secondary);
}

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
    const query = (searchEl ? searchEl.value : '').toLowerCase();
    const formatFilter = (formatEl ? formatEl.value : '').toUpperCase();
    const progressFilter = progressEl ? progressEl.value : '';
    const sortBy = (sortEl ? sortEl.value : '') || 'recent';

    const filtered = books.filter(b => {
        if (query) {
            // 匹配 name/display_name（原逻辑，不分大小写）
            const nameMatch = b.name.toLowerCase().includes(query) || (b.display_name || '').toLowerCase().includes(query);
            // 匹配拼音首字母（如「射雕英雄传」→ SDYXZ，输入 sdyxz 可命中）
            const initials = (b.pinyin_initials || '').toLowerCase();
            const initialsMatch = initials && initials.includes(query);
            // 匹配全拼音（如「射雕英雄传」→ shediaoyingxiongzhuan，输入 shediao 可命中）
            const fullPinyin = (b.pinyin_full || '').toLowerCase();
            const fullPinyinMatch = fullPinyin && fullPinyin.includes(query);
            if (!nameMatch && !initialsMatch && !fullPinyinMatch) return false;
        }
        if (formatFilter && (b.format || 'TXT').toUpperCase() !== formatFilter) return false;
        if (progressFilter) {
            const pctStr = b.progress || '未读';
            const pctNum = parseInt(pctStr) || 0;
            if (progressFilter === 'unread' && pctNum > 0) return false;
            if (progressFilter === 'reading' && (pctNum <= 0 || pctNum >= 100)) return false;
            if (progressFilter === 'done' && pctNum < 100) return false;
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

async function openDataFolder() { try { await api().open_data_folder(); } catch (e) { showToast('打开存档目录失败'); } }

var _logAutoTimer = null;
var _logData = [];
async function loadLogs() {
    try {
        var level = document.getElementById('logLevelFilter').value;
        var search = document.getElementById('logSearch').value || '';
        var data = await api().get_logs(level, 500, search);
        _logData = data.logs || [];
        renderLogs(_logData);
        _setupLogScrollFollow();
        var el = document.getElementById('logCount');
        if (el) el.textContent = _logData.length + ' 条' + (data.total >= 500 ? '（最近500条）' : '');
    } catch (e) { showToast('加载日志失败: ' + (e.message || e)); }
}
// 日志视图：按级别着色，但保留浏览器原生框选（不拦 mousedown、不做自定义选择）
var _logAutoFollow = true;
var _logRendered = [];

function _logTimeText(log) {
    return log.time ? (log.time.split(' ')[1] || log.time) : '';
}

function _logLineText(log) {
    return _logTimeText(log) + '  [' + (log.level || 'INFO') + ']  ' + (log.message || '');
}

function _logLevelClass(level) {
    var lvl = String(level || 'INFO').toUpperCase();
    if (lvl === 'ERROR' || lvl === 'CRITICAL') return 'lvl-error';
    if (lvl === 'WARNING' || lvl === 'WARN') return 'lvl-warn';
    if (lvl === 'DEBUG' || lvl === 'TRACE') return 'lvl-debug';
    if (lvl === 'SUCCESS') return 'lvl-success';
    return 'lvl-info';
}

function renderLogs(logs) {
    var el = document.getElementById('logView');
    if (!el) return;
    _logRendered = logs || [];
    var follow = _logAutoFollow;
    if (!_logRendered.length) {
        el.innerHTML = '<div class="log-empty">（暂无日志）</div>';
        return;
    }
    var html = '';
    for (var i = 0; i < _logRendered.length; i++) {
        var log = _logRendered[i];
        var lvl = String(log.level || 'INFO').toUpperCase();
        html += '<div class="log-line ' + _logLevelClass(lvl) + '">' +
            '<span class="log-time">' + escapeHtml(_logTimeText(log)) + '</span>' +
            '<span class="log-lvl">' + escapeHtml(lvl) + '</span>' +
            '<span class="log-msg">' + escapeHtml(log.message || '') + '</span>' +
            '</div>';
    }
    el.innerHTML = html;
    if (follow) el.scrollTop = el.scrollHeight;
}

// 用户往上翻看历史后不再强制跟到底，滚回底部才恢复跟随
function _setupLogScrollFollow() {
    var el = document.getElementById('logView');
    if (!el || el._followReady) return;
    el._followReady = true;
    el.addEventListener('scroll', function() {
        _logAutoFollow = el.scrollTop + el.clientHeight >= el.scrollHeight - 24;
    });
}

function _logAllText() {
    if (!_logRendered.length) return '';
    return _logRendered.map(_logLineText).join('\n');
}

function copyLogText() {
    var el = document.getElementById('logView');
    if (!el) return;
    var selected = '';
    try {
        var sel = window.getSelection();
        selected = sel ? sel.toString() : '';
    } catch (e) { selected = ''; }
    var text = selected || _logAllText();
    if (!text) { showToast('没有可复制的日志'); return; }
    var done = function() { showToast(selected ? '已复制选中内容' : '已复制全部日志'); };
    var fallback = function() {
        try {
            var range = document.createRange();
            range.selectNodeContents(el);
            var s2 = window.getSelection();
            s2.removeAllRanges();
            s2.addRange(range);
            document.execCommand('copy');
            done();
        } catch (e) { showToast('复制失败，请手动 Ctrl+C'); }
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(done).catch(fallback);
    } else {
        fallback();
    }
}

function selectAllLogText() {
    var el = document.getElementById('logView');
    if (!el) return;
    try {
        var range = document.createRange();
        range.selectNodeContents(el);
        var sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
    } catch (e) {}
}

function filterLogs() {
    var search = (document.getElementById('logSearch').value || '').toLowerCase();
    var level = document.getElementById('logLevelFilter').value;
    var filtered = _logData.filter(function(l) {
        if (level !== 'ALL' && l.level !== level) return false;
        if (search && (l.message || '').toLowerCase().indexOf(search) === -1 && (l.source || '').toLowerCase().indexOf(search) === -1) return false;
        return true;
    });
    renderLogs(filtered, true);
    var el = document.getElementById('logCount');
    if (el) el.textContent = filtered.length + ' / ' + _logData.length + ' 条';
}
function toggleLogAutoRefresh() {
    var checked = document.getElementById('logAutoRefresh').checked;
    // 先清旧定时器，避免每进一次日志页就多挂一个 interval
    if (_logAutoTimer) { clearInterval(_logAutoTimer); _logAutoTimer = null; }
    if (checked) {
        _logAutoTimer = setInterval(loadLogs, 5000);
    }
}
function clearLogs() {
    showConfirm('清空日志', '确定要清空所有日志吗？\n\n此操作不可撤销。', async function() {
        try {
            var r = await api().clear_logs();
            if (r && r.success) { showToast('日志已清空'); loadLogs(); }
            else showToast('清空失败');
        } catch (e) { showToast('清空失败'); }
    });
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

function showContextMenu(e, name) {
    e.preventDefault();
    contextMenuBook = name;
    const m = document.getElementById('contextMenu');
    
    // 计算菜单位置，确保不超出屏幕
    var x = e.clientX;
    var y = e.clientY;
    var menuWidth = 180;
    var menuHeight = 340;
    
    if (x + menuWidth > window.innerWidth) {
        x = window.innerWidth - menuWidth - 10;
    }
    if (y + menuHeight > window.innerHeight) {
        y = window.innerHeight - menuHeight - 10;
    }
    
    m.style.left = x + 'px';
    m.style.top = y + 'px';
    m.classList.add('active');
    
    // 更新菜单项状态
    var book = books.find(b => b.name === name);
    if (book) {
        var progressItem = m.querySelector('[data-action="progress"]');
        if (progressItem) {
            progressItem.style.display = book.progress === '100%' ? 'none' : '';
        }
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
                _booksDirty = true;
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
    const body = document.getElementById('detailBody');
    body.innerHTML =
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">文件名</span><span>' + fileName + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">文件大小</span><span>' + fileSize + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">格式</span><span>' + format + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">章节数</span><span>' + chapters + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">总字数</span><span>' + wordCount + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">最后阅读</span><span>' + lastRead + '</span></div>' +
        '<div style="display:flex;justify-content:space-between;"><span style="color:var(--fg2);">阅读进度</span><span>' + progress + '</span></div>';
    document.getElementById('detailTitle').textContent = displayName + ' — 详情';
    document.getElementById('detailModal').classList.add('active');
}
function closeDetailModal() { document.getElementById('detailModal').classList.remove('active'); }

function setStatus(text) { document.getElementById('statusText').textContent = text; }

async function loadSettings() {
    try {
        settings = await api().get_settings();
        document.getElementById('fontFamily').value = settings.font_family || 'Microsoft YaHei';
        var _ffLabel = document.getElementById('fontFamilyLabel');
        if (_ffLabel) { var _ffOpt = document.querySelector('#fontFamilyPanel .font-dd-opt[data-val="' + (settings.font_family || 'Microsoft YaHei') + '"]'); if (_ffOpt) _ffLabel.textContent = _ffOpt.querySelector('.font-dd-name').textContent; }
        var el;
        el = document.getElementById('fontSize'); if (el) el.value = settings.font_size || 18;
        el = document.getElementById('fontSizeValue'); if (el) el.textContent = settings.font_size || 18;
        const ls = Math.round((settings.line_spacing || 1.8) * 10);
        document.getElementById('lineSpacing').value = ls;
        document.getElementById('lineSpacingValue').textContent = (ls / 10).toFixed(1);
        document.getElementById('paragraphSpacing').value = settings.paragraph_spacing != null ? settings.paragraph_spacing : 20;
        document.getElementById('paragraphSpacingValue').textContent = settings.paragraph_spacing != null ? settings.paragraph_spacing : 20;
        document.getElementById('textIndent').value = settings.text_indent != null ? settings.text_indent : 2;
        document.getElementById('textIndentValue').textContent = settings.text_indent != null ? settings.text_indent : 2;
        if (window.updateClickBar) { updateClickBar('lineSpacing'); updateClickBar('paragraphSpacing'); updateClickBar('textIndent'); }
        const homeBg = settings.home_bg_image || '';
        const homeBgOp = Math.round((settings.home_bg_opacity || 0.10) * 100);
        document.getElementById('homeBgOpacity').value = homeBgOp;
        document.getElementById('homeBgOpacityValue').textContent = homeBgOp + '%';
        if (window.updateClickBar) updateClickBar('homeBgOpacity');
        if (homeBg) {
            homeBgPath = homeBg;
            try {
                const dataUrl = await api().get_image_data_url(homeBg);
                if (dataUrl) {
                    homeBgDataUrl = dataUrl;
                    document.getElementById('homeBgStatus').textContent = '✓';
                    document.getElementById('homeBgStatus').style.color = 'var(--accent)';
                } else {
                    // 图片文件已失效（被移动/删除/路径变化），提示用户重新选择
                    homeBgDataUrl = null;
                    homeBgPath = null;
                    document.getElementById('homeBgStatus').textContent = '✗';
                    document.getElementById('homeBgStatus').style.color = 'var(--danger)';
                }
            } catch (e) {
                homeBgDataUrl = null;
            }
        }

        const readerBg = settings.reader_bg_image || settings.background_image || '';
        const readerBgOp = Math.round((settings.reader_bg_opacity || settings.background_opacity || 0.08) * 100);
        document.getElementById('readerBgOpacity').value = readerBgOp;
        document.getElementById('readerBgOpacityValue').textContent = readerBgOp + '%';
        if (window.updateClickBar) updateClickBar('readerBgOpacity');
        if (readerBg) {
            readerBgPath = readerBg;
            try {
                const dataUrl = await api().get_image_data_url(readerBg);
                if (dataUrl) {
                    document.getElementById('readerBgStatus').textContent = '✓';
                    document.getElementById('readerBgStatus').style.color = 'var(--accent)';
                } else {
                    readerBgPath = null;
                    settings.reader_bg_image = '';
                    settings.background_image = '';
                    document.getElementById('readerBgStatus').textContent = '✗';
                    document.getElementById('readerBgStatus').style.color = 'var(--danger)';
                }
            } catch (e) {
                readerBgPath = null;
                settings.reader_bg_image = '';
                settings.background_image = '';
            }
        }

        const notesBg = settings.notes_bg_image || '';
        const notesBgOp = Math.round((settings.notes_bg_opacity || 0.08) * 100);
        if (document.getElementById('notesBgOpacity')) {
            document.getElementById('notesBgOpacity').value = notesBgOp;
            document.getElementById('notesBgOpacityValue').textContent = notesBgOp + '%';
            if (window.updateClickBar) updateClickBar('notesBgOpacity');
        }
        if (notesBg) {
            notesBgPath = notesBg;
            if (document.getElementById('notesBgStatus')) {
                try {
                    const dataUrl = await api().get_image_data_url(notesBg);
                    if (dataUrl) {
                        notesBgDataUrl = dataUrl;
                        document.getElementById('notesBgStatus').textContent = '✓';
                        document.getElementById('notesBgStatus').style.color = 'var(--accent)';
                    } else {
                        notesBgDataUrl = null;
                        notesBgPath = null;
                        settings.notes_bg_image = '';
                        document.getElementById('notesBgStatus').textContent = '✗';
                        document.getElementById('notesBgStatus').style.color = 'var(--danger)';
                    }
                } catch (e) {
                    notesBgDataUrl = null;
                    notesBgPath = null;
                    settings.notes_bg_image = '';
                }
            }
        }
    } catch (e) { showToast('加载设置失败'); }
}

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

async function loadStatsPage() {
    try {
        const [s, allBooks, rs] = await Promise.all([
            api().get_stats(), api().get_books(), api().get_reading_stats(30)
        ]);
        const container = document.getElementById('statsPage');

        let html = '<div class="timeline-wrap">';

        html += '<div class="tl-overview">';
        html += '<div class="tl-overview-card"><div class="tl-overview-val">' + escapeHtml(s.total_books) + '</div><div class="tl-overview-label">总藏书</div></div>';
        html += '<div class="tl-overview-card"><div class="tl-overview-val">' + escapeHtml(s.total_chapters) + '</div><div class="tl-overview-label">总章节</div></div>';
        html += '<div class="tl-overview-card"><div class="tl-overview-val">' + escapeHtml(s.reading_time) + '</div><div class="tl-overview-label">阅读时长</div></div>';
        html += '<div class="tl-overview-card"><div class="tl-overview-val">' + escapeHtml(s.progress_percent) + '%</div><div class="tl-overview-label">平均进度</div></div>';
        html += '</div>';

        html += _renderReadingTrend(rs);

        if (allBooks && allBooks.length > 0) {
            const sorted = [...allBooks].sort((a, b) => {
                const ta = a.last_read || '';
                const tb = b.last_read || '';
                if (ta && tb) return tb.localeCompare(ta);
                if (ta) return -1;
                if (tb) return 1;
                return 0;
            });

            const now = new Date();
            const today = now.toISOString().slice(0, 10);
            const yesterday = new Date(now - 86400000).toISOString().slice(0, 10);

            let lastGroup = '';
            sorted.forEach(b => {
                const readDate = b.last_read ? b.last_read.slice(0, 10) : '';
                let group = '';
                if (readDate === today) group = '今天';
                else if (readDate === yesterday) group = '昨天';
                else if (readDate) {
                    const d = new Date(readDate);
                    const diff = Math.floor((now - d) / 86400000);
                    if (diff <= 7) group = '本周';
                    else if (diff <= 30) group = '本月';
                    else group = '更早';
                } else {
                    group = '未阅读';
                }

                if (group !== lastGroup) {
                    html += '<div class="tl-section-label">' + escapeHtml(group) + '</div>';
                    lastGroup = group;
                }

                const displayName = escapeHtml(b.display_name || b.name);
                const [c1, c2] = getBookColor(b.name);
                const ch = escapeHtml(b.cover_char || '?');
                const pctNum = parseInt(b.progress) || 0;
                const pctStr = b.progress || '未读';
                const pColor = 'hsl(' + (180 + pctNum * 1.5) + ',88%,55%)';
                const timeStr = b.last_read ? new Date(b.last_read).toLocaleString('zh-CN', {month:'short', day:'numeric', hour:'2-digit', minute:'2-digit'}) : '';

                html += '<div class="tl-item" data-book-name="' + escapeAttr(b.name) + '">';
                if (timeStr) html += '<div class="tl-item-date">' + escapeHtml(timeStr) + '</div>';
                html += '<div class="tl-item-head">';
                html += '<div class="tl-item-icon" style="background:linear-gradient(135deg,' + c1 + ',' + c2 + ')">' + ch + '</div>';
                html += '<div class="tl-item-name">' + displayName + '</div>';
                html += '<div class="tl-item-pct" style="color:' + pColor + '">' + escapeHtml(pctStr) + '</div>';
                html += '</div>';
                html += '<div class="tl-item-meta">' + escapeHtml(b.word_count_text) + '字 · ' + escapeHtml(b.chapters) + '章 · ' + escapeHtml(b.format || 'TXT') + '</div>';
                html += '</div>';
            });
        }

        html += '</div>';
        container.innerHTML = html;
        container.querySelectorAll('.tl-item[data-book-name]').forEach(item => {
            item.addEventListener('click', () => openBook(item.dataset.bookName));
        });
    } catch (e) { showToast('加载统计页面失败'); }
}

// 阅读趋势：近 14 天柱状图 + 连续天数 + 今日目标进度。
// 用 div 柱状图而不是 SVG，避免宽度拉伸时文字变形。
function _renderReadingTrend(rs) {
    if (!rs || !rs.success) return '';
    const series = (rs.series || []).slice(-14);
    const goalSeconds = Math.max(60, (rs.goal_minutes || 30) * 60);
    const maxSeconds = Math.max(goalSeconds, rs.max_day_seconds || 0, 60);
    const todayStr = series.length ? series[series.length - 1].day : '';
    const pct = Math.min(100, Math.round((rs.today_seconds || 0) / goalSeconds * 100));
    const todayText = rs.today_minutes >= 1
        ? rs.today_minutes + ' 分钟'
        : (rs.today_seconds > 0 ? rs.today_seconds + ' 秒' : '还没开始');

    let bars = '';
    series.forEach(function(d) {
        const height = d.seconds > 0 ? Math.max(3, Math.round(d.seconds / maxSeconds * 100)) : 1;
        const isToday = d.day === todayStr;
        const label = d.day.slice(5).replace('-', '/');
        bars += '<div class="rs-col' + (isToday ? ' today' : '') + '" title="' +
            escapeAttr(d.day + '：' + Math.round(d.seconds / 60) + ' 分钟') + '">' +
            '<div class="rs-bar' + (d.seconds > 0 ? '' : ' empty') + '" style="height:' + height + '%"></div>' +
            '<span class="rs-day">' + escapeHtml(label) + '</span></div>';
    });

    return '<div class="rs-card">' +
        '<div class="rs-head"><span class="rs-title">阅读趋势</span>' +
        '<span class="rs-streak">🔥 连续 ' + (rs.streak_days || 0) + ' 天</span>' +
        '<span class="rs-spacer"></span>' +
        '<button class="rs-goal-btn" onclick="editReadingGoal()">目标 ' + (rs.goal_minutes || 30) + ' 分钟 ✎</button></div>' +
        '<div class="rs-today"><div class="rs-today-bar"><div class="rs-today-fill" style="width:' + pct + '%"></div></div>' +
        '<span class="rs-today-text">今日 ' + escapeHtml(todayText) + ' / 目标 ' + (rs.goal_minutes || 30) + ' 分钟</span></div>' +
        '<div class="rs-chart">' + bars + '</div>' +
        '<div class="rs-foot">近 14 天 · 有 ' + (rs.active_days || 0) + ' 天在读（30 天内）</div>' +
        '</div>';
}

function editReadingGoal() {
    api().get_reading_stats(7).then(function(rs) {
        showPrompt('每日阅读目标', '每天读多少分钟（5 - 720）', (rs && rs.goal_minutes) || 30, function(val) {
            api().set_daily_goal(parseInt(val, 10)).then(function(r) {
                if (r && r.success) { showToast('目标已更新'); loadStatsPage(); }
                else showToast((r && r.error) || '保存失败');
            }).catch(function() { showToast('保存失败'); });
        });
    }).catch(function() { showToast('读取目标失败'); });
}

async function loadStats(force) {
    try {
        if (!force && _cachedStats) {
            applyStats(_cachedStats);
            return;
        }
        const s = await api().get_stats();
        _cachedStats = s;
        applyStats(s);
    } catch (e) { showToast('加载统计数据失败'); }
}
function applyStats(s) {
    if (!s) return;
    var el;
    el = document.getElementById('booksCount'); if (el) el.textContent = s.total_books || 0;
    el = document.getElementById('chaptersCount'); if (el) el.textContent = s.total_chapters || 0;
    el = document.getElementById('progressPercent'); if (el) el.textContent = (s.progress_percent || 0) + '%';
    el = document.getElementById('readingTime');
    if (el) {
        var t = s.reading_time || '0秒';
        if (typeof t === 'string' && t.includes('小时')) el.textContent = t.split('小时')[0] + 'h';
        else if (typeof t === 'string' && t.includes('分钟')) el.textContent = t.split('分钟')[0] + 'm';
        else el.textContent = (typeof t === 'string' ? t.split('秒')[0] : '0') + 's';
    }
    el = document.getElementById('readingTimeUnit'); if (el) el.textContent = '阅读时长';
    if (typeof updateHero === 'function') updateHero(s.last_read_book);
}

async function renderLayoutSelector() {
    try {
        const layouts = await api().get_available_layouts();
        const settingsEl = document.querySelector('.inline-settings');
        if (!settingsEl) return;
        let existing = document.getElementById('layoutSelectorCard');
        if (existing) existing.remove();
        const card = document.createElement('div');
        card.className = 'is-card';
        card.id = 'layoutSelectorCard';
        const currentLayout = settings.home_layout || 'nautical';
        card.innerHTML = '<div class="is-card-title">' + ICONS.layout + ' 主页布局</div>' +
            '<div style="display:flex;gap:5px;flex-wrap:wrap;">' +
            layouts.map(l => {
                const active = l.id === currentLayout;
                return '<div class="layout-option" data-layout="' + l.id + '" style="' +
                    'flex:1;min-width:70px;padding:6px 8px;border-radius:5px;cursor:pointer;' +
                    'border:1.5px solid ' + (active ? 'var(--accent)' : 'var(--card-border)') + ';' +
                    'background:' + (active ? 'rgba(255,110,199,0.08)' : 'var(--card)') + ';' +
                    'transition:all 0.2s;text-align:center;">' +
                    '<div style="font-size:11px;font-weight:600;color:var(--fg);">' + escapeHtml(l.name) + '</div>' +
                    (active ? '<div style="font-size:8px;color:var(--accent);margin-top:1px;">✓</div>' : '') +
                    '</div>';
            }).join('') +
            '</div>';
        const firstChild = settingsEl.firstChild;
        settingsEl.insertBefore(card, firstChild);
        card.querySelectorAll('.layout-option').forEach(opt => {
            opt.addEventListener('click', async function() {
                const layout = this.dataset.layout;
                if (layout === currentLayout) return;
                try {
                    await api().set_home_layout(layout);
                } catch (e) {}
            });
        });
    } catch (e) {}
}

async function renderThemeGrid() {
    try {
        if (allThemeData.length === 0) {
            const themes = await api().get_all_themes();
            allThemeData = themes;
        }
        customThemesList = await api().get_custom_themes();
        const current = settings.current_theme || '深渊';
        const grid = document.getElementById('themeGrid');
        const darkOrder = ['深渊','子夜','幽林','靛蓝','暮烟','紫夜','酒红','琥珀','柿饼','冰川'];
        const lightOrder = ['珍珠','月白','雾蓝','丁香','裸粉','鹅黄','银灰','青碧','云白','桃夭'];
        const byName = {};
        allThemeData.forEach(t => { byName[t.name] = t; });
        const ordered = [];
        darkOrder.forEach(n => { if (byName[n]) ordered.push(byName[n]); });
        lightOrder.forEach(n => { if (byName[n]) ordered.push(byName[n]); });

        var oldBox = document.getElementById('themePhysics');
        if (oldBox && oldBox._physicsCleanup) { oldBox._physicsCleanup(); }
        grid.className = '';
        grid.innerHTML = '<div class="theme-search-bar"><input type="text" class="theme-search-input" id="themeSearchInput" placeholder="搜索主题..." oninput="filterThemeBalls(this.value)"></div><div class="theme-physics" id="themePhysics"></div>';
        const box = document.getElementById('themePhysics');
        _initThemePhysics(box, ordered, customThemesList, current);
        loadColorPalette(current);
    } catch (e) { showToast('加载主题列表失败'); }
}

function _initThemePhysics(box, themes, customThemes, currentTheme) {
    var allThemes = themes.concat(customThemes || []);
    var W = box.offsetWidth || 420;
    var H = Math.max(144, Math.min(208, Math.floor((120 + allThemes.length * 4) * 0.8)));
    box.style.height = H + 'px';
    var R = Math.max(10, Math.min(18, Math.floor(W / (allThemes.length * 1.6 + 4))));
    if (allThemes.length <= 12) R = Math.min(18, Math.floor(W / 16));
    var N = allThemes.length;
    var balls = [];
    var dragBall = null;
    var dragOffX = 0, dragOffY = 0;
    var dragMoved = 0;
    var animId = null;
    var presetCount = themes.length;

    for (var i = 0; i < N; i++) {
        var t = allThemes[i];
        var isCustom = !!t.custom;
        var el = document.createElement('div');
        el.className = 'theme-ball' + (isCustom ? ' theme-ball-custom' : '') + (t.name === currentTheme ? ' active' : '');
        el.style.width = el.style.height = R * 2 + 'px';
        el.dataset.themeName = t.name;
        if (isCustom) {
            el.dataset.uid = t.name;
        }
        var numLabel = isCustom ? 'C' + (i - presetCount + 1) : String(i + 1);
        var ballLabel = isCustom ? escapeHtml(t.display_name || ('自定义' + (i - presetCount + 1))) : escapeHtml(t.name);
        el.innerHTML = '<div class="theme-ball-inner" style="background:' + t.bg + '">' +
            '<div class="theme-ball-num" style="color:' + t.tip + ';font-size:' + (R < 14 ? '9' : '11') + 'px">' + numLabel + '</div>' +
            '<div class="theme-ball-shade"></div><div class="theme-ball-rim"></div></div>' +
            '<div class="theme-ball-label" style="color:' + t.fg + '">' + ballLabel + '</div>' +
            (isCustom ? '<div class="ball-del-btn" data-uid="' + escapeAttr(t.name) + '">✕</div>' : '');
        box.appendChild(el);

        var cols = Math.max(1, Math.floor((W - R * 2) / (R * 2.4)));
        var row = Math.floor(i / cols);
        var col = i % cols;
        var x = R + col * (R * 2.4) + (row % 2 ? R * 0.6 : 0);
        var y = R + row * (R * 2.4);
        x = Math.max(R, Math.min(W - R, x));
        y = Math.max(R, Math.min(H - R, y));

        balls.push({
            el: el, name: t.name, x: x, y: y,
            vx: (Math.random() - 0.5) * 2,
            vy: (Math.random() - 0.5) * 2,
            r: R, m: 1, isCustom: isCustom
        });
        el.style.transform = 'translate(' + (x - R) + 'px,' + (y - R) + 'px)';
    }

    function getPos(e) {
        var rect = box.getBoundingClientRect();
        var ct = e.touches ? e.touches[0] : e;
        return { x: ct.clientX - rect.left, y: ct.clientY - rect.top };
    }

    function findBallAt(px, py) {
        for (var i = balls.length - 1; i >= 0; i--) {
            var b = balls[i];
            var dx = px - b.x, dy = py - b.y;
            if (dx * dx + dy * dy <= b.r * b.r * 1.2) return b;
        }
        return null;
    }

    function onDown(e) {
        var target = e.target;
        if (target.classList.contains('ball-del-btn')) {
            e.preventDefault();
            e.stopPropagation();
            var uid = target.dataset.uid;
            if (uid) _deleteCustomTheme(uid);
            return;
        }
        e.preventDefault();
        var p = getPos(e);
        var b = findBallAt(p.x, p.y);
        if (!b) return;
        dragBall = b;
        dragOffX = p.x - b.x;
        dragOffY = p.y - b.y;
        dragMoved = 0;
        b.vx = 0; b.vy = 0;
        b.el.classList.add('dragging');
        b.el.style.cursor = 'grabbing';
        b.el.style.zIndex = 10;
    }

    function onMove(e) {
        if (!dragBall) return;
        e.preventDefault();
        var p = getPos(e);
        var nx = p.x - dragOffX;
        var ny = p.y - dragOffY;
        dragMoved += Math.abs(nx - dragBall.x) + Math.abs(ny - dragBall.y);
        dragBall.vx = (nx - dragBall.x) * 0.4;
        dragBall.vy = (ny - dragBall.y) * 0.4;
        dragBall.x = Math.max(dragBall.r, Math.min(W - dragBall.r, nx));
        dragBall.y = Math.max(dragBall.r, Math.min(H - dragBall.r, ny));
        dragBall.el.style.transform = 'translate(' + (dragBall.x - dragBall.r) + 'px,' + (dragBall.y - dragBall.r) + 'px)';
    }

    function onUp(e) {
        if (!dragBall) return;
        dragBall.el.classList.remove('dragging');
        dragBall.el.style.cursor = 'grab';
        dragBall.el.style.zIndex = '';
        if (dragMoved < 4) {
            selectTheme(dragBall.name, dragBall.el);
            document.querySelectorAll('.theme-ball').forEach(function(b) { b.classList.remove('active'); });
            dragBall.el.classList.add('active');
        }
        dragBall = null;
    }

    box.addEventListener('mousedown', onDown);
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
    box.addEventListener('touchstart', onDown, { passive: false });
    window.addEventListener('touchmove', onMove, { passive: false });
    window.addEventListener('touchend', onUp);

    var friction = 0.985;
    var bounce = 0.6;
    var prevSX = 0, prevSY = 0;
    try { prevSX = window.screenX || 0; prevSY = window.screenY || 0; } catch(e) {}
    var frameCount = 0;
    var paused = false;
    var _rafStopped = false;
    var _idleFrames = 0;
    var _IDLE_THRESHOLD = 60;
    var _animating = false;

    function wakeUp() {
        if (!_animating && !paused) {
            _animating = true;
            _idleFrames = 0;
            animId = requestAnimationFrame(step);
        }
    }

    function step() {
        if (paused) { _rafStopped = true; _animating = false; return; }
        if (++frameCount % 3 === 0) {
            try {
                var curSX = window.screenX || 0;
                var curSY = window.screenY || 0;
                var sdx = curSX - prevSX;
                var sdy = curSY - prevSY;
                if (Math.abs(sdx) + Math.abs(sdy) > 1) {
                    _idleFrames = 0;
                    var force = 0.04;
                    for (var i = 0; i < balls.length; i++) {
                        if (balls[i] === dragBall) continue;
                        balls[i].vx += sdx * force * (0.5 + Math.random() * 0.5);
                        balls[i].vy += sdy * force * (0.5 + Math.random() * 0.5);
                    }
                }
                prevSX = curSX;
                prevSY = curSY;
            } catch(e) {}
        }
        var allIdle = true;
        for (var i = 0; i < balls.length; i++) {
            var a = balls[i];
            if (a === dragBall) continue;
            a.vy += 0.03;
            a.vx *= friction;
            a.vy *= friction;
            a.x += a.vx;
            a.y += a.vy;
            if (a.x - a.r < 0) { a.x = a.r; a.vx = Math.abs(a.vx) * bounce; }
            if (a.x + a.r > W) { a.x = W - a.r; a.vx = -Math.abs(a.vx) * bounce; }
            if (a.y - a.r < 0) { a.y = a.r; a.vy = Math.abs(a.vy) * bounce; }
            if (a.y + a.r > H) { a.y = H - a.r; a.vy = -Math.abs(a.vy) * bounce; }
            if (Math.abs(a.vx) > 0.01 || Math.abs(a.vy) > 0.01) allIdle = false;
        }
        if (!allIdle || dragBall) {
            _idleFrames = 0;
            for (var i = 0; i < balls.length; i++) {
                for (var j = i + 1; j < balls.length; j++) {
                    var a = balls[i], b = balls[j];
                    var dx = b.x - a.x, dy = b.y - a.y;
                    var distSq = dx * dx + dy * dy;
                    var minD = a.r + b.r;
                    if (distSq < minD * minD && distSq > 0.0001) {
                        var dist = Math.sqrt(distSq);
                        var nx = dx / dist, ny = dy / dist;
                        var overlap = (minD - dist) * 0.5;
                        if (a !== dragBall) { a.x -= nx * overlap; a.y -= ny * overlap; }
                        if (b !== dragBall) { b.x += nx * overlap; b.y += ny * overlap; }
                        var dvx = a.vx - b.vx, dvy = a.vy - b.vy;
                        var dot = dvx * nx + dvy * ny;
                        if (dot > 0) {
                            var imp = dot * 0.9;
                            if (a !== dragBall) { a.vx -= imp * nx; a.vy -= imp * ny; }
                            if (b !== dragBall) { b.vx += imp * nx; b.vy += imp * ny; }
                        }
                    }
                }
            }
        } else {
            _idleFrames++;
        }
        if (_idleFrames < _IDLE_THRESHOLD) {
            for (var i = 0; i < balls.length; i++) {
                var b = balls[i];
                b.el.style.transform = 'translate(' + (b.x - b.r) + 'px,' + (b.y - b.r) + 'px)';
            }
            animId = requestAnimationFrame(step);
        } else {
            _animating = false;
        }
    }
    wakeUp();

    function _resume() {
        if (paused) { paused = false; _idleFrames = 0; }
        if (_rafStopped) { _rafStopped = false; animId = requestAnimationFrame(step); }
    }
    box._physicsResume = _resume;

    var ro = new ResizeObserver(function() {
        W = box.offsetWidth || 420;
    });
    ro.observe(box);

    box._physicsBalls = balls;
    box._physicsPause = function() { paused = true; };
    box._physicsCleanup = function() {
        cancelAnimationFrame(animId);
        ro.disconnect();
        box.removeEventListener('mousedown', onDown);
        window.removeEventListener('mousemove', onMove);
        window.removeEventListener('mouseup', onUp);
        box.removeEventListener('touchstart', onDown);
        window.removeEventListener('touchmove', onMove);
        window.removeEventListener('touchend', onUp);
    };
}

function filterThemeBalls(query) {
    var q = (query || '').toLowerCase().trim();
    var balls = document.querySelectorAll('#themePhysics .theme-ball');
    balls.forEach(function(b) {
        if (!q) {
            b.style.opacity = '';
            b.style.pointerEvents = '';
            return;
        }
        var name = (b.dataset.themeName || '').toLowerCase();
        var label = (b.querySelector('.theme-ball-label') || {}).textContent || '';
        label = label.toLowerCase();
        var match = name.indexOf(q) >= 0 || label.indexOf(q) >= 0;
        b.style.opacity = match ? '' : '0.15';
        b.style.pointerEvents = match ? '' : 'none';
    });
}

function selectTheme(name, el) {
    document.querySelectorAll('.theme-item').forEach(i => i.classList.remove('active'));
    document.querySelectorAll('.theme-ball').forEach(i => i.classList.remove('active'));
    if (el) el.classList.add('active');
    settings.current_theme = name;
    var t = allThemeData.find(x => x.name === name);
    if (!t && customThemesList) {
        t = customThemesList.find(x => x.name === name);
    }
    if (t) {
        if (t.custom) {
            customThemeColors = { name: 'custom', bg: t.bg, fg: t.fg, accent: t.accent, tip: t.tip, font_color: t.font_color };
            setStatus('主题：' + (t.display_name || '自定义') + '  ' + t.bg + ' / ' + t.fg + ' / ' + t.accent);
        } else {
            customThemeColors = null;
            setStatus('主题：' + t.name + '  ' + t.bg + ' / ' + t.fg + ' / ' + t.accent);
        }
        setColorPicker('capBg', t.bg);
        setColorPicker('capFg', t.fg);
        setColorPicker('capAccent', t.accent);
        setColorPicker('capTip', t.tip || mixHex(t.fg, t.bg, 0.5));
        setColorPicker('capFontColor', t.font_color || t.fg);
        previewThemeColors(t);
        try { api().preview_reader_theme(t); } catch(e) {}
    } else {
        customThemeColors = null;
    }
    autoSaveSettings();
}
function loadColorPalette(name) {
    let t = allThemeData.find(x => x.name === name);
    if (!t && customThemesList) { t = customThemesList.find(x => x.name === name); }
    if (!t && customThemeColors) { t = customThemeColors; }
    if (!t) return;
    setColorPicker('capAccent', t.accent);
    setColorPicker('capBg', t.bg);
    setColorPicker('capFg', t.fg);
    setColorPicker('capTip', t.tip || mixHex(t.fg, t.bg, 0.5));
    setColorPicker('capFontColor', t.font_color || t.fg);
}
function setColorPicker(id, color) {
    const picker = document.getElementById(id);
    const hex = document.getElementById(id + 'Hex');
    if (picker) picker.value = color;
    if (hex) hex.textContent = color;
}
function getColorPicker(id) {
    return document.getElementById(id).value;
}
function setupColorPaletteListeners() {
    const accentEl = document.getElementById('capAccent');
    if (accentEl) accentEl.addEventListener('input', function() {
        document.getElementById('capAccentHex').textContent = this.value;
        const accent = this.value;
        const bg = getColorPicker('capBg');
        const isLight = !isDarkColor(bg);
        const derived = deriveThemeFromAccent(accent, isLight, 30);
        setColorPicker('capBg', derived.bg);
        setColorPicker('capFg', derived.fg);
        setColorPicker('capTip', derived.tip);
        setColorPicker('capFontColor', derived.font_color);
        customThemeColors = {name:'custom', ...derived};
        previewThemeColors(customThemeColors);
        try { api().preview_reader_theme(customThemeColors); } catch(e) {}
        autoSaveSettings();
    });
    ['capBg', 'capFg', 'capTip', 'capFontColor'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.addEventListener('input', function() {
            document.getElementById(id + 'Hex').textContent = this.value;
            customThemeColors = {
                name: 'custom',
                bg: getColorPicker('capBg'),
                fg: getColorPicker('capFg'),
                accent: getColorPicker('capAccent'),
                tip: getColorPicker('capTip'),
                font_color: getColorPicker('capFontColor')
            };
            previewThemeColors(customThemeColors);
            try { api().preview_reader_theme(customThemeColors); } catch(e) {}
            if (id === 'capFontColor') { previewTypography(); }
            autoSaveSettings();
        });
    });
}
function hslToHex(h, s, l) {
    h = ((h % 360) + 360) % 360;
    s = Math.max(0, Math.min(1, s));
    l = Math.max(0, Math.min(1, l));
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
function randomThemeColors() {
    const h = Math.random() * 360;
    const s = 0.50 + Math.random() * 0.40;
    const l = 0.40 + Math.random() * 0.25;
    const accent = hslToHex(h, s, l);
    const isLight = Math.random() > 0.5;
    const sat = 10 + Math.floor(Math.random() * 50);
    const derived = deriveThemeFromAccent(accent, isLight, sat);
    customThemeColors = { name: 'custom', ...derived };
    setColorPicker('capBg', derived.bg);
    setColorPicker('capFg', derived.fg);
    setColorPicker('capAccent', accent);
    setColorPicker('capTip', derived.tip);
    setColorPicker('capFontColor', derived.font_color);
    const preview = { bg: derived.bg, fg: derived.fg, accent: derived.accent, tip: derived.tip };
    previewThemeColors(preview);
    try { api().preview_reader_theme(preview); } catch(e) {}
    autoSaveSettings();
}

async function exportThemeColors() {
    try {
        const path = await api().export_theme_color();
        if (path) {
            showToast('配色已导出');
        } else {
            showToast('导出已取消');
        }
    } catch (e) { showToast('导出配色失败'); }
}

async function importThemeColors() {
    try {
        const colors = await api().import_theme_color();
        if (colors) {
            allThemeData = [];
            await loadTheme();
            if (document.getElementById('pageSettings').classList.contains('active')) {
                await renderThemeGrid();
            }
            showToast('配色已导入');
        } else {
            showToast('导入已取消');
        }
    } catch (e) { showToast('导入配色失败'); }
}

async function addCustomTheme() {
    const colors = customThemeColors || {
        bg: getColorPicker('capBg'),
        fg: getColorPicker('capFg'),
        accent: getColorPicker('capAccent'),
        tip: getColorPicker('capTip'),
        font_color: getColorPicker('capFontColor'),
    };
    if (!colors.bg || !colors.fg || !colors.accent) {
        showToast('请先选择或随机生成配色');
        return;
    }
    showPrompt('保存配色', '为此配色命名（可留空）：', '', async function(name) {
        if (name === null) return;
        await _doSaveCustomTheme(colors, name || '');
    });
}
async function _doSaveCustomTheme(colors, name) {
    try {
        const r = await api().save_custom_theme(colors, name);
        if (r && r.success) {
            showToast('配色已保存（共 ' + r.count + ' 个自定义）');
            customThemesList = [];
            allThemeData = [];
            if (document.getElementById('pageSettings').classList.contains('active')) {
                await renderThemeGrid();
                var box = document.getElementById('themePhysics');
                if (box && box._physicsBalls) {
                    var lastBall = box._physicsBalls[box._physicsBalls.length - 1];
                    if (lastBall) {
                        lastBall.el.classList.add('pop-in');
                        lastBall.vx = (Math.random() - 0.5) * 6;
                        lastBall.vy = -3 - Math.random() * 2;
                    }
                }
            }
        } else {
            showToast(r ? r.error : '保存失败');
        }
    } catch (e) { showToast('保存配色失败'); }
}

async function _deleteCustomTheme(uid) {
    showConfirm('删除自定义配色', '确定要删除这个自定义配色吗？', async () => {
        try {
            const r = await api().delete_custom_theme(uid);
            if (r && r.success) {
                showToast('已删除（剩余 ' + r.count + ' 个自定义）');
                customThemesList = [];
                allThemeData = [];
                if (document.getElementById('pageSettings').classList.contains('active')) {
                    await renderThemeGrid();
                }
            } else {
                showToast(r ? r.error : '删除失败');
            }
        } catch (e) { showToast('删除失败'); }
    });
}

async function exportAllThemes() {
    try {
        const path = await api().export_all_themes();
        if (path) {
            showToast('自定义配色已导出');
        } else {
            showToast('导出已取消');
        }
    } catch (e) { showToast('导出失败'); }
}

async function importAllThemes() {
    try {
        const r = await api().import_all_themes();
        if (r && r.success) {
            showToast(r.message || ('已导入 ' + r.imported + ' 个配色'));
            customThemesList = [];
            allThemeData = [];
            if (document.getElementById('pageSettings').classList.contains('active')) {
                await renderThemeGrid();
            }
        } else {
            showToast(r ? r.error : '导入失败');
        }
    } catch (e) { showToast('导入失败'); }
}

async function resetCurrentTheme() {
    const current = settings.current_theme || '';
    if (!current || current.startsWith('ct_')) {
        showToast('自定义配色无需重置');
        return;
    }
    try {
        const r = await api().reset_theme_colors(current);
        if (r && r.success) {
            showToast('已恢复「' + current + '」默认配色');
            allThemeData = [];
            await loadTheme();
            if (document.getElementById('pageSettings').classList.contains('active')) {
                await renderThemeGrid();
                loadColorPalette(current);
            }
        } else {
            showToast(r ? r.error : '重置失败');
        }
    } catch (e) { showToast('重置失败'); }
}

async function applySettings() {
    try {
        settings.font_family = document.getElementById('fontFamily').value;
        settings.font_size = parseInt((document.getElementById('fontSize') || {}).value || settings.font_size || 18);
        settings.line_spacing = parseFloat((document.getElementById('lineSpacing').value / 10).toFixed(1));
        settings.paragraph_spacing = parseInt(document.getElementById('paragraphSpacing').value);
        settings.text_indent = parseInt(document.getElementById('textIndent').value);
        settings.font_color = getColorPicker('capFontColor');
        settings.home_bg_image = homeBgPath || '';
        settings.home_bg_opacity = parseInt(document.getElementById('homeBgOpacity').value) / 100;
        settings.reader_bg_image = readerBgPath || '';
        settings.reader_bg_opacity = parseInt(document.getElementById('readerBgOpacity').value) / 100;
        settings.background_image = settings.reader_bg_image;
        settings.background_opacity = settings.reader_bg_opacity;
        settings.notes_bg_image = notesBgPath || '';
        settings.notes_bg_opacity = parseInt(document.getElementById('notesBgOpacity')?.value || '8') / 100;
        if (customThemeColors) {
            settings.theme_colors = {
                bg: getColorPicker('capBg'),
                fg: getColorPicker('capFg'),
                accent: getColorPicker('capAccent'),
                tip: getColorPicker('capTip'),
                font_color: getColorPicker('capFontColor')
            };
        } else {
            delete settings.theme_colors;
        }
        await Promise.all([
            api().update_settings(settings),
            api().refresh_reader_settings().catch(() => {})
        ]);
        await loadTheme();
    } catch (e) {}
}

function resetTypography() {
    const fs = document.getElementById('lineSpacing'), fv = document.getElementById('lineSpacingValue');
    const ps = document.getElementById('paragraphSpacing'), pd = document.getElementById('paragraphSpacingValue');
    const ti = document.getElementById('textIndent'), td = document.getElementById('textIndentValue');
    const ff = document.getElementById('fontFamily');
    const fl = document.getElementById('fontFamilyLabel');
    if (fs) { fs.value = 18; if (fv) fv.textContent = '1.8'; }
    if (ps) { ps.value = 20; if (pd) pd.textContent = '20'; }
    if (ti) { ti.value = 2; if (td) td.textContent = '2'; }
    if (ff) ff.value = 'Microsoft YaHei';
    if (fl) fl.textContent = '微软雅黑';
    if (window.updateClickBar) { updateClickBar('lineSpacing'); updateClickBar('paragraphSpacing'); updateClickBar('textIndent'); }
    previewTypography();
    showToast('已恢复默认排版');
}

async function loadFontList() {
    const wrap = document.getElementById('fontFamilyWrap');
    const panel = document.getElementById('fontFamilyPanel');
    const hidden = document.getElementById('fontFamily');
    const label = document.getElementById('fontFamilyLabel');
    if (!wrap || !panel || !hidden) return;
    const current = hidden.value || 'Microsoft YaHei';
    const builtIn = [
        {name:'微软雅黑', value:'Microsoft YaHei'},
        {name:'宋体', value:'SimSun'},
        {name:'楷体', value:'KaiTi'},
        {name:'仿宋', value:'FangSong'},
        {name:'苹方', value:'PingFang SC'},
        {name:'思源黑体', value:'Noto Sans CJK SC'},
    ];
    let customs = [];
    try { customs = await api().get_custom_fonts(); } catch(e) {}
    if (customs.length > 0) {
        let styleEl = document.getElementById('customFontStyles');
        if (!styleEl) {
            styleEl = document.createElement('style');
            styleEl.id = 'customFontStyles';
            document.head.appendChild(styleEl);
        }
        let css = '';
        for (const f of customs) {
            const fontName = String(f.name).replace(/"/g, '\\"');
            const fontPath = String(f.path).replace(/\\/g, '/').replace(/"/g, '%22');
            css += '@font-face{font-family:"' + fontName + '";src:url("file:///' + fontPath + '");}\n';
        }
        styleEl.textContent = css;
    }
    panel.replaceChildren();
    for (const f of builtIn) panel.appendChild(createFontOption(f.name, f.value, f.value === current));
    if (customs.length > 0) {
        const groupLabel = document.createElement('div');
        groupLabel.className = 'font-dd-grp-label';
        groupLabel.textContent = '自定义字体';
        panel.appendChild(groupLabel);
        for (const f of customs) panel.appendChild(createFontOption(f.name, f.name, f.name === current, true));
    }
    const activeOpt = panel.querySelector('.font-dd-opt.active');
    if (label) label.textContent = activeOpt ? activeOpt.querySelector('.font-dd-name').textContent : '微软雅黑';
}

function createFontOption(name, value, active, removable) {
    const opt = document.createElement('div');
    opt.className = 'font-dd-opt' + (active ? ' active' : '');
    opt.dataset.val = value;
    opt.onclick = function() { pickFont(opt); };
    const text = document.createElement('span');
    text.className = 'font-dd-name';
    text.textContent = name;
    opt.appendChild(text);
    if (removable) {
        const rm = document.createElement('span');
        rm.className = 'font-dd-rm';
        rm.title = '移除并删除';
        rm.textContent = '✕';
        rm.onclick = function(e) { removeFontItem(e, value); };
        opt.appendChild(rm);
    }
    return opt;
}

function toggleFontDropdown() {
    const wrap = document.getElementById('fontFamilyWrap');
    if (!wrap) return;
    const isOpen = wrap.classList.contains('open');
    closeFontDropdown();
    if (!isOpen) wrap.classList.add('open');
}

function closeFontDropdown() {
    const wrap = document.getElementById('fontFamilyWrap');
    if (wrap) wrap.classList.remove('open');
}

function pickFont(el) {
    const hidden = document.getElementById('fontFamily');
    const label = document.getElementById('fontFamilyLabel');
    if (hidden) hidden.value = el.dataset.val;
    if (label) label.textContent = el.querySelector('.font-dd-name').textContent;
    document.querySelectorAll('#fontFamilyPanel .font-dd-opt').forEach(o => o.classList.remove('active'));
    el.classList.add('active');
    closeFontDropdown();
    previewTypography();
}

async function removeFontItem(e, name) {
    e.stopPropagation();
    try {
        const ok = await api().remove_custom_font(name);
        if (ok) {
            const hidden = document.getElementById('fontFamily');
            if (hidden && hidden.value === name) {
                hidden.value = 'Microsoft YaHei';
                const label = document.getElementById('fontFamilyLabel');
                if (label) label.textContent = '微软雅黑';
            }
            await loadFontList();
            previewTypography();
            showToast('已移除: ' + name);
        }
    } catch (e) { showToast('移除失败'); }
}

document.addEventListener('click', function(e) {
    const wrap = document.getElementById('fontFamilyWrap');
    if (wrap && !wrap.contains(e.target)) closeFontDropdown();
});

async function addCustomFont() {
    try {
        const result = await api().import_font();
        if (result && result.count > 0) {
            await loadFontList();
            const hidden = document.getElementById('fontFamily');
            const label = document.getElementById('fontFamilyLabel');
            if (hidden && result.names && result.names.length > 0) {
                hidden.value = result.names[0];
                if (label) label.textContent = result.names[0];
                previewTypography();
            }
            showToast('已导入 ' + result.count + ' 个字体');
        }
    } catch (e) { showToast('导入字体失败'); }
}

async function openFontsFolder() {
    try { await api().open_fonts_folder(); } catch (e) { showToast('打开文件夹失败'); }
}

let _autoSaveTimer = null;
function autoSaveSettings() {
    clearTimeout(_autoSaveTimer);
    _autoSaveTimer = setTimeout(() => { applySettings(); }, 500);
}

let homeBgPath = null;
let homeBgDataUrl = null;
let readerBgPath = null;

async function selectHomeBg() {
    try {
        const result = await api().open_image_dialog('home');
        if (!result || result.cancelled) return;
        if (!result.success) { showToast(result.error || '选择图片失败'); return; }
        homeBgPath = result.path;
        homeBgDataUrl = result.data_url;
        settings.home_bg_image = result.path;
        document.getElementById('homeBgStatus').textContent = '✓';
        document.getElementById('homeBgStatus').style.color = 'var(--accent)';
        applyHomeBg(result.data_url);
        await applySettings();
        showToast('已设置主页背景');
    } catch (e) { showToast('选择图片失败'); }
}

function clearHomeBg() {
    homeBgPath = null;
    homeBgDataUrl = null;
    settings.home_bg_image = '';
    document.getElementById('homeBgStatus').textContent = '-';
    document.getElementById('homeBgStatus').style.color = '';
    removeHomeBg();
    autoSaveSettings();
    showToast('已清除主页背景');
}

async function selectReaderBg() {
    try {
        const result = await api().open_image_dialog('reader');
        if (!result || result.cancelled) return;
        if (!result.success) { showToast(result.error || '选择图片失败'); return; }
        readerBgPath = result.path;
        settings.reader_bg_image = result.path;
        settings.background_image = result.path;
        document.getElementById('readerBgStatus').textContent = '✓';
        document.getElementById('readerBgStatus').style.color = 'var(--accent)';
        await applySettings();
        previewTypography();
        showToast('已设置阅读背景');
    } catch (e) { showToast('选择图片失败'); }
}

function clearReaderBg() {
    readerBgPath = null;
    settings.reader_bg_image = '';
    settings.background_image = '';
    document.getElementById('readerBgStatus').textContent = '-';
    document.getElementById('readerBgStatus').style.color = '';
    previewTypography();
    autoSaveSettings();
    showToast('已清除阅读背景');
}

let notesBgPath = null;
let notesBgDataUrl = null;
async function selectNotesBg() {
    try {
        const result = await api().open_image_dialog('notes');
        if (!result || result.cancelled) return;
        if (!result.success) { showToast(result.error || '选择图片失败'); return; }
        notesBgPath = result.path;
        notesBgDataUrl = result.data_url;
        settings.notes_bg_image = result.path;
        document.getElementById('notesBgStatus').textContent = '✓';
        document.getElementById('notesBgStatus').style.color = 'var(--accent)';
        await applySettings();
        showToast('已设置便签背景');
    } catch (e) { showToast('选择图片失败'); }
}
function clearNotesBg() {
    notesBgPath = null;
    notesBgDataUrl = null;
    settings.notes_bg_image = '';
    document.getElementById('notesBgStatus').textContent = '-';
    document.getElementById('notesBgStatus').style.color = '';
    autoSaveSettings();
    showToast('已清除便签背景');
}

function applyHomeBg(dataUrl) {
    if (homeBgPath) {
        const opacity = parseInt(document.getElementById('homeBgOpacity').value) / 100;
        const url = dataUrl || homeBgDataUrl;
        if (!url) return;
        homeBgDataUrl = url;
        const cs = getComputedStyle(document.documentElement);
        const bgHex = cs.getPropertyValue('--bg').trim();
        document.body.style.background = bgHex + ' url(' + url + ') center/cover no-repeat fixed';
        const app = document.getElementById('appRoot');
        const r = parseInt(bgHex.replace('#','').substring(0,2), 16) || 12;
        const g = parseInt(bgHex.replace('#','').substring(2,4), 16) || 12;
        const b = parseInt(bgHex.replace('#','').substring(4,6), 16) || 20;
        app.style.background = 'rgba(' + r + ',' + g + ',' + b + ',' + (1 - opacity) + ')';
    }
}

function removeHomeBg() {
    document.body.style.background = '';
    const app = document.getElementById('appRoot');
    app.style.background = '';
}

function setupFontSizeSlider() {
    const s = document.getElementById('fontSize'), d = document.getElementById('fontSizeValue');
    if (s && d) s.addEventListener('input', () => { d.textContent = s.value; previewTypography(); });
    window._onHomeBgChange = function() { applyHomeBg(); autoSaveSettings(); };
}
function setupLineSpacingSlider() {
    document.querySelectorAll('.click-bar[data-input]').forEach(initClickBar);
    document.getElementById('fontFamily').addEventListener('change', () => previewTypography());
}

function initClickBar(bar) {
    const inputId = bar.dataset.input;
    const input = document.getElementById(inputId);
    if (!input) return;
    const min = parseFloat(bar.dataset.min);
    const max = parseFloat(bar.dataset.max);
    const step = parseFloat(bar.dataset.step) || 1;
    const divVal = bar.dataset.displayDiv ? parseFloat(bar.dataset.displayDiv) : 0;
    const suffix = bar.dataset.suffix || '';
    const cbName = bar.dataset.callback || '';
    const fill = bar.querySelector('.click-bar-fill');
    const dot = bar.querySelector('.click-bar-dot');
    const tip = bar.querySelector('.click-bar-tooltip');

    function updateBar(val) {
        const pct = ((val - min) / (max - min)) * 100;
        fill.style.width = pct + '%';
        dot.style.left = pct + '%';
        const display = (divVal ? (val / divVal).toFixed(1) : val) + suffix;
        if (tip) tip.textContent = display;
        const svEl = bar.parentElement.querySelector('.sv');
        if (svEl) svEl.textContent = display;
    }

    function setFromX(clientX) {
        const rect = bar.getBoundingClientRect();
        let pct = (clientX - rect.left) / rect.width;
        pct = Math.max(0, Math.min(1, pct));
        let val = min + pct * (max - min);
        val = Math.round(val / step) * step;
        val = Math.max(min, Math.min(max, val));
        input.value = val;
        updateBar(val);
        if (cbName && window[cbName]) { try { window[cbName](); } catch(e) {} }
        else { previewTypography(); }
    }

    updateBar(parseFloat(input.value));

    bar.addEventListener('mousedown', function(e) {
        e.preventDefault();
        setFromX(e.clientX);
        function onMove(ev) { setFromX(ev.clientX); }
        function onUp() { document.removeEventListener('mousemove', onMove); document.removeEventListener('mouseup', onUp); }
        document.addEventListener('mousemove', onMove);
        document.addEventListener('mouseup', onUp);
    });

    bar.addEventListener('touchstart', function(e) {
        e.preventDefault();
        setFromX(e.touches[0].clientX);
        function onMove(ev) { ev.preventDefault(); setFromX(ev.touches[0].clientX); }
        function onUp() { document.removeEventListener('touchmove', onMove); document.removeEventListener('touchend', onUp); }
        document.addEventListener('touchmove', onMove, { passive: false });
        document.addEventListener('touchend', onUp);
    }, { passive: false });
}

window.updateClickBar = function(inputId) {
    const bar = document.querySelector('.click-bar[data-input="' + inputId + '"]');
    if (!bar) return;
    const input = document.getElementById(inputId);
    if (!input) return;
    const min = parseFloat(bar.dataset.min);
    const max = parseFloat(bar.dataset.max);
    const divVal = bar.dataset.displayDiv ? parseFloat(bar.dataset.displayDiv) : 0;
    const suffix = bar.dataset.suffix || '';
    const fill = bar.querySelector('.click-bar-fill');
    const dot = bar.querySelector('.click-bar-dot');
    const tip = bar.querySelector('.click-bar-tooltip');
    const val = parseFloat(input.value);
    const pct = ((val - min) / (max - min)) * 100;
    fill.style.width = pct + '%';
    dot.style.left = pct + '%';
    const display = (divVal ? (val / divVal).toFixed(1) : val) + suffix;
    if (tip) tip.textContent = display;
    const svEl = bar.parentElement.querySelector('.sv');
    if (svEl) svEl.textContent = display;
};

function previewTypography() {
    const payload = {
        font_family: document.getElementById('fontFamily').value,
        font_size: parseInt((document.getElementById('fontSize') || {}).value || settings.font_size || 18),
        line_spacing: parseFloat((document.getElementById('lineSpacing').value / 10).toFixed(1)),
        paragraph_spacing: parseInt(document.getElementById('paragraphSpacing').value),
        text_indent: parseInt(document.getElementById('textIndent').value),
        font_color: getColorPicker('capFontColor'),
        background_opacity: parseInt(document.getElementById('readerBgOpacity').value) / 100,
        reader_bg_image: readerBgPath || '',
    };
    try { api().preview_typography(payload); } catch (e) {}
    autoSaveSettings();
}

async function minimizeWindow() { try { await api().minimize_window(); } catch (e) { showToast('最小化失败'); } }
async function toggleMaximize() {
    try {
        const m = await api().toggle_maximize();
        document.getElementById('maxBtn').textContent = m ? '❐' : '□';
    } catch (e) { showToast('最大化切换失败'); }
}
async function closeWindow() { try { await api().close_window(); } catch (e) { showToast('关闭窗口失败'); } }

function setupDragDrop() {
    const appRoot = document.getElementById('appRoot');
    const overlay = document.getElementById('dragOverlay');
    let dragCounter = 0;

    appRoot.addEventListener('dragenter', function(e) {
        e.preventDefault();
        e.stopPropagation();
        dragCounter++;
        overlay.classList.add('active');
    });

    appRoot.addEventListener('dragover', function(e) {
        e.preventDefault();
        e.stopPropagation();
    });

    appRoot.addEventListener('dragleave', function(e) {
        e.preventDefault();
        e.stopPropagation();
        dragCounter--;
        if (dragCounter <= 0) {
            dragCounter = 0;
            overlay.classList.remove('active');
        }
    });

    appRoot.addEventListener('drop', async function(e) {
        e.preventDefault();
        e.stopPropagation();
        dragCounter = 0;
        overlay.classList.remove('active');

        const files = e.dataTransfer.files;
        if (!files || files.length === 0) return;

        const paths = [];
        for (let i = 0; i < files.length; i++) {
            if (files[i].path) paths.push(files[i].path);
        }
        if (paths.length > 0) {
            await importBooks(paths);
            return;
        }

        var added = 0, errors = [], skipped = [];
        var total = files.length;
        for (var i = 0; i < total; i++) {
            var file = files[i];
            setStatus('导入中 (' + (i + 1) + '/' + total + ')：' + file.name);
            try {
                var base64 = await _readFileAsBase64(file);
                var r = await api().import_book_from_content(file.name, base64);
                if (r && r.added > 0) added += r.added;
                if (r && r.skipped) skipped = skipped.concat(r.skipped);
                if (r && r.errors) errors = errors.concat(r.errors);
            } catch (err) {
                errors.push(file.name + ': ' + (err.message || err));
            }
        }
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
    });
}

function _readFileAsBase64(file) {
    return new Promise(function(resolve, reject) {
        var reader = new FileReader();
        reader.onload = function() {
            var arr = new Uint8Array(reader.result);
            var CHUNK = 8192;
            var parts = [];
            for (var i = 0; i < arr.length; i += CHUNK) {
                parts.push(String.fromCharCode.apply(null, arr.subarray(i, i + CHUNK)));
            }
            resolve(btoa(parts.join('')));
        };
        reader.onerror = function() { reject(new Error('读取文件失败')); };
        reader.readAsArrayBuffer(file);
    });
}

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

// ── 自动更新 UI ──
// 徽标是「被动」的：后端每 24h 静默检查，发现新版才 evaluate_js 推给前端（onUpdateNotify），
// 前端不做常驻轮询；只有面板打开或任务进行中才轮询 get_update_status() 拿进度。
const _UP_TEXT = {
    idle: '尚未检查',
    checking: '正在检查更新…',
    available: '发现新版本',
    up_to_date: '已是最新版本',
    benchmarking: '正在测速，挑选最快的源…',
    downloading: '正在下载更新…',
    verifying: '正在校验下载内容…',
    ready: '下载完成，可重启安装',
    installing: '正在重启到新版本…',
    failed: '更新失败',
    check_failed: '检查未成功'
};
const _UP_ACTIVE_PHASES = ['checking', 'benchmarking', 'downloading', 'verifying', 'installing'];
let _upPanelEl = null;
let _upPanelOpen = false;
let _upPollTimer = null;
let _upPolling = false;
let _upTaskActive = false;
let _upSrcSig = '';

function _upBytes(n) {
    n = Number(n) || 0;
    if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB';
    if (n >= 1024) return (n / 1024).toFixed(0) + ' KB';
    return n + ' B';
}

function _upSpeed(bps) {
    bps = Number(bps) || 0;
    return bps > 0 ? _upBytes(bps) + '/s' : '';
}

function _upEta(sec) {
    sec = Math.max(0, Math.round(Number(sec) || 0));
    if (!sec) return '';
    if (sec < 60) return sec + ' 秒';
    const m = Math.floor(sec / 60);
    return m < 60 ? m + ' 分 ' + (sec % 60) + ' 秒' : Math.floor(m / 60) + ' 小时';
}

function _upBadgeEl() {
    const bar = document.querySelector('.status-bar');
    if (!bar) return null;
    let b = document.getElementById('updateBadge');
    if (!b) {
        b = document.createElement('span');
        b.id = 'updateBadge';
        b.className = 'update-badge hidden';
        b.textContent = '↑ 新版';
        b.addEventListener('click', function() { openUpdatePanel(false); });
        bar.insertBefore(b, document.getElementById('versionText') || null);
    }
    return b;
}

function initUpdateUi() {
    const badge = _upBadgeEl();
    if (!badge) return;
    const v = document.getElementById('versionText');
    if (v && !v.dataset.updateBound) {
        v.dataset.updateBound = '1';
        v.title = '点击检查更新';
        v.addEventListener('click', function() { openUpdatePanel(true); });
    }
    // 后端检查可能早于本页初始化完成，取一次现成状态补上徽标
    _upRefresh();
}

function _upEnsurePanel() {
    if (_upPanelEl) return _upPanelEl;
    const box = document.createElement('div');
    box.className = 'update-panel';
    box.id = 'updatePanel';
    box.innerHTML =
        '<div class="up-head"><span class="up-title" id="upTitle">自动更新</span>' +
        '<span class="up-close" id="upClose">✕</span></div>' +
        '<div class="up-versions" id="upVersions"></div>' +
        '<div class="up-notes hidden" id="upNotes"></div>' +
        '<div class="up-sources hidden" id="upSources"></div>' +
        '<div class="up-bar hidden" id="upBar"><div class="up-bar-fill" id="upBarFill"></div></div>' +
        '<div class="up-meta" id="upMeta"></div>' +
        '<div class="up-actions" id="upActions">' +
        '<button class="up-btn primary" data-act="download">下载更新</button>' +
        '<button class="up-btn primary" data-act="apply">重启安装</button>' +
        '<button class="up-btn" data-act="check">重新检查</button>' +
        '<button class="up-btn" data-act="cancel">取消</button>' +
        '<button class="up-btn" data-act="open_page">打开下载页</button>' +
        '</div>';
    document.body.appendChild(box);
    _upPanelEl = box;
    box.querySelector('#upClose').addEventListener('click', closeUpdatePanel);
    box.querySelectorAll('#upActions [data-act]').forEach(function(btn) {
        btn.addEventListener('click', function() { updateAction(btn.dataset.act); });
    });
    return box;
}

function openUpdatePanel(check) {
    _upEnsurePanel().classList.add('active');
    _upPanelOpen = true;
    _upStartPoll();
    if (check) updateAction('check');
    else _upRefresh();
}

function closeUpdatePanel() {
    _upPanelOpen = false;
    if (_upPanelEl) _upPanelEl.classList.remove('active');
    _upStopPollIfNeeded();
}

function _upStartPoll() {
    if (_upPollTimer) return;
    _upPolling = true;
    _upPollTimer = setInterval(_upRefresh, 1000);
    _upRefresh();
}

function _upStopPollIfNeeded() {
    if (_upPolling && !_upPanelOpen && !_upTaskActive) {
        clearInterval(_upPollTimer);
        _upPollTimer = null;
        _upPolling = false;
    }
}

async function _upRefresh() {
    if (!api()) return;
    try {
        _upRender(await api().get_update_status());
    } catch (e) { /* 关闭窗口等瞬时失败，下一轮再取 */ }
}

function _upApplyBadge(st) {
    const b = _upBadgeEl();
    if (!b) return;
    if (st.skipped) { b.classList.add('hidden'); return; }
    // 只有「真的有事发生」的相位才亮徽标；check_failed 不在表内——后台每 24h 的静默检查
    // 失败（比如清单还没发布）不该在状态栏留一个红色标记吓用户。
    const pct = Math.round((Number(st.progress) || 0) * 100);
    let text = '', title = '';
    if (st.phase === 'available') {
        text = '↑ 新版';
        title = '发现新版本 ' + (st.remote_version || '') + '，点击查看';
    } else if (st.phase === 'ready') {
        text = '↑ 待安装';
        title = '新版本已下载，点击重启安装';
    } else if (st.phase === 'benchmarking') {
        text = '↓ 测速';
        title = '正在比较各更新源速度，点击查看';
    } else if (st.phase === 'downloading') {
        text = '↓ ' + pct + '%';
        title = '正在下载更新，点击查看进度';
    } else if (st.phase === 'verifying') {
        text = '↓ 校验';
        title = '正在校验下载内容';
    } else if (st.phase === 'failed') {
        text = '↑ 失败';
        title = '更新失败：' + (st.error || '') + '，点击查看';
    }
    b.classList.toggle('hidden', !text);
    b.classList.toggle('warn', st.phase === 'failed');
    if (!text) return;
    b.textContent = text;
    b.title = title;
}

function _upRender(st) {
    if (!st) return;
    _upTaskActive = _UP_ACTIVE_PHASES.indexOf(st.phase) >= 0;
    _upApplyBadge(st);
    _upMaybePrompt(st);
    if (!_upPanelOpen) { _upStopPollIfNeeded(); return; }

    const el = function(id) { return document.getElementById(id); };
    el('upTitle').textContent = _UP_TEXT[st.phase] || st.phase;

    const versions = el('upVersions');
    if (st.remote_version) {
        versions.innerHTML = '当前 ' + escapeHtml(st.local_version || '') +
            ' → 最新 <b>' + escapeHtml(st.remote_version) + '</b>';
        versions.style.display = '';
    } else {
        versions.innerHTML = '';
        versions.style.display = 'none';
    }

    const notes = el('upNotes');
    notes.textContent = st.notes || '';
    notes.classList.toggle('hidden', !st.notes);

    const sources = el('upSources');
    const list = st.sources || [];
    const sig = list.map(function(s) { return s.label + ':' + s.speed; }).join('|') + '#' + st.source;
    if (sig !== _upSrcSig) {
        _upSrcSig = sig;
        sources.innerHTML = list.map(function(s) {
            const picked = s.label === st.source;
            return '<div class="up-src' + (picked ? ' picked' : '') + '">' +
                '<span class="up-src-name">' + (picked ? '● ' : '○ ') + escapeHtml(s.label) + '</span>' +
                '<span class="up-src-speed">' + escapeHtml(_upSpeed(s.speed)) + '</span></div>';
        }).join('');
    }
    sources.classList.toggle('hidden', !list.length);

    const bar = el('upBar');
    const showBar = ['benchmarking', 'downloading', 'verifying', 'ready'].indexOf(st.phase) >= 0;
    bar.classList.toggle('hidden', !showBar);
    el('upBarFill').style.width = Math.round((Number(st.progress) || 0) * 100) + '%';

    const meta = el('upMeta');
    if (st.error) {
        meta.textContent = st.error;
        meta.classList.add('error');
    } else {
        meta.classList.remove('error');
        const bits = [];
        if (st.total) bits.push(_upBytes(st.downloaded) + ' / ' + _upBytes(st.total));
        const sp = _upSpeed(st.speed);
        if (sp) bits.push(sp);
        const eta = _upEta(st.eta);
        if (eta) bits.push('剩余 ' + eta);
        if (st.source) bits.push('来源 ' + st.source);
        meta.textContent = bits.join(' · ');
    }

    const visible = {
        download: st.phase === 'available',
        apply: st.phase === 'ready',
        check: st.phase === 'idle' || st.phase === 'up_to_date' || st.phase === 'failed' || st.phase === 'check_failed',
        cancel: st.phase === 'benchmarking' || st.phase === 'downloading',
        // 检查没成时下载页往往是唯一能立刻动手的出口（自己去看有没有新版发布）
        open_page: st.phase === 'failed' || st.phase === 'check_failed'
    };
    document.querySelectorAll('#upActions [data-act]').forEach(function(btn) {
        btn.style.display = visible[btn.dataset.act] ? '' : 'none';
    });
    _upStopPollIfNeeded();
}

async function updateAction(act) {
    if (!api()) return;
    try {
        let st = null;
        if (act === 'check') st = await api().check_for_updates();
        else if (act === 'download') st = await api().start_update_download();
        else if (act === 'cancel') st = await api().cancel_update_download();
        else if (act === 'apply') {
            const r = await api().apply_update();
            if (r && r.manual && r.url) api().open_url_in_browser(r.url);
            else if (r && !r.success) showToast(r.error || '安装失败');
            return;
        } else if (act === 'open_page') {
            await api().open_release_page();
            return;
        }
        if (st) _upRender(st);
        _upStartPoll();
    } catch (e) {
        showToast('更新操作失败');
    }
}

// 后端 evaluate_js 的入口：静默检查有结果时推一次，前端不做常驻轮询
window.onUpdateNotify = function(payload) {
    if (!payload) return;
    _upApplyBadge(payload);
    _upMaybePrompt(payload);
    if (_upPanelOpen) _upRender(payload);
};

document.addEventListener('click', e => { if (!e.target.closest('.context-menu')) hideContextMenu(); });
document.addEventListener('click', function(e) {
    var menu = document.getElementById('capMoreMenu');
    if (menu && !e.target.closest('.cap-more-btn')) menu.classList.remove('show');
});

function toggleCapMore(e) {
    e.stopPropagation();
    var menu = document.getElementById('capMoreMenu');
    if (menu) menu.classList.toggle('show');
}

// 窗口拖动：优先让 Windows 接管（系统模态循环，零延迟 + 边缘吸附）；
// 350ms 内窗口没动说明系统没接管，退回逐帧 move，避免标题栏变“假死”。
let _gestureActive = false;
document.addEventListener('mousedown', function () { _gestureActive = true; }, true);
document.addEventListener('mouseup', function () { _gestureActive = false; }, true);

(function setupDrag() {
    const titleBar = document.getElementById('titleBar');
    if (!titleBar) return;
    let dragging = false, lastX = 0, lastY = 0;
    let _dragRAF = null, dx = 0, dy = 0;
    let nativeDrag = false;
    let nativeDragDone = true;

    try {
        if (api() && api().native_window_support) {
            api().native_window_support().then(function (s) {
                nativeDrag = !!(s && s.drag);
            }).catch(function () { nativeDrag = false; });
        }
    } catch (e) { nativeDrag = false; }

    function beginJsDrag(x, y) {
        dragging = true; lastX = x; lastY = y; dx = 0; dy = 0;
    }

    document.addEventListener('mousemove', e => {
        if (!dragging) return;
        dx += e.screenX - lastX; dy += e.screenY - lastY;
        lastX = e.screenX; lastY = e.screenY;
        if (!_dragRAF) {
            _dragRAF = requestAnimationFrame(() => {
                if (dx || dy) { try { api().move_main_window(dx, dy); } catch (e2) {} }
                dx = 0; dy = 0; _dragRAF = null;
            });
        }
    });
    document.addEventListener('mouseup', () => {
        if (!dragging) return;
        dragging = false;
        try { api().finish_main_window_drag().catch(function () {}); } catch (e) {}
        try { api().save_main_window_geometry().catch(function () {}); } catch (e) {}
    });

    titleBar.addEventListener('mousedown', function (e) {
        if (e.target.closest('.win-btn') || e.target.closest('input')) return;
        if (!nativeDrag) { beginJsDrag(e.screenX, e.screenY); return; }

        const sx = e.screenX, sy = e.screenY;
        let origin = null;
        nativeDragDone = false;
        try {
            api().get_main_window_position().then(function (p) { origin = p; }).catch(function () {});
            api().start_window_drag().then(function (ok) {
                nativeDragDone = true;
                if (ok) { try { api().save_main_window_geometry().catch(function () {}); } catch (e2) {} }
            }).catch(function () { nativeDragDone = true; });
        } catch (err) {
            nativeDrag = false;
            beginJsDrag(sx, sy);
            return;
        }
        // 系统若没接管，窗口位置不会变：这时接管回来，别让用户以为卡死
        setTimeout(function () {
            if (!_gestureActive || !nativeDragDone) return;
            api().get_main_window_position().then(function (pos) {
                if (!origin || !pos) return;
                if (Math.abs(pos.x - origin.x) + Math.abs(pos.y - origin.y) < 3) {
                    nativeDrag = false;
                    beginJsDrag(sx, sy);
                }
            }).catch(function () {});
        }, 350);
    });
})();

// 右下角缩放手柄：frameless 窗口没有系统边框，自己补一个
(function setupResizeGrip() {
    if (!document.body || document.getElementById('mainResizeGrip')) return;
    const grip = document.createElement('div');
    grip.id = 'mainResizeGrip';
    grip.title = '拖动调整窗口大小';
    document.body.appendChild(grip);

    let nativeResize = false;
    let nativeResizeDone = true;
    try {
        if (api() && api().native_window_support) {
            api().native_window_support().then(function (s) {
                nativeResize = !!(s && s.resize);
            }).catch(function () { nativeResize = false; });
        }
    } catch (e) { nativeResize = false; }

    let resizing = false, startX = 0, startY = 0, startW = 0, startH = 0;

    function onMove(e) {
        if (!resizing) return;
        api().resize_main_window(startW + (e.screenX - startX), startH + (e.screenY - startY));
    }

    function beginJsResize(size, sx, sy) {
        resizing = true;
        startX = sx; startY = sy;
        startW = (size && size.width) || 1200;
        startH = (size && size.height) || 800;
        document.addEventListener('mousemove', onMove);
        document.addEventListener('mouseup', onUp);
    }

    let lastSize = null;

    function onUp() {
        if (!resizing) return;
        resizing = false;
        document.removeEventListener('mousemove', onMove);
        document.removeEventListener('mouseup', onUp);
        try { api().finish_main_window_drag().catch(function () {}); } catch (e) {}
        try { api().get_main_window_size().then(function (s) {
            if (s && s.width) api().save_main_window_size(s.width, s.height);
        }); } catch (e) {}
        try { api().save_main_window_geometry().catch(function () {}); } catch (e) {}
    }

    grip.addEventListener('mousedown', function (e) {
        e.preventDefault();
        e.stopPropagation();
        const sx = e.screenX, sy = e.screenY;

        if (!nativeResize) {
            api().get_main_window_size().then(function (s) {
                lastSize = s;
                beginJsResize(s, sx, sy);
            });
            return;
        }

        let origin = null;
        nativeResizeDone = false;
        try {
            api().get_main_window_size().then(function (s) { origin = s; }).catch(function () {});
            api().start_window_resize('bottom-right').then(function (ok) {
                nativeResizeDone = true;
                if (ok) {
                    try { api().get_main_window_size().then(function (s) {
                        if (s && s.width) api().save_main_window_size(s.width, s.height);
                    }); } catch (err) {}
                    try { api().save_main_window_geometry().catch(function () {}); } catch (err) {}
                } else {
                    nativeResize = false;
                }
            }).catch(function () { nativeResizeDone = true; nativeResize = false; });
        } catch (err) { nativeResize = false; nativeResizeDone = true; }

        // 同样加个兜底：系统没接管就自己算
        setTimeout(function () {
            if (!_gestureActive || resizing || !nativeResizeDone) return;
            api().get_main_window_size().then(function (now) {
                if (!origin || !now) return;
                if (now.width === origin.width && now.height === origin.height) {
                    nativeResize = false;
                    beginJsResize(now, sx, sy);
                }
            }).catch(function () {});
        }, 350);
    });
})();

document.addEventListener('visibilitychange', () => {
    if (!document.hidden) _shelfDirty = true;
});

function applyStaggerDelays(selector) {
    document.querySelectorAll(selector || '.book-row').forEach(function(row, i) {
        row.style.animationDelay = (i * 30) + 'ms';
    });
}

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

function selectAllNotes() {
    return;
}

async function deleteSelectedNotes() {
    return;
}

async function deleteAllNotes() {
    return;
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

// 公共页面模板（设置页/日志页/说明页），由 renderPartials() 在 DOMContentLoaded 时注入
// pywebview file:// 不支持父路径回溯，故 HTML 内联于此而非 fetch
const _PARTIAL_SETTINGS = '<div class="inline-settings"><div class="is-card"><div class="is-card-title">§palette 主题配色</div><div class="theme-grid" id="themeGrid"></div><div class="is-divider"></div><div class="is-label">自定义颜色</div><div class="cap-row" id="colorPalette"><div class="cap-col"><input type="color" class="cap-dot" id="capBg" data-key="bg" value="#f5eed8"><span class="cap-label">背景</span><span class="cap-hex" id="capBgHex">#f5eed8</span></div><div class="cap-col"><input type="color" class="cap-dot" id="capFg" data-key="fg" value="#4a4030"><span class="cap-label">文字</span><span class="cap-hex" id="capFgHex">#4a4030</span></div><div class="cap-col"><input type="color" class="cap-dot" id="capAccent" data-key="accent" value="#b89858"><span class="cap-label">强调</span><span class="cap-hex" id="capAccentHex">#b89858</span></div><div class="cap-col"><input type="color" class="cap-dot" id="capTip" data-key="tip" value="#a09070"><span class="cap-label">提示</span><span class="cap-hex" id="capTipHex">#a09070</span></div><div class="cap-col"><input type="color" class="cap-dot" id="capFontColor" data-key="font_color" value="#574c3c"><span class="cap-label">阅读色</span><span class="cap-hex" id="capFontColorHex">#574c3c</span></div><div class="cap-btns"><button class="btn btn-accent" onclick="randomThemeColors()">🎲 随机</button><button class="btn btn-ghost" onclick="addCustomTheme()">＋ 增加</button><button class="btn btn-ghost" onclick="resetCurrentTheme()">↩ 恢复默认</button><div class="cap-more-btn"><button class="btn btn-ghost" onclick="toggleCapMore(event)">⋯</button><div class="cap-more-menu" id="capMoreMenu"><div class="cap-more-item" onclick="importAllThemes()">📥 导入</div><div class="cap-more-item" onclick="exportAllThemes()">📤 导出</div><div class="cap-more-item" onclick="resetApp()" style="color:var(--danger);">🔄 重置应用</div></div></div></div></div></div><div class="is-card"><div class="is-card-title">§book 阅读排版 <span style="margin-left:auto;cursor:pointer;font-size:9px;color:var(--fg3);font-weight:400;" onclick="resetTypography()">↩ 恢复默认</span></div><div style="display:flex;flex-direction:column;gap:8px;"><div style="display:flex;align-items:center;gap:8px;"><span style="font-size:10px;color:var(--fg2);width:32px;flex-shrink:0;">字体</span><div id="fontFamilyWrap" class="font-dd-wrap" style="flex:1;position:relative;"><div id="fontFamilyTrigger" class="font-dd-trigger" onclick="toggleFontDropdown()"><span id="fontFamilyLabel">微软雅黑</span><span class="font-dd-arrow">▾</span></div><div id="fontFamilyPanel" class="font-dd-panel"></div></div><input type="hidden" id="fontFamily" value="Microsoft YaHei"><button class="btn btn-ghost" onclick="addCustomFont()" style="padding:3px 8px;font-size:10px;flex-shrink:0;" title="添加字体文件">＋</button><button class="btn btn-ghost" onclick="openFontsFolder()" style="padding:3px 6px;font-size:10px;color:var(--fg3);flex-shrink:0;" title="打开字体文件夹">📂</button></div><div style="display:flex;align-items:center;gap:8px;"><span style="font-size:10px;color:var(--fg2);width:32px;flex-shrink:0;">行距</span><input type="range" id="lineSpacing" class="is-range" min="8" max="30" step="1" value="18" style="display:none;"><div class="click-bar" data-input="lineSpacing" data-min="8" data-max="30" data-step="1" data-display-div="10"><div class="click-bar-fill"></div><div class="click-bar-dot"></div><div class="click-bar-tooltip"></div></div><span class="sv" style="font-size:10px;width:28px;text-align:right;" id="lineSpacingValue">1.8</span></div><div style="display:flex;align-items:center;gap:8px;"><span style="font-size:10px;color:var(--fg2);width:32px;flex-shrink:0;">段距</span><input type="range" id="paragraphSpacing" class="is-range" min="-50" max="50" value="20" style="display:none;"><div class="click-bar" data-input="paragraphSpacing" data-min="-50" data-max="50" data-step="1"><div class="click-bar-fill"></div><div class="click-bar-dot"></div><div class="click-bar-tooltip"></div></div><span class="sv" style="font-size:10px;width:28px;text-align:right;" id="paragraphSpacingValue">20</span></div><div style="display:flex;align-items:center;gap:8px;"><span style="font-size:10px;color:var(--fg2);width:32px;flex-shrink:0;">缩进</span><input type="range" id="textIndent" class="is-range" min="0" max="10" step="1" value="2" style="display:none;"><div class="click-bar" data-input="textIndent" data-min="0" data-max="10" data-step="1"><div class="click-bar-fill"></div><div class="click-bar-dot"></div><div class="click-bar-tooltip"></div></div><span class="sv" style="font-size:10px;width:28px;text-align:right;" id="textIndentValue">2</span></div></div></div><div class="is-card"><div class="is-card-title">§image 背景</div><div style="display:flex;flex-direction:column;gap:6px;"><div style="display:flex;align-items:center;gap:8px;"><span style="font-size:10px;color:var(--fg3);width:52px;flex-shrink:0;">主页背景</span><span style="font-size:10px;color:var(--fg2);width:18px;flex-shrink:0;" id="homeBgStatus">-</span><input type="range" id="homeBgOpacity" class="is-range" min="1" max="50" value="10" style="display:none;"><div class="click-bar" data-input="homeBgOpacity" data-min="1" data-max="50" data-step="1" data-suffix="%" data-callback="_onHomeBgChange"><div class="click-bar-fill"></div><div class="click-bar-dot"></div><div class="click-bar-tooltip"></div></div><span class="sv" style="font-size:10px;width:28px;text-align:right;" id="homeBgOpacityValue">10%</span><button class="btn btn-ghost" onclick="selectHomeBg()" style="padding:3px 8px;font-size:10px;flex-shrink:0;">选择</button><button class="btn btn-ghost" onclick="clearHomeBg()" style="padding:3px 6px;font-size:10px;color:var(--fg3);flex-shrink:0;">✕</button></div><div style="display:flex;align-items:center;gap:8px;"><span style="font-size:10px;color:var(--fg3);width:52px;flex-shrink:0;">阅读背景</span><span style="font-size:10px;color:var(--fg2);width:18px;flex-shrink:0;" id="readerBgStatus">-</span><input type="range" id="readerBgOpacity" class="is-range" min="1" max="50" value="8" style="display:none;"><div class="click-bar" data-input="readerBgOpacity" data-min="1" data-max="50" data-step="1" data-suffix="%"><div class="click-bar-fill"></div><div class="click-bar-dot"></div><div class="click-bar-tooltip"></div></div><span class="sv" style="font-size:10px;width:28px;text-align:right;" id="readerBgOpacityValue">8%</span><button class="btn btn-ghost" onclick="selectReaderBg()" style="padding:3px 8px;font-size:10px;flex-shrink:0;">选择</button><button class="btn btn-ghost" onclick="clearReaderBg()" style="padding:3px 6px;font-size:10px;color:var(--fg3);flex-shrink:0;">✕</button></div><div style="display:flex;align-items:center;gap:8px;"><span style="font-size:10px;color:var(--fg3);width:52px;flex-shrink:0;">便签背景</span><span style="font-size:10px;color:var(--fg2);width:18px;flex-shrink:0;" id="notesBgStatus">-</span><input type="range" id="notesBgOpacity" class="is-range" min="1" max="50" value="8" style="display:none;"><div class="click-bar" data-input="notesBgOpacity" data-min="1" data-max="50" data-step="1" data-suffix="%"><div class="click-bar-fill"></div><div class="click-bar-dot"></div><div class="click-bar-tooltip"></div></div><span class="sv" style="font-size:10px;width:28px;text-align:right;" id="notesBgOpacityValue">8%</span><button class="btn btn-ghost" onclick="selectNotesBg()" style="padding:3px 8px;font-size:10px;flex-shrink:0;">选择</button><button class="btn btn-ghost" onclick="clearNotesBg()" style="padding:3px 6px;font-size:10px;color:var(--fg3);flex-shrink:0;">✕</button></div></div></div></div>';

const _PARTIAL_LOG = '<div class="log-bar">' +
    '<span class="log-title">§log 应用日志</span>' +
    '<span id="logCount" class="log-count"></span>' +
    '<div class="log-spacer"></div>' +
    '<input id="logSearch" class="log-input" type="text" placeholder="搜索日志…" oninput="filterLogs()">' +
    '<select id="logLevelFilter" class="log-input" onchange="filterLogs()"><option value="ALL">全部级别</option><option value="DEBUG">DEBUG</option><option value="INFO">INFO</option><option value="WARNING">WARNING</option><option value="ERROR">ERROR</option></select>' +
    '<button class="btn btn-ghost log-btn" onclick="loadLogs()" title="重新拉取日志">§refresh<span>刷新</span></button>' +
    '<button class="btn btn-ghost log-btn" onclick="copyLogText()" title="复制选中内容；未选中则复制全部">§copy<span>复制</span></button>' +
    '<button class="btn btn-ghost log-btn" onclick="selectAllLogText()" title="全选（Ctrl+A）">§check<span>全选</span></button>' +
    '<button class="btn btn-ghost log-btn log-btn-danger" onclick="clearLogs()" title="清空日志文件">§trash<span>清空</span></button>' +
    '<label class="log-auto"><input type="checkbox" id="logAutoRefresh" checked onchange="toggleLogAutoRefresh()">自动刷新</label>' +
    '</div>' +
    '<div class="log-hint">§lightbulb<span>日志按级别着色：鼠标直接拖选、Ctrl+A 全选、Ctrl+C 复制，走浏览器原生选择，可自由框选。</span></div>' +
    '<div class="log-view"><div id="logView" class="log-text" tabindex="0"></div></div>';

const _PARTIAL_GUIDE = '<div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:14px;"><div class="is-card"><div class="is-card-title">§book 阅读操作</div><div style="font-size:13px;color:var(--fg);line-height:2.2;"><div>▪ 左侧点击 / ← / PageUp：上一页</div><div>▪ 右侧点击 / → / PageDown / 空格：下一页</div><div>▪ ↑ / ↓ 方向键：逐行滚动</div><div>▪ 章节首尾自动切换上下章</div><div>▪ Ctrl + ↓：加速向下阅读（+0.25）</div><div>▪ Ctrl + ↑：减速 / 反向向上（-0.25）</div><div>▪ Ctrl + 滚轮：同上调节速度</div><div>▪ Ctrl + F：全文搜索当前书籍</div><div>▪ 选中文字：划线 / 批注 / 复制</div><div>▪ 🔊：朗读本章（需配置 MiMo Key）</div><div>▪ Ctrl + Alt + 滚轮：调节阅读字体大小</div><div>▪ Esc：停止自动 / 关闭面板</div></div></div><div class="is-card"><div class="is-card-title">§bookmark 书签与目录</div><div style="font-size:13px;color:var(--fg);line-height:2.2;"><div>▪ 点击底部章节名打开目录，支持搜索和章节预览</div><div>▪ 顶部工具栏 🔖 按钮打开书签面板</div><div>▪ 书签支持添加、编辑描述、点击跳转、单条删除</div><div>▪ 书签支持按添加时间/章节顺序排序</div><div>▪ 书签支持勾选全选后批量删除</div><div>▪ 右键菜单：复制、目录、书签、检索、打开书架、自动阅读</div><div>▪ ✍ 划线批注：汇总、跳转、导出 Markdown</div></div></div><div class="is-card"><div class="is-card-title">§palette 主题与设置</div><div style="font-size:13px;color:var(--fg);line-height:2.2;"><div>▪ 🌙/☀ 图标切换深浅主题</div><div>▪ 20种内置配色 + 自定义保存</div><div>▪ 4种主页布局可切换</div><div>▪ 自定义字体、字号、行距</div><div>▪ 设置页 ＋ 按钮添加自定义字体</div><div>▪ 支持导入/导出/随机配色</div><div>▪ 可设置主页/阅读背景图片</div><div>▪ 设置页可配朗读 Key 与每日目标</div></div></div><div class="is-card"><div class="is-card-title">§folder 支持格式</div><div style="font-size:13px;color:var(--fg);line-height:2.2;"><div>▪ <b>TXT</b> — 纯文本（自动识别编码）</div><div>▪ <b>Markdown</b> — .md 文件（支持图片）</div><div>▪ <b>EPUB</b> — 电子书（支持内链封面）</div><div>▪ <b>MOBI</b> — Kindle 格式（自动解析）</div></div></div><div class="is-card"><div class="is-card-title">§lightbulb 小技巧</div><div style="font-size:13px;color:var(--fg);line-height:2.2;"><div>▪ 拖放文件到窗口快速导入书籍</div><div>▪ 标题栏拖拽移动窗口</div><div>▪ 右下角拖拽调整窗口大小</div><div>▪ 阅读进度自动保存恢复</div><div>▪ 代码块语法高亮与一键复制</div><div>▪ 右键菜单：重命名、查看详情</div><div>▪ 书架「全库」可跨书搜同一句话</div></div></div><div class="is-card"><div class="is-card-title">§user 作者</div><div id="guideAuthorCard" style="font-size:13px;color:var(--fg);line-height:2.2;"></div></div></div>';

const _PARTIAL_NOTES = '<div style="padding:16px 20px;height:100%;display:flex;flex-direction:column;box-sizing:border-box;"><div style="display:flex;align-items:center;gap:8px;margin-bottom:14px;flex-shrink:0;flex-wrap:wrap;"><span style="font-size:16px;font-weight:700;color:var(--fg);letter-spacing:0.5px;">§note 便签</span><span id="noteCount" style="font-size:10px;color:var(--fg3);background:var(--card);padding:2px 8px;border-radius:10px;"></span><div style="flex:1;"></div><input id="noteSearchInput" type="text" placeholder="搜索便签..." onkeydown="searchNotesKeydown(event)" style="width:160px;padding:4px 10px;border-radius:6px;border:1px solid var(--card-border);background:var(--input-bg);color:var(--fg);font-size:11px;outline:none;" onfocus="this.style.borderColor=\'var(--accent)\'" onblur="this.style.borderColor=\'var(--card-border)\'"><button class="btn btn-ghost" onclick="searchNotes()" style="padding:4px 8px;font-size:11px;display:inline-flex;align-items:center;gap:4px;"><span style="font-size:12px;line-height:1;">🔍</span><span>搜索</span></button><select id="noteGroupFilter" onchange="filterNotesByGroup()" style="padding:4px 8px;border-radius:6px;border:1px solid var(--card-border);background:var(--input-bg);color:var(--fg);font-size:11px;outline:none;"><option value="">全部分组</option></select><select id="noteSortBy" onchange="renderNotes()" style="padding:4px 8px;border-radius:6px;border:1px solid var(--card-border);background:var(--input-bg);color:var(--fg);font-size:11px;outline:none;"><option value="updated">按更新时间</option><option value="created">按创建时间</option><option value="title">按标题</option></select><button class="btn btn-ghost" onclick="addSampleNote()" style="padding:4px 10px;font-size:11px;display:inline-flex;align-items:center;gap:4px;"><span style="font-size:12px;line-height:1;">📄</span><span>示例</span></button><button class="btn btn-accent" onclick="createNote()" style="padding:5px 14px;font-size:11px;border-radius:6px;display:inline-flex;align-items:center;gap:4px;"><span style="font-size:12px;line-height:1;">➕</span><span>新建</span></button></div><div style="font-size:10px;color:var(--fg3);margin-bottom:8px;opacity:0.7;flex-shrink:0;">§lightbulb 提示：单击打开便签，按住 Ctrl + 拖动可多选</div><div id="noteList" style="flex:1;overflow-y:auto;"></div></div>';

function _resolveIcons(html) {
    return html.replace(/§(\w+)/g, function(_, key) { return ICONS[key] || ''; });
}

function renderPartials() {
    const map = { pageSettings: _PARTIAL_SETTINGS, pageLog: _PARTIAL_LOG, pageGuide: _PARTIAL_GUIDE, pageNotes: _PARTIAL_NOTES };
    for (const [id, html] of Object.entries(map)) {
        const el = document.getElementById(id);
        if (el) el.innerHTML = _resolveIcons(html);
    }
    // 注入后初始化 click-bar 等交互组件
    if (typeof setupFontSizeSlider === 'function') setupFontSizeSlider();
    if (typeof setupLineSpacingSlider === 'function') setupLineSpacingSlider();
    if (typeof loadFontList === 'function') loadFontList();
    if (typeof initNoteDragSelect === 'function') initNoteDragSelect();
    if (typeof initSearchPage === 'function') initSearchPage();
    if (typeof _injectTtsSettingsCard === 'function') _injectTtsSettingsCard();
    if (typeof _injectStorageCard === 'function') _injectStorageCard();
    if (typeof _injectWindowCard === 'function') _injectWindowCard();
}

// ── 朗读设置（小米 MiMo TTS） ──
// 卡片是动态注入的：5 个布局共用同一份设置页模板，改模板字符串容易冲突，
// 这里单独 append 一张卡，布局升级时不受影响。
function _ttsUrl(path) {
    const normalized = String(path || '').replace(/\\/g, '/');
    return normalized.charAt(0) === '/' ? 'file://' + encodeURI(normalized)
                                        : 'file:///' + encodeURI(normalized);
}

function _injectTtsSettingsCard() {
    const host = document.querySelector('#pageSettings .inline-settings');
    if (!host || document.getElementById('ttsCard')) return;
    const card = document.createElement('div');
    card.className = 'is-card';
    card.id = 'ttsCard';
    card.innerHTML =
        '<div class="is-card-title">🔊 朗读 · 小米 MiMo</div>' +
        '<div style="display:flex;flex-direction:column;gap:8px;">' +
        '<input id="ttsApiKey" type="password" autocomplete="off" ' +
        'style="width:100%;padding:6px 10px;border-radius:6px;border:1px solid var(--card-border);background:var(--input-bg);color:var(--fg);font-size:11px;outline:none;box-sizing:border-box;" ' +
        'placeholder="粘贴 MiMo API Key">' +
        '<div style="display:flex;align-items:center;gap:8px;">' +
        '<span style="font-size:10px;color:var(--fg3);width:32px;flex-shrink:0;">音色</span>' +
        '<select id="ttsVoice" style="flex:1;padding:5px 8px;border-radius:6px;border:1px solid var(--card-border);background:var(--input-bg);color:var(--fg);font-size:11px;outline:none;"></select>' +
        '</div>' +
        '<div style="display:flex;gap:6px;flex-wrap:wrap;">' +
        '<button class="btn btn-ghost" id="ttsSaveBtn">保存</button>' +
        '<button class="btn btn-ghost" id="ttsTestBtn">试听</button>' +
        '<button class="btn btn-ghost" id="ttsClearBtn">清理朗读音频</button>' +
        '</div>' +
        '<div id="ttsStatus" style="font-size:10px;color:var(--fg3);">未配置</div>' +
        '<div id="ttsCacheInfo" style="font-size:10px;color:var(--fg3);">缓存统计中…</div>' +
        '<div style="font-size:10px;color:var(--fg3);line-height:1.7;">Key 只保存在本机配置文件中；' +
        '音频播完即删、不长期占用磁盘。阅读器右上角 🔊 从当前可见段落开始朗读，Esc 停止。</div>' +
        '</div>';
    host.appendChild(card);
    card.querySelector('#ttsSaveBtn').addEventListener('click', saveTtsSettings);
    card.querySelector('#ttsTestBtn').addEventListener('click', testTtsVoice);
    card.querySelector('#ttsClearBtn').addEventListener('click', clearTtsCache);
}

async function _loadTtsCardValues() {
    if (!api()) return;
    const select = document.getElementById('ttsVoice');
    if (!select) return;
    try {
        const cfg = await api().get_tts_config();
        if (!cfg || !cfg.success) return;
        select.innerHTML = (cfg.voices || []).map(function(v) {
            return '<option value="' + escapeAttr(v.id) + '">' + escapeHtml(v.label) + '</option>';
        }).join('');
        select.value = cfg.voice || cfg.default_voice || '';
        const keyInput = document.getElementById('ttsApiKey');
        if (keyInput) keyInput.placeholder = cfg.has_key ? '已保存（留空则不修改）' : '粘贴 MiMo API Key';
        const status = document.getElementById('ttsStatus');
        if (status) {
            status.textContent = cfg.has_key
                ? ('已配置 · ' + cfg.model + ' · ' + (cfg.voice || ''))
                : '未配置 API Key，朗读功能不可用';
            status.style.color = cfg.has_key ? 'var(--success)' : 'var(--fg3)';
        }
        const cacheInfo = document.getElementById('ttsCacheInfo');
        if (cacheInfo && cfg.cache) {
            cacheInfo.textContent = '缓存 ' + cfg.cache.mb + ' MB · ' + cfg.cache.files + ' 段'
                + '（上限 ' + cfg.cache.max_mb + ' MB，' + cfg.cache.max_age_days + ' 天未用自动清理）';
        }
    } catch (e) { /* 设置页打开时再重试 */ }
}

async function saveTtsSettings() {
    if (!api()) return;
    const keyInput = document.getElementById('ttsApiKey');
    const select = document.getElementById('ttsVoice');
    const key = keyInput ? keyInput.value.trim() : '';
    try {
        const r = await api().set_tts_config(key || null, select ? select.value : null, null, null);
        if (r && r.success) {
            if (keyInput) keyInput.value = '';
            showToast('朗读设置已保存');
            _loadTtsCardValues();
        } else {
            showToast((r && r.error) || '保存失败');
        }
    } catch (e) { showToast('保存失败'); }
}

async function testTtsVoice() {
    if (!api()) return;
    const status = document.getElementById('ttsStatus');
    if (status) status.textContent = '正在合成试听音频…';
    try {
        const r = await api().tts_test();
        if (!r || !r.success) {
            if (status) status.textContent = (r && r.error) || '试听失败';
            showToast((r && r.error) || '试听失败');
            return;
        }
        if (status) status.textContent = '正在播放…';
        const seg = (r.segments && r.segments[0]) || {};
        // 与阅读页一致：走回环 http（WebView2 拒绝 file:// 媒体）
        const audio = new Audio(seg.url || _ttsUrl(seg.path));
        const release = function() {
            try { if (seg.path) api().tts_release(seg.path); } catch (e) {}
            _loadTtsCardValues();
        };
        audio.onended = release;
        audio.onerror = function() { release(); showToast('音频播放失败'); };
        await audio.play();
    } catch (e) { showToast('试听失败'); }
}

async function clearTtsCache() {
    if (!api()) return;
    try {
        const r = await api().tts_clear_cache();
        showToast(r && r.success ? ('已清理 ' + r.removed + ' 个语音缓存') : '清理失败');
        _loadTtsCardValues();
    } catch (e) { showToast('清理失败'); }
}

// ── 存储与清理 ──
// 不做独立导航页：五种布局的导航都要跟着改，而清理是低频操作，
// 放设置页一张卡就够——占用条、智能勾选、进度都在这儿。
const _STORAGE_COLORS = {
    tts: '#7aa2f7', logs: '#e0af68', temp: '#9ece6a',
    parse_cache: '#bb9af7', books: '#565f89', index: '#7dcfff'
};
let _storageTimer = null;

function _fmtBytes(n) {
    n = Number(n) || 0;
    if (n >= 1073741824) return (n / 1073741824).toFixed(2) + ' GB';
    if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB';
    if (n >= 1024) return (n / 1024).toFixed(0) + ' KB';
    return n + ' B';
}

function _injectWindowCard() {
    const host = document.querySelector('#pageSettings .inline-settings');
    if (!host || document.getElementById('windowCard')) return;
    const card = document.createElement('div');
    card.className = 'is-card';
    card.id = 'windowCard';
    card.innerHTML =
        '<div class="is-card-title">🪟 窗口行为</div>' +
        '<div style="display:flex;flex-direction:column;gap:10px;">' +
        '<label style="display:flex;align-items:flex-start;gap:8px;cursor:pointer;font-size:11px;color:var(--fg);">' +
        '<input type="checkbox" id="setEdgeHide" style="margin-top:2px;cursor:pointer;flex-shrink:0;">' +
        '<span>贴边自动隐藏<br><span style="color:var(--fg3);font-size:10px;">' +
        '把窗口拖到屏幕左 / 右 / 上边缘，鼠标移开后自动收起；移到边缘条自动展开。</span></span>' +
        '</label>' +
        '<label style="display:flex;align-items:flex-start;gap:8px;cursor:pointer;font-size:11px;color:var(--fg);">' +
        '<input type="checkbox" id="setBossKey" style="margin-top:2px;cursor:pointer;flex-shrink:0;">' +
        '<span>老板键<br><span style="color:var(--fg3);font-size:10px;">' +
        '全局快捷键，一键隐藏 / 恢复书架、阅读窗和便签窗。</span></span>' +
        '</label>' +
        '<div style="display:flex;align-items:center;gap:8px;padding-left:20px;">' +
        '<span style="font-size:10px;color:var(--fg3);">快捷键</span>' +
        '<button type="button" id="bossHotkeyBtn" style="min-width:72px;padding:4px 10px;border-radius:6px;' +
        'border:1px solid var(--border);background:var(--bg2);color:var(--fg);font-family:inherit;font-size:11px;' +
        'cursor:pointer;transition:border-color .15s,color .15s;">F11</button>' +
        '<span id="bossHotkeyHint" style="font-size:10px;color:var(--fg3);">点击后按下新组合键</span>' +
        '</div>' +
        '</div>';
    host.appendChild(card);
    const edge = card.querySelector('#setEdgeHide');
    const boss = card.querySelector('#setBossKey');
    const hotkeyBtn = card.querySelector('#bossHotkeyBtn');
    const hotkeyHint = card.querySelector('#bossHotkeyHint');

    function save() {
        if (!api()) return;
        settings.edge_hide_enabled = !!edge.checked;
        settings.boss_key_enabled = !!boss.checked;
        api().update_settings({
            edge_hide_enabled: settings.edge_hide_enabled,
            boss_key_enabled: settings.boss_key_enabled
        }).catch(function () {});
    }
    edge.addEventListener('change', save);
    boss.addEventListener('change', save);

    // ── 快捷键录制 ──
    let capturing = false;
    let currentHotkey = 'F11';
    let captureTimer = null;
    let outsideHandler = null;

    function defaultHint() { return '点击后按下新组合键'; }

    function resetHintLater(text, ms) {
        setTimeout(function () {
            if (!capturing && hotkeyHint.textContent === text) hotkeyHint.textContent = defaultHint();
        }, ms);
    }

    function hotkeyKeyName(e) {
        const code = e.code || '';
        if (/^Key[A-Z]$/.test(code)) return code.slice(3);
        if (/^Digit[0-9]$/.test(code)) return code.slice(5);
        if (/^Numpad[0-9]$/.test(code)) return 'Num' + code.slice(6);
        if (/^F([1-9]|1[0-9]|2[0-4])$/.test(code)) return code;
        const map = {
            Space: 'Space', Tab: 'Tab', Enter: 'Enter', Backspace: 'Backspace',
            Delete: 'Delete', Insert: 'Insert', Home: 'Home', End: 'End',
            PageUp: 'PageUp', PageDown: 'PageDown',
            ArrowLeft: 'Left', ArrowRight: 'Right', ArrowUp: 'Up', ArrowDown: 'Down',
            Minus: '-', Equal: '=', BracketLeft: '[', BracketRight: ']',
            Backslash: '\\', Semicolon: ';', Quote: "'", Backquote: '`',
            Comma: ',', Period: '.', Slash: '/'
        };
        return map[code] || '';
    }

    function buildCombo(e) {
        const name = hotkeyKeyName(e);
        if (!name) return '';
        const isFn = /^F([1-9]|1[0-9]|2[0-4])$/.test(name);
        if (!isFn && !(e.ctrlKey || e.altKey || e.metaKey)) {
            hotkeyHint.textContent = '字母/数字需要配合 Ctrl / Alt / Win（F1-F24 可单独使用）';
            return '';
        }
        const parts = [];
        if (e.ctrlKey) parts.push('Ctrl');
        if (e.altKey) parts.push('Alt');
        if (e.shiftKey) parts.push('Shift');
        if (e.metaKey) parts.push('Win');
        parts.push(name);
        return parts.join('+');
    }

    function stopCapture() {
        capturing = false;
        document.removeEventListener('keydown', onKeyDown, true);
        if (outsideHandler) {
            document.removeEventListener('mousedown', outsideHandler, true);
            outsideHandler = null;
        }
        clearTimeout(captureTimer);
        hotkeyBtn.classList.remove('capturing');
        hotkeyBtn.style.borderColor = 'var(--border)';
        hotkeyBtn.style.color = 'var(--fg)';
        hotkeyBtn.disabled = false;
        hotkeyBtn.textContent = currentHotkey;
        try { api().end_boss_hotkey_capture().catch(function () {}); } catch (e) {}
    }

    function cancelCapture() {
        stopCapture();
        hotkeyHint.textContent = defaultHint();
    }

    async function applyCombo(combo) {
        hotkeyHint.textContent = '正在注册…';
        hotkeyBtn.disabled = true;
        let res = null;
        try {
            res = await api().set_boss_hotkey(combo);
        } catch (e) {
            res = { ok: false, error: String(e) };
        }
        if (res && res.ok) {
            currentHotkey = res.hotkey || combo;
            settings.boss_hotkey = currentHotkey;
        }
        stopCapture();
        if (res && res.ok) {
            hotkeyHint.textContent = '已更新为 ' + currentHotkey;
        } else {
            hotkeyHint.textContent = (res && res.error) || '设置失败，请换一个组合';
        }
        resetHintLater(hotkeyHint.textContent, 2600);
    }

    function onKeyDown(e) {
        if (!capturing) return;
        e.preventDefault();
        e.stopPropagation();
        if (e.key === 'Escape') { cancelCapture(); return; }
        if (e.repeat) return;
        const combo = buildCombo(e);
        if (!combo) return;
        applyCombo(combo);
    }

    hotkeyBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        if (capturing) { cancelCapture(); return; }
        currentHotkey = (typeof settings !== 'undefined' && settings.boss_hotkey) || hotkeyBtn.textContent || 'F11';
        capturing = true;
        hotkeyBtn.textContent = '请按快捷键…';
        hotkeyBtn.style.borderColor = 'var(--accent)';
        hotkeyBtn.style.color = 'var(--accent)';
        hotkeyHint.textContent = 'Esc 取消；字母/数字需组合 Ctrl / Alt / Win';
        try { api().begin_boss_hotkey_capture().catch(function () {}); } catch (e2) {}
        document.addEventListener('keydown', onKeyDown, true);
        captureTimer = setTimeout(function () {
            if (capturing) cancelCapture();
        }, 15000);
        outsideHandler = function (ev) {
            if (ev.target !== hotkeyBtn) cancelCapture();
        };
        setTimeout(function () {
            if (capturing) document.addEventListener('mousedown', outsideHandler, true);
        }, 0);
    });

    // 供 _loadWindowCard 同步展示
    card._setHotkeyValue = function (value) {
        currentHotkey = value || 'F11';
        if (!capturing) hotkeyBtn.textContent = currentHotkey;
    };
}

async function _loadWindowCard() {
    if (!api()) return;
    const edge = document.getElementById('setEdgeHide');
    const boss = document.getElementById('setBossKey');
    if (!edge && !boss) return;
    try {
        const s = await api().get_settings();
        if (edge) edge.checked = s.edge_hide_enabled !== false;
        if (boss) boss.checked = s.boss_key_enabled !== false;
        settings.boss_hotkey = s.boss_hotkey || 'F11';
        const card = document.getElementById('windowCard');
        if (card && card._setHotkeyValue) card._setHotkeyValue(settings.boss_hotkey);
    } catch (e) { /* 下次打开设置再试 */ }
}

function _injectStorageCard() {
    const host = document.querySelector('#pageSettings .inline-settings');
    if (!host || document.getElementById('storageCard')) return;
    const card = document.createElement('div');
    card.className = 'is-card';
    card.id = 'storageCard';
    card.innerHTML =
        '<div class="is-card-title">🧹 存储与清理</div>' +
        '<div id="storageSummary" style="font-size:11px;color:var(--fg);">统计中…</div>' +
        '<div id="storageBar" style="display:flex;height:8px;border-radius:4px;overflow:hidden;' +
        'background:var(--input-bg);margin:7px 0 6px;"></div>' +
        '<div id="storageList" style="display:flex;flex-direction:column;gap:6px;"></div>' +
        '<div style="display:flex;gap:6px;margin-top:10px;flex-wrap:wrap;">' +
        '<button class="btn btn-ghost" id="storageScanBtn">重新扫描</button>' +
        '<button class="btn btn-ghost" id="storageSelAllBtn">全选可清</button>' +
        '<button class="btn btn-ghost" id="storageCleanBtn">智能清理</button>' +
        '</div>' +
        '<div id="storageProgressWrap" style="display:none;margin-top:9px;">' +
        '<div style="height:6px;background:var(--input-bg);border-radius:3px;overflow:hidden;">' +
        '<div id="storageProgressBar" style="height:100%;width:0;background:var(--success);transition:width .2s;"></div>' +
        '</div>' +
        '<div id="storageProgressText" style="font-size:10px;color:var(--fg3);margin-top:4px;"></div>' +
        '</div>';
    host.appendChild(card);
    card.querySelector('#storageScanBtn').addEventListener('click', _loadStorageCard);
    card.querySelector('#storageSelAllBtn').addEventListener('click', function() {
        const boxes = card.querySelectorAll('input[data-key]');
        const allOn = Array.prototype.every.call(boxes, function(b) { return b.checked; });
        boxes.forEach(function(b) { b.checked = !allOn; });
    });
    card.querySelector('#storageCleanBtn').addEventListener('click', runStorageClean);
}

function _renderStorage(data) {
    const items = data.items || [];
    const total = Number(data.total_bytes) || 0;

    const summary = document.getElementById('storageSummary');
    if (summary) {
        const disk = data.disk || {};
        summary.textContent = '应用数据 ' + _fmtBytes(total)
            + (disk.free ? (' · 磁盘可用 ' + _fmtBytes(disk.free)) : '');
    }

    const bar = document.getElementById('storageBar');
    if (bar) {
        const base = total || 1;
        bar.innerHTML = items.filter(function(it) { return it.bytes > 0; }).map(function(it) {
            const pct = Math.max(1, Math.round(it.bytes * 100 / base));
            return '<div title="' + escapeAttr(it.label + ' ' + _fmtBytes(it.bytes)) + '" style="width:' + pct +
                '%;background:' + (_STORAGE_COLORS[it.key] || '#565f89') + ';"></div>';
        }).join('') || '<div style="width:100%;background:var(--input-bg);"></div>';
    }

    const list = document.getElementById('storageList');
    if (!list) return;
    list.innerHTML = items.map(function(it) {
        const color = _STORAGE_COLORS[it.key] || '#565f89';
        const box = it.cleanable
            ? '<input type="checkbox" data-key="' + escapeAttr(it.key) + '"' +
              (it.preselected ? ' checked' : '') + ' style="margin:0 0 0 1px;cursor:pointer;">'
            : '<span style="display:inline-block;width:12px;text-align:center;color:var(--fg3);">—</span>';
        const tag = it.cleanable
            ? (it.recommended ? '<span style="color:var(--success);">建议清理</span>' : '')
            : '<span style="color:var(--fg3);">不清理</span>';
        return '<label style="display:flex;align-items:center;gap:7px;font-size:11px;cursor:pointer;">' +
            box +
            '<span style="width:7px;height:7px;border-radius:50%;background:' + color + ';flex-shrink:0;"></span>' +
            '<span style="color:var(--fg);min-width:74px;">' + escapeHtml(it.label) + '</span>' +
            '<span style="color:var(--fg3);min-width:62px;text-align:right;">' + _fmtBytes(it.bytes) + '</span>' +
            '<span style="color:var(--fg3);min-width:40px;text-align:right;">' + it.files + ' 个</span>' +
            '<span style="font-size:10px;">' + tag + '</span>' +
            '<span style="font-size:10px;color:var(--fg3);flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' +
            escapeHtml(it.desc || '') + '</span>' +
            '</label>';
    }).join('');
}

async function _loadStorageCard() {
    if (!api() || !document.getElementById('storageCard')) return;
    if (_storageTimer) { clearInterval(_storageTimer); _storageTimer = null; }
    try {
        const data = await api().get_storage_overview();
        if (!data || !data.success) return;
        _renderStorage(data);
        if (data.cleaning) _pollStorageProgress();
    } catch (e) { /* 下次打开设置再试 */ }
}

function _pollStorageProgress() {
    if (_storageTimer) return;
    const wrap = document.getElementById('storageProgressWrap');
    const bar = document.getElementById('storageProgressBar');
    const text = document.getElementById('storageProgressText');
    const btn = document.getElementById('storageCleanBtn');
    if (wrap) wrap.style.display = '';
    if (btn) { btn.disabled = true; btn.style.opacity = '0.6'; }

    _storageTimer = setInterval(async function() {
        let p = null;
        try { p = await api().get_clean_progress(); } catch (e) { return; }
        if (!p) return;
        if (bar) bar.style.width = (p.percent || 0) + '%';
        if (text) {
            if (p.running) {
                text.textContent = '正在清理 ' + (p.current || '') + ' · 已释放 ' + _fmtBytes(p.freed)
                    + ' / ' + _fmtBytes(p.total_bytes) + '（' + (p.percent || 0) + '%）';
            } else {
                text.textContent = '清理完成 · 释放 ' + _fmtBytes(p.freed)
                    + ' · 当前占用 ' + _fmtBytes(p.after)
                    + (p.failed ? (' · ' + p.failed + ' 个文件被占用未删') : '');
            }
        }
        if (p.running) return;
        clearInterval(_storageTimer);
        _storageTimer = null;
        if (btn) { btn.disabled = false; btn.style.opacity = ''; }
        showToast('已释放 ' + _fmtBytes(p.freed));
        _loadStorageCard();
    }, 250);
}

async function runStorageClean() {
    if (!api() || !document.getElementById('storageCard')) return;
    const keys = Array.prototype.map.call(
        document.querySelectorAll('#storageList input[data-key]:checked'),
        function(b) { return b.dataset.key; });
    if (!keys.length) { showToast('没有勾选要清理的项目'); return; }
    try {
        const r = await api().start_smart_clean(keys);
        if (!r || !r.success) { showToast((r && r.error) || '清理失败'); return; }
        if (r.nothing) { showToast('没有需要清理的内容'); _loadStorageCard(); return; }
        _pollStorageProgress();
    } catch (e) { showToast('清理失败'); }
}

// ── 新版本弹窗 ──
// 发现新版时主动弹一次；同一版本在当前会话内只弹一次（内存变量），
// 用户选「暂时忽略」后清掉这个记号，后端静默若干天并到期主动推送时会再次弹窗。
let _upPromptedVersion = '';

function _upEnsurePrompt() {
    let box = document.getElementById('upModal');
    if (box) return box;
    box = document.createElement('div');
    box.className = 'up-modal';
    box.id = 'upModal';
    box.innerHTML =
        '<div class="up-modal-card">' +
        '<div class="up-modal-head"><span class="up-modal-title">发现新版本</span>' +
        '<span class="up-modal-close" id="upModalClose">✕</span></div>' +
        '<div class="up-modal-version" id="upModalVersion"></div>' +
        '<div class="up-modal-notes" id="upModalNotes"></div>' +
        '<div class="up-modal-actions">' +
        '<button class="up-modal-btn ghost" id="upModalSnooze">暂时忽略</button>' +
        '<span class="up-modal-spacer"></span>' +
        '<button class="up-modal-btn primary" id="upModalNow">进行更新</button>' +
        '</div></div>';
    document.body.appendChild(box);
    box.addEventListener('click', function(e) { if (e.target === box) _upClosePrompt(); });
    document.getElementById('upModalClose').addEventListener('click', _upClosePrompt);
    document.getElementById('upModalSnooze').addEventListener('click', function() {
        const version = document.getElementById('upModalVersion').dataset.version || '';
        // 清掉会话内的已弹记号，等后端忽略到期重新推送时才能再次弹窗
        _upPromptedVersion = '';
        _upClosePrompt();
        api().snooze_update(version, 3).then(function() {
            showToast('已忽略，3 天后再提醒');
        }).catch(function() { showToast('操作失败'); });
    });
    document.getElementById('upModalNow').addEventListener('click', function() {
        _upClosePrompt();
        openUpdatePanel(false);
        updateAction('download');
    });
    return box;
}

function _upClosePrompt() {
    const box = document.getElementById('upModal');
    if (box) box.classList.remove('active');
}

function _upMaybePrompt(st) {
    if (!st || st.phase !== 'available' || !st.remote_version || st.skipped) return;
    if (_upPanelOpen) return;
    if (_upPromptedVersion === st.remote_version) return;
    _upPromptedVersion = st.remote_version;
    const box = _upEnsurePrompt();
    const versionEl = document.getElementById('upModalVersion');
    versionEl.textContent = (st.local_version || '') + '  →  ' + st.remote_version;
    versionEl.dataset.version = st.remote_version;
    const notes = document.getElementById('upModalNotes');
    notes.textContent = (st.notes || '').trim() || '包含若干体验改进与问题修复。';
    box.classList.add('active');
}
