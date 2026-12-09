window.runProbe = async function () {
 const ns=window.EveDataStore._modularSync, store=window.EveDataStore.Store, rows=[], findings=[], requests=[], timings=[];
 const copy=x=>JSON.parse(JSON.stringify(x));
 const check=(name,condition)=>{rows.push({name,pass:!!condition});if(!condition)throw Error(name);};
 ns.withOperationMonitor=async fn=>fn();
 const request=ns.requestJson;ns.requestJson=async(url,options)=>{const r=await request(url,options);requests.push({url,method:options?.method||'GET',status:r.status,error:r.payload?.error||''});return r;};
 const posts=()=>requests.filter(r=>r.method==='POST').length;
 const load=()=>ns.requestJson('/api/eve-state/modular/load');
 const remoteSave=(value,token)=>ns.requestJson('/api/eve-state/modular/save',{method:'POST',headers:{'Content-Type':'application/json','X-Eve-Expected-Generation':token},body:JSON.stringify(value)});
 const edit=value=>{window.config.marker=value;ns.invalidateLocalStateHash();};
 try {
  check('actual-store-facade',store.captureState===window.EveDataStore.captureState && store.captureStateSections===window.EveDataStore.captureStateSections && store.applyState===window.EveDataStore.applyState && typeof store.applyState==='function');
  check('actual-audioflix-recovery',window.EveAudioflixStateRecovery.ready===true && typeof window.EveAudioflixStateRecovery.captureStructure==='function');
  const a=await ns.captureStatePayloadAsync({forceFresh:true});await new Promise(r=>setTimeout(r,20));const b=await ns.captureStatePayloadAsync({forceFresh:true});
  check('actual-derived-timestamps-differ',JSON.parse(a.json).audioflixStructure.savedAt!==JSON.parse(b.json).audioflixStructure.savedAt);
  const p=ns.transactionPayload(a),q=ns.transactionPayload(b);check('actual-owned-projection-stable',p.hash===q.hash && !Object.hasOwn(JSON.parse(q.json),'audioflixStructure'));
  const first=await ns.contextSyncApi.syncNow();check('actual-store-first-save',first.ok===true);
  let observed=await load();check('actual-owned-audioflix-roundtrip',observed.ok && observed.payload.state.audioflix.music[0].id==='m1' && observed.payload.state.audioflix.musicGroupMap.m1[0]==='Group');
  check('actual-store-clean-pull',await ns.contextSyncApi.pullNow() && !ns.state.transactionConflict);
  const cleanPosts=posts();await ns.syncCycle();check('actual-store-clean-no-replay',posts()===cleanPosts);
  if(window.fixtureLane==='store-apply'){
   // Compare actual owners, not the capture projection's generated timestamps.
   const localOwners=()=>({
    core:JSON.stringify([window.config,window.links,window.bookmarkFolders,window.quickPins]),
    library:JSON.stringify([window.EveLibrary.State.getAllLibraries(),window.EveLibrary.Connections]),
    storage:JSON.stringify(Object.keys(localStorage).sort().map(key=>[key,localStorage.getItem(key)]))
   });
   const localBefore=localOwners(), postsBefore=posts();
   const priorHold=window.__eveCoreStartupHold;
   const candidate=copy(observed.payload.state);
   candidate.metadata={source:'modular-state',workspaceId:'main',categoryName:'Fixture',folderId:'held'};
   candidate.bookmarks.config.marker='held-restore-must-not-apply';
   const ops=['applyState','applyReviewedState','applyWorkspaceState','applyCardState','applyFolderState','applyBookmarkState'];
   const unexpectedlyAccepted=[];
   window.__eveCoreStartupHold=true;
   try {
    for(const op of ops)if(store[op](copy(candidate))!==false)unexpectedlyAccepted.push(op);
   }finally{window.__eveCoreStartupHold=priorHold;}
   const localAfter=localOwners(), sameTraffic=posts()===postsBefore;
   const changedOwners=Object.keys(localBefore).filter(key=>localBefore[key]!==localAfter[key]);
   const sameLocal=!changedOwners.length;
   findings.push({name:'held-restore-mutation-witness',accepted:unexpectedlyAccepted,changedOwners,sameLocal,sameTraffic});
   check('held-restore-refuses-before-mutation',!unexpectedlyAccepted.length && sameLocal && sameTraffic);
   const changed=copy(observed.payload.state);changed.bookmarks.config.marker='external-clean';
   const external=await remoteSave(changed,observed.payload.status.generation);check('actual-clean-external-write',external.ok);
   const oldGeneration=ns.state.transactionGeneration, oldBaseline=ns.state.lastSyncedLocalHash;
   const accepted=await ns.contextSyncApi.pullNow();const after=await load();
   check('actual-clean-apply-observed',window.config.marker==='external-clean' && after.payload.state.bookmarks.config.marker==='external-clean');
   const captured=ns.transactionPayload(await ns.captureStatePayloadAsync({forceFresh:true}));
   const local=JSON.parse(captured.json), remote=after.payload.state, differences=[];
   function diff(a,b,path='') {
    if(a===b||differences.length>=32)return;
    if(!a||!b||typeof a!=='object'||typeof b!=='object'||Array.isArray(a)!==Array.isArray(b)){differences.push({path,kind:'value-or-type'});return;}
    for(const k of new Set([...Object.keys(a),...Object.keys(b)])) {
     const p=path+'/'+k.replace(/~/g,'~0').replace(/\//g,'~1');
     if(!Object.hasOwn(a,k)||!Object.hasOwn(b,k))differences.push({path:p,kind:Object.hasOwn(a,k)?'local-only':'remote-only'});else diff(a[k],b[k],p);
     if(differences.length>=32)break;
    }
   }
   diff(local,remote);
   const equivalent=ns.transactionEquivalent(local,remote);
   findings.push({name:'actual-changed-generation-canonical-apply',accepted:!!accepted,conflict:ns.state.transactionConflict||'',equivalent,differences});
   check('actual-clean-apply-authority',accepted ? ns.state.transactionGeneration===after.payload.status.generation && ns.state.lastSyncedLocalHash===captured.hash : ns.state.transactionGeneration===oldGeneration && ns.state.lastSyncedLocalHash===oldBaseline);
   const before=posts();await ns.syncCycle();check('actual-clean-apply-no-replay',posts()===before);
   check('actual-clean-apply-verdict',accepted && equivalent && !ns.state.transactionConflict);
   return {status:'QUALIFIED',rows,findings,requests,timings};
  }
  // Capture-only large fixture, not a disk-save benchmark. No timing threshold or production speed claim.
  const oldLinks=window.links,oldKnowledge=localStorage.getItem('test_wikiEntries');
  try {
   window.links=Array.from({length:13200},(_,i)=>({id:'perf-'+i,title:'Fixture '+i,url:'https://example.invalid/'+i,workspace:i%2?'main':'other',category:'Card '+i%12}));
   localStorage.setItem('test_wikiEntries',JSON.stringify([{id:'large',text:'x'.repeat(1024*1024)}]));ns.invalidateLocalStateHash();
   const begin=performance.now(),large=await ns.captureStatePayloadAsync({forceFresh:true}),mid=performance.now(),projected=ns.transactionPayload(large),end=performance.now();
   check('large-actual-capture',JSON.parse(projected.json).bookmarks.links.length===13200 && projected.json.length>1024*1024);
   const journalStart=performance.now(),record=await ns.beginTransactionJournal(ns.state.transactionGeneration,projected,'conflict'),journalEnd=performance.now();
   const witness=await ns.inspectTransactionRecovery({includeWire:true});
   check('large-actual-journal-roundtrip',!!record && witness.pending?.wire===projected.json);
   // Isolated fixture: no server dispatch. Close the synthetic record after checking bytes.
   check('large-fixture-journal-closed',await ns.finishTransactionJournal(record) && !(await ns.inspectTransactionRecovery()).pending);
   timings.push({bookmarks:13200,knowledgeBytes:1048576,wireChars:projected.json.length,captureMs:mid-begin,projectionMs:end-mid,journalCommitAndReadbackMs:journalEnd-journalStart});
  } finally {window.links=oldLinks; if(oldKnowledge===null)localStorage.removeItem('test_wikiEntries');else localStorage.setItem('test_wikiEntries',oldKnowledge);ns.invalidateLocalStateHash();}
  check('large-capture-baseline-restored',ns.transactionPayload(await ns.captureStatePayloadAsync({forceFresh:true})).hash===ns.state.lastSyncedLocalHash && posts()===cleanPosts);
  const competing=copy(observed.payload.state);competing.bookmarks.config.marker='winner';const external=await remoteSave(competing,observed.payload.status.generation);check('actual-competing-write',external.ok);
  edit('pending-local');const stale=await ns.contextSyncApi.syncNow();check('actual-stale-save-held',!stale.ok && ns.state.transactionConflict==='save-unconfirmed');
  check('actual-local-edit-preserved',window.config.marker==='pending-local');
  const before=posts();check('actual-unsafe-pull-held',!(await ns.contextSyncApi.pullNow()) && window.config.marker==='pending-local');await ns.syncCycle();check('actual-no-blind-retry',posts()===before);
  const after=await load();check('actual-winning-state-preserved',after.payload.state.bookmarks.config.marker==='winner');
  const pending=(await ns.inspectTransactionRecovery({includeWire:true})).pending;
  check('actual-journal-exact-pending-wire',pending?.kind==='save' && JSON.parse(pending.wire).bookmarks.config.marker==='pending-local');
  // No fixture state transfer: the fresh page starts with the original state.
  // Its journal must independently recover the attempted-save wire bytes.
  return {status:'QUALIFIED',rows,findings,requests,timings};
 }catch(e){return {status:'FAIL',rows,findings,requests,timings,error:String(e),conflict:ns.state.transactionConflict||''};}
};
window.runReloadProbe=async function(){
 const ns=window.EveDataStore._modularSync,rows=[],requests=[];ns.withOperationMonitor=async fn=>fn();const request=ns.requestJson;ns.requestJson=async(url,options)=>{const r=await request(url,options);requests.push({url,method:options?.method||'GET',status:r.status});return r;};
 const check=(name,condition)=>{rows.push({name,pass:!!condition});if(!condition)throw Error(name);};
 try{
  check('reload-no-fixture-pending-reseed',window.config.marker==='initial');
  const pending=(await ns.inspectTransactionRecovery({includeWire:true})).pending;
  check('reload-exact-pending-wire-recovered',pending?.kind==='save' && JSON.parse(pending.wire).bookmarks.config.marker==='pending-local');
  await ns.bootstrap();check('reload-conflict-reacquired',!!ns.state.transactionConflict && window.config.marker==='initial');
  await ns.syncCycle();check('reload-no-write',requests.every(r=>r.method!=='POST'));
  const r=await ns.requestJson('/api/eve-state/modular/load');check('reload-winner-preserved',r.payload.state.bookmarks.config.marker==='winner');
  check('reload-journal-still-exact',(await ns.inspectTransactionRecovery({includeWire:true})).pending?.wire===pending.wire);
  return {status:'QUALIFIED',rows,requests};
 }catch(e){return {status:'FAIL',rows,requests,error:String(e)};}
};
