const fs = require('fs');
const path = require('path');
const vm = require('vm');

const repoRoot = path.resolve(__dirname, '..', '..');

function readModule(relativePath) {
    return fs.readFileSync(path.join(repoRoot, relativePath), 'utf8');
}

function createContext() {
    const metrics = {
        syncCalls: 0,
        initialSyncCompleted: false,
        initialSyncForce: null,
        syncAtBackup: null,
        backupCalls: [],
        folderFallbackCalls: 0,
        toasts: [],
        persistedPath: ''
    };

    const context = {
        console,
        Date,
        JSON,
        Math,
        Object,
        Array,
        String,
        Number,
        Boolean,
        RegExp,
        Promise,
        setTimeout,
        clearTimeout,
        Blob,
        URL: {
            createObjectURL() {
                throw new Error('JSON fallback should not run during store-route smoke');
            }
        },
        showToast(message, type) {
            metrics.toasts.push([message, type]);
        },
        document: {
            createElement() {
                return {
                    click() {
                        throw new Error('JSON fallback should not run during store-route smoke');
                    }
                };
            }
        },
        window: {
            location: {
                protocol: 'http:',
                hostname: 'localhost'
            },
            showDirectoryPicker: async () => {
                metrics.folderFallbackCalls += 1;
                throw new Error('Browser folder fallback should not run during store-route smoke');
            },
            EveDataStore: {
                Store: {
                    captureState() {
                        return {
                            bookmarks: {
                                links: [],
                                config: {
                                    activeWorkspace: 'main',
                                    workspaces: [{ id: 'main', name: 'Main', icon: 'folder' }]
                                }
                            },
                            library: { categories: {}, connections: [] },
                            knowledge: { scopedStorage: {} }
                        };
                    }
                },
                ModularSync: {
                    async getStoreOperationMode() { return 'legacy'; },
                    async prepareRestoreGenerationGuard() { return async () => ({ ok: true }); },
                    async syncNow(force) {
                        metrics.syncCalls += 1;
                        if (metrics.syncCalls === 1) {
                            metrics.initialSyncForce = force;
                            await Promise.resolve();
                            metrics.initialSyncCompleted = true;
                        }
                        return { ok: true };
                    },
                    async backupLayer(options) {
                        metrics.syncAtBackup = { completed: metrics.initialSyncCompleted, force: metrics.initialSyncForce };
                        metrics.backupCalls.push({ ...(options || {}) });
                        return {
                            ok: true,
                            summary: {
                                tabs: 3,
                                cards: 7,
                                bookmarks: 21
                            },
                            destinationPath: 'C:/Backups/EvePack'
                        };
                    }
                }
            },
            EveDataTransfer: {
                sharedReady: true,
                exportReady: true,
                importReady: true,
                importActionsReady: true,
                getDataStore() {
                    return context.window.EveDataStore.Store;
                },
                getAppConfig() {
                    return {
                        activeWorkspace: 'main',
                        workspaces: [{ id: 'main', name: 'Main', icon: 'folder' }]
                    };
                },
                getAppLinks() {
                    return [];
                },
                exportFullBackupAsFolder: async () => {
                    metrics.folderFallbackCalls += 1;
                    throw new Error('Browser folder fallback should not run during store-route smoke');
                },
                async requireLayerDestinationPath() {
                    return 'C:/Backups';
                },
                persistLayerDestinationPath(nextPath) {
                    metrics.persistedPath = String(nextPath || '');
                }
            }
        }
    };

    context.window.window = context.window;
    context.window.document = context.document;
    context.globalThis = context;
    context.self = context.window;
    return { context: vm.createContext(context), metrics };
}

