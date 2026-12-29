import test from 'node:test';
import assert from 'node:assert/strict';
import miniDom from './helpers/mini_dom_harness.cjs';

const { makeMiniEl: makeEl } = miniDom;

test('Piano web player_queue mounts workspace queue, manages playback lifecycle, reorders, duplicates, loops, and advances', async () => {
    const ls = new Map();
    const events = [];
    const ownerCalls = [];
    const songs = [
        { id: '101', title: 'Clair de Lune', artist: 'Debussy', source: 'Sheet' },
        { id: '102', title: 'Canon in D', artist: 'Pachelbel', performance: [{ t: 0, k: 'C4' }] },
        { id: '103', title: 'Gymnopedie', artist: 'Satie', source: 'Sheet' },
    ];

    const workspace = makeEl('section'); workspace.setAttribute('class', 'sheet-workspace');
    const staging = makeEl('div'); staging.setAttribute('class', 'sheet-workspace-staging');
    workspace.append(staging);
    const head = makeEl('head');
    const byId = Object.create(null);
    for (const id of ['libraryList', 'titleInput', 'playBtn', 'pauseBtn', 'stopBtn', 'statusText', 'statusChip', 'refreshLibraryBtn']) {
        byId[id] = makeEl('div', id);
    }
    for (const s of songs) {
        const card = makeEl('div');
        const title = makeEl('span'); title.setAttribute('class', 'result-title'); title.textContent = s.title;
        const actions = makeEl('div'); actions.setAttribute('class', 'result-actions');
        const loadBtn = makeEl('button'); loadBtn.textContent = 'Load';
        actions.append(loadBtn); card.append(title, actions); byId.libraryList.append(card);
    }

    const savedGlobals = {
        window: globalThis.window, document: globalThis.document, localStorage: globalThis.localStorage,
        MutationObserver: globalThis.MutationObserver, CustomEvent: globalThis.CustomEvent, fetch: globalThis.fetch,
        setInterval: globalThis.setInterval,
    };

    try {
        globalThis.setInterval = () => 1;
        globalThis.localStorage = { getItem: (k) => ls.get(k) ?? null, setItem: (k, v) => ls.set(k, String(v)) };
        globalThis.CustomEvent = function FakeCE(type, init) { this.type = type; this.detail = init?.detail; };
        globalThis.MutationObserver = function FakeMO() { this.observe = () => {}; };
        globalThis.document = {
            readyState: 'complete',
            visibilityState: 'visible',
            head,
            createElement: (tag) => makeEl(tag),
            getElementById: (id) => byId[id] || head.children.find((c) => c.id === id) || null,
            querySelector: (sel) => (sel === '.sheet-workspace' ? workspace : workspace.querySelector(sel)),
            addEventListener() {},
            removeEventListener() {},
        };
        globalThis.window = {
            scrollY: 0,
            addEventListener() {},
            dispatchEvent: (ev) => events.push(ev),
            PianoPlaybackOwner: {
                playSong: async (song, opts) => {
                    ownerCalls.push({ kind: 'play', id: song.id, opts });
                    byId.titleInput.value = `${song.title} — ${song.artist}`;
                },
                stop: async () => { ownerCalls.push({ kind: 'stop' }); },
                status: () => ({ status: 'complete' }),
            },
        };
        globalThis.fetch = async (url) => ({
            ok: true, status: 200,
            json: async () => {
                if (String(url).includes('/api/songs')) return { ok: true, songs };
                if (String(url).includes('/api/player-queue')) return { ok: true, active: false, items: [], cursor: 0, mode: 'ordered', loop: false };
                return { ok: true, state: 'idle' };
            },
        });

        const { installPlayerQueue } = await import('../tools/Piano-Auto-Player/web/player_queue.js');
        const q = await installPlayerQueue();
        assert.ok(q && globalThis.window.PianoPlayerQueue === q);
        assert.ok(workspace.querySelector('.sheet-workspace-queue'));

        assert.equal(await q.addSongs(songs, { replace: true }), 3);
        assert.equal(q.hasSong('101'), true);
        assert.equal(q.getSongPosition('102'), 1);
        q.setMode('manual');
        const firstId = q.getState().items[0].queueId;
        const thirdId = q.getState().items[2].queueId;
        assert.equal(q.duplicateQueueIdAfter(firstId), true);
        assert.equal(q.getState().items.length, 4);
        assert.equal(q.reorderQueueId(thirdId, firstId, false), true);

        q.setMode('ordered');
        q.setLoop(true);
        assert.equal(await q.playQueue(), true);
        assert.ok(ownerCalls.some((c) => c.kind === 'play'));
        assert.equal(await q.next(), true);
        assert.equal(await q.previous(), true);
        assert.equal(await q.advanceAfterComplete(), true);
        await q.stopQueue();
        assert.ok(ownerCalls.some((c) => c.kind === 'stop'));

        assert.equal(await q.playSongNow('103'), true);
        assert.equal(q.removeSong('101') >= 1, true);
        q.shuffleRemaining();
        q.clearQueue();
        assert.equal(q.getState().items.length, 0);
        assert.ok(events.some((e) => e.type === 'piano:player-queue-ready'));
    } finally {
        Object.assign(globalThis, savedGlobals);
    }
});
