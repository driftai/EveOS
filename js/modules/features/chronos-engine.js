/**
 * NEURAL CORE :: CHRONOS ENGINE
 * Pulse Snapshots
 *
 * Auto-saves the library state to IndexedDB when available.
 * Legacy localStorage snapshots remain readable and are migrated forward.
 */

(function() {
    window.EveChronosEngine = window.EveChronosEngine || {};

    const SNAPSHOT_KEY_PREFIX = 'eveos_pulse_snapshot_';
    const SNAPSHOT_IDB_PREFIX = 'core_eveos_pulse_snapshot_';
    const MAX_SNAPSHOTS = 5;
    const SNAPSHOT_INTERVAL_MS = 60 * 60 * 1000; // 1 hour

    let snapshotQueued = false;
    let lastSnapshotTime = 0;
    let legacyMigrationPromise = null;
    let snapshotFallbackWarned = false;

    function isVerbose() {
        try {
            const qs = new URLSearchParams(window.location.search || '');
            if (qs.get('debugBackground') === '1') return true;
            return window.localStorage && window.localStorage.getItem('eve.debugBackground') === '1';
        } catch (e) {
            return false;
        }
    }

    function debugLog() {
        if (!isVerbose()) return;
        console.log.apply(console, arguments);
    }

    function snapshotIdbKey(timestamp) {
        return `${SNAPSHOT_IDB_PREFIX}${Number(timestamp || 0)}`;
    }

    function captureOwner() {
        const db = window.IDBStore, runtime = window.EveStorageRuntime;
        const capture = runtime?.captureOrdinaryWriteIntent;
        return { db, runtime, capture, intent: capture?.call(runtime, SNAPSHOT_IDB_PREFIX) };
    }

    function ownerCurrent(owner) {
        return !window.__eveCoreStartupHold && owner.db === window.IDBStore &&
            owner.runtime === window.EveStorageRuntime && (typeof owner.capture !== 'function' ||
                owner.runtime.isOrdinaryWriteIntentCurrent?.(owner.intent, SNAPSHOT_IDB_PREFIX) === true);
    }

    function saveSnapshot(owner, key, state) {
        if (!ownerCurrent(owner) || !owner.db?.setIf) return false;
        const wire = JSON.stringify(state);
        return owner.db.setIf(key, state, previous => ownerCurrent(owner) &&
            (previous === undefined || JSON.stringify(previous) === wire),
            { requireSelectionAdmission: typeof owner.db.inspectSelectionStartup === 'function' ||
                window.__eveCoreAdmissionObserved === true });
    }

    async function canUseIndexedDb() {
        if (window.EveCoreStorage && typeof window.EveCoreStorage.canUseIndexedDb === 'function') {
            return await window.EveCoreStorage.canUseIndexedDb();
        }
        if (!window.IDBStore || typeof window.IDBStore.init !== 'function') {
            return false;
        }
        try {
            await window.IDBStore.init();
            return true;
        } catch (error) {
            return false;
        }
    }

    function collectLegacySnapshotMetadata() {
        const keys = [];
        try {
            for (let i = 0; i < localStorage.length; i++) {
                const key = localStorage.key(i);
                if (!key || !key.startsWith(SNAPSHOT_KEY_PREFIX)) continue;
                keys.push({
                    key: key,
                    time: parseInt(key.replace(SNAPSHOT_KEY_PREFIX, ''), 10)
                });
            }
        } catch (error) {
            console.error('[Chronos] Error scanning legacy snapshots:', error);
        }
        return keys.sort((a, b) => b.time - a.time);
    }

    async function getIndexedDbSnapshotMetadata() {
        if (!window.IDBStore || typeof window.IDBStore.keys !== 'function') {
            return [];
        }
        const keys = await window.IDBStore.keys();
        return (Array.isArray(keys) ? keys : [])
            .map((key) => String(key || ''))
            .filter((key) => key.startsWith(SNAPSHOT_IDB_PREFIX))
            .map((key) => ({
                key,
                time: parseInt(key.replace(SNAPSHOT_IDB_PREFIX, ''), 10)
            }))
            .filter((entry) => Number.isFinite(entry.time))
            .sort((a, b) => b.time - a.time);
    }

    async function migrateLegacySnapshots(owner = captureOwner()) {
        if (legacyMigrationPromise) {
            return await legacyMigrationPromise;
        }

        legacyMigrationPromise = (async function () {
            if (!ownerCurrent(owner) || !await canUseIndexedDb() || !ownerCurrent(owner)) {
                return false;
            }

            const legacySnapshots = collectLegacySnapshotMetadata();
            if (!legacySnapshots.length) {
                return true;
            }

            let complete = true;
            for (const snapshot of legacySnapshots) {
                try {
                    const raw = localStorage.getItem(snapshot.key);
                    if (!raw) continue;
                    const parsed = JSON.parse(raw), key = snapshotIdbKey(snapshot.time);
                    const wire = JSON.stringify(parsed), {db,runtime} = owner;
                    if (await saveSnapshot(owner,key,parsed) !== true) {
                        complete = false;
                        continue;
                    }
                    const settled = await runtime?.withAcknowledgedLocalGuard?.(db, async () => {
                        if (!ownerCurrent(owner) || JSON.stringify(await db.get(key)) !== wire ||
                            !ownerCurrent(owner) || localStorage.getItem(snapshot.key) !== raw) return false;
                        localStorage.removeItem(snapshot.key);
                        return true;
                    });
                    if (settled !== true) complete = false;
                } catch (error) {
                    complete = false;
                    console.warn(`[Chronos] Failed to migrate legacy snapshot ${snapshot.key}:`, error);
                }
            }

            if (!complete) return false;
            await pruneSnapshots(owner);
            debugLog(`[Chronos] Migrated ${legacySnapshots.length} legacy snapshots to IndexedDB.`);
            return true;
        })().finally(() => {
            legacyMigrationPromise = null;
        });

        return await legacyMigrationPromise;
    }

    async function pruneSnapshots(owner) {
        if (!ownerCurrent(owner) || !await canUseIndexedDb() || !ownerCurrent(owner)) return false;
        try {
            const keys = await getIndexedDbSnapshotMetadata();
            let complete = true;
            for (let i = MAX_SNAPSHOTS; i < keys.length; i++) {
                if (!ownerCurrent(owner)) return false;
                if (localStorage.getItem(SNAPSHOT_KEY_PREFIX + keys[i].time) !== null) continue;
                if (await owner.db.remove(keys[i].key) !== true) {
                    complete = false;
                    continue;
                }
                debugLog(`[Chronos] Pruned IndexedDB snapshot: ${keys[i].key}`);
            }
            return complete;
        } catch (error) {
            console.error('[Chronos] Error pruning IndexedDB snapshots:', error);
            return false;
        }
    }

    async function captureSnapshot(owner = captureOwner()) {
        const timestamp = Date.now();
        const liveLinks = typeof window.getLiveLinks === 'function'
            ? window.getLiveLinks()
            : (window.links || []);
        const liveState = {
            timestamp: timestamp,
            links: liveLinks,
            config: window.config || {},
            eveState: window.eveState || {}
        };

        try {
            if (!ownerCurrent(owner)) return false;
            const state = JSON.parse(JSON.stringify(liveState));
            const migrated = await migrateLegacySnapshots(owner);

            if (!ownerCurrent(owner)) return false;
            if (!await canUseIndexedDb()) {
                if (!snapshotFallbackWarned) {
                    snapshotFallbackWarned = true;
                    console.warn('[Chronos] IndexedDB unavailable. Pulse snapshots are disabled to protect localStorage capacity.');
                }
                return false;
            }

            if (await saveSnapshot(owner,snapshotIdbKey(timestamp),state) !== true || !ownerCurrent(owner)) return false;
            if (migrated) await pruneSnapshots(owner);
            debugLog(`[Chronos] Pulse snapshot saved to IndexedDB: ${timestamp}`);
            return true;
        } catch (e) {
            console.warn('[Chronos] Failed to save pulse snapshot:', e);
            return false;
        } finally {
            snapshotQueued = false;
        }
    }

    function scheduleSnapshotCapture() {
        if (snapshotQueued) return;
        snapshotQueued = true;

        const owner = captureOwner();
        const run = () => { void captureSnapshot(owner); };
        if (typeof window.requestIdleCallback === 'function') {
            window.requestIdleCallback(run, { timeout: 5000 });
            return;
        }

        window.setTimeout(run, 250);
    }

    function scheduleSnapshotForMutation(event) {
        const detail = event && event.detail && typeof event.detail === 'object' ? event.detail : {};
        if (detail.dirty === false) return;
        const source = String(detail.source || '').trim();
        if (source === 'chronos-restore') return;

        const now = Date.now();
        if (now - lastSnapshotTime <= SNAPSHOT_INTERVAL_MS) return;
        lastSnapshotTime = now;
        scheduleSnapshotCapture();
    }

    async function getSnapshots() {
        await migrateLegacySnapshots();
        if (await canUseIndexedDb()) {
            const durable = await getIndexedDbSnapshotMetadata();
            const times = new Set(durable.map(entry => entry.time));
            const legacy = collectLegacySnapshotMetadata();
            const byTime = new Map(legacy.map(entry => [entry.time,entry.key]));
            for (const entry of durable) {
                if (byTime.has(entry.time)) entry.retainedLegacyKey = byTime.get(entry.time);
            }
            return durable.concat(legacy.filter(entry => !times.has(entry.time)))
                .sort((a, b) => b.time - a.time);
        }
        return collectLegacySnapshotMetadata();
    }

    async function restoreSnapshot(timestamp) {
        await migrateLegacySnapshots();

        let state = null;
        if (await canUseIndexedDb()) {
            try {
                state = await window.IDBStore.get(snapshotIdbKey(timestamp));
            } catch (error) {
                console.warn('[Chronos] Failed to load IndexedDB snapshot:', error);
            }
        }

        try {
            const raw = localStorage.getItem(SNAPSHOT_KEY_PREFIX + timestamp);
            if (raw) {
                const legacy = JSON.parse(raw);
                if (state && JSON.stringify(state) !== JSON.stringify(legacy)) {
                    window.showToast?.('Chronos kept two different recovery snapshots at this timestamp.', 'warning');
                    return false;
                }
                if (!state) state = legacy;
            }
        } catch (error) {
            console.warn('[Chronos] Failed to verify legacy snapshot:', error);
            return false;
        }

        if (!state) return false;

        try {
            if (state.config) window.config = state.config;
            if (state.eveState) window.eveState = state.eveState;
            if (state.links) {
                if (typeof window.setLiveLinks === 'function') window.setLiveLinks(state.links);
                else {
                    if (window.eveState) window.eveState.links = state.links;
                    window.links = state.links;
                    if (typeof links !== 'undefined') links = state.links;
                }
            }
            debugLog(`[Chronos] Pulse snapshot restored: ${timestamp}`);

            // Trigger full UI re-render
            if (typeof window.saveData === 'function') window.saveData({
                source: 'chronos-snapshot-restored',
                meta: { restoredSnapshot: true, timestamp: timestamp }
            });
            if (typeof window.saveConfig === 'function') window.saveConfig({
                source: 'chronos-snapshot-restored',
                meta: { restoredSnapshot: true, timestamp: timestamp }
            });
            if (typeof window.renderSidebar === 'function') window.renderSidebar();
            if (typeof window.renderDashboard === 'function') window.renderDashboard();
            if (typeof window.showToast === 'function') window.showToast('Chronos snapshot restored.', 'success');

            return true;
        } catch (e) {
            console.error('[Chronos] Error restoring snapshot:', e);
            return false;
        }
    }

    window.EveChronosEngine.captureSnapshot = () => captureSnapshot();
    window.EveChronosEngine.getSnapshots = getSnapshots;
    window.EveChronosEngine.restoreSnapshot = restoreSnapshot;

    window.addEventListener('eve:state-mutated', scheduleSnapshotForMutation);
})();
