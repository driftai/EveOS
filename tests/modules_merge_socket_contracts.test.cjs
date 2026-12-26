const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const MERGE_PATH = path.join(ROOT, 'js/modules/features/duplicate-sensor.merge.js');
const ROUTER_PATH = path.join(ROOT, 'js/modules/gemini/client/connection_management/socket_core/socketMessageRouter.js');

test('duplicate-sensor.merge consolidates bookmark links, library connections, and folder subtrees', () => {
    const links = [
        { id: '1', title: 'Alpha Chronicles Season 2', url: 'https://example.com/alpha/details/full', category: 'Anime', workspace: 'main', folderId: 'f_dup', coverImage: 'c1.jpg', sources: ['a'] },
        { id: '2', title: 'Alpha Alt', url: 'https://example.com/search?q=alpha', category: 'Anime', workspace: 'main', folderId: 'f_dup', icon: 'ico.png', priority: 'high', fixedCoverImage: 'fc.jpg', coverImages: ['c2.jpg'], sources: ['a', 'b'] },
    ];
    let folderTrees = {
        'main::Anime': { nodes: [{ id: 'f_base', name: 'Main', parentId: '', createdAt: 100 }], settings: { clickBehaviorMode: 'inherit' } },
        'alt::Anime': { nodes: [{ id: 'f_dup', name: 'Dup', parentId: '', createdAt: 200 }, { id: 'f_child', name: 'Child', parentId: 'f_dup', createdAt: 300 }], settings: { clickBehaviorMode: 'inherit' } },
    };
    let connections = [
        { id: 'c1', linkId: '1' },
        { id: 'c2', linkId: '2' },
    ];
    const entries = {
        '1': { entry: { season: 1, episode: 12, rating: 7.5, summary: 'S1 summary' } },
        '2': { entry: { season: 2, episode: 5, rating: 9.0, status: 'watching', image: 'lib.jpg', tags: ['action'], summary: 'S2 summary' } },
    };
    const updatedPatches = [];
    const unlinked = [];
    const writes = [];
    let renders = 0;

    const windowObj = {
        EveDuplicateSensor: {
            _runtime: {
                getLinks: () => links,
                getFolderTrees: () => folderTrees,
                getConfig: () => ({ activeWorkspace: 'main' }),
            },
            _mergeHelpers: {
                buildStoreWriter: () => (nextStore, meta) => { folderTrees = nextStore; writes.push(meta); },
                collectDescendantIds: () => [],
                getFolderDepth: (id) => (id === 'f_base' ? 0 : 1),
                isRawTitle: (t) => /^https?:\/\//i.test(String(t || '')),
                isSearchUrl: (u) => String(u || '').includes('/search'),
                parseNum: (v) => (Number.isFinite(Number(v)) ? Number(v) : null),
            },
        },
        EveLibrary: {
            ConnectionsAPI: {
                findConnectionByLinkId: (id) => connections.find((c) => c.linkId === id) || null,
                getLinkedEntry: (id) => entries[id] || null,
                getAll: () => connections,
                setAll: (next) => { connections = next; },
                unlinkLink: (id) => { unlinked.push(id); },
                moveLinkedEntryToScope() {},
                updateLinkedEntry: (id, patch) => { updatedPatches.push({ id, patch }); },
                syncFromLink() {},
            },
            UI: { renderLibrary: () => { renders += 1; } },
        },
        EveBookmarkFolders: { refreshEditorFolderSelect: () => { renders += 1; } },
        renderSidebar: () => { renders += 1; },
        renderDashboard: () => { renders += 1; },
    };
    const ctx = vm.createContext({ window: windowObj, console, Date });
    vm.runInContext(fs.readFileSync(MERGE_PATH, 'utf8'), ctx, { filename: MERGE_PATH });
    const rt = ctx.window.EveDuplicateSensor._runtime;

    assert.equal(rt.mergeDuplicateGroup(['1']), null);
    const res = rt.mergeDuplicateGroup(['1', '2']);
    assert.equal(res.mergedId, '1');
    assert.deepEqual([...res.removedIds], ['2']);
    assert.equal(links.length, 1);
    assert.equal(links[0].title, 'Alpha Chronicles');
    assert.equal(links[0].icon, 'ico.png');
    assert.equal(links[0].priority, 'high');
    assert.equal(links[0].fixedCoverImage, 'fc.jpg');
    assert.deepEqual([...links[0].sources], ['a', 'b']);
    assert.equal(updatedPatches.length, 1);
    assert.equal(updatedPatches[0].patch.season, 2);
    assert.equal(updatedPatches[0].patch.episode, 5);
    assert.equal(updatedPatches[0].patch.rating, 9);
    assert.match(updatedPatches[0].patch.summary, /Other Titles/);
    assert.match(updatedPatches[0].patch.summary, /Alternate Links/);
    assert.match(updatedPatches[0].patch.summary, /Previous Seasons/);
    assert.ok(unlinked.includes('2'));

    // Folder merge picks base folder f_base, reparents links + f_child, deletes empty alt::Anime tree.
    const fRes = rt.mergeDuplicateFolderGroup(['f_base', 'f_dup']);
    assert.equal(fRes.mergedId, 'f_base');
    assert.deepEqual([...fRes.removedIds], ['f_dup']);
    assert.equal(links[0].folderId, 'f_base');
    assert.equal(folderTrees['alt::Anime'], undefined);
    assert.ok(folderTrees['main::Anime'].nodes.some((n) => n.id === 'f_child' && n.parentId === 'f_base'));
    assert.ok(renders >= 4);
    assert.equal(writes.length, 2);
});

