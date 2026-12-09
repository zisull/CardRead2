// 自动阅读、窗口控制、拖动缩放、右键菜单（由 reader.js 拆分）

        function adjustAutoReadSpeed(delta) {
            let newSpeed;
            if (autoReadSpeed === 0 && delta > 0) {
                newSpeed = 1;
            } else if (autoReadSpeed === 0 && delta < 0) {
                newSpeed = -1;
            } else {
                newSpeed = Math.round((autoReadSpeed + delta) * 100) / 100;
                newSpeed = Math.max(MIN_AUTO_READ_SPEED, Math.min(MAX_AUTO_READ_SPEED, newSpeed));
            }
            if (newSpeed === autoReadSpeed) return;
            autoReadSpeed = newSpeed;
            if (autoReadSpeed === 0) {
                stopAutoReading();
                return;
            }
            const b = $el.autoReadBadge;
            b.classList.add('active');
            const dir = autoReadSpeed > 0 ? '↓' : '↑';
            b.textContent = '🤖 速度:' + autoReadSpeed + ' ' + dir + ' | Esc停止';
            if (autoReadBadgeTimer) clearTimeout(autoReadBadgeTimer);
            autoReadBadgeTimer = setTimeout(() => { b.classList.remove('active'); }, 5000);
            if (!autoReadTimer) {
                let lastTime = 0;
                function tick(now) {
                    if (autoReadSpeed === 0) { autoReadTimer = null; return; }
                    if (now - lastTime >= 25) {
                        lastTime = now;
                        const c = $el.readerContent;
                        const step = autoReadSpeed * 2;
                        if (step < 0) {
                            if (c.scrollTop <= -step) { stopAutoReading(); prevChapter(); return; }
                            c.scrollTop += step;
                        } else {
                            if (c.scrollTop >= c.scrollHeight - c.clientHeight - step) { stopAutoReading(); nextChapter(); return; }
                            c.scrollTop += step;
                        }
                        detectCurrentChapter();
                        updateProgress();
                        checkLoadMore();
                    }
                    autoReadTimer = requestAnimationFrame(tick);
                }
                autoReadTimer = requestAnimationFrame(tick);
            }
        }
        function stopAutoReading() {
            autoReadSpeed = 0;
            if (autoReadBadgeTimer) { clearTimeout(autoReadBadgeTimer); autoReadBadgeTimer = null; }
            $el.autoReadBadge.classList.remove('active');
            if (autoReadTimer) { cancelAnimationFrame(autoReadTimer); autoReadTimer = null; }
        }

        async function minimizeWindow() { try { await api().minimize_window(); } catch (e) {} }
        async function toggleMaximize() {
            try {
                const m = await api().toggle_reader_maximize(bookName);
                const btn = document.getElementById('maxBtn');
                if (btn) btn.textContent = m ? '❐' : '□';
            } catch (e) {}
        }
        async function closeReader() {
            if (bookName) { try { await api().close_reader_window(bookName); } catch (e) {} }
        }

        async function toggleAlwaysOnTop() {
            if (!bookName) return;
            try {
                const newState = await api().toggle_reader_always_on_top(bookName);
                const btn = document.getElementById('topBtn');
                if (btn) {
                    if (newState) {
                        btn.classList.add('active');
                        btn.title = '取消置顶';
                        showToast('窗口已置顶');
                    } else {
                        btn.classList.remove('active');
                        btn.title = '置顶窗口';
                        showToast('已取消置顶');
                    }
                }
            } catch (e) {
                showToast('切换置顶失败');
            }
        }

        async function loadAlwaysOnTopState() {
            if (!bookName) return;
            try {
                const isOnTop = await api().get_reader_always_on_top(bookName);
                const btn = document.getElementById('topBtn');
                if (btn && isOnTop) {
                    btn.classList.add('active');
                    btn.title = '取消置顶';
                }
            } catch (e) {}
        }


        window.addEventListener('beforeunload', () => {
            if (bookName) {
                api().save_reader_window_geometry(bookName).catch(() => {});
            }
        });

        function setupDrag() {
            const titleBar = document.getElementById('titleBar');
            let nativeDrag = true;
            let dragging = false, jsDrag = false;
            let lastX = 0, lastY = 0;
            let _dragThrottle = null, dx = 0, dy = 0;

            function setDragging(on) {
                document.body.classList.toggle('window-dragging', on);
            }

            function beginJsDrag(x, y) {
                jsDrag = true; isDragging = true;
                lastX = x; lastY = y; dx = 0; dy = 0;
            }

            function onMove(e) {
                if (!jsDrag) return;
                dx += e.screenX - lastX; dy += e.screenY - lastY;
                lastX = e.screenX; lastY = e.screenY;
                if (!_dragThrottle) {
                    _dragThrottle = requestAnimationFrame(() => {
                        if (bookName && (dx || dy)) api().move_reader_window(bookName, dx, dy);
                        dx = 0; dy = 0;
                        _dragThrottle = null;
                    });
                }
            }

            function endGesture() {
                const wasJs = jsDrag;
                dragging = false; jsDrag = false; isDragging = false;
                setDragging(false);
                document.removeEventListener('mousemove', onMove);
                document.removeEventListener('mouseup', endGesture);
                if (_dragThrottle) { cancelAnimationFrame(_dragThrottle); _dragThrottle = null; }
                if (wasJs && bookName) {
                    api().finish_reader_window_drag(bookName).catch(function () {});
                    api().save_reader_window_geometry(bookName).catch(function () {});
                }
                dx = 0; dy = 0;
            }

            try {
                api().reader_native_window_support(bookName).then(function (s) {
                    nativeDrag = !!(s && s.drag);
                }).catch(function () { nativeDrag = false; });
            } catch (e) { nativeDrag = false; }

            titleBar.addEventListener('dragstart', function (e) { e.preventDefault(); });

            titleBar.addEventListener('mousedown', function (e) {
                if (e.button !== 0) return;
                if (e.target.closest('.win-btn, button, input, textarea, select, a')) return;
                e.preventDefault();
                dragging = true;
                isDragging = true;
                setDragging(true);
                document.addEventListener('mousemove', onMove);
                document.addEventListener('mouseup', endGesture);
                if (!nativeDrag) { beginJsDrag(e.screenX, e.screenY); return; }

                const sx = e.screenX, sy = e.screenY;
                try {
                    Promise.resolve(api().start_reader_window_drag(bookName)).then(function (ok) {
                        if (ok) {
                            dragging = false; isDragging = false;
                            setDragging(false);
                        } else if (dragging) {
                            nativeDrag = false;
                            beginJsDrag(sx, sy);
                        }
                    }).catch(function () {
                        if (dragging) {
                            nativeDrag = false;
                            beginJsDrag(sx, sy);
                        }
                    });
                } catch (err) {
                    nativeDrag = false;
                    beginJsDrag(sx, sy);
                }
            });

            titleBar.addEventListener('dblclick', function (e) {
                if (e.target.closest('.win-btn, button, input, textarea, select, a')) return;
                e.preventDefault();
                if (typeof toggleMaximize === 'function') toggleMaximize();
            });

            window.addEventListener('blur', function () {
                if (dragging) endGesture();
            });
        }

        function setupResize() {
            const handle = document.getElementById('resizeHandle');
            let resizing = false, startX = 0, startY = 0, startW = 0, startH = 0;
            let _resizeThrottle = null;
            let nativeResize = false;
            let nativeResizeDone = true;

            try {
                api().reader_native_window_support(bookName).then(function (s) {
                    nativeResize = !!(s && s.resize);
                }).catch(function () { nativeResize = false; });
            } catch (e) { nativeResize = false; }

            function beginJsResize(size, sx, sy) {
                resizing = true; isResizing = true;
                startX = sx; startY = sy;
                startW = (size && size.width) || 500;
                startH = (size && size.height) || 800;
            }

            handle.addEventListener('mousedown', async function (e) {
                e.preventDefault(); e.stopPropagation();
                isResizing = true;
                const sx = e.screenX, sy = e.screenY;
                if (!nativeResize) {
                    const size = await api().get_reader_window_size(bookName);
                    beginJsResize(size, sx, sy);
                    return;
                }
                let origin = null;
                nativeResizeDone = false;
                try {
                    origin = await api().get_reader_window_size(bookName);
                    api().start_reader_window_resize(bookName).then(function (ok) {
                        nativeResizeDone = true;
                        isResizing = false;
                        if (ok) { try { api().save_reader_window_geometry(bookName).catch(function () {}); } catch (e2) {} }
                    }).catch(function () { nativeResizeDone = true; isResizing = false; });
                } catch (err) {
                    nativeResize = false;
                    nativeResizeDone = true;
                    const size = await api().get_reader_window_size(bookName);
                    beginJsResize(size, sx, sy);
                    return;
                }
                setTimeout(function () {
                    if (!_gestureActive || resizing || !nativeResizeDone) return;
                    api().get_reader_window_size(bookName).then(function (now) {
                        if (!origin || !now) return;
                        if (now.width === origin.width && now.height === origin.height) {
                            nativeResize = false;
                            beginJsResize(now, sx, sy);
                        }
                    }).catch(function () {});
                }, 350);
            });

            document.addEventListener('mousemove', e => {
                if (!resizing) return;
                const w = Math.max(300, startW + (e.screenX - startX));
                const h = Math.max(400, startH + (e.screenY - startY));
                clearTimeout(_resizeThrottle);
                _resizeThrottle = setTimeout(() => {
                    api().resize_reader_window(bookName, w, h);
                }, 30);
            });
            document.addEventListener('mouseup', () => {
                if (resizing) {
                    resizing = false;
                    isResizing = false;
                    if (bookName) {
                        api().finish_reader_window_drag(bookName).catch(function () {});
                        api().save_reader_window_geometry(bookName).catch(function () {});
                    }
                }
                isResizing = false;
            });
        }

        let _ctxSelectedText = '';

        function setupContextMenu() {
            const menu = document.getElementById('ctxMenu');
            const content = $el.readerContent;
            content.addEventListener('contextmenu', e => {
                e.preventDefault();
                _ctxSelectedText = window.getSelection().toString().trim();
                const copyItem = document.getElementById('ctxCopy');
                const copySep = document.getElementById('ctxCopySep');
                if (_ctxSelectedText) {
                    copyItem.style.display = '';
                    copySep.style.display = '';
                } else {
                    copyItem.style.display = 'none';
                    copySep.style.display = 'none';
                }
                menu.style.left = Math.min(e.clientX, window.innerWidth - 180) + 'px';
                menu.style.top = Math.min(e.clientY, window.innerHeight - 240) + 'px';
                menu.classList.add('active');
            });
            document.addEventListener('click', e => {
                if (!menu.contains(e.target)) menu.classList.remove('active');
            });
        }

        function applyLiteMode(enabled, persist) {
            const on = !!enabled;
            document.body.classList.toggle('lite-reader', on);
            const label = document.getElementById('ctxLiteText');
            if (label) label.textContent = on ? '正常版' : '轻阅版';
            if (persist) {
                try { api().update_settings({ reader_lite_mode: on }); } catch (e) {}
            }
        }

        // 普通点击记住选择；Shift+点击只切换当前窗口，不覆盖下次打开的偏好
        function toggleLiteMode(temporary) {
            const next = !document.body.classList.contains('lite-reader');
            applyLiteMode(next, !temporary);
            showToast(next ? '已切换到轻阅版' : '已恢复正常版');
        }

        async function loadLiteModePreference() {
            try {
                const all = await api().get_settings();
                applyLiteMode(!!(all && all.reader_lite_mode), false);
            } catch (e) {}
        }

        function ctxAction(action, evt) {
            document.getElementById('ctxMenu').classList.remove('active');
            switch (action) {
                case 'copy':
                    if (_ctxSelectedText) {
                        copyToClipboard(_ctxSelectedText);
                        _ctxSelectedText = '';
                    }
                    break;
                case 'toc': toggleToc(); break;
                case 'bm': toggleBookmarks(); break;
                case 'search': toggleSearch(); break;
                case 'lite': toggleLiteMode(!!(evt && evt.shiftKey)); break;
                case 'autoread': adjustAutoReadSpeed(0.25); break;
                case 'bookshelf': api().show_bookshelf(); break;
                case 'reset': resetWindowSize(); break;
            }
        }

        function copyToClipboard(text) {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(text).then(() => {
                    showToast('已复制到剪贴板');
                }).catch(() => {
                    fallbackCopy(text);
                });
            } else {
                fallbackCopy(text);
            }
        }

        function fallbackCopy(text) {
            const textarea = document.createElement('textarea');
            textarea.value = text;
            textarea.style.cssText = 'position:fixed;left:-9999px;top:-9999px;opacity:0';
            document.body.appendChild(textarea);
            textarea.select();
            try {
                document.execCommand('copy');
                showToast('已复制到剪贴板');
            } catch (e) {
                showToast('复制失败');
            }
            document.body.removeChild(textarea);
        }

        async function resetWindowSize() {
            try {
                await api().reset_reader_window_geometry(bookName);
                showToast('已重置窗口大小');
            } catch (e) {}
        }

