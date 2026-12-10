// Isolated full-root review, journaled commit and explicitly held local application.
window.runProbe = async function () {
 const ns=window.EveDataStore._modularSync, copy=x=>JSON.parse(JSON.stringify(x)), rows=[], findings=[], requests=[];
 let local=copy(window.fixture), applies=0, onCommit=null, applyMode="normal";
 window.eveState={config:{},get links(){return local.bookmarks.links;}};
 window.EveDataStore.Store={captureState:()=>copy(local),applyState:x=>{applies++;if(applyMode==="partial"){local.bookmarks.config.marker="partial-apply";return true;}local=copy(x);return true;}};
 window.EveDataStore.Store.applyReviewedState=window.EveDataStore.Store.applyState;
 ns.withOperationMonitor=async fn=>fn(); const req=ns.requestJson;
 ns.requestJson=async(url,opts)=>{if(url.endsWith('/selection-commit'))await onCommit?.(); const r=await req(url,opts);requests.push({url,method:opts?.method||'GET',status:r.status});return r;};
 const check=(name,v)=>{rows.push({name,pass:!!v});if(!v)throw Error(name);};
 const load=()=>ns.requestJson('/api/eve-state/modular/load'), path=()=>ns.requestJson('/api/eve-state/modular/path');
 const marker=x=>x.bookmarks.config.marker, edit=x=>{local.bookmarks.config.marker=x;ns.invalidateLocalStateHash();};
 const canonical=async()=>{const r=await load();local=copy(r.payload.state);ns.invalidateLocalStateHash();return r;};
 const commits=()=>requests.filter(x=>x.url.endsWith('/selection-commit')).length;
 try {
  check('selection-seed-save',(await ns.contextSyncApi.syncNow()).ok);
  const snapshot=await ns.backupLayer({mode:'exact-snapshot-v1',layer:'store',destinationPath:window.snapshotPaths.good});
  check('selection-target-created',snapshot.ok);
  edit('source-newer'); check('selection-source-newer-saved',(await ns.contextSyncApi.syncNow()).ok);
  const source=await canonical();check('selection-source-baseline',await ns.contextSyncApi.pullNow());
  const sourcePath=(await path()).payload.rootPath, sourceGen=source.payload.status.generation;
  edit('unsaved'); const before=requests.length;
  check('selection-dirty-review-held',!(await ns.reviewStoreSelection(window.snapshotPaths.good)).ok&&commits()===0&&marker(local)==='unsaved'&&!requests.slice(before).some(r=>r.url.endsWith('/selection-review')));
  await canonical();check('selection-source-baseline-restored',await ns.contextSyncApi.pullNow());
  const review=await ns.reviewStoreSelection(window.snapshotPaths.good);
  check('selection-review-bound',review.ok&&review.expected===sourceGen&&review.sourcePath===sourcePath&&review.targetFingerprint===snapshot.sourceFingerprint);
  check('selection-review-no-mutation',(await path()).payload.rootPath===sourcePath&&commits()===0&&!(await ns.inspectTransactionRecovery()).pending);
  check('selection-explicit-confirm-required',!(await ns.commitReviewedStoreSelection(review,false)).ok&&commits()===0);
  const fixtureStore=window.EveDataStore.Store, beforeNative=requests.length;
  check('native-selection-missing-source-held',!(await ns.commitReviewedNativeStoreSelection(review,true)).ok&&requests.length===beforeNative);
  let verifies=0;
  fixtureStore.captureReviewedAudioflixSource=()=>({current:()=>true,verify:async()=>{verifies++;return false;}});
  // Intentionally mock only the source port here: this checks coordination, not AudioFlix readiness.
  try {
   const blocked=await navigator.locks.request('eve.modular.selection-resolution.v1',async()=>ns.commitReviewedNativeStoreSelection(review,true));
   check('native-selection-contention-does-not-await-owner',!blocked.ok&&verifies===0&&requests.length===beforeNative);
   const quiet=await ns.commitReviewedNativeStoreSelection(review,true);
   check('native-selection-unverified-source-held',!quiet.ok&&verifies===1&&requests.length===beforeNative
    &&!(await ns.inspectTransactionRecovery()).pending&&ns.state.transactionBusy===false);
  }finally{delete fixtureStore.captureReviewedAudioflixSource;}
  edit('changed-after-review');check('selection-edit-after-review-held',!(await ns.commitReviewedStoreSelection(review,true)).ok&&commits()===0&&marker(local)==='changed-after-review');
  await canonical();check('selection-reestablish-baseline',await ns.contextSyncApi.pullNow());
  let saved=null;onCommit=async()=>{saved=(await ns.inspectTransactionRecovery({includeWire:true})).pending;};
  const selected=await ns.commitReviewedStoreSelection(review,true);onCommit=null;
  check('selection-durable-before-post',saved?.kind==='selection'&&saved.expected===sourceGen&&saved.sourcePath===sourcePath&&saved.targetPath===review.targetPath&&saved.targetFingerprint===review.targetFingerprint&&marker(JSON.parse(saved.wire))==='source-newer');
  check('selection-ack-readback-held-local',selected.ok&&selected.requiresReconciliation===true&&commits()===1&&marker(local)==='source-newer'&&applies===0&&ns.state.transactionGeneration===sourceGen);
  const observed=await ns.inspectReviewedSelection();check('selection-observed-target',observed.ok&&observed.id===saved.id&&observed.outcome==='target-reviewed'&&observed.generation===selected.generation);
  check('selection-no-auto-clear-or-replay',!(await ns.contextSyncApi.pullNow())&&!(await ns.contextSyncApi.syncNow()).ok&&commits()===1&&(await ns.inspectTransactionRecovery()).pending?.id===saved.id);
  check('selection-pending-blocks-backup',!(await ns.backupLayer({mode:'exact-snapshot-v1',destinationPath:window.snapshotPaths.dirty})).ok&&!requests.some(r=>r.url.endsWith('/backup-layer')&&r.status===400));
  check('selection-unequal-local-resolution-held',!(await ns.resolveReviewedSelection({confirmed:true,id:saved.id,generation:observed.generation})).ok&&marker(local)==='source-newer'&&applies===0);
  check('selection-generic-resolution-held',!(await ns.resolveTransactionRecovery({decision:'keep-reviewed-remote',id:saved.id,expectedGeneration:observed.generation})).ok);
  const choice={confirmed:true,id:saved.id,generation:observed.generation};
  check('selection-application-confirmation-required',!(await ns.applyReviewedSelection({...choice,confirmed:false})).ok&&applies===0);
  check('selection-application-stale-generation-held',!(await ns.applyReviewedSelection({...choice,generation:sourceGen})).ok&&applies===0);
  edit('unsaved-after-commit');check('selection-application-dirty-held',!(await ns.applyReviewedSelection(choice)).ok&&marker(local)==='unsaved-after-commit'&&applies===0);
  local=JSON.parse(saved.wire);ns.invalidateLocalStateHash();
  check('selection-application-lock-contention',await navigator.locks.request('eve.modular.selection-resolution.v1',async()=>!(await ns.applyReviewedSelection(choice)).ok&&!(await ns.resolveReviewedSelection(choice)).ok&&applies===0));
  const reviewedApply=window.EveDataStore.Store.applyReviewedState;
  delete window.EveDataStore.Store.applyReviewedState;
  check('selection-replacement-owner-required',!(await ns.applyReviewedSelection(choice)).ok&&applies===0&&(await ns.inspectTransactionRecovery({includeWire:true})).pending.wire===saved.wire);
  window.EveDataStore.Store.applyReviewedState=reviewedApply;
  applyMode='partial';const partial=await ns.applyReviewedSelection(choice);applyMode='normal';
  check('selection-partial-apply-held',!partial.ok&&applies===1&&marker(local)==='partial-apply'&&(await ns.inspectTransactionRecovery({includeWire:true})).pending.wire===saved.wire);
  check('selection-partial-no-reapply',!(await ns.applyReviewedSelection(choice)).ok&&applies===1);
  // The fixture explicitly restores the preserved source bytes; no automatic retry.
  local=JSON.parse(saved.wire);ns.invalidateLocalStateHash();
  const applied=await ns.applyReviewedSelection(choice);
  check('selection-explicit-application',applied.ok&&applied.applied===true&&applied.requiresReconciliation&&marker(local)==='initial'&&applies===2);
  check('selection-application-keeps-journal',(await ns.inspectTransactionRecovery({includeWire:true})).pending.wire===saved.wire&&ns.state.transactionGeneration===sourceGen);
  const again=await ns.applyReviewedSelection(choice);
  check('selection-already-applied-no-replay',again.ok&&again.applied===false&&applies===2&&commits()===1);
  check('selection-owner-flush-missing-held',!(await ns.persistReviewedSelectionOwners(choice)).ok);
  // This lane tests the orchestration, not the owner implementation (core-persist owns that proof).
  const ownerExpected={fixture:true};let mode='refuse';
  const owner=window.EveCoreStorage={captureOwnerPersistence:()=>ownerExpected,
   flushReviewedLegacyOwners:async()=>{
    if(mode==='drift')edit('during-owner-flush');
    if(mode==='replace-readback')owner.verifyOwnerPersistence=async()=>({ok:true,keysVerified:7,passes:2});
    return {ok:mode!=='refuse',keysVerified:7,passes:2};
   },
   verifyOwnerPersistence:async()=>({ok:mode!=='readback',keysVerified:7,passes:2})};
  const verify=owner.verifyOwnerPersistence;
  check('selection-owner-flush-refusal-held',!(await ns.persistReviewedSelectionOwners(choice)).ok&&(await ns.inspectTransactionRecovery()).pending?.id===saved.id);
  mode='readback';const refusedReadback=!(await ns.persistReviewedSelectionOwners(choice)).ok;
  mode='replace-readback';const refusedReplacement=!(await ns.persistReviewedSelectionOwners(choice)).ok;
  owner.verifyOwnerPersistence=verify;
  check('selection-owner-flush-readback-held',refusedReadback&&refusedReplacement
   &&(await ns.inspectTransactionRecovery({includeWire:true})).pending.wire===saved.wire);
  mode='drift';check('selection-owner-flush-target-drift-held',!(await ns.persistReviewedSelectionOwners(choice)).ok&&marker(local)==='during-owner-flush');
  await canonical();mode='pass';const persisted=await ns.persistReviewedSelectionOwners(choice);
  check('selection-owner-flush-qualified-journal-retained',persisted.ok&&persisted.ownersPersisted&&persisted.requiresReconciliation&&(await ns.inspectTransactionRecovery({includeWire:true})).pending.wire===saved.wire&&commits()===1&&applies===2);
  check('selection-equality-resolution-held',!(await ns.resolveReviewedSelection(choice)).ok&&(await ns.inspectTransactionRecovery({includeWire:true})).pending.wire===saved.wire&&applies===2);
  delete window.EveCoreStorage;
  check('selection-no-owners-resolution-held',!(await ns.resolveReviewedSelection(choice)).ok&&(await ns.inspectTransactionRecovery()).pending?.id===saved.id);
  const raw=await IDBStore.get('eve.modular.transaction.pending.v1');
  check('selection-archive-fenced',!(await ns.finishTransactionJournal(raw,true))
    && (await ns.inspectTransactionRecovery({includeWire:true})).pending?.wire===saved.wire
    && !(await ns.inspectTransactionRecovery({archiveId:saved.id})).pending);
  findings.push({name:'selection-root-witness',sourceFingerprint:sourceGen.slice(68),targetFingerprint:snapshot.sourceFingerprint});
  return {status:'QUALIFIED',rows,findings,requests,timings:[],returnInput:{sourcePath,sourceGen,local,saved}};
 }catch(e){return {status:'FAIL',rows,findings,requests,error:String(e),conflict:ns.state.transactionConflict||''};}
};

