// 快捷键设置、阅读设置应用、字体加载与主窗口刷新（由 reader.js 拆分）

        async function loadShortcutSettings() {
            try {
                const sc = await api().get_shortcut_settings();
                if (sc) {
                    shortcutSettings.scroll_up = sc.scroll_up || 'ArrowUp';
                    shortcutSettings.scroll_down = sc.scroll_down || 'ArrowDown';
                    shortcutSettings.scroll_lines = sc.scroll_lines != null ? sc.scroll_lines : 5;
                    shortcutSettings.prev_chapter = sc.prev_chapter || '';
                    shortcutSettings.next_chapter = sc.next_chapter || '';
                }
            } catch (e) {}
        }

        function matchShortcut(e, pattern) {
            if (!pattern) return false;
            const parts = pattern.split('+').map(s => s.trim().toLowerCase());
            const key = e.key.length === 1 ? e.key.toUpperCase().toLowerCase() : e.key.toLowerCase();
            const hasCtrl = parts.includes('ctrl');
            const hasAlt = parts.includes('alt');
            const hasShift = parts.includes('shift');
            const hasMeta = parts.includes('meta');
            const mainKey = parts.find(p => !['ctrl','alt','shift','meta'].includes(p));
            if (hasCtrl !== e.ctrlKey) return false;
            if (hasAlt !== e.altKey) return false;
            if (hasShift !== e.shiftKey) return false;
            if (hasMeta !== e.metaKey) return false;
            if (mainKey && mainKey !== key) return false;
            return true;
        }

        let _lastAppliedSettings = {};
        function applyReaderSettings() {
            const el = $el.content;
            const r = document.documentElement.style;
            const s = readerSettings;
            let needInvalidate = false;
            if (s.font_family && s.font_family !== _lastAppliedSettings.font_family) { el.style.fontFamily = s.font_family; _lastAppliedSettings.font_family = s.font_family; }
            if (s.font_size && s.font_size !== _lastAppliedSettings.font_size) { el.style.fontSize = s.font_size + 'px'; _lastAppliedSettings.font_size = s.font_size; needInvalidate = true; }
            if (s.line_spacing && s.line_spacing !== _lastAppliedSettings.line_spacing) { el.style.lineHeight = s.line_spacing; _lastAppliedSettings.line_spacing = s.line_spacing; needInvalidate = true; }
            if (s.font_color && s.font_color !== _lastAppliedSettings.font_color) {
                el.style.color = s.font_color;
                r.setProperty('--font-color', s.font_color);
                _lastAppliedSettings.font_color = s.font_color;
            }
            const ps = s.paragraph_spacing;
            if (ps != null && ps !== _lastAppliedSettings.paragraph_spacing) { r.setProperty('--p-margin', ps + 'px'); _lastAppliedSettings.paragraph_spacing = ps; }
            const ti = s.text_indent;
            if (ti != null && ti !== _lastAppliedSettings.text_indent) { r.setProperty('--p-indent', ti > 0 ? ti + 'em' : '0'); _lastAppliedSettings.text_indent = ti; }
            if (needInvalidate) invalidateCache();
        }

        function applyTypographyPreview(s) {
            const el = $el.content;
            const r = document.documentElement.style;
            if (s.font_size || s.line_spacing) invalidateCache();
            if (s.font_family) { el.style.fontFamily = s.font_family; readerSettings.font_family = s.font_family; }
            if (s.font_size) { el.style.fontSize = s.font_size + 'px'; readerSettings.font_size = s.font_size; }
            if (s.line_spacing) { el.style.lineHeight = s.line_spacing; readerSettings.line_spacing = s.line_spacing; }
            if (s.font_color) {
                el.style.color = s.font_color;
                r.setProperty('--font-color', s.font_color);
                readerSettings.font_color = s.font_color;
            }
            if (s.paragraph_spacing != null) { r.setProperty('--p-margin', s.paragraph_spacing + 'px'); readerSettings.paragraph_spacing = s.paragraph_spacing; }
            if (s.text_indent != null) { r.setProperty('--p-indent', s.text_indent > 0 ? s.text_indent + 'em' : '0'); readerSettings.text_indent = s.text_indent; }
            if (s.reader_bg_image !== undefined) {
                readerSettings.reader_bg_image = s.reader_bg_image;
            }
            if (s.background_opacity != null || s.reader_bg_opacity != null) {
                readerSettings.reader_bg_opacity = s.reader_bg_opacity ?? s.background_opacity;
            }
            if (s.reader_bg_image !== undefined || s.background_opacity != null || s.reader_bg_opacity != null) {
                applyBackgroundImage(readerSettings);
            }
        }

        function refreshFromMain() {
            api().get_current_theme().then(function(theme) {
                _applyThemeVars(theme);
                updateThemeToggleIcon();
                if (bookName && chapterCount > 0) {
                    return api().get_book_display_data(bookName);
                }
                return null;
            }).then(function(data) {
                if (data && data.settings) {
                    readerSettings = data.settings;
                    applyReaderSettings();
                    applyBackgroundImage(readerSettings);
                }
            }).catch(function() {});
        }

        function loadCustomFonts() {
            api().get_custom_fonts().then(function(fonts) {
                if (!fonts || fonts.length === 0) return;
                let styleEl = document.getElementById('customFontStyles');
                if (!styleEl) {
                    styleEl = document.createElement('style');
                    styleEl.id = 'customFontStyles';
                    document.head.appendChild(styleEl);
                }
                let css = '';
                for (const f of fonts) {
                    css += '@font-face{font-family:"' + f.name + '";src:url("file:///' + f.path.replace(/\\/g, '/') + '");}\n';
                }
                styleEl.textContent = css;
            }).catch(function() {});
        }

