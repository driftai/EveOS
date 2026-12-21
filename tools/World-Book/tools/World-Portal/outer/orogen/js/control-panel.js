import { detailWarningLevel } from './detail-scale.js';

// Shared desktop sidebar and mobile bottom sheet for the Generate and Import pages.
export function wireControlPanel() {
    const sidebarToggle = document.getElementById('sidebarToggle');
    const uiPanel = document.getElementById('ui');
    const isMobileLayout = () => window.innerWidth <= 768;

    const collapseOnMobile = () => {
        if (isMobileLayout()) uiPanel.classList.add('collapsed');
    };
    collapseOnMobile();

    // Desktop sidebar toggle
    sidebarToggle.addEventListener('click', () => {
        const collapsed = uiPanel.classList.toggle('collapsed');
        sidebarToggle.innerHTML = collapsed ? '\u00BB' : '\u00AB';
        sidebarToggle.title = collapsed ? 'Show panel' : 'Collapse panel';
    });

    // Bottom-sheet drag behavior (Pointer Events + setPointerCapture)
    (function initBottomSheet() {
        const handle = document.getElementById('sheetHandle');
        if (!handle) return;

        let startY = 0, startTransform = 0, dragging = false;
        let lastY = 0, lastTime = 0, velocity = 0;
        let didDrag = false;
        let rafId = 0, pendingY = null;

        function getTranslateY() {
            const st = getComputedStyle(uiPanel);
            const m = new DOMMatrix(st.transform);
            return m.m42;
        }

        function getCollapsedY() {
            return uiPanel.offsetHeight - 60;
        }

        function applyTransform() {
            if (pendingY !== null) {
                uiPanel.style.transform = `translateY(${pendingY}px)`;
                pendingY = null;
            }
            rafId = 0;
        }

        function scheduleTransform(y) {
            pendingY = y;
            if (!rafId) rafId = requestAnimationFrame(applyTransform);
        }

        function cleanup() {
            dragging = false;
            uiPanel.style.transition = '';
            uiPanel.classList.remove('dragging');
            if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
            pendingY = null;
        }

        handle.addEventListener('pointerdown', (e) => {
            if (!isMobileLayout()) return;
            e.preventDefault();
            handle.setPointerCapture(e.pointerId);
            dragging = true;
            didDrag = false;
            startY = e.clientY;
            lastY = e.clientY;
            lastTime = performance.now();
            velocity = 0;
            startTransform = uiPanel.classList.contains('collapsed') ? getTranslateY() : 0;
            uiPanel.style.transition = 'none';
            uiPanel.classList.add('dragging');
        });

        handle.addEventListener('pointermove', (e) => {
            if (!dragging) return;
            const y = e.clientY;
            const now = performance.now();
            const dt = now - lastTime;
            if (dt > 0) velocity = (y - lastY) / dt; // px/ms, positive = downward
            lastY = y;
            lastTime = now;
            const dy = y - startY;
            if (Math.abs(dy) > 5) didDrag = true;
            const collapsedY = getCollapsedY();
            const newY = Math.max(0, Math.min(collapsedY, startTransform + dy));
            scheduleTransform(newY);
        });

        handle.addEventListener('pointerup', (e) => {
            if (!dragging) return;
            handle.releasePointerCapture(e.pointerId);
            cleanup();
            const curY = getTranslateY();
            const collapsedY = getCollapsedY();
            const progress = collapsedY > 0 ? 1 - curY / collapsedY : 0;
            const shouldCollapse = velocity > 0.3 || (velocity > -0.3 && progress < 0.3);
            if (shouldCollapse) {
                uiPanel.classList.add('collapsed');
            } else {
                uiPanel.classList.remove('collapsed');
            }
            uiPanel.style.transform = '';
        });

        handle.addEventListener('pointercancel', (e) => {
            if (!dragging) return;
            try { handle.releasePointerCapture(e.pointerId); } catch (_) {}
            cleanup();
            uiPanel.style.transform = '';
        });

        // Tap on handle toggles collapsed state (suppressed if a drag just happened)
        handle.addEventListener('click', () => {
            if (!isMobileLayout()) return;
            if (didDrag) { didDrag = false; return; }
            uiPanel.classList.toggle('collapsed');
        });
    })();
    return collapseOnMobile;
}

export function updateDetailWarning(detail, isTouchDevice) {
    const group = document.getElementById('sN').closest('.cg');
    const warning = document.getElementById('detailWarn');
    const level = detailWarningLevel(detail, isTouchDevice);
    group.classList.remove('detail-orange', 'detail-red');
    warning.className = 'detail-warn';
    warning.textContent = '';
    if (!level) return;
    group.classList.add('detail-' + level);
    warning.classList.add(level);
    warning.textContent = level === 'red'
        ? '\u26A0 Very high \u2014 generation may be slow and unstable'
        : '\u26A0 High detail \u2014 generation may be slow and unstable';
}

export function initSliderTooltip(slider, valueLabel) {
    const group = slider.closest('.cg');
    if (!group || !valueLabel) return;
    group.style.position = 'relative';
    const tip = document.createElement('div');
    tip.className = 'slider-tooltip';
    group.appendChild(tip);

    function refresh() {
        const position = (+slider.value - +slider.min) / (+slider.max - +slider.min);
        tip.style.left = (position * slider.offsetWidth) + 'px';
        tip.textContent = valueLabel.textContent;
    }
    slider.addEventListener('pointerdown', () => {
        refresh();
        tip.classList.add('visible');
    });
    slider.addEventListener('input', refresh);
    const hide = () => tip.classList.remove('visible');
    slider.addEventListener('pointerup', hide);
    slider.addEventListener('pointercancel', hide);
}
