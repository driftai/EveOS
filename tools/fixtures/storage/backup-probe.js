window.runProbe=async function(){
 const ns=window.EveDataStore._modularSync,copy=x=>JSON.parse(JSON.stringify(x)),rows=[],findings=[],requests=[];
 let local=copy(window.fixture);window.eveState={config:{},get links(){return local.bookmarks.links;}};
 window.EveDataStore.Store={captureState:()=>copy(local),applyState:x=>{local=copy(x);return true;}};
 ns.withOperationMonitor=async fn=>fn();const req=ns.requestJson;ns.requestJson=async(url,opts)=>{const r=await req(url,opts);requests.push({url,method:opts?.method||'GET',status:r.status});return r;};
 const check=(name,v)=>{rows.push({name,pass:!!v});if(!v)throw Error(name);};
 const load=()=>ns.requestJson('/api/eve-state/modular/load'),posts=()=>requests.filter(x=>x.method==='POST').length;
 const backup=(path,opts={})=>ns.backupLayer({mode:'exact-snapshot-v1',layer:'store',destinationPath:path,...opts});
 try{
  const first=await ns.contextSyncApi.syncNow();check('snapshot-seed-save',first.ok);
  const original=await load(),gen=original.payload.status.generation,baseline=ns.state.lastSyncedLocalHash;
  const result=await backup(window.snapshotPaths.good);check('exact-browser-backup-success',result.ok && result.layer==='store');
  check('exact-backup-fingerprint-binds-source',result.sourceFingerprint===gen.split(':').slice(2).join(':'));
  findings.push({name:'exact-backup-fingerprint',fingerprint:result.sourceFingerprint});
  const after=await load();check('backup-preserves-source-and-baseline',after.payload.status.generation===gen && ns.state.transactionGeneration===gen && ns.state.lastSyncedLocalHash===baseline && !ns.state.transactionConflict);
  const duplicate=await backup(window.snapshotPaths.good);check('existing-destination-rejected',!duplicate.ok && requests.filter(x=>x.url.endsWith('/backup-layer')).at(-1).status===400);
  const prior=posts();check('scoped-and-overwrite-backups-refused',!(await backup(window.snapshotPaths.dirty,{layer:'card'})).ok && !(await backup(window.snapshotPaths.dirty,{overwrite:true})).ok && posts()===prior);
  local.bookmarks.config.marker='pending-edit';ns.invalidateLocalStateHash();check('dirty-backup-refused',!(await backup(window.snapshotPaths.dirty)).ok && posts()===prior);
  local.bookmarks.config.marker='initial';ns.invalidateLocalStateHash();
  const ext=copy(after.payload.state);ext.bookmarks.config.marker='external';const external=await ns.requestJson('/api/eve-state/modular/save',{method:'POST',headers:{'Content-Type':'application/json','X-Eve-Expected-Generation':gen},body:JSON.stringify(ext)});check('competing-writer-succeeds',external.ok);
  const n=posts();check('stale-backup-refused',!(await backup(window.snapshotPaths.stale)).ok && posts()===n);
  check('unsafe-direct-restore-and-selection-still-held',!(await ns.importLayer({sourcePath:window.snapshotPaths.good})).ok && !(await ns.setStorePath('default')).ok && posts()===n);
  const end=await load();check('backup-lane-competing-state-preserved',end.payload.status.generation===external.payload.status.generation && end.payload.state.bookmarks.config.marker==='external' && !ns.state.transactionBusy);
  return {status:'QUALIFIED',rows,findings,requests,timings:[]};
 }catch(e){return {status:'FAIL',rows,findings,requests,error:String(e)};}
};
