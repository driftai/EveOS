'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function makeNode(tag = 'div', attrs = {}) {
    const listeners = new Map();
    const classes = new Set((attrs.className || '').split(/\s+/).filter(Boolean));
    const attrMap = new Map(Object.entries(attrs.attrs || {}));
    const node = {
        nodeType: 1, tagName: tag.toUpperCase(), id: attrs.id || '', className: attrs.className || '',
        textContent: attrs.textContent || '', innerHTML: '', hidden: false, disabled: false, title: '',
        scrollTop: 0, scrollLeft: 0, dataset: { ...(attrs.dataset || {}) }, style: {}, children: [],
        parentNode: null, contentWindow: { postMessage() {}, focus() {} }, contentDocument: null,
        classList: {
            add: (...c) => c.forEach((x) => classes.add(x)),
            remove: (...c) => c.forEach((x) => classes.delete(x)),
            toggle: (x, f) => (f === undefined ? (classes.has(x) ? classes.delete(x) : classes.add(x)) : (f ? classes.add(x) : classes.delete(x))),
            contains: (x) => classes.has(x)
        },
        setAttribute: (k, v) => attrMap.set(k, String(v)),
        getAttribute: (k) => attrMap.get(k) ?? null,
        appendChild(ch) { ch.parentNode = node; node.children.push(ch); return ch; },
        addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
        emit(t, e = {}) { for (const fn of listeners.get(t) || []) fn(e); },
        querySelector: (sel) => (attrs.queryMap?.[sel] || null),
        querySelectorAll: (sel) => (attrs.queryAllMap?.[sel] || []),
        closest: (sel) => (attrs.closestMap?.[sel] || null),
        matches: (sel) => Boolean(attrs.matchesSet?.has(sel)),
        focus() { node._focused = true; },
        click() { node._clicked = (node._clicked || 0) + 1; }
    };
    return node;
}

