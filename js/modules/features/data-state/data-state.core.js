/**
 * Unified State Store Facade
 */
window.EveDataStore = window.EveDataStore || {};

(function () {
    const ns = window.EveDataStore;
    if (!ns.captureReady || !ns.applyReady) {
        console.warn('[EveDataStore] Capture/apply helpers missing; store facade not initialized.');
        return;
    }

    function reviewedShape(state) {
        const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
        const bookmarks = state?.bookmarks, library = state?.library, incoming = bookmarks?.config;
        return state?.metadata?.source === 'modular-state' && state.metadata.type == null
            && object(incoming) && !Object.prototype.hasOwnProperty.call(incoming, 'audioflix') && object(state?.audioflix)
            && Array.isArray(bookmarks?.links) && object(bookmarks?.folders) && Array.isArray(bookmarks?.pins)
            && object(library?.categories) && Array.isArray(library?.connections) && object(state?.knowledge?.scopedStorage);
    }

    // Detached proposal only. Do not install state, flush owners or remove the apply fence.
    function previewReviewedAudioflix(state) {
        try {
            if (!reviewedShape(state)) return null;
            const owner = window.EveAudioflixState;
            if (owner?.ready !== true || typeof owner.previewDatapackState !== 'function') return null;
            const proposal = owner.previewDatapackState(state.audioflix);
            return proposal && window.EveAudioflixState === owner ? proposal : null;
        } catch { return null; }
    }

    // Source-owner preflight: no initialization, flush, recovery write or settlement.
    // Keep raw witnesses private; callers receive only a detached read-only proposal.
    function captureReviewedAudioflixSource() {
        try {
            const owner = window.EveAudioflixState, root = ns.getConfig?.(), section = root?.audioflix;
            const journal = window.EveAudioflixHotkeyJournal, mirror = window.EveAudioflixRecoveryMirror;
            const guard = window.EveAudioflixStateRecovery, key = 'eveAudioflixFallbackState';
            const token = owner?.capturePersistenceWitness?.();
            if (!token || !section || typeof guard?.STRUCTURE_SUFFIX !== 'string'
                || typeof journal?.captureDestinationWitness !== 'function' || typeof mirror?.verifyCombinedPersistence !== 'function') return null;
            const wire = JSON.stringify(section), sealed = JSON.parse(wire);
            const hotkeys = journal.captureDestinationWitness(sealed.portHotkeys);
            if (hotkeys === null) return null;
            const legacy = () => JSON.stringify([window.localStorage.getItem(key), window.localStorage.getItem(key + guard.STRUCTURE_SUFFIX)]);
            const legacyWire = legacy();
            const current = () => {
                try {
                    return window.EveAudioflixState === owner && ns.getConfig?.() === root && root.audioflix === section
                        && window.EveAudioflixHotkeyJournal === journal && window.EveAudioflixRecoveryMirror === mirror
                        && window.EveAudioflixStateRecovery === guard && owner.isPersistenceWitnessCurrent(token) === true
                        && JSON.stringify(section) === wire && journal.captureDestinationWitness(sealed.portHotkeys) === hotkeys
                        && legacy() === legacyWire;
                } catch { return false; }
            };
            async function verify() {
                if (!current()) return false;
                try {
                    const result = await mirror.verifyCombinedPersistence(key, JSON.parse(wire));
                    return result?.ok === true && result.combinedOnly === true && result.keysVerified === 4
                        && result.settlementAuthorized === false && current();
                } catch { return false; }
            }
            return current() ? Object.freeze({ current, verify }) : null;
        } catch { return null; }
    }

    // Read-only seal of a reviewed pending selection. Never grants a write capability.
    async function captureReviewedAudioflixAuthority(binding, proposal, deps) {
        try {
            const { readJournal, readAuthority, samePending, classify, current } = deps;
            const wire = JSON.stringify(proposal), requested = JSON.parse(JSON.stringify(binding));
            const digest = async value => Array.from(new Uint8Array(await window.crypto.subtle.digest('SHA-256', new TextEncoder().encode(value))), n => n.toString(16).padStart(2, '0')).join('');
            const first = await readJournal(), record = first.pending;
            if (!first.ok || record?.kind !== 'selection' || record.id !== requested.id || record.sourcePath !== requested.sourceRoot
                || record.targetPath !== requested.destinationRoot || record.targetFingerprint !== requested.targetFingerprint) return null;
            const a = await readAuthority();
            if (classify(record, a) !== 'target-reviewed' || a.token !== requested.generation || JSON.stringify(previewReviewedAudioflix(a.state)) !== wire) return null;
            const targetWire = JSON.stringify(a.state), sourceDigest = await digest(record.wire), targetDigest = await digest(targetWire);
            const b = await readAuthority(), end = await readJournal();
            if (!end.ok || !samePending(record, end.pending) || classify(record, b) !== 'target-reviewed' || b.token !== a.token
                || JSON.stringify(b.state) !== targetWire || JSON.stringify(previewReviewedAudioflix(b.state)) !== wire || !current()
                || JSON.stringify(binding) !== JSON.stringify(requested) || JSON.stringify(proposal) !== wire) return null;
            const sealed = { id: record.id, sourceRoot: record.sourcePath, destinationRoot: record.targetPath, generation: a.token,
                targetFingerprint: record.targetFingerprint, sourceDigest, targetDigest };
            if ((requested.sourceDigest !== undefined || requested.targetDigest !== undefined)
                && (sourceDigest !== requested.sourceDigest || targetDigest !== requested.targetDigest)) return null;
            return Object.freeze(sealed);
        } catch { return null; }
    }

    // Reuse the existing owner verifiers, bracketing each with the other. This
    // witnesses current bytes only; no Store application, flush or settlement.
    async function verifyCombinedOwnerPersistence(expected) {
        const held = reason => ({ ok: false, reason, settlementAuthorized: false });
        try {
            const storage = window.EveCoreStorage, store = ns.Store, audio = captureReviewedAudioflixSource();
            if (!audio || !storage || !expected) return held('owner-witness-unavailable');
            const wire = JSON.stringify(expected), sealed = JSON.parse(wire), epoch = storage._writeEpoch;
            const current = () => window.EveCoreStorage === storage && ns.Store === store && audio.current()
                && storage._writeEpoch === epoch && JSON.stringify(storage.captureOwnerPersistence()) === wire && JSON.stringify(expected) === wire;
            if (!current() || !await audio.verify()) return held('audioflix-witness-held');
            for (let pass = 0; pass < 2; pass++) {
                const result = await storage.verifyOwnerPersistence(sealed);
                if (result?.ok !== true || result.keysVerified !== 7 || result.passes !== 2 || !current() || !await audio.verify() || !current())
                    return held('combined-owner-witness-held');
            }
            return { ok: true, keysVerified: 12, settlementAuthorized: false };
        } catch { return held('combined-owner-witness-unavailable'); }
    }

    // Compose the strict raw knowledge witness with the existing 12-key owner
    // verifier. This does not cover every dashboard owner or authorize settlement.
    async function verifyReviewedStorePersistence(expectedCore, expectedKnowledge) {
        const held = reason => ({ ok: false, reason, settlementAuthorized: false });
        try {
            const helper = ns.captureKnowledgePersistenceWitness, store = ns.Store;
            const knowledge = helper?.(expectedKnowledge);
            if (!knowledge?.current()) return held('knowledge-witness-held');
            const owners = await verifyCombinedOwnerPersistence(expectedCore);
            if (!owners.ok || owners.keysVerified !== 12 || ns.Store !== store || ns.captureKnowledgePersistenceWitness !== helper || !knowledge.current())
                return held('store-witness-held');
            return { ok: true, keysVerified: 12 + knowledge.keysVerified, knowledgeKeysVerified: knowledge.keysVerified, settlementAuthorized: false };
        } catch { return held('store-witness-unavailable'); }
    }

    // Detached seven-key target projection. The Store export does not carry
    // detached constellation chains; never silently clear a nonempty source.
    function previewReviewedCoreProjection(state, audio, sourceCore) {
        try {
            const object = v => v !== null && typeof v === 'object' && !Array.isArray(v);
            const canonical = v => Array.isArray(v) ? v.map(canonical) : object(v)
                ? Object.fromEntries(Object.keys(v).sort().map(k => [k, canonical(v[k])])) : v;
            const comparable = v => { const { durabilityRevision, durabilityUpdatedAt, ...rest } = v; return JSON.stringify(canonical(rest)); };
            const projection = previewReviewedAudioflix(state);
            if (!projection || !object(audio) || comparable(projection) !== comparable(audio)
                || !Number.isSafeInteger(audio.durabilityRevision) || audio.durabilityRevision < 0
                || !Number.isFinite(audio.durabilityUpdatedAt) || audio.durabilityUpdatedAt < 0
                || !object(sourceCore?.eveV22ConstellationDetached) || Object.keys(sourceCore.eveV22ConstellationDetached).length
                || Object.prototype.hasOwnProperty.call(state.bookmarks, 'constellationDetachedChains')
                || Object.prototype.hasOwnProperty.call(state, 'constellationDetachedChains')) return null;
            const expected = { eveV22Data: state.bookmarks.links, eveV22BookmarkFolders: state.bookmarks.folders,
                eveV22QuickPins: state.bookmarks.pins, eveV22ConstellationDetached: {},
                eveV22Config: { ...state.bookmarks.config, audioflix: audio }, eveLibraryData: state.library.categories,
                eveLibraryConnections: state.library.connections };
            return JSON.parse(JSON.stringify(expected));
        } catch { return null; }
    }

    // Strict native-owner projection, still read-only. Keep the existing Store
    // replacement fence closed until this proposal is bound to a durable intent.
    function previewReviewedNativeCoreProjection(state, audio, sourceCore) {
        try {
            const lib = window.EveLibrary, pins = window.EveQuickPins?._core;
            const detached = window.EveConstellationMap?._detached;
            const strict = value => JSON.parse(JSON.stringify(value, (key, v) => {
                if (['__proto__', 'prototype', 'constructor'].includes(key) || v === undefined
                    || ['function', 'symbol', 'bigint'].includes(typeof v)
                    || (typeof v === 'number' && !Number.isFinite(v))) throw Error('unsupported value');
                return v;
            }));
            const expected = previewReviewedCoreProjection(strict(state), strict(audio), strict(sourceCore));
            if (!expected || typeof sanitizeLinksForStorage !== 'function' || typeof pins?.normalizePins !== 'function'
                || typeof detached?.previewReviewedDetachedStore !== 'function') return null;
            const library = lib?.Storage?.previewReviewedLibraryPersistence?.(expected.eveLibraryData, expected.eveV22Config);
            if (!library) return null;
            const links = sanitizeLinksForStorage(expected.eveV22Data);
            const connections = lib.ConnectionsCore?.previewReviewedConnections?.(expected.eveLibraryConnections, links,
                library.persistence, expected.eveV22Config);
            if (!connections) return null;
            // Only deterministic, already canonical pins are admitted here. Other
            // target types require the scoped folder/workspace representation review.
            const ids = new Set(), targets = new Set(), linkIds = new Set(links.map(l => l.id));
            for (const pin of expected.eveV22QuickPins) {
                if (!pin || typeof pin.id !== 'string' || !pin.id.trim() || ids.has(pin.id)
                    || pin.targetType !== 'bookmark' || !linkIds.has(pin.targetId) || targets.has(pin.targetId)) return null;
                ids.add(pin.id); targets.add(pin.targetId);
            }
            const canonical = v => Array.isArray(v) ? v.map(canonical) : v && typeof v === 'object'
                ? Object.fromEntries(Object.keys(v).sort().map(k => [k, canonical(v[k])])) : v;
            const normalizedPins = pins.normalizePins(expected.eveV22QuickPins);
            if (JSON.stringify(canonical(normalizedPins)) !== JSON.stringify(canonical(expected.eveV22QuickPins))) return null;
            const chains = detached.previewReviewedDetachedStore(expected.eveV22ConstellationDetached);
            if (!chains || window.EveLibrary !== lib || window.EveQuickPins?._core !== pins
                || window.EveConstellationMap?._detached !== detached) return null;
            return strict(canonical({ ...expected, eveV22Data: links, eveV22QuickPins: normalizedPins,
                eveV22ConstellationDetached: chains, eveLibraryData: library.persistence, eveLibraryConnections: connections }));
        } catch { return null; }
    }

    const strictWire = value => {
        if (value === null || typeof value === 'string' || typeof value === 'boolean' || (typeof value === 'number' && Number.isFinite(value))) return JSON.stringify(value);
        if (Array.isArray(value) && Object.keys(value).length === value.length && Array.from(value.keys()).every(i => Object.hasOwn(value, i))) return '[' + value.map(strictWire).join(',') + ']';
        if (value && Object.prototype.toString.call(value) === '[object Object]') return '{' + Object.keys(value).sort().map(k => JSON.stringify(k) + ':' + strictWire(value[k])).join(',') + '}';
        throw Error('unsupported witness');
    };

    // Recoverable source bytes, not just a digest. Only the reservation path uses these.
    const recoverySlot = 'eve.modular.selection.prepare.v1';
    const recoveryLimit = 32 * 1024 * 1024;
    const digestWire = async v => Array.from(new Uint8Array(await window.crypto.subtle.digest('SHA-256', new TextEncoder().encode(v))), n => n.toString(16).padStart(2, '0')).join('');
    async function captureReservationRecovery(db) {
        const storage = window.localStorage, guard = window.EveAudioflixStateRecovery;
        const key = 'eveAudioflixFallbackState', base = 'audioflix-recovery-v1:' + key;
        const slots = [key, key + guard.STRUCTURE_SUFFIX, 'eveAudioflixHotkeyAssignmentsV1'];
        const local = () => slots.map(k => [k, storage.getItem(k)]);
        const metadata = v => ({ format: v.format, revision: v.revision, updated: v.updated, count: v.count, type: v.body.type, size: v.body.size });
        const read = async () => {
            const rows = [];
            for (const k of [base, base + ':structure']) {
                const v = await db.get(k);
                if (!v || v.format !== 1 || !v.body || v.body.size > recoveryLimit || Object.keys(v).sort().join(',') !== 'body,count,format,revision,updated') throw Error('mirror envelope');
                const bytes = new Uint8Array(await v.body.arrayBuffer()), text = await v.body.text(), encoded = new TextEncoder().encode(text);
                if (bytes.length !== encoded.length || !bytes.every((b, i) => b === encoded[i])) throw Error('mirror UTF-8');
                rows.push({ key: k, ...metadata(v), text });
            }
            if (!db.isAvailable()) throw Error('mirror unavailable');
            return rows;
        };
        const legacy = local(), legacyWire = strictWire(legacy), indexed = await read(), indexedWire = strictWire(indexed);
        if (legacy.some(([,v]) => typeof v !== 'string')) return null;
        const current = () => window.localStorage === storage && window.EveAudioflixStateRecovery === guard && strictWire(local()) === legacyWire;
        const verify = async () => current() && strictWire(await read()) === indexedWire && current();
        const witnesses = indexed.map(({ key, text, ...expected }) => ({ key, accept: v => {
            try { return strictWire(metadata(v)) === strictWire(expected); } catch { return false; }
        } }));
        return { legacy, indexed, current, verify, witnesses };
    }

    // Inspection is deliberately not recovery or an authorization capability.
    async function inspectReviewedNativeReservation(options = {}) {
        const held = reason => ({ ok: false, reason, writeAuthorized: false, settlementAuthorized: false });
        try {
            const db = window.IDBStore, snapshot = options.includeCore === true ? await db.readSelectionCoreSnapshot() : null;
            if (options.includeCore === true && !snapshot) return held('core-snapshot-unavailable');
            const record = snapshot ? snapshot[recoverySlot]?.value : await db.get(recoverySlot);
            if (!db.isAvailable() || !record || record.schema !== 2 || record.kind !== 'native-selection-prepared'
                || typeof record.recoveryWire !== 'string' || new TextEncoder().encode(record.recoveryWire).length > recoveryLimit) return held('unsupported-reservation');
            const sealed = strictWire(record), payload = JSON.parse(record.recoveryWire), seal = record.seal;
            const journal = JSON.parse(payload.journalWire), original = JSON.parse(payload.coreWire), target = JSON.parse(payload.targetWire);
            const projection = JSON.parse(payload.projectionWire), plan = JSON.parse(payload.knowledgeWire), audio = JSON.parse(payload.audioWire);
            const base = 'audioflix-recovery-v1:eveAudioflixFallbackState', guard = window.EveAudioflixStateRecovery;
            const keys = ['eveAudioflixFallbackState', 'eveAudioflixFallbackState' + guard.STRUCTURE_SUFFIX, 'eveAudioflixHotkeyAssignmentsV1'];
            if (journal.schema !== 1 || journal.kind !== 'selection' || journal.id !== seal.id || journal.sourcePath !== seal.sourceRoot
                || journal.targetPath !== seal.destinationRoot || journal.targetFingerprint !== seal.targetFingerprint || !reviewedShape(target)
                || Object.keys(original).length !== 7 || strictWire(Object.keys(original).sort()) !== strictWire(Object.keys(projection).sort())
                || strictWire(projection.eveV22Config.audioflix) !== strictWire(audio) || !Array.isArray(plan.before) || !Array.isArray(plan.after)
                || record.sourceKeysVerified !== 12 + plan.before.length || !Array.isArray(payload.legacy) || payload.legacy.length !== 3
                || !payload.legacy.every((row, i) => Array.isArray(row) && row.length === 2 && row[0] === keys[i] && typeof row[1] === 'string')
                || !Array.isArray(payload.indexed) || payload.indexed.length !== 2 || !payload.indexed.every((row, i) => row.key === (i ? base + ':structure' : base)
                    && row.format === 1 && typeof row.type === 'string' && typeof row.text === 'string' && new TextEncoder().encode(row.text).length === row.size)) return held('reservation-shape-mismatch');
            if (strictWire(payload) !== record.recoveryWire || await digestWire(record.recoveryWire) !== record.recoveryDigest
                || await digestWire(JSON.parse(payload.journalWire).wire) !== seal.sourceDigest || await digestWire(payload.targetWire) !== seal.targetDigest
                || await digestWire(payload.coreWire) !== record.sourceCoreDigest || await digestWire(payload.projectionWire) !== record.projectionDigest
                || await digestWire(payload.knowledgeWire) !== record.knowledgePlanDigest) return held('reservation-digest-mismatch');
            if (strictWire(await db.get('eve.modular.transaction.pending.v1')) !== payload.journalWire
                || !db.isAvailable() || window.IDBStore !== db || strictWire(await db.get(recoverySlot)) !== sealed) return held('reservation-journal-mismatch');
            if (snapshot) {
                const slot = 'eve.modular.selection.core.v1', marker = { schema: 1, kind: 'native-core-staged', id: seal.id, recoveryDigest: record.recoveryDigest, projectionDigest: record.projectionDigest };
                const matches = (key, value) => snapshot[key]?.present === true && strictWire(snapshot[key].value) === strictWire(value);
                const coreMatches = expected => Object.keys(expected).every(k => matches('core_' + k, expected[k]));
                if (Object.keys(snapshot).length !== 10 || !matches(recoverySlot, record) || !matches('eve.modular.transaction.pending.v1', journal)) return held('core-snapshot-mismatch');
                const coreState = snapshot[slot]?.present === false && coreMatches(original) ? 'source-prepared'
                    : matches(slot, marker) && coreMatches(projection) ? 'destination-core-staged' : null;
                if (!coreState || strictWire(await db.readSelectionCoreSnapshot()) !== strictWire(snapshot) || !db.isAvailable() || window.IDBStore !== db) return held('core-stage-conflict');
                return { ok: true, evidenceOnly: true, coreState, coreKeysVerified: 7, requiresReconciliation: true, writeAuthorized: false, settlementAuthorized: false, recoveryDigest: record.recoveryDigest };
            }
            return { ok: true, evidenceOnly: true, requiresReconciliation: true, writeAuthorized: false, settlementAuthorized: false, recoveryDigest: record.recoveryDigest };
        } catch { return held('reservation-unverified'); }
    }

    // Read-only full Store proposal under the existing reviewed-selection lock.
    // A successful proposal is not a write capability; a future writer must reacquire every witness.
    async function preflightReviewedNativeStore(record, observed, audio, epoch, lease, reserve = false, stage = false) {
        const held = () => ({ ok: false, error: 'Native Store preflight held.', writeAuthorized: false, settlementAuthorized: false });
        try {
            const storage = window.EveCoreStorage, sync = ns._modularSync, store = ns.Store;
            const helper = ns.planReviewedKnowledgeReplacement, owner = window.EveAudioflixState, db = window.IDBStore;
            const leaseCurrent = sync?.isReviewedSelectionLeaseCurrent;
            if (!storage || !owner || typeof helper !== 'function' || leaseCurrent?.(lease, record?.id, observed?.token, reserve) !== true
                || (stage ? !reserve || lease.stage !== true : lease.stage === true) || typeof record?.wire !== 'string' || !reviewedShape(observed?.state)) return held();
            const canonical = v => Array.isArray(v) ? v.map(canonical) : v && typeof v === 'object'
                ? Object.fromEntries(Object.keys(v).sort().map(k => [k, canonical(v[k])])) : v;
            const wire = v => JSON.stringify(canonical(v));
            const digest = async v => Array.from(new Uint8Array(await window.crypto.subtle.digest('SHA-256', new TextEncoder().encode(v))), n => n.toString(16).padStart(2, '0')).join('');
            const source = JSON.parse(record.wire), targetWire = JSON.stringify(observed.state), target = JSON.parse(targetWire), recordWire = wire(record);
            const original = storage.captureOwnerPersistence(), sourceAudio = captureReviewedAudioflixSource();
            if (!original || !sourceAudio || Object.keys(original.eveV22ConstellationDetached).length) return held();
            const { audioflix, ...config } = original.eveV22Config;
            if (wire(source.bookmarks) !== wire({ config, links: original.eveV22Data, folders: original.eveV22BookmarkFolders, pins: original.eveV22QuickPins })
                || wire(source.library) !== wire({ categories: original.eveLibraryData, connections: original.eveLibraryConnections })
                || wire(source.audioflix) !== wire(audioflix)) return held();
            const knowledge = ns.captureKnowledgePersistenceWitness?.(source.knowledge);
            const plan = helper(source.knowledge, target.knowledge), projected = previewReviewedNativeCoreProjection(target, audio, original);
            if (!knowledge || !plan || !projected) return held();
            const planWire = wire(plan), projectedWire = wire(projected), originalWire = wire(original), audioWire = wire(audio);
            const binding = { id: record.id, sourceRoot: record.sourcePath, destinationRoot: record.targetPath,
                generation: observed.token, targetFingerprint: record.targetFingerprint,
                sourceDigest: await digest(record.wire), targetDigest: await digest(targetWire) };
            const current = () => window.EveCoreStorage === storage && window.EveAudioflixState === owner && ns.Store === store
                && ns._modularSync === sync && window.IDBStore === db && sync.isReviewedSelectionLeaseCurrent === leaseCurrent
                && leaseCurrent(lease, record.id, observed.token, reserve) && sync.state.localStateEpoch === epoch
                && wire(record) === recordWire && JSON.stringify(observed.state) === targetWire
                && (!reserve || !window.__eveCoreStartupHold || ['selection-pending', 'selection-preparation-retained'].includes(window.__eveCoreStartupHold.reason))
                && ns.planReviewedKnowledgeReplacement === helper && sourceAudio.current() && knowledge.current()
                && wire(storage.captureOwnerPersistence()) === originalWire && wire(audio) === audioWire
                && wire(helper(source.knowledge, target.knowledge)) === planWire
                && wire(previewReviewedNativeCoreProjection(target, audio, original)) === projectedWire;
            if (!current() || !(await verifyReviewedStorePersistence(original, source.knowledge)).ok || !current()) return held();
            const projectionDigest = await digest(projectedWire), knowledgePlanDigest = await digest(planWire);
            const seal = await sync.captureReviewedAudioflixAuthority(binding, audio);
            if (!seal || wire(seal) !== wire(binding) || !current()) return held();
            const witness = await verifyReviewedStorePersistence(original, source.knowledge);
            if (!witness.ok || witness.keysVerified !== 12 + knowledge.keysVerified || !current()) return held();
            if (!await sync.verifyReviewedAudioflixAuthority(binding, audio) || !current()) return held();
            if (!(await verifyReviewedStorePersistence(original, source.knowledge)).ok || !current()) return held();
            if (reserve) {
                // Reserve only this transition. No owner writes, journal clear, or general write token.
                const key = recoverySlot, journal = 'eve.modular.transaction.pending.v1';
                const recovery = await captureReservationRecovery(db);
                if (!recovery || !current() || !await recovery.verify()) return held();
                const recoveryWire = strictWire({ journalWire: strictWire(record), targetWire, coreWire: originalWire,
                    projectionWire: projectedWire, knowledgeWire: planWire, audioWire, legacy: recovery.legacy, indexed: recovery.indexed });
                if (new TextEncoder().encode(recoveryWire).length > recoveryLimit) return held();
                const recoveryDigest = await digest(recoveryWire);
                const prepared = { schema: 2, kind: 'native-selection-prepared', seal: binding,
                    sourceCoreDigest: await digest(originalWire), projectionDigest, knowledgePlanDigest, sourceKeysVerified: witness.keysVerified,
                    recoveryDigest, recoveryWire };
                const preparedWire = strictWire(prepared), journalWire = strictWire(record);
                const exact = (a, b) => { try { return strictWire(a) === b; } catch { return false; } };
                const witnesses = [...recovery.witnesses, { key: journal, accept: v => exact(v, journalWire) }, ...Object.keys(original).map(k => ({
                    key: 'core_' + k, accept: v => exact(v, strictWire(original[k])) }))];
                const retained = () => { if (!window.__eveCoreStartupHold || window.__eveCoreStartupHold.reason === 'selection-pending') window.__eveCoreStartupHold = { reason: 'selection-preparation-retained' }; };
                const present = await db.hasKey(key), existing = await db.get(key);
                if (!db.isAvailable() || present === null || !current() || !await recovery.verify() || !current()) return held();
                if (present && !exact(existing, preparedWire)) { retained(); return { ...held(), reservationHeld: true }; }
                if (await db.hasKey('eve.modular.selection.core.v1') !== false || (stage && (!present || lease.recoveryDigest !== recoveryDigest))) return { ...held(), reservationHeld: present };
                if (!present && !await db.setIf(key, prepared, v => v === undefined && current() && recovery.current(), { insertOnly: true, witnesses, absentKeys: ['eve.modular.selection.core.v1'] })) {
                    if (await db.hasKey(key) !== false) { retained(); return { ...held(), reservationHeld: true }; }
                    return held();
                }
                // A successful insertion (or an existing exact reservation) always keeps ordinary owners held.
                retained();
                const final = () => db.isAvailable() && current() && recovery.current();
                if (!exact(await db.get(key), preparedWire) || !final() || !await sync.verifyReviewedAudioflixAuthority(binding, audio)
                    || !(await verifyReviewedStorePersistence(original, source.knowledge)).ok || !final()
                    || !await recovery.verify() || !exact(await db.get(journal), journalWire) || !exact(await db.get(key), preparedWire) || !final())
                    return { ...held(), reservationHeld: true };
                if (stage) {
                    // This is a deliberately incomplete durable stage: hydrated owners stay held.
                    const slot = 'eve.modular.selection.core.v1', marker = { schema: 1, kind: 'native-core-staged', id: binding.id, recoveryDigest, projectionDigest };
                    const heldStage = () => ({ ...held(), reservationHeld: true, requiresReconciliation: true });
                    if (!final() || !await recovery.verify() || !final()) return heldStage();
                    const committed = await db.setIf(slot, marker, v => v === undefined && final(), { insertOnly: true,
                        witnesses: [...recovery.witnesses, { key: journal, accept: v => exact(v, journalWire) }, { key, accept: v => exact(v, preparedWire) }],
                        companions: Object.keys(original).map(k => ({ key: 'core_' + k, value: projected[k], accept: v => exact(v, strictWire(original[k])) })) });
                    const readback = async () => {
                        if (!final() || !exact(await db.get(slot), strictWire(marker)) || !exact(await db.get(key), preparedWire)
                            || !exact(await db.get(journal), journalWire)) return false;
                        for (const k of Object.keys(projected)) if (!exact(await db.get('core_' + k), strictWire(projected[k]))) return false;
                        return await recovery.verify() && final();
                    };
                    if (!committed || !await readback() || !await sync.verifyReviewedAudioflixAuthority(binding, audio) || !await readback()) return heldStage();
                    return { ok: true, coreStaged: true, reservationHeld: true, recoveryDigest, projectionDigest, requiresReconciliation: true,
                        writeAuthorized: false, settlementAuthorized: false };
                }
                return { ok: true, prepared: true, reused: present, reservationHeld: true, writeAuthorized: false,
                    settlementAuthorized: false, requiresReconciliation: true, seal: { ...binding }, projectionDigest, knowledgePlanDigest, recoveryDigest };
            }
            return { ok: true, previewOnly: true, writeAuthorized: false, settlementAuthorized: false, requiresReconciliation: true,
                seal: { ...binding }, sourceKeysVerified: witness.keysVerified, projectionDigest, knowledgePlanDigest,
                coreProjection: JSON.parse(projectedWire), knowledgeKeysBefore: plan.before.length, knowledgeKeysAfter: plan.after.length };
        } catch { return held(); }
    }

    function previewReviewedNativeSelection(options) {
        const preview = ns._modularSync?.previewReviewedSelectionAudioflix;
        return typeof preview === 'function' ? preview(options, 'native') : Promise.resolve({ ok: false, writeAuthorized: false, settlementAuthorized: false });
    }

    function reserveReviewedNativeSelection(options) {
        const preview = ns._modularSync?.previewReviewedSelectionAudioflix;
        return options?.decision === 'reserve-native-transition' && options.confirmed === true && typeof preview === 'function'
            ? preview(options, 'native-reserve') : Promise.resolve({ ok: false, writeAuthorized: false, settlementAuthorized: false });
    }

    function stageReviewedNativeCore(options) {
        const preview = ns._modularSync?.previewReviewedSelectionAudioflix;
        return options?.decision === 'stage-native-core' && options.confirmed === true && /^[a-f0-9]{64}$/.test(options.recoveryDigest || '') && typeof preview === 'function'
            ? preview(options, 'native-stage') : Promise.resolve({ ok: false, writeAuthorized: false, settlementAuthorized: false });
    }

    function applyReviewedState(state) {
        // Its production replacement owner merges hotkeys and can revive older
        // recovery data. Refuse BEFORE touching any other live Store section.
        if (window.EveAudioflixState) return false;
        const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
        const has = (value, key) => Object.prototype.hasOwnProperty.call(value, key);
        if (!reviewedShape(state)) return false;
        const incoming = state.bookmarks.config, categories = state.library.categories;
        const current = ns.getConfig?.(), owner = window.EveLibrary?.State;
        if (!object(current) || typeof owner?.getAllLibraries !== 'function'
            || typeof owner?.setAllLibraries !== 'function' || typeof owner?.setCategoryLibrary !== 'function'
            || typeof window.EveLibrary?.ConnectionsAPI?.setAll !== 'function'
            || typeof ns.applyState !== 'function') return false;
        const existing = owner.getAllLibraries();
        if (!object(existing)) return false;
        const obsolete = Object.keys(current).filter(key => key !== 'audioflix' && !has(incoming, key));
        if (obsolete.some(key => Object.getOwnPropertyDescriptor(current, key)?.configurable !== true)) return false;
        // Prepare detached Library contents before touching live state. Preserve
        // the existing AudioFlix section until its established restore owner runs.
        const retained = JSON.parse(JSON.stringify(Object.fromEntries(
            Object.entries(existing).filter(([key]) => has(categories, key)))));
        for (const key of obsolete) delete current[key];
        if (Object.keys(existing).some(key => !has(categories, key))) owner.setAllLibraries(retained);
        return ns.applyState(state) === true;
    }

    window.EveDataStore.Store = {
        captureState: ns.captureState,
        captureStateSections: ns.captureStateSections,
        captureWorkspace: ns.captureWorkspace,
        captureGroup: ns.captureGroup,
        captureCard: ns.captureCard,
        captureFolder: ns.captureFolder,
        captureBookmark: ns.captureBookmark,
        applyState: ns.applyState,
        applyReviewedState,
        previewReviewedAudioflix,
        previewReviewedCoreProjection,
        previewReviewedNativeCoreProjection,
        previewReviewedNativeSelection,
        reserveReviewedNativeSelection,
        stageReviewedNativeCore,
        inspectReviewedNativeReservation,
        preflightReviewedNativeStore,
        captureReviewedAudioflixSource,
        captureReviewedAudioflixAuthority,
        verifyCombinedOwnerPersistence,
        verifyReviewedStorePersistence,
        applyWorkspaceState: ns.applyWorkspaceState,
        applyCardState: ns.applyCardState,
        applyFolderState: ns.applyFolderState,
        applyBookmarkState: ns.applyBookmarkState
    };
})();
