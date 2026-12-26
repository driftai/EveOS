'use strict';
const fs=require('node:fs');
const path=require('node:path');
const {randomUUID}=require('node:crypto');
const maxWait=45*60*1000;
function boundedFile(name,max){
  const stat=fs.lstatSync(name);
  if(!stat.isFile()||stat.size>max)return null;
  const raw=fs.readFileSync(name,'utf8');
  return raw.length<=max?JSON.parse(raw.replace(/^\uFEFF/,'')):null;
}
function alive(pid){
  try{process.kill(pid,0);return true;}
  catch(e){return e.code!=='ESRCH';}
}
function createQualificationWait({directory,clock=Date.now,processAlive=alive}){
  const request=path.join(directory,'qualification-wait.json');
  const completed=path.join(directory,'qualification-wait.receipt.json');
  const parentDir=path.resolve(directory,'..');
  fs.mkdirSync(parentDir,{recursive:true});
  const root=fs.realpathSync(parentDir);
  let settled=null,stoppedAt=null,observedId=null;
  try{settled=boundedFile(completed,1024)?.id??null;}catch{}
  function read(){
    let r;
    try{r=boundedFile(request,4096);}catch{return null;}
    const now=clock();
    if(!r||!/^[0-9a-f-]{36}$/i.test(r.id??'')||r.id===settled||
      !Number.isSafeInteger(r.pid)||r.pid<=0||r.pid===process.pid||
      !Number.isSafeInteger(r.registeredAt)||r.registeredAt>now||
      !Number.isSafeInteger(r.deadline)||r.deadline<=r.registeredAt||
      r.deadline-r.registeredAt>maxWait||now>r.deadline+maxWait||
      typeof r.report!=='string'||
      !/^[A-Za-z0-9][A-Za-z0-9._-]*\/data\/runtime\/smoke-results\/timed-qualification\/affected-\d{8}T\d{12}Z\/report\.json$/.test(r.report))return null;
    if(observedId!==r.id){observedId=r.id;stoppedAt=null;}
    const report=path.join(root,r.report);
    try{
      const parent=fs.realpathSync(path.dirname(report));
      if(path.relative(root,parent).startsWith('..')||path.isAbsolute(path.relative(root,parent)))return null;
    }catch{return null;}
    const ready=reason=>({state:'ready',reason,acknowledge(){
      settled=r.id;
      const tmp=completed+'.'+randomUUID()+'.tmp';
      try{fs.writeFileSync(tmp,JSON.stringify({id:r.id}),{flag:'wx'});fs.renameSync(tmp,completed);}
      catch{try{fs.unlinkSync(tmp);}catch{}}
    }});
    try{
      const result=boundedFile(report,2*1024*1024);
      if(result?.schema==='eveos.timed-qualification.v3'&&
          ['PASS','FAIL','INTERRUPTED','PARTIAL'].includes(result.status))
        return ready('qualification result ready: '+result.status);
    }catch{}
    if(now>=r.deadline)return ready('qualification wait timed out');
    if(processAlive(r.pid)){stoppedAt=null;return {state:'waiting'};}
    stoppedAt??=now;
    return now-stoppedAt>=5000?ready('qualification process exited without a final report'):{state:'waiting'};
  }
  return read;
}
module.exports={createQualificationWait};