test('socketMessageRouter handles session lifecycle, model fallback, credentials, audio acks, and history', async () => {
    const State = {
        APPLICATION_PONG_MESSAGE: 'APP_PONG',
        credentialRequired: false,
        geminiApiReady: false,
        autoReconnectEnabled: true,
        serverOfflinePauseActive: false,
    };
    const store = { local: new Map([['selectedModel', 'gemini-old']]), session: new Map() };
    const statusLog = [];
    const messages = [];
    const incoming = [];
    const audioCalls = [];
    const usageLog = [];
    const resumedCalls = [];
    let pongCount = 0;
    let replayCount = 0;
    const historyContainer = { children: [], scrollTop: 0, scrollHeight: 50, appendChild(el) { this.children.push(el); } };
    const modelSelect = { value: 'gemini-old' };
    const activeSocket = { id: 'live' };

    const makeStorage = (m) => ({
        getItem: (k) => (m.has(k) ? m.get(k) : null),
        setItem: (k, v) => m.set(k, String(v)),
        removeItem: (k) => m.delete(k),
    });

    const windowObj = {
        SocketGlobalState: State,
        webSocket: activeSocket,
        localStorage: makeStorage(store.local),
        sessionStorage: makeStorage(store.session),
        EveGeminiSessionResumption: {
            store: (h) => resumedCalls.push(['store', h]),
            clear: () => resumedCalls.push(['clear']),
            markPending: () => true,
            completeResume: () => resumedCalls.push(['complete']),
        },
        EveGeminiUsageTelemetry: { recordLiveUsage: (d) => usageLog.push(d) },
        EveGeminiModelRegistry: {
            resolve: (_k, v) => v,
            getFallback: (_k, v) => (v === 'gemini-old' ? 'gemini-compat' : ''),
        },
        EveGeminiApiFailure: {
            classify: (txt) => {
                if (txt.includes('MODEL_GONE')) return { kind: 'model-unavailable', status: 'Model Gone', message: 'Unavailable' };
                if (txt.includes('BAD_KEY')) return { credential: true, kind: 'invalid-key', status: 'Bad Key', message: 'Invalid Key' };
                return null;
            },
        },
        handleAudioMessage: async (d) => { audioCalls.push(d); },
        scheduleGeminiPostReconnectContextReplay: () => { replayCount += 1; },
        _pendingAudioAcks: {},
    };
    const ctx = vm.createContext({
        window: windowObj,
        localStorage: windowObj.localStorage,
        document: {
            getElementById: (id) => (id === 'modelSelectSess' ? modelSelect : id === 'previousConversationContent' ? historyContainer : null),
            createElement: () => ({ className: '', classList: { classes: [], add(c) { this.classes.push(c); } }, children: [], appendChild(c) { this.children.push(c); } }),
            createTextNode: (t) => ({ text: t }),
        },
        updateConnectionStatus: (kind, text) => statusLog.push({ kind, text }),
        displayMessage: (text, sys) => messages.push({ text, sys }),
        handleApplicationPong: () => { pongCount += 1; },
        showIncomingMessage: (text, isTr) => incoming.push({ text, isTr }),
        historyMessages: new Set(),
        historyMessageOrder: [],
        setTimeout,
        clearTimeout,
        clearInterval,
        console: { log() {}, warn() {}, error() {} },
        Date,
    });
    vm.runInContext(fs.readFileSync(ROUTER_PATH, 'utf8'), ctx, { filename: ROUTER_PATH });
    const route = ctx.window.handleSocketMessage;
    const send = (obj, target = activeSocket) => route({ data: JSON.stringify(obj), currentTarget: target });

    await send({ type: 'session_resumption_update', resumable: true, handle: 'h-1' });
    await send({ type: 'session_go_away', resumeAvailable: true });
    assert.equal(State.plannedSessionRotation, true);
    assert.equal(State.resumptionFallbackPending, false);
    await send({ type: 'session_resumption_rejected', text: 'expired' });
    assert.equal(State.resumptionFallbackPending, true);

    await send({ type: 'session_ready', resumed: false, text: 'Ready!' });
    assert.equal(State.geminiApiReady, true);
    assert.equal(replayCount, 1);

    await send({ type: 'application_pong' });
    assert.equal(pongCount, 1);
    await send({ pong: true });
    assert.ok(State.lastPongReceived > 0);
    await send({ type: 'live_usage', tokens: 42 });
    assert.equal(usageLog.length, 1);
    await send({ type: 'model_migrated', kind: 'live', to: 'gemini-v2', text: 'Migrated' });
    assert.equal(modelSelect.value, 'gemini-v2');

    await send({ audio: 'pcm123' });
    assert.equal(audioCalls.length, 1);
    let acked = false;
    windowObj._pendingAudioAcks[7] = () => { acked = true; };
    await send({ audio_ack: 7 });
    assert.equal(acked, true);

    // Model fallback tries compatibility model once, then pauses on repeat.
    store.local.set('selectedModel', 'gemini-old');
    await send({ text: 'MODEL_GONE', is_system_message: true });
    assert.equal(store.local.get('selectedModel'), 'gemini-compat');
    assert.equal(State.autoReconnectEnabled, true);

    // Stale socket credential error is ignored; live socket pauses reconnect.
    await send({ text: 'BAD_KEY', is_system_message: true }, { id: 'stale' });
    assert.equal(State.credentialRequired, false);
    await send({ text: 'BAD_KEY', is_system_message: true });
    assert.equal(State.credentialRequired, true);
    assert.equal(State.apiKeyInvalid, true);
    assert.equal(State.autoReconnectEnabled, false);

    // History deduplication & incoming message routing.
    await send({ text: 'YOU: Hello', is_history: true, timestamp: '12:00' });
    await send({ text: 'YOU: Hello', is_history: true });
    assert.equal(historyContainer.children.length, 1);
    await send({ text: 'Live reply', is_transcription: true });
    assert.equal(incoming.length, 1);
    assert.equal(incoming[0].isTr, true);
    assert.ok(resumedCalls.length >= 2);
    assert.ok(statusLog.length >= 3);
    assert.ok(messages.length >= 3);
});
