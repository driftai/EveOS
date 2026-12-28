
'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {classify,createDesktopOverlay}=require('../desktop-overlay.cjs');
const cursor={title:'Codex Computer Use Cursor Overlay',processName:'codex-computer-use',
 className:'CodexComputerUseCursorOverlay',hwnd:501,processId:17,width:1920,height:1200};
const cancel={...cursor,title:'ChatGPT is using your computer. Esc to cancel',hwnd:502};
const result=(...json)=>({ok:true,json});
test('only the matched visible native Computer Use pair qualifies',()=>{
 assert.equal(classify(result(cursor,cancel)),'visible');
 for(const x of [
 result(),result(cursor),result(cursor,{...cancel,hwnd:501}),result(cursor,{...cancel,width:12}),
 result(cursor,{...cancel,isCloaked:true}),result(cursor,{...cancel,isMinimized:true}),
 result(cursor,{...cancel,isVisible:false}),result(cursor,{...cancel,processName:'ChatGPT'}),
 result(cursor,{...cancel,className:'Chrome_WidgetWin_1'})]) assert.equal(classify(x),'not-observed');
 assert.equal(classify(result(cursor,cancel,{...cursor,processId:44})),'unavailable');
 assert.equal(classify({ok:false,json:[]}), 'unavailable');
 assert.equal(classify({ok:true,json:null}), 'unavailable');
});
test('sensor reports appearance, sustained observation, disappearance and loss separately',async()=>{
 let now=1,active=true,sample=result(cursor,cancel);const changes=[];
 const sensor=createDesktopOverlay({clock:()=>now,active:()=>active,runJson:async(a)=>{
  assert.deepEqual(a,['ui','list-windows','-a','codex-computer-use']);
  return sample;
 },changed:s=>changes.push(s)});
 assert.deepEqual(sensor.status(),{state:'unavailable'});
 await sensor.probe();assert.equal(sensor.status().state,'visible');
 now=2501;await sensor.probe();assert.equal(sensor.status().observedForMs,2500);
 now=5001;sample=result();await sensor.probe();assert.equal(sensor.status().state,'not-observed');
 now=15000;assert.equal(sensor.status().state,'unavailable');
 active=false;assert.equal(sensor.status(),null);
 assert.deepEqual(changes,['visible','not-observed']);
});
test('an old read cannot re-arm the sensor after a monitoring restart',async()=>{
 let finish,calls=0;
 const sensor=createDesktopOverlay({active:()=>true,runJson:()=>{calls++;return new Promise(r=>finish=r);}});
 const first=sensor.probe();await sensor.probe();
 assert.equal(calls,1);
 sensor.reset();finish(result(cursor,cancel));await first;
 assert.deepEqual(sensor.status(),{state:'unavailable'});
});

test('reset clears preview history and stops a moved-window retry during remeasurement',async()=>{
 const app={processName:'ChatGPT',title:'ChatGPT',className:'Chrome_WidgetWin_1',hwnd:2,processId:5,width:480,height:765};
 let reads=0,captures=0;
 const sensor=createDesktopOverlay({active:()=>true,runJson:async args=>args[3]==='ChatGPT'?result(app):result(),
   inspect:async()=>null,measureContent:async()=>{
     if(++reads===3)sensor.reset();
     return [10,20,90,20];
   },
   inspectApp:async()=>++captures===1?{pen:'present',preview:{actual:[10,20,90,20]}}:
     {preview:{reason:'app window moved or resized during sampling'}}});
 await sensor.probe();
 assert.equal(sensor.recent().length,1);
 await sensor.probe();
 assert.equal(reads,3);
 assert.equal(captures,2);
 assert.deepEqual(sensor.recent(),[]);
 assert.deepEqual(sensor.status(),{state:'unavailable'});
});


test('pen observation is separate from generic overlay and loses certainty when pixels are unavailable',async()=>{
 let now=50, parts={ghost:'present',nameplate:'present',pen:'present'};
 const changes=[];
 const sensor=createDesktopOverlay({clock:()=>now,active:()=>true,runJson:async()=>result(cursor,cancel),
    inspect:async()=>parts,iconChanged:(p,s)=>changes.push([p,s])});
 await sensor.probe();
 assert.equal(sensor.status().indicators.pen.state,'present');
 now+=2500;await sensor.probe();
 assert.equal(sensor.status().indicators.pen.observedForMs,2500);
 now+=2500;parts={ghost:'present',nameplate:'present',pen:'not-observed'};
 await sensor.probe();
 assert.equal(sensor.status().state,'visible');
 assert.equal(sensor.status().indicators.pen.state,'unavailable');
 assert.equal(sensor.status().indicators.ghost.state,'present');
 assert.deepEqual(changes.filter(([key])=>key==='pen'),[['pen','present'],['pen','unavailable']]);
 now+=9000;assert.deepEqual(sensor.status(),{state:'unavailable'});
});


