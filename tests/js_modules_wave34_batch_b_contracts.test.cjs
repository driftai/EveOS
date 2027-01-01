'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function evalMod(rel, globals) {
    const abs = path.join(ROOT, rel);
    const src = fs.readFileSync(abs, 'utf8');
    const ctx = vm.createContext({
        console: { log() {}, warn() {}, error() {} },
        AbortSignal, Promise, JSON, Math, Date, Map, Set, RegExp, Error, Array, Object, String, Number, Boolean,
        setTimeout, clearTimeout, setInterval, clearInterval, encodeURIComponent,
        ...globals
    });
    vm.runInContext(src, ctx, { filename: abs });
    return ctx;
}

function mkDom(tag = 'div', id = '') {
    const cls = new Set();
    const evs = new Map();
    const node = {
        tagName: tag.toUpperCase(), id, className: '', textContent: '', value: '', title: '',
        style: {}, dataset: {}, children: [], parentElement: { classList: { remove() {}, add() {} } },
        classList: {
            add: (c) => cls.add(c), remove: (c) => cls.delete(c),
            contains: (c) => cls.has(c),
            toggle: (c) => { if (cls.has(c)) { cls.delete(c); return false; } cls.add(c); return true; }
        },
        setAttribute(k, v) { this[k] = v; },
        appendChild(c) { c.parentElement = this; this.children.push(c); return c; },
        remove() {},
        addEventListener(t, fn) { (evs.get(t) || evs.set(t, []).get(t)).push(fn); },
        dispatch(t, e = {}) { for (const fn of evs.get(t) || []) fn({ target: this, preventDefault() {}, ...e }); },
        click() { this.dispatch('click'); },
        showModal() { this.open = true; },
        close() { this.open = false; },
        querySelector(sel) {
            for (const c of this.children) {
                if (sel.startsWith('[') && c._sel === sel) return c;
                if (sel.startsWith('.') && c.className.includes(sel.slice(1))) return c;
                const found = c.querySelector(sel);
                if (found) return found;
            }
            return null;
        },
        querySelectorAll(sel) {
            const out = [];
            for (const c of this.children) {
                if (sel.startsWith('.') && c.className.includes(sel.slice(1))) out.push(c);
                out.push(...c.querySelectorAll(sel));
            }
            return out;
        }
    };
    return node;
}

test('connectivityStartup.js & world-book.narration.gemini.js contracts', async () => {
    // 1. connectivityStartup.js
    const lsMap = new Map([['geminiConnectionEnabled', 'false'], ['geminiServerDesiredState', 'stopped'], ['geminiServerManualStopAt', '1']]);
    const ls = { getItem: (k) => (lsMap.has(k) ? lsMap.get(k) : null), setItem: (k, v) => lsMap.set(k, String(v)) };
    const statuses = [];
    let connected = 0, reconnects = 0, resetCalls = 0;
    const winEv = new Map();
    const csWin = {
        SocketGlobalState: { WS_URL: 'ws://localhost:9085' },
        addEventListener: (t, fn) => winEv.set(t, fn),
        removeEventListener: (t) => winEv.delete(t),
        displayMessage() {},
        restoreChatFromLocalStorage: () => true,
        updatePastChatsDisplay() {},
        startContinuousReconnectAttempts: () => { reconnects += 1; },
        SocketConnectionCore: { resetConnection: () => { resetCalls += 1; } }
    };
    let fetchOk = false;
    evalMod('js/modules/gemini/client/page_initialization/page_initialization_core/connectivityStartup.js', {
        window: csWin, localStorage: ls,
        updateConnectionStatus: (s, m) => statuses.push([s, m]),
        fetch: async () => ({ ok: fetchOk, json: async () => ({ running: fetchOk, websocketReady: fetchOk }) })
    });
    const cs = csWin.PageInitializationCore.ConnectivityStartup;
    cs.preInitReset();
    cs.showInitialMessage();
    assert.equal(resetCalls, 1);
    // Disabled + manual stop
    await cs.init();
    assert.ok(statuses.some(([, m]) => /Disabled/.test(m)));
    // Enabled + offline
    lsMap.set('geminiConnectionEnabled', 'true');
    await cs.init();
    assert.equal(reconnects, 1);
    // Disabled + revive + online -> waitForSocketConnect via event
    lsMap.set('geminiConnectionEnabled', 'false');
    lsMap.delete('geminiServerManualStopAt');
    fetchOk = true;
    await cs.init();
    csWin.SocketConnectionCore.connect = () => { connected += 1; };
    winEv.get('eve:gemini-socket-ready')?.();
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(connected, 1);

    // 2. world-book.narration.gemini.js
    let activeWs = null;
    class FakeWS {
        static OPEN = 1;
        constructor(url) { this.url = url; this.readyState = 1; this.sent = []; activeWs = this; queueMicrotask(() => this.onopen?.()); }
        send(s) { this.sent.push(JSON.parse(s)); }
        close() { this.readyState = 3; this.onclose?.(); }
    }
    const narWin = {
        setTimeout, clearTimeout,
        EveWorldBookNarrationAudio: {
            SAMPLE_RATE: 24000,
            base64Bytes: (b) => Uint8Array.from(Buffer.from(b, 'base64')),
            fingerprint: (u) => `${u.length}:${u[0]}`,
            joinBytes: (arr) => Uint8Array.from(arr.flatMap((u) => [...u])),
            trimPcm: (u) => u
        }
    };
    evalMod('js/modules/features/world-book/world-book.narration.gemini.js', { window: narWin, WebSocket: FakeWS, Uint8Array });
    const nar = narWin.EveWorldBookNarrationGemini;
    const pSynth = nar.synthesize('Hello world', { geminiVoice: 'Aoede', strictVerbatim: true }, { stream: { push() {}, finish: () => ({ started: true, duplicateChunks: 0, scheduledSeconds: 0.5 }) } });
    await new Promise((r) => setTimeout(r, 10));
    activeWs.onmessage({ data: JSON.stringify({ type: 'session_ready', model: 'g-live' }) });
    activeWs.onmessage({ data: JSON.stringify({ type: 'model_migrated', to: 'g-live-2' }) });
    activeWs.onmessage({ data: JSON.stringify({ audio: Buffer.alloc(2, 1).toString('base64') }) }); // sentinel ignored
    const pcm = Buffer.alloc(128, 7).toString('base64');
    activeWs.onmessage({ data: JSON.stringify({ audio: pcm }) });
    activeWs.onmessage({ data: JSON.stringify({ audio: pcm }) }); // duplicate chunk counted
    activeWs.onmessage({ data: JSON.stringify({ type: 'transcription', text: 'Hello' }) });
    activeWs.onmessage({ data: JSON.stringify({ type: 'transcription', text: 'Hello world' }) });
    activeWs.onmessage({ data: JSON.stringify({ type: 'turn_complete' }) });
    const res = await pSynth;
    assert.equal(res.model, 'g-live-2');
    assert.equal(res.duplicateChunks, 1);
    assert.equal(res.spokenText, 'Hello world');
    nar.close('done');
});

