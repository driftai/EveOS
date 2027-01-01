'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function runScript(rel, globals = {}) {
    const abs = path.join(ROOT, rel);
    const ctx = vm.createContext({
        console, URL, Date, Math, Set, Map, WeakSet, Promise, Error, Object, Array, Number, String, RegExp, JSON,
        CustomEvent: class { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } },
        CSS: { escape: (s) => String(s) },
        ...globals
    });
    ctx.globalThis = ctx;
    if (!ctx.window) ctx.window = ctx;
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
    return ctx;
}

function makeEl(tag = 'div', id = '') {
    const attrs = new Map();
    const classes = new Set();
    const styleProps = new Map();
    const el = {
        tagName: tag.toUpperCase(), id, className: '', textContent: '', innerText: '', innerHTML: '',
        value: '', checked: false, disabled: false, dataset: {}, children: [], parentNode: null,
        style: { setProperty: (k, v) => styleProps.set(k, v), display: '' },
        classList: {
            add: (c) => classes.add(c),
            remove: (c) => classes.delete(c),
            toggle: (c, f) => { const on = f === undefined ? !classes.has(c) : !!f; on ? classes.add(c) : classes.delete(c); return on; },
            contains: (c) => classes.has(c)
        },
        setAttribute: (k, v) => attrs.set(k, String(v)),
        getAttribute: (k) => attrs.has(k) ? attrs.get(k) : null,
        appendChild(c) { c.parentNode = el; el.children.push(c); return c; },
        closest(sel) {
            let cur = el;
            while (cur) {
                if ((sel.startsWith('.') && cur.classList.contains(sel.slice(1)))
                    || (sel === '[data-audioflix-soundlab]' && cur.dataset.audioflixSoundlab !== undefined)) return cur;
                cur = cur.parentNode;
            }
            return null;
        },
        querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
        querySelectorAll(sel) {
            const out = [];
            const walk = (n) => {
                for (const c of n.children || []) {
                    if (c._match === sel || (sel.startsWith('.') && c.classList.contains(sel.slice(1)))) out.push(c);
                    walk(c);
                }
            };
            walk(el);
            return out;
        },
        click() { el.clicked = true; }
    };
    return el;
}

