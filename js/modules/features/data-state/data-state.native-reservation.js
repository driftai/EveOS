// Native selection recovery witnesses and the lease-bound knowledge stage.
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
    const knowledgeSlot = 'eve.modular.selection.knowledge.v1';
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
    async function verifySourceOwners(snapshot, payload, journal, target, guard, knowledge = null) {
        const storage = window.localStorage, plan = ns.planReviewedKnowledgeReplacement;
        if (!knowledge && typeof plan !== 'function') return false;
        const expectedKnowledge = payload.knowledgeWire;
        const source = JSON.parse(journal.wire);
        const current = () => window.localStorage === storage && window.EveAudioflixStateRecovery === guard
            && ns.planReviewedKnowledgeReplacement === plan
            && payload.legacy.every(([key, text]) => storage.getItem(key) === text)
            && (knowledge ? knowledge.current() === true : strictWire(plan(source.knowledge, target.knowledge)) === expectedKnowledge);
        if (!current()) return false;
        for (let i = 0; i < mirrorKeys.length; i++) {
            const key = mirrorKeys[i], entry = snapshot[key];
            if (entry?.present !== true || strictWire(await describeMirror(key, entry.value)) !== strictWire(payload.indexed[i])) return false;
        }
        return current();
    }

    function coreOnly(snapshot, hasExtras) {
        if (!hasExtras) return snapshot;
        return Object.fromEntries(Object.entries(snapshot).filter(([key]) => key !== knowledgeSlot && !mirrorKeys.includes(key)));
    }

    async function captureAuthority(sync, binding, proposal, readers) {
        const store = sync.getStore(), owner = window.EveAudioflixState, epoch = sync.state.localStateEpoch;
        const db = window.IDBStore, request = sync.requestJson;
        if (!sync.isHttpContext() || !owner || !store?.captureReviewedAudioflixAuthority) return null;
        return store.captureReviewedAudioflixAuthority(binding, proposal, { ...readers,
            current: () => sync.getStore() === store && window.EveAudioflixState === owner
                && sync.state.localStateEpoch === epoch && window.IDBStore === db && sync.requestJson === request });
    }

    // The capsule already records the reviewed projection. On a recovery tab,
    // validate the original wire and two root-bound reads without hydrating it.
    function advanceAudio(sync, options, lease, readers) {
        const helper = ns._nativeAudio, db = window.IDBStore, request = sync.requestJson;
        const { readJournal, readAuthority, classify } = readers;
        const store = sync.getStore(), state = sync.state, epoch = state.localStateEpoch;
        const promote = options.decision === 'promote-native-terminal';
        const archive = promote || options.decision === 'archive-native-selection';
        const owner = window.EveAudioflixState, hold = window.__eveCoreStartupHold, reason = hold?.reason;
        const ownerToken = !archive && owner?.capturePersistenceWitness?.('cold-native-selection');
        const coldCurrent = () => ['selection-pending','selection-preparation-retained'].includes(reason)
            && window.__eveCoreStartupHold === hold && hold?.reason === reason && window.EveAudioflixState === owner
            && !!ownerToken && owner.isPersistenceWitnessCurrent(ownerToken);
        const current = () => ns._modularSync === sync && sync.getStore() === store && sync.state === state
            && state.localStateEpoch === epoch && sync.requestJson === request && ns._nativeAudio === helper
            && window.IDBStore === db && sync.isReviewedSelectionLeaseCurrent(lease,options.id,options.generation)
            && (archive || (options.decision === 'stage-native-audio' && coldCurrent()))
            && lease.decision === options.decision && lease.recoveryDigest === options.recoveryDigest;
        const verify = async (seal,digest,targetWire) => {
            if (!current() || lease.id !== seal.id || lease.generation !== seal.generation || lease.recoveryDigest !== digest) return false;
            const before = await readJournal(), pending = before.pending;
            const a = await readAuthority(), b = await readAuthority(), after = await readJournal();
            const exact = observed => classify(pending,observed) === 'target-reviewed'
                && observed.token === seal.generation && JSON.stringify(observed.state) === targetWire;
            return before.ok && after.ok && pending?.kind === 'selection' && pending.id === seal.id
                && pending.sourcePath === seal.sourceRoot && pending.targetPath === seal.destinationRoot
                && pending.targetFingerprint === seal.targetFingerprint
                && strictWire(pending) === strictWire(after.pending) && exact(a) && exact(b)
                && await digestWire(pending.wire) === seal.sourceDigest && current();
        };
        // After atomic promotion the pending journal no longer exists. Verify the
        // same reviewed root against the immutable original journal instead.
        const verifyTerminal = async (record,targetWire) => {
            if (!current()) return false;
            const a = await readAuthority(), b = await readAuthority();
            return [a,b].every(observed => classify(record,observed)==='target-reviewed'
                && observed.token===lease.generation && JSON.stringify(observed.state)===targetWire) && current();
        };
        return inspect(store.isReviewedSelectionShape, {}, { current, verify, verifyTerminal, audio:helper, archive, promote, archiveDigest:options.archiveDigest, lease });
    }

    function applyExactKnowledge(plan, storage, witness, current) {
        if (!current() || !witness.current()) return false;
        const before = new Map(plan.before), after = new Map(plan.after);
        // Check exact source bytes again immediately before each individual write.
        // localStorage and IndexedDB cannot share an atomic transaction.
        for (const [key, target] of after) {
            const old = storage.getItem(key);
            if (old === target) continue;
            if (!current() || old !== (before.get(key) ?? null)) return false;
            storage.setItem(key,target);
            if (storage.getItem(key) !== target) return false;
        }
        for (const [key, target] of after) if (storage.getItem(key) !== target) return false;
        for (const [key, source] of before) {
            if (after.has(key)) continue;
            const old = storage.getItem(key);
            if (old === null) continue;
            if (!current() || old !== source) return false;
            storage.removeItem(key);
            if (storage.getItem(key) !== null) return false;
        }
        return current();
    }

    // Journal, capsule, marker and seven core keys must still be exact in the
    // same IndexedDB transaction that births the knowledge checkpoint.
    async function advanceReviewedKnowledge({db, snapshot, full, record, seal, target, payload, journal,
        plan, guard, authority, inspectKnowledge, knowledgeWitness, held}) {
        const storage = window.localStorage, sync = ns._modularSync, lease = authority.lease;
        const current = () => ns._modularSync === sync && lease?.decision === (authority.knowledgeDecision || 'stage-native-knowledge')
            && lease.recoveryDigest === record.recoveryDigest
            && sync?.isReviewedSelectionLeaseCurrent?.(lease,seal.id,seal.generation) === true
            && authority.current() === true && window.localStorage === storage && window.IDBStore === db
            && db.isAvailable() && ns.inspectReviewedKnowledgeProgress === inspectKnowledge;
        const exact = (actual, expected) => {
            try { return strictWire(actual) === strictWire(expected); } catch { return false; }
        };
        const checkpoint = {schema:1,kind:'native-knowledge-started',id:seal.id,recoveryDigest:record.recoveryDigest,
            knowledgePlanDigest:record.knowledgePlanDigest,projectionDigest:record.projectionDigest};
        const retained = reason => ({...held(reason),requiresReconciliation:true});
        const existing = full[knowledgeSlot];
        const authorized = () => authority.verify(seal,record.recoveryDigest,target,payload.audioWire);
        const readVerified = async () => {
            const view = await db.readSelectionCoreSnapshot({includeMirrors:true,includeKnowledge:true});
            return view && exact(coreOnly(view,true),snapshot) && view[knowledgeSlot]?.present === true
                && exact(view[knowledgeSlot].value,checkpoint) && current() ? view : null;
        };
        if (!existing || !current() || !knowledgeWitness.current()) return retained('knowledge-checkpoint-unavailable');
        if (existing.present === true) {
            if (!exact(existing.value,checkpoint)) return retained('foreign-knowledge-checkpoint');
        } else {
            if (existing.present !== false || !knowledgeWitness.progress.sourceExact) return retained('knowledge-progress-without-checkpoint');
            const witnesses = Object.entries(snapshot).map(([key, entry]) => ({key,accept: value => entry.present === true && exact(value,entry.value)}));
            if (!await db.setIf(knowledgeSlot,checkpoint,() => current() && knowledgeWitness.current(),
                {insertOnly:true,witnesses,absentKeys:['eve.modular.selection.audio.v1']}))
                return retained('knowledge-checkpoint-not-acknowledged');
        }
        try {
            if (!await authorized() || !current()) return retained('knowledge-backend-held');
            const opened = await readVerified();
            if (!opened || !await verifySourceOwners(opened,payload,journal,target,guard,knowledgeWitness)
                || !current()) return retained('knowledge-checkpoint-witness-drift');
            if (!applyExactKnowledge(plan,storage,knowledgeWitness,current)) return retained('knowledge-write-held');
            const completed = inspectKnowledge(plan);
            if (!completed?.progress?.destinationExact || !await authorized()) return retained('knowledge-destination-unverified');
            const closed = await readVerified();
            if (!closed || !await verifySourceOwners(closed,payload,journal,target,guard,completed) || !current())
                return retained('knowledge-readback-held');
            return {ok:true,knowledgeStaged:true,requiresReconciliation:true,writeAuthorized:false,settlementAuthorized:false,
                knowledgeProgress:completed.progress,recoveryDigest:record.recoveryDigest};
        } catch { return retained('knowledge-write-interrupted'); }
    }

    // Inspection is deliberately not recovery or an authorization capability.
    async function inspect(reviewedShape, options = {}, authority = null) {
        const held = reason => ({ ok: false, reason, writeAuthorized: false, settlementAuthorized: false });
        try {
            const db = window.IDBStore;
            const advanceKnowledge = authority?.advanceKnowledge === true;
            const trackKnowledge = options.includeKnowledgeProgress === true || advanceKnowledge;
            const inspectKnowledge = trackKnowledge ? ns.inspectReviewedKnowledgeProgress : null;
            if (trackKnowledge && typeof inspectKnowledge !== 'function') return held('knowledge-inspector-unavailable');
            const includeOwners = options.includeOwners === true;
            const includeCore = options.includeCore === true || includeOwners || !!inspectKnowledge;
            const hasExtras = includeOwners || advanceKnowledge;
            const readSnapshot = () => hasExtras
                ? db.readSelectionCoreSnapshot({ includeMirrors: includeOwners, includeKnowledge: advanceKnowledge })
                : db.readSelectionCoreSnapshot();
            const full = includeCore ? await readSnapshot() : null;
            const snapshot = coreOnly(full, hasExtras && !!full);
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
            if (authority?.audio && authority.current())
                return await authority.audio.stage({db,record,payload,original,projection,plan,audio,journal,authority,describeMirror,digestWire,held});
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
                if (advanceKnowledge && (coreState !== 'destination-core-staged' || !includeOwners))
                    return held('knowledge-requires-staged-core');
                const progressWitness = advanceKnowledge ? knowledgeWitness : null;
                if (includeOwners && !await verifySourceOwners(full, payload, journal, target, guard, progressWitness)) return held('source-owner-conflict');
                if (authority && !await authority.verify(seal, record.recoveryDigest, target, payload.audioWire))
                    return held('backend-authority-held');
                const final = await readSnapshot();
                if (!final || strictWire(coreOnly(final, hasExtras)) !== strictWire(snapshot)
                    || !db.isAvailable() || window.IDBStore !== db) return held('core-stage-conflict');
                if (includeOwners && (!await verifySourceOwners(final, payload, journal, target, guard, progressWitness)
                    || !db.isAvailable() || window.IDBStore !== db)) return held('source-owner-conflict');
                if (knowledgeWitness && (inspectKnowledge !== ns.inspectReviewedKnowledgeProgress
                    || knowledgeWitness.current() !== true)) return held('knowledge-progress-changed');
                if (authority && !authority.current()) return held('reconciliation-lease-changed');
                if (advanceKnowledge) return await advanceReviewedKnowledge({
                    db,snapshot,full:final,record,seal,target,payload,journal,plan,guard,authority,
                    inspectKnowledge,knowledgeWitness,held
                });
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

    // A restart has no warm source object. Use only the held cold-owner token
    // and the reservation's durable records, not terminal admission.
    async function reconcileColdCore(sync, options, lease, readers) {
        const held = { ok:false, reason:'cold-reconciliation-held', writeAuthorized:false, settlementAuthorized:false };
        const owner = window.EveAudioflixState, storage = window.EveCoreStorage, db = window.IDBStore;
        const state = sync.state, store = sync.getStore(), request = sync.requestJson, hold = window.__eveCoreStartupHold;
        const leaseCurrent = sync.isReviewedSelectionLeaseCurrent, epoch = state.localStateEpoch, ownerEpoch = storage?._writeEpoch;
        const decision = options.decision, holdReason = hold?.reason, advanceKnowledge = decision === 'stage-native-knowledge-cold';
        const token = owner?.capturePersistenceWitness?.('cold-native-selection');
        const digest = options.recoveryDigest, shape = store?.isReviewedSelectionShape;
        const current = () => !!token && window.EveAudioflixState === owner && owner.isPersistenceWitnessCurrent(token)
            && window.IDBStore === db && window.EveCoreStorage === storage && storage._writeEpoch === ownerEpoch && window.__eveCoreStartupHold === hold && hold.reason === holdReason
            && ns._modularSync === sync && sync.state === state && sync.getStore() === store && sync.requestJson === request
            && state.localStateEpoch === epoch && leaseCurrent === sync.isReviewedSelectionLeaseCurrent
            && store.isReviewedSelectionShape === shape && leaseCurrent(lease,options.id,options.generation)
            && lease.decision === decision && lease.recoveryDigest === digest
            && options.confirmed === true && /^[a-f0-9]{64}$/.test(digest || '');
        if (!storage || !store || typeof shape !== 'function' || !['selection-pending','selection-preparation-retained'].includes(holdReason)
            || (!advanceKnowledge && decision !== 'reconcile-native-core-cold') || !current()) return held;
        const { readJournal, readAuthority, classify, samePending } = readers;
        const result = await inspect(shape, {includeOwners:true, includeKnowledgeProgress:true}, {
            current, advanceKnowledge, lease, knowledgeDecision: 'stage-native-knowledge-cold',
            async verify(seal, recoveryDigest, target) {
                if (!current() || digest !== recoveryDigest || seal.id !== lease.id || seal.generation !== lease.generation) return false;
                const before = await readJournal(), record = before.pending;
                if (!before.ok || record?.kind !== 'selection' || record.id !== seal.id || record.targetPath !== seal.destinationRoot
                    || record.sourcePath !== seal.sourceRoot || record.targetFingerprint !== seal.targetFingerprint
                    || await digestWire(record.wire) !== seal.sourceDigest) return false;
                const targetWire = JSON.stringify(target);
                const exact = observed => classify(record,observed) === 'target-reviewed'
                    && observed.token === seal.generation && JSON.stringify(observed.state) === targetWire;
                const a = await readAuthority(), b = await readAuthority(), after = await readJournal();
                return after.ok && samePending(after.pending, record) && exact(a) && exact(b) && current();
            }
        });
        return result.ok && current() && (advanceKnowledge ? result.knowledgeStaged === true : result.coreState === 'destination-core-staged') ? result : result.ok ? held : result;
    }

    const detachedFolderKey = 'eveV22BookmarkFolders';
    // Hold projection scope, not a writer capability. Both stage and cold evidence use it.
    function supportedDetachedCoreStage(changed, before, after, wire) {
        if (changed.every(key => ['eveV22Data','eveLibraryData','eveLibraryConnections'].includes(key))) return true;
        if (changed.length !== 1 || changed[0] !== detachedFolderKey) return false;
        const record = value => value !== null && typeof value === 'object' && !Array.isArray(value);
        const fields = (value, expected) => record(value) && Object.keys(value).sort().join(',') === expected;
        const name = value => typeof value === 'string' && value !== '' && value === value.trim();
        const canonicalTree = tree => fields(tree,'nodes,settings') && Array.isArray(tree.nodes)
            && fields(tree.settings,'clickBehaviorMode') && typeof tree.settings.clickBehaviorMode === 'string'
            && new Set(tree.nodes.map(node => node?.id)).size === tree.nodes.length
            && tree.nodes.every(node => fields(node,'clickBehaviorMode,createdAt,id,name,order,parentId,taskMode,updatedAt')
                && name(node.id) && name(node.name) && Number.isSafeInteger(node.order)
                && (node.parentId === null || name(node.parentId))
                && ['clickBehaviorMode','createdAt','taskMode','updatedAt'].every(key => typeof node[key] === 'string'));
        const a = before[detachedFolderKey], b = after[detachedFolderKey];
        if (!record(a) || !record(b) || wire(Object.keys(a).sort()) !== wire(Object.keys(b).sort())) return false;
        const scopes = Object.keys(a).filter(key => wire(a[key]) !== wire(b[key]));
        if (scopes.length !== 1) return false;
        const [scope] = scopes, cut = scope.indexOf('::'), workspace = scope.slice(0,cut), card = scope.slice(cut+2);
        const source = a[scope], target = b[scope], library = before.eveLibraryData, roots = before.eveV22Config?.workspaces;
        if (cut < 1 || scope.lastIndexOf('::') !== cut || !name(workspace) || !name(card) || !record(library)
            || !Object.hasOwn(library,scope) || !Array.isArray(library[scope]?.entries) || !Array.isArray(roots)
            || !canonicalTree(source) || !canonicalTree(target) || source.nodes.length !== target.nodes.length
            || wire(source.settings) !== wire(target.settings)) return false;
        const pending = [...roots], seen = new Set();
        while (pending.length) {
            const row = pending.pop();
            if (!name(row?.id) || seen.has(row.id) || (row.subTabs !== undefined && !Array.isArray(row.subTabs))) return false;
            seen.add(row.id); for (const child of row.subTabs || []) pending.push(child);
        }
        if (!seen.has(workspace)) return false;
        let renamed = 0;
        return source.nodes.every((node,i) => {
            const next = target.nodes[i];
            if (node.name !== next.name) renamed++;
            return wire({...node,name:next.name}) === wire(next);
        }) && renamed === 1;
    }
    // Cold readback only; never hydrate, resume, roll back, or exclude older raw clients.
    async function inspectDetachedCoreStage(id) {
        const held = reason => ({ok:false,reason,writeAuthorized:false,settlementAuthorized:false,rollbackAuthorized:false});
        const db = window.IDBStore, sync = ns._modularSync, store = ns.Store, runtime = window.EveStorageRuntime;
        const keys = runtime?.reviewedOwnerKeys, wire = runtime?.ownerWire, request = sync?.requestJson, owner = ns._nativeReservation;
        const journal = 'eve.modular.transaction.pending.v1', slot = 'eve.modular.selection.core.v1', scopeOwner = ns._detachedCardIntent;
        const blockers = ['prepare','knowledge','audio','terminal','admission'].map(k=>'eve.modular.selection.'+k+'.v1');
        const history = window.EveIndexedDbSelectionPromotion?.admissionHistoryRange?.();
        const current = () => window.IDBStore === db && window.EveStorageRuntime === runtime && ns._modularSync === sync
            && ns.Store === store && sync.requestJson === request && ns._nativeReservation === owner && ns._detachedCardIntent === scopeOwner
            && owner?.supportedDetachedCoreStage === supportedDetachedCoreStage;
        const boundariesClear = async () => (await Promise.all([...blockers,history].map(key=>db.hasKey(key)))).every(present=>present===false);
        try {
            if (!/^[a-f0-9]{32}$/.test(id ?? '') || typeof wire !== 'function' || keys?.length !== 7 || !history || !await boundariesClear())
                return held('detached-stage-other-boundary-held');
            const snapshot = await db.readSelectionCoreSnapshot(), record = snapshot?.[journal]?.value, stage = snapshot?.[slot]?.value;
            if (record?.schema !== 1 || Object.keys(record).length !== 6 || record.kind !== 'restore-prepared'
                || record.id !== id || !record.detached || stage?.schema !== 1
                || Object.keys(stage).length !== 6
                || stage.kind !== 'native-detached-core-staged' || stage.id !== id || stage.expected !== record.expected
                || !sync.validateDetachedRestoreBinding(record.detached) || wire(stage.detached) !== wire(record.detached)
                || !await sync.verifyDetachedRestoreWire(record)) return held('detached-stage-proof-held');
            const proof = record.detached, changed = proof.changedKeys;
            if (wire(Object.keys(stage.predecessor).sort()) !== wire(changed)
                || keys.some(key=>snapshot['core_'+key]?.present!==true)) return held('detached-stage-extent-held');
            const physical = Object.fromEntries(keys.map(key=>[key,snapshot['core_'+key].value]));
            const predecessor = {...physical,...stage.predecessor};
            const target = JSON.parse(record.wire), audio = predecessor.eveV22Config.audioflix;
            const projected = store.previewReviewedNativeCoreProjection(target,audio,predecessor);
            const digest = async value => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',
                new TextEncoder().encode(wire(value)))), n=>n.toString(16).padStart(2,'0')).join('');
            if (!projected || !supportedDetachedCoreStage(changed,predecessor,projected,wire)
                || (proof.scope !== undefined && !scopeOwner?.verifyPhysicalCardIntent(proof.scope,predecessor,projected,changed,wire))) return held('detached-stage-extent-held');
            if (await digest(predecessor)!==proof.predecessorProjectionSha256 || await digest(projected)!==proof.projectionSha256
                || wire(projected)!==wire(physical) || wire(keys.filter(key=>wire(predecessor[key])!==wire(physical[key])).sort())!==wire(changed))
                return held('detached-stage-physical-drift');
            const unchangedLocal = async () => await boundariesClear()
                && wire(await db.readSelectionCoreSnapshot()) === wire(snapshot) && current();
            const load = async () => {
                try {
                    const {ok,payload} = await request('/api/eve-state/modular/load');
                    if (!ok || payload?.ok !== true || payload.status?.protocol !== 'transaction-v3'
                        || !/^v3:[0-9a-f]{64}:(?:absent|[0-9]{1,18}:[0-9a-f]{64})$/.test(payload.status.generation ?? '') || !payload.state) return {authority:'unavailable'};
                    return payload.status.generation === record.expected && await digest(payload.state) === proof.sourceSha256
                        ? {authority:'source-observed',state:payload.state} : {authority:'source-mismatch',generation:payload.status.generation};
                } catch { return {authority:'unavailable'}; }
            };
            const observed = await load(), source = observed.state;
            if (!source) return await unchangedLocal() ? {
                ...held('detached-stage-store-authority-held'), storeAuthority:observed.authority,
                localStage:'retained-predecessors-verified', id, generation:record.expected, observedGeneration:observed.generation ?? null,
                projectionSha256:proof.projectionSha256, predecessorProjectionSha256:proof.predecessorProjectionSha256, changedKeys:changed
            } : held('detached-stage-observation-changed');
            if (proof.scope !== undefined && !scopeOwner?.verifyCardIntent(proof.scope,source,target,changed,wire)) return held('detached-card-scope-held');
            const knowledge = ns.captureKnowledgePersistenceWitness(source.knowledge),
                mirror = window.EveAudioflixRecoveryMirror, hotkeys = window.EveAudioflixHotkeyJournal;
            const hot = hotkeys?.captureDestinationWitness(audio.portHotkeys);
            if (!knowledge || hot == null || !(await mirror?.verifyCombinedPersistence('eveAudioflixFallbackState',audio))?.ok
                || (await load()).authority!=='source-observed' || !await unchangedLocal() || !knowledge.current()
                || hotkeys.captureDestinationWitness(audio.portHotkeys)!==hot || !current()) return held('detached-stage-observation-changed');
            return {ok:true,id,generation:record.expected,kind:'detached-idb-stage-observed',
                changedKeys:changed,writeAuthorized:false,settlementAuthorized:false,rollbackAuthorized:false};
        } catch { return held('detached-stage-observation-unavailable'); }
    }

    function dispatchReviewedNativeAction(options, decision) {
        const preview = ns._modularSync?.previewReviewedSelectionAudioflix;
        const admission = ['inspect-native-terminal-admission','hydrate-native-terminal-held','reserve-native-terminal-admission',
            'reconcile-native-terminal-admission','advance-native-held-admission'].includes(decision);
        const terminal = admission || ['inspect-native-terminal','prepare-native-terminal-hydration'].includes(decision);
        const digest = value => typeof value==='string' && /^[a-f0-9]{64}$/.test(value);
        if (options?.decision !== decision || options.confirmed !== true
            || ((terminal || decision==='promote-native-terminal') && !digest(options.archiveDigest))
            || (admission && !digest(options.hydrationDigest))
            || (decision==='advance-native-held-admission' && !digest(options.admissionPredecessorDigest))
            || !digest(options.recoveryDigest) || typeof preview !== 'function')
            return Promise.resolve({ ok:false, writeAuthorized:false, settlementAuthorized:false });
        return preview(Object.freeze({ ...options }), terminal ? 'native-terminal-inspect' : 'native-audio');
    }

    ns._nativeReservation = Object.freeze({ strictWire, recoverySlot, recoveryLimit, describeMirror, captureReservationRecovery, captureAuthority, inspect, advanceAudio, reconcileColdCore, inspectDetachedCoreStage, supportedDetachedCoreStage, dispatchReviewedNativeAction });
})();
