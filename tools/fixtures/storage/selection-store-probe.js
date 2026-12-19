// Real Store facade selection: disposable HTTP/DOM, actual capture/apply modules.
// A pending selection and a clean target copy exercise separate startup contracts.
// This qualifies explicit owned replacement, not full dashboard boot, mirror or settlement.
const mirrorKey='dex-ap26-isolated-audio-mirror', mirrorFull='audioflix-recovery-v1:'+mirrorKey, mirrorStructure=mirrorFull+':structure';
const mirrorState=rev=>({durabilityRevision:rev,durabilityUpdatedAt:1700000000000+rev,music:[{id:'fixture-song',title:'Revision '+rev,folder:'Folder',localPath:'fixture/song.mp3'}],soundboard:[],musicFolders:['Folder'],musicGroups:['Group '+rev],musicGroupMap:{'fixture-song':['Group '+rev]}});
const transitionKey=mirrorKey+'-transition';
const transitionSource=()=>({...mirrorState(3),portHotkeys:{'fixture-song':'ctrl+1'},musicClassifiers:['Old classifier']});
const transitionTarget=()=>({durabilityRevision:4,durabilityUpdatedAt:1700000000004,music:[],soundboard:[],musicFolders:[],musicGroups:[],musicGroupMap:{},portHotkeys:{},musicClassifiers:[]});
const ownerTarget=state=>({eveV22Data:state.bookmarks.links,eveV22BookmarkFolders:state.bookmarks.folders,
 eveV22QuickPins:state.bookmarks.pins,eveV22ConstellationDetached:{},
 eveV22Config:{...state.bookmarks.config,audioflix:state.audioflix},eveLibraryData:state.library.categories,
 eveLibraryConnections:state.library.connections});
