'use strict';
const path=require('node:path'), fs=require('node:fs');
const {createHash}=require('node:crypto');
const sha256=body=>createHash('sha256').update(body).digest('hex');

// A served script can be bound independently of V8 statement coverage.
function observeInitialScripts(page, origin, bindings) {
 const pending=[], unexpected=[];
 const response=event=>{
  if(event.request().resourceType()!=='script')return;
  const address=new URL(event.url()),route=address.pathname,binding=bindings[route];
  if(address.origin!==new URL(origin).origin || address.search || !binding || event.status()!==200
      || event.request().redirectedFrom()) {
   unexpected.push(address.origin===new URL(origin).origin ? route : '<other-origin>');
   return;
  }
  pending.push(event.body().then(async body=>{
   const observed=sha256(body);
   if(observed===binding.sha256)return {route,path:binding.path,sha256:observed};
   // Chromium can strip the UTF-8 signature when exposing script response bodies.
   // Accept no transformed bytes without a separate exact wire read of that URL.
   if(sha256(Buffer.concat([Buffer.from([0xef,0xbb,0xbf]),body]))!==binding.sha256)
    return {route,path:binding.path,sha256:observed};
   const raw=await page.request.get(event.url(),{maxRedirects:0});
   try {
    if(raw.status()!==200 || raw.url()!==event.url() || sha256(await raw.body())!==binding.sha256)
     return {route,path:binding.path,sha256:observed};
    return {route,path:binding.path,sha256:binding.sha256,chromiumStrippedUtf8Signature:true};
   } finally { await raw.dispose(); }
  }).catch(()=>null));
 };
 page.on('response',response);
 return async order=>{
  page.off('response',response);
  const rows=await Promise.all(pending);
  const byRoute=new Map(rows.filter(Boolean).map(row=>[row.route,row]));
  const missing=order.filter(route=>!byRoute.has(route));
  const different=order.filter(route=>byRoute.has(route) && byRoute.get(route).sha256!==bindings[route].sha256);
  if(unexpected.length || rows.length!==order.length || byRoute.size!==order.length
     || Object.keys(bindings).length!==order.length || missing.length || different.length)
   throw Error('BROWSER_SERVED_SCRIPT_BINDING_FAILED '+JSON.stringify({
    unexpected,missing,different,replies:rows.length,unique:byRoute.size,expected:order.length
   }));
  return order.map(route=>byRoute.get(route));
 };
}
(async()=>{
 const [repo,url,out,lane,coverageSpec]=process.argv.slice(2);
 const coverage=coverageSpec?require('./statement_coverage.cjs'):null;
 const bindings=coverage?JSON.parse(fs.readFileSync(coverageSpec,'utf8')):null;
 const captured=[];
 const attach=async (context,page)=>coverage?coverage.attach(context,page,url,bindings):null;
 const snapshot=async (take,label)=>{if(take)captured.push(await take(label));};
 if(!/^http:\/\/127\.0\.0\.1:[0-9]+\/$/.test(url))throw Error('LOOPBACK_REQUIRED');
 const mod=path.join(repo,'node_modules','playwright');
 const version=require(path.join(mod,'package.json')).version;
 if(version!=='1.58.2')throw Error('PLAYWRIGHT_VERSION_MISMATCH');
 const {chromium}=require(mod); let browser, context, returnContext, timer;
 try {
  const native=lane==='selection-native';
  const requestContainment=native&&coverage?[]:null;
  const guardRequests=async (guarded,label)=>{
   const phase={label,continued:0,blocked:0};
   if(requestContainment&&label) requestContainment.push(phase);
   await guarded.route('**/*',route=>{
    if(route.request().url().startsWith(url)){
     phase.continued++;
     return route.continue();
    }
    phase.blocked++;
    return route.abort();
   });
  };
  const profile=path.join(process.cwd(),'native-cold-profile');
  const openNative=()=>chromium.launchPersistentContext(profile,{headless:true,timeout:30000,serviceWorkers:'block'});
  if(native)context=await openNative();
  else {browser=await chromium.launch({headless:true,timeout:30000});context=await browser.newContext({serviceWorkers:'block'});}
  await guardRequests(context,'main');
  const page=await context.newPage(); const errors=[],take=await attach(context,page);
  page.on('pageerror',e=>errors.push(String(e).slice(0,500)));
  const served=bindings?observeInitialScripts(page,url,bindings):null;
  await page.goto(url,{timeout:30000,waitUntil:'load'});
  const initialization=await page.evaluate(lane=>{
   const mod=window.EveDataStore?._modularSync;
   const scriptOrder=Array.from(document.querySelectorAll('script[src]'),tag=>new URL(tag.src).pathname);
   const dependencies={idb:typeof window.IDBStore?.setIf==='function',probe:typeof window.runProbe==='function'};
   if(lane!=='core-persist'){
    dependencies.modules=mod?.sharedReady===true&&typeof window.EveModularCaptureCodec?.hashState==='function'
      &&typeof window.EveModularCaptureFull?.prepare==='function';
   }
   if(['core-persist','selection-store','selection-native'].includes(lane))dependencies.core=typeof window.EveCoreStorage?.saveJson==='function';
   if(['store','store-apply','selection-store','selection-native'].includes(lane))dependencies.store=typeof window.EveDataStore?.captureStateSections==='function';
   return {scriptOrder,dependencies};
  },lane);
  if(initialization.scriptOrder.at(-1)!=='/probe.js'||Object.values(initialization.dependencies).some(value=>!value)){
   const unavailable=Object.keys(initialization.dependencies).filter(key=>initialization.dependencies[key]!==true);
   throw Error('BROWSER_INITIALIZATION_CONTRACT_FAILED '+lane+' unavailable='+unavailable.join(',')
     +' last='+String(initialization.scriptOrder.at(-1)).slice(0,100)+' pageError='+String(errors[0]||'none').slice(0,180));
  }
  const initialScriptResponses=served?await served(initialization.scriptOrder):null;
  const result=await Promise.race([page.evaluate(()=>window.runProbe()),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('PROBE_TIMEOUT')),120000);})]);
  let chromiumVersion=browser?.version();
  if(native){
   const cdp=await context.newCDPSession(page);
   try {chromiumVersion=(await cdp.send('Browser.getVersion')).product.split('/').at(-1);}
   finally {await cdp.detach();}
  }
  let reload=null,secondTab=null,hydration=null;
  const runHydrationControl=async (input,label)=>{
   const independent=await browser.newContext({serviceWorkers:'block'});
   try {
    await independent.route('**/*',route=>route.request().url().startsWith(url)?route.continue():route.abort());
    const page=await independent.newPage();
    const capture=await attach(independent,page);
    page.on('pageerror',e=>errors.push(String(e).slice(0,500)));
    await page.goto(url,{timeout:30000,waitUntil:'load'});
    const result=await page.evaluate(input=>window.runTargetHydrationControl(input),input);
    await snapshot(capture,label);
    return result;
   }finally{await independent.close();}
  };
  let freshContext=context, freshPage=page, freshTake=take;
  if(lane==='selection'&&result.status==='QUALIFIED'){
   returnContext=await browser.newContext({serviceWorkers:'block'});
   await returnContext.route('**/*',route=>route.request().url().startsWith(url)?route.continue():route.abort());
   freshContext=returnContext;
   freshPage=await freshContext.newPage();
   freshTake=await attach(freshContext,freshPage);
   freshPage.on('pageerror',e=>errors.push(String(e).slice(0,500)));
   await freshPage.goto(url,{timeout:30000,waitUntil:'load'});
   const returned=await freshPage.evaluate(input=>window.runReturnProbe(input),result.returnInput);
   const preserved=await page.evaluate(record=>window.checkOriginalSelection(record),result.returnInput.saved);
   result.rows.push(...returned.rows,{name:'selection-original-wire-still-pending',pass:preserved});
   result.requests.push(...returned.requests);
   if(returned.status!=='QUALIFIED'||!preserved){result.status='FAIL';result.error=returned.error||'Original journal changed';}
   delete result.returnInput;
  }
  await snapshot(take,'main');
  if(freshTake!==take)await snapshot(freshTake,'return');
  if(native&&result.status==='QUALIFIED'){
   await context.close(); // For persistent Chromium this closes the process, not just the document.
   context=await openNative();
   await guardRequests(context,'cold-restart');
   const cold=await context.newPage(), coldTake=await attach(context,cold);
   cold.on('pageerror',e=>errors.push(String(e).slice(0,500)));
   await cold.goto(url,{timeout:30000,waitUntil:'load'});
   reload=await cold.evaluate(input=>window.runNativeColdProbe(input),result.findings[0]);
   if(reload.status!=='QUALIFIED'){result.status='FAIL';result.error=reload.error;}
   await snapshot(coldTake,'cold-restart');
   if(reload.status==='QUALIFIED'){
    await context.close();
    context=await openNative();
    await guardRequests(context,'cold-knowledge-resume');
    const retry=await context.newPage(), retryTake=await attach(context,retry);
    retry.on('pageerror',e=>errors.push(String(e).slice(0,500)));
    await retry.goto(url,{timeout:30000,waitUntil:'load'});
    const resumed=await retry.evaluate(input=>window.runNativeColdResume(input),result.findings[0]);
    reload.rows.push(...resumed.rows);
    if(resumed.status!=='QUALIFIED'){reload.status='FAIL';result.status='FAIL';result.error=resumed.error;}
    await snapshot(retryTake,'cold-knowledge-resume');
    for(const phase of ['audio-interrupt','audio-resume','archive-cold']){
     if(reload.status!=='QUALIFIED')break;
     await context.close();
     context=await openNative();
     await guardRequests(context,'cold-'+phase);
     const audio=await context.newPage(), audioTake=await attach(context,audio);
     audio.on('pageerror',e=>errors.push(String(e).slice(0,500)));
     await audio.goto(url,{timeout:30000,waitUntil:'load'});
     const report=await audio.evaluate(({input,phase})=>phase==='archive-cold'
      ? window.runNativeArchiveCold(input) : window.runNativeAudio(input,phase==='audio-resume'),{input:result.findings[0],phase});
     reload.rows.push(...report.rows);
     if(report.status!=='QUALIFIED'){reload.status='FAIL';result.status='FAIL';result.error=report.error;}
     await snapshot(audioTake,'cold-'+phase);
    }
   }
  }
  if(['store','selection','selection-store','core-persist'].includes(lane)&&result.status==='QUALIFIED'){
   const tab=await freshContext.newPage();tab.on('pageerror',e=>errors.push(String(e).slice(0,500)));
   const tabTake=await attach(freshContext,tab);
   await tab.goto(url,{timeout:30000,waitUntil:'load'});
   secondTab=await tab.evaluate(()=>window.runReloadProbe());await snapshot(tabTake,'second-tab');await tab.close();
   await freshPage.reload({timeout:30000,waitUntil:'load'});
   reload=await freshPage.evaluate(()=>window.runReloadProbe());
   await snapshot(freshTake,'reload');
   if(lane==='selection-store'&&reload.status==='QUALIFIED'&&secondTab.status==='QUALIFIED'){
    hydration={reload:await runHydrationControl(reload.hydrationInput,'hydration-reload'),
     secondTab:await runHydrationControl(secondTab.hydrationInput,'hydration-second-tab')};
   }
   if(lane==='selection-store'){delete reload.hydrationInput;delete secondTab.hydrationInput;}
  }
  const evidence={...result,reload,secondTab,...(hydration?{hydration}:{}),initialization,pageErrors:errors,node:process.version,playwright:version,chromium:chromiumVersion,lane};
  if(coverage) {
   evidence.initialScriptResponses=initialScriptResponses;
   evidence.statementExecution={schema:1,origin:'owned-loopback-http',phases:captured};
   if(requestContainment) evidence.requestContainment={schema:1,scope:'intercepted-browser-http',phases:requestContainment};
  }
  fs.writeFileSync(out,JSON.stringify(evidence,null,2)+'\n',{flag:'wx'});
  if((lane==='selection-store'&&(hydration?.reload?.status!=='QUALIFIED'||hydration?.secondTab?.status!=='QUALIFIED'))||result.status!=='QUALIFIED'||errors.length||result.rows.some(x=>!x.pass)||(['store','selection','selection-store','core-persist'].includes(lane)&&(reload?.status!=='QUALIFIED'||secondTab?.status!=='QUALIFIED')))process.exitCode=1;
 }finally{clearTimeout(timer);try{await returnContext?.close();await context?.close();}finally{await browser?.close();}}
})().catch(e=>{console.error(String(e));process.exitCode=1;});
