/* FS22 display-only adapter. Existing EveOS continuity messages remain direct. */
(function(){
 'use strict';
 if(!window.parent||window.parent===window||window.WatchFusionEmbeddedPresentation||typeof URLSearchParams!=='function'||typeof location==='undefined'||typeof document==='undefined'||typeof window.parent.postMessage!=='function'||new URLSearchParams(location.search).get('eveos')!=='1')return;
 const channel='watchfusion:embedded-presentation-v1';
 // File origins can be serialized as file:// or null; neither is a reliable targetOrigin.
 // The immediate parent WindowProxy and fresh document token remain mandatory.
 const fileOrigin=o=>o==='null'||o==='file://';
 let expected=null;try{expected=location.ancestorOrigins?.[0]||null;if(!expected&&document.referrer){const ref=new URL(document.referrer);expected=ref.protocol==='file:'?'file://':ref.origin;}}catch{}
 const acceptable=o=>fileOrigin(expected)?fileOrigin(o):expected?o===expected:fileOrigin(o)||/^https?:\/\/(?:127\.0\.0\.1|localhost)(?::\d+)?$/.test(o);
 const targetOrigin=expected&&!fileOrigin(expected)?expected:'*';
 let token;try{token=crypto.randomUUID();}catch{try{token=Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('');}catch{return;}}
 let snapshot=null,lastLayout=null,attempts=0,timer=null;
 const post=(kind,extra={})=>{try{window.parent.postMessage({channel,kind,token,...extra},targetOrigin);return true;}catch{return false;}};
 function hello(){if(snapshot||attempts++>=4)return;post('hello');timer=setTimeout(hello,650);}
 window.addEventListener('message',e=>{const d=e.data;if(e.source!==window.parent||!acceptable(e.origin)||d?.channel!==channel||d.kind!=='state'||d.token!==token||!Number.isSafeInteger(d.seq)||d.seq<0||typeof d.native!=='boolean'||typeof d.wantsLayout!=='boolean'||typeof d.layoutReady!=='boolean'||!Number.isSafeInteger(d.childLoads)||d.childLoads<0||!Array.isArray(d.journal)||d.journal.length>32)return;
  if(snapshot&&d.seq<snapshot.seq)return;const changed=!snapshot||snapshot.seq!==d.seq||snapshot.native!==d.native||snapshot.wantsLayout!==d.wantsLayout;if(!snapshot||snapshot.seq!==d.seq)lastLayout=null;snapshot={seq:d.seq,native:d.native,wantsLayout:d.wantsLayout,layoutReady:d.layoutReady,childLoads:d.childLoads,journal:d.journal.map(x=>({at:typeof x.at==='string'?x.at.slice(0,30):'',event:typeof x.event==='string'?x.event.slice(0,32):'',loads:Number.isSafeInteger(x.loads)?x.loads:0,native:x.native===true,layout:x.layout===true}))};clearTimeout(timer);timer=null;if(changed)try{window.watchFusionYoutubeLayout?.refresh?.();}catch{}
 });
 window.WatchFusionEmbeddedPresentation=Object.freeze({version:1,state:caller=>caller===window&&snapshot?{native:snapshot.native,wantsLayout:snapshot.wantsLayout}:null,request:caller=>caller===window&&!!snapshot&&post('request'),exit:caller=>caller===window&&!!snapshot&&post('exit'),layout:(caller,active)=>{if(caller!==window||!snapshot?.native||lastLayout===(active===true))return;lastLayout=active===true;post('layout',{seq:snapshot.seq,ready:lastLayout});},evidence:()=>snapshot?{schema:2,mode:snapshot.native?'native-shell':'windowed',childLoads:snapshot.childLoads,layoutReady:snapshot.layoutReady,journal:snapshot.journal.map(x=>({...x}))}:null});
 hello();
})();

