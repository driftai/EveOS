// Real core storage owner, actual IndexedDB; no Store/bootstrap claim.
// Only runProbe writes the fixture. Fresh pages read existing durable bytes.
window.links=[];window.bookmarkFolders={};window.quickPins=[];window.config={};window.constellationDetachedChains={};
const coreRows=()=>[
 ['eveV22Data',[{id:'core-new',title:'Core durable',url:'https://example.invalid/core',category:'Fixture',workspace:'main'}]],
 ['eveV22BookmarkFolders',{'main::Fixture':[{id:'folder-core',title:'Core folder'}]}],
 ['eveV22QuickPins',[{id:'core-new',title:'Core durable'}]],
 ['eveV22ConstellationDetached',{fixture:[{id:'chain-core'}]}],
 ['eveV22Config',{theme:'dark',marker:'core-durable',audioflix:{music:[{id:'core-audio',title:'Core audio'}]}}]
];
const equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
async function legacyTextMigration(check){
 const storage=window.EveCoreStorage,db=window.IDBStore,key='fixture-text-migration',physical='core_'+key;
 const legacy='legacy note fixture',winner='newer durable note fixture',get=db.get;
 try {
  localStorage.setItem(key,legacy);
  db.get=async function(k){
   const observed=await get.call(this,k);
   if(k===physical){db.get=get;await db.set(physical,winner);}
   return observed;
  };
  await storage.loadText(key);
  await storage._writeQueue[key];
  check('core-text-migration-retains-competing-owner',await db.get(physical)===winner&&localStorage.getItem(key)===legacy);
  await db.remove(physical);
  const visible=await storage.loadText(key);
  await storage._writeQueue[key];
  check('core-text-migration-retires-exact-acknowledged-source',visible===legacy&&await db.get(physical)===legacy&&localStorage.getItem(key)===null);
  await db.remove(physical);
  localStorage.setItem(key,legacy);
  const setIf=db.setIf,changeSource=()=>localStorage.setItem(key,winner);
  db.setIf=async function(k,...args){
   const saved=await setIf.call(this,k,...args);
   if(k===physical&&saved){
    storage._setStatus({backend:'localstorage',degraded:true});
    window.addEventListener('eve:storage-backend',changeSource,{once:true});
   }
   return saved;
  };
  try {
   await storage.loadText(key);
   await storage._writeQueue[key];
   check('core-text-migration-preserves-source-changed-by-status-listener',
    await db.get(physical)===legacy&&localStorage.getItem(key)===winner);
  } finally {db.setIf=setIf;window.removeEventListener('eve:storage-backend',changeSource);}
 } finally {db.get=get;localStorage.removeItem(key);await db.remove(physical);}
}
async function legacyJsonMigration(check){
 const storage=window.EveCoreStorage,db=window.IDBStore,key='fixture-json-migration',physical='core_'+key;
 const options={legacyKeys:[key],preferNonEmptyLegacy:true},legacy={owner:'legacy'},winner={owner:'newer'};
 const get=db.get;
 try {
  localStorage.setItem(key,JSON.stringify(legacy));
  await db.set(physical,{});
  db.get=async function(k){
   const observed=await get.call(this,k);
   if(k===physical){db.get=get;await db.set(physical,winner);}
   return observed;
  };
  await storage.loadJson(key,null,options);
  await storage._writeQueue[key];
  check('core-migration-retains-competing-owner',equal(await db.get(physical),winner)&&equal(JSON.parse(localStorage.getItem(key)),legacy));
  await db.set(physical,{});
  check('core-migration-uncontested-load',equal(await storage.loadJson(key,null,options),legacy));
  await storage._writeQueue[key];
  check('core-migration-retired-after-durable-ack',equal(await db.get(physical),legacy)&&localStorage.getItem(key)===null);
 } finally {db.get=get;localStorage.removeItem(key);await db.remove(physical);}
}
async function coreReadback(check,prefix){
 const storage=window.EveCoreStorage;
 check(prefix+'-idb-ready',await storage.canUseIndexedDb());
 for(const [key,value] of coreRows()){
  check(prefix+'-'+key,equal(await storage.loadJson(key,null,{migrateLegacy:false}),value)&&equal(await window.IDBStore.get('core_'+key),value));
 }
 check(prefix+'-no-fallback',storage.getStatus().backend==='indexeddb'&&!storage.getStatus().degraded);
}
// Exercise real library State/Storage and connection state owner, not UI adapters.
const libraryTarget=()=>({'main::Fixture':{entries:[{id:'entry-target',title:'Target entry',apiRatings:{},derivedRatings:{}}],dataType:'graphicNovels',folderView:{root:'all',chain:[],expanded:false}}});
const connectionTarget=()=>[{linkId:'core-new',libraryEntryId:'entry-target',category:'Fixture',workspace:'main'}];
const knowledgeKey='fixture_wikiEntries', knowledgeTarget=[{id:'knowledge-target',title:'Target knowledge'}];
async function saveLibraryTarget(check){
 const lib=window.EveLibrary, state=lib.State, owner=lib.Storage, conn=lib.ConnectionsCore, storage=window.EveCoreStorage;
 check('library-owners-ready',!!state&&typeof owner.saveLibrary==='function'&&typeof conn.setAll==='function');
 check('library-empty-before-write',Object.keys(state.getAllLibraries()).length===0&&conn.getAll().length===0);
 state.setAllLibraries({'main::Old':{entries:[{id:'entry-old',title:'Old entry',apiRatings:{},derivedRatings:{}}],dataType:'graphicNovels'}});
 check('library-source-ack',(await owner.saveLibrary({skipBackup:true}))===true);
 check('connections-source-ack',(await conn.setAll([{linkId:'core-new',libraryEntryId:'entry-old',workspace:'main'}],{immediate:true}))===true);
 state.setAllLibraries(libraryTarget());
 const original=storage.saveJson;storage.saveJson=function(key,...args){if(['eveLibraryData','eveLibraryConnections'].includes(key))return Promise.resolve(false);return original.call(this,key,...args);};
 try {
  check('library-rejected-target',(await owner.saveLibrary({skipBackup:true}))===false);
  check('connections-rejected-target',(await conn.setAll(connectionTarget(),{immediate:true}))===false);
 } finally {storage.saveJson=original;}
 check('library-target-retry',(await owner.saveLibrary({skipBackup:true}))===true);
 check('connections-target-retry',(await conn.saveConnections({immediate:true}))===true);
 check('library-target-raw',equal(await window.IDBStore.get('core_eveLibraryData'),libraryTarget()));
 check('connections-target-raw',equal(await window.IDBStore.get('core_eveLibraryConnections'),connectionTarget()));
 localStorage.setItem(knowledgeKey,JSON.stringify(knowledgeTarget));
 check('knowledge-target-raw',equal(JSON.parse(localStorage.getItem(knowledgeKey)),knowledgeTarget));
}
const ownerExpected=()=>Object.fromEntries([...coreRows(),['eveLibraryData',libraryTarget()],['eveLibraryConnections',connectionTarget()]]);
async function ownerWitness(check){
 const storage=window.EveCoreStorage,db=window.IDBStore,expected=ownerExpected(),verify=x=>storage.verifyOwnerPersistence(x);
 check('owner-witness-complete',(await verify(expected)).ok===true);
 const missing={...expected};delete missing.eveLibraryData;
 check('owner-witness-missing-key',!(await verify(missing)).ok);
 const two=[...expected.eveV22QuickPins,{id:'fixture-second'}];await db.set('core_eveV22QuickPins',two);
 try {check('owner-witness-array-order',!(await verify({...expected,eveV22QuickPins:two.slice().reverse()})).ok);} finally {await db.set('core_eveV22QuickPins',expected.eveV22QuickPins);}
 const cfg=Object.fromEntries(Object.entries(expected.eveV22Config).reverse());
 check('owner-witness-object-order',(await verify({...expected,eveV22Config:cfg})).ok===true);
 await db.set('core_eveLibraryData',{});
 try {check('owner-witness-stale-bytes',!(await verify(expected)).ok);} finally {await db.set('core_eveLibraryData',expected.eveLibraryData);}
 localStorage.setItem('eveLibraryData','{}');
 try {check('owner-witness-fallback',!(await verify(expected)).ok);} finally {localStorage.removeItem('eveLibraryData');}
 storage._memoryFallback.eveLibraryData={};
 try {check('owner-witness-memory',!(await verify(expected)).ok);} finally {delete storage._memoryFallback.eveLibraryData;}
 const status=storage._status;storage._status={...status,degraded:true};
 try {check('owner-witness-degraded',!(await verify(expected)).ok);} finally {storage._status=status;}
 let release;const wait=new Promise(r=>release=r),pending=storage._enqueueWrite('eveLibraryData',()=>wait);
 try {check('owner-witness-pending-write',!(await verify(expected)).ok);} finally {release(true);await pending;}
 check('owner-witness-queue-drained',!storage._writeQueue.eveLibraryData&&(await verify(expected)).ok);
 try {await storage._enqueueWrite('eveLibraryData',()=>Promise.reject(Error('fixture rejected')));} catch {}
 check('owner-witness-rejected-queue',!storage._writeQueue.eveLibraryData&&(await verify(expected)).ok);
 let release2;const wait2=new Promise(r=>release2=r),old=storage._enqueueWrite('eveLibraryData',()=>true),newer=storage._enqueueWrite('eveLibraryData',()=>wait2);
 try {await old;check('owner-witness-newer-owner',!!storage._writeQueue.eveLibraryData&&!(await verify(expected)).ok);} finally {release2(true);await newer;}
 const get=db.get;let triggered=false;db.get=async function(...args){if(!triggered){triggered=true;await storage._enqueueWrite('eveLibraryData',()=>true);}return get.apply(this,args);};
 try {check('owner-witness-enqueue-during-read',!(await verify(expected)).ok);} finally {db.get=get;}
 db.get=async()=>{throw Error('fixture read rejected');};
 try {check('owner-witness-read-error',!(await verify(expected)).ok);} finally {db.get=get;}
 let reads=0;db.get=async function(...args){if(++reads===8)return [];return get.apply(this,args);};
 try {check('owner-witness-second-pass-drift',!(await verify(expected)).ok);} finally {db.get=get;}
 check('owner-witness-invalid-json',!(await verify({...expected,eveV22Config:{invalid:undefined}})).ok);
 const set=db.set;let writes=0;db.set=async function(...args){writes++;return set.apply(this,args);};
 try {check('owner-witness-read-only',(await verify(expected)).ok&&writes===0);} finally {db.set=set;}
 check('owner-witness-final',(await verify(expected)).ok===true);
}
async function ownerFlush(check){
 const s=window.EveCoreStorage,db=window.IDBStore,lib=window.EveLibrary,expected=ownerExpected(),flush=()=>s.flushOwnerPersistence(expected);
 const captured=s.captureOwnerPersistence();captured.eveV22Data[0].title='detached';
 check('owner-flush-detached-capture',window.links[0].title==='Core durable');
 const original=s.saveJson;let writes=0;s.saveJson=function(...args){writes++;return original.apply(this,args);};
 try {check('owner-flush-preflight-mismatch',!(await s.flushOwnerPersistence({...expected,eveV22Data:[]})).ok&&writes===0);}finally{s.saveJson=original;}
 saveData({skipRender:true,skipSuggestions:true});saveConfig();lib.ConnectionsCore.saveConnections();
 check('owner-flush-deferred-owners',(await flush()).ok===true);
 const reject=async (key,tag,action)=>{
  s.saveJson=function(k,...args){return k===key?Promise.resolve(false):original.call(this,k,...args);};
  try{await action();check(tag,!(await flush()).ok);}finally{s.saveJson=original;}
 };
 await reject('eveLibraryData','owner-flush-rejected-library',async()=>{});
 await reject('eveLibraryConnections','owner-flush-rejected-connections',async()=>{});
 // Force the existing owner baseline dirty without changing expected contents.
 await reject('eveV22Data','owner-flush-rejected-core',async()=>{window.links=[];await saveData({immediate:true,skipRender:true,skipSuggestions:true});window.links=expected.eveV22Data;});
 window.config={theme:'light'};await saveConfig({immediate:true});window.config=expected.eveV22Config;
 await reject('eveV22Config','owner-flush-rejected-config',async()=>{});
 check('owner-flush-retry',(await flush()).ok===true);
 await db.set('core_eveV22Data',[]);
 try {check('owner-flush-stale-raw-held',!(await flush()).ok);}finally{await db.set('core_eveV22Data',expected.eveV22Data);}
 const save=lib.Storage.saveLibrary;let release,entered;const waiting=new Promise(r=>release=r),started=new Promise(r=>entered=r);
 lib.Storage.saveLibrary=async function(...args){entered();await waiting;return save.apply(this,args);};
 const first=flush();try{await started;check('owner-flush-concurrent-held',!(await flush()).ok);window.links=[];release();check('owner-flush-live-drift-held',!(await first).ok);}finally{release();await first;lib.Storage.saveLibrary=save;window.links=expected.eveV22Data;}
 check('owner-flush-final',(await flush()).ok===true&&(await s.verifyOwnerPersistence(expected)).ok===true);
}
// Keep this witness in the isolated core fixture. AudioFlix is not participating.
async function interruptedOwnerReadback(check){
 const baseline=ownerExpected(), amended=title=>baseline.eveV22Data.map(row=>({...row,title}));
 const restored={...baseline,eveV22Data:amended('Restored core data')};
 const newer={...baseline,eveV22Data:amended('Newer core edit')};
 const original=window.saveData, store=window.EveDataStore;
 const options={immediate:true,skipRender:true,skipSuggestions:true};
 const frame=document.createElement('iframe');frame.hidden=true;
 let generation='fixture-baseline', coreAck=false, syncs=0;
 try{
  window.links=restored.eveV22Data;
  window.config={...baseline.eveV22Config,theme:'light'};
  window.saveData=async function(...args){
   coreAck=await original.apply(this,args);
   generation='fixture-competing';
   return coreAck;
  };
  window.EveDataStore={...store,ModularSync:{
   captureRestoreGeneration:()=>generation,
   prepareRestoreGenerationGuard:async()=>async()=>({ok:true}),
   getStoreOperationMode:async()=>'transaction-v3',
   syncNow:async()=>{syncs++;return {ok:true};}
  }};
  const result=await window.EveDataTransfer.persistRestoredState();
  check('partial-restore-stops-after-core-ack',result.ok===false&&coreAck===true&&syncs===0);
  await new Promise((resolve,reject)=>{
   frame.onload=resolve;frame.onerror=reject;frame.src='/';document.body.appendChild(frame);
  });
  const fresh=frame.contentWindow, storage=fresh.EveCoreStorage;
  const ready=await storage.canUseIndexedDb();
  const verify=expected=>storage.verifyOwnerPersistence(fresh.JSON.parse(JSON.stringify(expected)));
  const mixed=await verify(restored);
  check('partial-restore-fresh-exact-mixed-state',ready&&fresh.links.length===0&&mixed.ok===true);
  check('partial-restore-fresh-refuses-predecessor',(await verify(baseline)).reason==='owner-readback-mismatch');
  window.links=newer.eveV22Data;
  const changed=await original.call(window,options);
  check('partial-restore-fresh-refuses-after-newer-edit',changed===true&&(await verify(restored)).reason==='owner-readback-mismatch'
    &&(await verify(newer)).ok===true&&syncs===0);
 }finally{
  frame.remove();window.saveData=original;window.EveDataStore=store;
  window.links=baseline.eveV22Data;window.config=baseline.eveV22Config;
 }
 // Reset only synthetic inputs so the established reload checks stay unchanged.
 check('partial-restore-fixture-reset',await original.call(window,options)===true
  &&(await window.EveCoreStorage.verifyOwnerPersistence(baseline)).ok===true);
}
async function bootReadback(check){
 const lib=window.EveLibrary, storage=window.EveCoreStorage, expected=coreRows();
 check('boot-core-loader-ready',typeof loadData==='function'&&!window.__eveCoreDataLoaded);
 check('boot-core-ack',(await loadData())===true&&window.__eveCoreDataLoaded===true&&window.__eveCoreDataLoading===false);
 check('boot-links',equal(window.links,expected[0][1]));
 check('boot-folders',equal(window.bookmarkFolders,expected[1][1]));
 check('boot-pins',equal(window.quickPins,expected[2][1]));
 check('boot-detached',equal(window.constellationDetachedChains,expected[3][1]));
 check('boot-config-owned-values',Object.entries(expected[4][1]).every(([key,value])=>equal(window.config[key],value)));
 check('boot-no-welcome',window.links.length===1&&window.__eveLastCoreDataLoadSummary.realLinkCount===1);
 check('boot-core-raw-unchanged',(await Promise.all(expected.map(async ([key,value])=>equal(await window.IDBStore.get('core_'+key),value)))).every(Boolean));
 check('boot-library-empty-before-hydrate',Object.keys(lib.State.getAllLibraries()).length===0&&lib.ConnectionsCore.getAll().length===0);
 check('boot-library-hydrated',equal(await lib.Storage.loadLibrary({initialOnly:true}),libraryTarget()));
 check('boot-connections-hydrated',equal(await lib.ConnectionsCore.loadConnections({initialOnly:true}),connectionTarget()));
 check('boot-library-raw-unchanged',equal(await window.IDBStore.get('core_eveLibraryData'),libraryTarget()));
 check('boot-connections-raw-unchanged',equal(await window.IDBStore.get('core_eveLibraryConnections'),connectionTarget()));
 check('boot-knowledge-survives',equal(JSON.parse(localStorage.getItem(knowledgeKey)),knowledgeTarget));
 check('boot-no-fallback',storage.getStatus().backend==='indexeddb'&&!storage.getStatus().degraded);
 check('boot-owner-witness',(await storage.verifyOwnerPersistence(ownerExpected())).ok===true);
}
window.runProbe=async function(){
 const rows=[],check=(name,v)=>{rows.push({name,pass:!!v});if(!v)throw Error(name);};
 try{
  const storage=window.EveCoreStorage;check('core-owner-ready',!!storage&&typeof saveData==='function'&&typeof saveConfig==='function'&&await storage.canUseIndexedDb());
  check('core-fresh-no-seed',(await window.IDBStore.get('core_eveV22Data'))===undefined);
    await legacyJsonMigration(check);
    await legacyTextMigration(check);
  const values=coreRows();[window.links,window.bookmarkFolders,window.quickPins,window.constellationDetachedChains,window.config]=values.map(x=>x[1]);
  const original=storage.saveJson;let attempts=0;storage.saveJson=function(key,...args){if(key==='eveV22BookmarkFolders'&&++attempts===1)return Promise.resolve(false);return original.call(this,key,...args);};
  try{
   check('core-reject-partial',(await saveData({immediate:true,skipRender:true,skipSuggestions:true}))===false);
   check('core-failed-section-absent',(await window.IDBStore.get('core_eveV22BookmarkFolders'))===undefined);
   check('core-identical-retry',(await saveData({immediate:true,skipRender:true,skipSuggestions:true}))===true&&attempts===2);
   check('core-clean-no-rewrite',(await saveData({immediate:true,skipRender:true,skipSuggestions:true}))===true&&attempts===2);
  }finally{storage.saveJson=original;}
  check('core-config-ack',(await saveConfig({immediate:true}))===true);
  await coreReadback(check,'core-main');
  await saveLibraryTarget(check);
  await ownerWitness(check);
  await ownerFlush(check);
  await interruptedOwnerReadback(check);
  return {status:'QUALIFIED',rows,findings:[],requests:[],timings:[]};
 }catch(e){return {status:'FAIL',rows,findings:[],requests:[],error:String(e)};}
};
window.runReloadProbe=async function(){
 const rows=[],check=(name,v)=>{rows.push({name,pass:!!v});if(!v)throw Error(name);};
 try{
  check('core-reload-empty-globals',window.links.length===0&&Object.keys(window.config).length===0);
  await coreReadback(check,'core-reload');
  await bootReadback(check);
  return {status:'QUALIFIED',rows,requests:[]};
 }catch(e){return {status:'FAIL',rows,requests:[],error:String(e)};}
};
