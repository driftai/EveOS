(() => {
 const journalKey='eve.modular.transaction.pending.v1', prepareKey='eve.modular.selection.prepare.v1', coreKey='eve.modular.selection.core.v1';
 const audioKey='eveAudioflixFallbackState', hotkeyKey='eveAudioflixHotkeyAssignmentsV1', mirrorKey='audioflix-recovery-v1:'+audioKey;
 const canonical=v=>Array.isArray(v)?v.map(canonical):v&&typeof v==='object'?Object.fromEntries(Object.keys(v).sort().map(k=>[k,canonical(v[k])])):v;
 const wire=v=>JSON.stringify(canonical(v));
 const hash=async v=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(v))),n=>n.toString(16).padStart(2,'0')).join('');
 const audioRecords=async db=>{
  const recovery=window.EveAudioflixStateRecovery;
  const local=[audioKey,audioKey+recovery.STRUCTURE_SUFFIX,hotkeyKey].map(key=>[key,localStorage.getItem(key)]);
  const indexed=[];
  for(const key of [mirrorKey,mirrorKey+':structure']){
   const {body,...meta}=await db.get(key);
   indexed.push({key,...meta,type:body.type,size:body.size,text:await body.text()});
  }
  return {legacy:local,indexed};
 };
 window.runProbe=async () => {
  const ns=window.EveDataStore._modularSync, store=window.EveDataStore.Store, audio=window.EveAudioflixState, db=window.IDBStore, core=window.EveCoreStorage;
  const request=ns.requestJson, rows=[], findings=[], requests=[];
  const check=(name,v)=>{rows.push({name,pass:!!v});if(!v)throw Error(name);};
  const load=async()=> (await ns.requestJson('/api/eve-state/modular/load')).payload;
  let drift='', intervened=false;
  ns.withOperationMonitor=async work=>work();
  ns.requestJson=async (url,opts)=>{
   const out=await request(url,opts);
   requests.push({url,method:opts?.method||'GET',status:out.status});
   if(!intervened&&(drift==='before'&&url.endsWith('/path')||drift==='after'&&url.endsWith('/selection-commit')&&out.ok&&out.payload?.selected)){
    intervened=true;
    const envelope=JSON.parse(localStorage.getItem(hotkeyKey));
    localStorage.setItem(hotkeyKey,JSON.stringify({...envelope,savedAt:envelope.savedAt+1}));
   }
   return out;
  };
  const commits=()=>requests.filter(x=>x.url.endsWith('/selection-commit')).length;

  try {
   window.seedStoreFixture();
   window.quickPins=[];
   const library=window.EveLibrary, projectedLibrary=library.Storage.previewReviewedLibraryPersistence(library.State.getAllLibraries(),window.config);
   if(!projectedLibrary)throw Error('fixture Library canonicalization failed');
   library.State.setAllLibraries(projectedLibrary.persistence);
   audio.ensure();
   audio.setItemHotkey('music','m1','ctrl+1');
   const targetFlush=await audio.flush('fixture-native-target');
   check('native-audio-owner-initialized',audio.ready&&targetFlush.mirrorWritten&&!!audio.capturePersistenceWitness());
   check('native-target-saved',(await ns.contextSyncApi.syncNow()).ok);
   const snapshot=await ns.backupLayer({mode:'exact-snapshot-v1',layer:'store',destinationPath:window.snapshotPaths.good});
   window.config.marker='native-source-newer';
   localStorage.setItem('test_wikiEntries',JSON.stringify([{id:'source-only'}]));
   localStorage.setItem('sourceonly_wikiEntries',JSON.stringify([{id:'source-cleanup'}]));
   audio.setItemHotkey('music','m1','ctrl+2');
   const sourceFlush=await audio.flush('fixture-native-source');
   const written=await window.EveAudioflixRecoveryMirror.write(audioKey,audio.durableSnapshot());
   if(!written.written)throw Error('ordinary IndexedDB owner refused: '+written.reason);
   ns.invalidateLocalStateHash();
   check('native-source-saved',snapshot.ok&&sourceFlush.mirrorWritten&&(await ns.contextSyncApi.syncNow()).ok);
   const source=(await load()), local=core.captureOwnerPersistence(), sourceAudio=await audioRecords(db);
   const combined=await store.captureReviewedAudioflixSource()?.verify();
   if(!combined)throw Error('combined source absent: '+JSON.stringify({idle:!!audio.capturePersistenceWitness(),indexed:(await window.EveAudioflixRecoveryMirror.verifyIndexedPersistence(audioKey,window.config.audioflix)).ok,legacy:window.EveAudioflixRecoveryMirror.verifyLegacyPersistence(audioKey,window.config.audioflix).ok,hotkey:!!window.EveAudioflixHotkeyJournal.captureDestinationWitness(window.config.audioflix.portHotkeys)}));
   const ownerFlush=await core.flushOwnerPersistence(local), ownerProof=await store.verifyReviewedStorePersistence(local,source.state.knowledge);
   if(!ownerFlush.ok||!ownerProof.ok)throw Error('source Core/Library held: '+JSON.stringify({ownerFlush,ownerProof,changed:Object.keys(local).filter(k=>wire(local[k])!==wire(core.captureOwnerPersistence()?.[k]))}));
   check('native-source-durable',ownerFlush.ok&&ownerProof.ok
    &&sourceAudio.legacy.every(([,value])=>typeof value==='string')&&sourceAudio.indexed.length===2);
   const review=await ns.reviewStoreSelection(window.snapshotPaths.good);
   if(!review.ok)throw Error('warm reviewed target unavailable: '+JSON.stringify(review));
   check('native-legacy-zero-write',!(await ns.commitReviewedStoreSelection(review,true)).ok&&commits()===0&&!(await db.get(journalKey))?.wire);
   const hotkeys=localStorage.getItem(hotkeyKey);
   drift='before';intervened=false;
   const pre=await ns.commitReviewedNativeStoreSelection(review,true);
   drift='';localStorage.setItem(hotkeyKey,hotkeys);
   check('native-prepost-drift-zero-write',intervened&&!pre.ok&&commits()===0&&!(await db.get(journalKey))?.wire&&(await load()).status.generation===source.status.generation);
   drift='after';intervened=false;
   const post=await ns.commitReviewedNativeStoreSelection(review,true);
   drift='';
   const saved=await db.get(journalKey), observed=await ns.inspectReviewedSelection();
   check('native-postpost-drift-held',intervened&&!post.ok&&commits()===1&&saved?.kind==='selection'&&observed.outcome==='target-reviewed'
    &&!(await db.get(prepareKey))&&!(await db.get(coreKey))&&(await db.get('core_eveV22Config')).marker==='native-source-newer');
   localStorage.setItem(hotkeyKey,hotkeys);
   const choice={confirmed:true,id:saved.id,generation:observed.generation};
   check('native-recovered-exact-journal',observed.id===saved.id&&saved.expected===source.status.generation&&saved.targetFingerprint===snapshot.sourceFingerprint
    &&ns.transactionEquivalent(JSON.parse(saved.wire),source.state)&&await store.captureReviewedAudioflixSource()?.verify()&&commits()===1);
   const preview=await store.previewReviewedNativeSelection(choice);
   if(!preview.ok){
    const target=(await load()).state, proposal=store.previewReviewedAudioflix(target);
    const live=core.captureOwnerPersistence(), original=JSON.parse(saved.wire);
    throw Error('preview held: '+JSON.stringify({preview, proposal:!!proposal, projection:!!store.previewReviewedNativeCoreProjection(target,proposal,live),
     sourceAudio:wire(original.audioflix)===wire(live.eveV22Config.audioflix), sourceAudioDiff:Object.keys(live.eveV22Config.audioflix).filter(k=>wire(original.audioflix[k])!==wire(live.eveV22Config.audioflix[k])),
     sourceBookmarks:wire(original.bookmarks)===wire({config:Object.fromEntries(Object.entries(live.eveV22Config).filter(([key])=>key!=='audioflix')),links:live.eveV22Data,folders:live.eveV22BookmarkFolders,pins:live.eveV22QuickPins}),
     sourceLibrary:wire(original.library)===wire({categories:live.eveLibraryData,connections:live.eveLibraryConnections}),
     sourceProof:await store.verifyReviewedStorePersistence(live,original.knowledge)}));
   }
   check('native-preview-readonly',preview.ok&&preview.previewOnly&&preview.writeAuthorized===false&&preview.settlementAuthorized===false&&!await db.get(prepareKey)&&!await db.get(coreKey));
   const prepared=await store.reserveReviewedNativeSelection({...choice,decision:'reserve-native-transition'});
   const capsule=await db.get(prepareKey);
   check('native-reservation-exact',prepared.ok&&prepared.prepared&&capsule?.seal?.id===saved.id&&await hash(capsule.recoveryWire)===prepared.recoveryDigest
    &&wire(JSON.parse(capsule.recoveryWire).legacy)===wire(sourceAudio.legacy)&&wire(JSON.parse(capsule.recoveryWire).indexed)===wire(sourceAudio.indexed)&&!await db.get(coreKey));
   const staged=await store.stageReviewedNativeCore({...choice,decision:'stage-native-core',recoveryDigest:prepared.recoveryDigest});
   const marker=await db.get(coreKey), projected=preview.coreProjection;
   const readback=Object.fromEntries(await Promise.all(Object.keys(projected).map(async key=>[key,await db.get('core_'+key)])));
   check('native-core-durable',staged.ok&&staged.coreStaged&&staged.settlementAuthorized===false&&marker?.recoveryDigest===prepared.recoveryDigest
    &&marker.projectionDigest===preview.projectionDigest&&Object.keys(readback).length===7&&wire(readback)===wire(projected)&&wire(await db.get(journalKey))===wire(saved));
   check('native-five-audio-records-preserved',wire(await audioRecords(db))===wire(sourceAudio)&&wire(await db.get(prepareKey))===wire(capsule)
    &&window.config.marker==='native-source-newer'&&commits()===1);
   findings.push({name:'native-warm-held',coreKeys:7,audioRecords:5,selectionPosts:1,sourceFingerprint:source.status.generation.slice(68),targetFingerprint:snapshot.sourceFingerprint,recoveryDigest:prepared.recoveryDigest});
   return {status:'QUALIFIED',rows,findings,requests};
  }catch(e){return {status:'FAIL',rows,findings,requests,error:String(e)};}
  finally{ns.requestJson=request;}
 };
 window.runNativeColdProbe=async evidence=>{
  const ns=window.EveDataStore._modularSync, store=window.EveDataStore.Store, db=window.IDBStore;
  const rows=[], check=(name,v)=>{rows.push({name,pass:!!v});if(!v)throw Error(name);};
  try {
   check('native-cold-owner-not-initialized',Object.keys(window.config).length===0&&!window.EveAudioflixState.capturePersistenceWitness());
   await loadData();
   check('native-cold-startup-held',!!window.__eveCoreStartupHold&&Object.keys(window.config).length===0&&!store.captureReviewedAudioflixSource());
   const snapshot=()=>db.readSelectionCoreSnapshot(), stable=wire(await snapshot());
   const pending=await ns.inspectReviewedSelection();
   const choice={confirmed:true,id:pending.id,generation:pending.generation,decision:'reconcile-native-core-cold',recoveryDigest:evidence.recoveryDigest};
   const ok=await store.reconcileReviewedNativeCore(choice);
   const wrong=await store.reconcileReviewedNativeCore({...choice,recoveryDigest:'0'.repeat(64)});
   if(!ok.ok||wrong.ok)throw Error('cold bound inspection held: '+JSON.stringify({ok,wrong,startup:window.__eveCoreStartupHold}));
   check('native-cold-durable-inspection',ok.ok&&ok.evidenceOnly&&ok.rootAuthorityVerified===true&&ok.coreState==='destination-core-staged'&&ok.coreKeysVerified===7
    &&ok.mirrorKeysVerified===2&&ok.legacyKeysVerified===3&&ok.recoveryDigest===evidence.recoveryDigest
    &&pending.outcome==='target-reviewed'&&pending.generation.slice(68)===evidence.targetFingerprint&&ok.writeAuthorized===false&&ok.settlementAuthorized===false);
   const raw=localStorage.getItem(hotkeyKey), v=JSON.parse(raw);
   const beforeKnowledge=localStorage.getItem('test_wikiEntries');
   let blocked;
   try{
    localStorage.setItem(hotkeyKey,JSON.stringify({...v,savedAt:v.savedAt+1}));
    blocked=await store.reconcileReviewedNativeCore(choice);
   } finally{ localStorage.setItem(hotkeyKey,raw); }
   check('native-cold-hotkey-drift-held',!blocked.ok&&blocked.writeAuthorized===false&&wire(await snapshot())===stable
    &&localStorage.getItem('test_wikiEntries')===beforeKnowledge&&!await db.get('eve.modular.selection.knowledge.v1')
    &&(await store.reconcileReviewedNativeCore(choice)).ok);
   const earlyAudio=await store.stageReviewedNativeAudio({...choice,decision:'stage-native-audio'});
   check('native-audio-before-knowledge-held',!earlyAudio.ok&&!await db.get('eve.modular.selection.audio.v1')&&wire(await snapshot())===stable);
   const remove=Storage.prototype.removeItem;
   let interrupted=false;
   Storage.prototype.removeItem=function(key){
    if(this===localStorage&&key==='sourceonly_wikiEntries'){interrupted=true;throw Error('fixture interruption after first Knowledge change');}
    return remove.call(this,key);
   };
   let partial;
   try { partial=await store.stageReviewedNativeKnowledge({...choice,decision:'stage-native-knowledge-cold'}); }
   finally { Storage.prototype.removeItem=remove; }
   const started=await db.get('eve.modular.selection.knowledge.v1');
   check('native-cold-knowledge-partial-retained',interrupted&&!partial.ok&&partial.requiresReconciliation&&started?.kind==='native-knowledge-started'
    &&started.recoveryDigest===choice.recoveryDigest&&JSON.parse(localStorage.getItem('test_wikiEntries'))[0].id==='k1'
    &&JSON.parse(localStorage.getItem('sourceonly_wikiEntries'))[0].id==='source-cleanup'&&wire(await snapshot())===stable);
   return {status:'QUALIFIED',rows};
  }catch(e){return {status:'FAIL',rows,error:String(e)};}
 };
 window.runNativeColdResume=async evidence=>{
  const ns=window.EveDataStore._modularSync, store=window.EveDataStore.Store, db=window.IDBStore;
  const rows=[], check=(name,v)=>{rows.push({name,pass:!!v});if(!v)throw Error(name);};
  try {
   await loadData();
   const pending=await ns.inspectReviewedSelection(), started=await db.get('eve.modular.selection.knowledge.v1');
   const choice={confirmed:true,id:pending.id,generation:pending.generation,decision:'stage-native-knowledge-cold',recoveryDigest:evidence.recoveryDigest};
   const slot='sourceonly_wikiEntries', raw=localStorage.getItem(slot), stable=wire(await db.readSelectionCoreSnapshot());
   if(!raw||!started||!window.__eveCoreStartupHold)throw Error('partial state not recovered');
   const foreign=JSON.stringify([{id:'newer-independent-knowledge'}]);
   let held;
   try {
    localStorage.setItem(slot,foreign);
    held=await store.stageReviewedNativeKnowledge(choice);
    check('native-cold-knowledge-foreign-held',!held.ok&&held.writeAuthorized===false&&localStorage.getItem(slot)===foreign
     &&wire(await db.readSelectionCoreSnapshot())===stable&&wire(await db.get('eve.modular.selection.knowledge.v1'))===wire(started));
   } finally {localStorage.setItem(slot,raw);}
   const completed=await store.stageReviewedNativeKnowledge(choice);
   check('native-cold-knowledge-resumed',completed.ok&&completed.knowledgeStaged&&completed.knowledgeProgress.destinationExact
    &&completed.settlementAuthorized===false&&localStorage.getItem(slot)===null&&JSON.parse(localStorage.getItem('test_wikiEntries'))[0].id==='k1'
    &&wire(await db.readSelectionCoreSnapshot())===stable&&wire(await db.get('eve.modular.selection.knowledge.v1'))===wire(started)
    &&!await db.get('eve.modular.selection.audio.v1')&&window.__eveCoreStartupHold&&Object.keys(window.config).length===0);
   const request=ns.requestJson, durable=localStorage.getItem('test_wikiEntries');
   let initialized=false, drift;
   ns.requestJson=async (url,opts)=>{
    const result=await request(url,opts);
    if(!initialized&&url.endsWith('/load')){window.EveAudioflixState.ensure();initialized=true;}
    return result;
   };
   try { drift=await store.stageReviewedNativeKnowledge(choice); }
   finally { ns.requestJson=request; }
   check('native-cold-knowledge-quietness-invalidated',initialized&&!drift.ok&&drift.writeAuthorized===false
    &&localStorage.getItem('test_wikiEntries')===durable&&localStorage.getItem(slot)===null&&wire(await db.readSelectionCoreSnapshot())===stable
    &&wire(await db.get('eve.modular.selection.knowledge.v1'))===wire(started)&&!await db.get('eve.modular.selection.audio.v1'));
   return {status:'QUALIFIED',rows};
  }catch(e){return {status:'FAIL',rows,error:String(e)};}
 };
 window.runNativeAudio=async (evidence,resume)=>{
  const ns=window.EveDataStore._modularSync, store=window.EveDataStore.Store, db=window.IDBStore;
  const rows=[], check=(name,v)=>{rows.push({name,pass:!!v});if(!v)throw Error(name);};
  try{
   await loadData();
   const pending=await ns.inspectReviewedSelection(), capsule=await db.get(prepareKey);
   const choice={confirmed:true,id:pending.id,generation:pending.generation,decision:'stage-native-audio',recoveryDigest:evidence.recoveryDigest};
   const payload=JSON.parse(capsule.recoveryWire), source=payload.legacy, stagedKey='eve.modular.selection.audio.v1';
   const before=await db.get(journalKey), held=window.__eveCoreStartupHold;
   const protectedSame=async()=>wire(await db.get(journalKey))===wire(before)&&wire(await db.get(prepareKey))===wire(capsule)
    &&window.__eveCoreStartupHold===held&&Object.keys(window.config).length===0&&!await db.get('eve.modular.selection.terminal.v1');
   const archiveSlot='eve.modular.transaction.archive.v1.'+choice.id;
   const archive=()=>store.archiveReviewedNativeSelection({...choice,decision:'archive-native-selection'});
   if(!resume){
    const set=Storage.prototype.setItem;let interrupted=false,partial;
    Storage.prototype.setItem=function(key,value){
     if(this===localStorage&&key===source[1][0]){interrupted=true;return;}
     return set.call(this,key,value);
    };
    try{partial=await store.stageReviewedNativeAudio(choice);}finally{Storage.prototype.setItem=set;}
    const stage=await db.get(stagedKey), config=await db.get('core_eveV22Config');
    if(!interrupted)throw Error('audio stage did not reach interruption: '+JSON.stringify(partial));
    const mirrors=await Promise.all(payload.indexed.map(row=>db.get(row.key)));
    check('native-audio-partial-retained',!partial.ok&&partial.requiresReconciliation&&stage?.kind==='native-audio-core-staged'
     &&config.audioflix.durabilityRevision===stage.localRevision&&mirrors.every(m=>m.revision===stage.localRevision)
     &&localStorage.getItem(source[0][0])!==source[0][1]&&localStorage.getItem(source[1][0])===source[1][1]
     &&localStorage.getItem(source[2][0])===source[2][1]&&await protectedSame());
    const early=await archive();
    check('native-archive-refuses-partial-audio',!early.ok&&!await db.get(archiveSlot)
     &&wire(await db.get(stagedKey))===wire(stage)&&localStorage.getItem(source[1][0])===source[1][1]&&await protectedSame());
   }else{
    const stage=await db.get(stagedKey), raw=localStorage.getItem(source[1][0]), bad='{"ownedBy":"newer-fixture-state"}';
    let drift;
    try{
     localStorage.setItem(source[1][0],bad);drift=await store.stageReviewedNativeAudio(choice);
     check('native-audio-foreign-held',!drift.ok&&localStorage.getItem(source[1][0])===bad
      &&wire(await db.get(stagedKey))===wire(stage)&&await protectedSame());
    }finally{localStorage.setItem(source[1][0],raw);}
    const done=await store.stageReviewedNativeAudio(choice);
    if(!done.ok)throw Error('audio resume held: '+JSON.stringify(done));
    const config=await db.get('core_eveV22Config'), audio=config.audioflix;
    const mirror=await window.EveAudioflixRecoveryMirror.verifyCombinedPersistence(audioKey,audio);
    check('native-audio-resumed-exact',done.audioStaged&&done.adoptionDigest===stage.adoptionDigest&&done.recoveryDigest===choice.recoveryDigest
     &&done.legacyKeysVerified===3&&done.mirrorKeysVerified===2&&mirror.ok&&mirror.keysVerified===4
     &&!!window.EveAudioflixHotkeyJournal.captureDestinationWitness(audio.portHotkeys)&&audio.portHotkeys.m1==='ctrl+1'
     &&audio.durabilityRevision===stage.localRevision&&audio.durabilityRevision>JSON.parse(source[0][1]).durabilityRevision
     &&await protectedSame());
    const oldCore=await store.reconcileReviewedNativeCore({...choice,decision:'reconcile-native-core-cold'});
    const oldKnowledge=await store.stageReviewedNativeKnowledge({...choice,decision:'stage-native-knowledge-cold'});
    const replay=await store.stageReviewedNativeAudio(choice);
    check('native-audio-excludes-prior-phases',!oldCore.ok&&!oldKnowledge.ok&&replay.ok&&replay.adoptionDigest===stage.adoptionDigest
     &&wire(await db.get(stagedKey))===wire(stage)&&wire(await db.get('core_eveV22Config'))===wire(config)
     &&!done.settlementAuthorized&&await protectedSame());
    const alias='eveV22Config', aliasBefore=localStorage.getItem(alias), foreignAlias=JSON.stringify({marker:'foreign-configuration'});
    let aliasHeld;
    try{
     localStorage.setItem(alias,foreignAlias);
     aliasHeld=await archive();
     check('native-archive-conflicting-core-alias-held',!aliasHeld.ok&&aliasHeld.reason==='archive-core-alias-conflict'
      &&localStorage.getItem(alias)===foreignAlias&&!await db.get(archiveSlot)&&await protectedSame());
    }finally{
     if(aliasBefore===null)localStorage.removeItem(alias);else localStorage.setItem(alias,aliasBefore);
    }
    const archived=await archive(), retained=await db.get(archiveSlot);
    if(!archived.ok)throw Error('held archive refused: '+JSON.stringify(archived));
    const {evidenceDigest,...archivePayload}=retained;
    check('native-archive-exact-nonactivating',archived.archived&&archived.evidenceDigest===evidenceDigest
     &&await hash(wire(archivePayload))===evidenceDigest&&wire(retained.capsule)===wire(capsule)
     &&wire(retained.audio)===wire(stage)&&wire(retained.journal)===wire(before)&&retained.pendingRetained===true
     &&archived.settlementAuthorized===false&&await protectedSame());
    const again=await archive();
    check('native-archive-idempotent-held',again.ok&&again.evidenceDigest===evidenceDigest
     &&wire(await db.get(archiveSlot))===wire(retained)&&await protectedSame());
    const get=db.get;let offeredForeign=false, archiveConflict;
    // Model a foreign immutable-archive readback without replacing the retained record.
    db.get=async function(key){
     const value=await get.call(this,key);
     if(key===archiveSlot){offeredForeign=true;return {...value,evidenceDigest:'0'.repeat(64)};}
     return value;
    };
    try {archiveConflict=await archive();} finally{db.get=get;}
    check('native-archive-foreign-readback-held',offeredForeign&&!archiveConflict.ok&&archiveConflict.reason==='archive-foreign-evidence'
     &&wire(await db.get(archiveSlot))===wire(retained)&&await protectedSame());
    const req=ns.requestJson, rawAudio=wire(await audioRecords(db));let initialized=false, changing;
    ns.requestJson=async (url,opts)=>{
     const result=await req(url,opts);
     if(!initialized&&url.endsWith('/load')){window.EveAudioflixState.ensure();initialized=true;}
     return result;
    };
    try{changing=await store.stageReviewedNativeAudio(choice);}finally{ns.requestJson=req;}
    check('native-audio-quietness-invalidated',initialized&&!changing.ok&&!changing.writeAuthorized
     &&wire(await audioRecords(db))===rawAudio&&wire(await db.get(stagedKey))===wire(stage)
     &&wire(await db.get(journalKey))===wire(before)&&wire(await db.get(archiveSlot))===wire(retained)
     &&window.__eveCoreStartupHold===held&&!await db.get('eve.modular.selection.terminal.v1'));
   }
   return {status:'QUALIFIED',rows};
  }catch(error){return {status:'FAIL',rows,error:String(error)};}
 };
 window.runNativeArchiveCold=async evidence=>{
  const ns=window.EveDataStore._modularSync, store=window.EveDataStore.Store, db=window.IDBStore;
  const rows=[], check=(name,value)=>{rows.push({name,pass:!!value});if(!value)throw Error(name);};
  try {
   await loadData();
   const pending=await ns.inspectReviewedSelection(), key='eve.modular.transaction.archive.v1.'+pending.id;
   const read=()=>db.readSelectionCoreSnapshot({includeKnowledge:true,includeAudio:true});
   const archive=await db.get(key), before=wire(await read()), rawAudio=wire(await audioRecords(db));
   const hold=window.__eveCoreStartupHold, capsule=await db.get(prepareKey), journal=await db.get(journalKey);
   const choice={confirmed:true,id:pending.id,generation:pending.generation,decision:'archive-native-selection',recoveryDigest:evidence.recoveryDigest};
   const known=await store.archiveReviewedNativeSelection(choice);
   check('native-archive-cold-continuity',known.ok&&known.evidenceDigest===archive?.evidenceDigest&&wire(await db.get(key))===wire(archive)
    &&archive.pendingRetained===true&&wire(archive.capsule)===wire(capsule)&&wire(archive.journal)===wire(journal)
    &&pending.outcome==='target-reviewed'&&hold&&window.__eveCoreStartupHold===hold&&Object.keys(window.config).length===0);
   const knowledgeKey='test_wikiEntries', knowledge=localStorage.getItem(knowledgeKey);
   const config=await window.EveCoreStorage.saveJson('eveV22Config',{marker:'ordinary-write-must-refuse'});
   const audio=await window.EveAudioflixState.flush('ordinary-audio-must-refuse');
   const knowledgeWrite=await db.setKnowledgeBatch([{key:knowledgeKey,value:['ordinary-write-must-refuse'],intent:window.EveStorageRuntime.captureOrdinaryWriteIntent(knowledgeKey)}]);
   let legacyCalled=false;
   const legacy=await window.EveStorageRuntime.withOrdinaryLocalMirrorGuard(()=>{legacyCalled=true;return true;});
   const wipe=await db.clear();
   check('native-archive-cold-ordinary-writers-held',config===false&&audio.written===false&&knowledgeWrite===false&&legacy===false&&!legacyCalled
    &&wipe===false&&localStorage.getItem(knowledgeKey)===knowledge&&wire(await read())===before&&wire(await audioRecords(db))===rawAudio
    &&wire(await db.get(key))===wire(archive)&&window.__eveCoreStartupHold===hold);
   const checker=ns.isReviewedSelectionLeaseCurrent, helper=window.EveIndexedDbSelectionPromotion;
   let sawArchiveLease=false, terminalRejected=false;
   const configState=await db.get('core_eveV22Config'), projection=JSON.parse(JSON.parse(capsule.recoveryWire).projectionWire);
   const marker={schema:1,kind:'native-selection-terminal',epoch:1,id:choice.id,archiveDigest:archive.evidenceDigest,
    coreDigest:await hash(wire({...projection,eveV22Config:configState}))};
   const stages=['prepare','core','knowledge','audio'].map(s=>'eve.modular.selection.'+s+'.v1');
   const blobKeys=new Set([mirrorKey,mirrorKey+':structure']);
   const witnesses=[journalKey,...stages,key,...Object.keys(projection).map(k=>'core_'+k),...blobKeys].map(key=>({key}));
   ns.isReviewedSelectionLeaseCurrent=function(lease,...binding){
    const owns=checker.call(this,lease,...binding);
    if(owns&&lease.decision===choice.decision&&!sawArchiveLease){
     sawArchiveLease=true;
     // Pure authority check only: never enter the promotion transaction or invoke commit().
     terminalRejected=helper.prepare(marker,lease,{insertOnly:true,writes:[],absentKeys:[],witnesses,
      blobWitnesses:[{},{}],blobKeys,stages})===null;
    }
    return owns;
   };
   let replay;try{replay=await store.archiveReviewedNativeSelection(choice);}finally{ns.isReviewedSelectionLeaseCurrent=checker;}
   check('native-archive-only-lease-excludes-terminal',sawArchiveLease&&terminalRejected&&replay.ok
    &&wire(await read())===before&&wire(await db.get(key))===wire(archive)&&!await db.get('eve.modular.selection.terminal.v1'));
   return {status:'QUALIFIED',rows};
  }catch(error){return {status:'FAIL',rows,error:String(error)};}
 };
})();