(() => {
  let host = null, resizeObserver = null, mutationObserver = null, toolbarObserver = null;
  let fullButton = null, exitButton = null, nativeButton = null, fallbackRow = null, fadeTimer = null, lease = null, serial = 0;
  const reloadKey='wf-room-fullscreen-reload-v1', reloadAge=600000;let capturedAt=-Infinity;
  function scope(){return typeof roomId!=='undefined'&&typeof session!=='undefined'&&roomId&&session?.publicId?{room:roomId,member:session.publicId}:null;}
  let recoveryDisplay=null,nativeRestore=null,deactivating=false;
  function cancelMediaRecovery(ticket){if(!ticket||recoveryDisplay===ticket)recoveryDisplay=null;}
  function recoveryScope(){const s=scope();return s?JSON.stringify([s.room,s.member,typeof state==='undefined'?null:state?.source?.videoId,typeof state==='undefined'?null:state?.presentationEpoch]):null;}
  const nativeElement=()=>document.fullscreenElement||document.webkitFullscreenElement;
  const nativeScope=()=>{const s=scope();return s?JSON.stringify([s.room,s.member]):null;};
  function recoveryNote(action,reason){try{window.watchFusionRoomSyncLog?.note?.('ui-intent',{action,reason});}catch{}}
  function beginMediaRecovery(){
    const current=recoveryScope(),native=nativeElement();if(!current||!host?.isConnected)return null;
    if(recoveryDisplay&&recoveryDisplay.scope===current&&recoveryDisplay.host===host&&Date.now()-recoveryDisplay.at<=15000)return recoveryDisplay;
    cancelMediaRecovery();if(!native||(native!==host&&native!==youtubeFrame()&&!host.contains?.(native)))return null;
    // The stable top-layer host survives replacement of its child player. Do not arm
    // a new fullscreen entry merely because a descendant decoder is recovering.
    if(native===host&&lease?.mode==='native-container'){recoveryNote('fullscreen-recovery-ended','native-retained');return null;}
    const ticket={scope:current,host,at:Date.now()};recoveryDisplay=ticket;recoveryNote('fullscreen-recovery-armed','native-fullscreen');return ticket;
  }
  function restoreMediaRecovery(){
    const t=recoveryDisplay;if(!t)return false;const age=Date.now()-t.at;
    if(t.scope!==recoveryScope()||t.host!==host||!host?.isConnected||age<0||age>15000){cancelMediaRecovery();recoveryNote('fullscreen-recovery-ended',age>15000&&nativeElement()&&(nativeElement()===host||host?.contains?.(nativeElement()))?'native-retained':'intent-expired-or-changed');return false;}
    if(nativeElement()||!youtubeFrame()||host.clientWidth<2||host.clientHeight<2)return false;
    cancelMediaRecovery();armNativeRestore('decoder-recovery');return true;
  }
  // Only an explicitly opened, same-origin TV shell may own native fullscreen.
  function nativeShell(){try{const p=window.parent;if(p&&p!==window){const api=p.WatchFusionNativeRoomShell;if(api?.version===1&&api.state(window))return api;}}catch{}try{const api=window.WatchFusionEmbeddedPresentation;return api?.version===1&&api.state(window)?api:null;}catch{return null;}}
  function shellState(){try{return nativeShell()?.state(window)||null;}catch{return null;}}
  function shellLayout(active){try{nativeShell()?.layout(window,active);}catch{}}
  function clearReload(){try{sessionStorage.removeItem(reloadKey);}catch{}}
  function captureReload(room,member,maintenance=false){
    const current=scope();if(!current||current.room!==room||current.member!==member||!host?.isConnected)return false;
    if(shellState()?.native){clearReload();return true;}
    const native=nativeElement();
    const mode=native&&(native===host||native===youtubeFrame()||host.contains?.(native))?'native':nativeRestore?.scope===nativeScope()&&nativeRestore?.host===host?'native':lease?(lease.nativeWanted?'native':'viewport'):null;
    if(!mode){clearReload();return false;}
    try{const at=Date.now();sessionStorage.setItem(reloadKey,JSON.stringify({...current,mode,maintenance:maintenance===true,at}));capturedAt=at;return true;}catch{return false;}
  }
  function restoreReload(){
    const current=scope();if(!current||!host?.isConnected||!youtubeFrame()||host.clientWidth<2||host.clientHeight<2||lease||capturedAt!==-Infinity)return;
    let raw;try{raw=sessionStorage.getItem(reloadKey);}catch{return;}if(!raw)return;
    let saved;try{sessionStorage.removeItem(reloadKey);if(raw.length>1024)return;saved=JSON.parse(raw);}catch{return;}
    const age=Date.now()-saved?.at;
    if(!saved||saved.room!==current.room||saved.member!==current.member||!['native','viewport'].includes(saved.mode)||!Number.isFinite(age)||age<0||age>reloadAge)return;
    const nav=typeof performance!=='undefined'?performance.getEntriesByType?.('navigation')?.[0]?.type:null;
    const reloaded=nav==='reload'||(!nav&&typeof performance!=='undefined'&&performance.navigation?.type===1);
    if(!reloaded&&!(saved.maintenance===true&&!nav))return;
    if(saved.mode==='native'){if(!nativeElement())armNativeRestore('document-reload');}
    else if(!nativeElement())enter(false);
  }
  const screenStyle = {position:'fixed', top:'0', right:'0', bottom:'0', left:'0', width:'100vw', height:'100vh',
    'min-width':'0', 'min-height':'0', 'aspect-ratio':'auto', 'max-width':'none', 'max-height':'none',
    'margin-top':'0','margin-right':'0','margin-bottom':'0','margin-left':'0', border:'0', 'padding-top':'0','padding-right':'0','padding-bottom':'0','padding-left':'0', 'z-index':'2147483647', 'background-color':'#000', 'border-radius':'0',
    display:'block', overflow:'hidden', 'box-sizing':'border-box'};
  const frameStyle = {position:'absolute', top:'50%', left:'50%', right:'auto', bottom:'auto',
    transform:'translate(-50%, -50%)', margin:'0', border:'0', 'min-width':'0', 'min-height':'0', width:'100%',height:'100%','max-width':'100%','max-height':'100%',display:'block', 'z-index':'1'};
  const ancestorStyle = {'overflow-x':'visible', 'overflow-y':'visible',
    transform:'none', filter:'none', 'backdrop-filter':'none', perspective:'none', contain:'none',
    'content-visibility':'visible', 'will-change':'auto', 'clip-path':'none', 'z-index':'auto'};
  function apply(element, values) {
    const old = Object.keys(values).map(key => [key,element.style.getPropertyValue(key),element.style.getPropertyPriority(key)]);
    for(const [key,value] of Object.entries(values))element.style.setProperty(key,value,'important');
    return () => {for(const [key,value,priority] of old){if(value)element.style.setProperty(key,value,priority);else element.style.removeProperty(key);}};
  }
  // Preserve the actual iframe and its browsing context. Neutralize the whole
  // layout path only inside a cooperating presentation shell, including grid
  // offsets, independent transforms, scroll containers and container queries.
  function shellPath(target){
    const restores=[], nodes=[];
    const style=document.createElement('style');
    style.textContent='html.wf-shell-presentation.wf-presentation-path > :not(.wf-presentation-path), html.wf-shell-presentation .wf-presentation-path:not(#playerHost) > :not(.wf-presentation-path){display:none!important;visibility:hidden!important;pointer-events:none!important}html.wf-shell-presentation .wf-presentation-path:not(#playerHost){position:absolute!important;inset:0!important;width:100%!important;height:100%!important;max-width:none!important;max-height:none!important;min-width:0!important;min-height:0!important;margin:0!important;padding:0!important;overflow:hidden!important;display:block!important;box-sizing:border-box!important;transform:none!important;translate:none!important;rotate:none!important;scale:none!important;contain:none!important;container-type:normal!important}';
    document.head.appendChild(style);
    for(let node=target;node;node=node.parentElement){
      nodes.push([node,node.classList.contains('wf-presentation-path')]);node.classList.add('wf-presentation-path');
      if(node===target)continue;
      restores.push(apply(node,{position:node===document.documentElement?'relative':'absolute',top:'0',right:'0',bottom:'0',left:'0',display:'block',width:'100%',height:'100%','min-width':'0','min-height':'0','max-width':'none','max-height':'none','margin-top':'0','margin-right':'0','margin-bottom':'0','margin-left':'0','padding-top':'0','padding-right':'0','padding-bottom':'0','padding-left':'0','border-width':'0','box-sizing':'border-box','overflow-x':'hidden','overflow-y':'hidden','aspect-ratio':'auto','container-type':'normal',translate:'none',rotate:'none',scale:'none',zoom:'1',isolation:'auto','transform-style':'flat','scroll-behavior':'auto'}));
      node.scrollLeft=0;node.scrollTop=0;
    }
    document.documentElement.classList.add('wf-shell-presentation');
    restores.push(apply(target,{position:'absolute',width:'100%',height:'100%',translate:'none',rotate:'none',scale:'none',zoom:'1','container-type':'normal',transform:'none',contain:'none',filter:'none','clip-path':'none'}));
    return ()=>{document.documentElement.classList.remove('wf-shell-presentation');for(const [node,was] of nodes)if(!was)node.classList.remove('wf-presentation-path');for(const restore of restores.reverse())restore();style.remove();};
  }
  function geometryReady(frame){
    if(!lease?.shellPath||!frame?.isConnected)return false;
    const w=window.innerWidth,h=window.innerHeight,a=host.getBoundingClientRect(),v=frame.getBoundingClientRect(),vw=Math.min(w,h*16/9),vh=vw*9/16;
    const close=x=>Math.abs(x)<3;
    return w>2&&h>2&&[a.x,a.y,a.width-w,a.height-h,v.x-(w-vw)/2,v.y-(h-vh)/2,v.width-vw,v.height-vh].every(close)&&document.documentElement.scrollWidth<=w+2&&document.documentElement.scrollHeight<=h+2;
  }
  function note(action, mode) {window.watchFusionRoomSyncLog?.note?.('ui-intent',{action,hidden:document.hidden===true,mode});}
  function youtubeFrame(target=host){return target?.querySelector('iframe#player')||null;}
  function placeButton(){
    if(!fullButton||!host)return;
    const stop=document.getElementById('liveStop'), controls=document.getElementById('liveControls');
    if(stop?.parentElement && controls && !controls.hidden){if(stop.nextElementSibling!==fullButton||fullButton.parentElement!==stop.parentElement)stop.after(fullButton);}
    else if(controls?.parentElement && fallbackRow){if(fullButton.parentElement!==fallbackRow)fallbackRow.appendChild(fullButton);}
    if(fallbackRow)fallbackRow.style.setProperty('display',fullButton.parentElement===fallbackRow&&!lease?'flex':'none','important');
    fullButton.hidden=!!lease;
    if(lease)fullButton.style.setProperty('display','none','important');else fullButton.style.removeProperty('display');
  }
  function cancelNativeRestore(){nativeRestore=null;showNative();}
  function validNative(t){return !!(t&&t===nativeRestore&&t.host===host&&host?.isConnected&&t.scope===nativeScope());}
  function showNative(){
    if(!nativeButton)return;
    const show=!!(validNative(nativeRestore)&&!nativeElement()&&(nativeShell()||(document.fullscreenEnabled&&typeof host.requestFullscreen==='function')));
    nativeButton.hidden=!show;nativeButton.style.setProperty('display',show?'block':'none','important');
  }
  function completeNative(t){
    if(!validNative(t)||nativeElement()!==t.host)return false;
    nativeRestore=null;if(!lease)enter(false);if(lease)lease.mode='native-container';showNative();
    recoveryNote('fullscreen-recovery-restored','native-fullscreen');redraw();return true;
  }
  function armNativeRestore(reason){
    const current=nativeScope();if(!current||!host?.isConnected||nativeElement())return;
    if(validNative(nativeRestore))return;
    // Restore the previously accepted presentation immediately, independently
    // of the browser's permission to enter its native top layer.
    if(!lease)enter(false);if(!lease)return;lease.mode='viewport';lease.nativeWanted=true;
    nativeRestore={scope:current,host,reason,attempted:false,busy:false};
    recoveryNote('fullscreen-presentation-restored','site-viewport');
    showNative();requestNative(true);
  }
  function requestNative(automatic=false){
    const t=nativeRestore;if(!validNative(t)||t.busy||nativeElement())return;
    if(automatic===true&&t.attempted)return;
    const outer=nativeShell();if(outer){t.attempted=true;if(!automatic)try{outer.request(window);}catch{}return;}
    if(!document.fullscreenEnabled||typeof t.host.requestFullscreen!=='function'){
      if(!t.attempted)recoveryNote('fullscreen-recovery-pending','native-unavailable');t.attempted=true;return;
    }
    t.attempted=true;t.busy=true;showNative();
    // The browser, not a synthetic event, decides whether automatic fullscreen is permitted.
    const denied=()=>{if(validNative(t))recoveryNote('fullscreen-recovery-pending','native-request-denied');};
    try{Promise.resolve(t.host.requestFullscreen()).then(()=>{
      if(validNative(t)){if(!completeNative(t))denied();}
      else if(nativeElement()===t.host&&!lease&&!nativeRestore)try{Promise.resolve(document.exitFullscreen?.()).catch(()=>{});}catch{}
    }).catch(denied).finally(()=>{t.busy=false;showNative();});}catch{t.busy=false;denied();showNative();}
  }
  function fadeExit(){
    clearTimeout(fadeTimer);fadeTimer=null;if(!lease||!exitButton)return;
    fadeTimer=setTimeout(()=>{if(lease&&exitButton&&!exitButton.matches?.(':hover, :focus-visible'))exitButton.style.setProperty('opacity','0');},1800);
  }
  function revealExit(){if(!lease||!exitButton)return;exitButton.style.setProperty('opacity','1');fadeExit();
  }
  function clearFrameSize(frame){if(!frame)return;for(const k of ['width','height','max-width','max-height'])frame.style.removeProperty(k);}
  function fit(){
    if(deactivating||!host?.isConnected)return;
    const outer=shellState();
    if(lease?.shellOwned&&!outer?.wantsLayout){clearReload();clearLease(false);return;}
    if(outer?.wantsLayout&&youtubeFrame()){
      clearReload();if(nativeRestore)cancelNativeRestore();
      if(!lease){enter(false);return;}lease.shellOwned=true;if(!lease.shellPath)lease.shellPath=shellPath(host);
    }
    if(nativeRestore&&!validNative(nativeRestore)){clearLease(false);return;}
    placeButton();const frame=youtubeFrame();
    if(lease&&lease.frame!==frame){lease.restoreFrame?.();lease.frame=frame;lease.restoreFrame=frame?apply(frame,frameStyle):null;}
    if(!frame){shellLayout(false);return;}
    if(!outer?.native){restoreMediaRecovery();restoreReload();}
    const maxWidth=host.clientWidth,maxHeight=host.clientHeight;if(maxWidth<2||maxHeight<2){shellLayout(false);return;}
    const width=Math.min(maxWidth,maxHeight*16/9),height=width*9/16;
    if(lease&&exitButton){
      // Reserve the provider's top controls when the video fills the viewport.
      const padding=(maxHeight-height)/2;
      const top=padding>=48?8:Math.max(8,Math.min(maxHeight-48,padding+Math.max(64,Math.min(104,height*.10))));
      exitButton.style.setProperty('top',`${Math.round(top)}px`);
    }
    const size={width:`${Math.max(2,Math.floor(width))}px`,height:`${Math.max(2,Math.floor(height))}px`,'max-width':'100%','max-height':'100%'};
    if(lease){for(const [k,v] of Object.entries(size))frame.style.setProperty(k,v,'important');}
    else {frame.style.width=size.width;frame.style.height=size.height;frame.style.maxWidth='100%';frame.style.maxHeight='100%';}
    shellLayout(!!outer?.native&&geometryReady(frame));
  }
  function redraw(){fit();requestAnimationFrame(fit);}
  function clearLease(exitNative=true,exitShell=false){
    if(exitShell)try{nativeShell()?.exit(window);}catch{}
    cancelMediaRecovery();cancelNativeRestore();if(!lease){if(exitNative)clearReload();return;}const prev=lease;lease=null;serial++;
    prev.restoreFrame?.();prev.shellPath?.();prev.restoreHost();for(const restore of prev.restoreAncestors.reverse())restore();
    for(const [node,x,y] of prev.scroll){node.scrollLeft=x;node.scrollTop=y;}
    clearTimeout(fadeTimer);fadeTimer=null;exitButton.hidden=true;exitButton.style.setProperty('display','none','important');showNative();fullButton.setAttribute('aria-pressed','false');placeButton();
    if(exitNative&&document.fullscreenElement===prev.host)try{Promise.resolve(document.exitFullscreen?.()).catch(()=>{});}catch{}
    if(exitNative||Date.now()-capturedAt>5000)clearReload();note('room-fullscreen-exit',prev.mode);redraw();
  }
  function enter(allowNative=true){
    if(lease||!host?.isConnected)return;
    // A viewport lease does not move or recreate the iframe. Neutralize clipping
    // and fixed containing blocks in the actual embedded ancestor chain.
    const target=host, restoreAncestors=[], scroll=[];
    for(let node=target.parentElement;node;node=node.parentElement){scroll.push([node,node.scrollLeft,node.scrollTop]);restoreAncestors.push(apply(node,ancestorStyle));}
    const token=++serial;lease={host:target,restoreHost:apply(target,screenStyle),restoreAncestors,scroll,frame:null,restoreFrame:null,mode:nativeElement()===target?'native-container':'viewport',shellOwned:!!shellState()?.wantsLayout,shellPath:null};
    if(nativeShell())lease.shellPath=shellPath(target);
    exitButton.hidden=false;exitButton.style.setProperty('display','block','important');fullButton.setAttribute('aria-pressed','true');placeButton();revealExit();
    note('room-fullscreen-enter',lease.mode);redraw();
    // The container (not the video) may use the browser's top layer. If a parent
    // iframe denies permission or the TV lacks the API, retain viewport mode.
    const outer=nativeShell();
    if(allowNative&&outer){try{outer.request(window);}catch{}return;}
    if(allowNative&&document.fullscreenEnabled&&typeof target.requestFullscreen==='function'&&!document.fullscreenElement){
      try{Promise.resolve(target.requestFullscreen()).then(()=>{
        if(token!==serial||lease?.host!==target){if(lease?.host!==target&&document.fullscreenElement===target)Promise.resolve(document.exitFullscreen?.()).catch(()=>{});return;}
        if(document.fullscreenElement===target){lease.mode='native-container';redraw();}
      }).catch(()=>{});}catch{}
    }
  }
  function onFullscreenChange(){
    if(completeNative(nativeRestore))return;
    if(restoreMediaRecovery())return;
    if(!lease)return;
    const element=nativeElement();
    if(element===lease.host){lease.mode='native-container';showNative();redraw();}
    else if(!element&&lease.mode==='native-container'&&!recoveryDisplay)clearLease(false);
  }
  function escapeScreen(event){if(event.key==='Escape'){const pending=!!nativeRestore;cancelMediaRecovery();cancelNativeRestore();if(pending)clearReload();if(lease){event.preventDefault();clearLease(true,true);}}}
  function attachButtons(){
    if(fullButton)return;
    fullButton=document.createElement('button');fullButton.type='button';fullButton.id='watchFusionRoomFullscreen';fullButton.className='secondary';fullButton.textContent='Room fullscreen';fullButton.setAttribute('aria-pressed','false');
    fullButton.addEventListener('click',()=>lease?clearLease(true,true):validNative(nativeRestore)?requestNative():enter());
    const controls=document.getElementById('liveControls');
    if(controls?.parentElement){fallbackRow=document.createElement('div');fallbackRow.id='watchFusionRoomFullscreenToolbar';fallbackRow.style.cssText='display:none;flex:0 0 auto;justify-content:flex-end;padding:4px 8px;box-sizing:border-box;';controls.before(fallbackRow);}
    placeButton();
    exitButton=document.createElement('button');exitButton.type='button';exitButton.id='watchFusionRoomFullscreenExit';exitButton.textContent='Exit fullscreen';exitButton.hidden=true;
    exitButton.style.cssText='position:absolute;top:8px;right:8px;z-index:20;padding:8px 12px;background:#181818e8;color:white;border:1px solid #888;border-radius:6px;font:inherit;cursor:pointer;transition:opacity .18s ease;';
    exitButton.style.setProperty('display','none','important');exitButton.addEventListener('click',()=>clearLease(true,true));host.appendChild(exitButton);
    nativeButton=document.createElement('button');nativeButton.type='button';nativeButton.id='watchFusionRestoreNativeFullscreen';nativeButton.textContent='Restore native fullscreen';nativeButton.hidden=true;
    nativeButton.style.cssText='position:absolute;bottom:64px;right:8px;z-index:21;padding:8px 12px;background:#181818e8;color:white;border:1px solid #888;border-radius:6px;font:inherit;cursor:pointer;';
    nativeButton.style.setProperty('display','none','important');nativeButton.addEventListener('click',()=>requestNative());host.appendChild(nativeButton);
    for(const k of ['pointerenter','focus','pointermove'])exitButton.addEventListener(k,revealExit);
    for(const k of ['pointerleave','blur'])exitButton.addEventListener(k,fadeExit);
    host.addEventListener?.('pointermove',revealExit);document.addEventListener('keyup',revealExit);
    document.addEventListener('keydown',escapeScreen);document.addEventListener('fullscreenchange',onFullscreenChange);document.addEventListener('webkitfullscreenchange',onFullscreenChange);
    if(controls&&typeof MutationObserver==='function'){toolbarObserver=new MutationObserver(placeButton);toolbarObserver.observe(controls,{attributes:true,attributeFilter:['hidden','class']});}
  }
  function deactivate(){
    cancelMediaRecovery();cancelNativeRestore();if(!host)return;const previous=host;deactivating=true;clearLease();shellLayout(false);fullButton?.remove();exitButton?.remove();nativeButton?.remove();fallbackRow?.remove();fullButton=exitButton=nativeButton=fallbackRow=null;clearTimeout(fadeTimer);fadeTimer=null;previous.removeEventListener?.('pointermove',revealExit);document.removeEventListener('keyup',revealExit);
    document.removeEventListener('keydown',escapeScreen);document.removeEventListener('fullscreenchange',onFullscreenChange);document.removeEventListener('webkitfullscreenchange',onFullscreenChange);
    resizeObserver?.disconnect();mutationObserver?.disconnect();toolbarObserver?.disconnect();resizeObserver=mutationObserver=toolbarObserver=null;
    host=null;deactivating=false;previous.classList.remove('youtube-active');clearFrameSize(youtubeFrame(previous));
  }
  function activate(target=document.getElementById('playerHost')){
    if(!target)return;if(host!==target){deactivate();host=target;}
    host.classList.add('youtube-active');attachButtons();
    if(!resizeObserver&&typeof ResizeObserver==='function'){resizeObserver=new ResizeObserver(fit);resizeObserver.observe(host);}
    if(!mutationObserver&&typeof MutationObserver==='function'){mutationObserver=new MutationObserver(fit);mutationObserver.observe(host,{childList:true,subtree:true});}
    requestAnimationFrame(fit);setTimeout(fit,0);
  }
  function exportPresentationEvidence(){try{return {schema:1,build:window.WatchFusionRoomBuild||null,nativeOwner:shellState()?.native?'persistent-shell':nativeElement()===host&&host?'player-host':null,viewport:!!lease,geometryReady:!!lease&&geometryReady(youtubeFrame()),shell:nativeShell()?.evidence?.()||null};}catch{return null;}}
  window.watchFusionYoutubeLayout=Object.freeze({activate,deactivate,refresh:fit,fullscreenActive:()=>!!lease,captureReload,beginMediaRecovery,cancelMediaRecovery,exportPresentationEvidence,presentationEvidence:()=>({nativeOwner:shellState()?.native?'persistent-shell':nativeElement()===host&&host?'player-host':null,viewport:!!lease,geometryReady:!!lease&&geometryReady(youtubeFrame()),build:window.WatchFusionRoomBuild||null})});
})();
