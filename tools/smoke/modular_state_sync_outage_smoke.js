'use strict';
// Permanent offline regression contracts for modular state synchronization.
// Each test owns a fresh VM and mocked transport; no live state or network access.
const assert=require('node:assert/strict'), fs=require('node:fs'), path=require('node:path'), vm=require('node:vm');
const { test } = require('node:test');
const root = path.resolve(__dirname, '../..');
const base=path.join(root,'js/modules/features/modular-state-sync');
const sync=fs.readFileSync(path.join(base,'modular-state-sync.engine.sync.js'),'utf8');
const runtime=fs.readFileSync(path.join(base,'modular-state-sync.engine.runtime.js'),'utf8');
function harness(status){
 const requests=[],warnings=[],timers=[],mutations=[],applies=[];let value='initial',remote=status,incoming={value:'remote'};
 const state={lastUploadedHash:'',lastSyncedLocalHash:'',remoteSignature:'',syncInFlight:false};
 const ns={sharedReady:true,state,constants:{CONFLICT_LOCAL_WINS:'local-wins',MUTATION_DEBOUNCE_MS:50},
  isHttpContext:()=>true,isEnabled:()=>true,ensureConfigDefaults(){},getIntervalMs:()=>1000,
  captureStatePayloadAsync:async()=>({hash:value,json:JSON.stringify({value})}),
  isLocalDirty:h=>h!==state.lastSyncedLocalHash,shouldRunIdleRemoteCheck:()=>true,getConflictStrategy:()=>ns.strategy||'remote-wins',
  getRemoteStatus:async()=>{requests.push('status');if(remote instanceof Error)throw remote;return remote;},
  requestJson:async(url,opts)=>{requests.push(url);if(url.endsWith('/save'))return {ok:true,payload:{ok:true,status:{signature:'saved'}}};if(url.endsWith('/load'))return {ok:true,payload:{ok:true,state:incoming,status:{signature:'remote'}}};throw Error('unexpected request');},
  getStore:()=>({applyState(s){applies.push(s);value=s.value;return true;}}),hashState:s=>s.value,refreshUiAfterRemoteApply(){},invalidateLocalStateHash(){}};
 const window={EveDataStore:{_modularSync:ns},__eveCoreDataLoaded:true,addEventListener:(name,fn)=>mutations.push(name)};
 const ctx=vm.createContext({window,console:{warn:(...a)=>warnings.push(a[0]),log(){}},setInterval:(fn)=>{timers.push(fn);return timers.length;},clearInterval(){},setTimeout:()=>1,clearTimeout(){},Date});
 vm.runInContext(sync,ctx,{filename:'engine.sync.js'});vm.runInContext(runtime,ctx,{filename:'engine.runtime.js'});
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
