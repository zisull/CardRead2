// ============================================================
// common/settings-cards.js —— 设置页动态卡片：朗读、窗口行为、存储与清理
// 由原 static/common.js 按职责拆分；仍是经典脚本，顶层函数保持全局可见，
// 供内联 onclick 与其它页面脚本直接调用，请勿改为 ES Module 或 IIFE。
// ============================================================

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
        '<label style="display:flex;align-items:flex-start;gap:8px;cursor:pointer;font-size:11px;color:var(--fg);">' +
        '<input type="checkbox" id="setTrayEnabled" style="margin-top:2px;cursor:pointer;flex-shrink:0;">' +
        '<span>显示托盘图标<br><span style="color:var(--fg3);font-size:10px;">' +
        '托盘常驻，单击图标或右键菜单可快速显示 / 隐藏窗口。</span></span>' +
        '</label>' +
        '<label style="display:flex;align-items:flex-start;gap:8px;cursor:pointer;font-size:11px;color:var(--fg);padding-left:20px;">' +
        '<input type="checkbox" id="setCloseToTray" style="margin-top:2px;cursor:pointer;flex-shrink:0;">' +
        '<span>关闭时最小化到托盘<br><span style="color:var(--fg3);font-size:10px;">' +
        '点主窗口的 × 会隐藏全部窗口并常驻托盘；彻底退出请用托盘菜单的「退出」。</span></span>' +
        '</label>' +
        '</div>';
    host.appendChild(card);
    const edge = card.querySelector('#setEdgeHide');
    const boss = card.querySelector('#setBossKey');
    const tray = card.querySelector('#setTrayEnabled');
    const closeToTray = card.querySelector('#setCloseToTray');
    const hotkeyBtn = card.querySelector('#bossHotkeyBtn');
    const hotkeyHint = card.querySelector('#bossHotkeyHint');

    function save() {
        if (!api()) return;
        settings.edge_hide_enabled = !!edge.checked;
        settings.boss_key_enabled = !!boss.checked;
        settings.tray_enabled = !!tray.checked;
        settings.close_to_tray = !!closeToTray.checked;
        if (!tray.checked) closeToTray.disabled = true;
        else closeToTray.disabled = false;
        api().update_settings({
            edge_hide_enabled: settings.edge_hide_enabled,
            boss_key_enabled: settings.boss_key_enabled,
            tray_enabled: settings.tray_enabled,
            close_to_tray: settings.close_to_tray
        }).catch(function () {});
    }
    edge.addEventListener('change', save);
    boss.addEventListener('change', save);
    tray.addEventListener('change', save);
    closeToTray.addEventListener('change', save);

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
    const tray = document.getElementById('setTrayEnabled');
    const closeToTray = document.getElementById('setCloseToTray');
    if (!edge && !boss) return;
    try {
        const s = await api().get_settings();
        if (edge) edge.checked = s.edge_hide_enabled !== false;
        if (boss) boss.checked = s.boss_key_enabled !== false;
        if (tray) tray.checked = s.tray_enabled !== false;
        if (closeToTray) {
            closeToTray.checked = s.close_to_tray !== false;
            closeToTray.disabled = s.tray_enabled === false;
        }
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

// ── 桌面右键打开（.md 文件关联） ──
// 只写 HKCU，不要求管理员权限；注册与"修复"是同一个幂等操作。
function _injectQuickOpenCard() {
    const host = document.querySelector('#pageSettings .inline-settings');
    if (!host || document.getElementById('quickOpenCard')) return;
    const card = document.createElement('div');
    card.className = 'is-card';
    card.id = 'quickOpenCard';
    card.innerHTML =
        '<div class="is-card-title">🧷 桌面右键打开</div>' +
        '<div id="quickOpenStatus" style="font-size:11px;color:var(--fg3);">检测中…</div>' +
        '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;">' +
        '<button class="btn btn-ghost" id="quickOpenRegisterBtn">注册 / 修复</button>' +
        '<button class="btn btn-ghost" id="quickOpenRemoveBtn">移除</button>' +
        '</div>' +
        '<div style="font-size:10px;color:var(--fg3);line-height:1.7;margin-top:6px;">' +
        '只写入当前用户注册表，无需管理员权限；在 .md 右键菜单新增「用紫苏阅读器打开」，' +
        '不修改 .md 的默认打开方式。</div>' +
        '<div class="is-divider" style="margin:12px 0;"></div>' +
        '<div style="font-size:11px;color:var(--fg);margin-bottom:6px;">🗂️ 便签卡片 (.cardnotes)</div>' +
        '<div id="cardnotesAssocStatus" style="font-size:11px;color:var(--fg3);">检测中…</div>' +
        '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;">' +
        '<button class="btn btn-ghost" id="cardnotesRegisterBtn">注册 / 修复</button>' +
        '<button class="btn btn-ghost" id="cardnotesRemoveBtn">移除</button>' +
        '</div>' +
        '<div style="font-size:10px;color:var(--fg3);line-height:1.7;margin-top:6px;">' +
        '双击 .cardnotes 直接用悬浮卡片打开；只写当前用户注册表，不改其它文件的关联。</div>';
    host.appendChild(card);
    card.querySelector('#quickOpenRegisterBtn').addEventListener('click', registerQuickOpenAssociation);
    card.querySelector('#quickOpenRemoveBtn').addEventListener('click', removeQuickOpenAssociation);
    card.querySelector('#cardnotesRegisterBtn').addEventListener('click', registerCardNotesAssociation);
    card.querySelector('#cardnotesRemoveBtn').addEventListener('click', removeCardNotesAssociation);
}

async function _loadQuickOpenCard() {
    if (!api() || !document.getElementById('quickOpenCard')) return;
    const status = document.getElementById('quickOpenStatus');
    try {
        const r = await api().get_md_association_status();
        if (!status) return;
        if (!r || !r.success) {
            status.textContent = (r && r.error) || '无法读取注册表状态';
            status.style.color = 'var(--fg3)';
            return;
        }
        status.textContent = r.registered
            ? '已注册：在 .md 文件上右键可选择「用紫苏阅读器打开」'
            : '未注册：点「注册 / 修复」后生效';
        status.style.color = r.registered ? 'var(--success)' : 'var(--fg3)';
    } catch (e) {
        if (status) status.textContent = '无法读取注册表状态';
    }

    const cardStatus = document.getElementById('cardnotesAssocStatus');
    if (!cardStatus) return;
    try {
        const c = await api().get_cardnotes_association_status();
        if (!c || !c.success) {
            cardStatus.textContent = (c && c.error) || '无法读取注册表状态';
            cardStatus.style.color = 'var(--fg3)';
            return;
        }
        cardStatus.textContent = c.registered
            ? '已注册：双击 .cardnotes 会以悬浮卡片打开'
            : '未注册：点「注册 / 修复」后生效';
        cardStatus.style.color = c.registered ? 'var(--success)' : 'var(--fg3)';
    } catch (e) {
        cardStatus.textContent = '无法读取注册表状态';
    }
}

async function registerQuickOpenAssociation() {
    if (!api()) return;
    try {
        const r = await api().register_md_association();
        if (r && r.success) showToast('已注册 .md 右键打开');
        else showToast((r && r.error) || '注册失败');
        _loadQuickOpenCard();
    } catch (e) { showToast('注册失败'); }
}

async function removeQuickOpenAssociation() {
    if (!api()) return;
    try {
        const r = await api().remove_md_association();
        if (r && r.success) showToast('已移除 .md 右键打开');
        else showToast((r && r.error) || '移除失败');
        _loadQuickOpenCard();
    } catch (e) { showToast('移除失败'); }
}

async function registerCardNotesAssociation() {
    if (!api()) return;
    try {
        const r = await api().register_cardnotes_association();
        if (r && r.success) showToast('已注册 .cardnotes 默认关联');
        else showToast((r && r.error) || '注册失败');
        _loadQuickOpenCard();
    } catch (e) { showToast('注册失败'); }
}

async function removeCardNotesAssociation() {
    if (!api()) return;
    try {
        const r = await api().remove_cardnotes_association();
        if (r && r.success) showToast('已移除 .cardnotes 默认关联');
        else showToast((r && r.error) || '移除失败');
        _loadQuickOpenCard();
    } catch (e) { showToast('移除失败'); }
}