test('audioflix.ui: overlay open/close, nexus toggle, queue playback/move/playNext/adopt, repeater & events', async () => {
    const winListeners = new Map();
    const docListeners = new Map();
    const afState = {
        lastAudioflixTab: 'music',
        soundboard: [{ id: 's1', title: 'Horn', category: 'FX', duration: 0, exposed: true }],
        music: [
            { id: 'm1', title: 'Track One', artist: 'A', url: 'https://example.test/1.mp3', duration: 120, exposed: true },
            { id: 'm2', title: 'Track Two', artist: 'B', url: 'https://example.test/2.mp3', duration: 0, exposed: true },
            { id: 'm3', title: 'Track Three', artist: 'C', url: 'https://example.test/3.mp3', duration: 90, excludeFromQueue: true }
        ],
        musicGroups: ['Favs'], soundboardGroups: ['Alerts'],
        musicGroupMap: { m1: ['Favs'] }, soundGroupMap: { s1: ['Alerts'] },
        counters: { routedGeminiEvents: 3 }
    };
    const panelEl = makeNode('div', { className: 'audioflix-panel' });
    const modalHost = makeNode('div', { className: 'audioflix-modal-host' });
    const waveLabel = makeNode('span');
    const counterSpan = makeNode('span');
    const tokenDesc = makeNode('span');
    const overlayEl = makeNode('div', {
        id: 'audioflix-overlay',
        queryMap: {
            '.audioflix-panel': panelEl,
            '.audioflix-modal-host': modalHost,
            '.audioflix-player span': waveLabel,
            '.audioflix-header-actions > span': counterSpan,
            '.audioflix-status-token-desc': tokenDesc
        }
    });
    let playedItems = [], syncCalls = 0, handledActions = [], hotkeyPolls = 0, probed = [];
    const topBtn = makeNode('button', { className: 'topbar-audioflix-btn' });

    let runtimeCompleteCalls = 0;
    const win = {
        location: { origin: 'http://127.0.0.1:8765' },
        addEventListener: (t, fn) => { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
        dispatchEvent: (e) => { for (const fn of winListeners.get(e.type) || []) fn(e); return true; },
        EveAudioflixState: { ensure: () => afState, update: () => {}, getRevision: () => 5 },
        EveAudioflixUiShared: {
            ready: true, shuffleQueue: (arr) => [...arr].reverse(), hotkeyComboIssue: () => '', hotkeyComboFromEvent: () => '',
            playSvg: '<p/>', closeSvg: '<x/>', stopSvg: '<s/>', layerPlaySvg: '<lp/>', viewSvg: '<v/>', cogSvg: '<c/>'
        },
        EveAudioflixUiLocalize: { create: () => ({ renderLocalizeForm: () => '', renderMusicPortForm: () => '' }) },
        EveAudioflixNexusUi: { create: () => ({}), captureScroll: () => 0, restoreScroll: () => {} },
        EveAudioflixClassifiersUi: { create: () => ({ renderNexusChips: () => '', renderFrontendRow: () => '' }) },
        EveAudioflixUiModal: { create: () => ({ renderInfoModal: (it) => `<modal>${it.title}</modal>`, renderGroupAssign: () => '' }) },
        EveAudioflixUiOverlay: { create: (ctx) => () => { if (!ctx.view.overlay) ctx.view.overlay = overlayEl; return ctx.view.overlay; } },
        EveAudioflixQueueCompletion: {
            createRuntime: (cfg) => ({
                trackAt: (i) => afState.music.find((m) => m.id === cfg.queue().items[i]) || null,
                invalidateRun: () => {}, restart: () => 'restarted',
                complete: () => { runtimeCompleteCalls += 1; }, finish: () => { cfg.queue().isPlaying = false; },
                release: () => false, entries: () => cfg.queue().items
            })
        },
        EveAudioflixUiPicker: { create: () => ({}) },
        EveAudioflixUiRender: {
            create: () => ({
                frontendGroupEntries: () => [], frontendActiveGroup: () => ({ items: afState.soundboard }),
                renderItemCard: () => '', renderItems: () => '', renderFrontendActive: () => '',
                renderFrontendMusicActive: () => '', toggleGroup: () => {}, revealCard: () => {}
            })
        },
        EveAudioflixUiManagers: { create: () => ({ renderGroupsManager: () => '', renderFoldersManager: () => '' }) },
        EveAudioflixUiToolbar: { create: () => () => '' },
        EveAudioflixUiPanel: { create: () => ({ render: () => '<div>panel</div>', transient: () => true, library: () => true, playback: () => {} }) },
        EveAudioflixUiActions: { create: (ctx) => ({
            handleAction: (t) => {
                handledActions.push(t.dataset?.afAction);
                if (t.dataset?.afAction === 'seed-queue') ctx.activeMusicQueue = { groupName: 'Favs', items: ['m1', 'm2'], currentIndex: 0, isPlaying: true, shuffle: true, loop: true };
                if (t.dataset?.afAction === 'start-rep') ctx.startRepeater(afState.soundboard[0], 10, 1);
                if (t.dataset?.afAction === 'stop-rep') ctx.stopRepeater('s1');
                return true;
            },
            handleForm: () => {}
        }) },
        EveAudioflixUiHotkeys: { create: () => ({ syncHotkeys: async () => ({ ok: true }), startHotkeyFeedbackPoll: () => { hotkeyPolls += 1; }, stopHotkeyFeedbackPoll: () => {}, handleHotkey: () => {} }) },
        EveAudioflixFsPorts: { reconcile: async () => true, loadPortedSounds: async () => ({ fetched: [{ id: 'p1', title: 'Ported', isPorted: true }], fsPortFolders: [] }) },
        EveAudioflixAudio: {
            isInternalViewOpen: () => false,
            playItem: async (it) => { playedItems.push(it.id); return true; },
            syncQueueView: () => { syncCalls += 1; }, attachWaveform: () => {},
            getPlaybackState: () => ({ item: afState.music[0] })
        },
        EveAudioflixTransport: { sync: () => {}, probeItem: async (it) => { probed.push(it.id); return 10; } },
        EveAudioflixSpotifyQueueHandoff: { arm: async () => {}, invalidate: () => {}, isDelegated: () => false },
        EveAudioflixGemini: { describeSessionUsage: () => '12 tokens' },
        EveOSResume: { register: () => {} }
    };
    const doc = {
        body: { contains: () => true },
        querySelectorAll: (sel) => (sel === '.topbar-audioflix-btn' ? [topBtn] : []),
        addEventListener: (t, fn) => { if (!docListeners.has(t)) docListeners.set(t, []); docListeners.get(t).push(fn); }
    };
    const intervals = new Set();
    let capturedCtx;
    const origCreate = win.EveAudioflixUiActions.create;
    assert.equal(typeof origCreate, 'function');
    win.EveAudioflixUiActions.create = ctx => { capturedCtx = ctx; return origCreate(ctx); };
    const abs = path.join(ROOT, 'js/modules/features/audioflix/audioflix.ui.js');
    const ctx = vm.createContext({
        window: win, document: doc, CustomEvent: class { constructor(t, i) { this.type = t; this.detail = i?.detail; } },
        console: { warn: () => {}, error: () => {}, log: () => {} },
        setTimeout: (fn) => { fn(); return 1; }, clearTimeout: () => {},
        setInterval: fn => { intervals.add(fn); return fn; }, clearInterval: fn => intervals.delete(fn)
    });
    ctx.globalThis = ctx;
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });

    const af = win.EveAudioflix;
    assert.equal(af.ready, true);
    af.open();
    await new Promise((r) => setImmediate(r));
    assert.equal(overlayEl.hidden, false);
    assert.equal(af.openNexus('music'), true);
    assert.equal(af.openNexus('music'), false);

    // Seed queue & run playQueueIndex so queueRunId advances past 0, then exercise queueConnection
    assert.equal(af.queueConnection.action('shuffle-music-group'), true);
    const sound = capturedCtx.findItem('sound', 's1');
    const starts = () => playedItems.filter(id => id === sound.id).length;
    const prior = starts();
    capturedCtx.startRepeater(sound, 10, 3);
    const tick = capturedCtx.activeRepeaters.s1.id;
    assert.ok(intervals.has(tick));
    assert.equal(starts(), prior + 1);
    tick(); tick(); tick();
    assert.equal(starts(), prior + 3);
    assert.equal(intervals.has(tick), false);
    assert.equal(capturedCtx.activeRepeaters.s1, undefined);
    capturedCtx.startRepeater(sound, 20, -1);
    const previous = capturedCtx.activeRepeaters.s1.id;
    capturedCtx.startRepeater(sound, 25, -1);
    const current = capturedCtx.activeRepeaters.s1.id;
    assert.equal(intervals.has(previous), false);
    current();
    assert.equal(starts(), prior + 6);
    capturedCtx.stopRepeater('s1');
    assert.equal(intervals.has(current), false);
    // Trigger DOMContentLoaded to probe missing durations
    docListeners.get('DOMContentLoaded')?.forEach((fn) => fn());
    await new Promise((r) => setImmediate(r));
    assert.ok(probed.includes('m2'));

    assert.equal(af.queueConnection.action('restart'), 'restarted');
    assert.equal(af.queueConnection.action('repeat-one'), true);
    assert.equal(af.queueConnection.action('details'), true);
    assert.match(modalHost.innerHTML, /Track One/);
    assert.equal(af.queueConnection.playNext('m3'), false); // excluded from queue

    // Playback and state-changed events
    win.dispatchEvent({ type: 'eve:audioflix-playback', detail: { status: 'Playing', item: afState.music[0] } });
    assert.equal(waveLabel.textContent, 'Playing');
    win.dispatchEvent({ type: 'eve:audioflix-state-changed', detail: { reason: 'audioflix-gemini-audio' } });
    assert.equal(tokenDesc.textContent, '12 tokens');
    assert.equal(af.catalogItems('music').length, 3);
    assert.ok(af.catalogItems('sound').length >= 1);
    af.close();
    assert.equal(overlayEl.hidden, true);
});

