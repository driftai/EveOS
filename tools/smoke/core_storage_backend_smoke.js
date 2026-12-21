const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');
const { observeSavedThemeAtBoot, assertSavedThemeAtBoot } = require('./helpers/theme_boot_contract');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const FILE_URL = 'file:///' + path.join(REPO_ROOT, 'EveOS.html').replace(/\\/g, '/');
const ARTIFACT = path.join(REPO_ROOT, 'data', 'runtime', 'smoke-results', 'core-storage-backend.json');
const evidence = { ok: false, phase: 'startup', scenarios: {} };

async function waitForApp(page) {
    try {
        await page.waitForFunction(() => (
            typeof window.saveData === 'function'
            && typeof window.saveConfig === 'function'
            && !!window.EveCoreStorage
            && !!document.getElementById('notes-area')
            // Script/DOM availability precedes asynchronous IndexedDB hydration.
            && window.__eveCoreDataLoaded === true
            && window.__eveCoreDataLoading === false
        ), undefined, { timeout: 180000 });
    } catch (error) {
        evidence.readinessFailure = await page.evaluate(() => ({
            loaded: window.__eveCoreDataLoaded === true,
            loading: window.__eveCoreDataLoading === true,
            summary: window.__eveLastCoreDataLoadSummary || null,
            storageStatus: window.EveCoreStorage?.getStatus?.() || null,
            title: typeof links !== 'undefined' ? links?.[0]?.title || '' : '',
            userName: typeof config !== 'undefined' ? config?.userName || '' : '',
            notes: document.getElementById('notes-area')?.value || ''
        })).catch(() => null);
        throw error;
    }
}

async function waitForIndexedDbKeys(page, requiredKeys, timeoutMs = 30000) {
    const startedAt = Date.now();
    while (Date.now() - startedAt < timeoutMs) {
        const ready = await page.evaluate(async (keys) => {
            if (!window.IDBStore || typeof window.IDBStore.get !== 'function') return false;
            const values = await Promise.all(keys.map((key) => window.IDBStore.get(key)));
            return values.every((value) => value !== undefined);
        }, requiredKeys);
        if (ready) return;
        await page.waitForTimeout(200);
    }
    throw new Error(`Timed out waiting for IndexedDB keys: ${JSON.stringify(requiredKeys)}`);
}

