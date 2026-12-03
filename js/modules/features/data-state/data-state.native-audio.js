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
        stillCurrent,snapshot,readback,authorized,digestWire,describeMirror,wire,heldAudio,authority,payload,journal}) {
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
        if (authority.promote && (!present || authority.archiveDigest !== evidence.evidenceDigest)) return heldAudio('terminal-requires-exact-existing-archive');
        if (present) {
            if (!exact(await db.get(slot),evidence)) return heldAudio('archive-foreign-evidence');
        } else if (!await db.setIf(slot,evidence,() => current(),{insertOnly:true,witnesses,retainSelectionArchive:true}))
            return heldAudio('archive-retention-or-acknowledgement-held');
        if (!await authorized() || !await readback(await snapshot(),true)
            || !exact(await db.get(slot),evidence) || !current()) return heldAudio('archive-readback-held');
        if (authority.promote) {
            const terminal = 'eve.modular.selection.terminal.v1';
            const marker = {schema:1,kind:'native-selection-terminal',id:record.seal.id,epoch:1,
                archiveDigest:evidence.evidenceDigest,coreDigest:await digestWire(wire({...projection,eveV22Config:config}))};
            const inspect = window.EveCoreStorage?.previewReviewedTerminalCore?.bind(window.EveCoreStorage);
            if (!inspect || !current() || !await authorized()) return heldAudio('terminal-authority-held');
            // Preserve the complete archive, including capsule and original journal.
            // The terminal marker is deliberately non-activating: no ordinary writes or startup.
            const committed = await db.setIf(terminal,marker,() => current(),{insertOnly:true,
                witnesses:[...witnesses,{key:slot,accept:actual=>exact(actual,evidence)}],terminalLease:authority.lease});
            if (!committed) return heldAudio('terminal-promotion-not-acknowledged');
            const proof = await inspect(marker);
            if (!proof?.ok || !current() || !await authority.verifyTerminal(journal,payload.targetWire)) return heldAudio('terminal-readback-held');
            for (const row of next.indexed) if (!exact(await describeMirror(row.key,await db.get(row.key)),row)) return heldAudio('terminal-owner-readback-held');
            if (!(await inspect(marker))?.ok || !current()) return heldAudio('terminal-readback-held');
            return {ok:true,terminalPromoted:true,marker,requiresReconciliation:true,writeAuthorized:false,settlementAuthorized:false};
        }
        return {ok:true,archived:true,recoveryDigest:record.recoveryDigest,adoptionDigest:checkpoint.adoptionDigest,
            evidenceDigest:evidence.evidenceDigest,requiresReconciliation:true,writeAuthorized:false,settlementAuthorized:false};
    }

    async function stage({db,record,payload,original,projection,plan,audio,journal,authority,describeMirror,digestWire,held}) {
        const { seal } = record, storage = window.localStorage, guard = window.EveAudioflixStateRecovery;
        const sync = ns._modularSync, lease = authority.lease, leaseCurrent = sync?.isReviewedSelectionLeaseCurrent;
        const decision = authority.promote ? 'promote-native-terminal' : authority.archive ? 'archive-native-selection' : 'stage-native-audio';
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
            stillCurrent,snapshot,readback,authorized,digestWire,describeMirror,wire,heldAudio,authority,payload,journal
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

    // Cold inspection of a promoted terminal. No owner hydration, cleanup or
    // authority grant. Reconstruct the destination from the retained capsule.
    // Admission readiness is a fresh observation, never a persistent grant.
    // Keep all existing fences; do not cancel pending work or discard fallback bytes.
    // Raw live owner values, not a normalized persistence projection. Compare
    // at observation boundaries; not a lock against untracked ABA edits.
    function captureLiveOwnerBytes(wire, limit) {
        const state = window.eveState, lib = window.EveLibrary, library = lib?.State, connections = lib?.ConnectionsCore;
        const readLibrary = library?.getAllLibraries, readConnections = connections?.getAll;
        const read = () => [state.links, state.bookmarkFolders, state.quickPins, state.config,
            window.constellationDetachedChains, state.constellationDetachedChains, readLibrary.call(library),
            connections.connections, readConnections.call(connections), lib.Connections];
        if (!state || typeof readLibrary !== 'function' || typeof readConnections !== 'function') return null;
        const encode = values => wire(values.map(v => v === undefined ? [false] : [true,v]));
        const initial = encode(read());
        if (new TextEncoder().encode(initial).length > limit) return null;
        return () => window.eveState === state && window.EveLibrary === lib && lib.State === library
            && lib.ConnectionsCore === connections && library.getAllLibraries === readLibrary
            && connections.getAll === readConnections && encode(read()) === initial;
    }

    function captureAdmissionQuiet(core, sync) {
        const connections=window.EveLibrary?.ConnectionsCore, capture=connections?.captureTerminalConnectionQuiet;
        const connectionQuiet=capture?.call(connections), epoch=core?._writeEpoch;
        const queue=core?._writeQueue, fallback=core?._memoryFallback, state=sync.state;
        const hold=window.__eveCoreStartupHold;
        const library=window.EveLibrary?.Storage, libraryCapture=library?.captureTerminalLibraryQuiet;
        const pins=window.EveQuickPins?._core, pinsCapture=pins?.captureTerminalPinsQuiet;
        const libraryQuiet=libraryCapture?.call(library), pinsQuiet=pinsCapture?.call(pins);
        const configSequence=typeof _configRequestSequence==='number' ? _configRequestSequence : null;
        const audio=window.EveAudioflixState, captureAudio=audio?.capturePersistenceWitness, checkAudio=audio?.isPersistenceWitnessCurrent;
        const audioQuiet=captureAudio?.call(audio,'terminal-admission');
        const current=()=>!!hold && window.__eveCoreStartupHold===hold && !window.__eveCoreDataLoaded && !window.__eveCoreDataLoading
            && window.EveCoreStorage===core && Number.isSafeInteger(epoch) && core._writeEpoch===epoch
            && !!queue && core._writeQueue===queue && Object.keys(queue).length===0
            && !!fallback && core._memoryFallback===fallback && Object.keys(fallback).length===0
            && typeof _pendingCoreSave!=='undefined' && !_pendingCoreSave
            && typeof _pendingConfigSave!=='undefined' && !_pendingConfigSave
            && configSequence!==null && _configRequestSequence===configSequence
            && window.EveLibrary?.Storage===library && library?.captureTerminalLibraryQuiet===libraryCapture && libraryQuiet?.()===true
            && window.EveQuickPins?._core===pins && pins?.captureTerminalPinsQuiet===pinsCapture && pinsQuiet?.()===true
            && !core._wipeBusy && !core._ownerFlushBusy && typeof _saveDataTimer!=='undefined' && !_saveDataTimer
            && typeof _saveConfigTimer!=='undefined' && !_saveConfigTimer
            && sync.state===state && !state.syncInFlight && !state.syncQueued && !state.applyingRemoteState && !state.mutationTimer
            && window.EveLibrary?.ConnectionsCore===connections && connections?.captureTerminalConnectionQuiet===capture
            && connectionQuiet?.()===true && !!audioQuiet && window.EveAudioflixState===audio
            && audio.capturePersistenceWitness===captureAudio && audio.isPersistenceWitnessCurrent===checkAudio
            && checkAudio?.call(audio,audioQuiet)===true;
        return current() ? current : null;
    }

    // Synchronous held installation. No normal loader, repair, rendering, events or persistence.
    function installHeldOwners(target,lease,wire,sync) {
        const state=window.eveState, lib=window.EveLibrary, audio=window.EveAudioflixState;
        const pins=window.EveQuickPins?._core, hold=window.__eveCoreStartupHold;
        const expected=wire(target), detachedExpected=wire(target.eveV22ConstellationDetached), connectionsExpected=wire(target.eveLibraryConnections);
        const undo=[];
        const install = (owner, method, value) => {
            const rollback=owner?.[method]?.(value,lease);
            if (typeof rollback!=='function') throw Error('owner installation refused');
            undo.push(rollback);
        };
        const assign = (owner,key,value) => {
            const existed=Object.hasOwn(owner,key), old=owner[key];
            undo.push(()=>{ if(existed) owner[key]=old; else delete owner[key]; });
            owner[key]=value;
        };
        try {
            if (!hold || !sync.isReviewedSelectionLeaseCurrent(lease,lease.id,lease.generation)) throw Error('lease held');
            assign(state,'links',target.eveV22Data);
            assign(state,'bookmarkFolders',target.eveV22BookmarkFolders);
            assign(window,'constellationDetachedChains',target.eveV22ConstellationDetached);
            assign(state,'constellationDetachedChains',target.eveV22ConstellationDetached);
            install(pins,'installHeldTerminalPins',target.eveV22QuickPins);
            install(lib.State,'installHeldTerminalLibraries',target.eveLibraryData);
            install(lib.ConnectionsCore,'installHeldTerminalConnections',target.eveLibraryConnections);
            install(audio,'installHeldTerminalConfig',target.eveV22Config);
            const observed={eveV22Data:state.links,eveV22BookmarkFolders:state.bookmarkFolders,eveV22QuickPins:state.quickPins,
                eveV22ConstellationDetached:state.constellationDetachedChains,eveV22Config:state.config,
                eveLibraryData:lib.State.getAllLibraries(),eveLibraryConnections:lib.ConnectionsCore.getAll()};
            if (wire(observed)!==expected || wire(window.constellationDetachedChains)!==detachedExpected
                || wire(lib.Connections)!==connectionsExpected || wire(lib.ConnectionsCore.connections)!==connectionsExpected
                || !audio.capturePersistenceWitness() || window.__eveCoreStartupHold!==hold
                || !captureAdmissionQuiet(window.EveCoreStorage,sync)) throw Error('held owner readback');
            return {ok:true};
        } catch {
            let rollbackFailed=false;
            for (const restore of undo.reverse()) { try { restore(); } catch { rollbackFailed=true; } }
            return {ok:false,reason:rollbackFailed?'terminal-hydration-rollback-unverified':'terminal-hydration-install-held'};
        }
    }

    async function inspectTerminal(options, lease, authority) {
        const held = reason => ({ok:false,reason,writeAuthorized:false,settlementAuthorized:false});
        try {
            const db=window.IDBStore, storage=window.localStorage, sync=ns._modularSync, state=sync.state;
            const epoch=state.localStateEpoch, request=sync.requestJson, leaseCurrent=sync.isReviewedSelectionLeaseCurrent;
            const hydrating=options.decision==='hydrate-native-terminal-held';
            const reserving=options.decision==='reserve-native-terminal-admission';
            const reconciling=options.decision==='reconcile-native-terminal-admission';
            const advancing=options.decision==='advance-native-held-admission';
            const admission=hydrating || reserving || reconciling || advancing || options.decision==='inspect-native-terminal-admission';
            const preparing=admission || options.decision==='prepare-native-terminal-hydration';
            const guard=window.EveAudioflixStateRecovery, hotkeys=window.EveAudioflixHotkeyJournal;
            const recovery=ns._nativeReservation, wire=recovery.strictWire, limit=recovery.recoveryLimit;
            const factory=ns.CaptureModules?.createCaptureCloneHelpers;
            const inspectKnowledge=ns.inspectReviewedKnowledgeProgress || factory?.().inspectReviewedKnowledgeProgress;
            const coreStorage=window.EveCoreStorage, preview=coreStorage?.previewReviewedTerminalCore;
            const quiet=admission ? captureAdmissionQuiet(coreStorage,sync) : null;
            const live=admission && quiet ? captureLiveOwnerBytes(wire,limit) : null;
            if (admission && (!quiet || !live)) return held('terminal-admission-runtime-busy-or-fallback');
            const current=()=> (!admission || quiet()) && ns._modularSync===sync && sync.state===state && state.localStateEpoch===epoch
                && sync.requestJson===request && sync.isReviewedSelectionLeaseCurrent===leaseCurrent
                && leaseCurrent(lease,options.id,options.generation)===true && lease.decision===options.decision
                && (preparing || lease.decision==='inspect-native-terminal')
                && window.IDBStore===db && db.isAvailable() && window.localStorage===storage
                && window.EveAudioflixStateRecovery===guard && window.EveAudioflixHotkeyJournal===hotkeys
                && ns._nativeReservation===recovery && ns.CaptureModules?.createCaptureCloneHelpers===factory
                && (!ns.inspectReviewedKnowledgeProgress || ns.inspectReviewedKnowledgeProgress===inspectKnowledge)
                && window.EveCoreStorage===coreStorage && coreStorage.previewReviewedTerminalCore===preview;
            const digest=async text=>Array.from(new Uint8Array(await window.crypto.subtle.digest('SHA-256',new TextEncoder().encode(text))),v=>v.toString(16).padStart(2,'0')).join('');
            const exact=(a,b)=>wire(a)===wire(b), slot='eve.modular.selection.terminal.v1';
            const archiveKey='eve.modular.transaction.archive.v1.'+options.id;
            const marker=await db.get(slot);
            if (!current() || marker?.id!==options.id || marker.epoch!==1 || marker.archiveDigest!==options.archiveDigest
                || typeof preview!=='function' || typeof inspectKnowledge!=='function') return held('terminal-identity-held');
            const proof=await preview.call(coreStorage,marker), archive=await db.get(archiveKey);
            if (!proof?.ok || !archive || archive.evidenceDigest!==marker.archiveDigest) return held('terminal-core-held');
            const {evidenceDigest,...body}=archive, rec=archive.capsule, seal=rec?.seal;
            if (await digest(wire(body))!==evidenceDigest || archive.pendingRetained!==true
                || rec?.schema!==2 || rec.kind!=='native-selection-prepared' || seal?.id!==options.id
                || seal.generation!==options.generation || rec.recoveryDigest!==options.recoveryDigest
                || !exact(seal,archive.seal) || typeof rec.recoveryWire!=='string'
                || new TextEncoder().encode(rec.recoveryWire).length>limit) return held('terminal-capsule-held');
            const payload=JSON.parse(rec.recoveryWire), journal=JSON.parse(payload.journalWire);
            const original=JSON.parse(payload.coreWire), projection=JSON.parse(payload.projectionWire);
            const plan=JSON.parse(payload.knowledgeWire), audio=JSON.parse(payload.audioWire);
            if (wire(payload)!==rec.recoveryWire
                || await digest(rec.recoveryWire)!==rec.recoveryDigest || !exact(journal,archive.journal)
                || journal.id!==seal.id || journal.kind!=='selection' || journal.schema!==1
                || journal.sourcePath!==seal.sourceRoot || journal.targetPath!==seal.destinationRoot
                || journal.targetFingerprint!==seal.targetFingerprint || await digest(journal.wire)!==seal.sourceDigest
                || await digest(payload.targetWire)!==seal.targetDigest || await digest(payload.coreWire)!==rec.sourceCoreDigest
                || await digest(payload.projectionWire)!==rec.projectionDigest || await digest(payload.knowledgeWire)!==rec.knowledgePlanDigest
                || !sync.getStore()?.isReviewedSelectionShape?.(JSON.parse(payload.targetWire))
                || Object.keys(original).length!==7 || !exact(Object.keys(original).sort(),Object.keys(projection).sort())
                || !exact(projection.eveV22Config.audioflix,audio) || !Array.isArray(plan.before) || !Array.isArray(plan.after)
                || rec.sourceKeysVerified!==12+plan.before.length || payload.legacy?.length!==3 || payload.indexed?.length!==2)
                return held('terminal-capsule-digest-held');
            const legacyKeys=['eveAudioflixFallbackState','eveAudioflixFallbackState'+guard.STRUCTURE_SUFFIX,'eveAudioflixHotkeyAssignmentsV1'];
            if (!payload.legacy.every((row,i)=>Array.isArray(row)&&row.length===2&&row[0]===legacyKeys[i]&&typeof row[1]==='string')
                || !payload.indexed.every((row,i)=>row.key===('audioflix-recovery-v1:'+legacyKeys[0]+(i?':structure':''))&&row.format===1
                    &&typeof row.text==='string'&&new TextEncoder().encode(row.text).length===row.size)) return held('terminal-recovery-shape-held');
            const next=planAdoption(original,audio,payload,guard,hotkeys,limit,wire);
            if (!next) return held('terminal-audio-plan-held');
            const config={...projection.eveV22Config,audioflix:next.adopted}, core={...projection,eveV22Config:config};
            const stageCore={schema:1,kind:'native-core-staged',id:seal.id,recoveryDigest:rec.recoveryDigest,projectionDigest:rec.projectionDigest};
            const stageKnowledge={schema:1,kind:'native-knowledge-started',id:seal.id,recoveryDigest:rec.recoveryDigest,knowledgePlanDigest:rec.knowledgePlanDigest,projectionDigest:rec.projectionDigest};
            const stageAudio={schema:1,kind:'native-audio-core-staged',id:seal.id,generation:seal.generation,
                recoveryDigest:rec.recoveryDigest,projectionDigest:rec.projectionDigest,localRevision:next.localRevision,updatedAt:next.updatedAt,
                savedAt:next.savedAt,adoptionDigest:await digest(wire({config,legacy:next.legacy,indexed:next.indexed}))};
            if (!exact(core,proof.core) || !exact(stageCore,archive.core) || !exact(stageKnowledge,archive.knowledge)
                || !exact(stageAudio,archive.audio) || await digest(wire(core))!==marker.coreDigest) return held('terminal-projection-held');
            const aliases=captureCoreAliases(storage,core,exact), knowledge=inspectKnowledge(plan);
            if (!aliases || await digest(wire(aliases.rows))!==archive.aliasesDigest || !knowledge?.progress?.destinationExact)
                return held('terminal-local-owners-held');
            const local=()=>current() && aliases.current() && knowledge.current() && legacyKeys.every((k,i)=>storage.getItem(k)===next.legacy[i]);
            const snapshot=()=>db.readSelectionCoreSnapshot({terminalId:seal.id,includeKnowledge:true,includeAudio:true,includeMirrors:true});
            const verify=async view=>{
                if (!view || !local()) return false;
                const matches=(k,v)=>view[k]?.present===true&&exact(view[k].value,v);
                if (!matches(slot,marker)||!matches(archiveKey,archive)||!matches(journalSlot,{schema:1,kind:'clear',id:seal.id})
                    || [recovery.recoverySlot,coreSlot,knowledgeSlot,audioSlot].some(k=>view[k]?.present!==false)
                    || !Object.entries(core).every(([k,v])=>matches('core_'+k,v))) return false;
                for (const row of next.indexed) {
                    const v=view[row.key]?.value;
                    if (view[row.key]?.present!==true || !exact(await recovery.describeMirror(row.key,v),row)) return false;
                }
                return local();
            };
            // A detached immutable wire is a hydration input, never a reusable admission ticket.
            const hydrationWire=preparing ? wire({schema:1,kind:'native-terminal-hydration-plan',id:seal.id,epoch:marker.epoch,
                generation:seal.generation,archiveDigest:evidenceDigest,recoveryDigest:rec.recoveryDigest,
                coreDigest:marker.coreDigest,core,knowledge:plan.after,aliases:aliases.rows,
                audioLegacyKeys:legacyKeys,audioMirrorKeys:next.indexed.map(row=>row.key)}) : null;
            const hydrationDigest=preparing ? await digest(hydrationWire) : null;
            if (admission && hydrationDigest!==options.hydrationDigest) return held('terminal-admission-plan-digest-held');
            if (!await verify(await snapshot())) return held('terminal-owner-bytes-held');
            if (admission && !live()) return held('terminal-live-owner-drift-held');
            if (!await authority(journal,payload.targetWire) || !local()) return held('terminal-backend-held');
            if (!await verify(await snapshot())) return held('terminal-owner-readback-held');
            if (admission && !live()) return held('terminal-live-owner-drift-held');
            if (reserving || reconciling || advancing) {
                const helper=window.EveIndexedDbSelectionPromotion;
                const admissionSlot='eve.modular.selection.admission.v1';
                const existing=(reconciling || advancing) ? await db.get(admissionSlot) : null;
                const predecessor=advancing ? await helper?.heldAdmissionDigest(existing) : existing?.predecessorDigest;
                if (advancing && (!predecessor || predecessor!==options.admissionPredecessorDigest))
                    return held('terminal-admission-predecessor-held');
                const schema=advancing ? 2 : reconciling ? existing?.schema : 1;
                const record=Object.freeze({schema,kind:'native-terminal-admission-reserved',id:seal.id,
                    epoch:advancing ? existing.epoch+1 : reconciling ? existing?.epoch : marker.epoch+1,
                    backendGeneration:seal.generation,archiveDigest:evidenceDigest,coreDigest:marker.coreDigest,
                    hydrationDigest,recoveryDigest:rec.recoveryDigest,nonce:reconciling?existing?.nonce:window.crypto.randomUUID(),
                    ...(schema===2?{predecessorDigest:predecessor}:{})});
                if (reconciling && (!existing || !exact(existing,record))) return held('terminal-admission-reconciliation-identity-held');
                const admissionDigest=await helper?.heldAdmissionDigest(record);
                const stillCurrent=()=>local() && live() && window.EveIndexedDbSelectionPromotion===helper;
                if (!admissionDigest || !stillCurrent() || !await helper?.reserveHeldAdmission(record,lease,verify,stillCurrent)
                    || !stillCurrent() || !exact(await db.get(admissionSlot),record)
                    || !await authority(journal,payload.targetWire) || !await verify(await snapshot())
                    || !exact(await db.get(admissionSlot),record) || !stillCurrent()) return held('terminal-admission-reservation-held');
                return {ok:true,admissionReserved:true,admissionReconciled:reconciling,admissionAdvanced:advancing,
                    evidenceOnly:reconciling,id:seal.id,epoch:record.epoch,hydrationDigest,admissionDigest,
                    startupAuthorized:false,writeAuthorized:false,settlementAuthorized:false,requiresReconciliation:true};
            }
            if (hydrating) {
                if (!local() || !live()) return held('terminal-hydration-witness-held');
                const installed = installHeldOwners(JSON.parse(wire(core)),lease,wire,sync);
                if (!installed.ok) return held(live() && quiet() ? installed.reason : 'terminal-hydration-rollback-unverified');
                return {ok:true,heldOwnersHydrated:true,ownerKeysVerified:7,hydrationDigest,id:seal.id,epoch:marker.epoch,
                    startupAuthorized:false,writeAuthorized:false,settlementAuthorized:false,requiresReconciliation:true};
            }
            return {ok:true,terminalOwnersVerified:true,id:seal.id,epoch:marker.epoch,archiveDigest:evidenceDigest,
                backendGeneration:seal.generation,coreKeysVerified:7,mirrorKeysVerified:2,legacyKeysVerified:3,
                knowledgeKeysVerified:plan.after.length,requiresReconciliation:true,writeAuthorized:false,settlementAuthorized:false,
                ...(admission?{admissionPreflightVerified:true,hydrationDigest,startupAuthorized:false,
                    audioSchedulerQualified:true,liveOwnerBytesStable:true,libraryAndPinsQualified:true,liveHydrationAuthorized:false}:preparing?{hydrationPrepared:true,hydrationWire,hydrationDigest,startupAuthorized:false}: {})};
        } catch { return held('terminal-inspection-unverified'); }
    }

    ns._nativeAudio = Object.freeze({ stage, inspectTerminal });
})();