test('audioflix.library.next: health/prefs, IDB cache, URL playback prep, ghost IG cleanup & duplicate tools', async () => {
    const ls = new Map();
    const idbRecords = new Map();
    const afState = {
        music: [
            { id: 't1', type: 'music', title: 'Song', url: 'https://open.spotify.com/track/abc', createdAt: 100 },
            { id: 't2', type: 'music', title: 'Song', url: 'https://example.test/song.mp3', createdAt: 200 }
        ],
        soundboard: [],
        musicPlaylists: [{ id: 'pl1', provider: 'instagram', group: 'GhostGroup' }],
        musicGroupMap: {}
    };
    const removedGroups = [], updatedItems = [], winListeners = new Map(), docListeners = new Map();
    const fakeIdb = {
        open: () => {
            const req = {};
            queueMicrotask(() => {
                req.result = {
                    objectStoreNames: { contains: () => true },
                    transaction: () => {
                        const tx = {};
                        tx.objectStore = () => ({
                            get: (k) => { const r = {}; queueMicrotask(() => { r.result = idbRecords.get(k); r.onsuccess?.(); }); return r; },
                            put: (v) => { idbRecords.set(v.key, v); queueMicrotask(() => tx.oncomplete?.()); return {}; },
                            getAll: () => { const r = {}; queueMicrotask(() => { r.result = [...idbRecords.values()]; r.onsuccess?.(); }); return r; }
                        });
                        return tx;
                    }
                };
                req.onsuccess?.();
            });
            return req;
        }
    };
    const played = [];
    const win = {
        indexedDB: fakeIdb,
        addEventListener: (t, fn) => { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
        EveAudioflixState: {
            ensure: () => afState,
            removeMusicGroup: (g) => removedGroups.push(g),
            updateItem: (t, id, patch) => updatedItems.push({ t, id, patch }),
            removeItem: () => true,
            addItem: (_t, it) => it
        },
        EveAudioflixLibraryHealthView: {
            create: ({ health, prefs, providerFor }) => ({
                providerManagedHealth: (it) => providerFor(it) === 'spotify',
                effectiveHealth: (it) => health(it.id),
                markerDescriptor: () => null,
                marker: () => ''
            })
        },
        EveAudioflixDuplicates: {
            duplicateInfoFor: (_t, id) => (id === 't2' ? [{ level: 'soft', item: afState.music[0] }, { level: 'hard', item: afState.music[0] }] : []),
            mergeDuplicates: (_t, primaryId, ids) => ({ ok: true, primaryId, merged: ids })
        },
        EveAudioflixAudio: { playItem: async (item) => { played.push(item); return { ok: true }; } },
        EveAudioflixNative: { resolveUrl: async () => ({ ok: true, audioUrl: 'https://cdn.test/resolved.mp3', source: 'ytdl' }) }
    };
    const doc = {
        readyState: 'complete',
        head: { appendChild: () => {} },
        body: makeNode('body'),
        getElementById: () => null,
        createElement: (t) => makeNode(t),
        addEventListener: (t, fn) => { if (!docListeners.has(t)) docListeners.set(t, []); docListeners.get(t).push(fn); },
        querySelector: () => null
    };
    class FakeMO { observe() {} disconnect() {} }
    const abs = path.join(ROOT, 'js/modules/features/audioflix/audioflix.library.next.js');
    const ctx = vm.createContext({
        window: win, document: doc, URL: Object.assign(URL, { createObjectURL: () => 'blob:cached' }), Blob,
        location: { hostname: '127.0.0.1', href: 'http://127.0.0.1:8765/' },
        localStorage: { getItem: (k) => ls.get(k) ?? null, setItem: (k, v) => ls.set(k, v) },
        fetch: async () => ({ ok: true, headers: { get: () => 'audio/mpeg' }, blob: async () => new Blob(['audio']) }),
        MutationObserver: FakeMO, indexedDB: fakeIdb,
        setTimeout: (fn) => { fn(); return 1; }, clearTimeout: () => {}, setInterval: () => 1, clearInterval: () => {}
    });
    ctx.globalThis = ctx;
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });

    const ln = win.EveAudioflixLibraryNext;
    assert.equal(ln.earliest(afState.music).id, 't1');
    assert.equal(ln.numericRename('Song', new Set(['song', 'song (2)'])), 'Song (3)');
    assert.equal(ln.providerFor(afState.music[0]), 'spotify');
    assert.deepEqual(removedGroups, ['GhostGroup']);

    // Duplicate tools
    assert.equal(win.EveAudioflixDuplicates.mergeEarliest('music', 't2').primaryId, 't1');
    assert.equal(win.EveAudioflixDuplicates.renameEarliestSoft('music', 't2').title, 'Song (2)');
    assert.equal(updatedItems[0].id, 't1');

    // Cache put/get/total/blobUrl + wrapped playItem for Spotify & generic URL
    assert.equal(await ln.cache.put('k1', new Blob(['abc'])), true);
    assert.equal(await ln.cache.total(), 3);
    assert.equal(await ln.cache.blobUrl('k1'), 'blob:cached');

    await win.EveAudioflixAudio.playItem(afState.music[0]);
    assert.equal(ln.health('t1').status, 'checking');
    await win.EveAudioflixAudio.playItem(afState.music[1]);
    assert.equal(ln.health('t2').status, 'live');
    assert.equal(played.length, 2);

    // Spotify playback event transitions health to healthy / error
    winListeners.get('eve:audioflix-playback')?.forEach((fn) => fn({ detail: { status: 'Playing now', item: afState.music[0] } }));
    assert.equal(ln.health('t1').status, 'healthy');
    winListeners.get('eve:audioflix-playback')?.forEach((fn) => fn({ detail: { status: 'Failed', error: true, item: afState.music[0] } }));
    assert.equal(ln.health('t1').status, 'error');
});