async function runIndexedDbScenario(browser) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    const page = await context.newPage();

    await page.goto(FILE_URL, { waitUntil: 'load', timeout: 240000 });
    await waitForApp(page);

    await page.evaluate(async () => {
        localStorage.clear();
        if (window.IDBStore?.clear) {
            await window.IDBStore.clear();
        }
        links = [];
        bookmarkFolders = {};
        quickPins = [];
        window.constellationDetachedChains = {};
        config = { ...(config || {}) };
        const notesArea = document.getElementById('notes-area');
        if (notesArea) notesArea.value = '';
    });

    await page.evaluate(async () => {
        links = [{
            id: 101,
            title: 'Alpha Link',
            url: 'https://example.com/alpha',
            category: 'Start',
            done: false,
            workspace: 'main'
        }];
        bookmarkFolders = {
            Start: [{
                id: 'folder-1',
                name: 'Pinned Cluster',
                links: [101]
            }]
        };
        quickPins = [{ id: 101, title: 'Alpha Link' }];
        window.constellationDetachedChains = {
            detached: [{ id: 'chain-1', label: 'Detached' }]
        };
        config = {
            ...(config || {}),
            userName: 'Drift Core',
            themeMode: 'light',
            theme: 'custom', // Stale legacy choice must not override the current setting.
            accent: '#22c55e',
            bgColor: '#101922',
            cardColor: '#1a2530',
            popupColor: '#16202a'
        };
        const notesArea = document.getElementById('notes-area');
        if (notesArea) notesArea.value = 'IDB notes payload';
        await saveData({ immediate: true, skipRender: true, skipSuggestions: true });
        await saveConfig();
        saveNotes();
    });

    await waitForIndexedDbKeys(page, [
        'core_eveV22Data',
        'core_eveV22BookmarkFolders',
        'core_eveV22QuickPins',
        'core_eveV22ConstellationDetached',
        'core_eveV22Config',
        'core_eveV22Notes'
    ]);

    const beforeReload = await page.evaluate(async () => {
        const staleNote = window.EveNotesStorage.captureWriter();
        EveStorageRuntime.retireOrdinaryWriteIntents();
        if (await staleNote('Retired writer contents') || await IDBStore.get('core_eveV22Notes') !== 'IDB notes payload')
            throw Error('A deferred Notes writer acquired a new token after retirement');
        const snapshotSaved = await window.EveChronosEngine.captureSnapshot();
        const idbKeys = await window.IDBStore.keys();
        const localSnapshotCount = Object.keys(localStorage).filter(key => key.startsWith('eveos_pulse_snapshot_')).length;
        const dbPrefix = 'core_eveos_pulse_snapshot_', localPrefix = 'eveos_pulse_snapshot_';
        const durable = { timestamp:101, links:[{id:'durable'}] }, incoming = { timestamp:101, links:[{id:'legacy'}] };
        const identical = { timestamp:102, links:[{id:'identical'}] };
        if (!await IDBStore.set(dbPrefix+101,durable) || !await IDBStore.set(dbPrefix+102,identical))
            throw Error('Could not seed Chronos conflict controls');
        localStorage.setItem(localPrefix+101,JSON.stringify(incoming));
        localStorage.setItem(localPrefix+102,JSON.stringify(identical));
        const snapshots = await EveChronosEngine.getSnapshots(), collision = snapshots.find(row => row.time===101);
        const conflictPreserved = collision?.retainedLegacyKey===localPrefix+101 &&
            JSON.stringify(await IDBStore.get(dbPrefix+101))===JSON.stringify(durable) &&
            localStorage.getItem(localPrefix+101)===JSON.stringify(incoming);
        const equalCopySettled = localStorage.getItem(localPrefix+102)===null &&
            JSON.stringify(await IDBStore.get(dbPrefix+102))===JSON.stringify(identical);
        const ambiguousRestoreRefused = !await EveChronosEngine.restoreSnapshot(101);
        if (!conflictPreserved || !equalCopySettled || !ambiguousRestoreRefused)
            throw Error('Chronos did not preserve differing inputs and settle the exact matching copy');
        return {
            chronos: { conflictPreserved, equalCopySettled, ambiguousRestoreRefused },
            storageStatus: window.EveCoreStorage.getStatus(),
            idbKeys: idbKeys.filter((key) => String(key || '').startsWith('core_')).sort(),
            legacyLinksPresent: localStorage.getItem('eveV22Data') !== null,
            legacyConfigPresent: localStorage.getItem('eveV22Config') !== null,
            themeBootPresent: localStorage.getItem('eveV22ThemeBoot') !== null,
            snapshotSaved,
            localSnapshotCount
        };
    });

    await observeSavedThemeAtBoot(page);
    await page.reload({ waitUntil: 'load', timeout: 240000 });
    await waitForApp(page);

    const afterReload = await page.evaluate(() => ({
        title: Array.isArray(links) && links[0] ? links[0].title : '',
        userName: config?.userName || '',
        notes: document.getElementById('notes-area')?.value || ''
    }));
    await assertSavedThemeAtBoot(page);
    await context.close();
    return { beforeReload, afterReload };
}

