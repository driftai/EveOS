'use strict';
const path=require('node:path'), fs=require('node:fs');
(async()=>{
 const [repo,url,out,lane]=process.argv.slice(2);
 if(!/^http:\/\/127\.0\.0\.1:[0-9]+\/$/.test(url))throw Error('LOOPBACK_REQUIRED');
 const mod=path.join(repo,'node_modules','playwright');
 const version=require(path.join(mod,'package.json')).version;
 if(version!=='1.58.2')throw Error('PLAYWRIGHT_VERSION_MISMATCH');
 const {chromium}=require(mod); let browser, context, timer;
 try {
  browser=await chromium.launch({headless:true,timeout:30000});
  context=await browser.newContext({serviceWorkers:'block'});
  await context.route('**/*',r=>r.request().url().startsWith(url)?r.continue():r.abort());
  const page=await context.newPage(); const errors=[];
  page.on('pageerror',e=>errors.push(String(e).slice(0,500)));
  await page.goto(url,{timeout:30000,waitUntil:'load'});
  const result=await Promise.race([page.evaluate(()=>window.runProbe()),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('PROBE_TIMEOUT')),120000);})]);
  let reload=null,secondTab=null,hydration=null;
  const runHydrationControl=async input=>{
   const independent=await browser.newContext({serviceWorkers:'block'});
   try {
    await independent.route('**/*',route=>route.request().url().startsWith(url)?route.continue():route.abort());
    const page=await independent.newPage();
    page.on('pageerror',e=>errors.push(String(e).slice(0,500)));
    await page.goto(url,{timeout:30000,waitUntil:'load'});
    return await page.evaluate(input=>window.runTargetHydrationControl(input),input);
   }finally{await independent.close();}
  };
  if(['store','selection','selection-store','core-persist'].includes(lane)&&result.status==='QUALIFIED'){
   const tab=await context.newPage();tab.on('pageerror',e=>errors.push(String(e).slice(0,500)));
   await tab.goto(url,{timeout:30000,waitUntil:'load'});
   secondTab=await tab.evaluate(()=>window.runReloadProbe());await tab.close();
   await page.reload({timeout:30000,waitUntil:'load'});
   reload=await page.evaluate(()=>window.runReloadProbe());
   if(lane==='selection-store'&&reload.status==='QUALIFIED'&&secondTab.status==='QUALIFIED'){
    hydration={reload:await runHydrationControl(reload.hydrationInput),secondTab:await runHydrationControl(secondTab.hydrationInput)};
   }
   if(lane==='selection-store'){delete reload.hydrationInput;delete secondTab.hydrationInput;}
  }
  const evidence={...result,reload,secondTab,...(hydration?{hydration}:{}),pageErrors:errors,playwright:version,chromium:browser.version(),lane};
  fs.writeFileSync(out,JSON.stringify(evidence,null,2)+'\n',{flag:'wx'});
  if((lane==='selection-store'&&(hydration?.reload?.status!=='QUALIFIED'||hydration?.secondTab?.status!=='QUALIFIED'))||result.status!=='QUALIFIED'||errors.length||result.rows.some(x=>!x.pass)||(['store','selection','selection-store','core-persist'].includes(lane)&&(reload?.status!=='QUALIFIED'||secondTab?.status!=='QUALIFIED')))process.exitCode=1;
 }finally{clearTimeout(timer);try{await context?.close();}finally{await browser?.close();}}
})().catch(e=>{console.error(String(e));process.exitCode=1;});
