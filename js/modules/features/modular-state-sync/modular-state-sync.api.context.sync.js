// --- Modular State Sync API: Sync/Pull Actions ---
window.EveDataStore = window.EveDataStore || {};

(function () {
    const ns = window.EveDataStore._modularSync = window.EveDataStore._modularSync || {};
    if (ns.contextSyncApi) return;

    // The existing IndexedDB wrapper owns strict conditional transactions. A
    // single origin-wide slot prevents one tab overwriting another's pending
    // save. A resolved tombstone is safer than an unconditional remove.
    const JOURNAL = 'eve.modular.transaction.pending.v1';
    const ARCHIVE = 'eve.modular.transaction.archive.v1.';
    const FENCE = 'eve.modular.transaction.v3-seen';
    const validToken = token => typeof token === 'string'
        && /^v3:[0-9a-f]{64}:(?:absent|(?:0|[1-9][0-9]{0,17}):[0-9a-f]{64})$/.test(token);
    const validId = id => typeof id === 'string' && /^[0-9a-f]{32}$/.test(id);
    const maxWire = 64 * 1024 * 1024;
    const isClear = r => r === undefined || (r?.schema === 1 && r.kind === 'clear' && validId(r.id)
        && Object.keys(r).length === 3);
    function validPending(r) {
        if (r?.schema !== 1 || !['save', 'restore', 'conflict'].includes(r.kind) || !validId(r.id)
            || !validToken(r.expected) || typeof r.wire !== 'string' || !r.wire.length
            || r.wire.length > maxWire || Object.keys(r).length !== 5) return false;
        try { const v = JSON.parse(r.wire); return !!v && typeof v === 'object' && !Array.isArray(v); }
        catch { return false; }
    }
    const samePending = (a, b) => a?.schema === 1 && a.kind === b.kind && a.id === b.id
        && a.expected === b.expected && a.wire === b.wire && Object.keys(a).length === 5;
    function hasTransactionJournalFence() {
        try { return window.localStorage.getItem(FENCE) === '1'; } catch { return false; }
    }
    async function readJournal(key = JOURNAL) {
        const db = window.IDBStore;
        if (!db?.get || !db?.setIf || !db?.isAvailable) return { ok: false };
        try {
            const value = await db.get(key);
            if (!db.isAvailable()) return { ok: false };
            if (isClear(value)) return { ok: true, pending: null, value };
            return validPending(value) ? { ok: true, pending: value, value } : { ok: false };
        } catch { return { ok: false }; }
    }
    async function beginTransactionJournal(expected, snapshot, kind = 'save') {
        try {
            const db = window.IDBStore;
            if (!validToken(expected) || !snapshot?.json || snapshot.json.length > maxWire || !db?.setIf) return null;
            // Sticky marker is only a downgrade fence; never a save authority.
            window.localStorage.setItem(FENCE, '1');
            if (!hasTransactionJournalFence()) return null;
            const id = Array.from(window.crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('');
            const record = { schema: 1, kind, id, expected, wire: snapshot.json };
            if (!validPending(record) || !await db.setIf(JOURNAL, record, isClear)) return null;
            const witness = await readJournal();
            return witness.ok && samePending(witness.pending, record) ? record : null;
        } catch { return null; }
    }
    async function finishTransactionJournal(record, archive = false) {
        try {
            const db = window.IDBStore;
            if (!validPending(record)) return false;
            const clear = { schema: 1, kind: 'clear', id: record.id };
            const key = ARCHIVE + record.id;
            if (archive) {
                const keys = await db.keys();
                if (!db.isAvailable() || keys.filter(k => typeof k === 'string' && k.startsWith(ARCHIVE)).length >= 8
                    || keys.includes(key)) return false;
            }
            if (!await db.setIf(JOURNAL, clear, old => samePending(old, record), archive ? { backupKey: key } : {})) return false;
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
        if (!reconcile) return false;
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
            if (!entry.ok || entry.pending?.id !== options.id) return { ok: false };
            const reviewed = await reviewRemote(entry.pending, options.expectedGeneration);
            if (!reviewed || !await finishTransactionJournal(entry.pending, true)) return { ok: false };
            ns.acceptTransaction(reviewed.local.hash, reviewed.status);
            return { ok: true, archivedId: entry.pending.id, generation: reviewed.status.generation };
        } catch { return { ok: false }; }
        finally { state.transactionBusy = false; }
    }
    Object.assign(ns, { hasTransactionJournalFence, beginTransactionJournal, finishTransactionJournal,
        transactionJournalReady, inspectTransactionRecovery, resolveTransactionRecovery });
    async function syncNow(force = true) {
        if (!ns.isHttpContext()) return false;
        const remote = await ns.getRemoteStatus();
        if (ns.isTransactionStatus(remote)) {
            return ns.withOperationMonitor(async () => (await ns.transactionAction(remote, 'save', force))
                || { ok: false, error: 'Transactional save held; preserve local edits.' },
            { kind: 'save', startMessage: 'Preparing conditional modular save' });
        }
        if (!remote || !(remote.signature || remote.fileCount === 0)) return false;
        const store = ns.getStore();
        if (!store?.captureState) return false;

        const currentState = store.captureState();
        const stateHash = ns.hashState(currentState);
        if (!force && (stateHash === ns.state.lastUploadedHash || stateHash === ns.state.lastSyncedLocalHash)) {
            return false;
        }

        return ns.withOperationMonitor(async () => {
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
        if (!ns.isHttpContext()) return false;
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