// Reviewed Store application and durable owner verification share the private selection lease.
(function () {
    const ns = window.EveDataStore._modularSync;
    function create(sync, dependencies) {
        const { withSelectionResolution, reviewedSelectionLocal, selectionFail, selectionCapture,
            readSelectionAuthority, readJournal, selectionSame, classifySelection, samePending } = dependencies;
        // Explicit target application is a separate stage. Keep the old wire in
        // the pending journal even after equality: a later explicit reconciliation
        // must independently review local/remote state before archiving it.
        async function applyReviewedSelection(options = {}) {
            return withSelectionResolution(options, async () => {
                const state = sync.state, review = await reviewedSelectionLocal(options);
                if (!review) return selectionFail();
                const { record, observed, after, epoch } = review;
                if (window.EveAudioflixState) return selectionFail();
                const local = JSON.parse(after.json);
                state.transactionConflict = 'selection-application-pending';
                if (sync.transactionEquivalent(local, observed.state))
                    return { ok: true, applied: false, requiresReconciliation: true, id: record.id, generation: observed.token };
                // Never overwrite edits made after capturing the original source.
                if (!sync.transactionEquivalent(local, JSON.parse(record.wire)) || epoch !== state.localStateEpoch) return selectionFail();
                state.applyingRemoteState = true;
                try {
                    if (sync.getStore()?.applyReviewedState?.(observed.state) !== true) return selectionFail();
                    sync.invalidateLocalStateHash?.();
                    sync.refreshUiAfterRemoteApply();
                    const appliedEpoch = state.localStateEpoch, applied = await selectionCapture();
                    const fresh = await readSelectionAuthority(), final = await selectionCapture(), witness = await readJournal();
                    if (appliedEpoch !== state.localStateEpoch || !selectionSame(applied, final)
                        || classifySelection(record, fresh) !== 'target-reviewed' || fresh.token !== observed.token
                        || !sync.transactionEquivalent(JSON.parse(final.json), fresh.state)
                        || !witness.ok || !samePending(witness.pending, record)) return selectionFail();
                    return { ok: true, applied: true, requiresReconciliation: true, id: record.id, generation: fresh.token };
                } finally { state.applyingRemoteState = false; }
            });
        }
        async function persistReviewedSelectionOwners(options = {}) {
            return withSelectionResolution({...options,decision:'persist-legacy-reviewed-owners'}, async lease => {
                const state = sync.state, review = await reviewedSelectionLocal(options);
                if (!review) return selectionFail();
                const { record, observed, after } = review, storage = window.EveCoreStorage;
                if (window.EveAudioflixState || !sync.transactionEquivalent(JSON.parse(after.json), observed.state)
                    || typeof storage?.captureOwnerPersistence !== 'function'
                    || typeof storage?.flushReviewedLegacyOwners !== 'function') return selectionFail();
                state.transactionConflict = 'selection-owner-persistence-pending';
                const expected = storage.captureOwnerPersistence();
                if (!expected) return selectionFail();
                const acknowledged = await storage.flushReviewedLegacyOwners(expected,record,lease,
                    () => window.EveCoreStorage === storage && sync.state === state && state.localStateEpoch === review.epoch);
                if (acknowledged?.ok !== true || acknowledged.keysVerified !== 7 || acknowledged.passes !== 2) return selectionFail();
                // Owner save events may advance the local epoch. Reacquire the
                // complete target and journal witness rather than accepting the old one.
                const fresh = await reviewedSelectionLocal(options);
                if (!fresh || !samePending(fresh.record, record) || !selectionSame(after, fresh.after)
                    || fresh.observed.token !== observed.token
                    || !sync.transactionEquivalent(JSON.parse(fresh.after.json), fresh.observed.state)) return selectionFail();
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
        return Object.freeze({ applyReviewedSelection, persistReviewedSelectionOwners });
    }

    ns.createReviewedSelectionOwnerActions = create;
})();
