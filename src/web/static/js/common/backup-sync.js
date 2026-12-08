// ============================================================
// common/backup-sync.js —— 设置页「书库备份与同步」卡片
// 经典脚本，顶层函数保持全局可见，供部分模板注入与其它脚本调用。
// 依赖：shared/utils.js（api / showToast / escapeHtml）、common/core.js（showConfirm）
// ============================================================

function _bsFmtTime(iso) {
    if (!iso) return '';
    var s = String(iso).replace('T', ' ');
    var dot = s.indexOf('.');
    return dot > 0 ? s.substring(0, dot) : s;
}

function _bsFmtBytes(n) {
    n = Number(n) || 0;
    if (n >= 1073741824) return (n / 1073741824).toFixed(2) + ' GB';
    if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB';
    if (n >= 1024) return (n / 1024).toFixed(0) + ' KB';
    return n + ' B';
}

function _bsConflictText(r) {
    var remote = (r && r.remote) || {};
    var detail = [];
    if (remote.path) detail.push('云端文件：' + remote.path);
    if (remote.size) detail.push('大小：' + _bsFmtBytes(remote.size));
    if (remote.last_modified) detail.push('修改时间：' + remote.last_modified);
    return (r.message || '云端数据已变化') + (detail.length ? '\n' + detail.join(' · ') : '');
}

function _injectBackupSyncCard() {
    var host = document.querySelector('#pageSettings .inline-settings');
    if (!host || document.getElementById('backupSyncCard')) return;
    var card = document.createElement('div');
    card.className = 'is-card';
    card.id = 'backupSyncCard';
    card.innerHTML =
        '<div class="is-card-title">☁️ 书库备份与同步</div>' +
        '<div style="font-size:10px;color:var(--fg3);line-height:1.7;margin-bottom:8px;">' +
        '备份包含书目、标签、收藏、阅读状态、进度、书签、批注、元数据与自定义封面；' +
        '书籍文件本身不打包。恢复采用合并方式，只补充本机缺少的数据，绝不删除本机书籍。' +
        '</div>' +
        '<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">' +
        '<button class="btn btn-ghost" id="bsExportBtn">导出备份…</button>' +
        '<button class="btn btn-ghost" id="bsRestoreBtn">从备份恢复…</button>' +
        '<span id="bsLocalStatus" style="font-size:10px;color:var(--fg3);"></span>' +
        '</div>' +
        '<div style="border-top:1px solid var(--card-border);margin:10px 0;"></div>' +
        '<div style="display:flex;flex-direction:column;gap:7px;">' +
        '<input id="bsUrl" type="text" autocomplete="off" placeholder="https://dav.example.com/remote.php/dav/files/用户名" ' +
        'style="width:100%;padding:6px 10px;border-radius:6px;border:1px solid var(--card-border);background:var(--input-bg);color:var(--fg);font-size:11px;outline:none;box-sizing:border-box;">' +
        '<div style="display:flex;gap:6px;">' +
        '<input id="bsUser" type="text" autocomplete="off" placeholder="用户名" style="flex:1;padding:6px 10px;border-radius:6px;border:1px solid var(--card-border);background:var(--input-bg);color:var(--fg);font-size:11px;outline:none;box-sizing:border-box;">' +
        '<input id="bsPass" type="password" autocomplete="off" placeholder="密码" style="flex:1;padding:6px 10px;border-radius:6px;border:1px solid var(--card-border);background:var(--input-bg);color:var(--fg);font-size:11px;outline:none;box-sizing:border-box;">' +
        '</div>' +
        '<input id="bsRemote" type="text" autocomplete="off" placeholder="cardread/library-backup.cdlb" ' +
        'style="width:100%;padding:6px 10px;border-radius:6px;border:1px solid var(--card-border);background:var(--input-bg);color:var(--fg);font-size:11px;outline:none;box-sizing:border-box;">' +
        '<div style="display:flex;gap:6px;flex-wrap:wrap;">' +
        '<button class="btn btn-ghost" id="bsSaveBtn">保存配置</button>' +
        '<button class="btn btn-ghost" id="bsTestBtn">测试连接</button>' +
        '<button class="btn btn-ghost" id="bsClearPassBtn" style="color:var(--fg3);">清除密码</button>' +
        '</div>' +
        '<div style="display:flex;gap:6px;flex-wrap:wrap;">' +
        '<button class="btn btn-accent" id="bsUploadBtn">上传到云端</button>' +
        '<button class="btn btn-ghost" id="bsDownloadBtn">从云端恢复</button>' +
        '</div>' +
        '<div id="bsStatus" style="font-size:10px;color:var(--fg3);line-height:1.7;">未配置服务器</div>' +
        '<div style="font-size:10px;color:var(--fg3);line-height:1.7;">' +
        '密码只保存在本机配置文件中，不会写入备份包。上传前会核对云端版本；' +
        '若云端已被其它设备更新，会先要求确认，避免静默覆盖。</div>' +
        '</div>';
    host.appendChild(card);

    card.querySelector('#bsExportBtn').addEventListener('click', function() { _exportLibraryBackup(); });
    card.querySelector('#bsRestoreBtn').addEventListener('click', function() { _restoreLibraryBackup(); });
    card.querySelector('#bsSaveBtn').addEventListener('click', function() { _saveWebdavConfig(true); });
    card.querySelector('#bsTestBtn').addEventListener('click', _testWebdavConnection);
    card.querySelector('#bsClearPassBtn').addEventListener('click', _clearWebdavPassword);
    card.querySelector('#bsUploadBtn').addEventListener('click', function() { _webdavUpload(false); });
    card.querySelector('#bsDownloadBtn').addEventListener('click', function() { _webdavDownload(false); });
}