window.checkOriginalSelection=async record=>{
 const witness=await EveDataStore._modularSync.inspectTransactionRecovery({includeWire:true});
 return witness.ok&&witness.pending?.id===record.id&&witness.pending.wire===record.wire;
};

// The lost acknowledgement scenario begins with a separate browser profile
// on the already selected synthetic backend. The original journal stays held.
window.runReturnProbe=async input=>{
 const ns=window.EveDataStore._modularSync, rows=[], requests=[], req=ns.requestJson;
 const local=JSON.parse(JSON.stringify(input.local)), marker=x=>x.bookmarks.config.marker;
 const check=(name,v)=>{rows.push({name,pass:!!v});if(!v)throw Error(name);};
 window.eveState={config:{},get links(){return local.bookmarks.links;}};
 window.EveDataStore.Store={captureState:()=>JSON.parse(JSON.stringify(local)),applyState:()=>{throw Error('unexpected apply');}};
 ns.withOperationMonitor=async fn=>fn();
 ns.requestJson=async (url,opts)=>{
  const result=await req(url,opts);
  requests.push({url,method:opts?.method||'GET',status:result.status});
  if(url.endsWith('/selection-commit'))throw Error('simulated lost ACK');
  return result;
 };
 const commits=()=>requests.filter(row=>row.url.endsWith('/selection-commit')).length;
 try{
  check('selection-clean-return-profile',(await IDBStore.keys()).length===0&&localStorage.length===0);
  const remote=(await ns.requestJson('/api/eve-state/modular/load')).payload;
  const captured=ns.transactionPayload(await ns.captureStatePayloadAsync({forceFresh:true}));
  check('selection-clean-return-bound',remote.ok&&ns.transactionEquivalent(JSON.parse(captured.json),remote.state));
  ns.acceptTransaction(captured.hash,remote.status);
  const back=await ns.reviewStoreSelection(input.sourcePath);
  check('selection-review-return-root',back.ok&&back.targetPath===input.sourcePath&&back.targetFingerprint===input.sourceGen.slice(68));
  const lost=await ns.commitReviewedStoreSelection(back,true);
  const pending=(await ns.inspectTransactionRecovery({includeWire:true})).pending;
  check('selection-lost-ack-held',!lost.ok&&pending?.kind==='selection'&&pending.targetPath===input.sourcePath
    && marker(JSON.parse(pending.wire))==='initial'&&marker(local)==='initial'&&commits()===1);
  const recovered=await ns.inspectReviewedSelection();
  check('selection-lost-ack-target-observed',recovered.outcome==='target-reviewed'&&recovered.id===pending.id);
  check('selection-lost-ack-no-replay',!(await ns.contextSyncApi.pullNow())&&commits()===1
    && (await ns.inspectTransactionRecovery({includeWire:true})).pending.wire===pending.wire);
  return {status:'QUALIFIED',rows,requests};
 }catch(e){return {status:'FAIL',rows,requests,error:String(e)};}
};

