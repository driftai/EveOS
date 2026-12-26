
'use strict';
const OVERLAY='CodexComputerUseCursorOverlay', OWNER='codex-computer-use';
const CURSOR='Codex Computer Use Cursor Overlay';
const CONTROL='ChatGPT is using your computer. Esc to cancel';
const FRESH_MS=8500, INTERVAL_MS=2500, HISTORY_MAX=180;
const PARTS=['ghost','nameplate','pen','thinking'];
const {execFile}=require('node:child_process');
const path=require('node:path');
async function measureChatContent(runJson,window) {
  try {
    const r=await runJson(['ui','search','Message','-w',String(window.hwnd),'--type','Edit','--max','4'],{timeoutMs:1100});
    if(!r?.ok||r.json?.hasMore||!Array.isArray(r.json?.matches))return null;
    const items=r.json.matches.map(m=>m.element??m).filter(e=>e.name==='Message'
      &&(e.controlType??e.type)==='Edit'&&e.isOffscreen===false);
    if(items.length!==1)return null;
    const e=items[0], rect=[e.x,e.y,e.width,e.height];
    return rect.every(Number.isSafeInteger)&&e.width>0&&e.height>0?rect:null;
  }catch{return null;}
}
async function measureThinking(runJson,window,capture) {
  const box=capture?.actual, n=capture?.matches?.nameplate;
  if(![box,n].every(a=>Array.isArray(a)&&a.length===4&&a.every(Number.isFinite)))return 'unavailable';
  const [x,y,w,h]=n, cx=box[0]+x+w/2, bottom=box[1]+y+h;
  const scope=e=>e.x>=box[0]&&e.y>=bottom-2&&e.x+e.width<=box[2]&&e.y+e.height<=box[3]
    && e.y<=bottom+Math.max(18,h*2.2)&&Math.abs(e.x+e.width/2-cx)<=Math.max(12,w*.9);
  try{
    const r=await runJson(['ui','search','Thinking','-w',String(window.hwnd),'--type','Text','--max','12'],{timeoutMs:1000});
    if(!r?.ok||r.json?.hasMore||!Array.isArray(r.json?.matches))return 'unavailable';
    const matches=r.json.matches.map(m=>m.element??m).filter(e=>(e.type??e.controlType)==='Text'&&e.name==='Thinking'
      &&e.isOffscreen===false&&[e.x,e.y,e.width,e.height].every(Number.isSafeInteger)&&e.width>0&&e.height>0&&scope(e));
    return matches.length===1?'present':matches.length===0?'not-observed':'unavailable';
  }catch(e){return e.detail?.json?.matchCount===0?'not-observed':'unavailable';}
}
function partState(key,value) {
  return value==='present'?'present':key==='thinking'&&value==='not-observed'?'not-observed':'unavailable';
}
function inspectIcon(window, appRegion=false, preview=false, contentRect=null) {
  return new Promise(resolve=>{
    execFile('python',[path.join(__dirname,'overlay-icon.py'),String(window.hwnd),String(window.processId),...(appRegion?['--app-region']:[]),...(appRegion&&contentRect?['--contentRect='+contentRect.join(',')]:[]),...(preview?['--preview']:['--scores-only'])],
      {windowsHide:true,timeout:1800,maxBuffer:preview?180000:4096},(err,stdout)=>{
        if(err)return resolve({preview:{reason:err.killed?'capture worker timed out':'capture worker failed'}});
        try {resolve(JSON.parse(stdout));} catch {resolve({preview:{reason:'invalid capture worker response'}});}
      });
  });
}
function classify(result) {
  if (!result?.ok || !Array.isArray(result.json)) return 'unavailable';
  const windows=result.json.filter(w=>w?.className===OVERLAY&&w.processName===OWNER
    && Number.isSafeInteger(w.processId)&&w.processId>0&&Number.isSafeInteger(w.hwnd)&&w.hwnd>0
    && w.width>0&&w.height>0&&w.isVisible!==false&&w.isMinimized!==true&&w.isCloaked!==true);
  const owners=new Set(windows.filter(w=>w.title===CURSOR||w.title===CONTROL).map(w=>w.processId));
  if (owners.size>1) return 'unavailable';
  if (!owners.size) return 'not-observed';
  return windows.some(w=>w.title===CURSOR&&windows.some(c=>c.title===CONTROL&&c.processId===w.processId&&c.hwnd!==w.hwnd
    && c.width===w.width&&c.height===w.height)) ? 'visible' : 'not-observed';
}
function code(message) {
  const reason=typeof message==='string'?message:'';
  if(reason==='matched')return 'MATCHED';
  if(/moved or resized/.test(reason))return 'WINDOW_MOVED';
  if(/visibility check rejected/.test(reason))return 'OCCLUDED';
  if(/hidden or minimized|cloaked/.test(reason))return 'WINDOW_HIDDEN';
  if(/permission|protects|excludes/.test(reason))return 'CAPTURE_PROTECTED';
  if(/outside its expected region/.test(reason))return 'LOCALIZATION';
  if(/bounds|monitor|expected region/.test(reason))return 'GEOMETRY';
  if(/nameplate did not/.test(reason))return 'NAME_NOT_MATCHED';
  if(/not aligned/.test(reason))return 'GHOST_ALIGNMENT';
  if(/pen .*threshold|pen search region/.test(reason))return 'PEN_NOT_MATCHED';
  if(/ownership changed|identity changed/.test(reason))return 'WINDOW_CHANGED';
  if(/multiple matching/.test(reason))return 'AMBIGUOUS_WINDOW';
  if(/no matching visible/.test(reason))return 'WINDOW_NOT_FOUND';
  if(/timed out/.test(reason))return 'WORKER_TIMEOUT';
  if(/discovery failed|discovery threw/.test(reason))return 'DISCOVERY_FAILED';
  if(/native cursor-overlay pair/.test(reason))return 'NO_CURSOR_PAIR';
  if(/failed|invalid|threw|unavailable/.test(reason))return 'CAPTURE_FAILED';
  return 'NO_SAMPLE';
}
function metadata(source) {
  const out={reason:code(source?.reason)};
  for(const k of ['windowBounds','expected','actual','dimensions','contentRect']){
    const a=source?.[k], n=k==='dimensions'?2:4;
    if(Array.isArray(a)&&a.length===n&&a.every(Number.isFinite))out[k]=a.slice();
  }
  if(Number.isFinite(source?.scale))out.scale=source.scale;
  const t=Date.parse(source?.timestamp);
  if(Number.isFinite(t))out.capturedAt=t;
  const scores={};
  for(const k of [...PARTS,'penNearGhost']){
    const v=source?.scores?.[k];
    if(Number.isFinite(v)&&Math.abs(v)<=1)scores[k]=v;
  }
  if(Object.keys(scores).length)out.scores=scores;
  return out;
}
function createDesktopOverlay({runJson,active,clock=Date.now,changed=()=>{},inspect=null,inspectApp=null,iconChanged=()=>{},previewLease=()=>null,previewOutput=()=>{},loss=()=>{},measureContent=null,webSnapshot=null,thinkingProbe=null}) {
  let sample=null,pending=false,epoch=0,lastLoss=null;
  const history=[];
  function reset() { ++epoch;sample=null;lastLoss=null;history.length=0; }
  async function probe() {
    if (!active()||pending) return;
    const prior=epoch, lease=previewLease(), previews={};
    pending=true;
    let state, parts=null, window=null;
    try {
      const result=await runJson(['ui','list-windows','-a',OWNER],{timeoutMs:1500});
      state=classify(result);
      previews.cursor={reason:state==='visible'?'cursor capture not run: no unique eligible window':state==='unavailable'?'cursor discovery failed':'no verified native cursor-overlay pair'};
      if(state==='visible'&&inspect) {
        const found=result.json.filter(w=>w.className===OVERLAY&&w.processName===OWNER&&w.title===CURSOR&&w.isVisible!==false&&w.isMinimized!==true&&w.isCloaked!==true);
        if(found.length===1&&active()&&prior===epoch){window=found[0];try {parts=await inspect(window,false,!!lease);if(parts?.preview)previews.cursor=parts.preview;}catch{previews.cursor={reason:'cursor capture threw'};}}
      }
      if(parts?.pen!=='present'&&inspectApp&&active()&&prior===epoch){
        try{
          const apps=await runJson(['ui','list-windows','-a','ChatGPT'],{timeoutMs:1100});
          const candidates=apps?.ok&&Array.isArray(apps.json)?apps.json.filter(w=>w.processName==='ChatGPT'
            &&w.title==='ChatGPT'&&w.className==='Chrome_WidgetWin_1'&&Number.isSafeInteger(w.hwnd)&&w.hwnd>0
            &&Number.isSafeInteger(w.processId)&&w.processId>0&&w.width>0&&w.height>0
            &&w.isVisible!==false&&w.isMinimized!==true&&w.isCloaked!==true):[];
          previews.app={reason:!apps?.ok?'app discovery failed':!candidates.length?'no matching visible ChatGPT desktop window':candidates.length>1?'multiple matching ChatGPT desktop windows':'app capture was not attempted'};
          if(candidates.length===1&&active()&&prior===epoch){
            const app=candidates[0];
            let contentRect=measureContent?await measureContent(runJson,app):null;
            if(!active()||prior!==epoch)return;
            let result=await inspectApp(app,true,!!lease,contentRect);
            if(code(result?.preview?.reason)==='WINDOW_MOVED'&&active()&&prior===epoch){
              previews.appFirst=result.preview;
              contentRect=measureContent?await measureContent(runJson,app):null;
              if(!active()||prior!==epoch)return;
              result=await inspectApp(app,true,!!lease,contentRect);
            }
            previews.app=result?.preview??{reason:'app capture returned no diagnostic'};
            if(result?.preview?.actual||result?.pen==='present'){
              parts=result;window=app;
              if(thinkingProbe&&result?.preview?.actual&&result.nameplate==='present'&&result.ghost==='present'&&active()&&prior===epoch){
                const acquired=Date.parse(result.preview.timestamp);
                const thinking=await thinkingProbe(runJson,app,result.preview);
                if(Number.isFinite(acquired)&&clock()>=acquired&&clock()-acquired<=1500)parts={...parts,thinking};
              }
            }
          }
        }catch{previews.app={reason:'app discovery or capture threw'};}
      } else if(parts?.pen==='present')previews.app={reason:'not needed: cursor path matched'};
    } catch {state='unavailable';previews.cursor={reason:'cursor discovery threw'};}
    finally {pending=false;}
    if (!active()||prior!==epoch) return;
    if(lease&&lease===previewLease())previewOutput(lease,previews);
    const at=clock(), since=sample?.state===state&&at-sample.at<=FRESH_MS?sample.since:at;
    if (!sample||sample.state!==state) changed(state);
    if(inspect){
      const entries=Object.fromEntries(Object.entries(previews).map(([key,value])=>[key,metadata(value)]));
      const why=entries.app?.reason??entries.cursor?.reason??'NO_SAMPLE';
      const detected=parts?.pen==='present';
      history.push({at,detected,...(webSnapshot?{web:webSnapshot()}:{}),parts:Object.fromEntries(PARTS.map(k=>[k,partState(k,parts?.[k])])),paths:entries});
      if(history.length>HISTORY_MAX) history.shift();
      if(!detected&&why!==lastLoss)loss(why);
      lastLoss=detected?null:why;
    }
    const identity=window ? window.processId+':'+window.hwnd : null;
    const indicators=Object.fromEntries(PARTS.map(part=>{
      const value=partState(part,parts?.[part]);
      const last=sample?.indicators[part];
      const continuous=sample?.identity===identity&&last?.value===value&&at-sample.at<=FRESH_MS;
      if(value!==last?.value && (value==='present'||last?.value==='present')) iconChanged(part,value);
      return [part,{value,since:continuous?last.since:at}];
    }));
    sample={state,at,since,identity,indicators};
  }
  function status() {
    if(!active())return null;
    const age=sample?clock()-sample.at:Infinity;
    if(age<0||age>FRESH_MS)return {state:'unavailable'};
    const reading={state:sample.state,ageMs:age,observedForMs:sample.at-sample.since};
    if(inspect){reading.indicators=Object.fromEntries(PARTS.map(part=>{
      const x=sample.indicators[part];return [part,{state:x.value,observedForMs:sample.at-x.since,transitionAt:x.since}];
    }));}
    return reading;
  }
  return {probe,status,reset,recent:()=>structuredClone(history)};
}
module.exports={classify,createDesktopOverlay,inspectIcon,measureChatContent,measureThinking,INTERVAL_MS};