test('modal-settings modular store actions & modal-category-settings actions contracts', async () => {
    // 1. modal-settings.modular.store.actions.js
    const toasts = [];
    let opMode = 'transaction-v3';
    let isHttp = true;
    const cfg = { modularGeminiMode: 'summary' };
    const layerInput = makeEl('input', 'modularLayerPathInput');
    const gemMode = makeEl('select', 'modularGeminiMode'); gemMode.value = 'full';
    let scopeInputs = { scope: 'store', workspaceId: 'main', categoryName: 'Docs', folderId: 'f1', bookmarkId: 'b1', layerPath: 'C:\\Snap' };
    const api = {
        getStorePath: async () => ({ ok: true, status: { protocol: 'transaction-v3' }, selection: { layer: 'store' }, activePath: 'C:\\Active', rootPath: 'C:\\Active' }),
        backupLayer: async () => ({ ok: true, layer: 'store', destinationPath: 'C:\\Snap', sourceFingerprint: '12:' + 'a'.repeat(64) }),
        importLayer: async () => ({ ok: true }),
        syncNow: async () => ({ ok: true }),
        pullNow: async () => ({ ok: true }),
        normalizeBookmarkFilenames: async () => ({ ok: true }),
        sendContextToGemini: async () => ({ ok: true, sent: true }),
        pickFolderPath: async () => 'C:\\LegacyOut'
    };
    const ctx = runScript('js/modules/modals/modal-settings.modular.store.actions.js', {
        window: { EveDataStore: { ModularSync: api } },
        document: { getElementById: (id) => id === 'modularLayerPathInput' ? layerInput : id === 'modularGeminiMode' ? gemMode : null },
        config: cfg,
        saveConfig: () => {},
        showToast: (m, k) => toasts.push([k, m]),
        showConfirm: async () => true,
        confirmDataPackOverwrite: async () => true,
        modularSettingsOperationMode: async () => opMode,
        getModularLayerScopeInputs: () => scopeInputs,
        pickModularLayerFolderPath: async () => 'C:\\LegacyOut',
        refreshModularLayerSelectors: () => {},
        refreshWorkspaceBackupList: () => {},
        _isHttpSettingsContext: () => isHttp,
        _activateDataPackFolderViaPicker: async () => { toasts.push(['picker', 'ok']); }
    });
    await ctx.backupModularLayerToFolder();
    assert.equal(toasts.at(-1)[0], 'success');
    opMode = 'legacy';
    await ctx.backupModularLayerToFolder();
    await ctx.importModularLayerFromFolder();
    await ctx.syncModularStateNow();
    await ctx.pullModularStateNow();
    isHttp = false;
    await ctx.pullModularStateNow();
    await ctx.normalizeModularBookmarkTitles();
    await ctx.sendModularStateToGemini();
    assert.equal(cfg.modularGeminiMode, 'full');

    // 2. modal-category-settings.actions.js
    const calls = [];
    const descInput = makeEl('input', 'categoryDescriptionInput'); descInput.value = 'Notes';
    const catWin = {
        currentCategoryCtx: 'Docs',
        EveOS: { SearchAdvanced: { DatapackView: { openGateway: (o) => calls.push(['gw', o]), openCardInternals: (...a) => calls.push(['int', a]) } } },
        EveCategorySettingsModalCore: {
            getCategorySettingsWorkspaceId: () => 'main',
            getFolderApi: () => ({ setFolderTaskMode: (...a) => calls.push(['task', a]) }),
            getHeaderButtonApi: () => ({ getCardHeaderButtonsForCategory: () => ['a'], setCardHeaderButtonsForCategory: (...a) => calls.push(['hdr', a]), setCardDescription: (...a) => calls.push(['desc', a]) }),
            getBookmarkProgressiveRevealApi: () => ({ setCardBookmarkProgressiveRevealEnabled: (...a) => calls.push(['progCard', a]), setFolderBookmarkProgressiveRevealMode: () => 'on' }),
            getClickBehaviorApi: () => ({ setCardMode: (...a) => calls.push(['clickCard', a]), setFolderMode: (...a) => calls.push(['clickFolder', a]) }),
            getPinApi: () => ({
                toggleCardPin: () => true, setCardScopeType: () => true, toggleFolderPin: () => true, setFolderScopeType: () => true,
                pinCardRootBookmarks: () => {}, unpinCardBookmarks: () => {}, pinFolderBookmarks: () => {}, unpinFolderBookmarks: () => {}
            }),
            refreshCategoryPinViews: () => calls.push(['refreshPins']),
            renderCategoryHeaderButtonSettings: () => {},
            renderCategoryBookmarkProgressiveSettings: () => {},
            renderCategoryDescriptionSettings: () => {},
            renderCategoryClickBehaviorSettings: () => {},
            renderCategoryPinSettings: () => {}
        },
        renderCategoryFolderManager: () => {},
        submitCategoryFolderCreate: () => calls.push(['submitFolder'])
    };
    runScript('js/modules/modals/modal-category-settings.actions.js', {
        window: catWin,
        document: { getElementById: () => descInput },
        showToast: () => {},
        renderDashboard: () => {}
    });
    catWin.toggleCategoryHeaderButtonSetting('b', true);
    catWin.saveCategoryClickBehaviorSetting('single');
    catWin.saveCategoryBookmarkProgressiveRevealSetting(true);
    catWin.saveCategoryDescriptionSetting();
    catWin.openCategoryStateGateway();
    catWin.openCategoryStateInternals();
    catWin.saveFolderClickBehaviorSetting('Docs', 'f1', 'double');
    catWin.saveFolderTaskModeSetting('Docs', 'f1', 'tasks');
    catWin.saveFolderBookmarkProgressiveRevealSetting('Docs', 'f1', 'on');
    catWin.toggleCategoryCardPin();
    catWin.saveCategoryCardPinScope('tab');
    catWin.toggleCategoryFolderPin('Docs', 'f1');
    catWin.saveCategoryFolderPinScope('Docs', 'f1', 'folder');
    catWin.pinCategoryRootBookmarks('Docs');
    catWin.unpinCategoryBookmarks('Docs');
    catWin.pinCategoryFolderBookmarks('Docs', 'f1');
    catWin.unpinCategoryFolderBookmarks('Docs', 'f1');
    catWin.handleCategoryFolderNameEnter({ key: 'Enter', preventDefault() {} });
    assert.ok(calls.some(([k]) => k === 'submitFolder'));
    assert.ok(calls.some(([k]) => k === 'gw'));
});

