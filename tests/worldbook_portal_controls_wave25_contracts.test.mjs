import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

test('World-Portal ui/controls.js: range/toggle bindings, section collapsing, HUD collapse, projection animation & sync', async (t) => {
    const prevWindow = globalThis.window;
    const prevDoc = globalThis.document;
    const prevCustomEvent = globalThis.CustomEvent;
    const prevRaf = globalThis.requestAnimationFrame;
    const prevPerf = globalThis.performance;

    const els = new Map();
    const rangeIds = ['hexDensity', 'spinSpeed', 'projectionBlend', 'lightAzimuth'];
    for (const id of rangeIds) els.set(id, makeMiniEl('input', id));
    const toggleIds = ['cloudsToggle', 'pureFlatToggle', 'fullLightToggle'];
    for (const id of toggleIds) {
        const el = makeMiniEl('input', id);
        el.checked = false;
        els.set(id, el);
    }
    const buttonIds = ['pauseSpin', 'resetView', 'resetSettings', 'collapseHud', 'viewGlobe', 'viewTransform', 'viewFlat'];
    for (const id of buttonIds) els.set(id, makeMiniEl('button', id));
    const hud = makeMiniEl('aside', 'hud');
    els.set('hud', hud);

    // Two collapsible panel sections: one first-run open ('world-library'), one collapsed ('advanced')
    const makeSection = (id, title) => {
        const sec = makeMiniEl('section', id);
        sec.className = 'panel';
        const h2 = makeMiniEl('h2');
        h2.textContent = title;
        const body = makeMiniEl('div');
        sec.appendChild(h2);
        sec.appendChild(body);
        sec.querySelector = (sel) => (sel === ':scope > h2' ? h2 : null);
        sec.replaceChildren = function (...nodes) { this.children = nodes; };
        return sec;
    };
    const sOpen = makeSection('world-library', 'World Library');
    const sClosed = makeSection('', 'Advanced Shaders');
    const sections = [sOpen, sClosed];

    const emitted = [];
    const rafQueue = [];
    let perfNow = 1000;

    globalThis.CustomEvent = class CustomEvent {
        constructor(type, init = {}) { this.type = type; this.detail = init.detail; }
    };
    globalThis.performance = { now: () => perfNow };
    globalThis.requestAnimationFrame = (fn) => { rafQueue.push(fn); return rafQueue.length; };
    globalThis.window = {
        dispatchEvent: (ev) => emitted.push(ev),
        addEventListener: () => {},
        removeEventListener: () => {},
    };
    globalThis.document = {
        getElementById: (id) => els.get(id) || null,
        querySelectorAll: (sel) => (sel === '#controlSections > section.panel' ? sections : []),
        createElement: (tag) => {
            const el = makeMiniEl(tag);
            el.append = function (...nodes) { nodes.forEach((n) => this.appendChild(n)); };
            return el;
        },
    };

    t.after(() => {
        globalThis.window = prevWindow;
        globalThis.document = prevDoc;
        globalThis.CustomEvent = prevCustomEvent;
        globalThis.requestAnimationFrame = prevRaf;
        globalThis.performance = prevPerf;
    });

    const { wireUi } = await import('../tools/World-Book/tools/World-Portal/assets/js/ui/controls.js');

    const state = {
        hexDensity: 4, spinSpeed: 0.2, projectionBlend: 0, lightAzimuthDegrees: 45,
        cloudsVisible: true, pureFlat: false, fullLight: false, hudCollapsed: false,
    };
    let applyCount = 0;
    let resetViewCount = 0;
    let resetSettingsCount = 0;
    const pausedStates = [];
    let interactionRev = 0;
    const sceneApi = {
        applyState: () => { applyCount += 1; },
        setPaused: (v) => pausedStates.push(v),
        resetView: () => { resetViewCount += 1; },
        getInteractionRevision: () => interactionRev,
    };

    const ui = wireUi(state, sceneApi, { onResetSettings: () => { resetSettingsCount += 1; } });

    // First-run seeding keeps 'world-library' expanded and collapses 'advanced-shaders'
    assert.equal(state.sectionsSeeded, true);
    assert.equal(sOpen.classList.contains('is-section-collapsed'), false);
    assert.equal(sClosed.classList.contains('is-section-collapsed'), true);

    // Toggle section collapse via injected toggle button
    const toggleBtn = sClosed.children[0].children[1];
    toggleBtn.dispatchEvent({ type: 'click' });
    assert.equal(sClosed.classList.contains('is-section-collapsed'), false);

    // Range & toggle bindings update state and applyState
    els.get('hexDensity').value = '9';
    els.get('hexDensity').dispatchEvent({ type: 'input' });
    assert.equal(state.hexDensity, 9);
    els.get('cloudsToggle').checked = false;
    els.get('cloudsToggle').dispatchEvent({ type: 'change' });
    assert.equal(state.cloudsVisible, false);

    // Pause spin, reset view, reset settings, HUD collapse
    els.get('pauseSpin').dispatchEvent({ type: 'click' });
    assert.deepEqual(pausedStates, [true]);
    assert.equal(els.get('pauseSpin').textContent, 'Resume spin');
    els.get('resetView').dispatchEvent({ type: 'click' });
    els.get('resetSettings').dispatchEvent({ type: 'click' });
    assert.equal(resetViewCount, 1);
    assert.equal(resetSettingsCount, 1);

    els.get('collapseHud').dispatchEvent({ type: 'click' });
    assert.equal(state.hudCollapsed, true);
    assert.equal(hud.classList.contains('is-collapsed'), true);

    // Projection animation preset ('viewFlat') eases to 1.0, sets pureFlat, and calls resetView on completion
    els.get('viewFlat').dispatchEvent({ type: 'click' });
    assert.equal(state.pureFlat, true);
    perfNow = 1450;
    rafQueue.shift()(perfNow); // halfway
    assert.ok(state.projectionBlend > 0.3 && state.projectionBlend < 0.7);
    perfNow = 2000;
    rafQueue.shift()(perfNow); // complete
    assert.equal(state.projectionBlend, 1);
    assert.equal(resetViewCount, 2);

    // If user interacts during animation, resetView is skipped
    els.get('viewGlobe').dispatchEvent({ type: 'click' });
    interactionRev += 1;
    perfNow = 3500;
    rafQueue.shift()(perfNow);
    assert.equal(state.projectionBlend, 0);
    assert.equal(resetViewCount, 2);

    // addStateSync, syncFromState & setSpinSpeed
    let synced = 0;
    const unsub = ui.addStateSync(() => { synced += 1; });
    state.hexDensity = 12;
    ui.syncFromState();
    assert.equal(els.get('hexDensity').value, '12');
    assert.equal(synced, 1);
    unsub();
    ui.setSpinSpeed(0.75);
    assert.equal(state.spinSpeed, 0.75);
    assert.ok(applyCount >= 4);
    assert.ok(emitted.length >= 4);
});