test('messageUiCreator.js & selfTalkSettingsHandler.js contracts', async () => {
    // 1. messageUiCreator.js
    const msgWin = {
        AudioProcessingControlsAgentic: {
            TranscriptionModeState: { isExtractionEnabled: () => true },
            TranscriptionBoxParser: {
                getFirstTranscription: (t) => t.includes('<T>') ? 'Clean speech' : '',
                removeTranscriptionBoxes: (t) => t.replace(/<[^>]+>/g, '')
            }
        }
    };
    evalMod('js/modules/gemini/logs/msg_log/msg_disp/messaging_ui_core/messageUiCreator.js', {
        window: msgWin,
        document: { createElement: (t) => mkDom(t) }
    });
    const ui = msgWin.MessagingLog.MessageUiCreator;
    assert.ok(ui.createMessageContainer('YOU: hi').classList.contains('user-message'));
    assert.ok(ui.createMessageContainer('GEMINI: ok').classList.contains('gemini-message'));
    assert.equal(ui.getDynamicLabel('OK'), 'CONFIRMATION');
    assert.equal(ui.getDynamicLabel('Why?'), 'INQUIRY');
    assert.equal(ui.getDynamicLabel('x'.repeat(210)), 'DETAILED RESPONSE');
    assert.ok(ui.getDynamicLabel('neutral reply'));
    const complex = ui.createMessageContent('GEMINI: **Thinking Process**\nAnalyzing...\n\nHello there <T>speech</T>');
    assert.ok(complex.children.length >= 2);
    complex.children[0].children[0].click(); // toggle thinking block
    assert.equal(ui.createMessageContent('YOU: plain').textContent, 'plain');
    assert.ok(ui.createMessageContent('GEMINI: hello world hello world').children.length >= 1);

    // 2. selfTalkSettingsHandler.js
    const nodes = new Map();
    for (const id of [
        'selfTalkSettingsDialog', 'selfTalkSettingsButton', 'selfTalkSettingsSave', 'selfTalkSettingsCancel',
        'selfTalkPromptInput', 'selfTalkSystemMessageInput', 'selfTalkPromptList', 'systemInstructionList',
        'newPromptInput', 'newInstructionInput', 'addPromptBtn', 'addInstructionBtn',
        'baseDelayInput', 'maxDelayInput', 'exportSettingsBtn', 'importSettingsBtn', 'clearSettingsBtn', 'importSettingsInput'
    ]) {
        const el = mkDom('div', id);
        el.parentElement = { MaterialTextfield: { change() {} }, classList: { remove() {} } };
        nodes.set(id, el);
    }
    const addedItems = [];
    const lsStore = new Map([['selfTalkPrompt', 'p1'], ['selfTalkSystemMessage', 's1'], ['baseSelftalkDelay', '5000'], ['maxSelftalkDelayOffset', '2000']]);
    const stWin = {
        showConfirmWithTitle: async () => true,
        AiSelfTalkAgentic: {
            State: { prompt: '', systemMessage: '', baseDelay: 5000, maxDelayOffset: 1000 },
            Definitions: {
                addItemToList: (t, id) => addedItems.push([t, id]),
                updateCombinedText: (id) => id + '-combined',
                parseTextToItems: (t, id) => addedItems.push(['parse', t, id])
            }
        }
    };
    class FakeFR { readAsText(f) { this.onload?.({ target: { result: f.text } }); } }
    evalMod('js/modules/gemini/agentic/self_talk/ai_self_talk_features/ai_self_talk_core/selfTalkSettingsHandler.js', {
        window: stWin,
        localStorage: { getItem: (k) => lsStore.get(k) || null, setItem: (k, v) => lsStore.set(k, v), removeItem: (k) => lsStore.delete(k) },
        FileReader: FakeFR,
        displayMessage() {},
        document: { getElementById: (id) => nodes.get(id) || null, createElement: (t) => mkDom(t), body: mkDom('body') }
    });
    stWin.AiSelfTalkAgentic.UI.initializeSettingsHandler();
    nodes.get('newPromptInput').value = 'New P';
    nodes.get('addPromptBtn').click();
    nodes.get('newInstructionInput').value = 'New I';
    nodes.get('newInstructionInput').dispatch('keydown', { key: 'Enter' });
    nodes.get('selfTalkSettingsButton').click();
    nodes.get('baseDelayInput').value = '8';
    nodes.get('maxDelayInput').value = '3';
    nodes.get('selfTalkSettingsSave').click();
    assert.equal(stWin.AiSelfTalkAgentic.State.baseDelay, 8000);
    nodes.get('exportSettingsBtn').click();
    nodes.get('importSettingsBtn').click();
    nodes.get('importSettingsInput').dispatch('change', { target: { files: [{ text: JSON.stringify({ prompt: 'ImpP', systemMessage: 'ImpS', baseDelay: 6000, maxDelayOffset: 1000 }) }] } });
    nodes.get('clearSettingsBtn').click();
    await new Promise((r) => setTimeout(r, 10));
    assert.ok(addedItems.some(([t]) => t === 'New P'));
});