test('unidex-view.core.js & context-menus/actions.category.workspace.js contracts', async () => {
    // 1. unidex-view.core.js (fallback + full wired)
    const fallbackWin = {};
    runScript('js/modules/ui/dashboard/unidex-view.core.js', { window: fallbackWin });
    assert.deepEqual({ ...fallbackWin.UnidexView.getMatrixScope() }, { scope: 'all' });

    const opened = [];
    let stateRef = null;
    const cfg = { activeWorkspace: 'main' };
    const uWin = {
        EveConstellationMap: { openMap: (s) => opened.push(['map', s]) },
        EveMatrixWorkshop: { open: (s) => opened.push(['matrix', s]) },
        openExpandedSearchModal: (s) => opened.push(['search', s]),
        UnidexViewModules: {
            createCoreHelpers: ({ state }) => { stateRef = state; return { resetLibraryReadyWait() {} }; },
            createBuilders: () => ({}),
            createControls: () => ({ setCardsUnifiedMode: () => true, setTabsUnifiedMode: () => true, getEntriesLayoutMode: () => 'grid' }),
            createLayout: () => ({ scheduleLayoutMaintenance() {} }),
            createStages: () => ({ render() {}, resetSelection() {} }),
            createCoreNavigation: () => ({ switchWorkspaceTab() {}, selectCategory() {}, backToTabs() {}, backToCards() {} }),
            createCoreEntryActions: () => ({ openEntryDirect: () => true, openEntry: () => true, openEntryJsonState: () => true, validateEntryJsonLink: () => true })
        }
    };
    runScript('js/modules/ui/dashboard/unidex-view.core.js', { window: uWin, config: cfg, saveConfig() {}, renderDashboard() {} });
    uWin.UnidexView.setCardsUnified(true);
    uWin.UnidexView.setTabsUnified(true);
    uWin.UnidexView.setShowInactiveTabs(true);
    assert.equal(cfg.unidexShowInactiveTabs, true);
    stateRef.stage = 'cards'; stateRef.selectedWorkspaceId = 'ws1';
    assert.deepEqual({ ...uWin.UnidexView.getConstellationScope() }, { scope: 'workspace', workspaceId: 'ws1' });
    stateRef.stage = 'entries'; stateRef.selectedCategory = 'Docs';
    uWin.UnidexView.openConstellationMap();
    uWin.UnidexView.openMatrixWorkshop();
    uWin.UnidexView.openNexusSearch('ws1');
    assert.equal(opened.length, 3);

    const wrap = makeEl('div'); wrap.classList.add('unidex-tab-wrapper-frame'); wrap.setAttribute('data-subtabs-id', 'ws1');
    const grid = makeEl('div'); grid.classList.add('unidex-tab-wrap-grid');
    const subBtn = makeEl('button'); subBtn.classList.add('unidex-tab-btn'); subBtn.setAttribute('data-subtabs-id', 'sub1'); subBtn.setAttribute('data-ancestor-ids', 'ws1');
    const arrow = makeEl('span'); arrow.classList.add('unidex-subtabs-arrow'); subBtn.appendChild(arrow);
    grid.appendChild(subBtn); wrap.appendChild(grid);
    uWin.UnidexView.toggleSubTabs(wrap);
    uWin.UnidexView.toggleSubTabs(subBtn);
    const sec = makeEl('div'); sec.classList.add('unidex-subtab-section');
    const tog = makeEl('button'); tog.appendChild(makeEl('span')); tog.children[0].classList.add('unidex-subtabs-arrow'); sec.appendChild(tog);
    uWin.UnidexView.toggleCardList(tog, 's1');
    uWin.UnidexView.toggleCardSubTabs(tog, 's1');

    // 2. actions.category.workspace.js
    const wsCfg = { activeWorkspace: 'ws2', workspaces: [{ id: 'main', name: 'Main', subTabs: [] }, { id: 'ws2', name: 'Old', subTabs: [{ id: 'ws3', name: 'Child', subTabs: [] }] }] };
    const wsLinks = [{ id: 'l1', workspace: 'ws2' }, { id: 'l2', workspace: 'ws3' }];
    const allLibs = { 'main::Docs': { entries: [{ id: 'e1' }] }, 'ws2::Docs': { entries: [{ id: 'e1' }, { id: 'e2' }] }, 'ws3::Other': { entries: [{ id: 'e3' }] } };
    const wsWin = {
        eveState: { links: wsLinks },
        links: wsLinks,
        EveWorkspaceHelpers: {
            flatten: (arr) => arr.flatMap((w) => [w, ...(w.subTabs || [])]),
            findById: (arr, id) => arr.flatMap((w) => [w, ...(w.subTabs || [])]).find((w) => w.id === id),
            getDescendantIds: (w) => (w.subTabs || []).map((s) => s.id),
            removeById: (arr, id) => arr.filter((w) => w.id !== id)
        },
        EveSidebarGroups: { removeManualOrderEntry() {}, isRootWorkspace: () => true, moveRootWorkspaceToGroup: () => true },
        EveLibrary: { State: { getAllLibraries: () => allLibs }, ConnectionsAPI: { syncFromLink() {} } },
        EveBookmarkFolders: { moveWorkspaceTrees() {} },
        EveOS: { SearchAdvanced: { DatapackView: { openGateway() {} } } },
        EveContextMenuActions: {
            getSidebarGroupsApi: () => wsWin.EveSidebarGroups,
            saveAndRefreshSidebar() {},
            setWorkspaceBranchInactive: (w, v) => { w.inactive = v; },
            collapseWorkspaceBranch() {},
            findFallbackWorkspaceId: () => 'main'
        }
    };
    runScript('js/modules/ui/context-menus/actions.category.workspace.js', {
        window: wsWin, config: wsCfg, ctxWsId: 'ws2',
        showToast() {}, showConfirm: async () => true, saveConfig() {}, saveData() {},
        renderSidebar() {}, renderDashboard() {}, openWorkspaceModal() {}, closeAllMenus() {}, switchWorkspace() {}
    });
    wsWin.ctxWsAddSubTab();
    wsWin.ctxWsCreateShortcut();
    wsWin.ctxWsOpenState();
    wsWin.ctxWsEditGroup();
    wsWin.ctxWsClearGroup();
    wsWin.ctxWsToggleHideSubTabs();
    wsWin.ctxWsToggleHiddenInParent();
    wsWin.ctxWsToggleInactive();
    await wsWin.ctxWsDelete();
    assert.equal(wsLinks.every((l) => l.workspace === 'main'), true);
    assert.equal(allLibs['main::Docs'].entries.length, 2);
    assert.ok(allLibs['main::Other']);
});

