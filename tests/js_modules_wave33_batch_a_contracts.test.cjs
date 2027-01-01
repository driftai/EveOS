'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function execFile(rel, globals = {}) {
    const abs = path.join(ROOT, rel);
    const ctx = vm.createContext({
        console, URL, Blob, Date, Math, Set, Map, Promise, Error, Object, Array, Number, String, RegExp, JSON,
        CustomEvent: class { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } },
        AbortController,
        ...globals
    });
    ctx.globalThis = ctx;
    if (!ctx.window) ctx.window = ctx;
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
    return ctx;
}

function fakeDom(tag = 'div', id = '') {
    const listeners = new Map();
    const classes = new Set();
    const node = {
        tagName: tag.toUpperCase(), id, className: '', textContent: '', innerText: '', innerHTML: '',
        value: '', selectedIndex: 0, disabled: false, style: {}, dataset: {}, options: [], children: [],
        parentNode: null, firstChild: null,
        classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c) },
        append(...xs) { xs.forEach((x) => { if (x && typeof x === 'object') { x.parentNode = node; node.children.push(x); node.firstChild = node.children[0] || null; } }); },
        appendChild(x) { this.append(x); return x; },
        prepend(x) { x.parentNode = node; node.children.unshift(x); node.firstChild = node.children[0] || null; },
        after(x) { node.afterNode = x; },
        before(x) { node.beforeNode = x; },
        insertBefore(x) { this.prepend(x); return x; },
        replaceChildren(...xs) { this.children = []; this.append(...xs); },
        remove() {}, click() {}, focus() {},
        setAttribute(k, v) { this[k] = v; },
        addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
        dispatch(t, ev = {}) { for (const fn of listeners.get(t) || []) fn({ target: node, preventDefault() {}, stopImmediatePropagation() {}, ...ev }); },
        contains(t) { return t === node || this.children.some((c) => c.contains?.(t)); },
        closest(sel) {
            if (sel === '[data-pv9b]' && node.dataset.pv9b) return node;
            if (sel === '[data-af-action="piano-frontend-port-queue-play-all"]' && node.dataset.afAction === 'piano-frontend-port-queue-play-all') return node;
            if (sel === '.topbar-notes-world-book-btn' && node.className.includes('topbar-notes-world-book-btn')) return node;
            return null;
        },
        querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
        querySelectorAll(sel) {
            const out = [];
            const walk = (n) => {
                for (const c of n.children || []) {
                    if (c._sel === sel || (sel.startsWith('.') && c.className.split(/\s+/).includes(sel.slice(1)))
                        || (sel === '[data-pv9b="scope"]' && c.dataset.pv9b === 'scope')
                        || (sel === '[data-pv9b="loop"]' && c.dataset.pv9b === 'loop')
                        || (sel === '[data-pv9b-controls]' && c.dataset.pv9bControls !== undefined)
                        || (sel === '[data-pv9b-status]' && c.dataset.pv9bStatus !== undefined)) out.push(c);
                    walk(c);
                }
            };
            walk(node);
            return out;
        }
    };
    return node;
}

