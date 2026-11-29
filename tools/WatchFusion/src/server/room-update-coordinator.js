// A restored room's reload receipt is not a playback or synchronization witness.
import crypto from 'node:crypto';
const uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const buildPattern=/^wf-rc[0-9a-z-]{1,48}$/;
export function clientBuild(bundle,generation=''){
  if(typeof bundle!=='string'||typeof generation!=='string'||(generation&&!uuid.test(generation)))throw Error('ROOM_UPDATE_BUILD_INPUT');
  return 'wf-rc'+crypto.createHash('sha256').update(generation+'\0').update(bundle).digest('hex').slice(0,40);
}
export function stampClientBundle(bundle,generation=''){
  const build=clientBuild(bundle,generation);
  return {build,bundle:'window.WatchFusionRoomBuild='+JSON.stringify(build)+';\n'+bundle};
}
// The original membership set is immutable for this generation; a newly joined
// device cannot impersonate a missing original member or prove it has returned.
export function createRoomUpdateCoordinator({generation,build,records,lookup,now=Date.now(),ttl=600000}){
  if(!uuid.test(generation||'')||!buildPattern.test(build||'')||!Array.isArray(records)||records.length>16||typeof lookup!=='function'||!Number.isSafeInteger(now)||!Number.isSafeInteger(ttl)||ttl<1||ttl>600000)throw Error('ROOM_UPDATE_COORDINATOR_INVALID');
  const expiry=now+ttl,entries=new Map();
  for(const {room,link} of records){
    if(!room||lookup(room.id)!==room||entries.has(room.id)||!(room.members instanceof Map)||room.members.size>64||link&&room.linkedSourceId!==link)throw Error('ROOM_UPDATE_COORDINATOR_SCOPE');
    entries.set(room.id,{room,host:room.hostId,link:link||null,media:JSON.stringify(room.source||null),expected:new Set(room.members.keys()),ack:new Set()});
  }
  function current(e){return lookup(e.room.id)===e.room&&e.room.hostId===e.host&&(e.room.linkedSourceId||null)===e.link&&JSON.stringify(e.room.source||null)===e.media&&[...e.expected].every(id=>e.room.members.has(id));}
  function acknowledge(roomId,memberId,body,at=Date.now(),hostReclaimed=()=>false){
    const e=entries.get(roomId);
    if(at<now||at>=expiry||!e||!current(e)||!e.expected.has(memberId)||!body||Object.keys(body).length!==3||body.generation!==generation||body.build!==build||typeof body.hostLinkRestored!=='boolean')return false;
    if(e.link&&memberId===e.host&&(body.hostLinkRestored!==true||hostReclaimed(e.room,e.link,memberId)!==true))return false;
    e.ack.add(memberId);return true;
  }
  function status(sourceReady=()=>false,at=Date.now()){
    let expected=0,acknowledged=0,rooms=0,links=0,readyLinks=0,changed=0;
    for(const e of entries.values()){
      expected+=e.expected.size;if(!current(e)){changed++;continue;}rooms++;acknowledged+=e.ack.size;
      if(e.link){links++;if(sourceReady(e.room,e.link,at)===true)readyLinks++;}
    }
    const expired=at<now||at>=expiry;
    return {generation,build,rooms:entries.size,validRooms:rooms,expectedMembers:expected,acknowledgedMembers:acknowledged,linkedRooms:links,readyLinks,scopeChanged:changed,expired,allMembersAcknowledged:!expired&&!changed&&acknowledged===expected,allPublishersReady:!expired&&!changed&&links===readyLinks};
  }
  return Object.freeze({acknowledge,status});
}
// A fresh, muted publisher on its original stream and media identity, not a
// stale restored report. This proves transport availability only, not phase lock.
export function publisherReady(room,link,stream,mediaMatches,at=Date.now()){
  const m=stream?.metadata;
  return !!(room&&stream&&room.linkedSourceId===link&&stream.id===link&&stream.roomId===room.id&&stream.linkedMemberId===room.hostId&&stream.publisher?.readyState===1&&stream.recoveryPublisherWitness?.socket===stream.publisher&&stream.recoveryPublisherWitness.seq===m?.deliverySeq&&stream.restoredPublisherOrigin&&stream.maintenancePublisherOrigin===stream.restoredPublisherOrigin&&Number.isSafeInteger(m?.deliverySeq)&&m.deliverySeq>0&&Number.isFinite(m.relayReceivedAt)&&at-m.relayReceivedAt>=0&&at-m.relayReceivedAt<=1500&&m.tabMuted===true&&m.buffering!==true&&!m.status&&mediaMatches===true);
}
