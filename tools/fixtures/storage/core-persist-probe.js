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
  return {status:'QUALIFIED',rows,findings:[],requests:[],timings:[]};
 }catch(e){return {status:'FAIL',rows,findings:[],requests:[],error:String(e)};}
};
window.runReloadProbe=async function(){
 const rows=[],check=(name,v)=>{rows.push({name,pass:!!v});if(!v)throw Error(name);};
 try{
  check('core-reload-empty-globals',window.links.length===0&&Object.keys(window.config).length===0);
  await coreReadback(check,'core-reload');
  return {status:'QUALIFIED',rows,requests:[]};
 }catch(e){return {status:'FAIL',rows,requests:[],error:String(e)};}
};
