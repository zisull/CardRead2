// ============================================================
// common/themes.js —— 主页布局选择、主题网格、配色编辑与自定义主题
// 由原 static/common.js 按职责拆分；仍是经典脚本，顶层函数保持全局可见，
// 供内联 onclick 与其它页面脚本直接调用，请勿改为 ES Module 或 IIFE。
// ============================================================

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