test('world-book.narration.bridge, audioflix.soundlab.ui.events & autotitle-bulk contracts', async () => {
    // 1. world-book.narration.bridge.js
    const posted = [];
    const frameWin = { postMessage: (m) => posted.push(m) };
    const winEvs = new Map();
    const store = new Map();
    const nbWin = {
        addEventListener: (t, fn) => winEvs.set(t, fn),
        dispatchEvent: (ev) => { if (ev.type === 'eve:world-book-narration-settings') winEvs.get(ev.type)?.(ev); },
        EveAudioflixNative: { playVoice: async () => true, clearVoices: async () => {} },
        EveWorldBookNarrationCompanion: { open() {}, update() {} },
        EveWorldBookNarrationRuntime: { configure() {}, ownsSource: () => true, command() {}, load() {}, play() {} },
        EveWorldBook: { open() {} }
    };
    runScript('js/modules/features/world-book/world-book.narration.bridge.js', {
        window: nbWin,
        document: { querySelector: () => ({ contentWindow: frameWin }) },
        localStorage: { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) }
    });
    const br = nbWin.EveWorldBookNarrationBridge;
    br.saveSettings({ engine: 'gemini', browserVoice: 'v1', rate: 1.5 });
    br.openReader();
    winEvs.get('message')({ source: frameWin, origin: 'http://127.0.0.1:8766', data: { type: 'eve-world-book-narration-ready' } });
    winEvs.get('message')({ source: frameWin, origin: 'http://127.0.0.1:8766', data: { type: 'eve-world-book-narration-settings-change', settings: { rate: 1.2 } } });
    winEvs.get('message')({ source: frameWin, origin: 'http://127.0.0.1:8766', data: { type: 'eve-world-book-narration-play', requestId: 'p1', audio: 'AA==' } });
    winEvs.get('message')({ source: frameWin, origin: 'http://127.0.0.1:8766', data: { type: 'eve-world-book-narration-stop' } });
    winEvs.get('message')({ source: frameWin, origin: 'http://127.0.0.1:8766', data: { type: 'eve-world-book-narration-state', detail: { status: 'playing', source: { id: '1' } } } });
    winEvs.get('message')({ source: frameWin, origin: 'http://127.0.0.1:8766', data: { type: 'eve-world-book-narration-detach' } });
    winEvs.get('message')({ source: frameWin, origin: 'http://127.0.0.1:8766', data: { type: 'eve-world-book-narration-cache-stats', stats: { bytes: 10 } } });
    await new Promise((r) => setImmediate(r));
    assert.equal(br.readSource({ text: 'Chapter One' }, { local: true, autoplay: true }), true);
    assert.equal(br.broadcastCommand('play'), 1);
    assert.equal(br.readSource({ text: 'Chapter Two' }, { local: false }), true);
    winEvs.get('eve:world-book-narration-local-state')({ detail: { status: 'paused' } });
    winEvs.get('eve:world-book-frame-loading')({ detail: { target: frameWin } });
    assert.ok(posted.some((m) => m.type === 'eve-world-book-narration-result' && m.ok));

    // 2. audioflix.soundlab.ui.events.js
    const slState = { config: { bpm: 120, scale: 'C', lockedParams: { bpm: false }, autoParams: { bpm: false } }, prompts: [{ id: 'p1', text: 'ambient', weight: 0.5, locked: false }] };
    const slWin = {
        EveAudioflixSoundLabState: {
            ensure: () => slState,
            lockableParamKeys: () => ['bpm'],
            update: (patch) => Object.assign(slState, patch),
            updatePrompt: () => {}, addPrompt: () => {}, removePrompt: () => {},
            savePreset: () => {}, loadPreset: () => slState, removePreset: () => {}
        },
        EveAudioflixSoundLabEngine: {
            connect: async () => {}, disconnect: async () => {}, play: async () => {}, pause: async () => {}, stop: async () => {},
            resetContext: () => {}, rebaseDrift: () => {}, queueSteering: () => {}, setMasterVolume: () => {}, applyScene: () => {}, applySteering: async () => {}
        },
        EveAudioflixSoundLabMidi: { setEnabled: async () => {}, selectInput: async () => {} },
        EveAudioflixSoundLabPresets: { importFile: async () => {}, exportScenes: () => {} },
        EveAudioflixSoundLabReferenceScenes: { promptDjStarter: () => ({ controlView: 'knobs' }) },
        EveAudioflixSoundLabRecording: { getStatus: () => ({ recording: false }), start: async () => {}, stop: async () => {}, download: () => {}, addToLibrary: async () => {} },
        EveAudioflix: { render: () => {} }
    };
    runScript('js/modules/features/audioflix/audioflix.soundlab.ui.events.js', { window: slWin });
    const evApi = slWin.EveAudioflixSoundLabUiEvents;
    const slRoot = makeEl('div'); slRoot.dataset.audioflixSoundlab = '';
    const presetSel = makeEl('select'); presetSel._match = '[data-sf-preset-select]'; presetSel.value = 'pr1'; slRoot.appendChild(presetSel);
    const presetFile = makeEl('input'); presetFile._match = '[data-sf-field="preset-file"]'; slRoot.appendChild(presetFile);
    const knob = makeEl('div'); knob.classList.add('sonic-forge-knob-shell');
    const slider = makeEl('input'); slider.type = 'range'; slider.min = '60'; slider.max = '180'; slider.value = '130';
    slider.dataset = { sfField: 'config', sfConfig: 'bpm' }; knob.appendChild(slider); slRoot.appendChild(knob);
    assert.equal(evApi.handleInput(slider), true);
    for (const [sfField, extra] of [
        ['prompt-weight', { sfPrompt: 'p1', value: '0.8' }], ['prompt-text', { sfPrompt: 'p1', value: 'synth' }],
        ['prompt-color', { sfPrompt: 'p1', value: '#fff' }], ['prompt-cc', { sfPrompt: 'p1', value: '7' }],
        ['visualizer-mode', { value: 'bars' }], ['master-volume', { value: '0.7' }],
        ['recording-name', { value: 'take1' }], ['recording-dir', { value: 'C:\\' }],
        ['midi-enabled', { checked: true }], ['midi-input', { value: 'm1' }], ['preset-file', { files: [{}] }]
    ]) {
        const el = makeEl('input'); el.dataset = { sfField, ...(extra.sfPrompt ? { sfPrompt: extra.sfPrompt } : {}) };
        Object.assign(el, extra); slRoot.appendChild(el);
        await evApi.handleChange(el);
    }
    for (const action of ['soundlab-connect', 'soundlab-disconnect', 'soundlab-play', 'soundlab-pause', 'soundlab-stop',
        'soundlab-reset', 'soundlab-add-prompt', 'soundlab-control-view', 'soundlab-prompt-view', 'soundlab-toggle-lock',
        'soundlab-toggle-prompt-lock', 'soundlab-promptdj-starter', 'soundlab-toggle-auto', 'soundlab-remove-prompt',
        'soundlab-save-preset', 'soundlab-load-preset', 'soundlab-remove-preset', 'soundlab-export-presets',
        'soundlab-import-presets', 'soundlab-toggle-record', 'soundlab-download-recording', 'soundlab-save-recording']) {
        const t = makeEl('button'); t.dataset = { afAction: action, sfView: 'knobs', sfLock: 'bpm', sfPrompt: 'p1', sfAuto: 'bpm' };
        slRoot.appendChild(t);
        await evApi.handleAction(t);
    }

    // 3. autotitle-bulk.js
    const bulkList = makeEl('div', 'bulkTitleList');
    const bulkModal = makeEl('div', 'bulkTitleModal');
    const btnNorm = makeEl('button', 'btnRunBulkTitle');
    const btnHead = makeEl('button', 'btnRunBulkTitleLightpanda');
    const statusMap = { '1': makeEl('span'), '2': makeEl('span'), '3': makeEl('span') };
    const checks = [
        { dataset: { id: '1' }, checked: true },
        { dataset: { id: '2' }, checked: true },
        { dataset: { id: '3' }, checked: true }
    ];
    const bLinks = [
        { id: '1', title: 'Untitled', url: 'https://ok.test', workspace: 'main', category: 'Docs', coverImage: '' },
        { id: '2', title: 'https://cf.test', url: 'https://cf.test', workspace: 'main', category: 'Docs', coverImage: '' },
        { id: '3', title: 'Fail', url: 'https://fail.test', workspace: 'main', category: 'Docs', coverImage: 'img.png' }
    ];
    const bWin = {
        getTitleFromUrl: async (u) => u.includes('ok') ? { title: 'Resolved', icon: 'I', coverUrl: 'c.png' } : u.includes('cf') ? { title: 'CLOUDFLARE_BLOCK' } : null,
        getTitleFromUrlHeadless: async () => ({ browserFallbackBlocked: true, isFallback: true, cookieFileExists: false })
    };
    runScript('js/modules/features/autotitle/autotitle-bulk.js', {
        window: bWin, links: bLinks, config: { activeWorkspace: 'main' },
        document: {
            createElement: (t) => makeEl(t),
            getElementById: (id) => ({ bulkTitleList: bulkList, bulkTitleModal: bulkModal, btnRunBulkTitle: btnNorm, btnRunBulkTitleLightpanda: btnHead, 'status-1': statusMap['1'], 'status-2': statusMap['2'], 'status-3': statusMap['3'] }[id] || null),
            querySelectorAll: (s) => s.includes(':checked') ? checks.filter((c) => c.checked) : checks
        },
        showToast() {}, saveData() {}, closeModals() {}, setTimeout: (fn) => { fn(); return 1; }
    });
    bWin.openBulkTitleModal('Docs');
    bWin.selectUntitledBulkTitle();
    bWin.selectNoCoverBulkTitle();
    bWin.toggleAllBulkTitle(true);
    await bWin.runBulkTitleUpdate();
    assert.equal(bLinks[0].title, 'Resolved');
    assert.equal(statusMap['2'].innerText, 'BLOCK');
    await bWin.runBulkTitleUpdateLightpanda();
    assert.equal(statusMap['1'].innerText, 'BLOCK');
});