const stable=v=>Array.isArray(v)?v.map(stable):v&&typeof v==='object'?Object.fromEntries(Object.keys(v).sort().map(k=>[k,stable(v[k])])):v;
const same=(a,b)=>JSON.stringify(stable(a))===JSON.stringify(stable(b));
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
  const storage=window.EveCoreStorage,lib=window.EveLibrary;
  check('integrated-owner-ready',await storage.canUseIndexedDb()&&typeof storage.flushOwnerPersistence==='function'&&typeof loadData==='function'&&typeof lib.Storage.loadLibrary==='function');
  check('integrated-fresh-no-seed',window.links.length===0&&Object.keys(window.config).length===0&&(await window.IDBStore.get('core_eveV22Data'))===undefined);
  window.seedStoreFixture();
  check('integrated-seed-owner-flush',(await storage.flushOwnerPersistence(storage.captureOwnerPersistence())).ok===true);
  check('real-selection-initial-save',(await ns.contextSyncApi.syncNow()).ok===true);
  check('real-selection-initial-canonical',await ns.contextSyncApi.pullNow());
  const original=(await load()).payload;
  check('real-selection-initial-equality',ns.transactionEquivalent(await capture(),original.state)&&original.state.audioflix.music[0].id==='m1');
  const snapshot=await ns.backupLayer({mode:'exact-snapshot-v1',layer:'store',destinationPath:window.snapshotPaths.good});
  check('real-selection-target-snapshot',snapshot.ok===true&&snapshot.sourceFingerprint===original.status.generation.slice(68));
  window.config.selectionSourceOnly={value:'old-root'};
  lib.State.setCategoryLibrary('main::SourceOnly',{entries:[{id:'source-exclusive-entry',title:'Exclusive',apiRatings:{},derivedRatings:{}}],dataType:'graphicNovels',folderView:{root:'all',chain:[],expanded:false}});
  localStorage.setItem('sourceonly_wikiEntries',JSON.stringify([{id:'source-exclusive-knowledge'}]));
  localStorage.setItem('unrelated-fixture-key','keep');
  window.config.marker='source-newer';lib.State.getAllLibraries()['main::Fixture'].entries[0].title='Source changed entry';window.links=[window.links[0],{id:'selection-source-only',title:'Source only',url:'https://example.invalid/source-only',workspace:'main',category:'Fixture'},...window.links.slice(1)];ns.invalidateLocalStateHash();
  check('real-selection-source-save',(await ns.contextSyncApi.syncNow()).ok===true);
  check('real-selection-source-canonical',await ns.contextSyncApi.pullNow());
  const source=(await load()).payload,local=await capture();
  check('real-selection-source-equality',ns.transactionEquivalent(local,source.state)&&local.bookmarks.config.marker==='source-newer'&&local.bookmarks.links.some(x=>x.id==='selection-source-only'));
  check('replacement-source-exclusive-config',source.state.bookmarks.config.selectionSourceOnly?.value==='old-root');
  check('replacement-source-exclusive-library',source.state.library.categories['main::SourceOnly']?.entries[0]?.id==='source-exclusive-entry');
  check('replacement-source-exclusive-knowledge',source.state.knowledge.scopedStorage.sourceonly?.wikiEntries[0]?.id==='source-exclusive-knowledge');
  check('integrated-source-owner-flush',(await storage.flushOwnerPersistence(storage.captureOwnerPersistence())).ok===true);
  check('integrated-source-durable', (await storage.verifyOwnerPersistence(ownerTarget(source.state))).ok===true);
  // Exercise ordinary AudioFlix durability before placing the selection journal.
  const mirrorStart=rows.length;
  const mirror=window.EveAudioflixRecoveryMirror, guard=window.EveAudioflixStateRecovery, db=window.IDBStore;
  const v1=mirrorState(1),v2=mirrorState(2),v3=mirrorState(3);
  check('mirror-native-owner-ready',typeof mirror?.verifyIndexedPersistence==='function'&&typeof guard?.captureStructure==='function');
  check('mirror-absent-refused',!(await mirror.verifyIndexedPersistence(mirrorKey,v1)).ok);
  check('mirror-initial-write',(await mirror.write(mirrorKey,v1)).written===true);
  const initial=await mirror.verifyIndexedPersistence(mirrorKey,v1);
  check('mirror-raw-two-pass',initial.ok&&initial.indexedOnly&&initial.keysVerified===2&&initial.passes===2);
  const setIf=db.setIf;let companionRefusals=0;
  db.setIf=function(k,v,accept,options){
   if(k===mirrorFull&&options?.companion?.key===mirrorStructure){
    companionRefusals++;options={...options,companion:{...options.companion,accept:()=>false}};
   }
   return setIf.call(this,k,v,accept,options);
  };
  let rejected;try{rejected=await mirror.write(mirrorKey,v2);}finally{db.setIf=setIf;}
  check('mirror-structure-refusal-held',rejected.written===false&&companionRefusals===1&&(await mirror.verifyIndexedPersistence(mirrorKey,v1)).ok);
  db.setIf=function(k,v,accept,options){return setIf.call(this,k,v,k===mirrorFull?()=>false:accept,options);};
  try{rejected=await mirror.write(mirrorKey,v2);}finally{db.setIf=setIf;}
  check('mirror-full-refusal-held',rejected.written===false&&(await mirror.verifyIndexedPersistence(mirrorKey,v1)).ok&&!(await mirror.verifyIndexedPersistence(mirrorKey,v2)).ok);
  const full=await db.get(mirrorFull),structure=await db.get(mirrorStructure);
  check('mirror-refusal-kept-pair-atomic',full.revision===1&&structure.revision===1&&JSON.parse(await structure.body.text()).musicGroups.includes('Group 1'));
  check('mirror-retry-qualified',(await mirror.write(mirrorKey,v2)).written===true&&(await mirror.verifyIndexedPersistence(mirrorKey,v2)).ok);
  check('mirror-stale-expected-refused',!(await mirror.verifyIndexedPersistence(mirrorKey,v1)).ok);
  // A raw mutation invalidates verification even when the owner's cache still looks good.
  const good=await db.get(mirrorStructure);
  const altered=JSON.parse(await good.body.text());altered.musicGroups=['Wrong topology'];
  check('mirror-fixture-drift-written',await db.set(mirrorStructure,{...good,body:new Blob([JSON.stringify(altered)],{type:'application/json'})}));
  check('mirror-cache-not-authority',mirror.peek(mirrorKey)?.structure?.musicGroups.includes('Group 2')&&!(await mirror.verifyIndexedPersistence(mirrorKey,v2)).ok);
  check('mirror-fixture-drift-restored',await db.set(mirrorStructure,good));
  let writes=0;const set=db.set;
  db.set=function(...args){writes++;return set.apply(this,args);};db.setIf=function(...args){writes++;return setIf.apply(this,args);};
  try{check('mirror-verifier-read-only',(await mirror.verifyIndexedPersistence(mirrorKey,v2)).ok&&writes===0);}finally{db.set=set;db.setIf=setIf;}
  const queued=mirror.write(mirrorKey,v3);
  check('mirror-pending-write-refused',!(await mirror.verifyIndexedPersistence(mirrorKey,v2)).ok);
  check('mirror-final-write',(await queued).written===true&&(await mirror.verifyIndexedPersistence(mirrorKey,v3)).ok);
  check('mirror-legacy-preference-gap',guard.prefer(v1,v3)===v3);
  check('mirror-legacy-additive-topology-gap',guard.applyStructureSnapshot(JSON.parse(JSON.stringify(v1)),guard.captureStructure(v3)).musicGroups.includes('Group 3'));
  // Reuse the real legacy recovery writer and compare its raw packed journal.
  const legacyKey=mirrorKey+'-legacy', legacyStructure=legacyKey+guard.STRUCTURE_SUFFIX;
  check('legacy-witness-absent-refused',!mirror.verifyLegacyPersistence(legacyKey,v3).ok);
  check('legacy-native-write',guard.write(legacyKey,v3).written===true);
  const legacy=mirror.verifyLegacyPersistence(legacyKey,v3);
  check('legacy-raw-two-pass',legacy.ok&&legacy.legacyOnly&&legacy.keysVerified===2&&legacy.passes===2);
  const oldFull=localStorage.getItem(legacyKey),oldStructure=localStorage.getItem(legacyStructure);
  check('legacy-stale-expected-refused',!mirror.verifyLegacyPersistence(legacyKey,v2).ok);
  localStorage.removeItem(legacyStructure);
  check('legacy-missing-structure-refused',!mirror.verifyLegacyPersistence(legacyKey,v3).ok);
  localStorage.setItem(legacyStructure,'{broken');
  check('legacy-corrupt-read-only',!mirror.verifyLegacyPersistence(legacyKey,v3).ok&&localStorage.getItem(legacyStructure)==='{broken'&&localStorage.getItem(legacyKey+'.corrupt')===null);
  const alteredLegacy=JSON.parse(oldStructure);alteredLegacy.musicGroups=['Wrong legacy topology'];localStorage.setItem(legacyStructure,JSON.stringify(alteredLegacy));
  check('legacy-wrong-topology-refused',!mirror.verifyLegacyPersistence(legacyKey,v3).ok);
  localStorage.setItem(legacyStructure,oldStructure);localStorage.setItem(legacyKey,JSON.stringify(v2));
  check('legacy-wrong-full-refused',!mirror.verifyLegacyPersistence(legacyKey,v3).ok);
  localStorage.setItem(legacyKey,oldFull);
  check('legacy-exact-recovery-restored',mirror.verifyLegacyPersistence(legacyKey,v3).ok&&localStorage.getItem(legacyStructure)===oldStructure);
  // Both recovery backends may coexist; exact IndexedDB proof does not attest legacy bytes.
  check('legacy-conflict-seeded',guard.write(mirrorKey,v1).written===true);
  check('legacy-indexed-independence',(await mirror.verifyIndexedPersistence(mirrorKey,v3)).ok&&!mirror.verifyLegacyPersistence(mirrorKey,v3).ok);
  check('legacy-conflict-repair-isolated',guard.write(mirrorKey,v3).written===true&&mirror.verifyLegacyPersistence(mirrorKey,v3).ok&&(await mirror.verifyIndexedPersistence(mirrorKey,v3)).ok);
  // Exercise a deliberate empty target on a separate fixture key. No
  // production owner, real datapack, or settlement authority is involved.
  const prior=transitionSource(), next=transitionTarget(), options={allowEmpty:true,allowDestructive:true};
  check('combined-absent-held',!(await mirror.verifyCombinedPersistence(transitionKey,prior)).ok);
  check('combined-source-seeded',guard.write(transitionKey,prior).written===true&&(await mirror.write(transitionKey,prior)).written===true);
  const combined=await mirror.verifyCombinedPersistence(transitionKey,prior);
  check('combined-source-proven',combined.ok&&combined.combinedOnly&&combined.keysVerified===4&&combined.settlementAuthorized===false);
  check('combined-ordinary-empty-refused',!(await mirror.write(transitionKey,next)).written&&(await mirror.verifyCombinedPersistence(transitionKey,prior)).ok);
  const oldLegacy=localStorage.getItem(transitionKey), oldTopology=localStorage.getItem(transitionKey+guard.STRUCTURE_SUFFIX);
  check('combined-explicit-indexed-transition',(await mirror.write(transitionKey,next,options)).written===true&&(await mirror.verifyIndexedPersistence(transitionKey,next)).ok);
  check('combined-split-held',!(await mirror.verifyCombinedPersistence(transitionKey,next)).ok&&!(await mirror.verifyCombinedPersistence(transitionKey,prior)).ok);
  check('combined-source-legacy-preserved',localStorage.getItem(transitionKey)===oldLegacy&&localStorage.getItem(transitionKey+guard.STRUCTURE_SUFFIX)===oldTopology);
  check('combined-richer-legacy-resurrection-risk',guard.prefer(next,prior)===prior);
  check('combined-explicit-legacy-transition',guard.write(transitionKey,next,options).written===true);
  check('combined-target-proven',(await mirror.verifyCombinedPersistence(transitionKey,next)).ok);
  check('combined-source-not-current',!(await mirror.verifyCombinedPersistence(transitionKey,prior)).ok);
  const transitionRaw=localStorage.getItem(transitionKey+guard.STRUCTURE_SUFFIX);
  localStorage.setItem(transitionKey+guard.STRUCTURE_SUFFIX,oldTopology);
  check('combined-old-topology-refused',!(await mirror.verifyCombinedPersistence(transitionKey,next)).ok&&(await mirror.verifyIndexedPersistence(transitionKey,next)).ok);
  localStorage.setItem(transitionKey+guard.STRUCTURE_SUFFIX,transitionRaw);
  // A legacy mutation during an awaited IndexedDB read invalidates the proof.
  const get=db.get;let changed=false;
  db.get=function(k,...args){if(!changed&&k==='audioflix-recovery-v1:'+transitionKey){changed=true;localStorage.setItem(transitionKey,oldLegacy);}return get.call(this,k,...args);};
  try {check('combined-mid-read-legacy-drift-held',!(await mirror.verifyCombinedPersistence(transitionKey,next)).ok&&changed);}finally{db.get=get;localStorage.setItem(transitionKey,JSON.stringify(next));}
  check('combined-retry-proven',(await mirror.verifyCombinedPersistence(transitionKey,next)).ok);
  check('combined-source-full-backup-retained',same(JSON.parse(await (await db.get('audioflix-recovery-v1:'+transitionKey+':previous')).body.text()),prior));
  const ordinaryMirrorRows=rows.splice(mirrorStart);
  const review=await ns.reviewStoreSelection(window.snapshotPaths.good);
  check('real-selection-reviewed-target',review.ok&&review.expected===source.status.generation&&review.targetFingerprint===snapshot.sourceFingerprint);
  // Presence of the production namespace alone is a blocker, including a
  // partially initialized runtime. No server selection or local writes occur.
  window.EveAudioflixState={ready:true};
  try {
   check('audio-owner-commit-preflight-held',!(await ns.commitReviewedStoreSelection(review,true)).ok&&commits()===0&&!(await ns.inspectTransactionRecovery()).pending);
   check('audio-owner-direct-replacement-held',store.applyReviewedState(original.state)===false&&ns.transactionEquivalent(await capture(),local));
  }finally{delete window.EveAudioflixState;}
  // Start without the owner, then let it appear during the awaited backend baseline.
  // A stale entry-time observation must not grant a legacy selection.
  const requestBeforeOwnerRace=ns.requestJson, lateAudioOwner={ready:false};
  let ownerAppeared=false;
  ns.requestJson=async(url,opts)=>{
   const response=await requestBeforeOwnerRace(url,opts);
   if(!ownerAppeared&&url==='/api/eve-state/modular/path'){
    ownerAppeared=true;window.EveAudioflixState=lateAudioOwner;
   }
   return response;
  };
  try {
   const held=await ns.commitReviewedStoreSelection(review,true);
   const stayed=await load();
   check('audio-owner-appearing-during-baseline-held',ownerAppeared&&!held.ok
    &&window.EveAudioflixState===lateAudioOwner&&commits()===0&&!(await ns.inspectTransactionRecovery()).pending
    &&stayed.payload.status.generation===source.status.generation&&ns.transactionEquivalent(await capture(),local));
  }finally{
   ns.requestJson=requestBeforeOwnerRace;
   if(window.EveAudioflixState===lateAudioOwner)delete window.EveAudioflixState;
  }
  const selected=await ns.commitReviewedStoreSelection(review,true);
  const pending=(await ns.inspectTransactionRecovery({includeWire:true})).pending;
  check('real-selection-commit-preserves-local',selected.ok&&commits()===1&&ns.transactionEquivalent(await capture(),local));
  check('real-selection-pending-source-wire',pending?.kind==='selection'&&pending.id===selected.id&&ns.transactionEquivalent(JSON.parse(pending.wire),local));
  const observed=await ns.inspectReviewedSelection(),choice={confirmed:true,id:pending.id,generation:observed.generation};
  check('real-selection-target-observed',observed.ok&&observed.outcome==='target-reviewed'&&observed.generation===selected.generation);
  check('replacement-owner-explicit',typeof store.applyReviewedState==='function'&&store.applyReviewedState!==store.applyState);
  const incomplete={...original.state,library:null};
  check('replacement-incomplete-refused',store.applyReviewedState(incomplete)===false&&ns.transactionEquivalent(await capture(),local));
  check('replacement-scoped-refused',store.applyReviewedState({...original.state,metadata:{...original.state.metadata,type:'card'}})===false&&ns.transactionEquivalent(await capture(),local));
  window.EveAudioflixState={ready:false};
  try {check('audio-owner-late-application-held',!(await ns.applyReviewedSelection(choice)).ok&&ns.transactionEquivalent(await capture(),local)&&(await ns.inspectTransactionRecovery({includeWire:true})).pending.wire===pending.wire);}finally{delete window.EveAudioflixState;}
  const applied=await ns.applyReviewedSelection(choice);
  const after=await capture(),target=(await load()).payload;
  findings.push({name:'real-store-application-observation',applied:applied?.ok===true,equivalent:ns.transactionEquivalent(after,target.state),conflict:ns.state.transactionConflict||'',sourceOnlyPresent:after.bookmarks.links.some(x=>x.id==='selection-source-only')});
  check('real-selection-actual-apply',applied.ok&&applied.applied===true&&applied.requiresReconciliation===true);
  check('real-selection-all-owned-sections-equal',ns.transactionEquivalent(after,target.state)&&target.status.generation===choice.generation&&target.state.bookmarks.config.marker==='initial');
  check('real-selection-source-only-bookmark-removed',!after.bookmarks.links.some(x=>x.id==='selection-source-only')&&after.audioflix.music[0].id==='m1');
  check('replacement-source-config-absent',!Object.prototype.hasOwnProperty.call(after.bookmarks.config,'selectionSourceOnly'));
  check('replacement-source-library-absent',!Object.prototype.hasOwnProperty.call(after.library.categories,'main::SourceOnly'));
  check('replacement-source-knowledge-absent',!Object.prototype.hasOwnProperty.call(after.knowledge.scopedStorage,'sourceonly')&&localStorage.getItem('sourceonly_wikiEntries')===null);
  check('replacement-unrelated-local-key-retained',localStorage.getItem('unrelated-fixture-key')==='keep');
  check('replacement-source-journal-complete',JSON.parse(pending.wire).bookmarks.config.selectionSourceOnly?.value==='old-root'&&JSON.parse(pending.wire).library.categories['main::SourceOnly']?.entries[0]?.id==='source-exclusive-entry');
  check('real-selection-original-wire-still-pending',(await ns.inspectTransactionRecovery({includeWire:true})).pending?.wire===pending.wire);
  const before=requests.filter(x=>x.method==='POST').length;
  check('real-selection-no-ordinary-pull-save',!(await ns.contextSyncApi.pullNow())&&!(await ns.contextSyncApi.syncNow()).ok&&requests.filter(x=>x.method==='POST').length===before);
  check('real-selection-already-applied-no-replay',(await ns.applyReviewedSelection(choice)).applied===false&&commits()===1);
  const expected=ownerTarget(target.state), ownerDb=window.IDBStore, originalSetIf=ownerDb.setIf;
  const ownerArchive='eve.modular.selection.legacy-owner-archive.v1.'+pending.id;
  ownerDb.setIf=function(k,v,accept,options){
   const refuse=k===ownerArchive?{...options,companions:options.companions.map(c=>c.key==='core_eveLibraryData'?{...c,accept:()=>false}:c)}:options;
   return originalSetIf.call(this,k,v,accept,refuse);
  };
  try {check('integrated-owner-refusal-held',!(await ns.persistReviewedSelectionOwners(choice)).ok);} finally {ownerDb.setIf=originalSetIf;}
  check('integrated-owner-refusal-wire-preserved',(await ns.inspectTransactionRecovery({includeWire:true})).pending?.wire===pending.wire
   &&(await storage.verifyOwnerPersistence(ownerTarget(source.state))).ok===true&&!await ownerDb.hasKey(ownerArchive));
  // Fail a real request after a different owner's target write has succeeded
  // inside the same IDB transaction. The request success is not a commit.
  const proto=IDBObjectStore.prototype, put=proto.put;
  let earlier=null, fault=null;
  proto.put=function(value,key){
   if(key==='core_eveLibraryData'){
    const request=this.add(value,key); // Existing key causes asynchronous ConstraintError and aborts.
    request.addEventListener('error',()=>{fault=request.error?.name;});
    return request;
   }
   const request=put.call(this,value,key);
   if(key==='core_eveV22Data')request.addEventListener('success',()=>{earlier=value;});
   return request;
  };
  try {
   const refused=await ns.persistReviewedSelectionOwners(choice);
   check('integrated-late-owner-request-aborts',!refused.ok&&fault==='ConstraintError'
    &&same(earlier,expected.eveV22Data)&&!same(earlier,ownerTarget(source.state).eveV22Data));
  } finally {proto.put=put;}
  check('integrated-late-owner-rollback-exact',(await storage.verifyOwnerPersistence(ownerTarget(source.state))).ok===true
   &&!await ownerDb.hasKey(ownerArchive)&&(await ns.inspectTransactionRecovery({includeWire:true})).pending?.wire===pending.wire
   &&requests.filter(x=>x.method==='POST').length===before);
  const flushOwners=storage.flushReviewedLegacyOwners;
  let ownerQualification,flushed;
  storage.flushReviewedLegacyOwners=async function(...args){
   ownerQualification=await flushOwners.apply(this,args);return ownerQualification;
  };
  try {flushed=await ns.persistReviewedSelectionOwners(choice);} finally {storage.flushReviewedLegacyOwners=flushOwners;}
  if(!flushed.ok)findings.push({name:'reviewed-owner-failure',reason:ownerQualification?.reason||flushed.error});
  check('integrated-owner-acknowledged',flushed.ok===true&&flushed.ownersPersisted===true&&flushed.requiresReconciliation===true);
  check('integrated-owner-target-raw',(await storage.verifyOwnerPersistence(expected)).ok===true
   &&same((await ownerDb.get(ownerArchive)).source,ownerTarget(source.state))
   &&!await ownerDb.set(ownerArchive,{})&&!await ownerDb.remove(ownerArchive));
  check('integrated-library-target-restored',lib.State.getAllLibraries()['main::Fixture'].entries[0].title===original.state.library.categories['main::Fixture'].entries[0].title);
  check('integrated-knowledge-target-raw',same(JSON.parse(localStorage.getItem('test_wikiEntries')),target.state.knowledge.scopedStorage.test.wikiEntries));
  check('replacement-owner-config-absent',!Object.prototype.hasOwnProperty.call(storage.captureOwnerPersistence().eveV22Config,'selectionSourceOnly'));
  check('replacement-owner-library-absent',!Object.prototype.hasOwnProperty.call(storage.captureOwnerPersistence().eveLibraryData,'main::SourceOnly'));
  check('integrated-final-store-equality',ns.transactionEquivalent(await capture(),target.state));
  check('integrated-no-extra-server-mutation',requests.filter(x=>x.method==='POST').length===before);
  check('integrated-original-wire-retained',(await ns.inspectTransactionRecovery({includeWire:true})).pending?.wire===pending.wire);
  check('integrated-settlement-fails-closed',!(await ns.resolveReviewedSelection(choice)).ok&&(await ns.inspectTransactionRecovery({includeWire:true})).pending.wire===pending.wire);
  rows.push(...ordinaryMirrorRows);
  check('mirror-no-settlement-authority',!(await ns.resolveReviewedSelection(choice)).ok&&(await ns.inspectTransactionRecovery({includeWire:true})).pending.wire===pending.wire);
  findings.push({name:'selection-root-witness',sourceFingerprint:source.status.generation.slice(68),targetFingerprint:snapshot.sourceFingerprint});
  // Leave the journal pending even after owner persistence.
  return {status:'QUALIFIED',rows,findings,requests,timings:[]};
 }catch(e){return {status:'FAIL',rows,findings,requests,error:String(e),conflict:ns.state.transactionConflict||''};}
};
window.runReloadProbe=async function(){
 const ns=window.EveDataStore._modularSync,rows=[],requests=[];ns.withOperationMonitor=async fn=>fn();
 const req=ns.requestJson;ns.requestJson=async(url,opts)=>{requests.push({url,method:opts?.method||'GET'});return req(url,opts);};
 const check=(name,v)=>{rows.push({name,pass:!!v});if(!v)throw Error(name);};
 try {
  const storage=window.EveCoreStorage,lib=window.EveLibrary;
  check('integrated-fresh-empty-globals',window.links.length===0&&Object.keys(window.config).length===0&&Object.keys(lib.State.getAllLibraries()).length===0);
  const p=(await ns.inspectTransactionRecovery({includeWire:true})).pending;
  check('real-selection-fresh-context-original-wire',p?.kind==='selection'&&JSON.parse(p.wire).bookmarks.links.some(x=>x.id==='selection-source-only'));
  const result=await ns.inspectReviewedSelection();check('real-selection-fresh-context-authority',result.ok&&result.id===p.id&&result.outcome==='target-reviewed');
  const target=(await ns.requestJson('/api/eve-state/modular/load')).payload,expected=ownerTarget(target.state);
  check('integrated-fresh-raw-before',(await storage.canUseIndexedDb())&&(await storage.verifyOwnerPersistence(expected)).ok===true);
  const before=await IDBStore.readSelectionCoreSnapshot();
  const raw=Object.keys(expected).map(k=>['core_'+k,before['core_'+k]?.value]);
  const guard=window.EveAudioflixStateRecovery;
  const ownership=['test_wikiEntries','sourceonly_wikiEntries','unrelated-fixture-key',
    ...[mirrorKey,transitionKey].flatMap(key=>[key,key+guard.STRUCTURE_SUFFIX])];
  const local=ownership.map(key=>[key,localStorage.getItem(key)]);
  check('pending-selection-blocks-core-hydration',(await loadData())===false
    && window.__eveCoreStartupHold?.reason==='selection-pending');
  check('pending-selection-preserves-owners',window.links.length===0
    && Object.keys(window.config).length===0
    && Object.keys(lib.State.getAllLibraries()).length===0);
  check('mirror-fresh-raw-witness',(await window.EveAudioflixRecoveryMirror.verifyIndexedPersistence(mirrorKey,mirrorState(3))).ok);
  check('mirror-fresh-stale-refused',!(await window.EveAudioflixRecoveryMirror.verifyIndexedPersistence(mirrorKey,mirrorState(2))).ok);
  check('legacy-fresh-raw-witness',window.EveAudioflixRecoveryMirror.verifyLegacyPersistence(mirrorKey,mirrorState(3)).ok&&window.EveAudioflixRecoveryMirror.verifyLegacyPersistence(mirrorKey+'-legacy',mirrorState(3)).ok);
  const recovered={audioflix:mirrorState(1)};
  check('pending-selection-blocks-mirror-hydration',!(await window.EveAudioflixRecoveryMirror.restoreConfig(recovered,mirrorKey)).restored
    && same(recovered.audioflix,mirrorState(1)));
  const empty=transitionTarget(), old=transitionSource(), mirror=window.EveAudioflixRecoveryMirror;
  check('combined-fresh-target-proven',(await mirror.verifyCombinedPersistence(transitionKey,empty)).ok);
  check('combined-fresh-source-refused',!(await mirror.verifyCombinedPersistence(transitionKey,old)).ok);
  const indexed=[];
  for(const key of [mirrorFull,mirrorStructure,...['',':structure'].map(suffix=>'audioflix-recovery-v1:'+transitionKey+suffix)]){
   const entry=await IDBStore.get(key), {body,...envelope}=entry;
   if(!(body instanceof Blob)||body.size>1024*1024)throw Error('Unexpected synthetic mirror size');
   indexed.push([key,envelope,body.type,[...new Uint8Array(await body.arrayBuffer())]]);
  }
  check('real-selection-fresh-context-no-replay',!(await ns.contextSyncApi.pullNow())&&!(await ns.contextSyncApi.syncNow()).ok&&requests.every(x=>x.method==='GET'));
  check('real-selection-fresh-context-journal-preserved',(await ns.inspectTransactionRecovery({includeWire:true})).pending?.wire===p.wire);
  check('pending-selection-preserves-exact-core',(await storage.verifyOwnerPersistence(expected)).ok===true
    && same(before,await IDBStore.readSelectionCoreSnapshot())
    && local.every(([key,value])=>localStorage.getItem(key)===value));
  return {status:'QUALIFIED',rows,requests,hydrationInput:{id:p.id,raw,local,indexed,expected,knowledge:target.state.knowledge.scopedStorage.test.wikiEntries}};
 }catch(e){return {status:'FAIL',rows,requests,error:String(e)};}
};

