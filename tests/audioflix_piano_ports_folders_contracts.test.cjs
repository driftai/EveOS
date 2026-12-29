'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const AF = 'js/modules/features/audioflix';
const { makeMiniEl: makeEl } = require('./helpers/mini_dom_harness.cjs');

function loadScript(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('AudioFlix piano frontend ports and v9d folder-manager filter, sort, decorate, queue, and edit scopes', async () => {
    const posted = [];
    const winListeners = Object.create(null);
    const docListeners = Object.create(null);
    const repaints = [];
    const libraryRequests = [];
    const focusCycles = [];
    const settingsOpened = [];
    const songs = [
        { id: '1', title: 'Moonlight Sonata', artist: 'Beethoven', updatedAt: 100, kind: 'sheet',
          source: 'https://www.musescore.com/s1',
          identifiers: { author: 'L. Beethoven', genre: ['Classical'], tags: ['favorite', 'night'], custom: { piano_folders_v1: ['Recital'], piano_groups_v1: ['Favorites'] }, personal_rating: 5 },
          automatic_identifiers: { source_host: 'musescore.com', kind: 'sheet', tags: ['slow-tempo'], duration_ms: 300000, event_count: 420, conversion_rating: 4.8 } },
        { id: '2', title: 'River Flows', artist: 'Yiruma', updatedAt: 200, kind: 'recording',
          source: 'local',
          identifiers: { genre: ['Modern'], tags: ['calm'], custom: { piano_folders_v1: ['Study'], piano_groups_v1: [] }, personal_rating: 4.0 },
          automatic_identifiers: { source_host: 'local', kind: 'performance', tags: ['modern-auto'], duration_ms: 180000, event_count: 250, conversion_rating: 4.2 } },
    ];

    const host = makeEl('div');
    const panel = makeEl('section');
    panel.setAttribute('data-audioflix-piano', '1');
    panel.dataset.pianoView = 'frontend';
    panel.dataset.running = 'true';
    const canvas = makeEl('div');
    canvas.setAttribute('data-piano-frontend', '1');
    const header = makeEl('div'); header.className = 'piano-frontend-header';
    const libHead = makeEl('div'); libHead.className = 'piano-frontend-library-head';
    const sortSel = makeEl('select'); sortSel.setAttribute('data-pf-sort', '1');
    const actionsBar = makeEl('div'); actionsBar.className = 'piano-pfo-actions';
    const orgBtn = makeEl('button'); orgBtn.setAttribute('data-pfo-action', 'organize');
    actionsBar.appendChild(orgBtn);
    const libScopes = makeEl('div'); libScopes.className = 'piano-pfo-library-scopes';
    const manager = makeEl('div'); manager.setAttribute('data-pfo-manager', '1');
    const frameWin = { postMessage: (msg, dest) => posted.push({ msg, dest }) };
    const frame = makeEl('iframe'); frame.setAttribute('data-piano-frame', '1'); frame.setAttribute('src', 'http://127.0.0.1:8788/'); frame.contentWindow = frameWin;
    canvas.append(header, actionsBar, libScopes, manager, libHead, sortSel);
    host.append(panel, canvas, frame);

    const front = {
        ready: true,
        bridgeReady: () => true,
        serviceOrigin: () => 'http://127.0.0.1:8788',
        getSongs: () => songs,
        repaint: () => repaints.push(1),
        requestLibrary: () => libraryRequests.push(1),
        syncControls() {},
        syncPlayback() {},
        mount() {},
        sync() {},
        handleAction: () => false,
        refresh() {},
    };
    const organizer = {
        ready: true,
        focusState: (_k, label) => (label === 'slow-tempo' ? 1 : 0),
        cycleFocus: (k, v) => focusCycles.push({ k, v }),
    };
    const win = {
        EveAudioflixPianoFrontend: front,
        EveAudioflixPianoFrontendOrganize: organizer,
        EveAudioflixPianoFrontendSettings: { open: (id, tab) => settingsOpened.push({ id, tab }) },
        EveAudioflixPianoUi: {
            engineChoice: () => ({ selected: 'server', available: true, attached: false, message: 'Server ready' }),
            chooseEngine: () => ({ ok: true, message: 'ok' }),
        },
        confirm: () => true,
        addEventListener(type, fn) { (winListeners[type] = winListeners[type] || []).push(fn); },
    };
    const doc = {
        activeElement: null,
        createElement: (tag) => makeEl(tag),
        addEventListener(type, fn) { (docListeners[type] = docListeners[type] || []).push(fn); },
    };
    const ctx = vm.createContext({
        window: win,
        document: doc,
        URL,
        Map,
        Set,
        Date,
        setTimeout: () => 1,
        clearTimeout() {},
        console: { log() {}, warn() {}, error() {} },
    });

    loadScript(ctx, `${AF}/audioflix.piano.frontend.taxonomy.js`);
    loadScript(ctx, `${AF}/audioflix.piano.frontend.ports.js`);
    loadScript(ctx, `${AF}/audioflix.piano.v9d.folder-manager.js`);

    const ports = win.EveAudioflixPianoFrontendPorts;
    const folders = win.EveAudioflixPianoV9DFolders;
    assert.equal(ports.ready, true);
    assert.equal(folders.ready, true);

    // Mount both ports and folder manager onto host
    front.mount(host);
    front.sync(host);
    assert.ok(posted.some((p) => p.msg.action === 'controls:get'));
    assert.ok(posted.some((p) => p.msg.action === 'queue:get'));

    // Subscribe + process incoming port update & response messages
    const snapshots = [];
    const unsub = ports.subscribe((snap) => snapshots.push(snap));
    const emitMsg = (data) => winListeners.message.forEach((fn) => fn({ source: frameWin, origin: 'http://127.0.0.1:8788', data }));
    emitMsg({
        type: 'piano:eveos-port-update',
        controls: { internal: false, target: { value: 'w1' }, targets: [{ value: 'w1', label: 'Win 1' }], layout: { value: '88' }, layouts: [{ value: '88', label: '88-key' }], sound: { value: 'grand' }, sounds: [{ value: 'grand', label: 'Grand' }] },
        queue: { mode: 'manual', active: true, currentId: 'q1', cursor: 0, items: [{ queueId: 'q1', songId: '1', label: 'Moonlight Sonata' }, { queueId: 'q2', songId: '2', label: 'River Flows' }] },
        progress: { status: 'playing', total: 420, index: 42, token: 'C4' },
        media: { ok: true },
    });
    assert.equal(ports.snapshot().queue.items.length, 2);

    // matches & sortSongs across scopes and orders
    assert.equal(ports.matches(songs[0], 'beethoven'), true);
    assert.equal(ports.matches(songs[1], 'beethoven'), false);
    for (const order of ['rating', 'conversion', 'longest', 'shortest', 'events', 'az', 'za', 'type', 'updated']) {
        const sorted = ports.sortSongs([...songs], order);
        assert.equal(sorted.length, 2);
    }

    // decorateSongs attaches badges and queue buttons
    const listTarget = makeEl('div');
    for (const s of songs) {
        const row = makeEl('div'); row.className = 'piano-frontend-song'; row.dataset.songId = s.id;
        const info = makeEl('div'); info.className = 'piano-frontend-song-info';
        row.appendChild(info); listTarget.appendChild(row);
    }
    ports.decorateSongs(listTarget, songs, songs);
    assert.equal(listTarget.querySelectorAll('.piano-pxp-add').length, 2);

    // Handle queue actions, filter changes, progress seek, and request/response flow
    for (const act of ['queue-add', 'queue-remove-song', 'queue-duplicate', 'queue-play-item', 'queue-play', 'queue-stop', 'queue-next', 'queue-clear', 'controls-refresh', 'filters-clear']) {
        const btn = makeEl('button');
        btn.dataset.afAction = `piano-frontend-port-${act}`;
        btn.dataset.songId = '1'; btn.dataset.queueId = 'q1';
        assert.equal(front.handleAction(btn), true);
    }
    const seekBtn = canvas.querySelector('[data-pxp-event-seek="10"]');
    seekBtn.click();
    assert.ok(posted.some((p) => p.msg.action === 'progress:seek' && p.msg.eventIndex === 52));
    const internalToggle = canvas.querySelector('[data-pxp-internal]');
    internalToggle.checked = true;
    internalToggle.dispatch('change');
    assert.ok(posted.some((p) => p.msg.action === 'controls:set' && p.msg.field === 'internal' && p.msg.value === true));

    // Folder manager: pure helpers + interactive folder/facet/create/rename/remove/classifier flows
    assert.deepEqual(Array.from(folders.classifierSets(songs).custom), ['Classical', 'Modern']);
    assert.deepEqual(Array.from(folders.classifierSets(songs).auto), ['modern-auto', 'slow-tempo']);
    assert.equal(folders.autoOnly('slow-tempo', songs), true);
    assert.equal(folders.canAddFor(songs[1], 'folder', 'Recital'), true);
    assert.equal(folders.canAddFor(songs[0], 'folder', 'Recital'), false);
    assert.deepEqual(Array.from(folders.payloadFor(songs[1], 'folder', 'Recital', 'add').folders), ['Study', 'Recital']);
    assert.deepEqual(Array.from(folders.swapPayload(songs[0], 'folder', 'Recital', 'Concert').folders), ['Concert']);

    // Click folder scope, open create-scope dialog, pick song, create, and resolve song:update response
    const recitalBtn = manager.querySelector('[data-p9d-action="folder"][data-p9d-value="Recital"]');
    recitalBtn.click();
    const createBtn = manager.querySelector('[data-p9d-action="create-scope"][data-p9d-value="folder"]');
    createBtn.click();
    const newName = manager.querySelector('[data-p9d-new-name]');
    newName.value = 'Encore';
    newName.dispatch('input');
    const choiceSearch = manager.querySelector('[data-p9d-choice-search]');
    choiceSearch.dispatch('focus');
    const pick = manager.querySelector('[data-p9d-action="pick-song"]');
    assert.ok(pick);
    pick.click();
    const confirmCreate = manager.querySelector('[data-p9d-action="create"]');
    confirmCreate.click();
    const updateMsg = posted.findLast((p) => p.msg.action === 'song:update');
    assert.ok(updateMsg);
    emitMsg({ type: 'piano:eveos-frontend-port-response', id: updateMsg.msg.id, ok: true });
    await new Promise((r) => setImmediate(r));
    assert.ok(libraryRequests.length >= 1);

    // Filter classifier chip & edit-scope rename + remove-scope
    const chip = libScopes.querySelector('[data-p9d-action="filter-classifier"]');
    if (chip) chip.click();
    assert.ok(focusCycles.length >= 1);
    const editFolder = manager.querySelector('[data-p9d-action="edit-scope"]');
    editFolder.click();
    const renameInput = manager.querySelector('[data-p9d-rename-name]');
    renameInput.value = 'Showcase';
    manager.querySelector('[data-p9d-action="rename"]').click();
    const renameMsg = posted.findLast((p) => p.msg.action === 'song:update');
    assert.ok(renameMsg);
    emitMsg({ type: 'piano:eveos-frontend-port-response', id: renameMsg.msg.id, ok: true });
    await new Promise((r) => setImmediate(r));

    ports.invalidate('reset');
    unsub();
    assert.equal(ports.snapshot().queue, null);
});
