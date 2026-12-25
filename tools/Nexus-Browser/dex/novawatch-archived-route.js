'use strict';
const fs=require('node:fs'),path=require('node:path');
const {createHash,timingSafeEqual,randomUUID}=require('node:crypto');
const sha=x=>createHash('sha256').update(x).digest('hex');
const local=new Set(['127.0.0.1','::1','::ffff:127.0.0.1']);
const root='/novawatch/archived-receipt';
function createArchivedRoute({directory,durability,readGrant,binding,stillBound,watch=fetch,clock=Date.now}){
 let challenge=null,busy=false;
 const load=name=>{const p=path.join(directory,name);if(fs.statSync(p).size>262144)throw Error('archive evidence too large');return fs.readFileSync(p);};
 function approvedOwner(token){
  if(!/^[a-f0-9]{64}$/.test(token||''))return false;
  const expected=JSON.parse(load('recurring-owner-authorization.json')).ownerDigest;
  return /^[a-f0-9]{64}$/.test(expected||'')&&timingSafeEqual(Buffer.from(expected),Buffer.from(sha(token)));
 }
 async function inspect(){
  const bytes=load('archived-receipt-case.json'),digest=sha(bytes),c=JSON.parse(bytes);
  if(c.schema!=='novawatch-archived-receipt-case-v1')return null;
  const current=load('continuation-control-audit.jsonl').toString('utf8').trim().split(/\r?\n/).map(JSON.parse);
  const old=current.find(a=>a.actor==='Drift'&&a.action==='start-mission'&&a.armId===c.originalArmId);
  const latest=current.filter(a=>a.actor==='Drift'&&a.action==='start-mission').at(-1);
  if(!old||old.at!==c.input.transcript.originalArmAt||old.expires!==c.oldExpires||
     !latest||latest.armId!==c.input.currentArm||latest.expires!==c.currentExpiry)return null;
  const r=await watch('http://127.0.0.1:9091/api/status',{redirect:'error',signal:AbortSignal.timeout(1200)});
  if(!r.ok)return null;
  const s=await r.json(),q=s.recurring,b=binding(c.input.transcript.url);
  if(!q||!b||!stillBound(b)||s.manualDeliveryPending!==false||q.productionSending!==false||
     q.pendingOwner||q.pendingRecovery||q.phase!=='uncertain'||q.expires!==c.currentExpiry||
     q.remainingAttempts!==c.currentRemaining||q.deliveryDisposition!=='unresolved')return null;
  const g=readGrant(b.url);
  if(g?.mode!=='manual'||g.pending)return null;
  const input={...c.input,binding:b,transportJournal:{...c.input.transportJournal,pending:null}};
  const proof=durability().previewArchivedRecurring(input);
  if(!proof)return null;
  return {digest,input,proof,remaining:q.remainingAttempts,expires:q.expires,scopeVersion:q.scopeVersion};
 }
 const same=(a,b)=>a.digest===b.digest&&a.scopeVersion===b.scopeVersion&&JSON.stringify(a.input.binding)===JSON.stringify(b.input.binding)&&
    a.proof.messageId===b.proof.messageId&&a.proof.payloadDigest===b.proof.payloadDigest;
 return async function archived(req,res){
  const reply=(code,row)=>res.writeHead(code,{'Content-Type':'application/json','Cache-Control':'no-store'}).end(JSON.stringify(row));
  let own=false;
  try{
   if(!local.has(req.socket.remoteAddress)||req.headers.origin||req.method!=='POST'||busy||
      !approvedOwner(/^Bearer ([a-f0-9]{64})$/.exec(req.headers.authorization||'')?.[1]))return reply(403,{ok:false});
   const target=new URL(req.url,'http://127.0.0.1');
   if(target.pathname!==root||!['preview','confirm'].includes(target.searchParams.get('stage')))return reply(404,{ok:false});
   busy=true;own=true;
   const s=await inspect();
   if(!s)return reply(409,{ok:false,reason:'Receipt, authorization, or locked room is no longer exact.'});
   if(target.searchParams.get('stage')==='preview'){
    const key=randomUUID(),until=clock()+90000;challenge={key,until,s};
    return reply(200,{ok:true,challenge:key,until,priorAttempt:s.proof.ordinal,remaining:s.remaining,expires:s.expires,evidence:s.proof.payloadDigest});
   }
   const a=challenge;challenge=null;
   if(!a||a.until<=clock()||target.searchParams.get('challenge')!==a.key||!same(a.s,s))return reply(409,{ok:false});
   const yes=await durability().settleArchivedRecurring(s.input,p=>
     clock()<a.until&&stillBound(s.input.binding)&&readGrant(s.input.binding.url)?.mode==='manual'&&
     !readGrant(s.input.binding.url)?.pending&&p.messageId===s.proof.messageId&&p.payloadDigest===s.proof.payloadDigest);
   return reply(yes?200:409,{ok:yes,priorReceiptRecorded:yes,currentMissionStillHeld:true,noReplay:true,noRearm:true});
  }catch{return reply(409,{ok:false});}finally{if(own)busy=false;}
 };
}
module.exports={createArchivedRoute};

