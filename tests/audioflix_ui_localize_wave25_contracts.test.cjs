'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

test('AudioFlix audioflix.ui.actions.localize.js: all 20 localize, folder-grant, nexus & classifier actions', async () => {
    const stateUpdates = [];
    const removedFolders = [];
    const reconciled = [];
    const toggledSections = [];
    let searchOpened = 0;
    let fsSupported = true;
    let addFolderErr = null;
    let auditRes = { checked: 5, missing: 1, verified: 4, unverified: 0 };
    let promptAnswer = 'Ambient';

    const ctx = vm.createContext({
        Object, Array, Set, Map, String, Number, Boolean, Promise, Error,
        openExpandedSearchModal: () => { searchOpened += 1; },
        showPrompt: async () => promptAnswer,
        EveAudioflixState: {
            ensure: () => ({ musicPortConnections: [{ folder: 'OST', browserFolderId: '' }] }),
            update: (patch, reason) => stateUpdates.push([patch, reason]),
        },
        EveAudioflixFsPorts: {
            supported: () => fsSupported,
            addFolder: async (opts) => {
                if (addFolderErr) throw addFolderErr;
                return { id: opts.id || 'fs-1', nickname: opts.nickname || 'OST' };
            },
            removeFolder: async (id) => { removedFolders.push(id); },
            reconcile: async () => { reconciled.push(true); },
            clearPathCache: () => {},
        },
        EveAudioflixLocalize: {
            auditScopeDiskStatus: async () => auditRes,
            getScopeDir: () => 'C:/Music/OST',
            recalibrateScopePath: async (_s, _k, dir) => ({ ok: true, recalibrated: 3, total: 3, targetDir: dir }),
        },
        EveAudioflixNexusUi: {
            toggleSection: (sec) => toggledSections.push(sec),
        },
        EveAudioflixClassifiers: {
            removeManual: (name) => ({ ok: name === 'OldTag' }),
            renameManual: (oldN, newN) => ({ ok: oldN === 'Chill' && newN === 'Ambient' }),
        },
    });
    ctx.window = ctx;
    const abs = path.join(ROOT, 'js/modules/features/audioflix/audioflix.ui.actions.localize.js');
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });

    let rerenders = 0;
    let transientRerenders = 0;
    let loadedPorts = 0;
    let closed = 0;
    const bag = {
        playbackStatus: '',
        rerender: () => { rerenders += 1; },
        rerenderTransient: () => { transientRerenders += 1; },
        loadPortedSounds: async () => { loadedPorts += 1; },
        close: () => { closed += 1; },
    };
    const handle = ctx.EveAudioflixUiActionsLocalize.create(bag);
    const target = (ds = {}, extra = {}) => ({ dataset: ds, closest: () => null, ...extra });

    // Unsupported FS browser guards
    fsSupported = false;
    assert.equal(await handle(target(), 'grant-music-folder'), true);
    assert.match(bag.playbackStatus, /cannot grant folder access/i);
    assert.equal(await handle(target(), 'regrant-music-folder'), true);
    assert.equal(await handle(target(), 'grant-localize-folder'), true);

    // Supported FS grants, tieMusicFolderGrant, AbortError handling, regrant, remove
    fsSupported = true;
    assert.equal(await handle(target({ afFolder: 'OST', afNickname: 'OST' }), 'grant-music-folder'), true);
    assert.equal(stateUpdates[0][1], 'audioflix-music-port-browser-link');
    assert.match(bag.playbackStatus, /Granted "OST"/);

    addFolderErr = Object.assign(new Error('abort'), { name: 'AbortError' });
    assert.equal(await handle(target(), 'grant-music-folder'), true);
    assert.match(bag.playbackStatus, /cancelled/i);
    addFolderErr = null;

    assert.equal(await handle(target({ afId: 'fs-1', afNickname: 'OST' }), 'regrant-music-folder'), true);
    assert.match(bag.playbackStatus, /Re-granted/);
    assert.equal(await handle(target({ afId: 'fs-1' }), 'remove-music-fsport'), true);
    assert.deepEqual(removedFolders, ['fs-1']);

    // grant-localize-folder verified vs unverified
    assert.equal(await handle(target({ afScope: 'folder', afKey: 'OST' }), 'grant-localize-folder'), true);
    assert.match(bag.playbackStatus, /verified 4 local track/);
    auditRes = { checked: 5, missing: 0, verified: 2, unverified: 3 };
    assert.equal(await handle(target({ afScope: 'library' }), 'grant-localize-folder'), true);
    assert.match(bag.playbackStatus, /3 track\(s\) remain outside/);

    // Form/list/group/nexus/section toggles
    assert.equal(await handle(target({ afScope: 'folder', afKey: 'OST' }), 'toggle-localize-form'), true);
    assert.equal(bag.localizeFormOpen.open, true);
    assert.equal(await handle(target({ afScope: 'folder', afKey: 'OST' }), 'toggle-localize-form'), true);
    assert.equal(bag.localizeFormOpen.open, false);

    assert.equal(await handle(target({ afScope: 'library', afKey: '' }), 'toggle-missing-list'), true);
    assert.equal(bag.missingListOpen.open, true);
    assert.equal(await handle(target({ afScope: 'library', afKey: '' }), 'toggle-missing-list'), true);
    assert.equal(bag.missingListOpen.open, false);

    assert.equal(await handle(target(), 'open-nexus-search'), true);
    assert.equal(closed, 1);
    assert.equal(searchOpened, 1);

    assert.equal(await handle(target({ afGroup: 'g1' }), 'toggle-group-paths'), true);
    assert.equal(bag.groupPathsOpen.open, true);
    assert.equal(await handle(target({ afGroup: 'g1', afScope: 'group' }), 'toggle-group-paths-scope'), true);
    assert.equal(bag.groupPathsScopesOpen.g1.group, true);

    assert.equal(await handle(target({ afType: 'music' }), 'toggle-nexus'), true);
    assert.equal(bag.nexusState.open, true);
    assert.equal(await handle(target({ afFacet: 'rock' }), 'nexus-facet'), true);
    assert.equal(bag.nexusState.facet, 'rock');
    assert.equal(await handle(target({ afFacet: 'rock' }), 'nexus-facet'), true);
    assert.equal(bag.nexusState.facet, '');
    assert.equal(await handle(target({ afSection: 'artists' }), 'toggle-nexus-section'), true);
    assert.deepEqual(toggledSections, ['artists']);

    // Disk audit + recalibrate scope path
    assert.equal(await handle(target({ afScope: 'library' }), 'audit-scope-disk'), true);
    await new Promise((r) => setImmediate(r));
    assert.match(bag.playbackStatus, /Could not verify 3 local track/);

    const formStub = { querySelector: () => ({ value: 'D:/Music/OST' }) };
    assert.equal(await handle(target({ afScope: 'folder', afKey: 'OST' }, { closest: () => formStub }), 'recalibrate-scope-path'), true);
    await new Promise((r) => setImmediate(r));
    assert.match(bag.playbackStatus, /Recalibrated 3\/3/);

    // Music port form & classifier actions
    assert.equal(await handle(target(), 'toggle-music-port-form'), true);
    assert.equal(bag.musicPortFormOpen, true);
    assert.equal(await handle(target(), 'toggle-classifier-manager'), true);
    assert.equal(bag.classifierManagerOpen, true);
    assert.equal(await handle(target({ afClassifierId: 'c1' }), 'open-classifier-detail'), true);
    assert.equal(bag.classifierDetailId, 'c1');
    assert.equal(await handle(target({ afClassifierId: 'c1' }), 'open-classifier-detail'), true);
    assert.equal(bag.classifierDetailId, '');
    assert.equal(await handle(target(), 'toggle-classifier-row'), true);
    assert.equal(bag.classifierRowOpen, true);
    assert.equal(await handle(target({ afClassifier: 'OldTag' }), 'remove-classifier'), true);
    assert.match(bag.playbackStatus, /Removed classifier "OldTag"/);
    assert.equal(await handle(target({ afClassifier: 'Chill' }), 'rename-classifier'), true);
    assert.match(bag.playbackStatus, /Renamed classifier to "Ambient"/);

    // Unrecognized action returns false
    assert.equal(await handle(target(), 'nonexistent-action'), false);
    assert.ok(rerenders >= 10);
    assert.ok(transientRerenders >= 4);
    assert.ok(loadedPorts >= 5);
});
