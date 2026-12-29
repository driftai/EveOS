'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const ROOT = path.resolve(__dirname, '..');

function runRel(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('edit-history survivors: restore coreReady guard, ui layerClass & uiReady', () => {
    const warnings = [];
    // 1. edit-history.restore.js:7 -> missing coreReady/_helpers warns and skips attaching restoreEntry
    const bareCtx = vm.createContext({
        console: { warn: (m) => warnings.push(m), log() {}, error() {} },
        Object, Array, String, Number, Date, JSON,
        EveEditHistory: { coreReady: false },
    });
    bareCtx.window = bareCtx;
    runRel(bareCtx, 'js/modules/features/edit-history/edit-history.restore.js');
    assert.equal(typeof bareCtx.EveEditHistory.restoreEntry, 'undefined');
    assert.ok(warnings.some((w) => /Core helpers missing/i.test(w)));

    // 2. edit-history.ui.js:53 & :448 -> uiReady === true and rendered entry includes layerClass 'card' (not undefined)
    const panelBody = { innerHTML: '' };
    const panelLabel = { textContent: '' };
    const entries = [{
        id: 'e1',
        scope: { layer: 'Card', kind: 'update' },
        ts: Date.now(),
        before: { workspaceId: 'main', categoryName: 'Manga' },
        after: { workspaceId: 'main', categoryName: 'Manga' },
    }];
    const uiCtx = vm.createContext({
        console: { warn() {}, log() {}, error() {} },
        Object, Array, Set, Map, String, Number, Date, JSON, Math,
        document: {
            getElementById: (id) => ({ editHistoryResults: panelBody, editHistoryLayerLabel: panelLabel }[id] || null),
            querySelector: () => null,
            querySelectorAll: () => [],
            addEventListener: () => {},
        },
        EveEditHistory: {
            coreReady: true,
            restoreReady: true,
            getEntries: () => entries,
            getEntryById: (id) => entries.find((e) => e.id === id) || null,
            _helpers: {
                safeClone: (v) => JSON.parse(JSON.stringify(v)),
                text: (v, fb = '') => (String(v ?? '').trim() || fb),
            },
        },
    });
    uiCtx.window = uiCtx;
    runRel(uiCtx, 'js/modules/features/edit-history/edit-history.ui.js');
    assert.equal(uiCtx.EveEditHistory.uiReady, true);
    assert.equal(uiCtx.EveEditHistory.renderPanel(), true);
    assert.match(panelBody.innerHTML, /edit-history-row card/);
    assert.equal(panelBody.innerHTML.includes('edit-history-row undefined'), false);
});

test('header-controls survivors: hc-state resetSettings return copy & hc-ui UI export', () => {
    let saved = 0;
    const ctx = vm.createContext({
        console: { warn() {}, log() {}, error() {} },
        Object, Array, String, Number, Boolean,
        config: { headerControls: {} },
        saveConfig: () => { saved += 1; },
        document: {
            getElementById: () => null,
            querySelectorAll: () => [],
            addEventListener: () => {},
        },
        EveOS: {
            HeaderControls: {
                createUiFormHelpers: () => ({
                    fillForm() {},
                    readForm: () => ({ settings: {}, mode: 'greeting' }),
                    updatePreview() {},
                }),
            },
        },
    });
    ctx.window = ctx;
    runRel(ctx, 'js/modules/features/header-controls/hc-state.js');
    runRel(ctx, 'js/modules/features/header-controls/hc-ui.js');

    // hc-state.js:72 -> resetSettings returns fresh copy of config.headerControls
    const reset = ctx.EveOS.HeaderControls.State.resetSettings();
    assert.ok(reset && typeof reset === 'object');
    assert.equal(saved, 1);
    const key0 = Object.keys(reset)[0];
    const origVal = ctx.config.headerControls[key0];
    reset[key0] = '__mutated__';
    assert.equal(ctx.config.headerControls[key0], origVal);

    // hc-ui.js:204 -> window.EveOS.HeaderControls.UI exported with modal methods
    assert.equal(typeof ctx.EveOS.HeaderControls.UI?.openHeaderControlsModal, 'function');
    assert.equal(typeof ctx.EveOS.HeaderControls.UI?.closeHeaderControlsModal, 'function');
});

test('quick-pins survivors: core.loaded, runtime.activationLoaded & ns.ready', () => {
    const ctx = vm.createContext({
        console: { warn() {}, log() {}, error() {} },
        Object, Array, Set, Map, String, Number, Boolean, Date, JSON,
        addEventListener: () => {},
        document: {
            getElementById: () => null,
            querySelector: () => null,
            querySelectorAll: () => [],
            addEventListener: () => {},
        },
        eveState: { config: { activeWorkspace: 'main', workspaces: [{ id: 'main' }] }, links: [], quickPins: [], bookmarkFolders: {} },
    });
    ctx.window = ctx;
    const dir = path.join(ROOT, 'js/config/manifest/scripts.parts');
    const text = fs.readdirSync(dir).map((n) => fs.readFileSync(path.join(dir, n), 'utf8')).join('\n');
    const files = [...new Set(text.match(/features\/quick-pins\/[^?'"]*/g) || [])].map((r) => 'js/modules/' + r);
    files.forEach((rel) => runRel(ctx, rel));

    assert.equal(ctx.EveQuickPins._core.loaded, true);
    assert.equal(ctx.EveQuickPins._main.activationLoaded, true);
    assert.equal(ctx.EveQuickPins.ready, true);
});

test('sources survivors: provider-url identity dedupe, null container guard & window.searchLinkName', () => {
    const toasts = [];
    let container = null;
    const ctx = vm.createContext({
        console: { warn() {}, log() {}, error() {} },
        Object, Array, Set, Map, String, Number, Boolean, RegExp, Promise,
        setInterval: () => 1,
        clearInterval: () => {},
        showToast: (m, t) => toasts.push([m, t]),
        document: {
            getElementById: (id) => (id === 'link-sources-container' ? container : null),
        },
    });
    ctx.window = ctx;
    runRel(ctx, 'js/modules/features/sources/source-manager.js');

    // source-manager.js:212 -> window.searchLinkName exported
    assert.equal(typeof ctx.searchLinkName, 'function');

    // source-manager.js:164 -> null container returns cleanly without throwing
    assert.doesNotThrow(() => ctx.renderSourcesList());

    // source-manager.js:27 -> different providers with identical URL keep distinct provider-url identities
    container = { innerHTML: '' };
    assert.equal(ctx.addSource({ source: 'anilist', url: 'https://shared.test/item', title: 'Item' }), true);
    assert.equal(ctx.addSource({ source: 'jikan', url: 'https://shared.test/item', title: 'Item' }), true);
    assert.equal(ctx.addSource({ source: 'anilist', url: 'https://shared.test/item', title: 'Item' }), false);
    assert.equal(ctx.tempSources.length, 2);
    assert.match(container.innerHTML, /anilist/);
    assert.match(container.innerHTML, /jikan/);
});