window.runReloadProbe=async function(){
 const ns=window.EveDataStore._modularSync,rows=[],requests=[];
 window.EveDataStore.Store={captureState:()=>JSON.parse(JSON.stringify(window.fixture)),applyState:()=>{throw Error('unexpected apply');}};
 window.eveState={config:{},links:window.fixture.bookmarks.links};ns.withOperationMonitor=async fn=>fn();const req=ns.requestJson;ns.requestJson=async(url,opts)=>{requests.push({url,method:opts?.method||'GET'});return req(url,opts);};
 const check=(name,v)=>{rows.push({name,pass:!!v});if(!v)throw Error(name);};
 try {const pending=(await ns.inspectTransactionRecovery({includeWire:true})).pending;
  check('selection-reload-durable-intent',pending?.kind==='selection'&&JSON.parse(pending.wire).bookmarks.config.marker==='initial'&&pending.targetFingerprint.length>64);
  const result=await ns.inspectReviewedSelection();check('selection-reload-authoritative-outcome',result.ok&&result.outcome==='target-reviewed'&&result.id===pending.id);
  check('selection-reload-no-automatic-replay',!(await ns.contextSyncApi.pullNow())&&requests.every(x=>x.method==='GET')&&(await ns.inspectTransactionRecovery({includeWire:true})).pending.wire===pending.wire);
  return {status:'QUALIFIED',rows,requests};
 }catch(e){return {status:'FAIL',rows,requests,error:String(e)};}
};
