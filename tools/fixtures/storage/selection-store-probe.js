// Real Store facade selection: disposable HTTP/DOM, actual capture/apply modules.
// The existing seed initializes globals on each page; it is NOT production boot persistence.
window.runProbe = async function () {
 const ns=window.EveDataStore._modularSync, store=window.EveDataStore.Store, rows=[], findings=[], requests=[];
 const check=(name,v)=>{rows.push({name,pass:!!v});if(!v)throw Error(name);};
 const request=ns.requestJson;ns.requestJson=async(url,opts)=>{const r=await request(url,opts);requests.push({url,method:opts?.method||'GET',status:r.status});return r;};
 ns.withOperationMonitor=async fn=>fn();
 const load=()=>ns.requestJson('/api/eve-state/modular/load');
 const capture=async()=>JSON.parse(ns.transactionPayload(await ns.captureStatePayloadAsync({forceFresh:true})).json);
 const commits=()=>requests.filter(x=>x.url.endsWith('/selection-commit')).length;
 try {
  check('real-selection-store-owner',store.captureState===window.EveDataStore.captureState&&store.captureStateSections===window.EveDataStore.captureStateSections&&store.applyState===window.EveDataStore.applyState&&typeof store.applyState==='function'&&typeof store.captureStateSections==='function');
  check('real-selection-initial-save',(await ns.contextSyncApi.syncNow()).ok===true);
  check('real-selection-initial-canonical',await ns.contextSyncApi.pullNow());
  const original=(await load()).payload;
  check('real-selection-initial-equality',ns.transactionEquivalent(await capture(),original.state)&&original.state.audioflix.music[0].id==='m1');
  const snapshot=await ns.backupLayer({mode:'exact-snapshot-v1',layer:'store',destinationPath:window.snapshotPaths.good});
  check('real-selection-target-snapshot',snapshot.ok===true&&snapshot.sourceFingerprint===original.status.generation.slice(68));
  window.config.marker='source-newer';window.links=[window.links[0],{id:'selection-source-only',title:'Source only',url:'https://example.invalid/source-only',workspace:'main',category:'Fixture'},...window.links.slice(1)];ns.invalidateLocalStateHash();
  check('real-selection-source-save',(await ns.contextSyncApi.syncNow()).ok===true);
  check('real-selection-source-canonical',await ns.contextSyncApi.pullNow());
  const source=(await load()).payload,local=await capture();
  check('real-selection-source-equality',ns.transactionEquivalent(local,source.state)&&local.bookmarks.config.marker==='source-newer'&&local.bookmarks.links.some(x=>x.id==='selection-source-only'));
  const review=await ns.reviewStoreSelection(window.snapshotPaths.good);
  check('real-selection-reviewed-target',review.ok&&review.expected===source.status.generation&&review.targetFingerprint===snapshot.sourceFingerprint);
  const selected=await ns.commitReviewedStoreSelection(review,true);
  const pending=(await ns.inspectTransactionRecovery({includeWire:true})).pending;
  check('real-selection-commit-preserves-local',selected.ok&&commits()===1&&ns.transactionEquivalent(await capture(),local));
  check('real-selection-pending-source-wire',pending?.kind==='selection'&&pending.id===selected.id&&ns.transactionEquivalent(JSON.parse(pending.wire),local));
  const observed=await ns.inspectReviewedSelection(),choice={confirmed:true,id:pending.id,generation:observed.generation};
  check('real-selection-target-observed',observed.ok&&observed.outcome==='target-reviewed'&&observed.generation===selected.generation);
  const applied=await ns.applyReviewedSelection(choice);
  const after=await capture(),target=(await load()).payload;
  findings.push({name:'real-store-application-observation',applied:applied?.ok===true,equivalent:ns.transactionEquivalent(after,target.state),conflict:ns.state.transactionConflict||'',sourceOnlyPresent:after.bookmarks.links.some(x=>x.id==='selection-source-only')});
  check('real-selection-actual-apply',applied.ok&&applied.applied===true&&applied.requiresReconciliation===true);
  check('real-selection-all-owned-sections-equal',ns.transactionEquivalent(after,target.state)&&target.status.generation===choice.generation&&target.state.bookmarks.config.marker==='initial');
  check('real-selection-source-only-bookmark-removed',!after.bookmarks.links.some(x=>x.id==='selection-source-only')&&after.audioflix.music[0].id==='m1');
  check('real-selection-original-wire-still-pending',(await ns.inspectTransactionRecovery({includeWire:true})).pending?.wire===pending.wire);
  const before=requests.filter(x=>x.method==='POST').length;
  check('real-selection-no-ordinary-pull-save',!(await ns.contextSyncApi.pullNow())&&!(await ns.contextSyncApi.syncNow()).ok&&requests.filter(x=>x.method==='POST').length===before);
  check('real-selection-already-applied-no-replay',(await ns.applyReviewedSelection(choice)).applied===false&&commits()===1);
  findings.push({name:'selection-root-witness',sourceFingerprint:source.status.generation.slice(68),targetFingerprint:snapshot.sourceFingerprint});
  // Leave the journal pending. New fixture contexts intentionally seed globals;
  // never call that production persistence or allow a seeded page to clear it.
  return {status:'QUALIFIED',rows,findings,requests,timings:[]};
 }catch(e){return {status:'FAIL',rows,findings,requests,error:String(e),conflict:ns.state.transactionConflict||''};}
};
window.runReloadProbe=async function(){
 const ns=window.EveDataStore._modularSync,rows=[],requests=[];ns.withOperationMonitor=async fn=>fn();
 const req=ns.requestJson;ns.requestJson=async(url,opts)=>{requests.push({url,method:opts?.method||'GET'});return req(url,opts);};
 const check=(name,v)=>{rows.push({name,pass:!!v});if(!v)throw Error(name);};
 try {
  const p=(await ns.inspectTransactionRecovery({includeWire:true})).pending;
  check('real-selection-fresh-context-original-wire',p?.kind==='selection'&&JSON.parse(p.wire).bookmarks.links.some(x=>x.id==='selection-source-only'));
  const result=await ns.inspectReviewedSelection();check('real-selection-fresh-context-authority',result.ok&&result.id===p.id&&result.outcome==='target-reviewed');
  check('real-selection-fresh-context-no-replay',!(await ns.contextSyncApi.pullNow())&&!(await ns.contextSyncApi.syncNow()).ok&&requests.every(x=>x.method==='GET'));
  check('real-selection-fresh-context-journal-preserved',(await ns.inspectTransactionRecovery({includeWire:true})).pending?.wire===p.wire);
  return {status:'QUALIFIED',rows,requests};
 }catch(e){return {status:'FAIL',rows,requests,error:String(e)};}
};
