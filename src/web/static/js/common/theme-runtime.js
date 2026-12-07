// ============================================================
// common/theme-runtime.js —— 主题运行时：CSS 变量生成与主题加载
// 由原 static/common.js 按职责拆分；仍是经典脚本，顶层函数保持全局可见，
// 供内联 onclick 与其它页面脚本直接调用，请勿改为 ES Module 或 IIFE。
// ============================================================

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