test('data-transfer export folder backups & folder-import restore contracts', async () => {
    // 1. data-transfer.export.folder.backups.js — ZIP + native FS + cleanup on error
    const writes = [];
    const downloads = [];
    const cleaned = [];
    let zipEnabled = true;
    const winExp = {
        location: { href: 'http://127.0.0.1:8765/EveOS.html' },
        EveDataTransfer: {
            ExportModules: {
                createFolderBackupSharedHelpers: () => ({
                    getZipHelpers: () => ({
                        createZipRootHandle: () => ({ kind: 'zip', generateBlob: async () => new Blob(['z']) }),
                        downloadBlob: (b, name) => downloads.push(name)
                    }),
                    canUseZip: () => zipEnabled,
                    ensureZipReady: async () => zipEnabled,
                    parseScopedCategoryKey: (k) => k.split('::'),
                    buildWorkspaceCardEntries: () => [['Docs', [{ id: '1' }]]],
                    cleanupPartialFolder: async (_p, name) => cleaned.push(name)
                })
            }
        }
    };
    execFile('js/modules/features/data-transfer/data-transfer.export.folder.backups.js', { window: winExp });
    let failWrite = false;
    const api = winExp.EveDataTransfer.ExportModules.createFolderBackupHelpers({
        getAppConfig: () => ({}),
        getSuggestedBackupFolderName: () => 'full-bak',
        buildScopedBackupFolderName: (kind, a, b) => [kind, a, b].filter(Boolean).join('-'),
        getWorkspaceMeta: (id) => ({ id, name: id, icon: 'f' }),
        buildFallbackConfig: (c) => c || {},
        writeJsonFileToFolder: async (_h, p) => { if (failWrite) throw new Error('disk full'); writes.push(p); },
        writeFallbackMetaFiles: async () => {},
        writeFullStoreFolderBackup: async () => ({ tabsCount: 1, cardsCount: 2, bookmarksCount: 3 }),
        writeScopedCardFolder: async () => 2,
        writeKnowledgeSnapshot: async () => {},
        filterKnowledgeState: (k) => k || {},
        sortLinksForExport: (ls) => ls,
        buildConnectionMap: () => new Map(),
        buildCardFolderName: (c) => c,
        buildWorkspaceFolderName: (id) => id,
        BACKUP_DIRS: { meta: '_meta', state: 'state', tabs: 't', cards: 'c', folders: 'f', entries: 'e', knowledge: 'k' }
    });
    const st = { bookmarks: { links: [{ id: '1' }], config: {}, folders: {} }, library: { categories: {}, connections: [] }, knowledge: {} };
    assert.equal((await api.exportFullBackupAsFolder(st)).ok, true);
    assert.equal((await api.exportGroupFolderFallback(st, 'g1', 'Group 1')).ok, true);
    assert.equal((await api.exportGroupFolderFallback(null, '', '')).ok, false);
    assert.equal((await api.exportWorkspaceFolderFallback(st, 'main', 'Main')).ok, true);
    assert.equal((await api.exportCardFolderFallback(st, 'main', 'Docs', 'Main')).ok, true);
    assert.equal((await api.exportFolderFolderFallback(st, 'main', 'Docs', 'Main')).ok, true);
    assert.equal(downloads.length, 5);

    // Native FS fallback + unsupported fallback + error cleanup
    zipEnabled = false;
    assert.equal((await api.exportFullBackupAsFolder(st)).ok, false);
    winExp.showDirectoryPicker = async () => ({ getDirectoryHandle: async (n) => ({ name: n }) });
    assert.equal((await api.exportFullBackupAsFolder(st)).ok, true);
    assert.equal((await api.exportGroupFolderFallback(st, 'g1', 'G')).ok, true);
    assert.equal((await api.exportWorkspaceFolderFallback(st, 'main', 'Main')).ok, true);
    assert.equal((await api.exportCardFolderFallback(st, 'main', 'Docs', 'Main')).ok, true);
    assert.equal((await api.exportFolderFolderFallback(st, 'main', 'Docs', 'Main')).ok, true);
    failWrite = true;
    await assert.rejects(() => api.exportFullBackupAsFolder(st), /disk full/);
    assert.equal(cleaned.length, 1);

    // 2. data-transfer.folder-import.restore.js
    const toasts = [];
    let directJson = null;
    const applied = [];
    const winImp = {
        location: { pathname: '/EveOS.html' },
        showDirectoryPicker: async () => ({ kind: 'dir' }),
        EveDataTransfer: {
            sharedReady: true, exportReady: true, importParseReady: true,
            persistAndReloadAfterRestore: async () => ({ ok: true }),
            getDataStore: () => ({
                applyState: (s) => { applied.push(['full', s]); return true; },
                applyWorkspaceState: (s) => { applied.push(['ws', s]); return true; },
                applyCardState: (s) => { applied.push(['card', s]); return true; },
                applyFolderState: (s) => { applied.push(['folder', s]); return true; }
            }),
            getAppConfig: () => ({ activeWorkspace: 'main' }),
            getWorkspaceMeta: (id) => ({ id, name: id, icon: 'f' }),
            getUniqueCategoryName: (_w, c) => c + ' (2)',
            parseFullStateFromFolder: async () => ({ metadata: { type: 'full' } }),
            getDirectoryHandleIfExists: async () => ({ kind: 'state' }),
            readJsonFileIfExists: async () => directJson,
            resolveTabFoldersFromRoot: async () => [{ name: 't1' }],
            parseTabFolderHandle: async () => ({ workspaceId: 'main', workspaceName: 'Main', parsedCards: [{ workspaceId: 'main', links: [{ id: '1' }], connections: [{ linkId: '1' }] }] }),
            resolveCardFoldersFromRoot: async () => [{ name: 'c1' }],
            parseCardFolderHandle: async () => ({ workspaceId: 'main', categoryName: 'Docs', folderTree: { nodes: [{ id: 'f1' }] }, links: [{ id: '1' }], connections: [{ linkId: '1' }] }),
            buildUnifiedStateFromParsed: (_tabs, opts) => ({ metadata: { type: opts.metadataType }, bookmarks: {}, library: {} })
        }
    };
    execFile('js/modules/features/data-transfer/data-transfer.folder-import.restore.js', {
        window: winImp,
        showConfirm: async () => true,
        showToast: (m, k) => toasts.push([k, m])
    });
    await winImp.importDataFolderBrowserOnly();
    directJson = { metadata: { type: 'workspace' } };
    await winImp.importWorkspaceFolderBackupBrowserOnly();
    directJson = null;
    await winImp.importWorkspaceFolderBackupBrowserOnly();
    directJson = { metadata: { type: 'card' } };
    await winImp.importCardFolderBackupBrowserOnly();
    directJson = null;
    await winImp.importCardFolderBackupBrowserOnly();
    directJson = { metadata: { type: 'folder' } };
    await winImp.importFolderFolderBackupBrowserOnly();
    directJson = null;
    await winImp.importFolderFolderBackupBrowserOnly();
    assert.equal(applied.length, 7);
    winImp.showDirectoryPicker = async () => { throw Object.assign(new Error('canceled'), { name: 'AbortError' }); };
    await winImp.importDataFolderBrowserOnly();
    assert.ok(toasts.some(([k]) => k === 'info'));
});

