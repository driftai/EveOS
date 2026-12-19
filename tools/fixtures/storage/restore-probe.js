window.runProbe=async function(){
 const ns=window.EveDataStore._modularSync,copy=x=>JSON.parse(JSON.stringify(x)),rows=[],findings=[],requests=[];
 let local=copy(window.fixture),lose=false,applies=0;
 window.eveState={config:{},get links(){return local.bookmarks.links;}};
 window.EveDataStore.Store={captureState:()=>copy(local),applyState:x=>{local=copy(x);applies++;return true;}};
 ns.withOperationMonitor=async fn=>fn();const req=ns.requestJson;
 ns.requestJson=async(url,opts)=>{const r=await req(url,opts);requests.push({url,method:opts?.method||'GET',status:r.status});if(lose&&url.endsWith('/import-layer'))throw Error('simulated lost acknowledgement');return r;};
 const check=(name,v)=>{rows.push({name,pass:!!v});if(!v)throw Error(name);};
 const load=()=>ns.requestJson('/api/eve-state/modular/load'),posts=()=>requests.filter(x=>x.method==='POST').length;
 const marker=x=>x.bookmarks.config.marker,edit=x=>{local.bookmarks.config.marker=x;ns.invalidateLocalStateHash();};
 const backup=path=>ns.backupLayer({mode:'exact-snapshot-v1',layer:'store',destinationPath:path});
 const restore=(rollback,opts={})=>ns.importLayer({mode:'exact-snapshot-v1',layer:'store',sourcePath:window.snapshotPaths.good,
   sourceFingerprint:source.sourceFingerprint,replaceExisting:true,rollbackDestinationPath:rollback,...opts});
 let source;
 try {
  const first=await ns.contextSyncApi.syncNow();check('restore-seed-save',first.ok);
  source=await backup(window.snapshotPaths.good);check('restore-source-snapshot-created',source.ok);
  // Use actual server canonical values so the strict destructive-operation fence is meaningful.
  const initial=await load();local=copy(initial.payload.state);ns.invalidateLocalStateHash();
  check('restore-canonical-baseline-bound',await ns.contextSyncApi.pullNow());
  edit('before-restore');const second=await ns.contextSyncApi.syncNow();check('restore-newer-state-saved',second.ok);
  const newer=await load();local=copy(newer.payload.state);ns.invalidateLocalStateHash();
  check('restore-newer-canonical-bound',await ns.contextSyncApi.pullNow());
  const n=posts();check('restore-explicit-opt-in-required',!(await restore(window.snapshotPaths.dirty,{replaceExisting:false})).ok && posts()===n);
  edit('dirty');check('restore-dirty-state-held',!(await restore(window.snapshotPaths.dirty)).ok && posts()===n && marker(local)==='dirty');
  local=copy(newer.payload.state);ns.invalidateLocalStateHash();
  check('restore-occupied-rollback-created',(await backup(window.snapshotPaths.bad)).ok);
  check('restore-existing-rollback-rejected',!(await restore(window.snapshotPaths.bad)).ok && requests.filter(x=>x.url.endsWith('/import-layer')).length===0 && requests.filter(x=>x.url.endsWith('/backup-layer')).at(-1).status===400);
  const done=await restore(window.snapshotPaths.rollback);check('restore-explicit-replacement-success',done.ok && done.remoteRestored && applies===1);
  check('restore-rollback-fingerprint-bound',done.rollback.sourceFingerprint===newer.payload.status.generation.slice(68));
  const restored=await load();check('restore-source-content-and-new-generation',marker(restored.payload.state)==='initial'&&restored.payload.status.generation!==initial.payload.status.generation&&restored.payload.status.generation!==newer.payload.status.generation);
  check('restore-local-equivalent-and-journal-closed',ns.transactionEquivalent(local,restored.payload.state)&&ns.state.transactionGeneration===restored.payload.status.generation&&!(await ns.inspectTransactionRecovery()).pending&&!ns.state.transactionConflict);
  findings.push({name:'restore-byte-witness',sourceFingerprint:source.sourceFingerprint,rollbackFingerprint:done.rollback.sourceFingerprint});
  const clean=posts();await ns.syncCycle();check('restore-no-automatic-replay',posts()===clean);
  edit('second-before');check('lost-restore-seed-save',(await ns.contextSyncApi.syncNow()).ok);
  const beforeLost=await load();local=copy(beforeLost.payload.state);ns.invalidateLocalStateHash();check('lost-restore-clean-baseline',await ns.contextSyncApi.pullNow());
  const bad=await restore(window.snapshotPaths['bad-fingerprint'],{sourceFingerprint:'12:'+'0'.repeat(64)});
  check('restore-wrong-source-fingerprint-refused',!bad.ok && requests.filter(x=>x.url.endsWith('/import-layer')).at(-1).status===400 && marker(local)==='second-before');
  const rejected=await load();check('rejected-restore-preserves-server',rejected.payload.status.generation===beforeLost.payload.status.generation && marker(rejected.payload.state)==='second-before');
  check('rejected-restore-recovery-record-retained',(await ns.inspectTransactionRecovery()).pending?.kind==='restore');
  check('verified-unchanged-restore-reconciles',await ns.contextSyncApi.pullNow() && !(await ns.inspectTransactionRecovery()).pending);
  findings.push({name:'rejected-restore-rollback-fingerprint',fingerprint:bad.rollback.sourceFingerprint});
  lose=true;const lost=await restore(window.snapshotPaths.lost);lose=false;
  check('lost-restore-response-held',!lost.ok && ns.state.transactionConflict==='restore-unconfirmed' && marker(local)==='second-before' && applies===1);
  const pending=(await ns.inspectTransactionRecovery({includeWire:true})).pending;
  check('lost-restore-prior-wire-durable',pending?.kind==='restore'&&marker(JSON.parse(pending.wire))==='second-before');
  const final=await load();check('lost-restore-remote-outcome-observed',marker(final.payload.state)==='initial'&&final.payload.status.generation!==beforeLost.payload.status.generation);
  const count=posts();await ns.syncCycle();check('lost-restore-no-replay',posts()===count && !(await ns.contextSyncApi.pullNow()) && marker(local)==='second-before');
  findings.push({name:'lost-restore-rollback-fingerprint',fingerprint:lost.rollback.sourceFingerprint});
  return {status:'QUALIFIED',rows,findings,requests,timings:[]};
 }catch(e){return {status:'FAIL',rows,findings,requests,error:String(e),conflict:ns.state.transactionConflict||''};}
};