test('audioflix.piano.ui: render, context auth, route cards, detach/reattach, engineChoice & message protocol', async () => {
    const winListeners = new Map();
    const ls = new Map();
    const posted = [];
    let pianoState = { running: true, phase: 'online', url: 'http://127.0.0.1:8780/', message: 'Ready', exposureMode: 'lan', youtubeSetup: true, hifiSetup: false };
    let afSnap = { soundboard: [1], music: [1, 2], nativeBridgeEnabled: true, nativeOutputId: 'sd:1', nativeOutputLabel: 'USB DAC', preferredSinkId: 'sink-1', preferredSinkLabel: 'USB DAC' };
    class FakeIframe {}
    const iframeEl = Object.assign(new FakeIframe(), makeNode('iframe', { attrs: { src: 'http://127.0.0.1:8780/' } }));
    iframeEl.contentWindow = { postMessage: (msg, origin) => posted.push({ msg, origin }) };
    const panelEl = makeNode('section', {
        queryMap: {
            '[data-piano-status]': makeNode('b'),
            '[data-piano-message]': makeNode('p'),
            '[data-piano-toggle]': makeNode('button'),
            '[data-af-action="piano-detach"]': makeNode('button'),
            '[data-piano-frame]': iframeEl,
            '[data-piano-offline]': makeNode('div'),
            '[data-piano-detached]': makeNode('div'),
            '[data-piano-setup-state]': makeNode('small')
        }
    });
    const hostEl = makeNode('div', { queryMap: { '[data-audioflix-piano]': panelEl, '[data-piano-frame]': iframeEl } });
    const detachedWin = {
        closed: false, focused: 0,
        focus() { this.focused += 1; },
        close() { this.closed = true; },
        postMessage: (msg, origin) => posted.push({ msg, origin, detached: true }),
        location: { replace(u) { this.url = u; } },
        document: { body: { innerHTML: '', style: {}, appendChild() {} }, createElement: () => ({ textContent: '' }) }
    };
    const win = {
        location: { href: 'http://127.0.0.1:8765/', origin: 'http://127.0.0.1:8765' },
        addEventListener: (t, fn) => { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
        open: () => detachedWin,
        EveAudioflix: { open() {}, render() {} },
        EveAudioflixState: { getSnapshot: () => afSnap },
        EveAudioflixPiano: { state: pianoState, serviceUrl: () => 'http://127.0.0.1:8780/', refresh: async () => {}, start: async () => {}, stop: async () => { pianoState.running = false; }, setup: async () => {} },
        EveAudioflixPianoNative: { ready: true, snapshot: () => ({}), status: async () => ({ active: true }) },
        EveAudioflixPianoPcm: { authorize: async () => ({ requested: true, active: true }), revoke: async () => {} },
        EveAudioflixAudio: { resolvePlaybackSink: async () => ({ deviceId: 'sink-1', source: 'browser-selective' }) },
        EveAudioflixPianoViews: { apply() {}, toggle() {} },
        EveAudioflixPianoFrontend: { mount() {}, sync() {}, invalidate() {}, refresh() {}, handleAction: () => true }
    };
    const abs = path.join(ROOT, 'js/modules/features/audioflix/audioflix.piano.ui.js');
    const ctx = vm.createContext({
        window: win, HTMLIFrameElement: FakeIframe, URL,
        crypto: crypto.webcrypto,
        localStorage: { getItem: (k) => ls.get(k) ?? null, setItem: (k, v) => ls.set(k, v) },
        setTimeout: (fn) => { fn(); return 1; }, clearTimeout: () => {}, setInterval: () => 1, clearInterval: () => {}
    });
    ctx.globalThis = ctx;
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });

    const pui = win.EveAudioflixPianoUi;
    assert.match(pui.render(), /Piano Auto Player/);
    pui.afterRender(hostEl);
    await new Promise((r) => setImmediate(r));
    assert.ok(posted.some((p) => p.msg.type === 'eveos:audioflix-context'));

    // Output route card (native PCM + WebAudio fallback) & PCM recovery
    assert.match(pui.renderOutputRouteCard(), /Piano Native PCM/);
    winListeners.get('eve:audioflix-piano-pcm')?.forEach((fn) => fn({ detail: { status: 'recovering' } }));
    winListeners.get('eve:audioflix-piano-pcm')?.forEach((fn) => fn({ detail: { status: 'active', metrics: { medianMs: 4, dropped: 0 } } }));
    assert.match(pui.renderOutputRouteCard(), /4 ms median transport/);

    // Engine choice & toggle
    assert.equal(pui.engineChoice().selected, 'server');
    assert.equal((await pui.chooseEngine(false)).selected, 'browser');
    assert.equal((await pui.handleAction({ dataset: { afAction: 'piano-native-mode-toggle' } })).handled, true);
    assert.equal((await pui.handleAction({ dataset: { afAction: 'piano-view-switch' } })).handled, true);
    assert.equal((await pui.handleAction({ dataset: { afAction: 'piano-refresh' } })).handled, true);
    assert.equal((await pui.handleAction({ dataset: { afAction: 'piano-detach' } })).handled, true);
    assert.match(detachedWin.location.url, /eveosDetached=1/);

    // Message protocol: native request + audio route + reattach
    const ctxMsg = posted.find((p) => p.msg.type === 'eveos:audioflix-context');
    const token = ctxMsg.msg.context.pianoNative.token;
    winListeners.get('message')?.forEach((fn) => fn({
        source: detachedWin, origin: 'http://127.0.0.1:8780',
        data: { type: 'piano:eveos-native-request', token, requestId: 'rq1', action: 'status' }
    }));
    await new Promise((r) => setImmediate(r));
    assert.ok(posted.some((p) => p.msg.type === 'piano:eveos-native-response' && p.msg.ok === true));

    winListeners.get('message')?.forEach((fn) => fn({
        source: detachedWin, origin: 'http://127.0.0.1:8780',
        data: { type: 'piano:eveos-audio-route', route: { applied: true, sinkId: 'sink-1', label: 'USB' } }
    }));
    assert.equal(pui.outputRouteStatus().label, 'USB');
    assert.equal(pui.reattach(), true);
    pui.setVisible(true);
    pui.setVisible(false);
});
