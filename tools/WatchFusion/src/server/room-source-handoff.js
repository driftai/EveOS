// Private maintenance pairing records. Never include in a public room state or diagnostic receipt.
import crypto from 'node:crypto';
import {validateCheckpoint} from './room-continuity.js';
const need=(v,c)=>{if(!v)throw Error(c);};
const token=/^[a-f0-9]{48}$/,extension=/^[a-p]{32}$/;
const MAX=32768;
function scope(cp,now){return validateCheckpoint(cp,now);}
function aad(cp){return Buffer.from('WatchFusion-RoomSourceHandoff-v1:'+crypto.createHash('sha256').update(JSON.stringify(cp)).digest('hex'));}
function validRecord(r,room,ids){
  need(r&&typeof r==='object'&&!Array.isArray(r)&&Object.keys(r).length===6&&r.id===room.expectedLink&&r.roomId===room.id&&r.memberId===room.hostId&&token.test(r.publisherToken||'')&&token.test(r.viewerToken||'')&&r.publisherToken!==r.viewerToken&&extension.test(r.extensionId||'')&&(!ids||ids.has(r.extensionId)),'ROOM_SOURCE_PAIRING_INVALID');
  return {id:r.id,roomId:r.roomId,memberId:r.memberId,publisherToken:r.publisherToken,viewerToken:r.viewerToken,extensionId:r.extensionId};
}
export function validateSourceHandoff(checkpoint,records,{now=Date.now(),trustedIds=null}={}){
  const cp=scope(checkpoint,now),rooms=cp.rooms.filter(r=>r.expectedLink);
  need(Array.isArray(records)&&records.length===rooms.length,'ROOM_SOURCE_PAIRING_COUNT');
  const tokens=new Set();return rooms.map(room=>{const r=validRecord(records.find(v=>v?.id===room.expectedLink),room,trustedIds);need(!tokens.has(r.publisherToken)&&!tokens.has(r.viewerToken),'ROOM_SOURCE_PAIRING_COLLISION');tokens.add(r.publisherToken);tokens.add(r.viewerToken);return r;});
}
// Caller must quiesce room mutations first. Reject unsupported/standalone streams rather than silently losing them.
export function captureSourceHandoff(checkpoint,streams,{now=Date.now(),trustedIds}={}){
  const cp=scope(checkpoint,now);need(streams instanceof Map&&trustedIds instanceof Set,'ROOM_SOURCE_CAPTURE_INVALID');
  const linked=cp.rooms.filter(r=>r.expectedLink);need(streams.size===linked.length,'ROOM_SOURCE_CAPTURE_SCOPE');
  const records=linked.map(room=>{const s=streams.get(room.expectedLink),m=s?.metadata;
    need(s?.id===room.expectedLink&&s.roomId===room.id&&s.linkedMemberId===room.hostId&&s.publisher?.readyState===1&&trustedIds.has(s.maintenancePublisherOrigin)&&Number.isSafeInteger(m?.deliverySeq)&&m.deliverySeq>0&&Number.isFinite(m.relayReceivedAt)&&now-m.relayReceivedAt>=0&&now-m.relayReceivedAt<=1500&&m.tabMuted===true,'ROOM_SOURCE_CAPTURE_UNVERIFIED');
    return {id:s.id,roomId:s.roomId,memberId:s.linkedMemberId,publisherToken:s.publisherToken,viewerToken:s.viewerToken,extensionId:s.maintenancePublisherOrigin};});
  return validateSourceHandoff(cp,records,{now,trustedIds});
}
export function sealSourceHandoff(checkpoint,records,key,now=Date.now()){
  const cp=scope(checkpoint,now);need(Buffer.isBuffer(key)&&key.length===32,'ROOM_SOURCE_KEY');const data=Buffer.from(JSON.stringify(validateSourceHandoff(cp,records,{now})));need(data.length<=MAX,'ROOM_SOURCE_LIMIT');
  const iv=crypto.randomBytes(12),c=crypto.createCipheriv('aes-256-gcm',key,iv);c.setAAD(aad(cp));return Buffer.concat([Buffer.from('WFSH1'),iv,c.update(data),c.final(),c.getAuthTag()]);
}
export function openSourceHandoff(checkpoint,bytes,key,now=Date.now()){
  const cp=scope(checkpoint,now);need(Buffer.isBuffer(bytes)&&bytes.length>=33&&bytes.length<=MAX+33&&bytes.subarray(0,5).toString()==='WFSH1'&&Buffer.isBuffer(key)&&key.length===32,'ROOM_SOURCE_ENVELOPE');let value;
  try{const d=crypto.createDecipheriv('aes-256-gcm',key,bytes.subarray(5,17));d.setAAD(aad(cp));d.setAuthTag(bytes.subarray(-16));value=JSON.parse(Buffer.concat([d.update(bytes.subarray(17,-16)),d.final()]).toString('utf8'));}catch{throw Error('ROOM_SOURCE_AUTHENTICATION');}
  return validateSourceHandoff(cp,value,{now});
}
// Preflight every room before mutating any map; restored streams start with no sensor/socket history.
export function restoreSourceHandoff(checkpoint,records,{streams,lookupRoom,trustedIds,now=Date.now()}={}){
  need(streams instanceof Map&&streams.size===0&&typeof lookupRoom==='function'&&trustedIds instanceof Set,'ROOM_SOURCE_RESTORE_CONFLICT');
  const pairs=validateSourceHandoff(checkpoint,records,{now,trustedIds});const next=pairs.map(r=>{const room=lookupRoom(r.roomId);
    need(room?.id===r.roomId&&room.hostId===r.memberId&&room.members?.has(r.memberId)&&!room.linkedSourceId,'ROOM_SOURCE_RESTORE_OWNER');
    return {room,stream:{id:r.id,roomId:r.roomId,linkedMemberId:r.memberId,publisherToken:r.publisherToken,viewerToken:r.viewerToken,restoredPublisherOrigin:r.extensionId,viewers:new Map(),syncSamples:new Map(),publisher:null,metadata:{},at:now}};});
  for(const {room,stream} of next){streams.set(stream.id,stream);room.linkedSourceId=stream.id;}
  return {generation:checkpoint.generation,links:next.length};
}
export function restoredPublisherAllowed(stream,origin){return !stream.restoredPublisherOrigin||stream.restoredPublisherOrigin===origin;}
