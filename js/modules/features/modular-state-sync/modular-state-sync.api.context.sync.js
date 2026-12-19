// --- Modular State Sync API: Sync/Pull Actions ---
window.EveDataStore = window.EveDataStore || {};

(function () {
    const ns = window.EveDataStore._modularSync = window.EveDataStore._modularSync || {};
    if (ns.contextSyncApi) return;

    // The existing IndexedDB wrapper owns strict conditional transactions. A
    // single origin-wide slot prevents one tab overwriting another's pending
    // save. A resolved tombstone is safer than an unconditional remove.
    const JOURNAL = 'eve.modular.transaction.pending.v1';
    const ARCHIVE = 'eve.modular.transaction.archive.v1.', selectionStages = ['prepare','core','knowledge','audio'].map(stage => 'eve.modular.selection.'+stage+'.v1');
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
    const heldOnly = kind => kind === 'selection' || kind === 'restore-prepared';
    const exactLength = r => r.kind === 'selection' ? 8 : r.kind === 'restore-prepared' && r.detached !== undefined ? 6 : 5;
    function validPending(r) {
        if (r?.schema !== 1 || !['save', 'restore', 'conflict', 'selection', 'restore-prepared'].includes(r.kind) || !validId(r.id)
            || !validToken(r.expected) || typeof r.wire !== 'string' || !r.wire.length
            || r.wire.length > maxWire || Object.keys(r).length !== exactLength(r) || (r.detached !== undefined && ns.validateDetachedRestoreBinding?.(r.detached) !== true)
            || (r.kind === 'selection' && !selectionIntent(r)) || (r.kind === 'restore-prepared' && !existingToken(r.expected))
            || (r.kind !== 'restore-prepared' && r.detached !== undefined)) return false;
        try { const v = JSON.parse(r.wire); return !!v && typeof v === 'object' && !Array.isArray(v); }
        catch { return false; }
    }
    const samePending = (a, b) => a?.schema === 1 && b?.schema === 1 && a.kind === b.kind && a.id === b.id
        && Object.keys(a).length === exactLength(a) && JSON.stringify(a.detached) === JSON.stringify(b.detached)
        && a.expected === b.expected && a.wire === b.wire && (a.kind !== 'selection' ||
            (a.sourcePath === b.sourcePath && a.targetPath === b.targetPath && a.targetFingerprint === b.targetFingerprint));
    function hasTransactionJournalFence() {
        try { return window.localStorage.getItem(FENCE) === '1'; } catch { return null; }
    }
    async function readJournal(key = JOURNAL) {
        const db = window.IDBStore;
        if (!db?.get || !db?.setIf || !db?.isAvailable) return { ok: false };
        try {
            const value = await db.get(key);
            const history = window.EveIndexedDbSelectionPromotion?.admissionHistoryRange?.();
            const heldSlots = ['eve.modular.selection.terminal.v1','eve.modular.selection.admission.v1',...(history?[history]:[])];
            if (!db.isAvailable() || (key === JOURNAL && (await Promise.all(heldSlots.map(slot => db.hasKey?.(slot)))).some(present => present !== false))
                || (key === JOURNAL && value?.kind !== 'selection'
                && (await Promise.all(selectionStages.map(stage => db.hasKey?.(stage)))).some(present => present !== false))) return { ok: false };
            if (isClear(value)) return { ok: true, pending: null, value };
            return validPending(value) && (value.detached === undefined || await ns.verifyDetachedRestoreWire?.(value) === true) ? { ok: true, pending: value, value } : { ok: false };
        } catch { return { ok: false }; }
    }
    async function beginTransactionJournal(expected, snapshot, kind = 'save', intent = {}) {
        try {
            const db = window.IDBStore;
            if (!validToken(expected) || !snapshot?.json || snapshot.json.length > maxWire || !db?.setIf) return null;
            // Sticky marker is only a downgrade fence; never a save authority.
            if (intent.detached !== undefined && !hasTransactionJournalFence()) return null;
            if (intent.detached === undefined) window.localStorage.setItem(FENCE, '1');
            if (!hasTransactionJournalFence()) return null;
            const id = Array.from(window.crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('');
            const record = { schema: 1, kind, id, expected, wire: snapshot.json, ...(kind === 'selection' ?
                { sourcePath: intent.sourcePath, targetPath: intent.targetPath, targetFingerprint: intent.targetFingerprint } : {}) };
            if (kind === 'restore-prepared' && intent.detached !== undefined) record.detached = intent.detached;
            if (!validPending(record) || (record.detached !== undefined && await ns.verifyDetachedRestoreWire?.(record) !== true) || !await db.setIf(JOURNAL, record,
                old => isClear(old) && (intent.current?.() ?? true), {absentKeys:selectionStages,witnesses:intent.witnesses})) return null;
            const witness = await readJournal();
            return witness.ok && samePending(witness.pending, record) ? record : null;
        } catch { return null; }
    }
    async function finishTransactionJournal(record, archive = false, current = () => true) {
        try {
            const db = window.IDBStore;
            if (!validPending(record) || heldOnly(record.kind)) return false;
            const clear = { schema: 1, kind: 'clear', id: record.id };
            const key = ARCHIVE + record.id;
            if (archive) {
                const keys = await db.keys();
                if (!db.isAvailable() || keys.filter(k => typeof k === 'string' && k.startsWith(ARCHIVE)).length >= 8
                    || keys.includes(key)) return false;
            }
            if (!current() || !await db.setIf(JOURNAL, clear, old => current() && samePending(old, record), { ...(archive ? { backupKey: key, backupPrefix: ARCHIVE, backupLimit: 8 } : {}), absentKeys: selectionStages })) return false;
            const witness = await readJournal();
            if (!witness.ok || witness.value?.kind !== 'clear' || witness.value.id !== record.id) return false;
            if (archive) {
                const archived = await readJournal(key);
                if (!archived.ok || !samePending(archived.pending, record)) return false;
            }
            return current();
        } catch { return false; }
    }
    async function reviewRemote(record, expectedGeneration = '') {
        const state = ns.state, epoch = state.localStateEpoch, generation = state.transactionGeneration, db = window.IDBStore;
        const current = () => ns.state === state && window.IDBStore === db
            && state.localStateEpoch === epoch && state.transactionGeneration === generation;
        const before = ns.transactionPayload(await ns.captureStatePayloadAsync({ forceFresh: true }));
        const { ok, payload } = await ns.requestJson('/api/eve-state/modular/load');
        const token = payload?.status?.generation;
        const after = ns.transactionPayload(await ns.captureStatePayloadAsync({ forceFresh: true }));
        if (!ok || !payload?.ok || payload.status?.protocol !== 'transaction-v3' || !validToken(token)
            || token.endsWith(':absent') || token.slice(0, 67) !== record.expected.slice(0, 67)
            || (expectedGeneration && token !== expectedGeneration) || !current()
            || !before?.hash || !after?.hash || !payload.state
            || !ns.transactionEquivalent(JSON.parse(before.json), JSON.parse(after.json))
            || !ns.transactionEquivalent(JSON.parse(after.json), payload.state)) return null;
        return { local: after, remote: payload.state, status: payload.status, current };
    }
    async function transactionJournalReady(reconcile = false) {
        const entry = await readJournal();
        if (!entry.ok) return false;
        if (!entry.pending) return true;
        if (!reconcile || heldOnly(entry.pending.kind)) return false;
        try {
            const reviewed = await reviewRemote(entry.pending);
            if (!reviewed || !ns.transactionEquivalent(JSON.parse(entry.pending.wire), reviewed.remote)) return false;
            if (!await finishTransactionJournal(entry.pending, false, reviewed.current) || !reviewed.current()) return false;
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
            ...(r.detached ? {detached:r.detached} : {}), ...(options.includeWire === true ? { wire: r.wire } : {}) } : null };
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
            if (!entry.ok || entry.pending?.id !== options.id || heldOnly(entry.pending.kind)) return { ok: false };
            const reviewed = await reviewRemote(entry.pending, options.expectedGeneration);
            if (!reviewed || !await finishTransactionJournal(entry.pending, true, reviewed.current) || !reviewed.current()) return { ok: false };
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
    const selectedJournalSame = async journal => {
        const entry = await readJournal();
        return entry.ok && samePending(entry.pending, journal);
    };
    async function commitSelection(review, source = null) {
        const state = ns.state, current = () => source ? source.current() : !window.EveAudioflixState;
        const base = await cleanSelectionBaseline();
        if (!current() || !base || base.expected !== review.expected || base.sourcePath !== review.sourcePath
            || (source && !await source.verify()) || base.epoch !== state.localStateEpoch || !current()) return selectionFail();
        const journal = await beginTransactionJournal(base.expected, base.local, 'selection', review);
        if (!journal) return selectionFail();
        state.transactionConflict = 'selection-unconfirmed';
        if (base.epoch !== state.localStateEpoch || !selectionSame(base.local, await selectionCapture())
            || (source && (!await source.verify() || !await selectedJournalSame(journal)))
            || base.epoch !== state.localStateEpoch || !current()) return selectionFail();
        const { ok, payload: r } = await selectionPost('selection-commit', { mode: 'commit-selection-v1', layer: 'store',
            targetPath: journal.targetPath, targetFingerprint: journal.targetFingerprint, confirmed: true }, journal.expected);
        if (!ok || !r?.ok || r.layer !== 'store' || r.selected !== true || r.requiresLoad !== true
            || r.previousGeneration !== journal.expected || r.rootPath !== journal.targetPath || r.targetFingerprint !== journal.targetFingerprint
            || r.selection?.layer !== 'store') return selectionFail();
        const observed = await readSelectionAuthority();
        if (classifySelection(journal, observed) !== 'target-reviewed'
            || (source && (!selectionSame(base.local, await selectionCapture())
                || !await source.verify() || !await selectedJournalSame(journal)
                || base.epoch !== state.localStateEpoch || !current()))) return selectionFail();
        // Local data is not applied. On drift, leave the journal for inspection.
        return { ok: true, selected: true, requiresReconciliation: true, id: journal.id, generation: observed.token };
    }
    const validSelectionConfirmation = (review, confirmed) => ns.isHttpContext() && confirmed === true
        && review?.ok === true && selectionIntent(review);
    async function commitReviewedStoreSelection(review, confirmed = false) {
        const state = ns.state;
        if (window.EveAudioflixState || state.transactionBusy || !validSelectionConfirmation(review, confirmed)) return selectionFail();
        state.transactionBusy = true;
        try { return await commitSelection(review); } catch { return selectionFail(); } finally { state.transactionBusy = false; }
    }
    async function commitReviewedNativeStoreSelection(review, confirmed = false) {
        const intent = Object.freeze({ ok: review?.ok, expected: review?.expected, sourcePath: review?.sourcePath,
            targetPath: review?.targetPath, targetFingerprint: review?.targetFingerprint });
        if (!validSelectionConfirmation(intent, confirmed) || !selectionLease.beforeJournal) return selectionFail();
        const store = ns.getStore(), seal = store?.captureReviewedAudioflixSource?.();
        if (!seal) return selectionFail();
        // Use only an already idle owner; never flush or drain while holding this lock.
        return selectionLease.beforeJournal(async held => {
            const current = () => held() && ns.getStore() === store && seal.current();
            const source = { current, verify: async () => current() && await seal.verify() && current() };
            return await source.verify() ? commitSelection(intent, source) : selectionFail();
        });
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
    const selectionLease = ns.createReviewedSelectionLease?.(selectionFail) ?? { current: () => false, run: selectionFail };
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
    async function previewReviewedSelectionAudioflix(options = {}, requireSource = false) {
        return withSelectionResolution(options, async lease => {
            if (requireSource === 'native-terminal-inspect') return window.EveDataStore._nativeAudio?.inspectTerminal(options,lease,async (journal,wire) => {
                const a=await readSelectionAuthority(), b=await readSelectionAuthority();
                return [a,b].every(v=>classifySelection(journal,v)==='target-reviewed'&&v.token===lease.generation&&JSON.stringify(v.state)===wire);
            }) ?? selectionFail();
            if (['reconcile-native-core-cold', 'stage-native-knowledge-cold'].includes(options.decision)) return requireSource === 'native-reconcile'
                ? window.EveDataStore._nativeReservation?.reconcileColdCore(ns, options, lease,
                    { readJournal, readAuthority: readSelectionAuthority, classify: classifySelection, samePending }) ?? selectionFail()
                : selectionFail();
            if (requireSource === 'native-reconcile') return ns.getStore()?.reconcileReviewedNativeOwners?.(options, lease) ?? selectionFail();
            if (requireSource === 'native-audio') return window.EveDataStore._nativeReservation?.advanceAudio(ns,options,lease,
                { readJournal, readAuthority:readSelectionAuthority, classify:classifySelection }) ?? selectionFail();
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
    const ownerActions = ns.createReviewedSelectionOwnerActions?.(ns, {
        withSelectionResolution, reviewedSelectionLocal, selectionFail, selectionCapture, readSelectionAuthority,
        readJournal, selectionSame, classifySelection, samePending
    });
    const applyReviewedSelection = ownerActions?.applyReviewedSelection ?? (async () => selectionFail());
    const persistReviewedSelectionOwners = ownerActions?.persistReviewedSelectionOwners ?? (async () => selectionFail());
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
    const captureReviewedAudioflixAuthority = async (binding, proposal) => window.EveDataStore._nativeReservation?.captureAuthority(
        ns, binding, proposal, { readJournal, readAuthority: readSelectionAuthority, samePending, classify: classifySelection });
    const verifyReviewedAudioflixAuthority = async (binding, proposal) => !!binding?.sourceDigest && !!binding?.targetDigest && !!await captureReviewedAudioflixAuthority(binding, proposal);
    const preflightReviewedSelectionAudioflix = options => previewReviewedSelectionAudioflix(options, true);
    Object.assign(ns, { isReviewedSelectionLeaseCurrent: selectionLease.current, captureReviewedAudioflixAuthority, verifyReviewedAudioflixAuthority, preflightReviewedSelectionAudioflix, reviewStoreSelection, commitReviewedStoreSelection, commitReviewedNativeStoreSelection, inspectReviewedSelection, previewReviewedSelectionAudioflix, applyReviewedSelection, persistReviewedSelectionOwners, resolveReviewedSelection });
    Object.assign(ns, { hasTransactionJournalFence, beginTransactionJournal, finishTransactionJournal,
        transactionJournalReady, inspectTransactionRecovery, resolveTransactionRecovery });
    async function syncNow(force = true, restoreGeneration = null) {
        if (!ns.isHttpContext() || !await ns.guardSelectionRecovery?.(true)) return false;
        const remote = await ns.getRemoteStatus();
        if (ns.isTransactionStatus(remote)) {
            return ns.withOperationMonitor(async () => (await ns.transactionAction(remote, 'save', force, '', restoreGeneration))
                || { ok: false, error: 'Transactional save held; preserve local edits.' },
            { kind: 'save', startMessage: 'Preparing conditional modular save' });
        }
        if (restoreGeneration || !remote || !(remote.signature || remote.fileCount === 0) || !await ns.guardSelectionRecovery()) return false;
        const store = ns.getStore();
        if (!store?.captureState) return false;

        const currentState = store.captureState();
        const stateHash = ns.hashState(currentState);
        if (!force && (stateHash === ns.state.lastUploadedHash || stateHash === ns.state.lastSyncedLocalHash)) {
            return false;
        }

        return ns.withOperationMonitor(async () => {
            if (!await ns.guardSelectionRecovery() || ns.isTransactionStatus(null)) return false;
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