test('the named desktop viewport can witness a pen independently of the generic overlay',async()=>{
 let inspectCursor=0;const calls=[];
 const app={title:'ChatGPT',processName:'ChatGPT',className:'Chrome_WidgetWin_1',hwnd:77,processId:5,width:480,height:765};
 const sensor=createDesktopOverlay({active:()=>true,runJson:async a=>{
   calls.push(a[3]);return a[3]==='ChatGPT'?result(app):result();
 },inspect:async()=>{inspectCursor++;return null;},inspectApp:async x=>{
   assert.equal(x.hwnd,77);return {ghost:'present',nameplate:'present',pen:'present'};
 }});
 await sensor.probe();
 assert.deepEqual(calls,['codex-computer-use','ChatGPT']);
 assert.equal(inspectCursor,0);
 assert.equal(sensor.status().state,'not-observed');
 assert.equal(sensor.status().indicators.pen.state,'present');
});


test('preview worker is opt-in and an in-flight crop is discarded when the lease ends',async()=>{
 const {createDesktopOverlay}=require('../desktop-overlay.cjs');
 let lease=null, finish;const delivered=[],args=[];
 const sensor=createDesktopOverlay({active:()=>true,runJson:async a=>a[3]==='ChatGPT'?result({
   processName:'ChatGPT',title:'ChatGPT',className:'Chrome_WidgetWin_1',hwnd:848,processId:9,width:480,height:765}):result(),
   inspectApp:async(_w,_app,want)=>{args.push(want);return want?new Promise(r=>finish=r):null;},
   previewLease:()=>lease,previewOutput:(token,value)=>delivered.push([token,value])});
 await sensor.probe();assert.deepEqual(args,[false]);assert.deepEqual(delivered,[]);
 lease='owner-one';
 let p=sensor.probe();await new Promise(r=>setImmediate(r));lease=null;
 finish({preview:{image:'fake'}});await p;
 assert.deepEqual(delivered,[]);
 lease='owner-two';p=sensor.probe();await new Promise(r=>setImmediate(r));finish({preview:{reason:'a fixture'}});
 await p;assert.equal(delivered[0][0],'owner-two');
 assert.equal(sensor.status().image,undefined);
});

