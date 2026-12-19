// Large, independently recoverable AudioFlix metadata. Legacy localStorage copies stay intact.
(function () {
    'use strict';
    if (window.EveAudioflixRecoveryMirror) return;
    const caches = new Map(), flights = new Map(), writes = new Map();
    let writeEpoch = 0;
    const keyFor = key => `audioflix-recovery-v1:${key}`;
    const structureKey = key => `${keyFor(key)}:structure`;
    const revision = state => Math.max(0, Number(state?.durabilityRevision) || 0);
    const updated = state => Math.max(0, Number(state?.durabilityUpdatedAt) || 0);
    const valid = value => value && typeof value === 'object' && !Array.isArray(value);
    const failure = (kind, reason) => ({ written: false, kind, reason });
    const yieldTask = () => window.EveCooperativeWork?.yieldTask?.() || Promise.resolve();
    const clock = () => window.performance?.now?.() ?? Date.now();
    const current = options => !window.__eveCoreStartupHold && (typeof options.isCurrent !== 'function' || options.isCurrent());
    const peek = key => caches.get(key) || null;
    const needs = (key, state) => (state?.music?.length || 0) > 2000 || !!peek(key)?.present;

    async function decode(envelope) {
        if (envelope === undefined || envelope === null) return null;
        if (envelope.format !== 1 || typeof envelope.body?.text !== 'function') throw new Error('Unreadable recovery envelope');
        const state = JSON.parse(await envelope.body.text());
        if (!valid(state) || revision(state) !== envelope.revision) throw new Error('Invalid recovery generation');
        return state;
    }

    async function load(key) {
        if (caches.has(key)) return caches.get(key);
        if (flights.has(key)) return flights.get(key);
        const work = (async () => {
            const store = window.IDBStore;
            if (!store?.get || !store?.setIf) return { state: null, structure: null, damaged: false, unavailable: true };
            try {
                await store.init();
                const [full, journal] = await Promise.all([store.get(keyFor(key)), store.get(structureKey(key))]);
                if (store.isAvailable?.() === false) throw new Error('IndexedDB recovery read failed');
                let state = null, structure = null, damaged = false;
                try { state = await decode(full); } catch { damaged = true; }
                try { structure = await decode(journal); } catch { damaged = true; }
                const value = { state, structure, damaged, present: full != null || journal != null,
                    fullPresent: full !== undefined };
                caches.set(key, value);
                return value;
            } catch (error) {
                return { state: null, structure: null, damaged: false, unavailable: true, reason: String(error?.message || error) };
            }
        })();
        flights.set(key, work);
        try { return await work; } finally { flights.delete(key); }
    }

    // Item-sized serialization yields between bounded records, never a structured clone of
    // the entire live library. The owner must fence every awaited boundary before committing.
    async function ownedJson(state, options) {
        const fields = [], owned = Object.create(null);
        let mark = clock();
        for (const key of Object.keys(state)) {
            const value = state[key];
            let json;
            if (Array.isArray(value)) {
                const rows = [], items = [];
                for (const item of value) {
                    const row = JSON.stringify(item) ?? 'null';
                    rows.push(row);
                    items.push(JSON.parse(row));
                    if (clock() - mark >= 8) {
                        await yieldTask();
                        if (!current(options)) throw new Error('Recovery capture superseded');
                        mark = clock();
                    }
                }
                json = `[${rows.join(',')}]`;
                owned[key] = items;
            } else {
                json = JSON.stringify(value);
                if (json !== undefined) owned[key] = JSON.parse(json);
            }
            if (json !== undefined) fields.push(`${JSON.stringify(key)}:${json}`);
            if (!current(options)) throw new Error('Recovery capture superseded');
        }
        const json = `{${fields.join(',')}}`;
        const body = window.EveCooperativeWork?.jsonBody
            ? await window.EveCooperativeWork.jsonBody(json) : new Blob([json], { type: 'application/json' });
        if (!current(options)) throw new Error('Recovery capture superseded');
        return { json, body, value: owned };
    }

    function accepts(previous, envelope, options) {
        if (!previous) return true;
        if (previous.format !== 1) return options.allowDestructive === true;
        // Even authoritative replacement must not defeat a newer cross-tab revision.
        if (previous.revision > envelope.revision) return false;
        if (previous.revision === envelope.revision && previous.updated > envelope.updated) return false;
        if (options.allowEmpty !== true && previous.count > 0 && envelope.count === 0) return false;
        if (options.allowDestructive !== true && previous.revision === envelope.revision && previous.count > envelope.count) return false;
        return true;
    }

    async function performWrite(key, state, options) {
        if (!current(options)) return failure('superseded', 'Recovery authority changed');
        const store = window.IDBStore, guard = window.EveAudioflixStateRecovery;
        if (!store?.setIf || !guard) return failure('storage', 'IndexedDB recovery backend unavailable');
        const old = await load(key);
        if (!current(options)) return failure('superseded', 'Recovery generation changed');
        if (old.unavailable) return failure('storage', old.reason || 'IndexedDB recovery unavailable');
        if (old.damaged && options.allowDestructive !== true) return failure('guard', 'Unreadable recovery data preserved; explicit repair is required');
        const rejected = guard.validateWrite(state, { state: old.state || {}, damaged: old.damaged }, options);
        if (rejected) return rejected;
        const legacy = guard.read(key, { quarantineDamaged: false });
        const legacyRejected = guard.validateWrite(state, legacy, options);
        if (legacyRejected) return legacyRejected;
        try {
            const captured = await ownedJson(state, options);
            const structure = guard.captureStructure(captured.value);
            const journal = await ownedJson(structure, options);
            const envelope = body => ({ format: 1, revision: revision(state), updated: updated(state),
                count: guard.countEntries(state), body });
            const full = envelope(captured.body), structural = envelope(journal.body);
            const nativeAdmission = typeof store.inspectSelectionStartup === 'function';
            const admissionObserved = window.__eveCoreAdmissionObserved === true;
            // A first authoritative write has no prior full mirror to archive.
            // Use an atomic insertion so a racing first writer cannot be lost.
            const backup = options.allowDestructive !== true ? {} : old.fullPresent
                ? { backupKey:`${keyFor(key)}:previous` } : { insertOnly:true };
            let savedStructure = false;
            if (nativeAdmission || admissionObserved || options.allowDestructive === true) {
                // One transaction checks both generations and the selection journal;
                // neither recovery copy can commit without the other.
                const saved = await store.setIf(keyFor(key), full,
                    previous => current(options) && accepts(previous, full, options), {
                        companion: { key: structureKey(key), value: structural,
                            accept: previous => current(options) && accepts(previous, structural, options) },
                        ...backup,
                        requireSelectionAdmission: nativeAdmission || admissionObserved
                    });
                const admitted = async () => {
                    if (nativeAdmission) {
                        const result = await store.inspectSelectionStartup();
                        const missingFence = result?.reason === 'journal-absent'
                            && localStorage.getItem('eve.modular.transaction.v3-seen') === '1';
                        return result?.ok === true && !missingFence;
                    }
                    return !admissionObserved || (typeof window.EveCoreStartupAdmission === 'function'
                        && await window.EveCoreStartupAdmission());
                };
                if (!saved || !current(options) || !await admitted() || store !== window.IDBStore || !current(options)) {
                    caches.delete(key);
                    return failure(current(options) ? 'guard' : 'superseded',
                        saved ? 'Recovery pair acknowledgment held' : 'Recovery pair transaction declined');
                }
                savedStructure = true;
            } else {
            savedStructure = await store.setIf(structureKey(key), structural,
                previous => current(options) && accepts(previous, structural, options),
                { requireSelectionAdmission: window.__eveCoreAdmissionObserved === true });
            if (!savedStructure || !current(options)) {
                caches.delete(key);
                return failure(current(options) ? 'guard' : 'superseded', 'Structural recovery write was not acknowledged');
            }
            let accepted = true;
            const saved = await store.setIf(keyFor(key), full,
                previous => { accepted = current(options) && accepts(previous, full, options); return accepted; },
                { requireSelectionAdmission: window.__eveCoreAdmissionObserved === true });
            if (!saved || !current(options)) {
                caches.delete(key);
                return failure(!current(options) ? 'superseded' : accepted ? 'storage' : 'guard',
                    'Full recovery write was not acknowledged for the current generation');
            }
            }
            // Owned decoded values, never the mutable state supplied by the caller.
            caches.set(key, { state: captured.value, structure: savedStructure ? journal.value : old.structure,
                damaged: false, present: true, fullPresent: true });
            return { written: true, kind: 'indexeddb', reason: '', structureWritten: savedStructure };
        } catch (error) {
            caches.delete(key);
            return failure(current(options) ? 'storage' : 'superseded', String(error?.message || error));
        }
    }

    function captureWriteAuthority(key) {
        const runtime = window.EveStorageRuntime, store = window.IDBStore, ownerKey = keyFor(key);
        const capture = runtime?.captureOrdinaryWriteIntent;
        const intent = typeof capture === 'function' ? capture.call(runtime, ownerKey) : undefined;
        return () => runtime === window.EveStorageRuntime && store === window.IDBStore &&
            (intent === undefined ? typeof capture !== 'function'
                : runtime.isOrdinaryWriteIntentCurrent?.(intent, ownerKey) === true);
    }

    function write(key, state, options = {}) {
        if (window.__eveCoreStartupHold) return Promise.resolve(failure('guard', 'Recovery held'));
        const authority = captureWriteAuthority(key), ownerCurrent = options.isCurrent;
        // Public callers without an owner fence detach before the first await.
        const input = typeof ownerCurrent === 'function' ? state : JSON.parse(JSON.stringify(state));
        return enqueueWrite(key, input, { ...options,
            isCurrent: () => authority() && (typeof ownerCurrent !== 'function' || ownerCurrent()) });
    }

    function enqueueWrite(key, input, options) {
        if (!current(options)) return Promise.resolve(failure('superseded', 'Recovery authority changed'));
        writeEpoch += 1;
        const previous = writes.get(key) || Promise.resolve();
        const next = previous.catch(() => {}).then(() => performWrite(key, input, options));
        writes.set(key, next);
        const cleanup = () => { if (writes.get(key) === next) writes.delete(key); };
        void next.then(cleanup, cleanup);
        return next;
    }

    // Raw, cache-independent witness. This verifies IndexedDB copies only; it
    // does not authorize settlement or attest legacy localStorage recovery.
    async function verifyIndexedPersistence(key, expected) {
        const held = () => ({ ok: false, indexedOnly: true });
        const store = window.IDBStore, guard = window.EveAudioflixStateRecovery;
        if (!valid(expected) || !store?.get || !store?.isAvailable || !guard?.captureStructure || writes.has(key)) return held();
        const epoch = writeEpoch;
        const canonical = value => JSON.stringify(value, (_, v) => valid(v)
            ? Object.fromEntries(Object.keys(v).sort().map(k => [k, v[k]])) : v);
        const unchanged = () => epoch === writeEpoch && !writes.has(key) && store.isAvailable() === true;
        try {
            const sealed = JSON.parse(JSON.stringify(expected));
            const topology = guard.captureStructure(sealed);
            delete topology.savedAt;
            let previous;
            for (let pass = 0; pass < 2; pass++) {
                const pair = await Promise.all([store.get(keyFor(key)), store.get(structureKey(key))]);
                if (!unchanged() || pair.some(v => !v || v.format !== 1 || v.revision !== revision(sealed)
                    || v.updated !== updated(sealed) || v.count !== guard.countEntries(sealed))) return held();
                const [full, structure] = await Promise.all(pair.map(decode));
                if (!full || !structure || !Number.isFinite(structure.savedAt)) return held();
                const { savedAt, ...owned } = structure;
                if (canonical(full) !== canonical(sealed) || canonical(owned) !== canonical(topology)) return held();
                const raw = await Promise.all(pair.map(v => v.body.text()));
                if (!unchanged() || (previous && JSON.stringify(raw) !== JSON.stringify(previous))) return held();
                previous = raw;
            }
            return unchanged() ? { ok: true, indexedOnly: true, keysVerified: 2, passes: 2 } : held();
        } catch { return held(); }
    }

    // Legacy writes use the existing packed structural schema. Do not call the
    // recovery readers here: they can quarantine damaged bytes or choose a
    // cached IndexedDB topology instead of the localStorage bytes being tested.
    function verifyLegacyPersistence(key, expected) {
        const held = () => ({ ok: false, legacyOnly: true });
        const guard = window.EveAudioflixStateRecovery;
        if (!valid(expected) || !guard?.captureStructure || typeof guard.STRUCTURE_SUFFIX !== 'string'
            || writes.has(key)) return held();
        const canonical = value => JSON.stringify(value, (_, v) => valid(v)
            ? Object.fromEntries(Object.keys(v).sort().map(k => [k, v[k]])) : v);
        const read = () => [localStorage.getItem(key), localStorage.getItem(key + guard.STRUCTURE_SUFFIX)];
        try {
            const sealed = JSON.parse(JSON.stringify(expected)), first = read();
            if (first.some(raw => typeof raw !== 'string' || !raw)) return held();
            const full = JSON.parse(first[0]), packed = JSON.parse(first[1]);
            const topology = guard.captureStructure(sealed);
            if (!valid(full) || !valid(packed) || packed.packedMusicRefs !== 1
                || !Number.isFinite(packed.savedAt) || !Array.isArray(topology.musicRefs)) return held();
            const projected = JSON.parse(guard.encodeLegacyStructure(topology));
            delete projected.savedAt;
            const { savedAt, ...owned } = packed;
            if (canonical(full) !== canonical(sealed) || canonical(owned) !== canonical(projected)
                || JSON.stringify(first) !== JSON.stringify(read()) || writes.has(key)) return held();
            return { ok: true, legacyOnly: true, keysVerified: 2, passes: 2 };
        } catch { return held(); }
    }

    // Both recovery paths can participate in startup. A positive result from
    // one path never authorizes recovery settlement when the other disagrees.
    async function verifyCombinedPersistence(key, expected) {
        const held = () => ({ ok: false, combinedOnly: true });
        const guard = window.EveAudioflixStateRecovery;
        if (!valid(expected) || typeof guard?.STRUCTURE_SUFFIX !== 'string' || writes.has(key)) return held();
        const epoch = writeEpoch;
        const rawLegacy = () => JSON.stringify([localStorage.getItem(key), localStorage.getItem(key + guard.STRUCTURE_SUFFIX)]);
        const current = () => epoch === writeEpoch && !writes.has(key);
        try {
            const sealed = JSON.parse(JSON.stringify(expected)), before = rawLegacy();
            if (!verifyLegacyPersistence(key, sealed).ok) return held();
            if (!(await verifyIndexedPersistence(key, sealed)).ok || !current() || rawLegacy() !== before) return held();
            if (!verifyLegacyPersistence(key, sealed).ok || !current()) return held();
            if (!(await verifyIndexedPersistence(key, sealed)).ok || !current() || rawLegacy() !== before) return held();
            return verifyLegacyPersistence(key, sealed).ok && current()
                ? { ok: true, combinedOnly: true, keysVerified: 4, settlementAuthorized: false } : held();
        } catch { return held(); }
    }

    // Explicit admission for a coherent legacy-only source. Not a replacement path.
    // The caller must bind the current owner and reviewed authority; never overwrite either key.
    async function seedLegacyIfAbsent(key, expected, options = {}) {
        const held = reason => ({ ok: false, reason, settlementAuthorized: false });
        const store = window.IDBStore, guard = window.EveAudioflixStateRecovery;
        const journal = window.EveAudioflixHotkeyJournal;
        if (key !== 'eveAudioflixFallbackState' || !valid(expected) || !store?.insertPairIfAbsent
            || !store?.isAvailable || !guard?.captureStructure || !journal?.captureDestinationWitness
            || typeof options.isCurrent !== 'function' || typeof options.blockerKey !== 'string'
            || !options.blockerKey || writes.has(key)) return held('admission unavailable');
        try {
            const state = JSON.parse(JSON.stringify(expected)), epoch = ++writeEpoch;
            const hot = journal.captureDestinationWitness(state.portHotkeys);
            const raw = () => JSON.stringify([localStorage.getItem(key), localStorage.getItem(key + guard.STRUCTURE_SUFFIX)]);
            const before = raw();
            const current = () => !window.__eveCoreStartupHold && epoch === writeEpoch && !writes.has(key) && store === window.IDBStore
                && guard === window.EveAudioflixStateRecovery && journal === window.EveAudioflixHotkeyJournal
                && store.isAvailable() === true && options.isCurrent() === true && raw() === before
                && hot !== null && journal.captureDestinationWitness(state.portHotkeys) === hot;
            if (!current() || !verifyLegacyPersistence(key, state).ok) return held('legacy source not verified');
            const full = await ownedJson(state, { isCurrent: current });
            const structure = await ownedJson(guard.captureStructure(full.value), { isCurrent: current });
            // Deliberately conservative candidate bound; oversized libraries stay held, not truncated.
            if (full.body.size + structure.body.size > 8 * 1024 * 1024) return held('admission byte budget exceeded');
            const envelope = body => ({ format: 1, revision: revision(state), updated: updated(state), count: guard.countEntries(state), body });
            if (!current() || !await store.insertPairIfAbsent({ key: keyFor(key), value: envelope(full.body) },
                { key: structureKey(key), value: envelope(structure.body) }, current, [options.blockerKey])) return held('absent pair not committed');
            caches.delete(key);
            if (!current() || !(await verifyCombinedPersistence(key, state)).ok || !current()) return held('pair committed; verification held');
            return { ok: true, keysVerified: 5, seeded: true, settlementAuthorized: false };
        } catch (error) { return held(String(error?.message || error)); }
    }

    async function restoreConfig(config, key = 'eveAudioflixFallbackState') {
        const initial = config?.audioflix;
        const initialRevision = revision(initial), initialTime = updated(initial);
        const stateRevision = window.EveAudioflixState?.getRevision?.();
        const result = await load(key);
        if (window.__eveCoreStartupHold || !valid(config) || config.audioflix !== initial || revision(config.audioflix) !== initialRevision
            || updated(config.audioflix) !== initialTime || window.EveAudioflixState?.getRevision?.() !== stateRevision) {
            return { restored: false, reason: 'Local state changed while recovery loaded' };
        }
        if (!result.state) return { restored: false, reason: result.damaged ? 'Recovery data unreadable' : '' };
        const preferred = window.EveAudioflixStateRecovery?.prefer?.(initial, result.state, key);
        if (preferred === result.state) config.audioflix = JSON.parse(JSON.stringify(result.state));
        return { restored: preferred === result.state, reason: '' };
    }

    function protectPendingClose(state, hasUnmirrored, key = 'eveAudioflixFallbackState') {
        window.addEventListener('beforeunload', event => {
            if (hasUnmirrored() && (window.EveStorageRuntime?.withOrdinaryFallbackGuard || needs(key, state()))) {
                event.preventDefault();
                event.returnValue = '';
            }
        });
    }

    async function withLegacyWrite(work, options = {}, wait = false) {
        if (!current(options)) return failure('superseded', 'Recovery generation changed');
        const guarded = () => current(options) ? work() : failure('superseded', 'Recovery generation changed');
        const runtime = window.EveStorageRuntime;
        const guard = (wait && runtime?.withQueuedOrdinaryFallbackGuard) || runtime?.withOrdinaryFallbackGuard;
        if (guard) return await guard(guarded) || failure('guard', 'Recovery selection lock held');
        if (window.__eveCoreAdmissionObserved || localStorage.getItem('eve.modular.transaction.v3-seen') === '1') return failure('guard', 'Recovery admission unavailable');
        return guarded();
    }

    function readLegacy(key, recovery) {
        if (!recovery) return null;
        const guard = window.EveStorageRuntime?.withOrdinaryFallbackGuard;
        if (!guard) return recovery.read(key, { quarantineDamaged: !window.__eveCoreAdmissionObserved
            && localStorage.getItem('eve.modular.transaction.v3-seen') !== '1' });
        const result = recovery.read(key, { quarantineDamaged: false });
        if (result.damaged) void guard(() => recovery.read(key));
        return result;
    }

    function writeLegacyStructure(key, state, isCurrent) {
        const authority = captureWriteAuthority(key);
        return withLegacyWrite(() => window.EveAudioflixStateRecovery?.writeStructure(key, state),
            { isCurrent: () => authority() && (typeof isCurrent !== 'function' || isCurrent()) }, true);
    }

    function createWriter(deps) {
        const persist = async (state, options) => {
            if (window.__eveCoreStartupHold) return failure('guard', 'Recovery held');
            const authority = captureWriteAuthority(deps.key), ownerCurrent = options?.isCurrent;
            const writeOptions = { ...options, isCurrent: () => authority() &&
                (typeof ownerCurrent !== 'function' || ownerCurrent()) };
            const intent = deps.intent(state);
            const localWrite = () => withLegacyWrite(() => {
                const result = deps.fallbackWrite(state, intent?.options);
                if (result.written) deps.accepted(state, intent);
                return result;
            }, writeOptions, options?.waitForLegacyLease === true);
            if (!needs(deps.key, state)) {
                const local = await localWrite();
                if (local.written || local.kind !== 'storage') return local;
            }
            const projectionDone = deps.span('state:persist:projection');
            const durable = deps.project(state);
            projectionDone?.(false);
            const done = deps.span('state:persist:mirror');
            const captured = typeof ownerCurrent === 'function' ? durable : JSON.parse(JSON.stringify(durable));
            return enqueueWrite(deps.key, captured, { ...intent?.options, ...writeOptions }).then(result => {
                done?.(result?.written !== true);
                if (!current(writeOptions)) return failure('superseded', 'Recovery authority changed');
                if (result.written) deps.accepted(state, intent);
                if (!result.written && result.kind === 'storage') return localWrite();
                return result;
            });
        };
        Object.defineProperty(persist,'captureWriteAuthority',{ value:() => captureWriteAuthority(deps.key) });
        return persist;
    }

    window.EveAudioflixRecoveryMirror = Object.freeze({ load, peek, needs, write, verifyIndexedPersistence, verifyLegacyPersistence, verifyCombinedPersistence, seedLegacyIfAbsent, restoreConfig, protectPendingClose, createWriter, readLegacy, writeLegacyStructure });
})();
