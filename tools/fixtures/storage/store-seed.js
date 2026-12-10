(() => {
 function seedStoreFixture() {
 const copy=x=>JSON.parse(JSON.stringify(x));
 const seed=copy(window.fixture);
 {seed.audioflix={music:[{id:'m1',title:'Track',url:'https://example.invalid/track',folder:'Music',localPath:'fixture/track.mp3',classifiers:['Test']}],soundboard:[],musicFolders:['Music'],musicGroups:['Group'],musicGroupMap:{m1:['Group']},durabilityRevision:3,durabilityUpdatedAt:1700000000000};seed.knowledge={scopedStorage:{test:{wikiEntries:[{id:'k1',title:'Fixture'}]}}};}
 window.config={...seed.bookmarks.config,audioflix:seed.audioflix};window.links=seed.bookmarks.links;window.bookmarkFolders=seed.bookmarks.folders;window.quickPins=seed.bookmarks.pins;
 window.eveState={get config(){return window.config;},get links(){return window.links;},set links(v){window.links=v;},get bookmarkFolders(){return window.bookmarkFolders;},get quickPins(){return window.quickPins;}};
 // Selection uses a canonical starting layout so strict review compares exact owned sections.
 if(['selection-store','selection-native'].includes(window.fixtureLane)){
  for(const link of seed.bookmarks.links){
   const key=link.workspace+'::'+link.category;
   seed.library.categories[key]={entries:[{id:'entry-'+link.id,title:'Target '+link.title,apiRatings:{},derivedRatings:{}}],dataType:'graphicNovels',folderView:{root:'all',chain:[],expanded:false}};
  }
  window.EveLibrary.State.setAllLibraries(seed.library.categories);
 }else window.EveLibrary={State:{getAllLibraries:()=>seed.library.categories,setCategoryLibrary:(name,data)=>{seed.library.categories[name]=data;}},Connections:seed.library.connections};
 for(const [context,bucket] of Object.entries(seed.knowledge.scopedStorage||{}))for(const [key,value] of Object.entries(bucket))localStorage.setItem(context==='__global__'?key:context+'_'+key,JSON.stringify(value));
 }
 if(['selection-store','selection-native'].includes(window.fixtureLane)){
  window.links=[];window.config={};window.bookmarkFolders={};window.quickPins=[];window.constellationDetachedChains={};
  window.eveState={get config(){return window.config;},get links(){return window.links;},set links(v){window.links=v;},get bookmarkFolders(){return window.bookmarkFolders;},get quickPins(){return window.quickPins;}};
  const core=window.EveLibrary.ConnectionsCore;
  window.EveLibrary.ConnectionsAPI={getAll:core.getAll,setAll:core.setAll};
  window.seedStoreFixture=seedStoreFixture;
 }else seedStoreFixture();
})();
