// --- Modular State Sync Shared ---
window.EveDataStore = window.EveDataStore || {};

(function () {
    const ns = window.EveDataStore._modularSync = window.EveDataStore._modularSync || {};
    if (ns.sharedReady) return;

    const constants = ns.constants = Object.assign({
        DEFAULT_INTERVAL_MS: 5000,
        MIN_INTERVAL_MS: 2000,
        MAX_INTERVAL_MS: 60000,
        MUTATION_DEBOUNCE_MS: 650,
        IDLE_REMOTE_CHECK_INTERVAL_MS: 120000,
        CONFLICT_REMOTE_WINS: 'remote_wins',
        CONFLICT_LOCAL_WINS: 'local_wins'
    }, ns.constants || {});

    const state = ns.state = Object.assign({
        initialized: false,
        syncTimer: null,
        mutationTimer: null,
        remoteSignature: '',
        lastUploadedHash: '',
        lastSyncedLocalHash: '',
        lastRemoteCheckAt: 0,
        lastRejectedRemoteAt: 0,
        rejectedRemoteReason: '',
        rejectedRemoteSignature: '',
        applyingRemoteState: false,
        syncInFlight: false,
        syncQueued: false,
        // Local-state hash memo. Bumping localStateEpoch (on mutation / remote
        // apply) invalidates the cached hash so idle 5s sync ticks don't
        // re-capture+stringify+hash the entire datapack when nothing changed.
        localStateEpoch: 0,
        hashCacheEpoch: -1,
        hashCacheValue: '',
        hashCacheAt: 0,
        // Immutable detached payload memo paired to the exact semantic hash.
        // Never cache the live state object: nested aliases can mutate silently.
        payloadCacheEpoch: -1,
        payloadCacheHash: '',
        payloadCacheJson: '',
        payloadCacheAt: 0
    }, ns.state || {});

    const HASH_CACHE_TTL_MS = 60000;
    const captureCache = window.EveModularCaptureCache.create({
        getStore,
        now: () => Date.now(),
        ttlMs: HASH_CACHE_TTL_MS,
        captureStructure: audioflix => window.EveAudioflixStateRecovery?.captureStructure?.(audioflix) || null,
        hashPartsAsync: parts => {
            if (typeof window.EveModularCaptureWorker?.hashParts === 'function') {
                return window.EveModularCaptureWorker.hashParts(parts);
            }
            return Promise.resolve(window.EveModularCaptureCodec.hashParts(parts));
        }
    });
    // A lease is private to the context API instance, not the public busy flag.
    // This is coordination among trusted owners, not a same-origin security boundary.
    function createReviewedSelectionLease(fail) {
        let active = null;
        const current = (ticket, id, generation, reserve = false) => !!active && active.ticket === ticket
            && ticket.id === id && ticket.generation === generation && (!reserve || ticket.reserve)
            && ns.state === active.state && active.state.transactionBusy === true && window.navigator?.locks === active.locks;
        async function run(options, action) {
            const state = ns.state, locks = window.navigator?.locks;
            if (state.transactionBusy || typeof locks?.request !== 'function') return fail();
            const ticket = options ? Object.freeze({ id: options.id, generation: options.generation, decision: options.decision, reserve: options.decision === 'reserve-native-transition' || options.decision === 'stage-native-core', stage: options.decision === 'stage-native-core', recoveryDigest: options.recoveryDigest }) : null;
            state.transactionBusy = true;
            try {
                return await locks.request('eve.modular.selection-resolution.v1', { mode: 'exclusive', ifAvailable: true }, async lock => {
                    const held = () => !!lock && ns.state === state && state.transactionBusy === true && window.navigator?.locks === locks;
                    if (!ticket || !held()) return held() ? await action(held) : fail();
                    active = { ticket, state, locks };
                    try { return await action(ticket); } finally { active = null; }
                });
            } catch { return fail(); } finally { state.transactionBusy = false; }
        }
        return Object.freeze({ current, run, beforeJournal: action => run(null, action) });
    }

    function getStore() {
        return window.EveDataStore?.Store || null;
    }

    function getConfig() {
        if (window.eveState?.config) return window.eveState.config;
        if (typeof config !== 'undefined') return config;
        return {};
    }

    function isHttpContext() {
        return /^https?:$/i.test(window.location.protocol || '');
    }

    function isEnabled() {
        const cfg = getConfig();
        return cfg.modularStateSyncEnabled !== false;
    }

    function getConflictStrategy() {
        const strategy = String(getConfig().modularStateConflictStrategy || constants.CONFLICT_REMOTE_WINS).trim().toLowerCase();
        return strategy === constants.CONFLICT_LOCAL_WINS
            ? constants.CONFLICT_LOCAL_WINS
            : constants.CONFLICT_REMOTE_WINS;
    }

    function ensureConfigDefaults() {
        const cfg = getConfig();
        if (typeof cfg.modularStateSyncEnabled !== 'boolean') cfg.modularStateSyncEnabled = true;
        if (!Number.isFinite(Number(cfg.modularStateSyncIntervalMs))) cfg.modularStateSyncIntervalMs = constants.DEFAULT_INTERVAL_MS;
        if (![constants.CONFLICT_REMOTE_WINS, constants.CONFLICT_LOCAL_WINS].includes(String(cfg.modularStateConflictStrategy || ''))) {
            cfg.modularStateConflictStrategy = constants.CONFLICT_REMOTE_WINS;
        }
        if (typeof cfg.modularStateRootPath !== 'string') cfg.modularStateRootPath = '';
        if (typeof cfg.modularLayerPath !== 'string') cfg.modularLayerPath = '';
        if (typeof cfg.modularLayerScope !== 'string') cfg.modularLayerScope = 'store';
    }

    function getIntervalMs() {
        const raw = Number(getConfig().modularStateSyncIntervalMs || constants.DEFAULT_INTERVAL_MS);
        if (!Number.isFinite(raw)) return constants.DEFAULT_INTERVAL_MS;
        return Math.max(constants.MIN_INTERVAL_MS, Math.min(constants.MAX_INTERVAL_MS, raw));
    }

    function hashString(input) {
        const str = String(input || '');
        let hash = 5381;
        for (let index = 0; index < str.length; index += 1) {
            hash = ((hash << 5) + hash) ^ str.charCodeAt(index);
        }
        return (hash >>> 0).toString(16);
    }

    function normalizeStateForHash(sourceState) {
        // Retained for API compatibility; hashState no longer clones via this.
        if (!sourceState || typeof sourceState !== 'object') return {};
        return sourceState;
    }

    function hashState(sourceState) {
        return window.EveModularCaptureCodec.hashState(sourceState);
    }

    // Transaction-v3 persists the owned sections, not a derived recovery view.
    // Validate the exact derivative before removing it; never drop unknown fields.
    function transactionParts(json) {
        const parts = window.EveModularCaptureCodec.splitObject(json);
        if (!parts.has('audioflixStructure')) return { parts, omitted: false };
        const audio = JSON.parse(parts.get('audioflix'));
        let expected = audio ? window.EveAudioflixStateRecovery?.captureStructure?.(audio) || null : null;
        const received = JSON.parse(parts.get('audioflixStructure'));
        // Only the recovery view's own creation timestamp is observational.
        // Validate it separately; nested timestamps and all topology must match.
        if (expected && Object.hasOwn(expected, 'savedAt')) {
            if (!received || !Number.isSafeInteger(received.savedAt) || received.savedAt < 0
                || !Number.isSafeInteger(expected.savedAt) || expected.savedAt < 0) throw new Error('Unverified AudioFlix recovery structure');
            expected = { ...expected, savedAt: received.savedAt };
        }
        if (JSON.stringify(received) !== JSON.stringify(expected)) throw new Error('Unverified AudioFlix recovery structure');
        parts.delete('audioflixStructure');
        return { parts, omitted: true };
    }

    function assembleTransactionParts(parts) {
        return '{' + Array.from(parts, ([key, raw]) => JSON.stringify(key) + ':' + raw).join(',') + '}';
    }

    function transactionWireJson(json) {
        const { parts, omitted } = transactionParts(json);
        return omitted ? assembleTransactionParts(parts) : json;
    }

    function transactionPayload(snapshot) {
        if (!snapshot?.json) return null;
        const { parts, omitted } = transactionParts(snapshot.json);
        if (!omitted) return snapshot;
        return { ...snapshot, json: assembleTransactionParts(parts), hash: window.EveModularCaptureCodec.hashParts(parts) };
    }

    // Compare owned content after Store apply, not order-sensitive cache hashes.
    // Only the two documented generated metadata envelopes may differ.
    function transactionEquivalent(left, right) {
        function equal(a, b) {
            const stack = [[a, b]];
            while (stack.length) {
                const [x, y] = stack.pop();
                if (x === y) continue;
                if (!x || !y || typeof x !== 'object' || typeof y !== 'object'
                    || Array.isArray(x) !== Array.isArray(y)) return false;
                const keys = Object.keys(x);
                if (keys.length !== Object.keys(y).length) return false;
                for (const k of keys) {
                    if (!Object.hasOwn(y, k)) return false;
                    stack.push([x[k], y[k]]);
                }
            }
            return true;
        }
        function envelope(m) {
            if (!m || m.version !== 1 || typeof m.date !== 'string' || !Number.isFinite(Date.parse(m.date))) return false;
            const browser = m.generator === 'EveOS Unified Backup' && Object.keys(m).length === 3;
            const server = m.generator === 'EveOS Modular State Loader' && m.source === 'modular-state' && Object.keys(m).length === 4;
            return browser || server;
        }
        if (equal(left, right)) return true;
        if (!envelope(left?.metadata) || !envelope(right?.metadata)) return false;
        const { metadata: lm, ...l } = left, { metadata: rm, ...r } = right;
        return equal(l, r);
    }

    function clearLocalPayloadCache() {
        state.payloadCacheEpoch = -1;
        state.payloadCacheHash = '';
        state.payloadCacheJson = '';
        state.payloadCacheAt = 0;
    }

    function invalidateLocalStateHash(detail) {
        state.localStateEpoch = (Number(state.localStateEpoch) || 0) + 1;
        captureCache.invalidate(detail);
        clearLocalPayloadCache();
    }

    function shouldRunIdleRemoteCheck() {
        if (!state.lastRemoteCheckAt) return true;
        return (Date.now() - state.lastRemoteCheckAt) >= constants.IDLE_REMOTE_CHECK_INTERVAL_MS;
    }

    function publishCapture(captured) {
        if (!captured?.json || !captured.hash) return null;
        const { json, hash, capturedAt } = captured;
        const epoch = state.localStateEpoch;
        state.payloadCacheEpoch = epoch;
        state.payloadCacheHash = hash;
        state.payloadCacheJson = json;
        state.payloadCacheAt = capturedAt;
        state.hashCacheEpoch = epoch;
        state.hashCacheValue = hash;
        state.hashCacheAt = capturedAt;
        return Object.freeze({ json, hash, epoch, capturedAt });
    }

    function captureStatePayload(options = {}) {
        try {
            // The section cache owns the unchanged 60s full-audit deadline. An
            // incremental epoch must never extend it via the public memo below.
            return publishCapture(captureCache.capture(options));
        } catch {
            return null;
        }
    }

    async function captureStatePayloadAsync(options = {}) {
        try {
            return publishCapture(await captureCache.captureAsync(options));
        } catch {
            return null;
        }
    }

    function captureStateHash() {
        // Hash and outgoing JSON always come from the same detached receipt.
        return captureStatePayload()?.hash || '';
    }

    async function captureStateHashAsync() {
        return (await captureStatePayloadAsync())?.hash || '';
    }

    function refreshUiAfterRemoteApply() {
        try {
            if (typeof renderSidebar === 'function') renderSidebar();
            if (typeof renderDashboard === 'function') renderDashboard();
            if (typeof updateSuggestions === 'function') updateSuggestions();
        } catch (error) {
            console.warn('[ModularStateSync] UI refresh failed after remote apply:', error);
        }
    }

    async function requestJson(path, options = {}) {
        const response = await fetch(path, {
            headers: { 'Content-Type': 'application/json' },
            cache: 'no-store',
            ...options
        });
        const payload = await response.json().catch(() => ({}));
        return { ok: response.ok, status: response.status, payload };
    }

    async function getRemoteStatus() {
        const { ok, payload } = await requestJson('/api/eve-state/modular/status');
        if (!ok || !payload?.ok) return null;
        return payload;
    }

    async function getOperationProgress() {
        const { ok, payload } = await requestJson('/api/eve-state/modular/progress');
        if (!ok || !payload?.ok) return null;
        return payload.progress || null;
    }

    function formatOperationProgress(progress) {
        const item = progress && typeof progress === 'object' ? progress : {};
        const unitsCompleted = Number(item.unitsCompleted || 0);
        const unitsTotal = Number(item.unitsTotal || 0);
        const percent = unitsTotal > 0
            ? Math.max(0, Math.min(100, Math.round((unitsCompleted / unitsTotal) * 100)))
            : 0;
        const action = String(item.kind || '').trim().toLowerCase() === 'backup' ? 'Backup' : 'Save';
        const phase = String(item.phase || 'working').trim() || 'working';
        const message = String(item.message || `${action} in progress`).trim() || `${action} in progress`;
        const currentItem = String(item.currentItem || '').trim();

        return {
            statusText: currentItem ? `${message} -> ${currentItem}` : message,
            searchStatusText: `${action} ${phase}${item.active ? '...' : ''}`,
            progressText: `${unitsCompleted} / ${unitsTotal || 0} (${percent}%)`,
            itemsText: `Tabs ${Number(item.tabsCompleted || 0)}/${Number(item.tabsTotal || 0)} · Cards ${Number(item.cardsCompleted || 0)}/${Number(item.cardsTotal || 0)} · Bookmarks ${Number(item.bookmarksCompleted || 0)}/${Number(item.bookmarksTotal || 0)}`,
            monitorLabels: {
                status: 'Phase',
                progress: 'Progress',
                results: 'Items'
            }
        };
    }

    async function withOperationMonitor(operation, options = {}) {
        if (typeof operation !== 'function') return null;

        const pollIntervalMs = Math.max(150, Number(options.pollIntervalMs) || 250);
        const startKind = String(options.kind || '').trim().toLowerCase();
        const startVerb = startKind === 'backup' ? 'Backup' : 'Save';
        const startMessage = String(options.startMessage || `${startVerb} in progress`).trim() || `${startVerb} in progress`;
        let intervalId = null;
        let completed = false;
        let failedMessage = '';

        const renderProgress = (progress) => {
            if (!window.LoadingIndicator) return;
            const formatted = formatOperationProgress({
                kind: startKind,
                active: true,
                phase: 'preparing',
                message: startMessage,
                ...(progress || {})
            });
            window.LoadingIndicator.updateEnhanced(true, formatted.searchStatusText, {
                statusText: formatted.statusText,
                searchStatusText: formatted.searchStatusText,
                wikisSearchedDisplay: formatted.progressText,
                resultsFoundDisplay: formatted.itemsText,
                monitorLabels: formatted.monitorLabels,
                statusPhase: 'process'
            });
        };

        const pollOnce = async () => {
            const progress = await getOperationProgress().catch(() => null);
            if (progress?.active) renderProgress(progress);
        };

        renderProgress({ kind: startKind, active: true, phase: 'preparing', message: startMessage });
        intervalId = window.setInterval(() => {
            if (completed) return;
            void pollOnce();
        }, pollIntervalMs);

        try {
            await pollOnce();
            const result = await operation();
            await pollOnce();
            if (result && result.ok === false && result.error) {
                failedMessage = String(result.error);
                if (window.LoadingIndicator) {
                    window.LoadingIndicator.showErrorInMonitor(failedMessage);
                }
            }
            return result;
        } catch (error) {
            failedMessage = String(error?.message || `${startVerb} failed`);
            if (window.LoadingIndicator) {
                window.LoadingIndicator.showErrorInMonitor(failedMessage);
            }
            throw error;
        } finally {
            completed = true;
            if (intervalId) {
                window.clearInterval(intervalId);
            }
            if (!failedMessage && window.LoadingIndicator) {
                window.LoadingIndicator.updateEnhanced(false, 'Idle');
            }
        }
    }

    function isLocalDirty(currentHash = '') {
        if (!currentHash) return false;
        const baseline = state.lastUploadedHash || state.lastSyncedLocalHash;
        if (!baseline) return false;
        return currentHash !== baseline;
    }

    Object.assign(ns, {
        constants,
        state,
        getStore,
        createReviewedSelectionLease,
        getConfig,
        isHttpContext,
        isEnabled,
        getConflictStrategy,
        ensureConfigDefaults,
        getIntervalMs,
        hashString,
        normalizeStateForHash,
        hashState,
        transactionWireJson, transactionPayload, transactionEquivalent,
        clearLocalPayloadCache,
        invalidateLocalStateHash,
        shouldRunIdleRemoteCheck,
        captureStatePayload,
        captureStatePayloadAsync,
        captureStateHash,
        captureStateHashAsync,
        offerConfigSnapshot: (signature, delta) => captureCache.offerConfigSnapshot(signature, delta),
        captureCacheStats: () => captureCache.stats(),
        captureWorkerStats: () => window.EveModularCaptureWorker?.stats?.() || null,
        refreshUiAfterRemoteApply,
        requestJson,
        getRemoteStatus,
        getOperationProgress,
        withOperationMonitor,
        isLocalDirty
    });

    ns.sharedReady = true;
})();
