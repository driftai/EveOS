'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const source=path.resolve(__dirname,'../js/modules/features/scraper/ui/bookmark-intel/bookmark-intel-manager.js');
function fixture(fetch) {
    const ctx={fetch,AbortController,setTimeout,clearTimeout,Date,console,location:{protocol:'http:',hostname:'localhost',origin:'http://localhost:8765'}};
    ctx.window=ctx; vm.createContext(ctx); vm.runInContext(fs.readFileSync(source,'utf8'),ctx,{filename:source});
    return ctx.BookmarkIntelManager;
}
const response=(running)=>({ok:true,status:200,json:async()=>({running,port:9077,state:running?'running':'stopped'})});

test('late status query cannot replace a newer service observation',async()=>{
    let release; const slow=new Promise(resolve=>{release=resolve;}); let calls=0;
    const manager=fixture(()=>++calls===1?slow:Promise.resolve(response(true)));
    const first=manager.checkStatus();
    const second=await manager.checkStatus();
    assert.equal(second.running,true);
    release(response(false));
    const old=await first;
    assert.equal(manager.getStatus().running,true);
    assert.equal(old.running,true);
    assert.equal(calls,2);
});

test('normal authoritative stop and direct health fallback continue to work',async()=>{
    const stopped=fixture(async()=>response(false));
    assert.equal((await stopped.checkStatus()).state,'stopped');
    let healthCalls=0;
    const fallback=fixture(async url=>url.endsWith('/api/health')?(healthCalls++,{ok:true,status:200,json:async()=>({ok:true})}):({ok:false,status:503,json:async()=>({})}));
    assert.equal((await fallback.checkStatus()).running,true);
    assert.equal(healthCalls,1);
});

test('superseded failure does not issue unrelated fallback probes',async()=>{
    let release;const slow=new Promise(resolve=>{release=resolve;});let calls=0;
    const manager=fixture(()=>++calls===1?slow:Promise.resolve(response(true)));
    const first=manager.checkStatus(); await manager.checkStatus();
    release({ok:false,status:503,json:async()=>({})}); await first;
    assert.equal(calls,2);
    assert.equal(manager.getStatus().running,true);
});
