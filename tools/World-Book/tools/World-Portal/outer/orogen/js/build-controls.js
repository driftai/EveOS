// Shared progress overlay and export controls for the Generate and Import pages.
import { state } from './state.js';
import { computeClimateViaWorker } from './generate.js';
import { exportMap, exportMapBatch } from './planet-mesh.js';

export function createBuildControls({ initialOverlayActive }) {
    const buildOverlay  = document.getElementById('buildOverlay');
    const buildBarFill  = document.getElementById('buildBarFill');
    const buildBarLabel = document.getElementById('buildBarLabel');
    let overlayActive = initialOverlayActive;

    function onProgress(pct, label) {
        if (!overlayActive) return;
        if (buildBarFill)  buildBarFill.style.transform = 'scaleX(' + (pct / 100) + ')';
        if (buildBarLabel) buildBarLabel.textContent = label;
    }

    function showBuildOverlay() {
        if (!buildBarFill || !buildOverlay) return;
        // Snap bar to 0 instantly — disable transition, reset transform, force reflow
        buildBarFill.style.transition = 'none';
        buildBarFill.style.transform = 'scaleX(0)';
        buildBarLabel.textContent = '';
        buildBarFill.offsetWidth; // force reflow
        buildBarFill.style.transition = '';
        overlayActive = true;
        buildOverlay.classList.remove('hidden');
    }

    function hideBuildOverlay() {
        setTimeout(() => {
            overlayActive = false;
            if (buildOverlay) {
                buildOverlay.classList.add('hidden');
                // After first generation, switch from opaque to semi-transparent
                buildOverlay.classList.remove('initial');
            }
        }, 500);
    }
    return { buildOverlay, onProgress, showBuildOverlay, hideBuildOverlay };
}

export function wireExport({ onProgress, showBuildOverlay, hideBuildOverlay }) {
    const overlay   = document.getElementById('exportOverlay');
    const closeBtn  = document.getElementById('exportClose');
    const cancelBtn = document.getElementById('exportCancel');
    const goBtn     = document.getElementById('exportGo');
    const widthEl   = document.getElementById('exportWidth');
    const dimsEl    = document.getElementById('exportDims');
    const typeEl    = document.getElementById('exportType');
    const openBtn   = document.getElementById('exportBtn');

    const errorEl = document.createElement('p');
    errorEl.id = 'exportError';
    errorEl.hidden = true;
    errorEl.setAttribute('role', 'alert');
    overlay.querySelector('.export-actions').before(errorEl);

    if (state.isTouchDevice) {
        for (const option of widthEl.options) {
            if (+option.value > 8192) {
                option.disabled = true;
                option.textContent = option.value + ' (too large for mobile)';
            }
        }
    }

    function updateDims() {
        const w = +widthEl.value;
        dimsEl.textContent = w + ' \u00D7 ' + (w / 2);
    }

    function openModal() {
        overlay.classList.remove('hidden');
        updateDims();
        // Disable climate-dependent export types when climate isn't computed
        for (const opt of typeEl.options) {
            if (opt.value === 'biome' || opt.value === 'koppen') {
                opt.disabled = !state.climateComputed;
                if (opt.disabled && typeEl.value === opt.value) typeEl.value = 'color';
            }
        }
    }
    function closeModal() { overlay.classList.add('hidden'); }

    openBtn.addEventListener('click', openModal);
    closeBtn.addEventListener('click', closeModal);
    cancelBtn.addEventListener('click', closeModal);
    overlay.addEventListener('click', (e) => { if (e.target === overlay) closeModal(); });
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && !overlay.classList.contains('hidden')) closeModal();
    });
    widthEl.addEventListener('change', updateDims);

    async function runExport(task) {
        errorEl.hidden = true;
        errorEl.textContent = '';
        closeModal();
        showBuildOverlay();
        try {
            await task();
        } catch (error) {
            console.error('Orogen export failed:', error);
            openModal();
            errorEl.hidden = false;
            errorEl.textContent = 'Export failed. Try a smaller width or a different format.';
        } finally {
            hideBuildOverlay();
        }
    }

    goBtn.addEventListener('click', () => {
        const type = typeEl.value;
        const w = +widthEl.value;
        return runExport(() => {
            onProgress(0, 'Preparing export...');
            return exportMap(type, w, onProgress);
        });
    });

    // Export All — downloads Satellite, Climate, Heightmap, and Land Mask
    const exportAllBtn = document.getElementById('exportAllGo');
    const EXPORT_ALL_TYPES = [
        { type: 'biome',          label: 'Satellite' },
        { type: 'koppen',         label: 'Climate' },
        { type: 'landheightmap',  label: 'Heightmap' },
        { type: 'landmask',       label: 'Land Mask' },
    ];

    exportAllBtn.addEventListener('click', () => {
        const w = +widthEl.value;
        return runExport(async () => {
            // Compute climate first if needed (Satellite & Climate require it)
            if (!state.climateComputed) {
                onProgress(0, 'Computing climate...');
                await new Promise(resolve => computeClimateViaWorker(onProgress, resolve));
            }

            await exportMapBatch(EXPORT_ALL_TYPES, w, onProgress);
        });
    });
}