async function runFallbackScenario(browser) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    await context.addInitScript(() => {
        Object.defineProperty(window, 'indexedDB', {
            configurable: true,
            enumerable: true,
            get() {
                return undefined;
            }
        });
    });
    const page = await context.newPage();

    await page.goto(FILE_URL, { waitUntil: 'load', timeout: 240000 });
    await waitForApp(page);

    await page.evaluate(() => {
        localStorage.clear();
        links = [];
        bookmarkFolders = {};
        quickPins = [];
        window.constellationDetachedChains = {};
        config = { ...(config || {}) };
        const notesArea = document.getElementById('notes-area');
        if (notesArea) notesArea.value = '';
    });

    await page.evaluate(async () => {
        links = [{
            id: 202,
            title: 'Fallback Link',
            url: 'https://example.com/fallback',
            category: 'Start',
            done: false,
            workspace: 'main'
        }];
        bookmarkFolders = {
            Start: [{
                id: 'folder-2',
                name: 'Fallback Folder',
                links: [202]
            }]
        };
        quickPins = [{ id: 202, title: 'Fallback Link' }];
        window.constellationDetachedChains = {
            detached: [{ id: 'chain-2', label: 'Fallback Detached' }]
        };
        config = {
            ...(config || {}),
            userName: 'Fallback Drift',
            theme: 'light'
        };
        const notesArea = document.getElementById('notes-area');
        if (notesArea) notesArea.value = 'Fallback notes payload';
        await saveData({ immediate: true, skipRender: true, skipSuggestions: true });
        await saveConfig();
        saveNotes();
    });

    await page.waitForFunction(() => {
        return localStorage.getItem('eveV22Data') !== null
            && localStorage.getItem('eveV22Config') !== null
            && localStorage.getItem('eveV22Notes') !== null;
    }, undefined, { timeout: 30000 });

    const beforeReload = await page.evaluate(async () => ({
        storageStatus: window.EveCoreStorage.getStatus(),
        legacyLinksPresent: localStorage.getItem('eveV22Data') !== null,
        legacyConfigPresent: localStorage.getItem('eveV22Config') !== null,
        themeBootPresent: localStorage.getItem('eveV22ThemeBoot') !== null,
        snapshotSaved: await window.EveChronosEngine.captureSnapshot(),
        localSnapshotCount: Object.keys(localStorage).filter((key) => key.startsWith('eveos_pulse_snapshot_')).length
    }));

    await page.reload({ waitUntil: 'load', timeout: 240000 });
    await waitForApp(page);

    const afterReload = await page.evaluate(() => ({
        title: Array.isArray(links) && links[0] ? links[0].title : '',
        userName: config?.userName || '',
        notes: document.getElementById('notes-area')?.value || ''
    }));

    await context.close();
    return { beforeReload, afterReload };
}

async function runLateAcknowledgementScenario(browser, kind) {
    const context = await browser.newContext({ serviceWorkers: 'block' });
    const origin = 'http://127.0.0.1:49137';
    try {
        await context.route('**/*', route => route.request().url() === origin + '/'
            ? route.fulfill({ contentType: 'text/html', body: '<!doctype html><title>Storage acknowledgement fixture</title>' })
            : route.abort());
        const setup = async () => {
            const page = await context.newPage();
            await page.goto(origin + '/');
            for (const name of ['indexeddb-store.js','storage.runtime.shared.js','storage.runtime.backend.js','storage.runtime.io.js']) {
                await page.addScriptTag({ path: path.join(REPO_ROOT, 'js/modules/core', name) });
            }
            await page.evaluate(() => window.IDBStore.init().then(() => null));
            return page;
        };
        const writer = await setup(), peer = await setup();
        const direct = kind === 'json' ? await exerciseDirectFallback(writer, peer) : null;
        await writer.evaluate(type => {
            localStorage.setItem('fixture-legacy', 'retain original alias');
            localStorage.setItem('fixture-mirror', 'retain original mirror');
            const db = window.IDBStore, set = db.set;
            const release = new Promise(resolve => { window.releaseAcknowledgement = resolve; });
            db.set = async function (key, value, options) {
                const result = await set.call(this, key, value, options);
                if (key === 'core_fixture-write') {
                    window.fixtureCommitted = result;
                    await release;
                }
                return result;
            };
            const store = window.EveCoreStorage;
            window.fixtureCompletion = type === 'json'
                ? store.saveJson('fixture-write',{value:'accepted-before-hold'},
                    { cleanupLocalKeys:['fixture-legacy'],mirrorLocalKey:'fixture-mirror',mirrorValue:{stale:true} })
                : store.saveText('fixture-write','accepted-before-hold',{localFallbackKey:'fixture-legacy'});
        },kind);
        await writer.waitForFunction(() => window.fixtureCommitted === true);
        await peer.evaluate(() => navigator.locks.request('eve.modular.selection-resolution.v1', {mode:'exclusive'}, async () => {
            // Synthetic terminal marker in this disposable origin. The full
            // selection fixture separately qualifies the real promotion path.
            const db = await window.IDBStore.init();
            await new Promise((resolve,reject) => {
                const tx = db.transaction('keyval','readwrite');
                tx.oncomplete = resolve;
                tx.onabort = () => reject(tx.error);
                tx.objectStore('keyval').add({ fixture:true },'eve.modular.selection.terminal.v1');
            });
        }));
        const theme = await peer.evaluate(async () => {
            localStorage.setItem('eveV22ThemeBoot','original theme mirror');
            const result = await window.EveCoreStorage.syncThemeBootConfig({theme:'dark'});
            return [result,localStorage.getItem('eveV22ThemeBoot')];
        });
        assert.deepEqual(theme,[false,'original theme mirror']);
        const result = await writer.evaluate(async () => {
            window.releaseAcknowledgement();
            return {
                acknowledgement: await window.fixtureCompletion,
                value: await window.IDBStore.get('core_fixture-write'),
                alias: localStorage.getItem('fixture-legacy'),
                mirror: localStorage.getItem('fixture-mirror'),
                reason: window.__eveCoreStartupHold?.reason
            };
        });
        assert.deepEqual(result.value,kind === 'json' ? {value:'accepted-before-hold'} : 'accepted-before-hold');
        assert.equal(result.acknowledgement,false);
        assert.equal(result.alias,'retain original alias');
        assert.equal(result.mirror,'retain original mirror');
        assert.equal(result.reason,'terminal-epoch-requires-admission');
        return { preserved:true, persistedBeforeHold:true, direct };
    } finally {
        await context.close();
    }
}

