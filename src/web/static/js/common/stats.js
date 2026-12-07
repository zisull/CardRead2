// ============================================================
// common/stats.js —— 统计页：概览、阅读趋势与侧栏统计
// 由原 static/common.js 按职责拆分；仍是经典脚本，顶层函数保持全局可见，
// 供内联 onclick 与其它页面脚本直接调用，请勿改为 ES Module 或 IIFE。
// ============================================================

async function loadStatsPage() {
    try {
        const [s, allBooks, rs] = await Promise.all([
            api().get_stats(), api().get_books(), api().get_reading_stats(30)
        ]);
        const container = document.getElementById('statsPage');

        let html = '<div class="timeline-wrap">';

        html += '<div class="tl-overview">';
        html += '<div class="tl-overview-card"><div class="tl-overview-val">' + escapeHtml(s.total_books) + '</div><div class="tl-overview-label">总藏书</div></div>';
        html += '<div class="tl-overview-card"><div class="tl-overview-val">' + escapeHtml(s.total_chapters) + '</div><div class="tl-overview-label">总章节</div></div>';
        html += '<div class="tl-overview-card"><div class="tl-overview-val">' + escapeHtml(s.reading_time) + '</div><div class="tl-overview-label">阅读时长</div></div>';
        html += '<div class="tl-overview-card"><div class="tl-overview-val">' + escapeHtml(s.progress_percent) + '%</div><div class="tl-overview-label">平均进度</div></div>';
        html += '</div>';

        html += _renderReadingTrend(rs);

        if (allBooks && allBooks.length > 0) {
            const sorted = [...allBooks].sort((a, b) => {
                const ta = a.last_read || '';
                const tb = b.last_read || '';
                if (ta && tb) return tb.localeCompare(ta);
                if (ta) return -1;
                if (tb) return 1;
                return 0;
            });

            const now = new Date();
            const today = now.toISOString().slice(0, 10);
            const yesterday = new Date(now - 86400000).toISOString().slice(0, 10);

            let lastGroup = '';
            sorted.forEach(b => {
                const readDate = b.last_read ? b.last_read.slice(0, 10) : '';
                let group = '';
                if (readDate === today) group = '今天';
                else if (readDate === yesterday) group = '昨天';
                else if (readDate) {
                    const d = new Date(readDate);
                    const diff = Math.floor((now - d) / 86400000);
                    if (diff <= 7) group = '本周';
                    else if (diff <= 30) group = '本月';
                    else group = '更早';
                } else {
                    group = '未阅读';
                }

                if (group !== lastGroup) {
                    html += '<div class="tl-section-label">' + escapeHtml(group) + '</div>';
                    lastGroup = group;
                }

                const displayName = escapeHtml(b.display_name || b.name);
                const [c1, c2] = getBookColor(b.name);
                const ch = escapeHtml(b.cover_char || '?');
                const pctNum = parseInt(b.progress) || 0;
                const pctStr = b.progress || '未读';
                const pColor = 'hsl(' + (180 + pctNum * 1.5) + ',88%,55%)';
                const timeStr = b.last_read ? new Date(b.last_read).toLocaleString('zh-CN', {month:'short', day:'numeric', hour:'2-digit', minute:'2-digit'}) : '';

                html += '<div class="tl-item" data-book-name="' + escapeAttr(b.name) + '">';
                if (timeStr) html += '<div class="tl-item-date">' + escapeHtml(timeStr) + '</div>';
                html += '<div class="tl-item-head">';
                html += '<div class="tl-item-icon" style="background:linear-gradient(135deg,' + c1 + ',' + c2 + ')">' + ch + '</div>';
                html += '<div class="tl-item-name">' + displayName + '</div>';
                html += '<div class="tl-item-pct" style="color:' + pColor + '">' + escapeHtml(pctStr) + '</div>';
                html += '</div>';
                html += '<div class="tl-item-meta">' + escapeHtml(b.word_count_text) + '字 · ' + escapeHtml(b.chapters) + '章 · ' + escapeHtml(b.format || 'TXT') + '</div>';
                html += '</div>';
            });
        }

        html += '</div>';
        container.innerHTML = html;
        container.querySelectorAll('.tl-item[data-book-name]').forEach(item => {
            item.addEventListener('click', () => openBook(item.dataset.bookName));
        });
    } catch (e) { showToast('加载统计页面失败'); }
}

