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
}
window.runProbe=async function(){
 const rows=[],check=(name,v)=>{rows.push({name,pass:!!v});if(!v)throw Error(name);};
 try{
  const storage=window.EveCoreStorage;check('core-owner-ready',!!storage&&typeof saveData==='function'&&typeof saveConfig==='function'&&await storage.canUseIndexedDb());
  check('core-fresh-no-seed',(await window.IDBStore.get('core_eveV22Data'))===undefined);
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
