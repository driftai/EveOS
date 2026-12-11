// --- Modular State Sync Engine: Sync Core ---
window.EveDataStore = window.EveDataStore || {};

(function () {
    const ns = window.EveDataStore._modularSync = window.EveDataStore._modularSync || {};
    if (ns.engineSyncReady) return;
    if (!ns.sharedReady) {
        console.warn('[ModularStateSync] Shared helpers missing; engine sync not initialized.');
        return;
    }

    const { constants, state } = ns;

    function getStateLinks(sourceState) {
        if (Array.isArray(sourceState?.bookmarks?.links)) return sourceState.bookmarks.links;
        if (Array.isArray(sourceState?.links)) return sourceState.links;
        return [];
    }

    function isDefaultWelcomeLink(link) {
        return String(link?.title || '') === 'Welcome'
            && String(link?.url || '') === '#'
            && String(link?.category || '') === 'Start';
    }

    function countRealLinks(candidateLinks) {
        return Array.isArray(candidateLinks)
            ? candidateLinks.filter((link) => link && !isDefaultWelcomeLink(link)).length
            : 0;
    }

    function getLocalLinks() {
        if (typeof window.getLiveLinks === 'function') return window.getLiveLinks();
        if (Array.isArray(window.eveState?.links)) return window.eveState.links;
        if (Array.isArray(window.links)) return window.links;
        return [];
    }

    function getLocalRealLinkCount() {
        const liveCount = countRealLinks(getLocalLinks());
        const loadedCount = Number(window.__eveLastCoreDataLoadSummary?.realLinkCount || 0);
        return Math.max(liveCount, Number.isFinite(loadedCount) ? loadedCount : 0);
    }

    function getAudioflix(sourceState) {
        if (sourceState?.audioflix && typeof sourceState.audioflix === 'object') return sourceState.audioflix;
        const legacy = sourceState?.bookmarks?.config?.audioflix;
        return legacy && typeof legacy === 'object' ? legacy : null;
    }

    function shouldRejectShrinkingRemoteAudioflix(incomingState, options = {}) {
        if (options?.allowDestructiveRemoteApply) return false;
        const incoming = getAudioflix(incomingState);
        if (!incoming) return false;
        const local = window.EveAudioflixState?.ensure?.() || window.eveState?.config?.audioflix;
        const localCount = Array.isArray(local?.music) ? local.music.length : 0;
        const incomingCount = Array.isArray(incoming.music) ? incoming.music.length : 0;
        if (localCount < 25 || incomingCount >= localCount) return false;
        return localCount - incomingCount >= 10 && incomingCount / Math.max(1, localCount) < 0.5;
    }

    function shouldRejectEmptyRemoteState(incomingState, options = {}) {
        if (options?.allowEmptyRemoteApply || options?.allowDestructiveRemoteApply) return false;
        const localRealLinks = getLocalRealLinkCount();
        if (localRealLinks <= 0) return false;
        return countRealLinks(getStateLinks(incomingState)) <= 0;
    }

    function shouldRejectShrinkingRemoteState(incomingState, options = {}) {
        if (options?.allowDestructiveRemoteApply) return false;
        const localRealLinks = getLocalRealLinkCount();
        const incomingRealLinks = countRealLinks(getStateLinks(incomingState));
        if (localRealLinks < 25) return false;
        if (incomingRealLinks >= localRealLinks) return false;
        const missingCount = localRealLinks - incomingRealLinks;
        const shrinkRatio = incomingRealLinks / Math.max(1, localRealLinks);
        return missingCount >= 10 && shrinkRatio < 0.5;
    }

    async function captureLocalPayload(options = {}) {
        const snapshot = typeof ns.captureStatePayloadAsync === 'function'
            ? await ns.captureStatePayloadAsync(options) : ns.captureStatePayload?.(options) || null;
        return state.transactionProtocol ? ns.transactionPayload(snapshot) : snapshot;
    }

    async function captureLocalHash(options = {}) {
        return (await captureLocalPayload(options))?.hash || '';
    }
    // An unreadable fence holds legacy actions without inventing a v3 observation.
    function isTransactionStatus(status) {
        const fence = status?.protocol === 'transaction-v3' || ns.hasTransactionJournalFence?.();
        if (fence === true) state.transactionProtocol = true;
        return !!state.transactionProtocol || fence === null;
    }
    function generation(status) {
        const token = status?.generation;
        return status?.protocol === 'transaction-v3' && typeof token === 'string'
            && /^v3:[0-9a-f]{64}:(?:absent|(?:0|[1-9][0-9]{0,17}):[0-9a-f]{64})$/.test(token) ? token : '';
    }
    function holdTransaction(reason) {
        if (state.transactionConflict !== reason) console.warn('[ModularStateSync] Transaction held:', reason);
        state.transactionConflict = reason;
        return false;
    }
    function acceptTransaction(hash, status) {
        state.transactionGeneration = generation(status);
        state.lastUploadedHash = state.lastSyncedLocalHash = hash;
        state.remoteSignature = status.signature || '';
        state.transactionConflict = '';
    }
    async function transactionLoad(options = {}) {
        const before = await captureLocalHash({ forceFresh: true });
        if (!before) return false;
        const epoch = state.localStateEpoch;
        const { ok, payload } = await ns.requestJson('/api/eve-state/modular/load');
        const token = generation(payload?.status);
        if (!ok || !payload?.ok || !token || !await guardSelectionRecovery()) return holdTransaction('load-unverified');
        const current = await captureLocalPayload({ forceFresh: true }), after = current?.hash;
        if (!after || before !== after || epoch !== state.localStateEpoch) {
            if (current?.hash) await ns.beginTransactionJournal(state.transactionGeneration || token, current, 'conflict');
            return holdTransaction('local-edit-during-load');
        }
        const incoming = payload.state;
        const baseline = state.lastSyncedLocalHash;
        const previous = state.transactionGeneration;
        if (previous && previous.slice(0,67) !== token.slice(0,67)) { await ns.beginTransactionJournal(previous, current, 'conflict'); return holdTransaction('selection-changed'); }
        if (incoming === null && token.endsWith(':absent')) {
            if (previous || baseline) { await ns.beginTransactionJournal(previous || token, current, 'conflict'); return holdTransaction('remote-absent'); }
            state.transactionGeneration = token;
            return true; // Initial absent store, bound to this exact selection.
        }
        if (token.endsWith(':absent') || !incoming || typeof incoming !== 'object' || Array.isArray(incoming)) return holdTransaction('load-invalid');
        const hash = ns.hashState(incoming);
        if (!hash) return holdTransaction('load-invalid');
        if (ns.transactionEquivalent(JSON.parse(current.json), incoming)) { acceptTransaction(after, payload.status); return true; }
        // A verified save acknowledges the submitted local baseline, not the server's normalized JSON.
        if (!state.transactionConflict && previous === token && baseline && after === baseline) return true;
        if (state.transactionConflict || !previous || !baseline || after !== baseline) {
            await ns.beginTransactionJournal(previous || token, current, 'conflict');
            return holdTransaction('pending-local-edits');
        }
        if (!await guardSelectionRecovery() || shouldRejectEmptyRemoteState(incoming) || shouldRejectShrinkingRemoteState(incoming)
            || shouldRejectShrinkingRemoteAudioflix(incoming)) return holdTransaction('destructive-remote');
        const store = ns.getStore();
        state.applyingRemoteState = true;
        try {
            if (!store?.applyState(incoming)) return holdTransaction('apply-unverified');
            ns.invalidateLocalStateHash?.();
            // Commit the browser baseline only after owned-content verification.
            ns.refreshUiAfterRemoteApply();
            const appliedEpoch = state.localStateEpoch, applied = await captureLocalPayload({ forceFresh: true });
            if (!applied?.hash || appliedEpoch !== state.localStateEpoch
                || !ns.transactionEquivalent(JSON.parse(applied.json), incoming)) return holdTransaction('post-apply-local-divergence');
            acceptTransaction(applied.hash, payload.status);
            return true;
        } finally { state.applyingRemoteState = false; }
    }
    async function transactionSave(force, knownHash = '') {
        if (state.transactionConflict || !state.transactionGeneration) return false;
        const expected = state.transactionGeneration;
        const snapshot = await captureLocalPayload({ forceFresh: true });
        if (!snapshot?.hash || typeof snapshot.json !== 'string' || (knownHash && knownHash !== snapshot.hash)) return false;
        if (!force && snapshot.hash === state.lastSyncedLocalHash) return false;
        const journal = await ns.beginTransactionJournal(expected, snapshot);
        if (!journal) return holdTransaction('recovery-pending');
        try {
            const wire = snapshot.json;
            const body = typeof window.EveCooperativeWork?.jsonBody === 'function'
                ? await window.EveCooperativeWork.jsonBody(wire)
                : typeof window.Blob === 'function' ? new window.Blob([wire], { type: 'application/json' }) : wire;
            const { ok, payload } = await ns.requestJson('/api/eve-state/modular/save', {
                method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Eve-Expected-Generation': expected }, body
            });
            const token = generation(payload?.status);
            if (!ok || !payload?.ok || !token || token === expected || token.endsWith(':absent') || token.slice(0,67) !== expected.slice(0,67)) {
                return holdTransaction('save-unconfirmed');
            }
            if (!await ns.finishTransactionJournal(journal)) return holdTransaction('recovery-unconfirmed');
            acceptTransaction(snapshot.hash, payload.status);
            return { ok: true, summary: payload.summary || {}, status: payload.status };
        } catch { return holdTransaction('save-unconfirmed'); }
    }
    async function transactionAction(status, action = 'auto', force = false, knownHash = '', restoreGeneration = null) {
        if (!isTransactionStatus(status)) return false;
        if (status?.protocol !== 'transaction-v3') return holdTransaction('protocol-unverified');
        if (state.transactionBusy) return false;
        state.transactionBusy = true;
        try {
            if (state.transactionConflict && action !== 'pull') return false;
            if (!await ns.transactionJournalReady(action === 'pull')) return holdTransaction('recovery-pending');
            if (action === 'pull') return await transactionLoad();
            if (restoreGeneration !== null && (!restoreGeneration || restoreGeneration !== state.transactionGeneration)) return false;
            if (!state.transactionGeneration && !await transactionLoad()) return false;
            const hash = await captureLocalHash({ forceFresh: true });
            if (!hash || (restoreGeneration !== null && restoreGeneration !== state.transactionGeneration)) return false;
            if (action === 'save' || state.transactionGeneration.endsWith(':absent') || hash !== state.lastSyncedLocalHash) {
                return await transactionSave(force, knownHash || hash);
            }
            // Only an authoritative load can refresh a clean baseline. Cached
            // poll hints are not comparable to a generation token.
            if (status.changeHint && status.changeHint === state.transactionHint) return false;
            const loaded = await transactionLoad();
            if (loaded) state.transactionHint = status.changeHint || '';
            return loaded;
        } catch { return holdTransaction('transaction-unverified'); }
        finally { state.transactionBusy = false; }
    }
    // Inspect durable selection recovery before automatic capture or legacy mutation.
    async function guardSelectionRecovery(allowTransactionRecovery = false) {
        try { const r = await ns.inspectTransactionRecovery(); return r?.ok === true && (!r.pending || (allowTransactionRecovery && !['selection','restore-prepared'].includes(r.pending.kind))); }
        catch { return false; }
    }
    async function guardLegacyOperation() {
        try {
            const status = await ns.getRemoteStatus();
            return !isTransactionStatus(status) && hasUsableRemoteStatus(status) && await guardSelectionRecovery();
        } catch { return false; }
    }
    async function pushLocalState(force = false, knownHash = '', options = {}) {
        const ignoreEnabled = !!options?.ignoreEnabled;
        if (!ns.isHttpContext() || (!ignoreEnabled && !ns.isEnabled()) || !await guardSelectionRecovery(true)) return false;

        if (isTransactionStatus(null)) return !!(await transactionAction(await ns.getRemoteStatus(), 'save', force, knownHash));
        if (!await guardSelectionRecovery()) return false;

        const snapshot = await captureLocalPayload({ forceFresh: !knownHash });
        if (!snapshot?.hash || typeof snapshot.json !== 'string') return false;
        if (knownHash && snapshot.hash !== knownHash) return false;

        const stateHash = snapshot.hash;
        if (!force && (stateHash === state.lastUploadedHash || stateHash === state.lastSyncedLocalHash)) return false;

        const body = typeof window.EveCooperativeWork?.jsonBody === 'function'
            ? await window.EveCooperativeWork.jsonBody(snapshot.json)
            : typeof window.Blob === 'function' ? new window.Blob([snapshot.json], { type: 'application/json' }) : snapshot.json;
        if (!await guardSelectionRecovery() || isTransactionStatus(null)) return false;
        const { ok, payload } = await ns.requestJson('/api/eve-state/modular/save', {
            method: 'POST',
            // Blob-backed upload avoids Chromium's synchronous large inline-body
            // transport copy. It owns the same immutable JSON; hash/receipt fences stay unchanged.
            body
        });
        if (!ok || !payload?.ok) {
            console.warn('[ModularStateSync] Save failed:', payload?.error || 'Unknown error');
            return false;
        }

        // This hash describes the immutable payload actually accepted remotely.
        // A newer local mutation may already have advanced localStateEpoch; do
        // not overwrite its memo, only advance the remote/local sync baseline.
        state.lastUploadedHash = stateHash;
        state.lastSyncedLocalHash = stateHash;
        state.remoteSignature = payload?.status?.signature || state.remoteSignature;
        return true;
    }

    async function pullRemoteState(force = false, knownSignature = '', options = {}) {
        const ignoreEnabled = !!options?.ignoreEnabled;
        if (!ns.isHttpContext() || (!ignoreEnabled && !ns.isEnabled()) || !await guardSelectionRecovery(true)) return false;

        if (isTransactionStatus(null)) return !!(await transactionAction(await ns.getRemoteStatus(), 'pull'));
        if (!await guardSelectionRecovery()) return false;
        const store = ns.getStore();
        if (!store?.applyState) return false;

        if (!force && knownSignature && state.remoteSignature && knownSignature === state.remoteSignature) {
            return false;
        }

        const { ok, payload } = await ns.requestJson('/api/eve-state/modular/load');
        if (!ok || !payload?.ok) {
            console.warn('[ModularStateSync] Load failed:', payload?.error || 'Unknown error');
            return false;
        }

        if (isTransactionStatus(payload?.status) || !await guardSelectionRecovery()) return holdTransaction('authoritative-load-required');
        const incomingState = payload?.state;
        if (!incomingState || typeof incomingState !== 'object') return false;
        if (shouldRejectEmptyRemoteState(incomingState, options)) {
            state.lastRejectedRemoteAt = Date.now();
            state.rejectedRemoteReason = 'empty-remote';
            state.rejectedRemoteSignature = payload?.status?.signature || knownSignature || '';
            console.warn('[ModularStateSync] Skipped empty remote state over non-empty local state.');
            return false;
        }
        if (shouldRejectShrinkingRemoteState(incomingState, options)) {
            state.lastRejectedRemoteAt = Date.now();
            state.rejectedRemoteReason = 'destructive-shrink';
            state.rejectedRemoteSignature = payload?.status?.signature || knownSignature || '';
            console.warn('[ModularStateSync] Skipped shrinking remote state over larger local state.');
            return false;
        }
        if (shouldRejectShrinkingRemoteAudioflix(incomingState, options)) {
            state.lastRejectedRemoteAt = Date.now();
            state.rejectedRemoteReason = 'destructive-audioflix-shrink';
            state.rejectedRemoteSignature = payload?.status?.signature || knownSignature || '';
            console.warn('[ModularStateSync] Skipped shrinking remote Audioflix state over a larger local library.');
            return false;
        }

        const localHash = await captureLocalHash();
        const incomingHash = ns.hashState(incomingState);
        if (!force && localHash && incomingHash === localHash) {
            state.remoteSignature = payload?.status?.signature || knownSignature || state.remoteSignature;
            state.lastUploadedHash = localHash;
            state.lastSyncedLocalHash = localHash;
            return false;
        }

        if (!await guardSelectionRecovery() || isTransactionStatus(null)) return false;
        state.applyingRemoteState = true;
        try {
            const applied = !!store.applyState(incomingState);
            if (!applied) return false;

            // Remote state was applied locally — invalidate the hash memo so the
            // post-apply capture reflects the new state instead of a stale cache.
            if (typeof ns.invalidateLocalStateHash === 'function') ns.invalidateLocalStateHash();
            const appliedHash = await captureLocalHash() || incomingHash;
            ns.refreshUiAfterRemoteApply();
            state.remoteSignature = payload?.status?.signature || knownSignature || state.remoteSignature;
            state.lastUploadedHash = appliedHash;
            state.lastSyncedLocalHash = appliedHash;
            return true;
        } finally {
            state.applyingRemoteState = false;
        }
    }

    function queueFollowupSync() {
        if (!state.syncQueued) return;
        state.syncQueued = false;
        if (state.applyingRemoteState || !ns.isHttpContext() || !ns.isEnabled()) return;
        setTimeout(() => { void ns.syncCycle(); }, 0);
    }

    // An unavailable status is not proof of an empty remote store.
    function hasUsableRemoteStatus(status) {
        return !!status && (typeof status.signature === 'string' && !!status.signature.trim()
            || status.fileCount === 0 && (status.signature === '' || status.signature == null));
    }

    async function syncCycle() {
        if (state.applyingRemoteState) return;
        if (state.syncInFlight) {
            // A mutation/interval arriving while worker capture or transport is
            // awaited must not disappear. One coalesced follow-up is enough.
            state.syncQueued = true;
            return;
        }
        state.syncInFlight = true;
        try {
            if (!await guardSelectionRecovery(true)) return;
            let localHash = await captureLocalHash();
            let localDirty = ns.isLocalDirty(localHash);
            let hasBaseline = !!(state.lastUploadedHash || state.lastSyncedLocalHash);
            const shouldCheckRemote = (state.transactionProtocol && !state.transactionGeneration) || !hasBaseline || localDirty || !state.remoteSignature || ns.shouldRunIdleRemoteCheck();
            let remoteStatus = null;

            if (shouldCheckRemote) {
                state.lastRemoteCheckAt = Date.now();
                remoteStatus = await ns.getRemoteStatus();
                if (isTransactionStatus(remoteStatus)) { await transactionAction(remoteStatus); return; }
                if (!hasUsableRemoteStatus(remoteStatus) || !await guardSelectionRecovery()) return;
                // Remote status is an awaited boundary. Refresh local identity
                // before making a push/pull decision so a mutation that occurred
                // while awaiting cannot pair an older hash with newer payload.
                localHash = await captureLocalHash();
                localDirty = ns.isLocalDirty(localHash);
                hasBaseline = !!(state.lastUploadedHash || state.lastSyncedLocalHash);

                if (!hasBaseline && remoteStatus?.signature) {
                    const rejectedAt = state.lastRejectedRemoteAt || 0;
                    const pulled = await pullRemoteState(true, remoteStatus.signature);
                    if (!pulled && state.lastRejectedRemoteAt && state.lastRejectedRemoteAt !== rejectedAt) {
                        const fallbackHash = await captureLocalHash();
                        if (fallbackHash) await pushLocalState(true, fallbackHash);
                    }
                    return;
                }

                if (remoteStatus?.signature && state.remoteSignature && remoteStatus.signature !== state.remoteSignature) {
                    if (localDirty && ns.getConflictStrategy() === constants.CONFLICT_LOCAL_WINS) {
                        await pushLocalState(true, localHash);
                    } else {
                        const rejectedAt = state.lastRejectedRemoteAt || 0;
                        const pulled = await pullRemoteState(true, remoteStatus.signature);
                        if (!pulled && state.lastRejectedRemoteAt && state.lastRejectedRemoteAt !== rejectedAt) {
                            const fallbackHash = await captureLocalHash();
                            if (fallbackHash) await pushLocalState(true, fallbackHash);
                        }
                    }
                    return;
                }

                if (remoteStatus?.signature && !state.remoteSignature) {
                    state.remoteSignature = remoteStatus.signature;
                }
            }

            if (!hasBaseline && remoteStatus?.fileCount === 0 && !remoteStatus.signature && localHash) {
                await pushLocalState(true, localHash);
                return;
            }

            if (localDirty) {
                await pushLocalState(false, localHash);
            }
        } catch (error) {
            console.warn('[ModularStateSync] Sync cycle failed:', error);
        } finally {
            state.syncInFlight = false;
            queueFollowupSync();
        }
    }

    async function bootstrap() {
        if (!ns.isHttpContext() || !ns.isEnabled() || !await guardSelectionRecovery(true)) return;

        const remoteStatus = await ns.getRemoteStatus();
        if (isTransactionStatus(remoteStatus)) { await transactionAction(remoteStatus); return; }
        if (!hasUsableRemoteStatus(remoteStatus) || !await guardSelectionRecovery()) return;
        state.lastRemoteCheckAt = Date.now();

        if (remoteStatus.signature) {
            const rejectedAt = state.lastRejectedRemoteAt || 0;
            const pulled = await pullRemoteState(true, remoteStatus.signature);
            if (!pulled && state.lastRejectedRemoteAt && state.lastRejectedRemoteAt !== rejectedAt) {
                const fallbackHash = await captureLocalHash();
                if (fallbackHash) await pushLocalState(true, fallbackHash);
            }
            return;
        }

        await pushLocalState(true);
    }

    Object.assign(ns, {
        isTransactionStatus,
        transactionAction, acceptTransaction,
        guardLegacyOperation, guardSelectionRecovery,
        pushLocalState,
        pullRemoteState,
        syncCycle,
        bootstrap
    });

    ns.engineSyncReady = true;
})();