// Seed only the witnessed synthetic target values into an independent profile.
// The clear tombstone represents a terminal fixture state. No real journal is cleared.
window.runTargetHydrationControl=async function(input){
 const rows=[], check=(name,value)=>{rows.push({name,pass:!!value});if(!value)throw Error(name);};
 const storage=window.EveCoreStorage,lib=window.EveLibrary,{expected}=input;
 try{
  check('clean-target-independent-empty-profile',(await IDBStore.keys()).length===0
    && localStorage.length===0 && window.links.length===0 && Object.keys(window.config).length===0);
  const journal='eve.modular.transaction.pending.v1';
  for(const [key,value] of input.raw) {
   if(!Object.keys(expected).some(name=>'core_'+name===key)||!await IDBStore.set(key,value))
    throw Error('Unable to seed synthetic target owner');
  }
  for(const [key,envelope,type,bytes] of input.indexed){
   if(!await IDBStore.set(key,{...envelope,body:new Blob([Uint8Array.from(bytes)],{type})}))throw Error('Unable to seed synthetic mirror');
  }
  for(const [key,value] of input.local)if(value!==null)localStorage.setItem(key,value);
  if(!await IDBStore.set(journal,{schema:1,kind:'clear',id:input.id}))throw Error('Unable to seed terminal control');
  check('clean-target-raw-and-terminal-state',(await storage.canUseIndexedDb())&&(await storage.verifyOwnerPersistence(expected)).ok===true
    && !(await EveDataStore._modularSync.inspectTransactionRecovery()).pending
    && (await IDBStore.inspectSelectionStartup()).ok===true);
  check('integrated-fresh-core-hydration',(await loadData())===true&&same(window.links,expected.eveV22Data)&&same(window.bookmarkFolders,expected.eveV22BookmarkFolders)&&same(window.quickPins,expected.eveV22QuickPins));
  check('integrated-fresh-config-hydration',Object.entries(expected.eveV22Config).every(([k,v])=>same(window.config[k],v)));
  check('integrated-fresh-library-hydration',same(await lib.Storage.loadLibrary({initialOnly:true}),expected.eveLibraryData));
  check('integrated-fresh-connections-hydration',same(await lib.ConnectionsCore.loadConnections({initialOnly:true}),expected.eveLibraryConnections));
  check('integrated-fresh-knowledge-hydration',same(JSON.parse(localStorage.getItem('test_wikiEntries')),input.knowledge));
  check('replacement-fresh-config-absent',!Object.prototype.hasOwnProperty.call(window.config,'selectionSourceOnly'));
  check('replacement-fresh-library-absent',!Object.prototype.hasOwnProperty.call(lib.State.getAllLibraries(),'main::SourceOnly'));
  check('replacement-fresh-knowledge-absent',localStorage.getItem('sourceonly_wikiEntries')===null&&localStorage.getItem('unrelated-fixture-key')==='keep');
  check('integrated-fresh-raw-after',(await storage.verifyOwnerPersistence(expected)).ok===true);
  const mirror=window.EveAudioflixRecoveryMirror, guard=window.EveAudioflixStateRecovery;
  const recovered={audioflix:mirrorState(1)};
  check('mirror-fresh-native-restore',(await mirror.restoreConfig(recovered,mirrorKey)).restored===true&&same(recovered.audioflix,mirrorState(3)));
  const empty=transitionTarget(), recoveredEmpty={audioflix:transitionSource()};
  check('combined-fresh-empty-restored',(await mirror.restoreConfig(recoveredEmpty,transitionKey)).restored===true&&same(recoveredEmpty.audioflix,empty));
  const topology=guard.restoreStructure(transitionKey,JSON.parse(JSON.stringify(empty)));
  check('combined-fresh-no-source-topology',topology.musicGroups.length===0&&Object.keys(topology.portHotkeys||{}).length===0&&(topology.musicClassifiers||[]).length===0);
  return {status:'QUALIFIED',rows};
 }catch(e){return {status:'FAIL',rows,error:String(e)};}
};
