// ============================================================
// common/logs.js —— 日志页：拉取、渲染、复制、筛选与自动刷新
// 由原 static/common.js 按职责拆分；仍是经典脚本，顶层函数保持全局可见，
// 供内联 onclick 与其它页面脚本直接调用，请勿改为 ES Module 或 IIFE。
// ============================================================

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
