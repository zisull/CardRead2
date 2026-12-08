// 图片灯箱：缩放、拖动、双击切换与保存原图

        const _lb = {
            scale: 1,
            x: 0,
            y: 0,
            drag: false,
            startX: 0,
            startY: 0,
            originX: 0,
            originY: 0,
            src: '',
            alt: '',
            bound: false
        };

        function _lbEl() {
            return document.getElementById('imgLightbox');
        }

        function _lbImg() {
            return document.getElementById('lbImg');
        }

        function _lbApply() {
            const img = _lbImg();
            if (!img) return;
            if (_lb.scale <= 1) { _lb.x = 0; _lb.y = 0; }
            img.style.transition = _lb.drag ? 'none' : '';
            img.style.transform = 'translate(' + _lb.x + 'px,' + _lb.y + 'px) scale(' + _lb.scale + ')';
            img.style.cursor = _lb.scale > 1 ? (_lb.drag ? 'grabbing' : 'grab') : 'zoom-in';
            const label = document.getElementById('lbZoomLabel');
            if (label) label.textContent = Math.round(_lb.scale * 100) + '%';
        }

        function openLightbox(src, alt) {
            const box = _lbEl();
            const img = _lbImg();
            if (!box || !img || !src) return;
            _lb.src = src;
            _lb.alt = alt || '';
            _lb.scale = 1;
            _lb.x = 0;
            _lb.y = 0;
            img.src = src;
            img.alt = _lb.alt;
            box.classList.add('active');
            _lbApply();
            _setupLightbox();
        }

        function closeLightbox() {
            const box = _lbEl();
            const img = _lbImg();
            if (!box) return;
            box.classList.remove('active');
            _lb.drag = false;
            _lb.scale = 1;
            _lb.x = 0;
            _lb.y = 0;
            if (img) {
                img.removeAttribute('style');
                img.removeAttribute('src');
            }
        }

        function lbZoom(delta) {
            const next = Math.max(0.25, Math.min(8, _lb.scale + delta));
            if (Math.abs(next - _lb.scale) < 0.001) return;
            _lb.scale = next;
            _lbApply();
        }

        function lbResetZoom() {
            _lb.scale = 1;
            _lb.x = 0;
            _lb.y = 0;
            _lbApply();
        }

        function lbFit() {
            lbResetZoom();
        }

        async function saveLightboxImage() {
            if (!_lb.src) return;
            const fn = _lb.alt || '';
            try {
                const apiObj = api();
                if (!apiObj || !apiObj.save_original_image) {
                    showToast('当前环境不支持保存');
                    return;
                }
                showToast('正在准备图片…');
                const r = await apiObj.save_original_image(_lb.src, fn);
                if (r && r.success) {
                    if (!r.cancelled) showToast('已保存：' + r.path);
                } else {
                    showToast((r && r.error) || '保存失败');
                }
            } catch (e) {
                showToast('保存失败');
            }
        }

        function _setupLightbox() {
            if (_lb.bound) return;
            _lb.bound = true;
            const box = _lbEl();
            const img = _lbImg();
            if (!box || !img) return;

            box.addEventListener('wheel', function(e) {
                if (!box.classList.contains('active')) return;
                e.preventDefault();
                lbZoom(e.deltaY > 0 ? -0.2 : 0.2);
            }, { passive: false });

            img.addEventListener('dblclick', function(e) {
                e.preventDefault();
                if (_lb.scale > 1.01) lbResetZoom();
                else { _lb.scale = 2.5; _lbApply(); }
            });

            img.addEventListener('pointerdown', function(e) {
                if (_lb.scale <= 1) return;
                e.preventDefault();
                _lb.drag = true;
                _lb.startX = e.clientX;
                _lb.startY = e.clientY;
                _lb.originX = _lb.x;
                _lb.originY = _lb.y;
                try { img.setPointerCapture(e.pointerId); } catch (err) {}
                _lbApply();
            });

            img.addEventListener('pointermove', function(e) {
                if (!_lb.drag) return;
                _lb.x = _lb.originX + (e.clientX - _lb.startX);
                _lb.y = _lb.originY + (e.clientY - _lb.startY);
                _lbApply();
            });

            function endDrag(e) {
                if (!_lb.drag) return;
                _lb.drag = false;
                try { img.releasePointerCapture(e.pointerId); } catch (err) {}
                _lbApply();
            }
            img.addEventListener('pointerup', endDrag);
            img.addEventListener('pointercancel', endDrag);

            document.addEventListener('keydown', function(e) {
                if (!box.classList.contains('active')) return;
                if (e.key === 'Escape') { closeLightbox(); return; }
                if (e.key === '+' || e.key === '=') { e.preventDefault(); lbZoom(0.2); }
                else if (e.key === '-' || e.key === '_') { e.preventDefault(); lbZoom(-0.2); }
                else if (e.key === '0') { e.preventDefault(); lbResetZoom(); }
            });
        }