// 阅读趋势：近 14 天柱状图 + 连续天数 + 今日目标进度。
// 用 div 柱状图而不是 SVG，避免宽度拉伸时文字变形。
function _renderReadingTrend(rs) {
    if (!rs || !rs.success) return '';
    const series = (rs.series || []).slice(-14);
    const goalSeconds = Math.max(60, (rs.goal_minutes || 30) * 60);
    const maxSeconds = Math.max(goalSeconds, rs.max_day_seconds || 0, 60);
    const todayStr = series.length ? series[series.length - 1].day : '';
    const pct = Math.min(100, Math.round((rs.today_seconds || 0) / goalSeconds * 100));
    const todayText = rs.today_minutes >= 1
        ? rs.today_minutes + ' 分钟'
        : (rs.today_seconds > 0 ? rs.today_seconds + ' 秒' : '还没开始');

    let bars = '';
    series.forEach(function(d) {
        const height = d.seconds > 0 ? Math.max(3, Math.round(d.seconds / maxSeconds * 100)) : 1;
        const isToday = d.day === todayStr;
        const label = d.day.slice(5).replace('-', '/');
        bars += '<div class="rs-col' + (isToday ? ' today' : '') + '" title="' +
            escapeAttr(d.day + '：' + Math.round(d.seconds / 60) + ' 分钟') + '">' +
            '<div class="rs-bar' + (d.seconds > 0 ? '' : ' empty') + '" style="height:' + height + '%"></div>' +
            '<span class="rs-day">' + escapeHtml(label) + '</span></div>';
    });

    return '<div class="rs-card">' +
        '<div class="rs-head"><span class="rs-title">阅读趋势</span>' +
        '<span class="rs-streak">🔥 连续 ' + (rs.streak_days || 0) + ' 天</span>' +
        '<span class="rs-spacer"></span>' +
        '<button class="rs-goal-btn" onclick="editReadingGoal()">目标 ' + (rs.goal_minutes || 30) + ' 分钟 ✎</button></div>' +
        '<div class="rs-today"><div class="rs-today-bar"><div class="rs-today-fill" style="width:' + pct + '%"></div></div>' +
        '<span class="rs-today-text">今日 ' + escapeHtml(todayText) + ' / 目标 ' + (rs.goal_minutes || 30) + ' 分钟</span></div>' +
        '<div class="rs-chart">' + bars + '</div>' +
        '<div class="rs-foot">近 14 天 · 有 ' + (rs.active_days || 0) + ' 天在读（30 天内）</div>' +
        '</div>';
}

function editReadingGoal() {
    api().get_reading_stats(7).then(function(rs) {
        showPrompt('每日阅读目标', '每天读多少分钟（5 - 720）', (rs && rs.goal_minutes) || 30, function(val) {
            api().set_daily_goal(parseInt(val, 10)).then(function(r) {
                if (r && r.success) { showToast('目标已更新'); loadStatsPage(); }
                else showToast((r && r.error) || '保存失败');
            }).catch(function() { showToast('保存失败'); });
        });
    }).catch(function() { showToast('读取目标失败'); });
}

async function loadStats(force) {
    try {
        if (!force && _cachedStats) {
            applyStats(_cachedStats);
            return;
        }
        const s = await api().get_stats();
        _cachedStats = s;
        applyStats(s);
    } catch (e) { showToast('加载统计数据失败'); }
}
function applyStats(s) {
    if (!s) return;
    var el;
    el = document.getElementById('booksCount'); if (el) el.textContent = s.total_books || 0;
    el = document.getElementById('chaptersCount'); if (el) el.textContent = s.total_chapters || 0;
    el = document.getElementById('progressPercent'); if (el) el.textContent = (s.progress_percent || 0) + '%';
    el = document.getElementById('readingTime');
    if (el) {
        var t = s.reading_time || '0秒';
        if (typeof t === 'string' && t.includes('小时')) el.textContent = t.split('小时')[0] + 'h';
        else if (typeof t === 'string' && t.includes('分钟')) el.textContent = t.split('分钟')[0] + 'm';
        else el.textContent = (typeof t === 'string' ? t.split('秒')[0] : '0') + 's';
    }
    el = document.getElementById('readingTimeUnit'); if (el) el.textContent = '阅读时长';
    if (typeof updateHero === 'function') updateHero(s.last_read_book);
}