test('bounded history excludes pixels and logs reason changes without preview',async()=>{
 const app={processName:'ChatGPT',title:'ChatGPT',className:'Chrome_WidgetWin_1',hwnd:2,processId:5,width:480,height:765};
 let now=0, pass=false,cause='visibility check rejected: another window or overlay owns a crop test point';
 const losses=[];
 const sensor=createDesktopOverlay({active:()=>true,clock:()=>now,runJson:async a=>a[3]==='ChatGPT'?result(app):result(),
   inspect:async()=>null,inspectApp:async(_w,_a,preview)=>{
     assert.equal(preview,false);
     return {pen:pass?'present':'unavailable',preview:{reason:pass?'matched':cause,image:'must not escape',actual:[1,2,3,4],scores:{pen:.9,unknown:1}}};
   },loss:x=>losses.push(x)});
 for(let i=0;i<183;i++){now+=2500;await sensor.probe();}
 assert.equal(sensor.recent().length,180);
 assert.deepEqual(sensor.recent().at(-1).paths.app,{reason:'OCCLUDED',actual:[1,2,3,4],scores:{pen:.9}});
 assert.deepEqual(losses,['OCCLUDED']);
 pass=true;await sensor.probe();assert.equal(sensor.status().indicators.pen.state,'present');
 pass=false;cause='nameplate did not meet the threshold';await sensor.probe();
 assert.equal(sensor.status().indicators.pen.state,'unavailable');
 assert.deepEqual(losses,['OCCLUDED','NAME_NOT_MATCHED']);
 sensor.reset();assert.deepEqual(sensor.recent(),[]);
 await sensor.probe();
 assert.deepEqual(losses,['OCCLUDED','NAME_NOT_MATCHED','NAME_NOT_MATCHED'],
   'the first loss of a new session must be reported even when its cause is unchanged');
});
test('one movement retry samples new geometry without keeping old positive',async()=>{
 const app={processName:'ChatGPT',title:'ChatGPT',className:'Chrome_WidgetWin_1',hwnd:2,processId:5,width:480,height:765};
 let attempts=0;
 const sensor=createDesktopOverlay({active:()=>true,runJson:async a=>a[3]==='ChatGPT'?result(app):result(),
   inspect:async()=>null,inspectApp:async()=>++attempts===1
     ?{preview:{reason:'app window moved or resized during sampling'}}
     :{pen:'present',preview:{reason:'matched',actual:[20,30,40,50]}}});
 await sensor.probe();
 assert.equal(attempts,2);
 assert.deepEqual(sensor.recent()[0].paths.appFirst,{reason:'WINDOW_MOVED'});
 assert.equal(sensor.status().indicators.pen.state,'present');
});
test('valid app capture retains independent positives and measured contentRect',async()=>{
 const app={processName:'ChatGPT',title:'ChatGPT',className:'Chrome_WidgetWin_1',hwnd:2,processId:5,width:480,height:765};
 const rect=[1220,58,164,44];
 const sensor=createDesktopOverlay({active:()=>true,runJson:async a=>a[3]==='ChatGPT'?result(app):result(),
   inspect:async()=>null,measureContent:async()=>rect,inspectApp:async(_w,_a,_p,contentRect)=>{
     assert.deepEqual(contentRect,rect);
     return {ghost:'present',nameplate:'present',pen:'unavailable',preview:{reason:'pen did not meet the threshold',actual:[1,2,3,4],contentRect:rect}};
 }});
 await sensor.probe();
 assert.equal(sensor.status().indicators.nameplate.state,'present');
 assert.equal(sensor.status().indicators.pen.state,'unavailable');
 assert.deepEqual(sensor.recent()[0].parts,{ghost:'present',nameplate:'present',pen:'unavailable',thinking:'unavailable'});
});
test('content locator refuses ambiguous, offscreen, or malformed geometry',async()=>{
 const {measureChatContent}=require('../desktop-overlay.cjs');
 const e={name:'Message',type:'Edit',isOffscreen:false,x:1014,y:57,width:341,height:46};
 const f=async (...items)=>measureChatContent(async args=>{
   assert.deepEqual(args,['ui','search','Message','-w','132332','--type','Edit','--max','4']);
   return {ok:true,json:{matches:items.map(element=>({element}))}};
 },{hwnd:132332});
 assert.deepEqual(await f(e),[1014,57,341,46]);
 assert.equal(await f(e,e),null);
 assert.equal(await f({...e,isOffscreen:true}),null);
 assert.equal(await f({...e,x:'text'}),null);
});
test('Thinking witness requires one visible accessibility label next to the observed name', async()=>{
 const {measureThinking}=require('../desktop-overlay.cjs');
 const target={hwnd:42};
 const capture={actual:[1122,35,1262,251],matches:{nameplate:[51,126,39,11]}};
 const label={name:'Thinking',type:'Text',isOffscreen:false,x:1177,y:184,width:50,height:17};
 const sample=(...entries)=>measureThinking(async()=>({ok:true,json:{hasMore:false,matches:entries}}),target,capture);
 assert.equal(await sample(label),'present');
 assert.equal(await sample({...label,y:240}),'not-observed');
 assert.equal(await sample({...label,isOffscreen:true}),'not-observed');
 assert.equal(await sample(label,label),'unavailable');
 assert.equal(await measureThinking(async()=>{throw Error('unexpected search')},target,{}),'unavailable');
});
test('desktop Thinking can be present without a pen match',async()=>{
 const now=Date.parse('2026-12-10T21:45:56Z');
 const app={processName:'ChatGPT',title:'ChatGPT',className:'Chrome_WidgetWin_1',hwnd:42,processId:5,width:480,height:765};
 const sensor=createDesktopOverlay({clock:()=>now,active:()=>true,runJson:async a=>a[3]==='ChatGPT'?result(app):result(),
   inspect:async()=>null,thinkingProbe:async()=> 'present',inspectApp:async()=>({
     ghost:'present',nameplate:'present',pen:'unavailable',preview:{actual:[1,2,3,4],timestamp:new Date(now-100).toISOString(),reason:'pen did not meet the threshold'}
   })});
 await sensor.probe();
 const x=sensor.status().indicators;
 assert.equal(x.thinking.state,'present');
 assert.equal(x.pen.state,'unavailable');
 assert.equal(sensor.recent()[0].detected,false);
});
