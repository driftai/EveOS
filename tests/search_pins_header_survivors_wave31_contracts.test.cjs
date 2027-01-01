'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function runFileInVm(relPath, extraGlobals = {}) {
    const abs = path.join(ROOT, relPath);
    const code = fs.readFileSync(abs, 'utf8');
    const win = extraGlobals.window || {};
    const ctx = vm.createContext({
        console,
        setTimeout,
        clearTimeout,
        URL,
        TextEncoder,
        TextDecoder,
        ...extraGlobals,
        window: win
    });
    ctx.globalThis = ctx;
    vm.runInContext(code, ctx, { filename: abs });
    return { ctx, win };
}

test('cold-start namespace bootstrap contracts for constellation covers and search-advanced UI modules', () => {
    // 1. constellation-map.covers.js:L1 — fresh window without EveConstellationMap must bootstrap cleanly
    const covers = runFileInVm('js/modules/features/constellation-map/constellation-map.covers.js', { window: {} });
    assert.ok(covers.win.EveConstellationMap && typeof covers.win.EveConstellationMap === 'object');
    assert.ok(covers.win.EveConstellationMap._shared && typeof covers.win.EveConstellationMap._shared === 'object');

    // 2. sa-ui.results.js:L1 — fresh window without EveOS must bootstrap EveOS.SearchAdvanced.Modules
    const results = runFileInVm('js/modules/features/search-advanced/sa-ui.results.js', { window: {} });
    assert.equal(typeof results.win.EveOS.SearchAdvanced.Modules.createUiResultHelpers, 'function');
    const domNodes = { esResults: { innerHTML: '' } };
    const metaMsgs = [];
    const rHelpers = results.win.EveOS.SearchAdvanced.Modules.createUiResultHelpers({
        byId: (id) => domNodes[id] || null,
        setMeta: (msg) => metaMsgs.push(msg)
    });
    rHelpers.renderResults({ items: [{ title: 'A & B', link: 'https://example.test', snippet: '<tag>' }] });
    assert.match(domNodes.esResults.innerHTML, /A &amp; B/);
    assert.match(domNodes.esResults.innerHTML, /&lt;tag&gt;/);
    assert.equal(metaMsgs.length, 1);

    // 3. sa-ui.commands.js:L2 — window.EveOS present but SearchAdvanced missing must bootstrap SearchAdvanced
    const cmds = runFileInVm('js/modules/features/search-advanced/sa-ui.commands.js', {
        window: { EveOS: {} }
    });
    assert.equal(typeof cmds.win.EveOS.SearchAdvanced.UICommands.create, 'function');

    // 4. sa-ui.helpers.js:L3 — window.EveOS.SearchAdvanced present but Modules missing must bootstrap Modules
    const helpers = runFileInVm('js/modules/features/search-advanced/sa-ui.helpers.js', {
        window: { EveOS: { SearchAdvanced: {} } }
    });
    assert.equal(typeof helpers.win.EveOS.SearchAdvanced.Modules.createUiHelpers, 'function');
    assert.deepEqual(Object.keys(helpers.win.EveOS.SearchAdvanced.Modules.createUiHelpers({})), []);
});

test('header-controls resetSettings returns cloned defaults and quick-pins guards enforce idempotency', () => {
    // 5. hc-state.js:L72 — resetSettings must return a cloned copy of defaults when config is defined
    let saved = 0;
    const cfg = { headerControls: { showDate: false, fontSize: 90, morningMessage: 'Custom' } };
    const hc = runFileInVm('js/modules/features/header-controls/hc-state.js', {
        window: {},
        config: cfg,
        saveConfig: () => { saved += 1; }
    });
    const stateApi = hc.win.EveOS.HeaderControls.State;
    const resetResult = stateApi.resetSettings();
    assert.ok(resetResult && typeof resetResult === 'object', 'resetSettings must return normalized settings object');
    assert.equal(resetResult.showDate, true);
    assert.equal(resetResult.fontSize, 56);
    assert.notEqual(resetResult, cfg.headerControls, 'resetSettings must return a defensive clone');
    assert.equal(saved, 1);

    // 6. quick-pins.core.js:L7 — when ns.ready is already true, reloading must not overwrite/attach exports
    const sentinel = () => ['keep'];
    const qpCore = runFileInVm('js/modules/features/quick-pins/quick-pins.core.js', {
        window: { EveQuickPins: { ready: true, _core: { getPins: sentinel } } }
    });
    assert.equal(qpCore.win.EveQuickPins.getPins, undefined, 'ns.ready guard must prevent re-binding exports');

    // 7. quick-pins.main.presentation.js:L72 — marks runtime.presentationLoaded = true and resists re-init
    const qpPres = runFileInVm('js/modules/features/quick-pins/quick-pins.main.presentation.js', {
        window: {
            EveQuickPins: {
                _core: {
                    getLinkById: () => ({ title: 'Pinned Note', icon: '*' }),
                    getTargetContext: () => ({ workspaceId: 'main', categoryName: 'Docs', folderId: '' }),
                    getFolderApi: () => ({}),
                    normalizeTargetVisibilityScopeType: (s) => s || 'tab'
                }
            }
        }
    });
    assert.equal(qpPres.win.EveQuickPins._main.presentationLoaded, true);
    assert.equal(qpPres.win.EveQuickPins._main.getPinLabel({ targetType: 'bookmark', targetId: '1' }), 'Pinned Note');
    // Reload with broken _core; presentationLoaded guard must keep original getPinLabel intact
    const origGetPinLabel = qpPres.win.EveQuickPins._main.getPinLabel;
    qpPres.win.EveQuickPins._core = { getTargetContext: () => { throw new Error('must not rebind'); } };
    const presPath = path.join(ROOT, 'js/modules/features/quick-pins/quick-pins.main.presentation.js');
    vm.runInContext(fs.readFileSync(presPath, 'utf8'), qpPres.ctx, { filename: presPath });
    assert.equal(qpPres.win.EveQuickPins._main.getPinLabel, origGetPinLabel);
});
