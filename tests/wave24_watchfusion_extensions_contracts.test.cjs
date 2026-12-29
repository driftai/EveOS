'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const ROOT = path.resolve(__dirname, '..');

function runRel(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('watchfusion survivors: bootstrap ready flag & EveWatchFusionReload.install export', () => {
    const ctx = vm.createContext({
        console: { warn() {}, log() {}, error() {} },
        Object, Array, Set, Map, String, Number, Boolean, Promise,
        addEventListener: () => {},
        setTimeout: () => 1,
        clearTimeout: () => {},
        document: {
            head: { appendChild: () => {} },
            body: { appendChild: () => {} },
            getElementById: () => null,
            querySelector: () => null,
            querySelectorAll: () => [],
            addEventListener: () => {},
            createElement: (tag) => makeMiniEl(tag),
        },
        EveWatchFusion: { refresh: async () => ({}) },
    });
    ctx.window = ctx;

    runRel(ctx, 'js/modules/features/watchfusion/watchfusion.bootstrap.js');
    assert.equal(ctx.__eveWatchFusionBootstrapReady, true);

    runRel(ctx, 'js/modules/features/watchfusion/watchfusion.reload.js');
    assert.equal(typeof ctx.EveWatchFusionReload?.install, 'function');
    assert.equal(ctx.EveWatchFusionReload.ready, true);
});

test('tools/extensions assemble.cjs survivor: rejects module source escaping EveOS root', () => {
    const { plan } = require('../tools/extensions/assemble.cjs');
    const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'eveos-ext-assemble-'));
    try {
        const extDir = path.join(tmpRoot, 'extension');
        fs.mkdirSync(extDir, { recursive: true });
        fs.writeFileSync(path.join(extDir, 'manifest.base.json'), JSON.stringify({ manifest_version: 3, name: 'Test', version: '1.0' }));
        fs.writeFileSync(path.join(extDir, 'modules.json'), JSON.stringify({
            modules: [{ id: 'escape-mod', source: '../outside-eveos' }],
        }));
        assert.throws(() => plan(tmpRoot), /Module source must be inside EveOS/);
    } finally {
        fs.rmSync(tmpRoot, { recursive: true, force: true });
    }
});
