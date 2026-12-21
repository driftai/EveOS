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