test('tab-nav-history.shared.actions.js & api-manager-ui-unidex.panel.js contracts', async () => {
    // 1. tab-nav-history.shared.actions.js
    const cfg = { collapsedTabs: [], showInactiveTabs: false, showSidebarDatapackBadges: true, showHiddenSidebarGroups: false, orderMode: 'auto' };
    const toasts = [];
    let sortActive = false;
    const groupsApi = {
        ensureConfigDefaults() {},
        getGroups: () => [{ id: 'g1' }],
        collapseAllGroups() {}, expandAllGroups() {},
        setShowHiddenGroups: (_v, c) => { c.showHiddenSidebarGroups = !c.showHiddenSidebarGroups; },
        getSidebarOrderMode: (c) => c.orderMode,
        setSidebarOrderMode: (m, c) => { c.orderMode = m; },
        resetManualOrder() {}
    };
    const pop = mkDom('div');
    for (const a of ['toggle-inactive', 'toggle-datapack-badges', 'toggle-hidden-groups', 'toggle-order-mode', 'toggle-sort-mode', 'reset-manual-order']) {
        const b = mkDom('button'); b._sel = `[data-tab-nav-action="${a}"]`; pop.appendChild(b);
    }
    const tnWin = {
        showToast: (m) => toasts.push(m),
        openSidebarGroupModal() {},
        EveSidebarRuntime: {
            activateHoverRevealPreview: () => true,
            queueHoverRevealDeactivation() {},
            isSidebarSortModeActive: () => sortActive,
            setSidebarSortModeActive: (v) => { sortActive = v; },
            syncSidebarSortModeUiState() {}
        },
        EveTabNavRuntime: {
            getConfigRef: () => cfg,
            getSidebarGroupsApi: () => groupsApi,
            walkWorkspaces: (fn) => fn({ id: 'ws1', subTabs: [{ id: 's1' }] }),
            saveAndRefreshSidebar() {},
            escHtml: (s) => s,
            updatePopover() {},
            scheduleHide() {}
        }
    };
    evalMod('js/modules/ui/tab-nav-history.shared.actions.js', { window: tnWin, updatePopover() {} });
    const rt = tnWin.EveTabNavRuntime;
    rt.collapseAllTabs();
    assert.deepEqual([...cfg.collapsedTabs], ['ws1']);
    rt.expandAllTabs();
    rt.toggleShowInactiveTabs();
    rt.toggleShowSidebarDatapackBadges();
    rt.createSidebarGroup();
    rt.collapseAllGroups();
    rt.expandAllGroups();
    rt.toggleShowHiddenGroups();
    assert.equal(rt.beginSidebarHoverPreview('toggle-inactive'), true);
    assert.equal(rt.beginSidebarHoverPreview('toggle-hidden-groups'), true);
    assert.equal(rt.endSidebarHoverPreview(100), true);
    rt.toggleSidebarOrderMode();
    rt.toggleSidebarSortMode();
    rt.resetManualSidebarOrder();
    rt.updateSidebarActionLabels(pop);
    assert.ok(toasts.length >= 8);

    // 2. api-manager-ui-unidex.panel.js
    const actions = [];
    const container = mkDom('div');
    const btns = [
        ['api-cache-open-source-btn', { sourceScope: 'wikipedia', sourceKey: 'Dune' }],
        ['api-cache-view-source-btn', { sourceScope: 'wikipedia', sourceKey: 'Dune' }],
        ['api-cache-view-source-btn', { sourceScope: 'fandom', sourceKey: 'dune.fandom.com' }],
        ['api-cache-refresh-source-btn', { sourceScope: 'wikipedia', sourceKey: 'Dune' }],
        ['api-cache-refresh-source-btn', { sourceScope: 'fandom', sourceKey: 'dune.fandom.com' }],
        ['api-cache-clear-source-btn', { sourceScope: 'wikipedia', sourceKey: 'Dune' }],
        ['api-cache-clear-source-btn', { sourceScope: 'fandom', sourceKey: 'dune.fandom.com' }],
        ['api-cache-load-btn', { query: 'Dune' }],
        ['api-cache-open-provider-btn', { providerKey: 'anilist', query: 'Dune' }],
        ['api-cache-refresh-group-btn', { groupKey: 'grp1' }],
        ['api-cache-clear-group-btn', { groupKey: 'grp1' }],
        ['unidex-link-source-btn', { linkScope: 'wikipedia', linkTitle: 'Dune' }],
        ['unidex-link-source-btn', { linkScope: 'fandom', linkTitle: 'Dune' }]
    ];
    for (const [cls, ds] of btns) {
        const b = mkDom('button'); b.className = cls; b.dataset = ds; container.appendChild(b);
    }
    const apWin = {
        updateSource: (s) => actions.push(['src', s]),
        CacheManager: {
            viewWikiCachedData: (k) => actions.push(['vw', k]),
            viewFandomCachedData: (k) => actions.push(['vf', k]),
            clearWikiCache: (k) => actions.push(['cw', k]),
            clearFandomCache: (k) => actions.push(['cf', k])
        },
        WikiManager: {
            reloadWikiEntryStatus: async (k) => actions.push(['rw', k]),
            reloadFandomWikiStatus: async (k) => actions.push(['rf', k]),
            addWikiEntry: (t) => actions.push(['aw', t]),
            addFandomDomain: (d) => actions.push(['af', d])
        },
        EveOS: {
            API: {
                Cache: { deleteQuery: async (q) => actions.push(['del', q]) },
                SearchInternals: {
                    ensureCategoryContext: (c) => c,
                    buildUnidexManagementMarkup: async () => '<div>markup</div>',
                    buildSourceCacheGroups: async () => [{ id: 'grp1', wikipediaEntry: { key: 'Dune' }, fandomEntry: { key: 'dune.fandom.com' }, apiEntries: [{ query: 'Dune' }] }],
                    loadCachedQuery: async (q) => actions.push(['load', q]),
                    runSearch: async (q) => actions.push(['run', q]),
                    suggestFandomDomain: (t) => t.toLowerCase() + '.fandom.com'
                }
            }
        }
    };
    const searchInput = mkDom('input', 'searchInput');
    const resultsEl = mkDom('div', 'results');
    evalMod('js/modules/features/api-search/components/api-manager-ui-unidex.panel.js', {
        window: apWin,
        document: { getElementById: (id) => (id === 'searchInput' ? searchInput : id === 'results' ? resultsEl : null) }
    });
    await apWin.EveOS.API.SearchInternals.renderUnidexPanelUI(container, 'Books', { filterQuery: '' });
    // Prevent recursive re-render from multiplying handlers during test clicks
    apWin.EveOS.API.SearchInternals.refreshPanel = () => actions.push(['refresh']);
    for (const c of container.children) c.click();
    await new Promise((r) => setTimeout(r, 15));
    assert.ok(actions.some(([k]) => k === 'del'));
    assert.ok(actions.some(([k]) => k === 'af'));
});
