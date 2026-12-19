// --- Modular State Sync API: Store Actions ---
window.EveDataStore = window.EveDataStore || {};

(function () {
    const ns = window.EveDataStore._modularSync = window.EveDataStore._modularSync || {};
    if (ns.apiStoreReady) return;
    if (!ns.sharedReady || !ns.engineReady) {
        console.warn('[ModularStateSync] Shared helpers or engine missing; API store actions not initialized.');
        return;
    }

    const { state } = ns;

    const detachedDigests = ['sourceSha256','targetSha256','predecessorProjectionSha256','projectionSha256'];
    const detachedKeys = ['eveLibraryConnections','eveLibraryData','eveV22BookmarkFolders','eveV22Config',
        'eveV22ConstellationDetached','eveV22Data','eveV22QuickPins'];
    function validateDetachedRestoreBinding(value) {
        if (value === undefined) return true;
        return !!value && Object.keys(value).length === detachedDigests.length+1+(Object.hasOwn(value,'scope') ? 1 : 0)
            && (!Object.hasOwn(value,'scope') || window.EveDataStore._detachedCardIntent?.cardIntentShape(value.scope) === true)
            && detachedDigests.every(k => typeof value[k] === 'string' && /^[a-f0-9]{64}$/.test(value[k]))
            && Array.isArray(value.changedKeys) && value.changedKeys.length > 0 && value.changedKeys.length <= detachedKeys.length
            && value.changedKeys.every((key,i) => detachedKeys.includes(key) && (i===0 || key > value.changedKeys[i-1]));
    }
    async function verifyDetachedRestoreWire(r) {
        if (r.detached === undefined) return true;
        const hash = await window.crypto.subtle.digest('SHA-256',new TextEncoder().encode(r.wire));
        return Array.from(new Uint8Array(hash), n => n.toString(16).padStart(2,'0')).join('') === r.detached.targetSha256;
    }
    // Advisory mode for consumers, never a generation or mutation authority.
    async function getStoreOperationMode() {
        if (!ns.isHttpContext()) return 'held';
        try {
            const status = await ns.getRemoteStatus();
            if (ns.isTransactionStatus(status)) return status?.protocol === 'transaction-v3' ? 'transaction-v3' : 'held';
            if (status?.protocol) return 'held';
            const usable = typeof status?.signature === 'string' && !!status.signature.trim()
                || status?.fileCount === 0 && (status.signature === '' || status.signature == null);
            return usable ? 'legacy' : 'held';
        } catch { return 'held'; }
    }

    // Bind the intended wire before Core writes; this guard never applies or saves Store state.
    async function prepareRestoreGenerationGuard(expected) {
        if (!ns.isHttpContext() || !expected || expected !== state.transactionGeneration
            || state.transactionBusy || state.transactionConflict || !await ns.guardSelectionRecovery()) return null;
        const epoch = state.localStateEpoch;
        const snapshot = ns.transactionPayload(await ns.captureStatePayloadAsync({ forceFresh: true }));
        if (!snapshot?.hash || typeof snapshot.json !== 'string' || expected !== state.transactionGeneration
            || epoch !== state.localStateEpoch || state.transactionBusy || state.transactionConflict) return null;
        const intended = Object.freeze({ json: snapshot.json });
        return async ownerCurrent => {
            const current = () => ownerCurrent() && state.transactionGeneration === expected && !state.transactionConflict;
            if (!current() || state.transactionBusy) return { ok:false, error:'Restore storage ownership is no longer current.' };
            state.transactionBusy = true;
            try {
                let observed = false;
                try {
                    const { ok, payload } = await ns.requestJson('/api/eve-state/modular/load');
                    observed = ok && payload?.ok && payload.status?.protocol === 'transaction-v3'
                        && payload.status.generation === expected && await ns.guardSelectionRecovery();
                } catch { /* unavailable evidence cannot authorize the next owner */ }
                if (!current()) return { ok:false, error:'Restore storage ownership changed before verification.' };
                if (observed) return { ok:true };
                state.transactionConflict = 'restore-generation-held';
                const recoveryRetained = !!await ns.beginTransactionJournal(expected, intended, 'conflict');
                if (!recoveryRetained) state.transactionConflict = 'restore-generation-journal-unavailable';
                return { ok:false, recoveryRetained, error: recoveryRetained
                    ? 'Restore Store generation not verified; intended recovery wire retained.'
                    : 'Restore Store generation not verified; recovery journal could not be acknowledged.' };
            } finally { state.transactionBusy = false; }
        };
    }

    // Internal isolated preparation only: retaining intent grants no owner-write permission.
    async function prepareCoreRestoreIntent(expected, ownerCurrent) {
        const state = ns.state, db = window.IDBStore, epoch = state.localStateEpoch;
        if (!ns.isHttpContext() || (typeof expected !== 'string' || expected.endsWith(':absent')) || state.transactionBusy || typeof ownerCurrent !== 'function') return null;
        const current = () => ns.state === state && window.IDBStore === db && state.localStateEpoch === epoch
            && state.transactionGeneration === expected && !state.transactionConflict && ownerCurrent() === true;
        state.transactionBusy = true;
        try {
            if (!current() || !await ns.guardSelectionRecovery()) return null;
            const snapshot = ns.transactionPayload(await ns.captureStatePayloadAsync({forceFresh:true}));
            const {ok,payload} = await ns.requestJson('/api/eve-state/modular/load');
            if (!snapshot?.hash || !ok || payload?.ok !== true || payload.status?.protocol !== 'transaction-v3'
                || payload.status.generation !== expected || !current()) return null;
            return await ns.beginTransactionJournal(expected, snapshot, 'restore-prepared', {current});
        } catch { return null; } finally { state.transactionBusy = false; }
    }
    // An unchanged AudioFlix section can need no prepared write. This
    // observation is read-only and cannot enroll the owner or settle a journal.
    async function inspectPreparedAudioflixNoChange(expected) {
        const held = reason => ({ok:false,reason,writeAuthorized:false,settlementAuthorized:false});
        const db = window.IDBStore, storage = window.EveCoreStorage, runtime = window.EveStorageRuntime;
        const store = ns.getStore?.(), request = ns.requestJson, epoch = state.localStateEpoch;
        const current = () => db === window.IDBStore && storage === window.EveCoreStorage
            && runtime === window.EveStorageRuntime && store === ns.getStore?.() && request === ns.requestJson
            && ns.state === state && state.localStateEpoch === epoch && state.transactionGeneration === expected
            && !state.transactionBusy && !state.transactionConflict && !window.__eveCoreStartupHold;
        try {
            if (!ns.isHttpContext() || typeof expected !== 'string' || expected.endsWith(':absent')
                || !current() || !await ns.guardSelectionRecovery()) return held('store-generation-held');
            const audio = store?.captureReviewedAudioflixSource?.(), wire = runtime?.ownerWire;
            if (!audio || typeof wire !== 'function' || !await audio.verify()) return held('audio-owner-source-held');
            const load = async () => {
                const {ok,payload} = await request('/api/eve-state/modular/load');
                return ok && payload?.ok === true && payload.status?.protocol === 'transaction-v3'
                    && payload.status.generation === expected && Object.hasOwn(payload.state ?? {},'audioflix')
                    ? wire(payload.state.audioflix) : null;
            };
            const core = async () => {
                const raw = await db.get(storage._idbKey(runtime.EVE_CONFIG_KEY));
                const live = storage.captureOwnerPersistence()?.eveV22Config;
                return raw?.audioflix && live?.audioflix && wire(raw.audioflix) === wire(live.audioflix) ? wire(raw.audioflix) : null;
            };
            const remote = await load(), before = await core();
            const local = ns.transactionPayload(await ns.captureStatePayloadAsync({forceFresh:true}));
            if (!before || !remote || !local?.hash || wire(JSON.parse(local.json).audioflix) !== remote)
                return held('audio-representation-mismatch');
            if (await load() !== remote || await core() !== before || !await audio.verify()
                || !await ns.guardSelectionRecovery() || !current() || !audio.current()) return held('audio-observation-changed');
            return {ok:true,kind:'unchanged-audioflix',generation:expected,writeAuthorized:false,settlementAuthorized:false};
        } catch { return held('audio-observation-unavailable'); }
    }

    async function getStorePath(options = {}) {
        if (!ns.isHttpContext()) {
            return { ok: false, error: 'Store path endpoint requires server mode (localhost or LAN URL).' };
        }
        const params = new URLSearchParams();
        const scope = String(options.layer || options.scope || '').trim().toLowerCase();
        if (scope) params.set('layer', scope);
        if (options.workspaceId) params.set('workspaceId', String(options.workspaceId));
        if (options.categoryName) params.set('categoryName', String(options.categoryName));
        if (options.folderId) params.set('folderId', String(options.folderId));
        if (options.bookmarkId) params.set('bookmarkId', String(options.bookmarkId));
        const path = params.toString()
            ? `/api/eve-state/modular/path?${params.toString()}`
            : '/api/eve-state/modular/path';
        const { ok, payload } = await ns.requestJson(path);
        if (!ok || !payload?.ok) {
            return { ok: false, error: payload?.error || 'Failed to load modular store path.' };
        }
        if (ns.isTransactionStatus(payload.status) && payload.status?.protocol !== 'transaction-v3')
            return { ok: false, error: 'Store path observation held after protocol downgrade.' };
        return {
            ok: true,
            activePath: String(payload.activePath || ''),
            rootPath: String(payload.rootPath || payload.activePath || ''),
            layer: String(payload.layer || scope || 'store'),
            layerPath: String(payload.layerPath || (scope && scope !== 'store' ? '' : payload.rootPath || payload.activePath || '')),
            selection: payload.selection || null,
            defaultPath: String(payload.defaultPath || ''),
            settingsFile: String(payload.settingsFile || ''),
            status: payload.status || null
        };
    }

    async function pickFolderPath(initialPath = '') {
        if (!ns.isHttpContext()) {
            return { ok: false, error: 'Folder picker requires server mode (localhost or LAN URL).' };
        }
        if (await getStoreOperationMode() !== 'legacy') return { ok: false, error: 'Folder picker held; enter an explicit path.' };
        const { ok, payload } = await ns.requestJson('/api/eve-state/modular/pick-folder', {
            method: 'POST',
            body: JSON.stringify({
                initialPath: String(initialPath || '').trim()
            })
        });
        if (!ok || !payload?.ok) {
            return { ok: false, error: payload?.error || 'Failed to open folder picker.' };
        }
        return {
            ok: true,
            canceled: !!payload.canceled,
            path: String(payload.path || '')
        };
    }

    async function setStorePath(path, options = {}) {
        if (!ns.isHttpContext()) {
            return { ok: false, error: 'Store path changes require server mode (localhost or LAN URL).' };
        }

        if (await getStoreOperationMode() !== 'legacy') return { ok: false, error: 'Selection change held for transactional compatibility.' };
        const createIfMissing = options?.createIfMissing === undefined ? true : !!options.createIfMissing;
        const bootstrap = options?.bootstrap === undefined ? true : !!options.bootstrap;
        const { ok, payload } = await ns.requestJson('/api/eve-state/modular/path', {
            method: 'POST',
            body: JSON.stringify({
                path: String(path || '').trim(),
                createIfMissing
            })
        });
        if (!ok || !payload?.ok) {
            return { ok: false, error: payload?.error || 'Failed to set modular store path.' };
        }

        if (ns.isTransactionStatus(payload.status)) return { ok: false, error: 'Selection acknowledgement held; do not bootstrap.' };
        state.remoteSignature = '';
        state.lastUploadedHash = '';
        state.lastSyncedLocalHash = '';

        if (bootstrap) {
            const fileCount = Number(payload?.status?.fileCount || 0);
            if (fileCount > 0) {
                const pulled = await ns.pullRemoteState(true, payload?.status?.signature || '', {
                    ignoreEnabled: true,
                    allowEmptyRemoteApply: true,
                    allowDestructiveRemoteApply: true
                });
                if (!pulled) {
                    state.remoteSignature = payload?.status?.signature || state.remoteSignature;
                    const currentHash = ns.captureStateHash();
                    state.lastUploadedHash = currentHash;
                    state.lastSyncedLocalHash = currentHash;
                }
            } else {
                await ns.pushLocalState(true, '', { ignoreEnabled: true });
            }
        }

        if (ns.isEnabled()) ns.startPolling();

        return {
            ok: true,
            activePath: String(payload.activePath || ''),
            rootPath: String(payload.rootPath || payload.activePath || ''),
            selection: payload.selection || null,
            defaultPath: String(payload.defaultPath || ''),
            status: payload.status || null
        };
    }

    async function backupLayer(options = {}) {
        if (!ns.isHttpContext()) {
            return { ok: false, error: 'Layer backup requires server mode (localhost or LAN URL).' };
        }

        if (options.mode === 'exact-snapshot-v1') {
            const fail = error => ({ ok: false, error });
            if (String(options.layer || 'store').toLowerCase() !== 'store' || options.overwrite
                || options.workspaceId || options.categoryName || options.folderId || options.bookmarkId
                || typeof options.destinationPath !== 'string' || !options.destinationPath.trim()) return fail('Explicit new full-store destination required.');
            const status = await ns.getRemoteStatus().catch(() => null);
            if (!ns.isTransactionStatus(status) || status?.protocol !== 'transaction-v3' || state.transactionBusy
                || state.transactionConflict || !state.transactionGeneration || state.transactionGeneration.endsWith(':absent')) return fail('Exact snapshot held; establish a clean transaction baseline.');
            state.transactionBusy = true;
            try {
                if (!await ns.transactionJournalReady()) return fail('Exact snapshot held; pending recovery record.');
                const expected = state.transactionGeneration;
                const snapshot = ns.transactionPayload(await ns.captureStatePayloadAsync({ forceFresh: true }));
                if (!snapshot?.hash || snapshot.hash !== state.lastSyncedLocalHash) return fail('Exact snapshot held; pending local edits.');
                const { ok, payload } = await ns.requestJson('/api/eve-state/modular/load');
                if (!ok || !payload?.ok || payload.status?.protocol !== 'transaction-v3' || payload.status.generation !== expected) return fail('Exact snapshot held; remote generation changed.');
                const current = ns.transactionPayload(await ns.captureStatePayloadAsync({ forceFresh: true }));
                if (!current?.hash || current.hash !== snapshot.hash) return fail('Exact snapshot held; local state changed.');
                const result = await ns.requestJson('/api/eve-state/modular/backup-layer', {
                    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Eve-Expected-Generation': expected },
                    body: JSON.stringify({ mode: 'exact-snapshot-v1', layer: 'store', destinationPath: options.destinationPath.trim(), overwrite: false })
                });
                if (!result.ok || !result.payload?.ok || result.payload.layer !== 'store' || typeof result.payload.destinationPath !== 'string'
                    || result.payload.destinationPath !== options.destinationPath.trim() || result.payload.sourceFingerprint !== expected.slice(68)) return fail('Exact snapshot unconfirmed; inspect destination before retry.');
                return result.payload;
            } catch { return fail('Exact snapshot unconfirmed; inspect destination before retry.'); }
            finally { state.transactionBusy = false; }
        }
        if (!await ns.guardLegacyOperation()) return { ok: false, error: 'Snapshot operation held for transactional compatibility.' };
        const body = {
            layer: String(options.layer || 'store').toLowerCase(),
            workspaceId: options.workspaceId || '',
            categoryName: options.categoryName || '',
            folderId: options.folderId || '',
            bookmarkId: options.bookmarkId || '',
            destinationPath: String(options.destinationPath || '').trim(),
            overwrite: !!options.overwrite
        };
        return ns.withOperationMonitor(async () => {
            const { ok, payload } = await ns.requestJson('/api/eve-state/modular/backup-layer', {
                method: 'POST',
                body: JSON.stringify(body)
            });
            if (!ok || !payload?.ok) {
                return { ok: false, error: payload?.error || 'Failed to backup modular layer.' };
            }
            return {
                ok: true,
                layer: payload.layer,
                destinationPath: payload.destinationPath || '',
                summary: payload.summary || {},
                status: payload.status || null
            };
        }, {
            kind: 'backup',
            startMessage: `Preparing ${body.layer || 'store'} backup`
        });
    }

    async function importLayer(options = {}) {
        if (!ns.isHttpContext()) {
            return { ok: false, error: 'Layer import requires server mode (localhost or LAN URL).' };
        }


        if (options.mode === 'exact-snapshot-v1') {
            const fail = error => ({ ok: false, error });
            const fingerprint = value => typeof value === 'string' && /^[1-9][0-9]{0,17}:[0-9a-f]{64}$/.test(value);
            const validGeneration = value => typeof value === 'string' && /^v3:[0-9a-f]{64}:[1-9][0-9]{0,17}:[0-9a-f]{64}$/.test(value);
            const source = typeof options.sourcePath === 'string' ? options.sourcePath.trim() : '';
            const backup = typeof options.rollbackDestinationPath === 'string' ? options.rollbackDestinationPath.trim() : '';
            if (options.layer !== 'store' || options.replaceExisting !== true || !fingerprint(options.sourceFingerprint)
                || !source || !backup || source === backup || options.workspaceId || options.categoryName || options.folderId || options.bookmarkId)
                return fail('Explicit source fingerprint, full replacement and new rollback destination required.');
            const status = await ns.getRemoteStatus().catch(() => null);
            if (!ns.isTransactionStatus(status) || status?.protocol !== 'transaction-v3' || state.transactionBusy
                || state.transactionConflict || !validGeneration(state.transactionGeneration))
                return fail('Exact restore held; establish a clean transaction baseline.');
            state.transactionBusy = true;
            let journal = null, rollback = null, dispatched = false;
            const snapshot = () => ns.captureStatePayloadAsync({ forceFresh: true }).then(ns.transactionPayload);
            const same = (a, b) => !!a?.hash && !!b?.hash && ns.transactionEquivalent(JSON.parse(a.json), JSON.parse(b.json));
            const post = (url, body, token) => ns.requestJson(url, {
                method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Eve-Expected-Generation': token }, body: JSON.stringify(body)
            });
            const load = () => ns.requestJson('/api/eve-state/modular/load');
            try {
                if (!await ns.transactionJournalReady()) return fail('Exact restore held; pending recovery record.');
                const expected = state.transactionGeneration, epoch = state.localStateEpoch;
                const before = await snapshot(), observed = await load(), after = await snapshot();
                if (!before?.hash || before.hash !== state.lastSyncedLocalHash || epoch !== state.localStateEpoch
                    || !same(before, after) || !observed.ok || !observed.payload?.ok
                    || observed.payload.status?.protocol !== 'transaction-v3' || observed.payload.status.generation !== expected
                    || !observed.payload.state || !ns.transactionEquivalent(JSON.parse(after.json), observed.payload.state))
                    return fail('Exact restore held; local or remote baseline changed.');
                const saved = await post('/api/eve-state/modular/backup-layer', {
                    mode: 'exact-snapshot-v1', layer: 'store', destinationPath: backup, overwrite: false
                }, expected);
                if (!saved.ok || !saved.payload?.ok || saved.payload.layer !== 'store'
                    || saved.payload.destinationPath !== backup || saved.payload.sourceFingerprint !== expected.slice(68))
                    return fail('Rollback snapshot unconfirmed; restore not dispatched.');
                rollback = { destinationPath: backup, sourceFingerprint: saved.payload.sourceFingerprint };
                const current = await snapshot();
                if (epoch !== state.localStateEpoch || !same(before, current))
                    return { ...fail('Local state changed; restore not dispatched.'), rollback };
                journal = await ns.beginTransactionJournal(expected, current, 'restore');
                if (!journal) return { ...fail('Recovery record unavailable; restore not dispatched.'), rollback };
                if (epoch !== state.localStateEpoch || !same(current, await snapshot())) {
                    // No restore was sent. Retain the recovery record until reviewed.
                    state.transactionConflict = 'restore-local-changed';
                    return { ...fail('Local state changed; restore not dispatched.'), rollback };
                }
                state.transactionConflict = 'restore-unconfirmed';
                dispatched = true;
                const result = await post('/api/eve-state/modular/import-layer', {
                    mode: 'exact-snapshot-v1', layer: 'store', sourcePath: source,
                    sourceFingerprint: options.sourceFingerprint, replaceExisting: true
                }, expected);
                const token = result.payload?.status?.generation;
                if (!result.ok || !result.payload?.ok || result.payload.layer !== 'store'
                    || result.payload.sourcePath !== source || result.payload.sourceFingerprint !== options.sourceFingerprint
                    || result.payload.status?.protocol !== 'transaction-v3' || !validGeneration(token)
                    || token === expected || token.slice(0, 67) !== expected.slice(0, 67))
                    return { ...fail('Restore unconfirmed; preserve recovery record and inspect server.'), rollback };
                const authoritative = await load(), local = await snapshot();
                if (!authoritative.ok || !authoritative.payload?.ok || authoritative.payload.status?.protocol !== 'transaction-v3'
                    || authoritative.payload.status.generation !== token || !authoritative.payload.state
                    || epoch !== state.localStateEpoch || !same(before, local))
                    return { ...fail('Remote restore acknowledged; local apply held.'), rollback, remoteRestored: true };
                state.applyingRemoteState = true;
                try {
                    if (!ns.getStore()?.applyState(authoritative.payload.state))
                        return { ...fail('Remote restore acknowledged; local apply unverified.'), rollback, remoteRestored: true };
                    ns.invalidateLocalStateHash?.();
                    ns.refreshUiAfterRemoteApply();
                    const appliedEpoch = state.localStateEpoch, db = window.IDBStore;
                    const settlementCurrent = () => ns.state === state && db === window.IDBStore
                        && appliedEpoch === state.localStateEpoch && state.transactionGeneration === expected;
                    const applied = await snapshot();
                    if (!applied?.hash || !settlementCurrent()
                        || !ns.transactionEquivalent(JSON.parse(applied.json), authoritative.payload.state)
                        || !await ns.finishTransactionJournal(journal, false, settlementCurrent) || !settlementCurrent())
                        return { ...fail('Remote restore acknowledged; local reconciliation held.'), rollback, remoteRestored: true };
                    ns.acceptTransaction(applied.hash, authoritative.payload.status);
                    return { ok: true, remoteRestored: true, rollback, status: authoritative.payload.status };
                } finally { state.applyingRemoteState = false; }
            } catch {
                if (journal) state.transactionConflict = 'restore-unconfirmed';
                return { ...fail(dispatched ? 'Restore unconfirmed; inspect recovery record and server.' : 'Restore not dispatched.'), rollback };
            } finally { state.transactionBusy = false; }
        }
        if (!await ns.guardLegacyOperation()) return { ok: false, error: 'Snapshot operation held for transactional compatibility.' };
        const body = {
            layer: String(options.layer || '').toLowerCase(),
            workspaceId: options.workspaceId || '',
            categoryName: options.categoryName || '',
            folderId: options.folderId || '',
            bookmarkId: options.bookmarkId || '',
            sourcePath: String(options.sourcePath || '').trim()
        };
        const { ok, payload } = await ns.requestJson('/api/eve-state/modular/import-layer', {
            method: 'POST',
            body: JSON.stringify(body)
        });
        if (!ok || !payload?.ok) {
            return { ok: false, error: payload?.error || 'Failed to import modular layer.' };
        }

        await ns.pullRemoteState(true, payload?.status?.signature || '', {
            ignoreEnabled: true,
            allowEmptyRemoteApply: true,
            allowDestructiveRemoteApply: true
        });
        return {
            ok: true,
            layer: payload.layer,
            sourcePath: payload.sourcePath || '',
            summary: payload.summary || {},
            status: payload.status || null
        };
    }

    Object.assign(ns,{prepareCoreRestoreIntent,validateDetachedRestoreBinding,verifyDetachedRestoreWire});
    ns.inspectPreparedAudioflixNoChange = inspectPreparedAudioflixNoChange;
    Object.assign(ns, {
        getStoreOperationMode,
        prepareRestoreGenerationGuard,
        getStorePath,
        pickFolderPath,
        setStorePath,
        backupLayer,
        importLayer
    });

    ns.apiStoreReady = true;
})();
