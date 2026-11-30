/* FS21 internal presentation owner. No room membership, media commands or fake gestures. */
(() => {
  'use strict';
  if(window.top!==window)return;
  const pathPattern=/^\/watch\/([A-Za-z0-9_-]{3,32})\/?$/i,tokenPattern=/^[A-Za-z0-9_-]{3,32}$/;
  const url=new URL(location.href), room=pathPattern.exec(url.pathname)?.[1]||url.searchParams.get('room')||'';
  const shell=document.getElementById('shell'),frame=document.getElementById('roomFrame'),status=document.getElementById('status'),exitButton=document.getElementById('fallbackExit');
  if(!tokenPattern.test(room)){status.hidden=false;status.textContent='Invalid WatchFusion room.';return;}
  let requesting=false,exiting=false,loads=0,lastNative=false,layout=false;const journal=[];
  const owner=()=>document.fullscreenElement||document.webkitFullscreenElement||null;
  const native=()=>owner()===shell;
  const child=caller=>{try{return caller===frame.contentWindow&&caller.location.origin===location.origin&&(pathPattern.test(caller.location.pathname)||caller.location.pathname==='/')&&new URLSearchParams(caller.location.search).get('wf-runtime')==='1';}catch{return false;}};
  const state=()=>({native:native(),wantsLayout:native()&&!exiting});
  function record(event){let build=null;try{const b=frame.contentWindow.WatchFusionRoomBuild;if(typeof b==='string'&&/^wf-rc[0-9a-z-]{1,48}$/.test(b))build=b;}catch{}journal.push({at:new Date().toISOString(),event,loads,native:native(),layout,build});if(journal.length>32)journal.shift();}
  function paint(){shell.dataset.native=String(native());shell.dataset.layout=layout?'ready':'pending';exitButton.hidden=!native()||layout;status.hidden=!native()||layout;status.textContent='Restoring room presentation…';}
  function notify(){try{if(child(frame.contentWindow))frame.contentWindow.watchFusionYoutubeLayout?.refresh?.();}catch{}paint();}
  function changed(){const actual=native();if(actual!==lastNative){lastNative=actual;layout=false;record(actual?'native-enter':'native-exit');}if(!actual)exiting=false;notify();}
  function request(){if(native()||requesting||owner())return false;const fn=shell.requestFullscreen||shell.webkitRequestFullscreen;if(typeof fn!=='function'||document.fullscreenEnabled===false){record('native-unavailable');return false;}requesting=true;try{Promise.resolve(fn.call(shell)).catch(()=>record('native-denied')).finally(()=>{requesting=false;changed();});return true;}catch{requesting=false;record('native-denied');return false;}}
  function exit(){if(!native()||exiting)return false;const fn=document.exitFullscreen||document.webkitExitFullscreen;if(typeof fn!=='function')return false;exiting=true;try{Promise.resolve(fn.call(document)).catch(()=>record('exit-denied')).finally(()=>{exiting=false;changed();});return true;}catch{exiting=false;changed();return false;}}
  function route(caller,token){if(!child(caller))return false;const p=caller.location.pathname;if(p==='/'&&token==null){if(native())exit();}else if(!pathPattern.test(p)||!tokenPattern.test(token||''))return false;const next=new URL(location.href);next.pathname=p==='/'?'/':'/watch/'+encodeURIComponent(token);next.searchParams.delete('room');next.searchParams.delete('wf-runtime');next.hash='';history.replaceState(history.state,'',next.pathname+next.search);return true;}
  window.WatchFusionNativeRoomShell=Object.freeze({version:1,state:caller=>child(caller)?state():null,request:caller=>child(caller)&&request(),exit:caller=>child(caller)&&exit(),route,layout:(caller,active)=>{if(!child(caller))return;const next=native()&&active===true;if(next!==layout){layout=next;record(next?'layout-ready':'layout-pending');}paint();},evidence:()=>({schema:2,mode:native()?'native-shell':'windowed',childLoads:loads,layoutReady:layout,journal:journal.map(x=>({...x}))})});
  exitButton.addEventListener('click',exit);document.addEventListener('fullscreenchange',changed);document.addEventListener('webkitfullscreenchange',changed);
  frame.addEventListener('load',()=>{loads++;layout=false;record('child-load');notify();});
  const inner=new URL('/watch/'+encodeURIComponent(room.toUpperCase()),location.origin);inner.search=url.search;inner.searchParams.delete('room');inner.searchParams.set('wf-runtime','1');frame.src=inner.pathname+inner.search;
  if(url.pathname==='/native-room.html'){url.pathname='/watch/'+encodeURIComponent(room.toUpperCase());url.searchParams.delete('room');history.replaceState(history.state,'',url.pathname+url.search);}
})();
