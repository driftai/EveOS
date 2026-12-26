'use strict';
const {spawn} = require('node:child_process');
const path = require('node:path');
const {setTimeout: wait} = require('node:timers/promises');
const dashboard = 'http://127.0.0.1:9091/';
async function probe() {
  let response;
  try { response = await fetch(dashboard+'api/status', {redirect:'manual',signal:AbortSignal.timeout(1200)}); }
  catch (error) {
    if (error.cause?.code === 'ECONNREFUSED') return {kind:'absent'};
    return {kind:'unverified'};
  }
  if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) return {kind:'unverified'};
  const s = await response.json().catch(()=>null);
  if(!s||typeof s.monitoring!=='boolean'||s.automaticSend!==false||s.thresholdIsMalleable!==true||
    !['chatgpt-web','chatgpt-app'].includes(s.target?.type))return {kind:'unverified'};
  return {kind:'novawatch',instance:response.headers.get('x-novawatch-instance'),
    pid:response.headers.get('x-novawatch-pid')};
}
async function replace(status){
  if(!/^[0-9a-f-]{36}$/.test(status.instance||''))
    throw Error('This older NovaWatch cannot hand over safely. Close its own server window once, then run START.bat again.');
  const response=await fetch(dashboard+'internal/restart',{method:'POST',redirect:'error',
    headers:{'X-NovaWatch-Restart':status.instance},signal:AbortSignal.timeout(2000)});
  const reply=await response.json();
  if(!response.ok||reply.instance!==status.instance)
    throw Error(reply.error||'NovaWatch did not confirm the restart; no replacement started.');
  const deadline=Date.now()+6000;
  while(Date.now()<deadline){
    await wait(250);
    const current=await probe();
    if(current.kind==='absent')return;
    if(current.instance&&current.instance!==status.instance)
      throw Error('Another NovaWatch launch already took over; no second server was started.');
  }
  throw Error('NovaWatch did not release port 9091; no replacement started.');
}
async function openDashboard() {
  await new Promise((resolve,reject)=>{
    const browser = spawn('rundll32.exe',['url.dll,FileProtocolHandler',dashboard],{windowsHide:true,stdio:'ignore'});
    browser.once('error',reject);
    browser.once('exit',code=>code===0?resolve():reject(Error('Open '+dashboard+' in your browser.')));
  });
}
async function main() {
  const check = process.argv[2] === '--check';
  const noOpen=process.argv[2]==='--no-open';
  if (process.argv.length !== (check||noOpen ? 3 : 2)) throw Error('Usage: START.bat [--check|--no-open]');
  let status = await probe();
  if (status.kind === 'novawatch') {
    if(check){console.log('NovaWatch is running: '+dashboard);return;}
    await replace(status);
  } else if (status.kind !== 'absent') throw Error('Port 9091 is occupied or unavailable; nothing was stopped.');
  if (check) throw Error('NovaWatch is stopped. Double-click START.bat to start it.');
  const child = spawn(process.execPath,[path.join(__dirname,'server.cjs')],{cwd:__dirname,stdio:'inherit'});
  const finished = new Promise(resolve=>{
    child.once('error',error=>resolve({error}));
    child.once('exit',(code,signal)=>resolve({code,signal}));
  });
  let outcome;
  for (let i=0;i<20;i++) {
    outcome = await Promise.race([finished,wait(250)]);
    if (outcome) break;
    status = await probe();
    if(status.kind==='novawatch')break;
  }
  if (status.kind!=='novawatch'||status.pid!==String(child.pid)||outcome||child.exitCode!==null) {
    if (!outcome && child.pid) child.kill();
    throw outcome?.error || Error('NovaWatch did not start on port 9091.');
  }
  console.log('Keep this window open. Press Ctrl+C or close it to stop NovaWatch.');
  if (!noOpen) {try { await openDashboard(); } catch (err) { console.error(err.message); }}
  outcome = await finished;
  if (outcome.error) throw outcome.error;
  process.exitCode = outcome.code ?? 0;
}
main().catch(error=>{console.error(error.message);process.exitCode=1;});
