// Read-only native selection recovery witnesses used by the Store facade.
(function () {
    const ns = window.EveDataStore = window.EveDataStore || {};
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
    const legacyKey = 'eveAudioflixFallbackState';
    const mirrorBase = 'audioflix-recovery-v1:' + legacyKey;
    const mirrorKeys = Object.freeze([mirrorBase, mirrorBase + ':structure']);
    const legacyKeys = guard => [legacyKey, legacyKey + guard.STRUCTURE_SUFFIX, 'eveAudioflixHotkeyAssignmentsV1'];
    const metadata = v => ({ format: v.format, revision: v.revision, updated: v.updated, count: v.count, type: v.body.type, size: v.body.size });

    async function describeMirror(key, value) {
        if (!value || value.format !== 1 || !value.body || value.body.size > recoveryLimit
            || Object.keys(value).sort().join(',') !== 'body,count,format,revision,updated') throw Error('mirror envelope');
        const bytes = new Uint8Array(await value.body.arrayBuffer());
        if (bytes.length !== value.body.size || (bytes[0]===0xef && bytes[1]===0xbb && bytes[2]===0xbf))
            throw Error('mirror UTF-8');
        const text = new TextDecoder('utf-8', { fatal:true }).decode(bytes);
        return { key, ...metadata(value), text };
    }

    async function captureReservationRecovery(db) {
        const storage = window.localStorage, guard = window.EveAudioflixStateRecovery;
        const slots = legacyKeys(guard);
        const local = () => slots.map(key => [key, storage.getItem(key)]);
        const read = async () => {
            const rows = [];
            for (const key of mirrorKeys) rows.push(await describeMirror(key, await db.get(key)));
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

    // The native snapshot contains Blob values. Compare their verified UTF-8
    // bytes and envelope separately from the strict JSON core snapshot.
    async function verifySourceOwners(snapshot, payload, journal, target, guard) {
        const storage = window.localStorage, plan = ns.planReviewedKnowledgeReplacement;
        if (typeof plan !== 'function') return false;
        const expectedKnowledge = payload.knowledgeWire;
        const source = JSON.parse(journal.wire);
        const current = () => window.localStorage === storage && window.EveAudioflixStateRecovery === guard
            && ns.planReviewedKnowledgeReplacement === plan
            && payload.legacy.every(([key, text]) => storage.getItem(key) === text)
            && strictWire(plan(source.knowledge, target.knowledge)) === expectedKnowledge;
        if (!current()) return false;
        for (let i = 0; i < mirrorKeys.length; i++) {
            const key = mirrorKeys[i], entry = snapshot[key];
            if (entry?.present !== true || strictWire(await describeMirror(key, entry.value)) !== strictWire(payload.indexed[i])) return false;
        }
        return current();
    }

    function coreOnly(snapshot, includeOwners) {
        if (!includeOwners) return snapshot;
        return Object.fromEntries(Object.entries(snapshot).filter(([key]) => !mirrorKeys.includes(key)));
    }

    async function captureAuthority(sync, binding, proposal, readers) {
        const store = sync.getStore(), owner = window.EveAudioflixState, epoch = sync.state.localStateEpoch;
        const db = window.IDBStore, request = sync.requestJson;
        if (!sync.isHttpContext() || !owner || !store?.captureReviewedAudioflixAuthority) return null;
        return store.captureReviewedAudioflixAuthority(binding, proposal, { ...readers,
            current: () => sync.getStore() === store && window.EveAudioflixState === owner
                && sync.state.localStateEpoch === epoch && window.IDBStore === db && sync.requestJson === request });
    }

    // Inspection is deliberately not recovery or an authorization capability.
    async function inspect(reviewedShape, options = {}, authority = null) {
        const held = reason => ({ ok: false, reason, writeAuthorized: false, settlementAuthorized: false });
        try {
            const db = window.IDBStore;
            const inspectKnowledge = options.includeKnowledgeProgress === true ? ns.inspectReviewedKnowledgeProgress : null;
            if (options.includeKnowledgeProgress === true && typeof inspectKnowledge !== 'function') return held('knowledge-inspector-unavailable');
            const includeOwners = options.includeOwners === true;
            const includeCore = options.includeCore === true || includeOwners || !!inspectKnowledge;
            const readSnapshot = () => includeOwners ? db.readSelectionCoreSnapshot({ includeMirrors: true }) : db.readSelectionCoreSnapshot();
            const full = includeCore ? await readSnapshot() : null;
            const snapshot = coreOnly(full, includeOwners && !!full);
            if (includeCore && !snapshot) return held('core-snapshot-unavailable');
            const record = snapshot ? snapshot[recoverySlot]?.value : await db.get(recoverySlot);
            if (!db.isAvailable() || !record || record.schema !== 2 || record.kind !== 'native-selection-prepared'
                || typeof record.recoveryWire !== 'string' || new TextEncoder().encode(record.recoveryWire).length > recoveryLimit) return held('unsupported-reservation');
            const sealed = strictWire(record), payload = JSON.parse(record.recoveryWire), seal = record.seal;
            const journal = JSON.parse(payload.journalWire), original = JSON.parse(payload.coreWire), target = JSON.parse(payload.targetWire);
            const projection = JSON.parse(payload.projectionWire), plan = JSON.parse(payload.knowledgeWire), audio = JSON.parse(payload.audioWire);
            const guard = window.EveAudioflixStateRecovery;
            const keys = legacyKeys(guard);
            if (journal.schema !== 1 || journal.kind !== 'selection' || journal.id !== seal.id || journal.sourcePath !== seal.sourceRoot
                || journal.targetPath !== seal.destinationRoot || journal.targetFingerprint !== seal.targetFingerprint || !reviewedShape(target)
                || Object.keys(original).length !== 7 || strictWire(Object.keys(original).sort()) !== strictWire(Object.keys(projection).sort())
                || strictWire(projection.eveV22Config.audioflix) !== strictWire(audio) || !Array.isArray(plan.before) || !Array.isArray(plan.after)
                || record.sourceKeysVerified !== 12 + plan.before.length || !Array.isArray(payload.legacy) || payload.legacy.length !== 3
                || !payload.legacy.every((row, i) => Array.isArray(row) && row.length === 2 && row[0] === keys[i] && typeof row[1] === 'string')
                || !Array.isArray(payload.indexed) || payload.indexed.length !== 2 || !payload.indexed.every((row, i) => row.key === mirrorKeys[i]
                    && row.format === 1 && typeof row.type === 'string' && typeof row.text === 'string' && new TextEncoder().encode(row.text).length === row.size)) return held('reservation-shape-mismatch');
            if (strictWire(payload) !== record.recoveryWire || await digestWire(record.recoveryWire) !== record.recoveryDigest
                || await digestWire(journal.wire) !== seal.sourceDigest || await digestWire(payload.targetWire) !== seal.targetDigest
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
                if (!coreState) return held('core-stage-conflict');
                const knowledgeWitness = inspectKnowledge?.(plan);
                const progress = knowledgeWitness?.progress;
                if (inspectKnowledge && (!knowledgeWitness?.ok || (!progress.sourceExact && coreState !== 'destination-core-staged')))
                    return held(knowledgeWitness?.reason || 'knowledge-outside-core-stage');
                if (includeOwners && !await verifySourceOwners(full, payload, journal, target, guard)) return held('source-owner-conflict');
                if (authority && !await authority.verify(seal, record.recoveryDigest, target, payload.audioWire))
                    return held('backend-authority-held');
                const final = await readSnapshot();
                if (!final || strictWire(coreOnly(final, includeOwners)) !== strictWire(snapshot)
                    || !db.isAvailable() || window.IDBStore !== db) return held('core-stage-conflict');
                if (includeOwners && (!await verifySourceOwners(final, payload, journal, target, guard)
                    || !db.isAvailable() || window.IDBStore !== db)) return held('source-owner-conflict');
                if (knowledgeWitness && (inspectKnowledge !== ns.inspectReviewedKnowledgeProgress
                    || knowledgeWitness.current() !== true)) return held('knowledge-progress-changed');
                if (authority && !authority.current()) return held('reconciliation-lease-changed');
                return { ok: true, evidenceOnly: true, coreState, coreKeysVerified: 7,
                    ...(authority ? { rootAuthorityVerified: true } : {}),
                    ...(progress ? { knowledgeProgress: progress } : {}),
                    ...(includeOwners ? { sourceOwnersVerified: true, mirrorKeysVerified: 2, legacyKeysVerified: 3,
                        knowledgeKeysVerified: plan.before.length } : {}),
                    requiresReconciliation: true, writeAuthorized: false, settlementAuthorized: false, recoveryDigest: record.recoveryDigest };
            }
            return { ok: true, evidenceOnly: true, requiresReconciliation: true, writeAuthorized: false, settlementAuthorized: false, recoveryDigest: record.recoveryDigest };
        } catch { return held('reservation-unverified'); }
    }

    ns._nativeReservation = Object.freeze({ strictWire, recoverySlot, recoveryLimit, captureReservationRecovery, captureAuthority, inspect });
})();
