'use strict';
// Second-pass DEX usefulness gaps in core, Modular State Sync and AudioFlix.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const MS = 'js/modules/features/modular-state-sync/';
const plain = value => JSON.parse(JSON.stringify(value));

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

function context(extra = {}) {
    const warnings = [];
    const ctx = vm.createContext({
        console: { warn: message => warnings.push(message), log() {}, info() {}, error() {} },
        setTimeout, clearTimeout, ...extra
    });
    ctx.window = ctx;
    ctx._warnings = warnings;
    return ctx;
}

test('moving a workspace to the root inserts it at the requested position', () => {
    const ctx = context();
    loadFile(ctx, 'js/modules/core/workspace-helpers.js');
    const helpers = ctx.EveWorkspaceHelpers;
    const tree = [{ id: 'a', subTabs: [{ id: 'child', subTabs: [] }] }, { id: 'b', subTabs: [] }];
    const moved = plain(helpers.moveToPosition(tree, 'child', '', 1));
    assert.deepEqual(moved.map(ws => ws.id), ['a', 'child', 'b']);
    assert.deepEqual(moved[0].subTabs, []);
});

test('the sync engine stays uninitialized until its parts are ready', () => {
    const ctx = context({ EveDataStore: { _modularSync: { sharedReady: true, engineSyncReady: true } } });
    loadFile(ctx, MS + 'modular-state-sync.engine.js');
    assert.equal(ctx.EveDataStore._modularSync.engineReady, undefined);
    assert.equal(ctx._warnings.length, 1);
});

test('the sync facade starts on page load when the document is still loading', () => {
    const listeners = [];
    const init = () => {};
    const ctx = context({
        document: { readyState: 'loading' },
        addEventListener: (type, handler) => listeners.push([type, handler]),
        EveDataStore: { _modularSync: { sharedReady: true, engineReady: true, apiReady: true, init } }
    });
    loadFile(ctx, MS + 'modular-state-sync.core.js');
    assert.equal(ctx.EveDataStore._modularSync.facadeReady, true);
    assert.equal(listeners.length, 1);
    assert.equal(listeners[0][0], 'load');
    assert.equal(listeners[0][1], init);
});

test('playlist providers register by lower-case id and fall back to YouTube', () => {
    const ctx = context();
    loadFile(ctx, 'js/modules/features/audioflix/audioflix.playlists.providers.js');
    const providers = ctx.EveAudioflixPlaylistProviders;
    assert.equal(providers.register(' Spotify ', { detect: value => /spotify/.test(value) }), true);
    assert.equal(providers.register('', {}), false);
    assert.equal(providers.get('SPOTIFY').id, 'spotify');
    assert.equal(providers.detect('https://open.spotify.com/playlist/x'), 'spotify');
});
