/* Tab-local proof for the already-paired host. Never export or display credentials. */
(() => {
  'use strict';
  const key='wf-room-host-link-v1', uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i, token=/^[0-9a-f]{48}$/;
  let epoch=0, pending=null;
  const valid=s=>s&&/^[A-Z0-9_-]{3,32}$/.test(s.room||'')&&uuid.test(s.member||'')&&uuid.test(s.publicId||'');
  const same=(a,b)=>valid(a)&&valid(b)&&a.room===b.room&&a.member===b.member&&a.publicId===b.publicId;
  const proof=p=>p&&uuid.test(p.id||'')&&token.test(p.publisherToken||'');
  function read(){try{const p=JSON.parse(sessionStorage.getItem(key)||'null');return valid(p)&&proof(p)?p:null;}catch{return null;}}
  function forget(){epoch++;pending=null;try{sessionStorage.removeItem(key);}catch{}}
  function remember(scope,link){
    if(!valid(scope)||scope.host!==true||!proof(link)||link.roomId!==scope.room)return false;
    epoch++;pending=null;const p={room:scope.room,member:scope.member,publicId:scope.publicId,id:link.id,publisherToken:link.publisherToken};
    try{sessionStorage.setItem(key,JSON.stringify(p));const saved=read();return same(p,saved)&&saved.id===p.id&&saved.publisherToken===p.publisherToken;}catch{return false;}
  }
  async function reclaim({scope,verify,adopt}){
    const before=scope(),p=read();if(!p||!same(before,p)||before.host!==true||before.linked!==true||before.active)return false;
    if(pending)return pending.promise;
    const serial=epoch,job={};pending=job;
    job.promise=(async()=>{
      let reply;try{reply=await verify(p);}catch{return false;}
      const after=scope();if(serial!==epoch||!same(before,after)||after.host!==true||after.linked!==true||after.active)return false;
      if(reply?.ok!==true){if(reply?.denied===true)forget();return false;}
      // Only the captured proof is used; ignore any credentials in a server response.
      adopt({id:p.id,publisherToken:p.publisherToken,roomId:p.room});return true;
    })().catch(()=>false).finally(()=>{if(pending===job)pending=null;});
    return job.promise;
  }
  // A still-open document must prove the same active link to the new runtime.
  // Do not replace the peer, rewrite its credentials or forget on a transient failure.
  async function revalidate({scope,activeLink,verify}){
    const before=scope(),p=read(),link=activeLink(),serial=epoch;
    const matches=(s,l)=>same(s,p)&&s.host===true&&s.linked===true&&s.active===true&&l===link&&proof(l)&&l.roomId===p.room&&l.id===p.id&&l.publisherToken===p.publisherToken;
    if(!p||!matches(before,link))return false;
    try{const reply=await verify(p);return reply?.ok===true&&serial===epoch&&matches(scope(),activeLink());}catch{return false;}
  }
  async function verify(url,p){
    const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),3500);
    try{const res=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json','x-member-id':p.member},body:JSON.stringify({roomId:p.room,publisherToken:p.publisherToken}),cache:'no-store',redirect:'error',signal:ctl.signal});
      if(res.status===403||res.status===404)return {denied:true};if(!res.ok)return {ok:false};const body=await res.json();return {ok:body?.ok===true};
    }finally{clearTimeout(timer);}
  }
  window.WatchFusionHostLinkRestore=Object.freeze({remember,forget,reclaim,revalidate,verify});
})();
