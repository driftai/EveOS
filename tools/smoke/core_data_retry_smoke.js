// Exercise the actual core persistence owner with controlled write completions.
'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
const root=path.resolve(__dirname,'../..'),copy=x=>JSON.parse(JSON.stringify(x));
const src=n=>fs.readFileSync(path.join(root,'js/modules/core',n),'utf8');
function fixture(){
 const calls=[],events=[],history=[],data=new Map(),timers=new Map();let next=0;
 const window={EveCoreStorage:{saveJson(key,value){return new Promise((resolve,reject)=>calls.push({key,value,finish(result=true){if(result instanceof Error)reject(result);else {if(result===true)data.set(key,copy(value));resolve(result);}}}));}},
  EveEditHistory:{recordDataMutation:x=>history.push(copy(x))},dispatchEvent:x=>events.push(x.detail)};
 const ctx=vm.createContext({window,console,links:[{id:'a',title:'old',url:'https://example.invalid'}],bookmarkFolders:{main:[{id:'folder',title:'old'}]},quickPins:[],config:{},
  CustomEvent:class{constructor(type,opts){this.detail=opts.detail;}},setTimeout(fn){const id=++next;timers.set(id,fn);return id;},clearTimeout:id=>timers.delete(id)});
 vm.runInContext(src('storage.delta.js'),ctx);vm.runInContext(src('storage.js'),ctx);ctx.markCoreStateClean();
 const save=()=>ctx.saveData({immediate:true,skipRender:true,skipSuggestions:true});
 const finish=(offset,results=[true,true,true,true])=>results.forEach((r,i)=>calls[offset+i].finish(r));
 const timer=()=>{const f=[...timers.values()];timers.clear();assert.equal(f.length,1);f[0]();};
 return {ctx,calls,events,history,data,save,finish,timer};
}
const drain=async()=>{for(let i=0;i<16;i++)await Promise.resolve();};
for(const failure of [false,new Error('fixture rejection')])test('identical retry after '+(failure===false?'false':'rejection'),async()=>{
 const f=fixture();f.ctx.links[0].title='new';const p=f.save();assert.equal(f.calls.length,4);assert.equal(f.events.length,1);assert.equal(f.history.length,1);
 f.finish(0,[true,failure,true,true]);assert.equal(await p,false);
 const retry=f.save();assert.equal(f.calls.length,8);assert.equal(f.events.length,1);assert.equal(f.history.length,1);
 f.finish(4);assert.equal(await retry,true);assert.equal(await f.save(),true);assert.equal(f.calls.length,8);
});
test('pending duplicate gets actual acknowledgement',async()=>{
 const f=fixture();f.ctx.links[0].title='new';const p=f.save(),q=f.save();assert.equal(p,q);assert.equal(f.calls.length,4);f.finish(0,[false,true,true,true]);assert.deepEqual(await Promise.all([p,q]),[false,false]);
});
test('partial rejection waits for all old section writes before next capture',async()=>{
 const f=fixture();f.ctx.links[0].title='first';const p=f.save();f.ctx.links[0].title='second';const q=f.save();
 f.calls[0].finish(new Error('first section failed'));await drain();assert.equal(f.calls.length,4);
 f.calls[1].finish();f.calls[2].finish();f.calls[3].finish();assert.equal(await p,false);await drain();assert.equal(f.calls.length,8);f.finish(4);assert.equal(await q,true);
 assert.equal(f.data.get('eveV22Data')[0].title,'second');
});
test('queued capture detaches nested folders and links',async()=>{
 const f=fixture();f.ctx.links[0].title='first';const p=f.save();f.ctx.bookmarkFolders.main[0].title='second';const q=f.save();
 f.ctx.bookmarkFolders.main[0].title='late';f.ctx.links[0].title='late';f.finish(0);await p;await drain();
 assert.equal(f.calls[5].value.main[0].title,'second');assert.equal(f.calls[4].value[0].title,'first');f.finish(4);assert.equal(await q,true);
});
test('partial failure then revert must rewrite previous accepted state',async()=>{
 const f=fixture();f.ctx.links[0].title='new';const p=f.save();f.finish(0,[true,false,true,true]);assert.equal(await p,false);
 f.ctx.links[0].title='old';const q=f.save();assert.equal(f.calls.length,8);f.finish(4);assert.equal(await q,true);assert.equal(f.data.get('eveV22Data')[0].title,'old');assert.equal(f.events.length,2);
});
test('reverting while predecessor is pending remains ordered',async()=>{
 const f=fixture();f.ctx.links[0].title='new';const p=f.save();f.ctx.links[0].title='old';const q=f.save();assert.equal(f.calls.length,4);f.finish(0);await p;await drain();assert.equal(f.calls.length,8);f.finish(4);assert.equal(await q,true);assert.equal(f.data.get('eveV22Data')[0].title,'old');
});
test('debounced lane shares retry semantics and does not duplicate events',async()=>{
 const f=fixture();f.ctx.links[0].title='new';f.ctx.saveData({skipRender:true});f.timer();assert.equal(f.calls.length,4);assert.equal(f.events[0].immediate,false);f.finish(0,[true,true,false,true]);await drain();
 f.ctx.saveData({skipRender:true});f.timer();assert.equal(f.calls.length,8);f.finish(4);await drain();assert.equal(f.events.length,1);assert.equal(await f.save(),true);assert.equal(f.calls.length,8);
});
test('missing backend cannot acknowledge or suppress later retry',async()=>{
 const f=fixture(),storage=f.ctx.window.EveCoreStorage;f.ctx.window.EveCoreStorage=null;f.ctx.links[0].title='new';assert.equal(await f.save(),false);
 f.ctx.window.EveCoreStorage=storage;const p=f.save();assert.equal(f.calls.length,4);f.finish(0);assert.equal(await p,true);
});
test('synchronous throw still waits for all invoked sections',async()=>{
 const f=fixture(),storage=f.ctx.window.EveCoreStorage,save=storage.saveJson;storage.saveJson=(k,v)=>{if(k==='eveV22BookmarkFolders')throw Error('fixture sync throw');return save(k,v);};
 f.ctx.links[0].title='new';const p=f.save();assert.equal(f.calls.length,3);f.calls.forEach(c=>c.finish());assert.equal(await p,false);
 storage.saveJson=save;const q=f.save();assert.equal(f.calls.length,7);f.finish(3);assert.equal(await q,true);
});
test('synchronous mutation listener cannot enqueue stale predecessor after successor',async()=>{
 const f=fixture(),dispatch=f.ctx.window.dispatchEvent;let second;
 f.ctx.window.dispatchEvent=e=>{dispatch(e);if(!second&&f.ctx.links[0].title==='first'){f.ctx.links[0].title='second';second=f.save();}};
 f.ctx.links[0].title='first';const first=f.save();assert.equal(f.calls.length,4);assert.equal(f.calls[0].value[0].title,'first');f.finish(0);assert.equal(await first,true);await drain();assert.equal(f.calls.length,8);assert.equal(f.calls[4].value[0].title,'second');f.finish(4);assert.equal(await second,true);
});
