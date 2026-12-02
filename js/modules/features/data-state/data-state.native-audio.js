// Resume reviewed AudioFlix adoption while ordinary startup remains held.
(function () {
    const ns = window.EveDataStore = window.EveDataStore || {};
    const journalSlot = 'eve.modular.transaction.pending.v1';
    const coreSlot = 'eve.modular.selection.core.v1';
    const knowledgeSlot = 'eve.modular.selection.knowledge.v1';
    const audioSlot = 'eve.modular.selection.audio.v1';
    const configKey = 'core_eveV22Config';
    const safeNumber = n => Number.isSafeInteger(n) && n >= 0;
    const revision = value => value?.durabilityRevision;
    const updated = value => value?.durabilityUpdatedAt;

    function planAdoption(original, audio, payload, guard, hotkeys, limit, wire) {
        const source = original.eveV22Config.audioflix;
        const sourceParts = [...payload.legacy.slice(0,2).map(([,text]) => JSON.parse(text)),
            ...payload.indexed.map(row => JSON.parse(row.text))];
        const expectedRevision = revision(source), expectedUpdated = updated(source);
        const fullSource = wire(source);
        if (!safeNumber(expectedRevision) || !safeNumber(expectedUpdated) || !safeNumber(revision(audio)) || !safeNumber(updated(audio))
            || sourceParts.some(row => revision(row) !== expectedRevision || updated(row) !== expectedUpdated)
            || wire(sourceParts[0]) !== fullSource || wire(sourceParts[2]) !== fullSource
            || payload.indexed.some(row => row.revision !== expectedRevision || row.updated !== expectedUpdated
                || row.count !== guard.countEntries(source) || row.type !== 'application/json')) return null;
        const localRevision = Math.max(expectedRevision,revision(audio)) + 1;
        const updatedAt = Math.max(expectedUpdated,updated(audio));
        const clockWitnesses = [sourceParts[1].savedAt,sourceParts[3].savedAt,JSON.parse(payload.legacy[2][1]).savedAt];
        if (!safeNumber(localRevision) || !clockWitnesses.every(safeNumber)) return null;
        const savedAt = Math.max(updatedAt,...clockWitnesses);
        const adopted = { ...audio, durabilityRevision:localRevision, durabilityUpdatedAt:updatedAt };
        const topology = guard.captureStructure(adopted,savedAt);
        const full = JSON.stringify(adopted);
        const packed = guard.encodeLegacyStructure(topology);
        const assignments = hotkeys.planDestinationWrite(adopted.portHotkeys,savedAt);
        if (typeof assignments !== 'string') return null;
        const legacy = [full,packed,assignments];
        const bodies = [full,JSON.stringify(topology)];
        if ([...legacy,...bodies].reduce((size,text) => size + new TextEncoder().encode(text).length,0)>limit) return null;
        const indexed = bodies.map((text,i) => ({ key: payload.indexed[i].key, format:1, revision:localRevision,
            updated:updatedAt, count:guard.countEntries(adopted), type:'application/json',
            size:new TextEncoder().encode(text).length, text }));
        return { adopted, localRevision, updatedAt, savedAt, legacy, indexed };
    }

    function progress(storage, source, target) {
        let prefix = 0, seenSource = false;
        for (let i = 0; i < source.length; i++) {
            const value = storage.getItem(source[i][0]);
            if (value === target[i] && value !== source[i][1]) {
                if (seenSource) return null;
                prefix += 1;
            } else if (value === source[i][1]) {
                if (value !== target[i]) seenSource = true;
            } else return null;
        }
        return { prefix, complete:!seenSource };
    }

    // Current startup still observes these core aliases before or during native
    // hydration. Archive only if each is absent or agrees with the destination.
    function captureCoreAliases(storage, projection, exact) {
        const rows = Object.entries(projection).map(([key,value]) => [key,value,storage.getItem(key)]);
        if (rows.some(([,value,raw]) => raw !== null && !exact(JSON.parse(raw),value))) return null;
        return { rows:rows.map(([key,,raw]) => [key,raw]),
            current:() => rows.every(([key,,raw]) => storage.getItem(key) === raw) };
    }

    async function archiveSelection({db,record,fixed,config,checkpoint,next,projection,storage,exact,legacyProgress,
        stillCurrent,snapshot,readback,authorized,digestWire,describeMirror,wire,heldAudio}) {
        if (!legacyProgress()?.complete) return heldAudio('archive-requires-exact-legacy');
        const aliases = captureCoreAliases(storage,{...projection,eveV22Config:config},exact);
        if (!aliases) return heldAudio('archive-core-alias-conflict');
        const current = () => stillCurrent() && aliases.current() && legacyProgress()?.complete === true;
        const slot = 'eve.modular.transaction.archive.v1.' + record.seal.id;
        const values = { ...fixed,[configKey]:config,[audioSlot]:checkpoint };
        const evidence = { schema:1, kind:'native-selection-archived', id:record.seal.id,
            seal:record.seal, capsule:record, journal:fixed[journalSlot], core:fixed[coreSlot],
            knowledge:fixed[knowledgeSlot], audio:checkpoint,
            aliasesDigest:await digestWire(wire(aliases.rows)), pendingRetained:true };
        evidence.evidenceDigest = await digestWire(wire(evidence));
        const witnesses = Object.entries(values).map(([key,value]) => ({key,accept:actual => exact(actual,value)}));
        for (const row of next.indexed) witnesses.push({ key:row.key,accept:() => true,
            acceptExactBlob:async value => exact(await describeMirror(row.key,value),row) });
        const present = await db.hasKey(slot);
        if (!current() || present === null) return heldAudio('archive-owner-witness-held');
        if (present) {
            if (!exact(await db.get(slot),evidence)) return heldAudio('archive-foreign-evidence');
        } else if (!await db.setIf(slot,evidence,() => current(),{insertOnly:true,witnesses,retainSelectionArchive:true}))
            return heldAudio('archive-retention-or-acknowledgement-held');
        if (!await authorized() || !await readback(await snapshot(),true)
            || !exact(await db.get(slot),evidence) || !current()) return heldAudio('archive-readback-held');
        return {ok:true,archived:true,recoveryDigest:record.recoveryDigest,adoptionDigest:checkpoint.adoptionDigest,
            evidenceDigest:evidence.evidenceDigest,requiresReconciliation:true,writeAuthorized:false,settlementAuthorized:false};
    }

    async function stage({db,record,payload,original,projection,plan,audio,journal,authority,describeMirror,digestWire,held}) {
        const { seal } = record, storage = window.localStorage, guard = window.EveAudioflixStateRecovery;
        const sync = ns._modularSync, lease = authority.lease, leaseCurrent = sync?.isReviewedSelectionLeaseCurrent;
        const decision = authority.archive ? 'archive-native-selection' : 'stage-native-audio';
        const hotkeys = window.EveAudioflixHotkeyJournal, mirror = window.EveAudioflixRecoveryMirror;
        const inspectKnowledge = ns.inspectReviewedKnowledgeProgress, { strictWire:wire, recoveryLimit, recoverySlot } = ns._nativeReservation;
        const heldAudio = reason => ({ ...held(reason),requiresReconciliation:true });
        const current = () => lease?.decision === decision && lease.recoveryDigest === record.recoveryDigest
            && ns._modularSync === sync && sync?.isReviewedSelectionLeaseCurrent === leaseCurrent
            && leaseCurrent?.(lease,seal.id,seal.generation) === true
            && authority.current() && window.IDBStore === db && db.isAvailable()
            && storage === window.localStorage && guard === window.EveAudioflixStateRecovery
            && hotkeys === window.EveAudioflixHotkeyJournal && mirror === window.EveAudioflixRecoveryMirror
            && inspectKnowledge === ns.inspectReviewedKnowledgeProgress && !!window.__eveCoreStartupHold;
        if (!current() || !db.readSelectionCoreSnapshot || !guard?.encodeLegacyStructure
            || !hotkeys?.planDestinationWrite || typeof inspectKnowledge !== 'function') return heldAudio('audio-owners-unavailable');
        const knowledge = inspectKnowledge(plan);
        if (!knowledge?.progress?.destinationExact || !knowledge.current()) return heldAudio('audio-requires-exact-knowledge');
        const exact = (a,b) => { try { return wire(a) === wire(b); } catch { return false; } };
        const next = planAdoption(original,audio,payload,guard,hotkeys,recoveryLimit,wire);
        if (!next || !current()) return heldAudio('audio-generation-held');
        const config = { ...projection.eveV22Config, audioflix:next.adopted };
        const checkpoint = { schema:1, kind:'native-audio-core-staged', id:seal.id, generation:seal.generation,
            recoveryDigest:record.recoveryDigest, projectionDigest:record.projectionDigest, localRevision:next.localRevision,
            updatedAt:next.updatedAt, savedAt:next.savedAt,
            adoptionDigest:await digestWire(wire({config,legacy:next.legacy,indexed:next.indexed})) };
        const fixed = {
            [journalSlot]: journal, [recoverySlot]:record,
            [coreSlot]: {schema:1,kind:'native-core-staged',id:seal.id,recoveryDigest:record.recoveryDigest,projectionDigest:record.projectionDigest},
            [knowledgeSlot]: {schema:1,kind:'native-knowledge-started',id:seal.id,recoveryDigest:record.recoveryDigest,
                knowledgePlanDigest:record.knowledgePlanDigest,projectionDigest:record.projectionDigest},
            ...Object.fromEntries(Object.entries(projection).filter(([key]) => key !== 'eveV22Config').map(([key,value]) => ['core_'+key,value]))
        };
        const snapshot = () => db.readSelectionCoreSnapshot({includeMirrors:true,includeKnowledge:true,includeAudio:true});
        const legacyProgress = () => progress(storage,payload.legacy,next.legacy);
        const authorized = () => authority.verify(seal,record.recoveryDigest,payload.targetWire);
        const stillCurrent = () => current() && knowledge.current();
        const readback = async (view, staged) => {
            if (!view || !stillCurrent() || !Object.entries(fixed).every(([key,value]) =>
                view[key]?.present === true && exact(view[key].value,value))
                || view[configKey]?.present !== true || !exact(view[configKey].value,staged ? config : projection.eveV22Config)
                || (staged ? view[audioSlot]?.present !== true || !exact(view[audioSlot].value,checkpoint)
                    : view[audioSlot]?.present !== false)) return false;
            for (const row of staged ? next.indexed : payload.indexed) {
                if (view[row.key]?.present !== true || !exact(await describeMirror(row.key,view[row.key].value),row)) return false;
            }
            return stillCurrent();
        };

        if (!await authorized() || !stillCurrent()) return heldAudio('audio-backend-held');
        const observed = await snapshot(), staged = observed?.[audioSlot]?.present === true;
        if (!await readback(observed,staged) || !legacyProgress()) return heldAudio('audio-owner-witness-held');
        if (authority.archive) return staged ? await archiveSelection({
            db,record,fixed,config,checkpoint,next,projection,storage,exact,legacyProgress,
            stillCurrent,snapshot,readback,authorized,digestWire,describeMirror,wire,heldAudio
        }) : heldAudio('archive-requires-staged-audio');
        if (!staged) {
            const witnesses = Object.entries(fixed).map(([key,value]) => ({key,accept:actual => exact(actual,value)}));
            const companions = next.indexed.map(({key,text,type,size,...meta}, i) => ({
                key, value:{...meta,body:new Blob([text],{type})}, accept:() => true,
                acceptExactBlob: async actual => exact(await describeMirror(key,actual),payload.indexed[i])
            }));
            companions.push({key:configKey,value:config,accept:actual => exact(actual,projection.eveV22Config)});
            if (!await db.setIf(audioSlot,checkpoint,() => stillCurrent() && legacyProgress()?.prefix === 0,
                {insertOnly:true,witnesses,companions})) return heldAudio('audio-checkpoint-not-acknowledged');
        }
        if (!await authorized() || !await readback(await snapshot(),true)) return heldAudio('audio-checkpoint-readback-held');
        for (let i=0; i<payload.legacy.length; i++) {
            const [key,source] = payload.legacy[i], target = next.legacy[i], old = storage.getItem(key);
            if (old === target) continue;
            if (!stillCurrent() || old !== source || !legacyProgress()) return heldAudio('audio-legacy-drift');
            storage.setItem(key,target);
            if (storage.getItem(key) !== target) return heldAudio('audio-legacy-readback-held');
        }
        if (!legacyProgress()?.complete || !await authorized() || !await readback(await snapshot(),true) || !legacyProgress()?.complete)
            return heldAudio('audio-verification-held');
        return { ok:true, audioStaged:true, requiresReconciliation:true, writeAuthorized:false, settlementAuthorized:false,
            adoptionDigest:checkpoint.adoptionDigest, recoveryDigest:record.recoveryDigest, localRevision:next.localRevision,
            durabilityUpdatedAt:next.updatedAt, savedAt:next.savedAt, backendGeneration:seal.generation,
            mirrorKeysVerified:2, legacyKeysVerified:3 };
    }

    ns._nativeAudio = Object.freeze({ stage });
})();

