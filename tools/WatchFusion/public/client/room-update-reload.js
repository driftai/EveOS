/* A restored room may request one same-page reload, never a URL navigation. */
(() => {
  'use strict';
  const build=window.WatchFusionRoomBuild||'wf-rc1',pattern=/^wf-rc[0-9a-z-]{1,48}$/,uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  let pending=null,receipt=null,inFlight=null;
  function observe(next,room,member){
    const notice=next?.maintenanceUpdate;
    if(!notice||!room||!member||next.roomId!==room||!Array.isArray(next.members)||!next.members.some(m=>m.id===member)||
        !uuid.test(notice.generation||'')||!pattern.test(notice.build||'')||notice.build===build||pending)return false;
    // Use the server's own timestamp for expiry; don't assume device wall clocks agree.
    if(!Number.isFinite(next.serverTime)||!Number.isFinite(notice.expiresAt)||notice.expiresAt<=next.serverTime||notice.expiresAt-next.serverTime>600000)return false;
    const key='wf-room-update-v1';
    // If private session storage is inaccessible, do not reload blindly and risk a loop.
    try{
      const old=JSON.parse(sessionStorage.getItem(key)||'[]');
      if(!Array.isArray(old)||old.length>16)return false;
      if(old.some(x=>x?.room===room&&x.generation===notice.generation))return false;
      const live=old.filter(x=>Number.isFinite(x?.expiresAt)&&x.expiresAt>next.serverTime);
      if(live.length>=16)return false; // fail closed; do not evict an active generation
      live.push({room,generation:notice.generation,expiresAt:notice.expiresAt});
      sessionStorage.setItem(key,JSON.stringify(live));
      const check=JSON.parse(sessionStorage.getItem(key)||'[]');if(!Array.isArray(check)||!check.some(x=>x?.room===room&&x.generation===notice.generation))return false;
    }catch{return false;}
    pending={room,member,generation:notice.generation};
    // The normal join path preserves saved room/member identity. Suppress only this reload's leave beacon.
    try{window.watchFusionYoutubeLayout?.captureReload?.(room,member,true);}catch{}
    try{location.reload();return true;}catch{pending=null;return false;}
  }
  async function acknowledge(next,room,member,hostLinkRestored,send){
    const n=next?.maintenanceUpdate;
    if(pending||!n||next.roomId!==room||!member||typeof member.memberId!=='string'||!Array.isArray(next.members)||!next.members.some(m=>m.id===member.publicId)||n.build!==build||!uuid.test(n.generation||'')||!Number.isFinite(next.serverTime)||!Number.isFinite(n.expiresAt)||n.expiresAt<=next.serverTime||n.expiresAt-next.serverTime>600000)return false;
    if(next.linkedSourceActive&&next.hostId===member.publicId&&hostLinkRestored!==true)return false;
    const key=JSON.stringify([room,member.memberId,n.generation,build]);
    if(receipt===key)return true;if(inFlight)return false;
    inFlight=key;try{const reply=await send({generation:n.generation,build,hostLinkRestored:hostLinkRestored===true});if(reply?.ok===true){receipt=key;return true;}return false;}catch{return false;}finally{if(inFlight===key)inFlight=null;}
  }
  window.WatchFusionRoomUpdate=Object.freeze({build,observe,acknowledge,shouldSuppressLeave:(room,member)=>pending?.room===room&&pending?.member===member});
})();
