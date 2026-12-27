'use strict';

const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const read = (relative) => fs.readFileSync(path.join(ROOT, relative), 'utf8');

const client = read('js/modules/features/world-book/world-book.notes.client.js');
const workspace = read('js/modules/features/world-book/world-book.notes.workspace.js');
const css = read('js/modules/features/world-book/world-book.notes.workspace.css');

function loadWorldBook(file, globals = {}) {
    const filename = path.join(ROOT, 'js/modules/features/world-book', file);
    const window = { setTimeout, clearTimeout, ...globals };
    window.window = window;
    vm.runInNewContext(fs.readFileSync(filename, 'utf8'), window, { filename });
    return window.EveWorldBook;
}

test('Notes ignores a conflicting stop during startup and accepts it after startup finishes', async () => {
    const requests = [];
    const { notesClient } = loadWorldBook('world-book.notes.client.js', {
        AbortController, CustomEvent, dispatchEvent() {},
        EveOSLocalControl: { ensure: async () => ({ baseUrl: 'https://controller.invalid' }) },
        async fetch(url, options) {
            const route = new URL(url).pathname;
            requests.push([options.method, route]);
            return { ok: true, json: async () => ({ ok: true, running: route.endsWith('/start') }) };
        }
    });
    const [started, blocked] = await Promise.all([notesClient.start(), notesClient.stop()]);
    assert.equal(blocked.busy, true);
    assert.equal(blocked.serverState, 'starting');
    assert.equal(started.running, true);
    assert.equal(notesClient.state.busy, false);
    assert.deepEqual(requests, [['POST', '/api/notes-service/start']]);
    assert.equal((await notesClient.stop()).running, false);
    assert.deepEqual(requests[1], ['POST', '/api/notes-service/stop']);
    assert.equal(notesClient.state.busy, false);
});

test('offline mode disables server actions accessibly and keeps the scratchpad available', () => {
    const { offline } = loadWorldBook('world-book.offline.js');
    const button = () => ({ disabled: false, setAttribute(name, value) { this[name] = value; } });
    const server = [button(), button()];
    const scratchpad = button();
    const overlay = { querySelectorAll: selector =>
        selector === '[data-world-book-needs-server]' ? server : [...server, scratchpad] };
    for (const running of [false, true]) {
        offline.setServerState(overlay, running);
        for (const action of server) {
            assert.equal(action.disabled, !running);
            assert.equal(action['aria-disabled'], String(!running));
        }
        assert.equal(scratchpad.disabled, false);
        assert.equal(scratchpad['aria-disabled'], undefined);
    }
});

test('Notes API health checks are single-flight and reused across nearby workspace requests', () => {
    assert.match(client, /const HEALTH_TTL_MS = 10000/);
    assert.match(client, /let healthPromise = null/);
    assert.match(client, /function healthIsFresh\(\)/);
    assert.match(client, /if \(!force && healthIsFresh\(\)\)/);
    assert.match(client, /if \(healthPromise\) return healthPromise/);
    assert.match(client, /lastHealthyAt = Date\.now\(\)/);
    assert.match(client, /const payload = await fetchJson\(`\$\{service\}\$\{path\}`[\s\S]*?lastHealthyAt = Date\.now\(\);\s*if \(!state\.running\) \{\s*markHealthy\(payload\)/);
});

test('Notepad files and Spatial Notes keep visible feedback and directly bind critical controls', () => {
    assert.match(workspace, /data-eve-notes-status-toast/);
    assert.match(workspace, /if \(!path\) \{ status\('Enter a \.txt, \.md, or folder path first\.', 'error'\); input\?\.focus\?\.\(\); return; \}/);
    assert.match(workspace, /data-eve-notes-track-path.*keydown.*event\.key === 'Enter'.*trackPath\(\)/);
    assert.match(workspace, /function bindCriticalControls\(\)/);
    assert.match(workspace, /direct\('\[data-eve-notes-track\]', trackPath\)/);
    assert.match(workspace, /button\.addEventListener\('click', event => \{[^\n]*void handler\(event\)/);
    assert.match(workspace, /querySelectorAll\('\[data-eve-notes-create\]'\)/);
    assert.match(workspace, /button\.addEventListener\('click'/);
    assert.match(workspace, /event\.stopPropagation\(\)/);
});

test('Tracking preserves the newly returned root instead of racing a stale workspace selection', () => {
    assert.match(workspace, /rootId = String\(payload\.root\?\.id \|\| ''\)/);
    assert.match(workspace, /write\(ROOT_KEYS\.files, rootId\)/);
    assert.match(workspace, /refreshWorkspace\(\{ force: true, preferredRootId: rootId, preserve: true \}\)/);
    assert.match(workspace, /function normalizeTrackedPath\(value\)/);
});

test('Workspace metadata refreshes are coalesced during repeated activation', () => {
    assert.match(workspace, /const WORKSPACE_REFRESH_TTL_MS = 2500/);
    assert.match(workspace, /let workspaceRefreshPromise = null/);
    assert.match(workspace, /if \(!force && workspaceRefreshPromise\) return workspaceRefreshPromise/);
    assert.match(workspace, /Date\.now\(\) - lastWorkspaceAt/);
});

test('Notes workspace remains usable in the narrow embedded panel', () => {
    assert.match(css, /grid-template-columns: repeat\(3, minmax\(0, 1fr\)\)/);
    assert.match(css, /\.eve-notes-trackbar \{[\s\S]*grid-template-columns: minmax\(0, 1fr\) auto/);
    assert.match(css, /\.eve-notes-browser \{[\s\S]*min-height: 540px/);
    assert.match(css, /\.eve-notes-status-toast/);
    assert.match(css, /overflow: auto/);
});
