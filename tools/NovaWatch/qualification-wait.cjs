'use strict';
const fs=require('node:fs');
const path=require('node:path');
const {randomUUID,createHash}=require('node:crypto');
const {execFileSync}=require('node:child_process');
const {EVEOS_ROOT}=require('./paths.cjs');
const terminal=['PASS','FAIL','HELD','INTERRUPTED','PARTIAL'];
function registered(r){
  const git=(...args)=>execFileSync('git',args,{cwd:EVEOS_ROOT,timeout:3000,encoding:'utf8',stdio:['ignore','pipe','pipe']});
  const entry=git('worktree','list','--porcelain','-z').split('\0\0')
    .find(row=>row.startsWith('worktree ')&&path.resolve(row.split('\0')[0].slice(9))===r.worktree);
  if(!entry)return false;
  if(!entry.split('\0').includes('HEAD '+r.head))return 'changed';
  return git('rev-parse','--verify',r.head+'^{tree}').trim()===r.tree;
}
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
function createQualificationWait({directory,clock=Date.now,processAlive=alive,approved=registered}){
  const request=path.join(directory,'qualification-wait.json');
  const completed=path.join(directory,'qualification-wait.receipt.json');
  const parentDir=path.resolve(directory,'..');
  fs.mkdirSync(parentDir,{recursive:true});
  const root=fs.realpathSync(parentDir);
  let settled=null,stoppedAt=null,observedId=null;
  try{settled=boundedFile(completed,1024)?.id??null;}catch{}
  let trusted=null,changed=false;
  function read(armedAt=0){
    let r;
    try{r=boundedFile(request,4096);}catch{return null;}
    const now=clock();
    const linked=r?.version===2, limit=linked?7200000:maxWait;
    if(!r||!/^[0-9a-f-]{36}$/i.test(r.id??'')||(!linked&&r.id===settled)||
      !Number.isSafeInteger(r.pid)||r.pid<=0||r.pid===process.pid||
      !Number.isSafeInteger(r.registeredAt)||r.registeredAt>now||
      !Number.isSafeInteger(r.deadline)||r.deadline<=r.registeredAt||
      r.deadline-r.registeredAt>limit||(!linked&&now>r.deadline+maxWait)||
      typeof r.report!=='string')return null;
    if(linked){
      if(!['running','exited'].includes(r.state)||typeof r.worktree!=='string'||!path.isAbsolute(r.worktree)||
        ![r.head,r.tree].every(x=>typeof x==='string'&&/^[0-9a-f]{40}$/.test(x))||
        !/^data\/runtime\/smoke-results\/timed-qualification\/affected-\d{8}T\d{12}Z\/report\.json$/.test(r.report)||
        r.registeredAt<armedAt)return null;
      if(r.id===settled)return {id:r.id,state:'settled'};
      const identity=JSON.stringify([r.id,r.worktree,r.head,r.tree,r.pid,r.report,r.registeredAt,r.deadline,r.state]);
      if(identity!==trusted){
        try{
          const check=approved(r);
          if(!check||fs.realpathSync(r.worktree)!==r.worktree)return null;
          changed=check==='changed';
          trusted=identity;
        }catch{return null;}
      }
    }else if(r.version!==undefined||
      !/^[A-Za-z0-9][A-Za-z0-9._-]*\/data\/runtime\/smoke-results\/timed-qualification\/affected-\d{8}T\d{12}Z\/report\.json$/.test(r.report))return null;
    if(observedId!==r.id){observedId=r.id;stoppedAt=null;}
    const report=path.join(linked?r.worktree:root,r.report);
    try{
      const parent=fs.realpathSync(path.dirname(report));
      if(parent!==path.dirname(report))return null;
    }catch{return null;}
    const ready=reason=>({state:'ready',id:r.id,reason:linked?reason+' at '+r.head.slice(0,10):reason,acknowledge(){
      const tmp=completed+'.'+randomUUID()+'.tmp';
      try{
        if(boundedFile(request,4096)?.id!==r.id)return false;
        fs.writeFileSync(tmp,JSON.stringify({id:r.id,reason,at:clock()}),{flag:'wx',flush:true,mode:0o600});
        fs.renameSync(tmp,completed);settled=r.id;return true;
      }catch{try{fs.unlinkSync(tmp);}catch{}return false;}
    }});
    if(linked&&changed&&r.state==='exited')return ready('qualification candidate changed, reconcile before continuing');
    if(linked&&r.state==='exited'){
      if(!r.reportSha256)return ready('qualification exited without a final report');
      try{
        const stat=fs.lstatSync(report);
        if(stat.isFile()&&stat.size<=2*1024*1024){
          const raw=fs.readFileSync(report),result=JSON.parse(raw);
          if(createHash('sha256').update(raw).digest('hex')===r.reportSha256&&
              result.schema==='eveos.timed-qualification.v3'&&result.profile==='affected'&&
              result.inputSourceMaterial?.head===r.head&&result.inputSourceMaterial.tree===r.tree&&terminal.includes(result.status))
            return ready('qualification result ready: '+result.status);
        }
      }catch{}
      return ready('qualification receipt mismatch, reconcile before continuing');
    }
    if(!linked)try{
      const result=boundedFile(report,2*1024*1024);
      if(result?.schema==='eveos.timed-qualification.v3'&&
          terminal.includes(result.status))
        return ready('qualification result ready: '+result.status);
    }catch{}
    if(now>=r.deadline)return ready('qualification wait timed out');
    if(linked)try{
      if(now-fs.lstatSync(request).mtimeMs>90000)return ready('qualification heartbeat lost, verify the executor');
    }catch{return null;}
    if(processAlive(r.pid)){stoppedAt=null;return {state:'waiting'};}
    stoppedAt??=now;
    return now-stoppedAt>=5000?ready('qualification process exited without a final report'):{state:'waiting'};
  }
  return read;
}
module.exports={createQualificationWait};
