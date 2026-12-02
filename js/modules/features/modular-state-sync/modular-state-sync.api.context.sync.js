// --- Modular State Sync API: Sync/Pull Actions ---
window.EveDataStore = window.EveDataStore || {};

(function () {
    const ns = window.EveDataStore._modularSync = window.EveDataStore._modularSync || {};
    if (ns.contextSyncApi) return;

    // The existing IndexedDB wrapper owns strict conditional transactions. A
    // single origin-wide slot prevents one tab overwriting another's pending
    // save. A resolved tombstone is safer than an unconditional remove.
    const JOURNAL = 'eve.modular.transaction.pending.v1';
    const ARCHIVE = 'eve.modular.transaction.archive.v1.', PREPARE = 'eve.modular.selection.prepare.v1', CORE = 'eve.modular.selection.core.v1';
    const FENCE = 'eve.modular.transaction.v3-seen';
    const validToken = token => typeof token === 'string'
        && /^v3:[0-9a-f]{64}:(?:absent|(?:0|[1-9][0-9]{0,17}):[0-9a-f]{64})$/.test(token);
    const validId = id => typeof id === 'string' && /^[0-9a-f]{32}$/.test(id);
    const maxWire = 64 * 1024 * 1024;
    const fingerprint = v => typeof v === 'string' && /^[1-9][0-9]{0,17}:[0-9a-f]{64}$/.test(v);
    const existingToken = v => validToken(v) && fingerprint(v.slice(68));
    const pathValid = v => typeof v === 'string' && v.length > 0 && v.length <= 4096 && v === v.trim() && !/[\x00-\x1f]/.test(v);
    const selectionIntent = r => pathValid(r.sourcePath) && pathValid(r.targetPath) && r.sourcePath !== r.targetPath && fingerprint(r.targetFingerprint) && existingToken(r.expected);
    const isClear = r => r === undefined || (r?.schema === 1 && r.kind === 'clear' && validId(r.id)
        && Object.keys(r).length === 3);
    function validPending(r) {
        if (r?.schema !== 1 || !['save', 'restore', 'conflict', 'selection'].includes(r.kind) || !validId(r.id)
            || !validToken(r.expected) || typeof r.wire !== 'string' || !r.wire.length
            || r.wire.length > maxWire || Object.keys(r).length !== (r.kind === 'selection' ? 8 : 5)
            || (r.kind === 'selection' && !selectionIntent(r))) return false;
        try { const v = JSON.parse(r.wire); return !!v && typeof v === 'object' && !Array.isArray(v); }
        catch { return false; }
    }
    const samePending = (a, b) => a?.schema === 1 && b?.schema === 1 && a.kind === b.kind && a.id === b.id
        && Object.keys(a).length === (a.kind === 'selection' ? 8 : 5)
        && a.expected === b.expected && a.wire === b.wire && (a.kind !== 'selection' ||
            (a.sourcePath === b.sourcePath && a.targetPath === b.targetPath && a.targetFingerprint === b.targetFingerprint));
    function hasTransactionJournalFence() {
        try { return window.localStorage.getItem(FENCE) === '1'; } catch { return false; }
    }
    async function readJournal(key = JOURNAL) {
        const db = window.IDBStore;
        if (!db?.get || !db?.setIf || !db?.isAvailable) return { ok: false };
        try {
            const value = await db.get(key);
            if (!db.isAvailable() || (key === JOURNAL && value?.kind !== 'selection' && (await db.hasKey?.(PREPARE) !== false || await db.hasKey?.(CORE) !== false))) return { ok: false };
            if (isClear(value)) return { ok: true, pending: null, value };
            return validPending(value) ? { ok: true, pending: value, value } : { ok: false };
        } catch { return { ok: false }; }
    }
    async function beginTransactionJournal(expected, snapshot, kind = 'save', intent = {}) {
        try {
            const db = window.IDBStore;
            if (!validToken(expected) || !snapshot?.json || snapshot.json.length > maxWire || !db?.setIf) return null;
            // Sticky marker is only a downgrade fence; never a save authority.
            window.localStorage.setItem(FENCE, '1');
            if (!hasTransactionJournalFence()) return null;
            const id = Array.from(window.crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('');
            const record = { schema: 1, kind, id, expected, wire: snapshot.json, ...(kind === 'selection' ?
                { sourcePath: intent.sourcePath, targetPath: intent.targetPath, targetFingerprint: intent.targetFingerprint } : {}) };
            if (!validPending(record) || !await db.setIf(JOURNAL, record, isClear, { absentKeys: [PREPARE, CORE] })) return null;
            const witness = await readJournal();
            return witness.ok && samePending(witness.pending, record) ? record : null;
        } catch { return null; }
    }
    async function finishTransactionJournal(record, archive = false) {
        try {
            const db = window.IDBStore;
            if (!validPending(record) || record.kind === 'selection') return false;
            const clear = { schema: 1, kind: 'clear', id: record.id };
            const key = ARCHIVE + record.id;
            if (archive) {
                const keys = await db.keys();
                if (!db.isAvailable() || keys.filter(k => typeof k === 'string' && k.startsWith(ARCHIVE)).length >= 8
                    || keys.includes(key)) return false;
            }
            if (!await db.setIf(JOURNAL, clear, old => samePending(old, record), { ...(archive ? { backupKey: key, backupPrefix: ARCHIVE, backupLimit: 8 } : {}), absentKeys: [PREPARE, CORE] })) return false;
            const witness = await readJournal();
            if (!witness.ok || witness.value?.kind !== 'clear' || witness.value.id !== record.id) return false;
            if (archive) {
                const archived = await readJournal(key);
                if (!archived.ok || !samePending(archived.pending, record)) return false;
            }
            return true;
        } catch { return false; }
    }
    async function reviewRemote(record, expectedGeneration = '') {
        const state = ns.state, epoch = state.localStateEpoch;
        const before = ns.transactionPayload(await ns.captureStatePayloadAsync({ forceFresh: true }));
        const { ok, payload } = await ns.requestJson('/api/eve-state/modular/load');
        const token = payload?.status?.generation;
        const after = ns.transactionPayload(await ns.captureStatePayloadAsync({ forceFresh: true }));
        if (!ok || !payload?.ok || payload.status?.protocol !== 'transaction-v3' || !validToken(token)
            || token.endsWith(':absent') || token.slice(0, 67) !== record.expected.slice(0, 67)
            || (expectedGeneration && token !== expectedGeneration) || epoch !== state.localStateEpoch
            || !before?.hash || !after?.hash || !payload.state
            || !ns.transactionEquivalent(JSON.parse(before.json), JSON.parse(after.json))
            || !ns.transactionEquivalent(JSON.parse(after.json), payload.state)) return null;
        return { local: after, remote: payload.state, status: payload.status };
    }
    async function transactionJournalReady(reconcile = false) {
        const entry = await readJournal();
        if (!entry.ok) return false;
        if (!entry.pending) return true;
        if (!reconcile || entry.pending.kind === 'selection') return false;
        try {
            const reviewed = await reviewRemote(entry.pending);
            if (!reviewed || !ns.transactionEquivalent(JSON.parse(entry.pending.wire), reviewed.remote)) return false;
            if (!await finishTransactionJournal(entry.pending)) return false;
            ns.acceptTransaction(reviewed.local.hash, reviewed.status);
            return true;
        } catch { return false; }
    }
    // Explicit private inspection; full wire content is never logged or sent.
    async function inspectTransactionRecovery(options = {}) {
        if (!ns.isHttpContext()) return { ok: false };
        if (options.archiveId !== undefined && !validId(options.archiveId)) return { ok: false };
        const entry = await readJournal(options.archiveId ? ARCHIVE + options.archiveId : JOURNAL);
        if (!entry.ok) return { ok: false };
        const r = entry.pending;
        return { ok: true, pending: r ? { id: r.id, kind: r.kind, expected: r.expected, chars: r.wire.length,
            ...(r.kind === 'selection' ? { sourcePath: r.sourcePath, targetPath: r.targetPath, targetFingerprint: r.targetFingerprint } : {}),
            ...(options.includeWire === true ? { wire: r.wire } : {}) } : null };
    }
    // Explicit keep-remote decision only when the caller has already made
    // local state equivalent to the reviewed remote. Archive pending bytes
    // atomically before clearing the hold; do not apply or replay anything.
    async function resolveTransactionRecovery(options = {}) {
        const state = ns.state;
        if (!ns.isHttpContext() || state.transactionBusy || options.decision !== 'keep-reviewed-remote'
            || !validId(options.id) || !validToken(options.expectedGeneration)) return { ok: false };
        state.transactionBusy = true;
        try {
            const entry = await readJournal();
            if (!entry.ok || entry.pending?.id !== options.id || entry.pending.kind === 'selection') return { ok: false };
            const reviewed = await reviewRemote(entry.pending, options.expectedGeneration);
            if (!reviewed || !await finishTransactionJournal(entry.pending, true)) return { ok: false };
            ns.acceptTransaction(reviewed.local.hash, reviewed.status);
            return { ok: true, archivedId: entry.pending.id, generation: reviewed.status.generation };
        } catch { return { ok: false }; }
        finally { state.transactionBusy = false; }
    }
    // Review and commit are separate; the latter is an internal candidate API.
    // Selection never auto-applies or retries. The old wire stays in the same
    // origin-wide journal until an explicit, verified reconciliation.
    const selectionLoad = () => ns.requestJson('/api/eve-state/modular/load');
    const selectionCapture = () => ns.captureStatePayloadAsync({ forceFresh: true }).then(ns.transactionPayload);
    const selectionSame = (a, b) => !!a?.hash && !!b?.hash && ns.transactionEquivalent(JSON.parse(a.json), JSON.parse(b.json));
    const selectionPost = (endpoint, data, token) => ns.requestJson('/api/eve-state/modular/' + endpoint, {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Eve-Expected-Generation': token }, body: JSON.stringify(data)
    });
    async function readSelectionAuthority() {
        const a = await selectionLoad(), p = await ns.requestJson('/api/eve-state/modular/path'), b = await selectionLoad();
        const token = a.payload?.status?.generation, root = p.payload?.rootPath;
        if (!a.ok || !a.payload?.ok || !b.ok || !b.payload?.ok || !p.ok || !p.payload?.ok
            || a.payload.status?.protocol !== 'transaction-v3' || b.payload.status?.protocol !== 'transaction-v3'
            || p.payload.status?.protocol !== 'transaction-v3' || !existingToken(token) || b.payload.status.generation !== token
            || p.payload.selection?.layer !== 'store' || !pathValid(root) || a.payload.status.storeRootWitness !== root || b.payload.status.storeRootWitness !== root
            || !a.payload.state || !b.payload.state || !ns.transactionEquivalent(a.payload.state, b.payload.state)) return null;
        return { token, path: root, state: b.payload.state, status: b.payload.status };
    }
    async function cleanSelectionBaseline() {
        const state = ns.state, expected = state.transactionGeneration, epoch = state.localStateEpoch;
        if (!existingToken(expected) || state.transactionConflict || !await transactionJournalReady()) return null;
        const before = await selectionCapture(), authority = await readSelectionAuthority(), after = await selectionCapture();
        if (!authority || authority.token !== expected || !before?.hash || before.hash !== state.lastSyncedLocalHash
            || epoch !== state.localStateEpoch || !selectionSame(before, after)
            || !ns.transactionEquivalent(JSON.parse(after.json), authority.state)) return null;
        return { expected, epoch, local: after, sourcePath: authority.path };
    }
    const selectionFail = () => ({ ok: false, error: 'Reviewed selection held; preserve local state and inspect recovery.' });
    async function reviewStoreSelection(targetPath) {
        const state = ns.state;
        if (!ns.isHttpContext() || state.transactionBusy || !pathValid(targetPath)) return selectionFail();
        state.transactionBusy = true;
        try {
            const base = await cleanSelectionBaseline(); if (!base) return selectionFail();
            const { ok, payload: r } = await selectionPost('selection-review', { mode: 'review-selection-v1', layer: 'store', targetPath }, base.expected);
            if (!ok || !r?.ok || r.layer !== 'store' || r.reviewOnly !== true || r.activeGeneration !== base.expected
                || !pathValid(r.targetPath) || r.targetPath === base.sourcePath || !fingerprint(r.targetFingerprint)
                || !['files', 'bookmarks', 'connections'].every(k => Number.isSafeInteger(r.summary?.[k]) && r.summary[k] >= 0)
                || r.summary.files !== Number(r.targetFingerprint.split(':')[0]) || base.epoch !== state.localStateEpoch
                || !selectionSame(base.local, await selectionCapture()) || !await transactionJournalReady()) return selectionFail();
            return { ok: true, expected: base.expected, sourcePath: base.sourcePath, targetPath: r.targetPath,
                targetFingerprint: r.targetFingerprint, summary: r.summary };
        } catch { return selectionFail(); } finally { state.transactionBusy = false; }
    }
    async function commitReviewedStoreSelection(review, confirmed = false) {
        const state = ns.state;
        if (window.EveAudioflixState || !ns.isHttpContext() || state.transactionBusy || confirmed !== true || review?.ok !== true || !selectionIntent(review)) return selectionFail();
        state.transactionBusy = true;
        let journal = null;
        try {
            const base = await cleanSelectionBaseline();
            if (window.EveAudioflixState || !base || base.expected !== review.expected || base.sourcePath !== review.sourcePath) return selectionFail();
            journal = await beginTransactionJournal(base.expected, base.local, 'selection', review);
            if (!journal) return selectionFail();
            state.transactionConflict = 'selection-unconfirmed';
            if (base.epoch !== state.localStateEpoch || !selectionSame(base.local, await selectionCapture()) || window.EveAudioflixState) return selectionFail();
            const { ok, payload: r } = await selectionPost('selection-commit', { mode: 'commit-selection-v1', layer: 'store',
                targetPath: journal.targetPath, targetFingerprint: journal.targetFingerprint, confirmed: true }, journal.expected);
            if (!ok || !r?.ok || r.layer !== 'store' || r.selected !== true || r.requiresLoad !== true
                || r.previousGeneration !== journal.expected || r.rootPath !== journal.targetPath || r.targetFingerprint !== journal.targetFingerprint
                || r.selection?.layer !== 'store') return selectionFail();
            const observed = await readSelectionAuthority();
            if (classifySelection(journal, observed) !== 'target-reviewed') return selectionFail();
            // The server selection is observed; local contents have NOT been applied.
            return { ok: true, selected: true, requiresReconciliation: true, id: journal.id, generation: observed.token };
        } catch { return selectionFail(); } finally { state.transactionBusy = false; }
    }
    function classifySelection(record, observed) {
        if (!observed) return 'uncertain';
        if (observed.path === record.sourcePath && observed.token === record.expected) return 'source-unchanged';
        if (observed.path === record.targetPath && observed.token.slice(0,67) !== record.expected.slice(0,67)
            && observed.token.slice(68) === record.targetFingerprint) return 'target-reviewed';
        return 'uncertain';
    }
    async function inspectReviewedSelection() {
        if (!ns.isHttpContext() || ns.state.transactionBusy) return selectionFail();
        ns.state.transactionBusy = true;
        try {
            const entry = await readJournal(); if (!entry.ok || entry.pending?.kind !== 'selection') return selectionFail();
            const observed = await readSelectionAuthority(), outcome = classifySelection(entry.pending, observed);
            return { ok: true, id: entry.pending.id, outcome, generation: observed?.token || '' };
        } catch { return selectionFail(); } finally { ns.state.transactionBusy = false; }
    }
    const selectionLease = ns.createReviewedSelectionLease(selectionFail);
    function withSelectionResolution(options, action) {
        if (!ns.isHttpContext() || options.confirmed !== true || !validId(options.id) || !existingToken(options.generation)) return Promise.resolve(selectionFail());
        return selectionLease.run(options, action);
    }
    async function reviewedSelectionLocal(options) {
        const entry = await readJournal(), record = entry.pending, epoch = ns.state.localStateEpoch;
        if (!entry.ok || record?.kind !== 'selection' || record.id !== options.id) return null;
        const before = await selectionCapture(), observed = await readSelectionAuthority(), after = await selectionCapture();
        const witness = await readJournal();
        if (classifySelection(record, observed) !== 'target-reviewed' || observed.token !== options.generation
            || epoch !== ns.state.localStateEpoch || !selectionSame(before, after)
            || !witness.ok || !samePending(witness.pending, record)) return null;
        return { record, observed, after, epoch };
    }
    // Bind a detached proposal to an existing reviewed selection. This is not
    // a capability token: all witnesses must be reacquired by a future writer.
    async function previewReviewedSelectionAudioflix(options = {}, requireSource = false) {
        return withSelectionResolution(options, async lease => {
            const store = ns.getStore(), source = requireSource ? store?.captureReviewedAudioflixSource?.() : null;
            if (requireSource && (!source || !await source.verify())) return selectionFail();
            const review = await reviewedSelectionLocal(options);
            if (!review || (requireSource && !source.current())) return selectionFail();
            const { record, observed, after, epoch } = review;
            const owner = window.EveAudioflixState;
            if (ns.getStore() !== store) return selectionFail();
            const local = JSON.parse(after.json);
            if (!owner || typeof store?.previewReviewedAudioflix !== 'function'
                || (!ns.transactionEquivalent(local, JSON.parse(record.wire))
                    && !ns.transactionEquivalent(local, observed.state))) return selectionFail();
            if (requireSource && !ns.transactionEquivalent(local, JSON.parse(record.wire))) return selectionFail();
            const target = JSON.stringify(observed.state);
            const proposal = store.previewReviewedAudioflix(JSON.parse(target));
            if (!proposal) return selectionFail();
            const encoded = JSON.stringify(proposal);
            if (requireSource && !await source.verify()) return selectionFail();
            const fresh = await reviewedSelectionLocal(options);
            if (!fresh || fresh.epoch !== epoch || !samePending(fresh.record, record)
                || fresh.observed.path !== observed.path || fresh.observed.token !== observed.token
                || !selectionSame(after, fresh.after) || !ns.transactionEquivalent(JSON.parse(target), fresh.observed.state)
                || JSON.stringify(fresh.observed.state.audioflix) !== JSON.stringify(JSON.parse(target).audioflix)
                || window.EveAudioflixState !== owner || ns.getStore() !== store) return selectionFail();
            if (requireSource) {
                if (!await source.verify()) return selectionFail();
                const final = await selectionCapture(), witness = await readJournal();
                if (!selectionSame(fresh.after, final) || !witness.ok || !samePending(witness.pending, record)) return selectionFail();
            }
            const again = store.previewReviewedAudioflix(JSON.parse(JSON.stringify(fresh.observed.state)));
            if (!again || JSON.stringify(again) !== encoded || ns.state.localStateEpoch !== epoch
                || window.EveAudioflixState !== owner || ns.getStore() !== store || (requireSource && !source.current())) return selectionFail();
            if (['native', 'native-reserve', 'native-stage'].includes(requireSource)) return store.preflightReviewedNativeStore(record, observed, proposal, epoch, lease, requireSource !== 'native', ...(requireSource === 'native-stage' ? [true] : []));
            return { ok: true, ...(requireSource ? { sourceRecoveryVerified: true, sourceKeysVerified: 5 } : {}), previewOnly: true, writeAuthorized: false, requiresReconciliation: true,
                id: record.id, sourceRoot: record.sourcePath, destinationRoot: observed.path,
                generation: observed.token, targetFingerprint: record.targetFingerprint, audioflix: JSON.parse(encoded) };
        });
    }
    // Explicit target application is a separate stage. Keep the old wire in
    // the pending journal even after equality: a later explicit reconciliation
    // must independently review local/remote state before archiving it.
    async function applyReviewedSelection(options = {}) {
        return withSelectionResolution(options, async () => {
            const state = ns.state, review = await reviewedSelectionLocal(options);
            if (!review) return selectionFail();
            const { record, observed, after, epoch } = review;
            if (window.EveAudioflixState) return selectionFail();
            const local = JSON.parse(after.json);
            state.transactionConflict = 'selection-application-pending';
            if (ns.transactionEquivalent(local, observed.state))
                return { ok: true, applied: false, requiresReconciliation: true, id: record.id, generation: observed.token };
            // Never overwrite edits made after capturing the original source.
            if (!ns.transactionEquivalent(local, JSON.parse(record.wire)) || epoch !== state.localStateEpoch) return selectionFail();
            state.applyingRemoteState = true;
            try {
                if (ns.getStore()?.applyReviewedState?.(observed.state) !== true) return selectionFail();
                ns.invalidateLocalStateHash?.();
                ns.refreshUiAfterRemoteApply();
                const appliedEpoch = state.localStateEpoch, applied = await selectionCapture();
                const fresh = await readSelectionAuthority(), final = await selectionCapture(), witness = await readJournal();
                if (appliedEpoch !== state.localStateEpoch || !selectionSame(applied, final)
                    || classifySelection(record, fresh) !== 'target-reviewed' || fresh.token !== observed.token
                    || !ns.transactionEquivalent(JSON.parse(final.json), fresh.state)
                    || !witness.ok || !samePending(witness.pending, record)) return selectionFail();
                return { ok: true, applied: true, requiresReconciliation: true, id: record.id, generation: fresh.token };
            } finally { state.applyingRemoteState = false; }
        });
    }
    async function persistReviewedSelectionOwners(options = {}) {
        return withSelectionResolution(options, async () => {
            const state = ns.state, review = await reviewedSelectionLocal(options);
            if (!review) return selectionFail();
            const { record, observed, after } = review, storage = window.EveCoreStorage;
            if (!ns.transactionEquivalent(JSON.parse(after.json), observed.state)
                || typeof storage?.captureOwnerPersistence !== 'function'
                || typeof storage?.flushOwnerPersistence !== 'function') return selectionFail();
            state.transactionConflict = 'selection-owner-persistence-pending';
            const expected = storage.captureOwnerPersistence();
            if (!expected) return selectionFail();
            const acknowledged = await storage.flushOwnerPersistence(expected);
            if (acknowledged?.ok !== true || acknowledged.keysVerified !== 7 || acknowledged.passes !== 2) return selectionFail();
            // Owner save events may advance the local epoch. Reacquire the
            // complete target and journal witness rather than accepting the old one.
            const fresh = await reviewedSelectionLocal(options);
            if (!fresh || !samePending(fresh.record, record) || !selectionSame(after, fresh.after)
                || fresh.observed.token !== observed.token
                || !ns.transactionEquivalent(JSON.parse(fresh.after.json), fresh.observed.state)) return selectionFail();
            const persisted = await storage.verifyOwnerPersistence(expected);
            const final = await reviewedSelectionLocal(options);
            if (persisted?.ok !== true || persisted.keysVerified !== 7 || persisted.passes !== 2 || !final
                || !samePending(final.record, record) || !selectionSame(fresh.after, final.after)
                || final.epoch !== fresh.epoch
                || JSON.stringify(storage.captureOwnerPersistence()) !== JSON.stringify(expected)) return selectionFail();
            // Keep the original wire. This does not attest AudioFlix mirrors,
            // nonparticipating tabs or complete dashboard boot hydration.
            return { ok: true, ownersPersisted: true, requiresReconciliation: true, id: record.id, generation: observed.token };
        });
    }
    async function resolveReviewedSelection(options = {}) {
        return withSelectionResolution(options, async () => {
            const state = ns.state, review = await reviewedSelectionLocal(options);
            if (!review) return selectionFail();
            // Equality and the seven core keys are not enough to attest every
            // recovery owner, dashboard boot, or nonparticipating tabs. No
            // selection journal archival is authorized by this resolver yet.
            state.transactionConflict = 'selection-settlement-ownership-held';
            return selectionFail();
        });
    }
    async function captureReviewedAudioflixAuthority(binding, proposal) {
        const store = ns.getStore(), owner = window.EveAudioflixState, epoch = ns.state.localStateEpoch, db = window.IDBStore, request = ns.requestJson;
        if (!ns.isHttpContext() || !owner || !store?.captureReviewedAudioflixAuthority) return null;
        return store.captureReviewedAudioflixAuthority(binding, proposal, { readJournal, readAuthority: readSelectionAuthority, samePending, classify: classifySelection,
            current: () => ns.getStore() === store && window.EveAudioflixState === owner && ns.state.localStateEpoch === epoch && window.IDBStore === db && ns.requestJson === request });
    }
    const verifyReviewedAudioflixAuthority = async (binding, proposal) => !!binding?.sourceDigest && !!binding?.targetDigest && !!await captureReviewedAudioflixAuthority(binding, proposal);
    const preflightReviewedSelectionAudioflix = options => previewReviewedSelectionAudioflix(options, true);
    Object.assign(ns, { isReviewedSelectionLeaseCurrent: selectionLease.current, captureReviewedAudioflixAuthority, verifyReviewedAudioflixAuthority, preflightReviewedSelectionAudioflix, reviewStoreSelection, commitReviewedStoreSelection, inspectReviewedSelection, previewReviewedSelectionAudioflix, applyReviewedSelection, persistReviewedSelectionOwners, resolveReviewedSelection });
    Object.assign(ns, { hasTransactionJournalFence, beginTransactionJournal, finishTransactionJournal,
        transactionJournalReady, inspectTransactionRecovery, resolveTransactionRecovery });
    async function syncNow(force = true) {
        if (!ns.isHttpContext() || !await ns.guardSelectionRecovery?.(true)) return false;
        const remote = await ns.getRemoteStatus();
        if (ns.isTransactionStatus(remote)) {
            return ns.withOperationMonitor(async () => (await ns.transactionAction(remote, 'save', force))
                || { ok: false, error: 'Transactional save held; preserve local edits.' },
            { kind: 'save', startMessage: 'Preparing conditional modular save' });
        }
        if (!remote || !(remote.signature || remote.fileCount === 0) || !await ns.guardSelectionRecovery()) return false;
        const store = ns.getStore();
        if (!store?.captureState) return false;

        const currentState = store.captureState();
        const stateHash = ns.hashState(currentState);
        if (!force && (stateHash === ns.state.lastUploadedHash || stateHash === ns.state.lastSyncedLocalHash)) {
            return false;
        }

        return ns.withOperationMonitor(async () => {
            if (!await ns.guardSelectionRecovery()) return false;
            const { ok, payload } = await ns.requestJson('/api/eve-state/modular/save', {
                method: 'POST',
                body: JSON.stringify(currentState)
            });
            if (!ok || !payload?.ok) {
                return { ok: false, error: payload?.error || 'Failed to save modular state.' };
            }

            ns.state.lastUploadedHash = stateHash;
            ns.state.lastSyncedLocalHash = stateHash;
            ns.state.remoteSignature = payload?.status?.signature || ns.state.remoteSignature;
            return {
                ok: true,
                summary: payload.summary || {},
                status: payload.status || null
            };
        }, {
            kind: 'save',
            startMessage: 'Preparing modular save'
        });
    }

    async function pullNow(force = true) {
        if (!ns.isHttpContext() || !await ns.guardSelectionRecovery?.(true)) return false;
        const remoteStatus = await ns.getRemoteStatus();
        if (ns.isTransactionStatus(remoteStatus)) return !!(await ns.transactionAction(remoteStatus, 'pull'));
        if (!remoteStatus) return false;
        return ns.pullRemoteState(!!force, remoteStatus?.signature || '', {
            ignoreEnabled: true,
            allowEmptyRemoteApply: true,
            allowDestructiveRemoteApply: true
        });
    }

    async function normalizeBookmarkFilenames() {
        if (!ns.isHttpContext()) {
            return { ok: false, error: 'Normalization requires server mode (localhost or LAN URL).' };
        }

        if (!await ns.guardLegacyOperation()) return { ok: false, error: 'Operation held for transactional compatibility.' };
        const { ok, payload } = await ns.requestJson('/api/eve-state/modular/normalize-filenames', {
            method: 'POST'
        });
        if (!ok || !payload?.ok) {
            return { ok: false, error: payload?.error || 'Failed to normalize modular bookmark filenames.' };
        }

        await ns.pullRemoteState(true, payload?.status?.signature || '', {
            ignoreEnabled: true,
            allowEmptyRemoteApply: true,
            allowDestructiveRemoteApply: true
        });
        return { ok: true, status: payload?.status || null };
    }
    ns.contextSyncApi = Object.freeze({
        syncNow,
        pullNow,
        normalizeBookmarkFilenames
    });
})();