async function checkRestoreAcknowledgements(context, metrics) {
    const source = 'js/modules/features/data-transfer/data-transfer.shared.restore.js';
    vm.runInContext(readModule(source), context, { filename: source });
    const window = context.window;
    let reloads = 0, coreWrites = 0, configWrites = 0;
    context.location = { reload: () => { reloads++; } };
    const restore = window.EveDataTransfer.persistAndReloadAfterRestore;
    const check = (ok, label) => { if (!ok) throw new Error('Restore acknowledgement: ' + label); };
    const initialSyncs = metrics.syncCalls;
    window.saveData = async () => { coreWrites++; return false; };
    window.saveConfig = async () => { configWrites++; return true; };
    check((await restore()).ok === false && configWrites === 0, 'failed data write stopped persistence');
    window.saveData = async () => true;
    window.saveConfig = async () => false;
    check((await restore()).ok === false, 'failed configuration write refused');
    window.saveConfig = async () => { throw new Error('synthetic failed write'); };
    check((await restore()).ok === false, 'rejected write refused');
    delete window.saveConfig;
    check((await restore()).ok === false, 'missing owner refused');
    window.saveConfig = async () => true;
    window.__eveCoreStartupHold = true;
    window.saveData = async () => { coreWrites++; return true; };
    check((await restore()).ok === false && coreWrites === 1, 'startup hold prevented owner writes');
    window.__eveCoreStartupHold = false;

    window.saveData = async () => true;
    window.saveConfig = async () => true;
    let connectionWrites = 0;
    const library = {Storage:{saveLibrary:async () => undefined},
        ConnectionsAPI:{saveConnections:async () => { connectionWrites++; return true; }}};
    const beforeOwnerPreflight = coreWrites;
    window.saveData = async () => { coreWrites++; return true; };
    window.EveLibrary = {Storage:{},ConnectionsAPI:library.ConnectionsAPI};
    check((await restore()).ok === false && coreWrites === beforeOwnerPreflight && connectionWrites === 0,
        'present library without a save owner refused before core writes');
    window.EveLibrary = {Storage:library.Storage,ConnectionsAPI:{}};
    check((await restore()).ok === false && coreWrites === beforeOwnerPreflight,
        'present connections without a save owner refused before core writes');
    window.EveLibrary = library;
    check((await restore()).ok === false && connectionWrites === 0, 'undefined library result refused');
    library.Storage.saveLibrary = async () => { window.EveLibrary = {...library}; return true; };
    check((await restore()).ok === false && connectionWrites === 0, 'replacement owner not called after await');
    library.Storage.saveLibrary = async () => true;
    const sync = window.EveDataStore.ModularSync;
    const normalSync = sync.syncNow;
    delete sync.syncNow;
    const priorWrites = coreWrites;
    window.saveData = async () => { coreWrites++; return true; };
    check((await restore()).ok === false && coreWrites === priorWrites && !reloads,
        'configured Store owner missing held before any local write');
    sync.syncNow = normalSync;
    sync.getStoreOperationMode = async () => 'transaction-v3';
    check((await restore()).ok === false && coreWrites === priorWrites && !reloads,
        'transaction-v3 without a baseline is held before local writes');
    sync.getStoreOperationMode = async () => 'held';
    check((await restore()).ok === false && coreWrites === priorWrites && !reloads,
        'unverified Store protocol is held before local writes');
    sync.getStoreOperationMode = async () => 'legacy';
    const appConfig = window.EveDataTransfer.getAppConfig;
    let enabled = true;
    window.EveDataTransfer.getAppConfig = () => ({modularStateSyncEnabled:enabled});
    window.saveData = async () => { enabled = false; return true; };
    check((await restore()).ok === false && metrics.syncCalls === initialSyncs && !reloads,
        'mid-restore sync-policy change cannot turn a failed distributed settlement into local success');
    window.EveDataTransfer.getAppConfig = appConfig;
    window.saveData = async () => true;
    sync.syncNow = async () => false;
    check((await restore()).ok === false && !reloads, 'held modular sync did not report success');
    sync.syncNow = normalSync;

    let release, markSaveStarted, generation = 'original-generation', seenGeneration;
    const saveStarted = new Promise(resolve => { markSaveStarted = resolve; });
    sync.captureRestoreGeneration = () => generation;
    sync.getStoreOperationMode = async () => 'transaction-v3';
    const acknowledgedSync = async (force, expected) => {
        seenGeneration = expected;
        generation = 'advanced-by-own-sync';
        const result = await normalSync(force);
        return {...result,status:{protocol:'transaction-v3',generation}};
    };
    sync.syncNow = acknowledgedSync;
    window.saveData = () => new Promise(resolve => { release = resolve; markSaveStarted(); });
    window.saveConfig = async () => { configWrites++; return true; };
    const prior = [configWrites, connectionWrites];
    const pending = restore();
    const launched = await Promise.race([saveStarted.then(() => true), pending.then(() => false)]);
    check(launched && release && !reloads && metrics.syncCalls === initialSyncs, 'no reload or sync before durable ack');
    generation = 'changed-generation';
    release(true);
    check((await pending).ok === false && !reloads && metrics.syncCalls === initialSyncs
        && configWrites === prior[0] && connectionWrites === prior[1],
        'competing Store generation stopped subsequent local owners before sync or reload');

    generation = 'original-generation';
    const normalPrepare = sync.prepareRestoreGenerationGuard;
    let guardObserved = false;
    sync.prepareRestoreGenerationGuard = async expected => async current => {
        guardObserved = expected === generation && current();
        return { ok:false, recoveryRetained:true, error:'fixture: authoritative generation changed' };
    };
    window.saveData = async () => true;
    const authoritativeHold = await restore();
    check(guardObserved && authoritativeHold.recoveryRetained === true
        && configWrites === prior[0] && connectionWrites === prior[1] && metrics.syncCalls === initialSyncs && !reloads,
        'authoritative generation hold stops remaining owners even while the local token is unchanged');
    sync.prepareRestoreGenerationGuard = async () => async () => { generation = 'changed-during-verification'; return {ok:true}; };
    check((await restore()).ok === false && configWrites === prior[0] && connectionWrites === prior[1] && metrics.syncCalls === initialSyncs && !reloads,
        'successful verifier cannot authorize a competing generation before configuration writes');
    sync.prepareRestoreGenerationGuard = normalPrepare;
    generation = '';
    sync.getStoreOperationMode = async () => 'legacy';
    window.saveData = async () => { generation = 'became-transactional'; return true; };
    check((await restore()).ok === false && !reloads && metrics.syncCalls === initialSyncs
        && configWrites === prior[0] && connectionWrites === prior[1],
        'legacy-to-transaction handover stopped subsequent local owners');

    generation = 'original-generation';
    sync.getStoreOperationMode = async () => 'transaction-v3';
    window.saveData = async () => true;
    check((await restore()).ok === true && reloads === 1 && metrics.syncCalls === initialSyncs + 1
        && configWrites === prior[0] + 1 && connectionWrites === prior[1] + 1,
        'own Store advancement after local acknowledgements permits one restore completion');
    check(seenGeneration === 'original-generation', 'restore synced using its original Store generation');

    const completedReloads = reloads;
    for (const variant of ['missing','competing']) {
        generation = 'original-generation';
        sync.syncNow = async (force, expected) => {
            const result = await acknowledgedSync(force,expected);
            if (variant === 'missing') return {ok:true};
            generation = 'competing-after-ack';
            return result;
        };
        check((await restore()).ok === false && reloads === completedReloads,
            'transaction success without current receipt must not reload: '+variant);
    }
    generation = '';
    sync.getStoreOperationMode = async () => 'legacy';
    sync.syncNow = async () => { generation = 'became-transactional'; return {ok:true}; };
    check((await restore()).ok === false && reloads === completedReloads,
        'legacy completion cannot acknowledge a transaction handover during sync');
    sync.getStoreOperationMode = async () => 'transaction-v3';
    sync.syncNow = acknowledgedSync;

    // A partial restore must not proceed under replaced lease methods even
    // when the runtime object itself and the captured verifier still look valid.
    const storage = {_idbKey: key => 'core_'+key};
    const token = {};
    const runtime = {EVE_CONFIG_KEY:'config',captureOrdinaryWriteIntent:() => token,
        isOrdinaryWriteIntentCurrent: candidate => candidate===token};
    window.EveCoreStorage = storage;
    window.EveStorageRuntime = runtime;
    for (const [owner, method] of [[storage,'_idbKey'],[runtime,'captureOrdinaryWriteIntent'],
        [runtime,'isOrdinaryWriteIntentCurrent']]) {
        const original = owner[method];
        const before = [configWrites, connectionWrites, metrics.syncCalls, reloads];
        generation = 'original-generation';
        window.saveData = async () => { owner[method] = (...args) => original(...args); return true; };
        try {
            const result = await restore();
            check(result.ok === false && configWrites === before[0] && connectionWrites === before[1]
                && metrics.syncCalls === before[2] && reloads === before[3],
                'replacement lease method stopped partial restore: '+method);
        } finally { owner[method] = original; }
    }
    generation = 'original-generation';
    window.saveData = async () => true;
    check((await restore()).ok === true, 'unchanged intent methods still allow restore completion');
}

