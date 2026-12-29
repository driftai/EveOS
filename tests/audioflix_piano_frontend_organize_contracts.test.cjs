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

test('AudioFlix piano frontend & organizer handle offline preview, live sync, transport actions, focus cycling, save/remove, and queue preview', async () => {
    const ls = new Map();
    const idb = new Map();
    const posted = [];
    const portRequests = [];
    const portCommands = [];
    const winListeners = Object.create(null);
    const sampleSongs = [
        { id: 's1', title: 'Nocturne Op 9', artist: 'Chopin', kind: 'song', updated_at: 300, source: 'musescore',
          identifiers: { genre: ['Classical'], tags: ['night'], custom: { piano_folders_v1: ['Concert'], piano_groups_v1: ['Master'], piano_playback_v1: { route: 'internal' } } },
          automatic_identifiers: { tags: ['slow'], event_count: 300, duration_ms: 210000 } },
        { id: 's2', title: 'Spirited Theme', artist: 'Hisaishi', kind: 'recording', updated_at: 400, source: 'local',
          identifiers: { genre: ['Anime'], tags: ['favorite'], custom: { piano_folders_v1: ['Studio'], piano_groups_v1: ['OST'], piano_playback_v1: { route: 'target' } } },
          automatic_identifiers: { tags: ['fast'], event_count: 500, duration_ms: 190000 } },
    ];

    const host = makeEl('div');
    const panel = makeEl('section'); panel.setAttribute('data-audioflix-piano', '1');
    panel.dataset.pianoView = 'frontend'; panel.dataset.running = 'false';
    const canvas = makeEl('div'); canvas.setAttribute('data-piano-frontend', '1');
    const frameWin = { postMessage: (msg, to) => posted.push({ msg, to }) };
    const frame = makeEl('iframe'); frame.setAttribute('data-piano-frame', '1');
    frame.setAttribute('src', 'http://127.0.0.1:8771/'); frame.contentWindow = frameWin;
    panel.append(canvas, frame); host.append(panel);

    const win = {
        IDBStore: { get: async (k) => idb.get(k) ?? null, set: async (k, v) => { idb.set(k, v); return true; } },
        EveAudioflixPianoFrontendPorts: {
            ready: true,
            matches: (song, q) => !q || `${song.title} ${song.artist}`.toLowerCase().includes(q.toLowerCase()),
            sortSongs: (items, mode) => (mode === 'az' ? items.sort((a, b) => a.title.localeCompare(b.title)) : items),
            decorateSongs(target) {
                for (const row of target.querySelectorAll('.piano-frontend-song')) {
                    const d = makeEl('div'); d.className = 'piano-pxp-song-details'; row.appendChild(d);
                }
            },
            ensureFilters() { return false; },
            snapshot: () => ({ progress: { status: 'playing' }, media: { current: { id: 's1' } } }),
            request: async (action, payload) => { portRequests.push({ action, payload }); return { ok: true }; },
            command: (action, payload) => { portCommands.push({ action, payload }); return true; },
        },
        addEventListener(type, fn) { (winListeners[type] = winListeners[type] || []).push(fn); },
    };
    const ctx = vm.createContext({
        window: win,
        document: { createElement: (tag) => makeEl(tag) },
        location: { href: 'http://127.0.0.1:8765/EveOS.html' },
        localStorage: { getItem: (k) => ls.get(k) ?? null, setItem: (k, v) => ls.set(k, String(v)) },
        MutationObserver: function FakeMO() { this.observe = () => {}; },
        Event: function FakeEv(t) { this.type = t; },
        URL, Map, Set, Date,
        setTimeout: () => 1, clearTimeout() {},
        fetch: async (url) => ({
            ok: true, status: 200,
            json: async () => (url.includes('/api/status') ? { status: 'ready' } : { songs: sampleSongs, authoritative: true }),
        }),
        console: { log() {}, warn() {}, error() {} },
    });

    loadScript(ctx, `${AF}/audioflix.piano.frontend.taxonomy.js`);
    loadScript(ctx, `${AF}/audioflix.piano.frontend.js`);
    loadScript(ctx, `${AF}/audioflix.piano.frontend.organize.js`);

    const front = win.EveAudioflixPianoFrontend;
    const org = win.EveAudioflixPianoFrontendOrganize;
    assert.equal(front.ready, true);
    assert.equal(org.ready, true);

    // 1. Offline mount reads empty preview, then go online -> direct load & bridge ready
    front.mount(host);
    await new Promise((r) => setImmediate(r));
    panel.dataset.running = 'true';
    front.sync(host);
    const emitMsg = (data) => winListeners.message.forEach((fn) => fn({ source: frameWin, origin: 'http://127.0.0.1:8771', data }));
    emitMsg({ type: 'piano:eveos-frontend-ready' });
    const listReq = posted.findLast((p) => p.msg.action === 'list');
    assert.ok(listReq);
    emitMsg({ type: 'piano:eveos-frontend-response', id: listReq.msg.id, songs: sampleSongs, authoritative: true });
    assert.equal(front.getSongs().length, 2);
    assert.ok(idb.has('eveos_piano_library_preview_v1'));

    // 2. Transport actions (play, pause, stop-song, refresh) + setSongFavorite + search/sort
    assert.equal(front.setSongFavorite('s1', true), true);
    const playBtn = makeEl('button'); playBtn.dataset.afAction = 'piano-frontend-play'; playBtn.dataset.songId = 's2';
    assert.equal(front.handleAction(playBtn), true);
    const playReq = posted.findLast((p) => p.msg.action === 'play');
    assert.equal(playReq.msg.songId, 's2');
    emitMsg({ type: 'piano:eveos-frontend-response', id: playReq.msg.id });
    assert.equal(front.pendingCount() >= 0, true);
    const stopBtn = makeEl('button'); stopBtn.dataset.afAction = 'piano-frontend-stop-song'; stopBtn.dataset.songId = 's1';
    assert.equal(front.handleAction(stopBtn), true);

    // 3. Organizer focus cycling (neutral -> include -> exclude -> neutral), route filter, adaptive classifiers
    org.cycleFocus('folder', 'Concert');
    assert.equal(org.focusState('folder', 'Concert'), 1);
    assert.equal(front.getVisibleSongs().length, 1);
    org.cycleFocus('folder', 'Concert');
    assert.equal(org.focusState('folder', 'Concert'), -1);
    assert.equal(front.getVisibleSongs().length, 1);
    assert.equal(front.getVisibleSongs()[0].id, 's2');
    org.cycleFocus('folder', 'Concert');
    assert.equal(org.focusState('folder', 'Concert'), 0);
    assert.deepEqual(Array.from(org.adaptiveClassifierSets().custom), ['Anime', 'Classical']);

    // 4. Organizer panels, queue preview/confirm, saveOrganization & removeAssignment
    const groupsBtn = canvas.querySelector('[data-pfo-action="groups"]');
    groupsBtn.click();
    const routeSel = canvas.querySelector('[data-pfo-route-filter]');
    routeSel.value = 'internal';
    routeSel.dispatch('change');
    assert.equal(front.getVisibleSongs().length, 1);
    canvas.querySelector('[data-pfo-action="queue-preview"]').click();
    canvas.querySelector('[data-pfo-action="queue-confirm"]').click();
    assert.ok(portCommands.some((c) => c.action === 'queue:add-many'));

    canvas.querySelector('[data-pfo-action="organize"]').click();
    const songSel = canvas.querySelector('[data-pfo-song]'); songSel.value = 's1';
    canvas.querySelector('[data-pfo-folder-input]').value = 'Encore';
    canvas.querySelector('[data-pfo-action="save"]').click();
    await new Promise((r) => setImmediate(r));
    assert.ok(portRequests.some((r) => r.action === 'song:update' && r.payload.folders.includes('Encore')));

    const rmChip = canvas.querySelector('[data-pfo-action="remove-assignment"]');
    if (rmChip) rmChip.click();
    await new Promise((r) => setImmediate(r));
    assert.ok(portRequests.length >= 2);
});
