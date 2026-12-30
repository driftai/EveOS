'use strict';
// Permanent offline regression contracts for modular state synchronization.
// Each test owns a fresh VM and mocked transport; no live state or network access.
const assert=require('node:assert/strict'), fs=require('node:fs'), path=require('node:path'), vm=require('node:vm');
const { test } = require('node:test');
const root = path.resolve(__dirname, '../..');
const base=path.join(root,'js/modules/features/modular-state-sync');
const syncPath=path.join(base,'modular-state-sync.engine.sync.js'), sync=fs.readFileSync(syncPath,'utf8');
const runtimePath=path.join(base,'modular-state-sync.engine.runtime.js'), runtime=fs.readFileSync(runtimePath,'utf8');
function harness(status){
 const requests=[],warnings=[],timers=[],mutations=[],applies=[];let value='initial',remote=status,incoming={value:'remote'};
 const state={lastUploadedHash:'',lastSyncedLocalHash:'',remoteSignature:'',syncInFlight:false};
 const ns={sharedReady:true,state,constants:{CONFLICT_LOCAL_WINS:'local-wins',MUTATION_DEBOUNCE_MS:50},
  isHttpContext:()=>true,isEnabled:()=>true,ensureConfigDefaults(){},getIntervalMs:()=>1000,
  inspectTransactionRecovery:async()=>({ok:true,pending:null}),
  captureStatePayloadAsync:async()=>({hash:value,json:JSON.stringify({value})}),
  isLocalDirty:h=>h!==state.lastSyncedLocalHash,shouldRunIdleRemoteCheck:()=>true,getConflictStrategy:()=>ns.strategy||'remote-wins',
  getRemoteStatus:async()=>{requests.push('status');if(remote instanceof Error)throw remote;return remote;},
  requestJson:async(url,opts)=>{requests.push(url);if(url.endsWith('/save'))return {ok:true,payload:{ok:true,status:{signature:'saved'}}};if(url.endsWith('/load'))return {ok:true,payload:{ok:true,state:incoming,status:{signature:'remote'}}};throw Error('unexpected request');},
  getStore:()=>({applyState(s){applies.push(s);value=s.value;return true;}}),hashState:s=>s.value,refreshUiAfterRemoteApply(){},invalidateLocalStateHash(){}};
 const window={EveDataStore:{_modularSync:ns},__eveCoreDataLoaded:true,addEventListener:(name,fn)=>mutations.push(name)};
 const ctx=vm.createContext({window,console:{warn:(...a)=>warnings.push(a[0]),log(){}},setInterval:(fn)=>{timers.push(fn);return timers.length;},clearInterval(){},setTimeout:()=>1,clearTimeout(){},Date});
 vm.runInContext(sync,ctx,{filename:syncPath});vm.runInContext(runtime,ctx,{filename:runtimePath});
 return {ns,state,requests,applies,timers,mutations,warnings,window,setIncoming:x=>{incoming=x;},setStatus:x=>{remote=x;},edit:x=>{value=x;},saves:()=>requests.filter(x=>x.endsWith('/save')).length};
}
test('startup-rejection-is-contained-and-polling-armed', async () => {
    const h=harness(new TypeError('Failed to fetch'));
    await h.ns.init();
    assert.equal(h.saves(),0);
    assert.equal(h.timers.length,1);
    assert.equal(h.mutations.length,1);
    assert.equal(h.state.lastUploadedHash,'');
    assert.equal(h.requests.length,1);
});
test('null-status-no-initial-save', async () => {
    const h=harness(null);
    await h.ns.syncCycle();
    assert.equal(h.saves(),0);
    assert.equal(h.state.syncInFlight,false);
    assert.equal(h.state.lastUploadedHash,'');
});
test('null-status-no-dirty-save-with-baseline', async () => {
    const h=harness(null);
    h.state.lastSyncedLocalHash='older';
    h.state.remoteSignature='old';
    await h.ns.syncCycle();
    assert.equal(h.saves(),0);
    assert.equal(h.state.remoteSignature,'old');
});
test('unknown-status-no-save', async () => {
    for(const s of [{},{fileCount:1},{fileCount:1,signature:''},{fileCount:0,signature:0},{signature:'   '}]){const h=harness(s);await h.ns.bootstrap();await h.ns.syncCycle();assert.equal(h.saves(),0);}
});
test('rejected-status-no-write', async () => {
    const h=harness(new TypeError('Failed to fetch'));
    await h.ns.syncCycle();
    assert.equal(h.saves(),0);
    assert.equal(h.state.syncInFlight,false);
});
test('confirmed-empty-initializes', async () => {
    const h=harness({fileCount:0,signature:''});
    await h.ns.bootstrap();
    assert.equal(h.saves(),1);
    assert.equal(h.state.lastUploadedHash,'initial');
});
test('null-startup-recovers-to-existing-remote', async () => {
    const h=harness(null);
    await h.ns.init();
    assert.equal(h.saves(),0);
    assert.equal(h.timers.length,1);
    h.setStatus({fileCount:1,signature:'remote'});
    await h.ns.syncCycle();
    assert.equal(h.applies.length,1);
    assert.equal(h.saves(),0);
    assert.equal(h.state.lastSyncedLocalHash,'remote');
});
test('network-rejection-recovers-to-empty', async () => {
    const h=harness(new TypeError('Failed to fetch'));
    await h.ns.init();
    h.setStatus({fileCount:0,signature:''});
    await h.ns.syncCycle();
    assert.equal(h.saves(),1);
});
test('signature-without-count-pulls-instead-of-saving', async () => {
    const h=harness({signature:'remote'});
    await h.ns.bootstrap();
    assert.equal(h.applies.length,1);
    assert.equal(h.saves(),0);
});
test('remote-wins-conflict-preserved', async () => {
    const h=harness({fileCount:1,signature:'remote'});
    h.state.remoteSignature='old';
    h.state.lastSyncedLocalHash='older';
    await h.ns.syncCycle();
    assert.equal(h.applies.length,1);
    assert.equal(h.saves(),0);
});
test('local-wins-conflict-preserved', async () => {
    const h=harness({fileCount:1,signature:'remote'});
    h.ns.strategy='local-wins';
    h.state.remoteSignature='old';
    h.state.lastSyncedLocalHash='older';
    await h.ns.syncCycle();
    assert.equal(h.applies.length,0);
    assert.equal(h.saves(),1);
});
test('status-unavailable-preserves-local-edit-for-recovery', async () => {
    const h=harness(null);
    h.state.lastSyncedLocalHash='older';
    h.state.remoteSignature='old';
    h.edit('newest');
    await h.ns.syncCycle();
    assert.equal(h.saves(),0);
    h.setStatus({fileCount:1,signature:'old'});
    await h.ns.syncCycle();
    assert.equal(h.saves(),1);
    assert.equal(h.state.lastUploadedHash,'newest');
});
test('destructive-empty-remote-protection-preserved', async () => {
    const h=harness({fileCount:1,signature:'remote'});
    h.window.eveState={links:[{title:'Important',url:'https://example.invalid'}]};
    await h.ns.bootstrap();
    assert.equal(h.applies.length,0);
    assert.equal(h.state.rejectedRemoteReason,'empty-remote');
    assert.equal(h.saves(),1);
});
test('destructive-bookmark-shrink-protection-preserved', async () => {
    const h=harness({fileCount:1,signature:'remote'});
    const links=Array.from({length:30},(_,i)=>({title:'link'+i,url:'https://example.invalid/'+i}));
    h.window.eveState={links};
    h.setIncoming({value:'remote',links:links.slice(0,1)});
    await h.ns.bootstrap();
    assert.equal(h.applies.length,0);
    assert.equal(h.state.rejectedRemoteReason,'destructive-shrink');
    assert.equal(h.saves(),1);
});
test('destructive-audioflix-shrink-protection-preserved', async () => {
    const h=harness({fileCount:1,signature:'remote'});
    h.window.eveState={config:{audioflix:{music:Array(30).fill({id:'m'})}}};
    h.setIncoming({value:'remote',audioflix:{music:[{id:'m'}]}});
    await h.ns.bootstrap();
    assert.equal(h.applies.length,0);
    assert.equal(h.state.rejectedRemoteReason,'destructive-audioflix-shrink');
    assert.equal(h.saves(),1);
});
test('failed-load-does-not-authorize-fallback-save', async () => {
    const h=harness({fileCount:1,signature:'remote'});
    h.ns.requestJson=async(url)=>{h.requests.push(url);throw new TypeError('Failed to fetch')};
    await h.ns.init();
    assert.equal(h.saves(),0);
    assert.equal(h.state.lastUploadedHash,'');
    assert.equal(h.timers.length,1);
});

