// 主题球物理动画：抽屉式球体碰撞 + 拖拽选择
// 从 common.js 拆出，保持顶层函数，供内联事件与主脚本直接调用

function _initThemePhysics(box, themes, customThemes, currentTheme) {
    var allThemes = themes.concat(customThemes || []);
    var W = box.offsetWidth || 420;
    var H = Math.max(144, Math.min(208, Math.floor((120 + allThemes.length * 4) * 0.8)));
    box.style.height = H + 'px';
    var R = Math.max(10, Math.min(18, Math.floor(W / (allThemes.length * 1.6 + 4))));
    if (allThemes.length <= 12) R = Math.min(18, Math.floor(W / 16));
    var N = allThemes.length;
    var balls = [];
    var dragBall = null;
    var dragOffX = 0, dragOffY = 0;
    var dragMoved = 0;
    var animId = null;
    var presetCount = themes.length;

    for (var i = 0; i < N; i++) {
        var t = allThemes[i];
        var isCustom = !!t.custom;
        var el = document.createElement('div');
        el.className = 'theme-ball' + (isCustom ? ' theme-ball-custom' : '') + (t.name === currentTheme ? ' active' : '');
        el.style.width = el.style.height = R * 2 + 'px';
        el.dataset.themeName = t.name;
        if (isCustom) {
            el.dataset.uid = t.name;
        }
        var numLabel = isCustom ? 'C' + (i - presetCount + 1) : String(i + 1);
        var ballLabel = isCustom ? escapeHtml(t.display_name || ('自定义' + (i - presetCount + 1))) : escapeHtml(t.name);
        el.innerHTML = '<div class="theme-ball-inner" style="background:' + t.bg + '">' +
            '<div class="theme-ball-num" style="color:' + t.tip + ';font-size:' + (R < 14 ? '9' : '11') + 'px">' + numLabel + '</div>' +
            '<div class="theme-ball-shade"></div><div class="theme-ball-rim"></div></div>' +
            '<div class="theme-ball-label" style="color:' + t.fg + '">' + ballLabel + '</div>' +
            (isCustom ? '<div class="ball-del-btn" data-uid="' + escapeAttr(t.name) + '">✕</div>' : '');
        box.appendChild(el);

        var cols = Math.max(1, Math.floor((W - R * 2) / (R * 2.4)));
        var row = Math.floor(i / cols);
        var col = i % cols;
        var x = R + col * (R * 2.4) + (row % 2 ? R * 0.6 : 0);
        var y = R + row * (R * 2.4);
        x = Math.max(R, Math.min(W - R, x));
        y = Math.max(R, Math.min(H - R, y));

        balls.push({
            el: el, name: t.name, x: x, y: y,
            vx: (Math.random() - 0.5) * 2,
            vy: (Math.random() - 0.5) * 2,
            r: R, m: 1, isCustom: isCustom
        });
        el.style.transform = 'translate(' + (x - R) + 'px,' + (y - R) + 'px)';
    }

    function getPos(e) {
        var rect = box.getBoundingClientRect();
        var ct = e.touches ? e.touches[0] : e;
        return { x: ct.clientX - rect.left, y: ct.clientY - rect.top };
    }

    function findBallAt(px, py) {
        for (var i = balls.length - 1; i >= 0; i--) {
            var b = balls[i];
            var dx = px - b.x, dy = py - b.y;
            if (dx * dx + dy * dy <= b.r * b.r * 1.2) return b;
        }
        return null;
    }

    function onDown(e) {
        var target = e.target;
        if (target.classList.contains('ball-del-btn')) {
            e.preventDefault();
            e.stopPropagation();
            var uid = target.dataset.uid;
            if (uid) _deleteCustomTheme(uid);
            return;
        }
        e.preventDefault();
        var p = getPos(e);
        var b = findBallAt(p.x, p.y);
        if (!b) return;
        dragBall = b;
        dragOffX = p.x - b.x;
        dragOffY = p.y - b.y;
        dragMoved = 0;
        b.vx = 0; b.vy = 0;
        b.el.classList.add('dragging');
        b.el.style.cursor = 'grabbing';
        b.el.style.zIndex = 10;
    }

    function onMove(e) {
        if (!dragBall) return;
        e.preventDefault();
        var p = getPos(e);
        var nx = p.x - dragOffX;
        var ny = p.y - dragOffY;
        dragMoved += Math.abs(nx - dragBall.x) + Math.abs(ny - dragBall.y);
        dragBall.vx = (nx - dragBall.x) * 0.4;
        dragBall.vy = (ny - dragBall.y) * 0.4;
        dragBall.x = Math.max(dragBall.r, Math.min(W - dragBall.r, nx));
        dragBall.y = Math.max(dragBall.r, Math.min(H - dragBall.r, ny));
        dragBall.el.style.transform = 'translate(' + (dragBall.x - dragBall.r) + 'px,' + (dragBall.y - dragBall.r) + 'px)';
    }

    function onUp(e) {
        if (!dragBall) return;
        dragBall.el.classList.remove('dragging');
        dragBall.el.style.cursor = 'grab';
        dragBall.el.style.zIndex = '';
        if (dragMoved < 4) {
            selectTheme(dragBall.name, dragBall.el);
            document.querySelectorAll('.theme-ball').forEach(function(b) { b.classList.remove('active'); });
            dragBall.el.classList.add('active');
        }
        dragBall = null;
    }

    box.addEventListener('mousedown', onDown);
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
    box.addEventListener('touchstart', onDown, { passive: false });
    window.addEventListener('touchmove', onMove, { passive: false });
    window.addEventListener('touchend', onUp);

    var friction = 0.985;
    var bounce = 0.6;
    var prevSX = 0, prevSY = 0;
    try { prevSX = window.screenX || 0; prevSY = window.screenY || 0; } catch(e) {}
    var frameCount = 0;
    var paused = false;
    var _rafStopped = false;
    var _idleFrames = 0;
    var _IDLE_THRESHOLD = 60;
    var _animating = false;

    function wakeUp() {
        if (!_animating && !paused) {
            _animating = true;
            _idleFrames = 0;
            animId = requestAnimationFrame(step);
        }
    }

    function step() {
        if (paused) { _rafStopped = true; _animating = false; return; }
        if (++frameCount % 3 === 0) {
            try {
                var curSX = window.screenX || 0;
                var curSY = window.screenY || 0;
                var sdx = curSX - prevSX;
                var sdy = curSY - prevSY;
                if (Math.abs(sdx) + Math.abs(sdy) > 1) {
                    _idleFrames = 0;
                    var force = 0.04;
                    for (var i = 0; i < balls.length; i++) {
                        if (balls[i] === dragBall) continue;
                        balls[i].vx += sdx * force * (0.5 + Math.random() * 0.5);
                        balls[i].vy += sdy * force * (0.5 + Math.random() * 0.5);
                    }
                }
                prevSX = curSX;
                prevSY = curSY;
            } catch(e) {}
        }
        var allIdle = true;
        for (var i = 0; i < balls.length; i++) {
            var a = balls[i];
            if (a === dragBall) continue;
            a.vy += 0.03;
            a.vx *= friction;
            a.vy *= friction;
            a.x += a.vx;
            a.y += a.vy;
            if (a.x - a.r < 0) { a.x = a.r; a.vx = Math.abs(a.vx) * bounce; }
            if (a.x + a.r > W) { a.x = W - a.r; a.vx = -Math.abs(a.vx) * bounce; }
            if (a.y - a.r < 0) { a.y = a.r; a.vy = Math.abs(a.vy) * bounce; }
            if (a.y + a.r > H) { a.y = H - a.r; a.vy = -Math.abs(a.vy) * bounce; }
            if (Math.abs(a.vx) > 0.01 || Math.abs(a.vy) > 0.01) allIdle = false;
        }
        if (!allIdle || dragBall) {
            _idleFrames = 0;
            for (var i = 0; i < balls.length; i++) {
                for (var j = i + 1; j < balls.length; j++) {
                    var a = balls[i], b = balls[j];
                    var dx = b.x - a.x, dy = b.y - a.y;
                    var distSq = dx * dx + dy * dy;
                    var minD = a.r + b.r;
                    if (distSq < minD * minD && distSq > 0.0001) {
                        var dist = Math.sqrt(distSq);
                        var nx = dx / dist, ny = dy / dist;
                        var overlap = (minD - dist) * 0.5;
                        if (a !== dragBall) { a.x -= nx * overlap; a.y -= ny * overlap; }
                        if (b !== dragBall) { b.x += nx * overlap; b.y += ny * overlap; }
                        var dvx = a.vx - b.vx, dvy = a.vy - b.vy;
                        var dot = dvx * nx + dvy * ny;
                        if (dot > 0) {
                            var imp = dot * 0.9;
                            if (a !== dragBall) { a.vx -= imp * nx; a.vy -= imp * ny; }
                            if (b !== dragBall) { b.vx += imp * nx; b.vy += imp * ny; }
                        }
                    }
                }
            }
        } else {
            _idleFrames++;
        }
        if (_idleFrames < _IDLE_THRESHOLD) {
            for (var i = 0; i < balls.length; i++) {
                var b = balls[i];
                b.el.style.transform = 'translate(' + (b.x - b.r) + 'px,' + (b.y - b.r) + 'px)';
            }
            animId = requestAnimationFrame(step);
        } else {
            _animating = false;
        }
    }
    wakeUp();

    function _resume() {
        if (paused) { paused = false; _idleFrames = 0; }
        if (_rafStopped) { _rafStopped = false; animId = requestAnimationFrame(step); }
    }
    box._physicsResume = _resume;

    var ro = new ResizeObserver(function() {
        W = box.offsetWidth || 420;
    });
    ro.observe(box);

    box._physicsBalls = balls;
    box._physicsPause = function() { paused = true; };
    box._physicsCleanup = function() {
        cancelAnimationFrame(animId);
        ro.disconnect();
        box.removeEventListener('mousedown', onDown);
        window.removeEventListener('mousemove', onMove);
        window.removeEventListener('mouseup', onUp);
        box.removeEventListener('touchstart', onDown);
        window.removeEventListener('touchmove', onMove);
        window.removeEventListener('touchend', onUp);
    };
}