async function exerciseDirectFallback(page, peer) {
    await page.evaluate(() => {
        window.EveLibrary = { State: {
            getAllLibraries: () => ({ Start: { entries: [] } }), setAllLibraries() {}
        } };
        // Reproduce a partial module load with the backend guard available.
        window.fixtureCoreStorage = window.EveCoreStorage;
        window.EveCoreStorage = null;
        window.EveStorageRuntime.coreStorage = null;
    });
    for (const file of ['core/storage.js','features/library/library-storage.js',
        'features/library/library-connections-components/lc-state.js']) {
        await page.addScriptTag({path:path.join(REPO_ROOT,'js/modules',file)});
    }
    const save = name => page.evaluate(async name => {
        const library = window.EveLibrary;
        return [
            await persistConfigCapture(null,{userName:name}),
            await library.Storage.saveLibrary({skipBackup:true}),
            await library.ConnectionsCore.setAll([{linkId:name}],{immediate:true})
        ];
    }, name);
    const snapshot = () => page.evaluate(() => ['eveV22Config','eveLibraryData','eveLibraryConnections']
        .map(key => localStorage.getItem(key)));
    assert.deepEqual(await save('before selection'),[true,true,true]);
    const before = await snapshot();
    await peer.evaluate(() => new Promise(resolve => {
        window.directLockDone = navigator.locks.request('eve.modular.selection-resolution.v1',{mode:'exclusive'}, () => {
            return new Promise(release => { window.releaseDirectLock = release; resolve(); });
        });
    }));
    try {
        assert.deepEqual(await save('while selection owns lock'),[false,false,false]);
        assert.deepEqual(await snapshot(),before);
    } finally {
        await peer.evaluate(async () => { window.releaseDirectLock(); await window.directLockDone; });
    }
    assert.deepEqual(await save('after selection releases lock'),[true,true,true]);
    await page.evaluate(() => {
        window.EveCoreStorage = window.fixtureCoreStorage;
        window.EveStorageRuntime.coreStorage = window.fixtureCoreStorage;
    });
    return { config:true, library:true, connections:true };
}