function _bsButtons() {
    return ['bsExportBtn', 'bsRestoreBtn', 'bsSaveBtn', 'bsTestBtn', 'bsClearPassBtn',
            'bsUploadBtn', 'bsDownloadBtn'].map(function(id) {
        return document.getElementById(id);
    }).filter(Boolean);
}

function _bsBusy(on) {
    _bsButtons().forEach(function(btn) {
        btn.disabled = !!on;
        btn.style.opacity = on ? '0.6' : '';
    });
}

function _bsSetStatus(text, ok) {
    var el = document.getElementById('bsStatus');
    if (!el) return;
    el.textContent = text || '';
    el.style.color = ok === true ? 'var(--success)' : (ok === false ? 'var(--danger)' : 'var(--fg3)');
}

async function _loadBackupSyncCard() {
    if (!api() || !document.getElementById('backupSyncCard')) return;
    try {
        var cfg = await api().get_webdav_config();
        if (!cfg || !cfg.success) return;
        var url = document.getElementById('bsUrl');
        var user = document.getElementById('bsUser');
        var pass = document.getElementById('bsPass');
        var remote = document.getElementById('bsRemote');
        if (url) url.value = cfg.url || '';
        if (user) user.value = cfg.username || '';
        if (pass) {
            pass.value = '';
            pass.placeholder = cfg.has_password ? '已保存（留空不改）' : '密码';
        }
        if (remote) remote.value = cfg.remote_path || cfg.default_remote_path || '';
        if (cfg.last_sync_at) {
            _bsSetStatus('上次同步：' + _bsFmtTime(cfg.last_sync_at), true);
        } else if (cfg.url) {
            _bsSetStatus('尚未与云端同步', undefined);
        } else {
            _bsSetStatus('未配置服务器', undefined);
        }
    } catch (e) { /* 下次打开设置页再试 */ }
}

async function _exportLibraryBackup() {
    if (!api()) return;
    _bsBusy(true);
    try {
        var r = await api().export_library_backup();
        if (!r || !r.success) { showToast((r && r.error) || '导出失败'); return; }
        if (r.cancelled) return;
        showToast('已导出 ' + (r.books || 0) + ' 本书的书库数据');
        var el = document.getElementById('bsLocalStatus');
        if (el) el.textContent = '最近导出：' + (r.path || '');
    } catch (e) { showToast('导出失败'); }
    finally { _bsBusy(false); }
}

function _restoreLibraryBackup() {
    if (!api()) return;
    showConfirm(
        '从备份恢复',
        '恢复采用合并方式：补充本机缺少的书籍元数据、标签、书签、批注、进度和封面，' +
        '不会删除本机已有的书籍或记录。要继续选择备份文件吗？',
        async function() {
            _bsBusy(true);
            try {
                var r = await api().restore_library_backup(null, 'merge');
                if (!r || !r.success) { showToast((r && r.error) || '恢复失败'); return; }
                if (r.cancelled) return;
                showToast(r.message || '恢复完成');
                _reloadAfterLibraryChange();
            } catch (e) { showToast('恢复失败'); }
            finally { _bsBusy(false); }
        });
}

