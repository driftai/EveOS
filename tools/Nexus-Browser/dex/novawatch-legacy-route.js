'use strict';
const {createHash}=require('node:crypto');
const sha=x=>createHash('sha256').update(x).digest('hex');
function createLegacyRoute({durability,readGrant,releaseGrant,bound,clock=Date.now,fetcher=fetch}){
  let busy=false;
  return async function legacyRoute(req,res){
    const reply=(code,value)=>res.writeHead(code,{'Content-Type':'application/json','Cache-Control':'no-store'}).end(JSON.stringify(value));
    const token=/^Bearer ([a-f0-9]{64})$/.exec(req.headers.authorization||'')?.[1];
    if(!token||req.method!=='POST'||!['127.0.0.1','::ffff:127.0.0.1','::1'].includes(req.socket.remoteAddress)||
       req.headers.origin||busy)return reply(403,{ok:false});
    busy=true;
    try{
      const grantResponse=await fetcher('http://127.0.0.1:9091/api/recurring-recovery-authority',
        {headers:{Authorization:'Bearer '+token},redirect:'error',signal:AbortSignal.timeout(1800)});
      if(!grantResponse.ok)return reply(403,{ok:false});
      const input=await grantResponse.json(), d=durability();
      const exact=()=>clock()<input.deadline&&bound(input.binding);
      const transport=()=>readGrant(input.binding.url);
      const holdMatches=h=>h?.id===input.transportHold?.id&&h.at===input.transportHold.at&&h.origin==='automatic';
      if(!exact()||!holdMatches(transport()?.pending))return reply(409,{ok:false});
      const p=d.previewLegacyRecurring(input);
      if(!p)return reply(409,{ok:false});
      let committed=d.query(input.requestId).entry?.recurringReceipt===sha(p.messageId);
      if(!committed)committed=await d.settleLegacyRecurring(input,q=>exact()&&p.messageId===q.messageId&&
         p.payloadDigest===q.payloadDigest&&holdMatches(transport()?.pending));
      if(!committed||d.query(input.requestId).entry?.recurringReceipt!==sha(p.messageId))return reply(409,{ok:false});
      const holdReleased=await d.releaseLegacyTransport(p,{checkExactOwnerProof:q=>exact()&&q===p,
         compareAndRelease:hold=>{
           const grant=transport();
           return exact()&&holdMatches(hold)&&holdMatches(grant?.pending)&&releaseGrant(grant,hold.id,null);
         }});
      return reply(holdReleased?200:409,{settled:true,holdReleased});
    }catch{return reply(409,{ok:false});}finally{busy=false;}
  };
}
module.exports={createLegacyRoute};
