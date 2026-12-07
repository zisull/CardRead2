// ============================================================
// common/settings.js —— 设置页：排版、字体、背景图与滑块
// 由原 static/common.js 按职责拆分；仍是经典脚本，顶层函数保持全局可见，
// 供内联 onclick 与其它页面脚本直接调用，请勿改为 ES Module 或 IIFE。
// ============================================================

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