async function _saveWebdavConfig(notify) {
    if (!api()) return false;
    var url = (document.getElementById('bsUrl') || {}).value || '';
    var user = (document.getElementById('bsUser') || {}).value || '';
    var pass = (document.getElementById('bsPass') || {}).value || '';
    var remote = (document.getElementById('bsRemote') || {}).value || '';
    url = url.trim();
    if (!url) { showToast('请填写 WebDAV 服务器地址'); return false; }
    try {
        var r = await api().set_webdav_config(url, user, pass || null, remote || null, false);
        if (!r || !r.success) { showToast((r && r.error) || '保存失败'); return false; }
        var input = document.getElementById('bsPass');
        if (input) {
            input.value = '';
            input.placeholder = r.has_password ? '已保存（留空不改）' : '密码';
        }
        if (notify) showToast('WebDAV 配置已保存');
        _bsSetStatus(r.last_sync_at ? ('上次同步：' + _bsFmtTime(r.last_sync_at)) : '配置已保存，尚未同步', true);
        return true;
    } catch (e) { showToast('保存失败'); return false; }
}

async function _testWebdavConnection() {
    if (!api()) return;
    _bsBusy(true);
    try {
        if (!(await _saveWebdavConfig(false))) return;
        var r = await api().test_webdav_connection();
        if (r && r.success) {
            showToast('WebDAV 连接成功');
            _bsSetStatus('连接成功' + (r.server ? (' · ' + r.server) : ''), true);
        } else {
            showToast((r && r.error) || '连接失败');
            _bsSetStatus((r && r.error) || '连接失败', false);
        }
    } catch (e) {
        showToast('连接失败');
        _bsSetStatus('连接失败', false);
    } finally { _bsBusy(false); }
}

async function _clearWebdavPassword() {
    if (!api()) return;
    try {
        var r = await api().set_webdav_config(null, null, null, null, true);
        if (r && r.success) {
            var input = document.getElementById('bsPass');
            if (input) { input.value = ''; input.placeholder = '密码'; }
            showToast('已清除保存的密码');
            _bsSetStatus('已清除密码', undefined);
        } else {
            showToast((r && r.error) || '清除失败');
        }
    } catch (e) { showToast('清除失败'); }
}

async function _webdavUpload(force) {
    if (!api()) return;
    _bsBusy(true);
    try {
        var r = await api().webdav_upload(!!force);
        if (r && r.conflict) {
            showConfirm('云端备份已变化', _bsConflictText(r) + '\n\n继续上传会覆盖云端备份，确定吗？', function() {
                _webdavUpload(true);
            });
            return;
        }
        if (!r || !r.success) {
            showToast((r && r.error) || '上传失败');
            _bsSetStatus((r && r.error) || '上传失败', false);
            return;
        }
        showToast(r.message || '上传完成');
        _bsSetStatus('上次同步：' + _bsFmtTime(r.synced_at), true);
    } catch (e) {
        showToast('上传失败');
        _bsSetStatus('上传失败', false);
    } finally { _bsBusy(false); }
}

async function _webdavDownload(force) {
    if (!api()) return;
    _bsBusy(true);
    try {
        var r = await api().webdav_download(!!force);
        if (r && r.conflict) {
            showConfirm('本机书库有改动', _bsConflictText(r) + '\n\n继续下载会与云端数据合并，确定吗？', function() {
                _webdavDownload(true);
            });
            return;
        }
        if (!r || !r.success) {
            showToast((r && r.error) || '下载失败');
            _bsSetStatus((r && r.error) || '下载失败', false);
            return;
        }
        showToast(r.message || '已从云端恢复');
        _bsSetStatus('上次同步：' + _bsFmtTime(r.synced_at), true);
        _reloadAfterLibraryChange();
    } catch (e) {
        showToast('下载失败');
        _bsSetStatus('下载失败', false);
    } finally { _bsBusy(false); }
}

function _reloadAfterLibraryChange() {
    try {
        if (typeof _shelfDirty !== 'undefined') _shelfDirty = true;
        if (typeof loadBooks === 'function') loadBooks();
    } catch (e) { /* 书架刷新失败不影响数据 */ }
}
