'use strict';
const test=require('node:test'), assert=require('node:assert/strict');
const {consoleTrace}=require('../console-log.cjs');
test('operator console traces changes once and never prints message contents',()=>{
  const lines=[], trace=consoleTrace({write:x=>lines.push(x),time:()=> '2:40:00 PM'});
  const status={monitoring:true,target:{origin:'web',identity:'PRIVATE CHAT URL'},bridgeConnected:true,
    exactTargetSelected:true,state:'unknown',reason:'No generation signal.',quietObserved:true,quietMs:1000,
    inactivitySeconds:150,primed:false,continuationMessage:'PRIVATE SETTINGS TEXT'};
  trace.sample(status);
  trace.sample({...status,quietMs:140000});
  assert.equal(lines.length,4);
  trace.sample({...status,quietMs:151000});
  trace.sample({...status,quietMs:156000});
  trace.sample({...status,bridgeConnected:false,exactTargetSelected:false,state:'disconnected',reason:'Nexus disconnected.',quietObserved:false});
  trace.sample({...status,monitoring:false});
  const output=lines.join('\n');
  assert.match(output,/Monitoring started: ChatGPT web/);
  assert.match(output,/Exact Nova tab matched/);
  assert.match(output,/Activity: unknown/);
  assert.equal(lines.filter(x=>x.includes('No message sent')).length,1);
  assert.match(output,/Nexus not connected/);
  assert.match(output,/Monitoring stopped/);
  assert.doesNotMatch(output,/PRIVATE/);
});