test('armed-polling-callback-recovers-after-rejection', async () => {
    const h = harness(new TypeError('Failed to fetch'));
    await h.ns.init();
    assert.equal(h.saves(), 0);
    assert.equal(h.timers.length, 1);
    h.setStatus({ fileCount: 0, signature: '' });
    h.timers[0]();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(h.saves(), 1);
    assert.equal(h.state.lastUploadedHash, 'initial');
    assert.equal(h.state.syncInFlight, false);
});

// Transaction-v3 conditional authority and conflict preservation.
{
const dir=base;
const sourcePath=n=>path.join(dir,'modular-state-sync.'+n+'.js'), source=n=>fs.readFileSync(sourcePath(n),'utf8');
const gen=(n=1,b='a')=>`v3:${b.repeat(64)}:${n}:${String(n).repeat(64)}`;
const absent=`v3:${'a'.repeat(64)}:absent`,header='X-Eve-Expected-Generation';
function recoveryStorage() {
  const data=new Map(), local=new Map();let seq=0,fail=false,failWrite=false;
  return {data,fail:v=>fail=v,failWrite:v=>failWrite=v,storage:{getItem:k=>local.get(k)??null,setItem:(k,v)=>local.set(k,String(v))},
    crypto:{getRandomValues:a=>{a.fill(++seq);return a;}},
    db:{isAvailable:()=>!fail,get:async k=>fail?undefined:structuredClone(data.get(k)),
      hasKey:async k=>fail?null:data.has(k),
      keys:async()=>[...data.keys()],setIf:async(k,v,accept,options={})=>{
        if(fail||failWrite||options.absentKeys?.some(key=>data.has(key)))return false;
        const prior=structuredClone(data.get(k));if(!accept(prior))return false;
        if(options.backupKey)data.set(options.backupKey,prior);data.set(k,structuredClone(v));return true;
      }}};
}
function fixture({local='base',remote='base',token=gen(),initial=false,recovery=recoveryStorage()}={}){
  let value=local,rv=remote,g=token, poll={protocol:'transaction-v3',changeHint:'hint',savePrecondition:false};
  const requests=[],writes=[],applies=[];let onLoad=()=>{},onSave=()=>{},onApply=()=>{},failSave=false,badAck=false,throwSave=false;
  const state={lastSyncedLocalHash:initial?'':'base',lastUploadedHash:initial?'':'base',localStateEpoch:0,transactionProtocol:!initial,transactionGeneration:initial?'':gen()};
  const edit=v=>{value=v;state.localStateEpoch++;};
  const ns={state,sharedReady:true,engineReady:true,constants:{},isHttpContext:()=>true,isEnabled:()=>true,
    captureStatePayloadAsync:async()=>({hash:value,json:JSON.stringify({value})}),isLocalDirty:h=>h!==state.lastSyncedLocalHash,
    shouldRunIdleRemoteCheck:()=>true,getRemoteStatus:async()=>poll,
    requestJson:async(url,opts={})=>{requests.push(url);if(url.endsWith('/load')){onLoad();return {ok:true,payload:{ok:true,state:rv===null?null:{value:rv},status:{protocol:'transaction-v3',generation:g,storeRootWitness:'source'}}};}
      if(url.endsWith('/save')){writes.push(opts);onSave();if(throwSave)throw Error('lost reply');if(failSave)return {ok:false,status:409,payload:{ok:false,code:'STALE_GENERATION'}};
        assert.equal(opts.headers[header],g);rv=JSON.parse(opts.body).value;g=gen(3);return {ok:true,payload:{ok:true,status:{protocol:'transaction-v3',generation:badAck?undefined:g}}};}throw Error('unexpected '+url);},
    getStore:()=>({captureState:()=>({value}),applyState(s){applies.push(s.value);edit(s.value);onApply();return true;}}),
    transactionWireJson:j=>j,transactionPayload:x=>x,transactionEquivalent:(a,b)=>JSON.stringify(a)===JSON.stringify(b),hashState:s=>s.value,refreshUiAfterRemoteApply(){},invalidateLocalStateHash(){state.localStateEpoch++;},withOperationMonitor:fn=>fn()};
  const ctx=vm.createContext({window:{EveDataStore:{_modularSync:ns},IDBStore:recovery.db,localStorage:recovery.storage,crypto:recovery.crypto},console:{warn(){}},Date,setTimeout:()=>0});
  for(const name of ['engine.sync','api.context.sync','api.store'])vm.runInContext(source(name),ctx,{filename:sourcePath(name)});
  return {ns,state,writes,applies,requests,edit,recovery,value:()=>value,remote:v=>{rv=v;g=gen(2);},setToken:t=>{g=t;},poll:s=>poll=s,loadHook:f=>onLoad=f,saveHook:f=>onSave=f,applyHook:f=>onApply=f,reject:()=>failSave=true,badAck:()=>badAck=true,lost:()=>throwSave=true};
}

 function wireFixture(derive) {
   const window={EveModularCaptureCache:{create:()=>({})},EveAudioflixStateRecovery:derive?{captureStructure:derive}:undefined};
   const ctx=vm.createContext({window,console,Date});
   for(const name of ['capture.codec','shared'])vm.runInContext(source(name),ctx,{filename:sourcePath(name)});
   return window.EveDataStore._modularSync.transactionWireJson;
 }
 test('wire removes only verified recovery derivative',()=>{const wire=wireFixture(a=>({ids:a.music.map(x=>x.id)}));const owned={metadata:{},audioflix:{music:[{id:'x',folder:'kept'}]},unknown:{kept:1}};assert.deepEqual(JSON.parse(wire(JSON.stringify({...owned,audioflixStructure:{ids:['x']}}))),owned);});
 test('wire retains raw owned payload and handles null derivative',()=>{const wire=wireFixture();const raw='{ "audioflix": {"music":[]} }';assert.equal(wire(raw),raw);assert.deepEqual(JSON.parse(wire('{"audioflix":{"music":[]},"audioflixStructure":null}')),JSON.parse(raw));});
 test('wire refuses unverified derivative rather than dropping data',()=>{const wire=wireFixture(a=>({ids:[]}));assert.throws(()=>wire('{"audioflix":{"music":[]},"audioflixStructure":{"ids":["unexpected"]}}'),/Unverified/);});
 test('wire accepts regenerated root timestamp only',()=>{const wire=wireFixture(a=>({savedAt:22,items:a.music,other:{savedAt:7}}));const owned={audioflix:{music:[{id:'x'}]}};const derived={savedAt:11,items:owned.audioflix.music,other:{savedAt:7}};assert.deepEqual(JSON.parse(wire(JSON.stringify({...owned,audioflixStructure:derived}))),owned);for(const bad of [{...derived,savedAt:'11'},{...derived,savedAt:-1},{...derived,other:{savedAt:8}},{...derived,items:[]}])assert.throws(()=>wire(JSON.stringify({...owned,audioflixStructure:bad})),/Unverified/);});
 test('transaction identity describes owned wire, not derivative timestamp',()=>{const window={EveModularCaptureCache:{create:()=>({})},EveAudioflixStateRecovery:{captureStructure:a=>({savedAt:33,ids:a.music.map(x=>x.id)})}};const ctx=vm.createContext({window,console,Date});for(const name of ['capture.codec','shared'])vm.runInContext(source(name),ctx,{filename:sourcePath(name)});const ns=window.EveDataStore._modularSync;const owned={audioflix:{music:[{id:'x'}]},bookmarks:{config:{savedAt:10}}};const make=(state,time)=>ns.transactionPayload({json:JSON.stringify({...state,audioflixStructure:{savedAt:time,ids:['x']}}),hash:'raw'});const a=make(owned,1),b=make(owned,2);assert.equal(a.hash,b.hash);assert.equal(a.hash,ns.hashState(owned));assert.deepEqual(JSON.parse(a.json),owned);assert.notEqual(make({...owned,bookmarks:{config:{savedAt:11}}},3).hash,a.hash);});
 test('exact conditional save',async()=>{const h=fixture({local:'edit'});await h.ns.syncCycle();assert.equal(h.writes.length,1);assert.equal(h.writes[0].headers[header],gen());assert.equal(h.state.transactionGeneration,gen(3));assert.equal(h.state.lastSyncedLocalHash,'edit');});
 test('conflict no automatic retry',async()=>{const h=fixture({local:'edit'});h.reject();await h.ns.syncCycle();await h.ns.syncCycle();assert.equal(h.writes.length,1);assert.equal(h.value(),'edit');assert.ok(h.state.transactionConflict);});
 test('dirty remote pull preserved',async()=>{const h=fixture({local:'edit',remote:'remote'});h.setToken(gen(2));await h.ns.pullRemoteState(true);assert.equal(h.applies.length,0);assert.equal(h.value(),'edit');assert.equal(h.writes.length,0);});
 test('mutation during load preserved',async()=>{const h=fixture({remote:'remote'});h.loadHook(()=>h.edit('new'));await h.ns.pullRemoteState(true);assert.equal(h.applies.length,0);assert.equal(h.value(),'new');});
 test('unbased unequal local retained',async()=>{const h=fixture({local:'edit',remote:'other',initial:true});await h.ns.bootstrap();assert.equal(h.applies.length,0);assert.equal(h.writes.length,0);assert.ok(h.state.transactionConflict);});
 test('equal bootstrap binds load not poll',async()=>{const h=fixture({initial:true});h.poll({protocol:'transaction-v3',generation:gen(9),changeHint:'advisory'});await h.ns.bootstrap();assert.equal(h.state.transactionGeneration,gen());assert.equal(h.writes.length,0);});
 test('absent load initializes conditionally',async()=>{const h=fixture({initial:true,remote:null,token:absent});await h.ns.bootstrap();assert.equal(h.writes[0].headers[header],absent);});
 test('missing generation fails closed',async()=>{const h=fixture({initial:true,token:'bad'});await h.ns.bootstrap();assert.equal(h.writes.length,0);assert.equal(h.applies.length,0);});
 test('remote selection change not rebound',async()=>{const h=fixture();h.setToken(gen(2,'b'));await h.ns.pullRemoteState(true);assert.equal(h.state.transactionGeneration,gen());assert.equal(h.state.transactionConflict,'selection-changed');});
 test('protocol downgrade blocks writes',async()=>{const h=fixture({local:'edit'});h.poll({signature:'legacy'});await h.ns.syncCycle();assert.equal(h.writes.length,0);});
 test('unreadable downgrade fence is held without inventing a transaction',async()=>{
    const h=fixture({initial:true,local:'edit'}), storage=h.recovery.storage, read=storage.getItem;
    h.poll({signature:'legacy'});
    const fault=()=>{throw Object.assign(Error('Synthetic storage unavailable'),{name:'SecurityError'});};
    storage.getItem=fault;
    assert.equal(await h.ns.getStoreOperationMode(),'held');
    assert.equal((await h.ns.contextSyncApi.syncNow()).ok,false);
    assert.deepEqual(h.requests,[]);
    assert.equal(h.state.transactionProtocol,false);
    storage.getItem=read;
    assert.equal(await h.ns.getStoreOperationMode(),'legacy');
    h.ns.withOperationMonitor=async fn=>{storage.getItem=fault;return fn();};
    assert.equal(await h.ns.contextSyncApi.syncNow(),false);
    assert.deepEqual(h.requests,[]);
    storage.getItem=read;
    storage.setItem('eve.modular.transaction.v3-seen','1');
    assert.equal(await h.ns.getStoreOperationMode(),'held');
 });
 test('clean remote apply',async()=>{const h=fixture({remote:'new',token:gen(2)});await h.ns.syncCycle();assert.equal(h.value(),'new');assert.equal(h.state.lastSyncedLocalHash,'new');assert.equal(h.state.transactionGeneration,gen(2));});
 test('save in-flight newer edit retained',async()=>{const h=fixture({local:'edit'});h.saveHook(()=>h.edit('newer'));await h.ns.syncCycle();assert.equal(h.state.lastSyncedLocalHash,'edit');assert.equal(h.value(),'newer');});
 test('missing save acknowledgement blocks retry',async()=>{const h=fixture({local:'edit'});h.badAck();await h.ns.syncCycle();await h.ns.syncCycle();assert.equal(h.writes.length,1);assert.equal(h.state.lastSyncedLocalHash,'base');});
 test('transport loss blocks retry',async()=>{const h=fixture({local:'edit'});h.lost();await h.ns.syncCycle();await h.ns.syncCycle();assert.equal(h.writes.length,1);});
 test('manual save shares token and conflict fence',async()=>{const h=fixture({local:'edit'});assert.equal((await h.ns.contextSyncApi.syncNow()).ok,true);assert.equal(h.writes[0].headers[header],gen());});
 test('restore save without a bound generation never loads or writes',async()=>{
    const h=fixture({local:'restored',remote:'old',initial:true});
    assert.equal((await h.ns.contextSyncApi.syncNow(true,'')).ok,false);
    assert.deepEqual(h.requests,[]);assert.equal(h.value(),'restored');
 });
 test('restore save refuses a generation changed during payload capture',async()=>{
    const h=fixture({local:'restored'});
    const capture=h.ns.captureStatePayloadAsync;
    h.ns.captureStatePayloadAsync=async()=>{h.state.transactionGeneration=gen(2,'b');return capture();};
    assert.equal((await h.ns.contextSyncApi.syncNow(true,gen())).ok,false);
    assert.deepEqual(h.requests,[]);assert.equal(h.value(),'restored');
 });
 test('bound restore save uses original conditional generation',async()=>{
    const h=fixture({local:'restored'});
    assert.equal((await h.ns.contextSyncApi.syncNow(true,gen())).ok,true);
    assert.equal(h.writes[0].headers[header],gen());
    assert.deepEqual(h.applies,[]);
 });
 test('restore settlement survives stale backend rejection and a fresh engine',async()=>{
    const h=fixture({local:'restored'});
    const calls=[];
    const window={location:{protocol:'http:',reload(){calls.push('reload');}},
        saveData:async()=>{calls.push('data');return true;},
        saveConfig:async()=>{calls.push('config');h.remote('remote-winner');return true;},
        EveDataStore:{ModularSync:{captureRestoreGeneration:()=>h.state.transactionGeneration,
            syncNow:h.ns.contextSyncApi.syncNow,getStoreOperationMode:h.ns.getStoreOperationMode,prepareRestoreGenerationGuard:h.ns.prepareRestoreGenerationGuard}}};
    h.saveHook(()=>{calls.push('conditional-save');});
    h.reject();
    const coordinatorPath=path.join(root,'js/modules/features/data-transfer/data-transfer.shared.restore.js'), coordinator=fs.readFileSync(coordinatorPath,'utf8');
    vm.runInNewContext(coordinator,{window,location:window.location},{filename:coordinatorPath});
    assert.equal((await window.EveDataTransfer.persistAndReloadAfterRestore()).ok,false);
    assert.deepEqual(calls,['data','config','conditional-save']);
    assert.equal(h.writes[0].headers[header],gen());
    const pending=(await h.ns.inspectTransactionRecovery({includeWire:true})).pending;
    assert.equal(pending.expected,gen());assert.equal(pending.wire,'{"value":"restored"}');
    const next=fixture({local:'newer-local',remote:'remote-winner',token:gen(2),initial:true,recovery:h.recovery});
    await next.ns.bootstrap();
    assert.equal((await next.ns.resolveTransactionRecovery({id:pending.id,expectedGeneration:gen(2),
        decision:'keep-reviewed-remote'})).ok,false);
    assert.equal(next.value(),'newer-local');
    assert.deepEqual(next.writes,[]);assert.deepEqual(next.applies,[]);
    assert.equal((await next.ns.inspectTransactionRecovery({includeWire:true})).pending.wire,pending.wire);
 });
 test('manual forced pull cannot discard dirty',async()=>{const h=fixture({local:'edit',remote:'other'});assert.equal(await h.ns.contextSyncApi.pullNow(true),false);assert.equal(h.applies.length,0);});
 test('competing manual save serialized',async()=>{const h=fixture({local:'edit'});await Promise.all([h.ns.contextSyncApi.syncNow(),h.ns.contextSyncApi.syncNow()]);assert.equal(h.writes.length,1);});
 test('direct incompatible operations held',async()=>{const h=fixture();for(const r of [await h.ns.setStorePath('new'),await h.ns.backupLayer(),await h.ns.importLayer(),await h.ns.contextSyncApi.normalizeBookmarkFilenames()])assert.equal(r.ok,false);assert.equal(h.requests.length,0);});
 test('post-apply divergence not a clean baseline',async()=>{const h=fixture({remote:'new',token:gen(2)});h.applyHook(()=>h.edit('later'));await h.ns.syncCycle();await h.ns.syncCycle();assert.equal(h.state.lastSyncedLocalHash,'base');assert.equal(h.state.transactionGeneration,gen());assert.equal(h.writes.length,0);assert.equal(h.value(),'later');});
 test('clean same generation canonical readback does not overwrite',async()=>{const h=fixture({remote:'canonical'});await h.ns.pullRemoteState(true);assert.equal(h.value(),'base');assert.equal(h.applies.length,0);assert.equal(h.state.lastSyncedLocalHash,'base');assert.equal(h.state.transactionConflict||'','');});
 test('dirty same generation canonical readback still held',async()=>{const h=fixture({local:'edit',remote:'canonical'});assert.equal(await h.ns.pullRemoteState(true),false);assert.equal(h.value(),'edit');assert.equal(h.applies.length,0);assert.ok(h.state.transactionConflict);});
 test('explicit equality reconciliation without replay',async()=>{const h=fixture({local:'edit'});h.reject();await h.ns.syncCycle();h.remote('edit');await h.ns.contextSyncApi.pullNow();assert.equal(h.state.transactionConflict,'');assert.equal(h.state.lastSyncedLocalHash,'edit');assert.equal(h.writes.length,1);});
 test('canonical equality permits only known metadata and object ordering',()=>{const window={EveModularCaptureCache:{create:()=>({})}};const ctx=vm.createContext({window,console,Date});for(const name of ['capture.codec','shared'])vm.runInContext(source(name),ctx,{filename:sourcePath(name)});const eq=window.EveDataStore._modularSync.transactionEquivalent;const l={metadata:{version:1,date:'2026-01-01T00:00:00Z',generator:'EveOS Unified Backup'},bookmarks:{links:[{id:'a',date:'preserve',title:'A'}],config:{b:2,a:1}}};const r={bookmarks:{config:{a:1,b:2},links:[{title:'A',date:'preserve',id:'a'}]},metadata:{version:1,date:'2026-01-02T00:00:00Z',generator:'EveOS Modular State Loader',source:'modular-state'}};assert.equal(eq(l,r),true);for(const v of [{...r,unknown:true},{...r,metadata:{...r.metadata,version:2}},{...r,metadata:{...r.metadata,future:true}},{...r,bookmarks:{...r.bookmarks,links:[{id:'a',title:'A',date:'changed'}]}},{...r,bookmarks:{...r.bookmarks,links:[]}}])assert.equal(eq(l,v),false);});
 test('canonical comparison preserves arrays, nulls and unknown object keys',()=>{const window={EveModularCaptureCache:{create:()=>({})}};const ctx=vm.createContext({window,console,Date});for(const name of ['capture.codec','shared'])vm.runInContext(source(name),ctx,{filename:sourcePath(name)});const eq=window.EveDataStore._modularSync.transactionEquivalent;assert.equal(eq({x:[1,2]},{x:[2,1]}),false);assert.equal(eq({x:null},{}),false);assert.equal(eq({x:{b:2,a:1}},{x:{a:1,b:2}}),true);});
 test('explicit exact backup holds dirty local state',async()=>{const h=fixture({local:'edit'});const r=await h.ns.backupLayer({mode:'exact-snapshot-v1',destinationPath:'new'});assert.equal(r.ok,false);assert.equal(h.requests.filter(x=>x.endsWith('/backup-layer')).length,0);});
 test('explicit exact backup checks remote generation and refuses stale',async()=>{const h=fixture({remote:'new',token:gen(2)});const r=await h.ns.backupLayer({mode:'exact-snapshot-v1',destinationPath:'new'});assert.equal(r.ok,false);assert.equal(h.requests.filter(x=>x.endsWith('/backup-layer')).length,0);assert.equal(h.state.transactionGeneration,gen());});
 test('explicit exact backup uses bounded wire and preserves baseline',async()=>{const h=fixture();const original=h.ns.requestJson;h.ns.requestJson=async(url,opts)=>{if(!url.endsWith('/backup-layer'))return original(url,opts);assert.equal(opts.headers[header],gen());assert.deepEqual(JSON.parse(opts.body),{mode:'exact-snapshot-v1',layer:'store',destinationPath:'new',overwrite:false});return {ok:true,payload:{ok:true,layer:'store',destinationPath:'new',sourceFingerprint:gen().slice(68)}};};assert.equal((await h.ns.backupLayer({mode:'exact-snapshot-v1',destinationPath:'new'})).ok,true);assert.equal(h.state.transactionGeneration,gen());assert.equal(h.state.lastSyncedLocalHash,'base');assert.equal(h.state.transactionBusy,false);});
 test('explicit exact backup refuses scoped or overwrite requests',async()=>{const h=fixture();for(const opts of [{layer:'card'},{overwrite:true},{workspaceId:'main'}])assert.equal((await h.ns.backupLayer({mode:'exact-snapshot-v1',destinationPath:'new',...opts})).ok,false);assert.equal(h.requests.length,0);});

 test('cache hash match alone cannot reconcile an unresolved conflict',async()=>{const h=fixture({local:'edit',remote:'winner',token:gen(2)});h.state.transactionConflict='save-unconfirmed';h.ns.hashState=()=>h.value();assert.equal(await h.ns.contextSyncApi.pullNow(),false);assert.equal(h.state.transactionGeneration,gen());assert.equal(h.state.lastSyncedLocalHash,'base');assert.equal(h.value(),'edit');assert.equal(h.applies.length,0);});
 test('explicit exact backup refuses unavailable status without dispatch',async()=>{const h=fixture();h.ns.getRemoteStatus=async()=>{throw Error('offline');};assert.equal((await h.ns.backupLayer({mode:'exact-snapshot-v1',destinationPath:'new'})).ok,false);assert.equal(h.requests.length,0);});

 test('journal captures exact owned bytes before dispatch and clears only on acknowledged save',async()=>{const h=fixture({local:'edit'});let witness;h.saveHook(()=>{witness=[...h.recovery.data.values()][0];});assert.equal((await h.ns.contextSyncApi.syncNow()).ok,true);assert.equal(witness.wire,'{"value":"edit"}');assert.equal(witness.expected,gen());assert.equal(witness.kind,'save');assert.equal((await h.ns.inspectTransactionRecovery()).pending,null);});
 test('durability failure holds before POST',async()=>{const h=fixture({local:'edit'});h.recovery.failWrite(true);await h.ns.syncCycle();assert.equal(h.writes.length,0);assert.ok(h.state.transactionConflict);});
 test('unreadable journal holds before contacting the backend',async()=>{
   const h=fixture({local:'edit'});h.recovery.fail(true);await h.ns.syncCycle();
   assert.equal(h.requests.length,0);
   assert.equal((await h.ns.inspectTransactionRecovery()).ok,false);
 });
 test('lost response survives new engine and blocks absent remote initialization',async()=>{const h=fixture({local:'edit'});h.lost();await h.ns.syncCycle();const pending=(await h.ns.inspectTransactionRecovery({includeWire:true})).pending;assert.equal(pending.wire,'{"value":"edit"}');const next=fixture({local:'initial',remote:null,token:absent,initial:true,recovery:h.recovery});await next.ns.bootstrap();assert.equal(next.writes.length,0);assert.equal((await next.ns.inspectTransactionRecovery({includeWire:true})).pending.wire,pending.wire);});
 test('persisted protocol fence blocks legacy after reload',async()=>{const h=fixture({local:'edit'});h.reject();await h.ns.syncCycle();const next=fixture({initial:true,recovery:h.recovery});next.poll({signature:'legacy'});await next.ns.bootstrap();assert.equal(next.writes.length,0);assert.equal(next.applies.length,0);});
 test('second tab cannot replace pending record',async()=>{const h=fixture({local:'edit'});h.lost();await h.ns.syncCycle();const old=(await h.ns.inspectTransactionRecovery({includeWire:true})).pending;const next=fixture({local:'other',recovery:h.recovery});await next.ns.syncCycle();assert.equal(next.writes.length,0);assert.equal(JSON.stringify((await next.ns.inspectTransactionRecovery({includeWire:true})).pending),JSON.stringify(old));});
 test('explicit reviewed remote resolution archives pending exact bytes',async()=>{const h=fixture({local:'edit'});h.reject();await h.ns.syncCycle();const pending=(await h.ns.inspectTransactionRecovery({includeWire:true})).pending;h.remote('winner');assert.equal((await h.ns.resolveTransactionRecovery({id:pending.id,expectedGeneration:gen(2),decision:'keep-reviewed-remote'})).ok,false);h.edit('winner');assert.equal((await h.ns.resolveTransactionRecovery({id:pending.id,expectedGeneration:gen(),decision:'keep-reviewed-remote'})).ok,false);const result=await h.ns.resolveTransactionRecovery({id:pending.id,expectedGeneration:gen(2),decision:'keep-reviewed-remote'});assert.equal(result.ok,true);assert.equal((await h.ns.inspectTransactionRecovery()).pending,null);assert.equal((await h.ns.inspectTransactionRecovery({archiveId:pending.id,includeWire:true})).pending.wire,pending.wire);assert.equal(h.writes.length,1);assert.equal(h.applies.length,0);});
 test('reviewed recovery refuses a local edit while the archive transaction is queued',async()=>{
    const h=fixture({local:'failed-restore'});
    h.reject();
    await h.ns.syncCycle();
    const pending=(await h.ns.inspectTransactionRecovery({includeWire:true})).pending;
    h.remote('reviewed-winner');
    h.edit('reviewed-winner');
    const original=h.recovery.db.setIf;
    h.recovery.db.setIf=(k,v,accept,options)=>{
      if(options?.backupKey) h.edit('newer-local');
      return original(k,v,accept,options);
    };
    const result=await h.ns.resolveTransactionRecovery({id:pending.id,expectedGeneration:gen(2),
        decision:'keep-reviewed-remote'});
    assert.equal(result.ok,false);
    assert.equal(h.value(),'newer-local');
    assert.equal((await h.ns.inspectTransactionRecovery({includeWire:true})).pending.wire,pending.wire);
    assert.equal((await h.ns.inspectTransactionRecovery({archiveId:pending.id})).pending,null);
    assert.equal(h.state.transactionGeneration,gen());
    assert.equal(h.writes.length,1);assert.deepEqual(h.applies,[]);
 });
 test('reviewed recovery keeps an exact archive but reports no success after a post-commit edit',async()=>{
    const h=fixture({local:'failed-restore'});
    h.reject();
    await h.ns.syncCycle();
    const pending=(await h.ns.inspectTransactionRecovery({includeWire:true})).pending;
    h.remote('reviewed-winner');h.edit('reviewed-winner');
    const original=h.recovery.db.setIf;
    h.recovery.db.setIf=async(k,v,accept,options)=>{
      const committed=await original(k,v,accept,options);
      if(committed&&options?.backupKey) h.edit('after-archive');
      return committed;
    };
    assert.equal((await h.ns.resolveTransactionRecovery({id:pending.id,expectedGeneration:gen(2),
        decision:'keep-reviewed-remote'})).ok,false);
    assert.equal(h.value(),'after-archive');
    assert.equal((await h.ns.inspectTransactionRecovery()).pending,null);
    assert.equal((await h.ns.inspectTransactionRecovery({archiveId:pending.id,includeWire:true})).pending.wire,pending.wire);
    assert.equal(h.state.transactionGeneration,gen());
    assert.equal(h.writes.length,1);assert.deepEqual(h.applies,[]);
 });
 test('competing recovery sessions cannot both retire the same reviewed journal',async()=>{
    const failed=fixture({local:'pending'});
    failed.reject();await failed.ns.syncCycle();
    const pending=(await failed.ns.inspectTransactionRecovery({includeWire:true})).pending;
    const sessions=[0,1].map(()=>fixture({local:'winner',remote:'winner',token:gen(2),initial:true,recovery:failed.recovery}));
    let readers=0,release;
    const started=new Promise(resolve=>{release=resolve;});
    for(const s of sessions){
      const call=s.ns.requestJson;
      s.ns.requestJson=async(url,opts)=>{
        if(url.endsWith('/load')){if(++readers===2)release();await started;}
        return call(url,opts);
      };
    }
    const results=await Promise.all(sessions.map(s=>s.ns.resolveTransactionRecovery({
      id:pending.id,expectedGeneration:gen(2),decision:'keep-reviewed-remote'})));
    assert.equal(results.filter(r=>r.ok).length,1);
    const accepted=sessions[results.findIndex(r=>r.ok)],held=sessions[results.findIndex(r=>!r.ok)];
    assert.equal(accepted.state.transactionGeneration,gen(2));assert.equal(held.state.transactionGeneration,'');
    assert.equal((await accepted.ns.inspectTransactionRecovery()).pending,null);
    assert.equal((await accepted.ns.inspectTransactionRecovery({archiveId:pending.id,includeWire:true})).pending.wire,pending.wire);
    assert.equal([...failed.recovery.data.keys()].filter(k=>k.includes('.archive.')).length,1);
    for(const s of sessions){assert.deepEqual(s.writes,[]);assert.deepEqual(s.applies,[]);assert.equal(s.value(),'winner');}
 });
 test('malformed recovery record is never overwritten',async()=>{const h=fixture({local:'edit'});h.recovery.data.set('eve.modular.transaction.pending.v1',{bad:true});await h.ns.syncCycle();assert.equal(h.writes.length,0);assert.equal(h.recovery.data.get('eve.modular.transaction.pending.v1').bad,true);});
 test('exact restore rejects missing fingerprint, rollback destination and explicit consent',async()=>{const h=fixture();for(const opts of [{replaceExisting:false},{sourceFingerprint:'bad'},{rollbackDestinationPath:''},{layer:'card'}]){const result=await h.ns.importLayer({mode:'exact-snapshot-v1',layer:'store',sourcePath:'source',sourceFingerprint:gen().slice(68),replaceExisting:true,rollbackDestinationPath:'rollback',...opts});assert.equal(result.ok,false);}assert.equal(h.requests.length,0);});
 test('exact restore rejects dirty state before backup or restore',async()=>{const h=fixture({local:'edit'});const result=await h.ns.importLayer({mode:'exact-snapshot-v1',layer:'store',sourcePath:'source',sourceFingerprint:gen().slice(68),replaceExisting:true,rollbackDestinationPath:'rollback'});assert.equal(result.ok,false);assert.equal(h.writes.length,0);assert.ok(h.requests.every(u=>u.endsWith('/load')));});
 for(const retirement of ['write failure','new local edit','lost response','lost response with newer remote'])
 test('exact restore holds after settlement on '+retirement+', without replaying import',async()=>{
    const h=fixture(),lost=retirement.startsWith('lost response'),drift=retirement.endsWith('newer remote');const original=h.ns.requestJson;let imports=0;
    h.ns.requestJson=async(url,opts)=>{
      if(url.endsWith('/backup-layer')){
        assert.equal(opts.headers[header],gen());
        return {ok:true,payload:{ok:true,layer:'store',destinationPath:'rollback',sourceFingerprint:gen().slice(68)}};
      }
      if(url.endsWith('/import-layer')){
        imports++;
        assert.equal(opts.headers[header],gen());
        h.remote('restored');
        if(lost) throw Error('simulated lost acknowledgement');
        if(retirement==='write failure') h.recovery.failWrite(true);
        else {
          const setIf=h.recovery.db.setIf;
          h.recovery.db.setIf=(k,v,accept,options)=>{
            if(v.kind==='clear') h.edit('newer-local');
            return setIf(k,v,accept,options);
          };
        }
        return {ok:true,payload:{ok:true,layer:'store',sourcePath:'source',sourceFingerprint:gen(2).slice(68),
            status:{protocol:'transaction-v3',generation:gen(2)}}};
      }
      return original(url,opts);
    };
    const result=await h.ns.importLayer({mode:'exact-snapshot-v1',layer:'store',sourcePath:'source',
        sourceFingerprint:gen(2).slice(68),replaceExisting:true,rollbackDestinationPath:'rollback'});
    assert.equal(result.ok,false);assert.equal(result.remoteRestored,lost?undefined:true);
    assert.deepEqual(h.applies,lost?[]:['restored']);
    assert.equal(h.value(),lost?'base':retirement==='write failure'?'restored':'newer-local');
    const pending=(await h.ns.inspectTransactionRecovery({includeWire:true})).pending;
    assert.equal(pending.kind,'restore');assert.equal(pending.wire,'{"value":"base"}');
    assert.equal(h.state.transactionGeneration,gen());
    if(retirement==='new local edit') return;
    h.recovery.failWrite(false);
    const ownerValue=drift?'later':'restored',fresh=fixture({local:ownerValue,remote:ownerValue,token:gen(drift?3:2),initial:true,recovery:h.recovery});
    await fresh.ns.bootstrap();
    assert.equal((await fresh.ns.inspectTransactionRecovery()).pending.id,pending.id);
    assert.equal((await fresh.ns.resolveTransactionRecovery({id:pending.id,expectedGeneration:gen(2),
        decision:'keep-reviewed-remote'})).ok,!drift);
    assert.equal((await fresh.ns.inspectTransactionRecovery({archiveId:drift?undefined:pending.id,includeWire:true})).pending.wire,pending.wire);
    assert.equal((await fresh.ns.inspectTransactionRecovery()).pending===null,!drift);
    assert.deepEqual(fresh.applies,[]);assert.deepEqual(fresh.writes,[]);assert.equal(imports,1);
 });
 test('exact backup refuses a plausible but wrong source fingerprint',async()=>{const h=fixture();const request=h.ns.requestJson;h.ns.requestJson=async(url,opts)=>url.endsWith('/backup-layer')?{ok:true,payload:{ok:true,layer:'store',destinationPath:'new',sourceFingerprint:gen(2).slice(68)}}:request(url,opts);assert.equal((await h.ns.backupLayer({mode:'exact-snapshot-v1',destinationPath:'new'})).ok,false);});

 test('dirty initial remote conflict durably captures local bytes without POST',async()=>{const h=fixture({initial:true,local:'edit',remote:'other'});await h.ns.bootstrap();const pending=(await h.ns.inspectTransactionRecovery({includeWire:true})).pending;assert.equal(pending.kind,'conflict');assert.equal(pending.wire,'{"value":"edit"}');assert.equal(h.writes.length,0);assert.equal(h.applies.length,0);});
 test('generation absent after a previously bound load preserves local conflict',async()=>{const h=fixture({local:'edit',remote:null,token:absent});await h.ns.pullRemoteState(true);const pending=(await h.ns.inspectTransactionRecovery({includeWire:true})).pending;assert.equal(pending.kind,'conflict');assert.equal(pending.expected,gen());assert.equal(pending.wire,'{"value":"edit"}');assert.equal(h.writes.length,0);});

 test('selection journal refuses source-unchanged clearance after uncertain commit',async()=>{const h=fixture();const original=h.ns.requestJson;h.ns.requestJson=async(url,opts)=>url.endsWith('/path')?{ok:true,payload:{ok:true,rootPath:'source',selection:{layer:'store'},status:{protocol:'transaction-v3'}}}:original(url,opts);const pending=await h.ns.beginTransactionJournal(gen(),{json:'{"value":"base"}'},'selection',{sourcePath:'source',targetPath:'target',targetFingerprint:gen(2).slice(68)});assert.ok(pending);assert.equal((await h.ns.inspectReviewedSelection()).outcome,'source-unchanged');assert.equal((await h.ns.resolveReviewedSelection({confirmed:true,id:pending.id,generation:gen()})).ok,false);assert.equal((await h.ns.inspectTransactionRecovery()).pending.id,pending.id);assert.equal(await h.ns.transactionJournalReady(true),false);assert.equal(await h.ns.finishTransactionJournal(pending),false);assert.equal(h.writes.length,0);});
 test('selection journal metadata is part of exact CAS identity',async()=>{const h=fixture();const pending=await h.ns.beginTransactionJournal(gen(),{json:'{"value":"base"}'},'selection',{sourcePath:'source',targetPath:'target',targetFingerprint:gen(2).slice(68)});assert.ok(pending);assert.equal(await h.ns.finishTransactionJournal({...pending,targetPath:'wrong'},true),false);assert.equal((await h.ns.inspectTransactionRecovery()).pending.targetPath,'target');assert.equal(await h.ns.beginTransactionJournal(gen(),{json:'{"value":"other"}'},'save'),null);});
 test('selection intent refuses absent authority and malformed fingerprints',async()=>{const h=fixture();for(const [expected,targetFingerprint] of [[absent,gen(2).slice(68)],[gen(),'bad']])assert.equal(await h.ns.beginTransactionJournal(expected,{json:'{"value":"base"}'},'selection',{sourcePath:'source',targetPath:'target',targetFingerprint}),null);assert.equal((await h.ns.inspectTransactionRecovery()).pending,null);});

}