test('audioflix soundlab recording, piano v9b controls, library forms & world-book detach contracts', async () => {
    // 1. audioflix.soundlab.recording.js
    const recStatuses = [];
    const addedItems = [];
    class FakeMediaRecorder {
        constructor(_s, o) { this.mimeType = o?.mimeType || 'audio/webm'; this.state = 'inactive'; }
        start() { this.state = 'recording'; this.ondataavailable?.({ data: new Blob(['abc'], { type: this.mimeType }) }); }
        stop() { this.state = 'inactive'; this.onstop?.(); }
    }
    class FakeFileReader { readAsDataURL() { this.result = 'data:audio/webm;base64,YWJj'; this.onload?.(); } }
    const recWin = {
        MediaRecorder: FakeMediaRecorder,
        EveAudioflixSoundLabEngine: { connect: async () => {}, getRecordingStream: () => ({ id: 'stream1' }) },
        EveAudioflixSoundLabCodec: { bestRecordingMimeType: () => 'audio/ogg', safeFilename: (n, ext) => `${n || 'rec'}.${ext}` },
        EveAudioflixSoundLabState: { ensure: () => ({ recordingDir: 'C:\\Music', recordingName: 'Jam' }) },
        EveAudioflixState: { ensure: () => ({ nativeBridgeBase: 'http://127.0.0.1:8765' }), addItem: (_t, item) => { addedItems.push(item); return { id: 'm9' }; }, addMusicGroup() {}, toggleMusicGroup() {} },
        setTimeout: () => 1, clearTimeout: () => {}
    };
    execFile('js/modules/features/audioflix/audioflix.soundlab.recording.js', {
        window: recWin, MediaRecorder: FakeMediaRecorder, FileReader: FakeFileReader,
        location: { protocol: 'http:', origin: 'http://127.0.0.1:8765' },
        document: { createElement: (t) => fakeDom(t), body: fakeDom('body') },
        URL: { createObjectURL: () => 'blob:rec1', revokeObjectURL: () => {} },
        fetch: async () => ({ ok: true, status: 200, json: async () => ({ ok: true, path: 'C:\\Music\\Jam.ogg', fileName: 'Jam.ogg' }) })
    });
    const recApi = recWin.EveAudioflixSoundLabRecording;
    const unsub = recApi.subscribe((s) => recStatuses.push(s));
    await recApi.start();
    const blob = await recApi.stop();
    assert.ok(blob.size > 0);
    assert.equal(recApi.download('Jam'), true);
    const savedItem = await recApi.addToLibrary();
    assert.equal(savedItem.id, 'm9');
    assert.equal(addedItems.length, 1);
    unsub();

    // 2. audioflix.piano.v9b.controls.js
    const pHost = fakeDom('div');
    const pCanvas = fakeDom('div'); pCanvas._sel = '[data-piano-frontend]';
    const pTabs = fakeDom('div'); pTabs.className = 'piano-pfo-library-tabs';
    const pSmart = fakeDom('div'); pSmart.className = 'piano-pfv3-smart'; pTabs.append(pSmart);
    const pScopes = fakeDom('div'); pScopes.className = 'piano-pfo-library-scopes';
    const pBar = fakeDom('div'); pBar.className = 'piano-pxp-queue-toolbar';
    const pPlayAll = fakeDom('button'); pPlayAll.dataset.afAction = 'piano-frontend-port-queue-play-all'; pBar.append(pPlayAll);
    pCanvas.append(pTabs, pScopes, pBar); pHost.append(pCanvas);
    const reqs = [];
    let portSub = null;
    const docEvs = new Map();
    const pWin = {
        EveAudioflixPianoFrontend: {
            ready: true, mount() {}, bridgeReady: () => true,
            getSongs: () => [{ id: 's1', identifiers: { tags: ['keep'] } }, { id: 's2', identifiers: { tags: ['skip'] } }],
            getVisibleSongs: () => [{ id: 's1' }]
        },
        EveAudioflixPianoFrontendPorts: {
            ready: true,
            request: async (a, p) => { reqs.push([a, p]); return { ok: true }; },
            command: () => {},
            subscribe: (fn) => { portSub = fn; }
        },
        EveAudioflixPianoTaxonomy: { folders: () => ['F1'], assignedGroups: () => ['G1'], classifiers: (s) => s.id === 's2' ? ['skip'] : [] },
        EveAudioflixPianoFrontendInternal: { open: () => true }
    };
    execFile('js/modules/features/audioflix/audioflix.piano.v9b.controls.js', {
        window: pWin,
        document: { createElement: (t) => fakeDom(t), addEventListener: (t, fn) => docEvs.set(t, fn) },
        localStorage: { getItem: () => JSON.stringify({ focus: { classifier: [['skip', -1]] } }) }
    });
    pWin.EveAudioflixPianoFrontend.mount(pHost);
    assert.deepEqual([...pWin.EveAudioflixPianoV9B.eligibleSongIds()], ['s1']);
    const clickEl = (el) => docEvs.get('click')({ target: el, preventDefault() {}, stopImmediatePropagation() {} });
    const ctrlDiv = pCanvas.querySelector('[data-pv9b-controls]');
    for (const b of ctrlDiv.children) { clickEl(b); await new Promise((r) => setImmediate(r)); }
    clickEl(pPlayAll); await new Promise((r) => setImmediate(r));
    portSub({ queue: { active: true, loop: true } });
    clickEl(ctrlDiv.children[0]); await new Promise((r) => setImmediate(r));
    assert.ok(reqs.some(([a]) => a === 'queue:scope-play'));
    assert.ok(reqs.some(([a]) => a === 'queue:stop'));
    assert.ok(reqs.some(([a]) => a === 'queue:play-eligible'));

    // 3. library-ui.forms.js
    const libNodes = new Map();
    const getNode = (id) => { if (!libNodes.has(id)) libNodes.set(id, fakeDom('input', id)); return libNodes.get(id); };
    const libWin = {};
    execFile('js/modules/features/library/library-ui.forms.js', {
        window: libWin,
        document: { getElementById: getNode, createElement: (t) => fakeDom(t) }
    });
    const stObj = { currentEditingCategory: null, currentEditingEntryId: null };
    const forms = libWin.EveLibrary.UIModules.createForms({
        state: stObj,
        normalizeListForInput: (v) => Array.isArray(v) ? v.join(', ') : String(v || ''),
        formatTimestamp: (v) => String(v || '-'),
        formatOptionalScore: (v) => v == null ? '' : String(v),
        State: { getCategoryLibrary: () => ({ entries: [{ id: 'e1', title: 'Dune', summary: 'Source: https://x', status: 'Reading', authorAltNames: 'F.H.', apiRatings: { anilist: 9.1 } }] }) }
    });
    forms.showAddForm('Sci-Fi');
    assert.equal(getNode('lib-Sci_Fi-entry-form').style.display, 'block');
    forms.editEntry('Sci-Fi', 'e1');
    assert.equal(getNode('lib-Sci_Fi-title').value, 'Dune');
    assert.equal(getNode('lib-Sci_Fi-summary').value, '');
    assert.equal(getNode('lib-Sci_Fi-status').value, 'Reading');
    forms.hideForm('Sci-Fi');
    assert.equal(getNode('lib-Sci_Fi-entry-form').style.display, 'none');

    // 4. world-book.detach.js
    const popup = { closed: false, focused: false, location: { href: '' }, focus() { this.focused = true; }, document: { title: '', documentElement: fakeDom('html'), body: fakeDom('body'), createElement: (t) => fakeDom(t) } };
    const wbWin = {
        screen: { availWidth: 1600, availHeight: 1000 },
        location: { href: 'http://127.0.0.1:8765/EveOS.html' },
        EveWorldBook: { client: { state: { url: 'http://127.0.0.1:8766' }, refresh: async () => ({ running: true, url: 'http://127.0.0.1:8766' }) } },
        open: () => popup,
        dispatchEvent() {}, setInterval: () => 1
    };
    execFile('js/modules/features/world-book/world-book.detach.js', {
        window: wbWin, document: { addEventListener() {} }
    });
    wbWin.EveWorldBook.detached.open({ view: 'notes' });
    await new Promise((r) => setImmediate(r));
    assert.match(popup.location.href, /eveNotesDetached=1/);
    wbWin.EveWorldBook.detached.open({ view: 'portal' });
    await new Promise((r) => setImmediate(r));
    assert.match(popup.location.href, /view=world-portal/);
    assert.equal(wbWin.EveWorldBook.detached.isOpen(), true);
});