async function checkMissingRestoreCoordinator() {
    const { context, metrics } = createContext();
    const { window } = context;
    let applies = 0, reads = 0, pending;
    window.EveDataStore.Store.applyState = () => { applies++; return true; };
    const ns = window.EveDataTransfer;
    ns.importActionsReady = false;
    ns.importParseReady = true;
    ns.robustParseJson = JSON.parse;
    ns.parseFullStateFromFolder = async () => ({});
    context.showConfirm = async () => true;
    context.HTMLInputElement = class {};
    context.FileReader = class {
        readAsText() {
            pending = this.onload({target:{result:'{"metadata":{},"bookmarks":{},"library":{}}'}});
        }
    };
    window.showDirectoryPicker = async () => { reads++; return {}; };
    const base = 'js/modules/features/data-transfer/data-transfer.';
    for (const name of ['import-actions.js','folder-import.restore.js'])
        vm.runInContext(readModule(base + name), context, {filename:base + name});

    const input = new context.HTMLInputElement();
    input.files = [{}];
    window.importData(input);
    await pending;
    await window.importDataFolderBrowserOnly();
    if (applies !== 0 || reads !== 0 || metrics.toasts.length !== 2
        || !metrics.toasts.every(([message, type]) => type === 'error' && /persistence.*unavailable/i.test(message))) {
        throw new Error('Missing restore coordinator must block both import entrypoints before applying state.');
    }

    let persists = 0;
    ns.persistAndReloadAfterRestore = async () => { persists++; };
    window.importData(input);
    await pending;
    if (applies !== 1 || persists !== 1 || metrics.toasts.at(-1)?.[1] !== 'error')
        throw new Error('An undefined acknowledgement cannot count as a completed restore.');

    ns.persistAndReloadAfterRestore = async () => { persists++; return {ok:true}; };
    ns.parseFullStateFromFolder = async () => {
        delete ns.persistAndReloadAfterRestore;
        return {};
    };
    await window.importDataFolderBrowserOnly();
    if (applies !== 1 || persists !== 1 || !/persistence changed/i.test(metrics.toasts.at(-1)?.[0]))
        throw new Error('A replaced restore coordinator must stop folder restore before applying state.');
}
async function checkBackupSyncRefusals() {
    const source = 'js/modules/features/data-transfer/data-transfer.core.js';
    const refusals = [
        ['missing', undefined], ['false', async () => false], ['failed', async () => ({ok:false})],
        ['undefined', async () => undefined], ['null', async () => null],
        ['unrecognized', async () => ({ok:1})], ['rejected', async () => { throw new Error('synthetic sync failure'); }]
    ];
    for (const [label, syncNow] of refusals) {
        const { context, metrics } = createContext();
        context.window.EveDataStore.ModularSync.syncNow = syncNow;
        context.config = {lastBackupAt:'previous'};
        let writes = 0;
        context.saveConfig = () => { writes++; };
        vm.runInContext(readModule(source), context, {filename:source});
        await context.window.exportData();
        if (metrics.backupCalls.length || metrics.folderFallbackCalls || metrics.persistedPath || writes ||
            context.config.lastBackupAt !== 'previous' ||
            metrics.toasts.length !== 1 || metrics.toasts[0][1] !== 'error' ||
            !/backup not created.*sync/i.test(metrics.toasts[0][0])) {
            throw new Error('Backup sync refusal must fail closed without any backup or success: ' + label);
        }
    }
}

