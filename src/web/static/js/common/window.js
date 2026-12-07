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