test('Gemini chatClearLogic, pastChatRenderer & audioCapture contracts', async () => {
    const chatContainer = fakeDom('div'); chatContainer.className = 'chat-messages-container'; chatContainer.innerHTML = '<p>Hi</p>';
    const chatLog = fakeDom('div', 'chatLog'); chatLog.append(chatContainer);
    const pastLog = fakeDom('div', 'pastChatsLog');
    const voiceSel = fakeDom('select', 'voiceSelect'); voiceSel.value = 'Aoede';
    const txDisp = fakeDom('div', 'user-transcription-display');
    const wsSent = [];
    const pastChats = [];
    const clearedStorage = [];
    const gWin = {
        showConfirmWithTitle: async () => true,
        MessagingLog: { displayMessage() {} },
        ChatClearing: { UI: { closeDialog() {} } },
        PastChatsUI: { Actions: { confirmClearAll() {}, loadChat() {}, deleteChat() {} } },
        AudioProcessingControlsAgentic: { SpeechRecognitionHandler: { isSupported: () => false, initialize() {}, start() {}, stop() {} } }
    };
    const gDoc = {
        createElement: (t) => fakeDom(t),
        getElementById: (id) => ({ chatLog, pastChatsLog: pastLog, voiceSelect: voiceSel, 'user-transcription-display': txDisp }[id] || null)
    };
    const baseGlobals = {
        window: gWin, document: gDoc, pastChats,
        localStorage: { removeItem: (k) => clearedStorage.push(k) },
        WebSocket: { OPEN: 1 },
        webSocket: { readyState: 1, send: (s) => wsSent.push(s) },
        btoa: (s) => Buffer.from(s, 'binary').toString('base64')
    };
    execFile('js/modules/gemini/comm/past_chats/past_chats_ui/past_chats_core/pastChatRenderer.js', baseGlobals);
    execFile('js/modules/gemini/comm/clear_chat/chat_clearing_operations/chat_clearing_core/chatClearLogic.js', baseGlobals);

    gWin.PastChatsUI.Renderer.updateDisplay([]);
    assert.equal(pastLog.children.length, 1);
    gWin.ChatClearing.Logic.clearCurrentChat();
    assert.equal(pastChats.length, 1);
    assert.ok(pastLog.children.length >= 2);
    assert.ok(clearedStorage.includes('geminiChatHistory'));
    assert.ok(wsSent.length >= 1);
    await gWin.ChatClearing.Logic.clearPastChats();
    assert.equal(pastChats.length, 0);
    await gWin.ChatClearing.Logic.clearAllChats();

    // audioCapture.js
    const voiceChunks = [];
    let intervalFn = null;
    let procNode = null;
    execFile('js/modules/gemini/comm/mm_panel/voice_input/audio_capture_processing/audioCapture.js', {
        ...baseGlobals,
        sendVoiceMessage: (b64) => voiceChunks.push(b64),
        setInterval: (fn) => { intervalFn = fn; return 7; },
        clearInterval: () => {},
        navigator: { mediaDevices: { getUserMedia: async () => ({ id: 'mic' }) } },
        AudioContext: class {
            constructor() { this.state = 'running'; this.destination = {}; }
            createMediaStreamSource() { return { connect() {} }; }
            createScriptProcessor() { procNode = { connect() {}, disconnect() {}, onaudioprocess: null }; return procNode; }
            async close() { this.state = 'closed'; }
        }
    });
    await gWin.startAudioInput();
    procNode.onaudioprocess({ inputBuffer: { getChannelData: () => new Float32Array([0.5, -0.5]) } });
    intervalFn();
    gWin.setAudioChunkInterval(1000);
    gWin.stopAudioInput();
    assert.equal(voiceChunks.length, 1);
});
