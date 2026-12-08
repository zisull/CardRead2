// ============================================================
// common/window.js —— 窗口控制（最小化/最大化/关闭）、拖拽缩放与拖放导入
// 由原 static/common.js 按职责拆分；仍是经典脚本，顶层函数保持全局可见，
// 供内联 onclick 与其它页面脚本直接调用，请勿改为 ES Module 或 IIFE。
// ============================================================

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

// 窗口拖动：优先走 Win32 平滑跟随（Python 端按物理坐标移动窗口），
// 原生不可用时退回逐帧移动。标题栏整块可拖，指针是“抓手”而不是四向箭头。
(function setupDrag() {
    const titleBar = document.getElementById('titleBar');
    if (!titleBar) return;
    let nativeDrag = true;
    let dragging = false, jsDrag = false;
    let lastX = 0, lastY = 0, dx = 0, dy = 0;
    let _dragRAF = null;

    function setDragging(on) {
        document.body.classList.toggle('window-dragging', on);
    }

    function beginJsDrag(x, y) {
        jsDrag = true;
        lastX = x; lastY = y; dx = 0; dy = 0;
    }

    function onMove(e) {
        if (!jsDrag) return;
        dx += e.screenX - lastX; dy += e.screenY - lastY;
        lastX = e.screenX; lastY = e.screenY;
        if (!_dragRAF) {
            _dragRAF = requestAnimationFrame(function () {
                if (dx || dy) { try { api().move_main_window(dx, dy); } catch (e2) {} }
                dx = 0; dy = 0; _dragRAF = null;
            });
        }
    }

    function endGesture() {
        const wasJs = jsDrag;
        dragging = false; jsDrag = false;
        setDragging(false);
        document.removeEventListener('mousemove', onMove);
        document.removeEventListener('mouseup', endGesture);
        if (_dragRAF) { cancelAnimationFrame(_dragRAF); _dragRAF = null; }
        if (wasJs) {
            try { api().finish_main_window_drag().catch(function () {}); } catch (e) {}
            try { api().save_main_window_geometry().catch(function () {}); } catch (e) {}
        }
        dx = 0; dy = 0;
    }

    try {
        if (api() && api().native_window_support) {
            api().native_window_support().then(function (s) {
                nativeDrag = !!(s && s.drag);
            }).catch(function () { nativeDrag = false; });
        }
    } catch (e) { nativeDrag = false; }

    titleBar.addEventListener('dragstart', function (e) { e.preventDefault(); });

    titleBar.addEventListener('mousedown', function (e) {
        if (e.button !== 0) return;
        if (e.target.closest('.win-btn, button, input, textarea, select, a')) return;
        e.preventDefault();
        dragging = true;
        setDragging(true);
        document.addEventListener('mousemove', onMove);
        document.addEventListener('mouseup', endGesture);
        if (!nativeDrag) { beginJsDrag(e.screenX, e.screenY); return; }

        const sx = e.screenX, sy = e.screenY;
        try {
            Promise.resolve(api().start_window_drag()).then(function (ok) {
                if (ok) {
                    // 原生拖动会阻塞到松手，这里只需要收拾指针形态
                    dragging = false;
                    setDragging(false);
                } else if (dragging) {
                    // 原生拖动没接管：本次手势立即退回逐帧移动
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

    // 双击标题栏最大化 / 还原（和系统窗口一致）
    titleBar.addEventListener('dblclick', function (e) {
        if (e.target.closest('.win-btn, button, input, textarea, select, a')) return;
        e.preventDefault();
        if (typeof toggleMaximize === 'function') toggleMaximize();
    });

    window.addEventListener('blur', function () {
        if (dragging) endGesture();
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

        try {
            Promise.resolve(api().start_window_resize('bottom-right')).then(function (ok) {
                if (ok) {
                    try { api().get_main_window_size().then(function (s) {
                        if (s && s.width) api().save_main_window_size(s.width, s.height);
                    }); } catch (err) {}
                    try { api().save_main_window_geometry().catch(function () {}); } catch (err) {}
                } else {
                    nativeResize = false;
                    api().get_main_window_size().then(function (s) {
                        beginJsResize(s, sx, sy);
                    });
                }
            }).catch(function () {
                nativeResize = false;
                api().get_main_window_size().then(function (s) {
                    beginJsResize(s, sx, sy);
                });
            });
        } catch (err) {
            nativeResize = false;
            api().get_main_window_size().then(function (s) {
                beginJsResize(s, sx, sy);
            });
        }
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