async function main() {
    const browser = await chromium.launch({ headless: true });
    try {
        evidence.phase = 'indexeddb';
        const indexedDbScenario = await runIndexedDbScenario(browser);
        evidence.scenarios.indexedDbScenario = indexedDbScenario;
        evidence.phase = 'localstorage-fallback';
        const fallbackScenario = await runFallbackScenario(browser);
        evidence.scenarios.fallbackScenario = fallbackScenario;
        evidence.phase = 'assertions';

        if (indexedDbScenario.beforeReload.storageStatus.backend !== 'indexeddb' || indexedDbScenario.beforeReload.storageStatus.degraded) {
            throw new Error(`Expected IndexedDB backend for normal scenario: ${JSON.stringify(indexedDbScenario.beforeReload.storageStatus)}`);
        }
        if (!indexedDbScenario.beforeReload.idbKeys.includes('core_eveV22Data') || !indexedDbScenario.beforeReload.idbKeys.some((key) => key.startsWith('core_eveos_pulse_snapshot_'))) {
            throw new Error(`Expected core state and Chronos snapshot in IndexedDB: ${JSON.stringify(indexedDbScenario.beforeReload.idbKeys)}`);
        }
        if (indexedDbScenario.beforeReload.legacyLinksPresent || indexedDbScenario.beforeReload.legacyConfigPresent) {
            throw new Error(`Expected heavy legacy localStorage keys to be cleaned after IndexedDB save: ${JSON.stringify(indexedDbScenario.beforeReload)}`);
        }
        if (!indexedDbScenario.beforeReload.themeBootPresent) {
            throw new Error('Expected theme boot mirror to remain in localStorage');
        }
        if (!indexedDbScenario.beforeReload.snapshotSaved || indexedDbScenario.beforeReload.localSnapshotCount !== 0) {
            throw new Error(`Expected Chronos to save snapshots only to IndexedDB in normal mode: ${JSON.stringify(indexedDbScenario.beforeReload)}`);
        }
        if (indexedDbScenario.afterReload.title !== 'Alpha Link' || indexedDbScenario.afterReload.userName !== 'Drift Core' || indexedDbScenario.afterReload.notes !== 'IDB notes payload') {
            throw new Error(`Expected IndexedDB state to restore after reload: ${JSON.stringify(indexedDbScenario.afterReload)}`);
        }

        if (fallbackScenario.beforeReload.storageStatus.backend !== 'localstorage' || !fallbackScenario.beforeReload.storageStatus.degraded) {
            throw new Error(`Expected degraded localStorage backend when IndexedDB is unavailable: ${JSON.stringify(fallbackScenario.beforeReload.storageStatus)}`);
        }
        if (!fallbackScenario.beforeReload.legacyLinksPresent || !fallbackScenario.beforeReload.legacyConfigPresent || !fallbackScenario.beforeReload.themeBootPresent) {
            throw new Error(`Expected localStorage fallback keys when IndexedDB is unavailable: ${JSON.stringify(fallbackScenario.beforeReload)}`);
        }
        if (fallbackScenario.beforeReload.snapshotSaved !== false || fallbackScenario.beforeReload.localSnapshotCount !== 0) {
            throw new Error(`Expected Chronos snapshots to stay disabled in fallback mode: ${JSON.stringify(fallbackScenario.beforeReload)}`);
        }
        if (fallbackScenario.afterReload.title !== 'Fallback Link' || fallbackScenario.afterReload.userName !== 'Fallback Drift' || fallbackScenario.afterReload.notes !== 'Fallback notes payload') {
            throw new Error(`Expected localStorage fallback state to restore after reload: ${JSON.stringify(fallbackScenario.afterReload)}`);
        }

        for (const kind of ['json','text']) {
            evidence.phase = 'late-' + kind + '-acknowledgement';
            evidence.scenarios[evidence.phase] = await runLateAcknowledgementScenario(browser, kind);
        }
        evidence.ok = true;
        evidence.phase = 'complete';
        console.log('CORE_STORAGE_BACKEND_SMOKE_OK 4/4');
    } finally {
        await browser.close();
    }
}

main().catch((error) => {
    evidence.ok = false;
    evidence.error = String(error?.stack || error);
    console.error(`CORE_STORAGE_BACKEND_SMOKE_FAIL ${evidence.phase} artifact=${ARTIFACT}`);
    console.error(evidence.error.split(/\r?\n/).slice(0, 40).join('\n'));
    process.exitCode = 1;
}).finally(() => {
    fs.mkdirSync(path.dirname(ARTIFACT), { recursive: true });
    fs.writeFileSync(ARTIFACT, JSON.stringify(evidence, null, 2));
});