async function main() {
    const { context, metrics } = createContext();
    vm.runInContext(
        readModule('js/modules/features/data-transfer/data-transfer.core.js'),
        context,
        { filename: 'js/modules/features/data-transfer/data-transfer.core.js' }
    );

    if (typeof context.window.exportData !== 'function') {
        throw new Error('exportData did not initialize');
    }

    await context.window.exportData();

    if (metrics.syncCalls !== 1) {
        throw new Error(`Expected one sync call before backup, saw ${metrics.syncCalls}`);
    }
    if (metrics.backupCalls.length !== 1) {
        throw new Error(`Expected one store backup call, saw ${metrics.backupCalls.length}`);
    }
    if (!metrics.syncAtBackup?.completed || metrics.syncAtBackup.force !== true) {
        throw new Error('Store backup must await a completed forced sync before writing the backup');
    }
    if (metrics.backupCalls[0].layer !== 'store') {
        throw new Error(`Expected store-layer backup, saw ${JSON.stringify(metrics.backupCalls[0])}`);
    }
    if (metrics.backupCalls[0].destinationPath !== 'C:/Backups') {
        throw new Error(`Expected destination path to flow through, saw ${JSON.stringify(metrics.backupCalls[0])}`);
    }
    if (metrics.folderFallbackCalls !== 0) {
        throw new Error(`Browser folder fallback should not run, saw ${metrics.folderFallbackCalls}`);
    }
    if (metrics.persistedPath !== 'C:/Backups') {
        throw new Error(`Expected chosen path to persist, saw "${metrics.persistedPath}"`);
    }
    if (!metrics.toasts.some(([message, type]) => type === 'success' && /data-pack folder backup created/i.test(message))) {
        throw new Error(`Expected success toast, saw ${JSON.stringify(metrics.toasts)}`);
    }

    await checkBackupSyncRefusals();
    await checkRestoreAcknowledgements(context, metrics);
    await checkMissingRestoreCoordinator();

    console.log(`DATA_TRANSFER_FULL_BACKUP_STORE_ROUTE_OK ${JSON.stringify({
        syncCalls: metrics.syncCalls,
        backupCall: metrics.backupCalls[0],
        toast: metrics.toasts[0]
    })}`);
}

main().catch((error) => {
    console.error(error && error.stack ? error.stack : String(error));
    process.exit(1);
});
