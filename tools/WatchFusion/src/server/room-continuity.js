// Room continuity primitives. Only a trusted local maintenance coordinator may call them.
// No route, automatic startup import, filesystem write, or playback command is registered here.
import crypto from 'node:crypto';
const MAX_BYTES=64*1024*1024,MAX_AGE=10*60*1000,MAX_ROOMS=16,MAX_MEMBERS=64;
const MAX_IMAGE=12*1024*1024,MAX_ROOM_IMAGES=32*1024*1024;
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const ROOM=/^[A-Z0-9_-]{3,32}$/,ALIAS=/^[0-9]{1,12}$/,ACCOUNT=/^[A-Za-z0-9_-]{8,80}$/;
const BUILD=/^wf-rc[0-9a-z-]{1,48}$/;
const need=(ok,code)=>{if(!ok)throw Error(code);};
const object=v=>!!v&&typeof v==='object'&&!Array.isArray(v);
const number=(v,min,max)=>typeof v==='number'&&Number.isFinite(v)&&v>=min&&v<=max;
const str=(v,max)=>typeof v==='string'&&v.length<=max;
const nullable=(v,re)=>v===null||typeof v==='string'&&re.test(v);
const bool=v=>typeof v==='boolean';
const integer=(v,min,max)=>Number.isSafeInteger(v)&&v>=min&&v<=max;
const own=(v,k)=>Object.prototype.hasOwnProperty.call(v,k);
const keys=(v,allowed)=>object(v)&&Object.keys(v).every(k=>allowed.includes(k));
function unique(list,key){return new Set(list.map(x=>x[key])).size===list.length;}
function sourceCopy(source){
  // The first qualification covers the linked-YouTube and ordinary YouTube paths only.
  need(keys(source,['type','videoId','originalUrl'])&&source.type==='youtube'&&nullable(source.videoId,/^[A-Za-z0-9_-]{11}$/)&&
    (source.originalUrl===null||str(source.originalUrl,4096)),'ROOM_SOURCE_UNSUPPORTED');
  return {type:'youtube',videoId:source.videoId,originalUrl:source.originalUrl};
}
function playbackCopy(p){
  need(object(p)&&bool(p.paused)&&bool(p.ended)&&bool(p.muted)&&number(p.position,0,1e9)&&number(p.rate,.25,2)&&number(p.volume,0,100)&&integer(p.updatedAt,0,Number.MAX_SAFE_INTEGER),'ROOM_PLAYBACK_INVALID');
  return {paused:p.paused,ended:p.ended,position:p.position,rate:p.rate,volume:p.volume,muted:p.muted,updatedAt:p.updatedAt};
}
function memberCopy(m){
  need(object(m)&&UUID.test(m.id||'')&&UUID.test(m.publicId||'')&&ACCOUNT.test(m.accountId||'')&&str(m.name,80)&&integer(m.joinedAt,0,Number.MAX_SAFE_INTEGER)&&integer(m.lastSeen,0,Number.MAX_SAFE_INTEGER),'ROOM_MEMBER_INVALID');
  return {id:m.id,publicId:m.publicId,accountId:m.accountId,name:m.name,joinedAt:m.joinedAt,lastSeen:m.lastSeen};
}
function messageCopy(m){
  need(object(m)&&UUID.test(m.id||'')&&UUID.test(m.memberId||'')&&str(m.name,80)&&str(m.text,256*1024)&&integer(m.at,0,Number.MAX_SAFE_INTEGER),'ROOM_MESSAGE_INVALID');
  const out={id:m.id,memberId:m.memberId,name:m.name,text:m.text,at:m.at};
  if(m.attachment){need(UUID.test(m.attachment.id||''),'ROOM_ATTACHMENT_REFERENCE_INVALID');out.attachmentId=m.attachment.id;}
  else if(own(m,'attachmentId')){need(UUID.test(m.attachmentId||''),'ROOM_ATTACHMENT_REFERENCE_INVALID');out.attachmentId=m.attachmentId;}
  return out;
}
function attachmentCopy(a,wire=false){
  need(object(a)&&UUID.test(a.id||'')&&str(a.name,256)&&/^image\/(?:png|jpeg|gif|webp)$/.test(a.type||'')&&integer(a.size,1,MAX_IMAGE),'ROOM_ATTACHMENT_INVALID');
  let bytes;
  if(wire){need(str(a.data,Math.ceil(MAX_IMAGE/3)*4)&&/^[A-Za-z0-9+/]+={0,2}$/.test(a.data),'ROOM_ATTACHMENT_ENCODING');bytes=Buffer.from(a.data,'base64');need(bytes.toString('base64')===a.data,'ROOM_ATTACHMENT_ENCODING');}
  else {need(Buffer.isBuffer(a.bytes),'ROOM_ATTACHMENT_BYTES');bytes=a.bytes;}
  need(bytes.length===a.size,'ROOM_ATTACHMENT_SIZE');
  return {id:a.id,name:a.name,type:a.type,size:a.size,data:bytes.toString('base64')};
}
function normalizeRoom(r,{wire=false,at,position}={}){
  need(object(r)&&ROOM.test(r.id||'')&&nullable(r.alias,ALIAS)&&nullable(r.hostId,UUID)&&nullable(r.ownerMemberId,UUID)&&nullable(r.ownerAccountId,ACCOUNT)&&bool(r.temporaryHost)&&integer(r.revision,0,Number.MAX_SAFE_INTEGER-2)&&integer(r.createdAt,0,at)&&integer(r.lastActivity,0,at),'ROOM_IDENTITY_INVALID');
  const members=wire?r.members:[...r.members.values()];
  need(Array.isArray(members)&&members.length<=MAX_MEMBERS,'ROOM_MEMBER_LIMIT');
  const ms=members.map(memberCopy);need(unique(ms,'id')&&unique(ms,'publicId')&&unique(ms,'accountId'),'ROOM_MEMBER_DUPLICATE');
  const host=ms.find(m=>m.id===r.hostId),owner=ms.find(m=>m.id===r.ownerMemberId);
  need(!r.hostId||host,'ROOM_HOST_MISSING');need(!owner||owner.accountId===r.ownerAccountId,'ROOM_OWNER_MISMATCH');
  // ownerMemberId can reference a departed owner in the live implementation.
  need(Array.isArray(r.messages)&&r.messages.length<=100,'ROOM_MESSAGE_LIMIT');
  const messages=r.messages.map(messageCopy);need(unique(messages,'id')&&messages.reduce((sum,m)=>sum+m.text.length,0)<=1024*1024,'ROOM_MESSAGE_LIMIT');
  const attachments=wire?r.attachments:[...r.attachments.values()];need(Array.isArray(attachments)&&attachments.length<=100,'ROOM_ATTACHMENT_LIMIT');
  const as=attachments.map(a=>attachmentCopy(a,wire));need(unique(as,'id')&&as.reduce((sum,a)=>sum+a.size,0)<=MAX_ROOM_IMAGES,'ROOM_ATTACHMENT_LIMIT');
  const ids=messages.filter(m=>m.attachmentId).map(m=>m.attachmentId);need(ids.length===as.length&&new Set(ids).size===ids.length&&as.every(a=>ids.includes(a.id)),'ROOM_ATTACHMENT_ORPHAN');
  const p=playbackCopy(r.playback);if(!wire){need(number(position,0,1e9),'ROOM_POSITION_INVALID');p.position=position;p.updatedAt=at;}
  const linkedId=wire?r.expectedLink:r.linkedSourceId??null;need(nullable(linkedId,UUID)&&(!linkedId||!!host),'ROOM_LINK_IDENTITY');
  // Never serialize source tokens, sockets, stale sensor reports or pending control operations.
  return {id:r.id,alias:r.alias,hostId:r.hostId,ownerAccountId:r.ownerAccountId,ownerMemberId:r.ownerMemberId,temporaryHost:r.temporaryHost,
    revision:r.revision,createdAt:r.createdAt,lastActivity:r.lastActivity,source:sourceCopy(r.source),playback:p,members:ms,messages,attachments:as,expectedLink:linkedId};
}
export function captureRoomState({rooms,pendingLeaves,positionAt,at=Date.now(),generation=crypto.randomUUID()}){
  need(rooms instanceof Map&&rooms.size<=MAX_ROOMS&&pendingLeaves instanceof Map&&pendingLeaves.size===0&&UUID.test(generation)&&integer(at,1,Number.MAX_SAFE_INTEGER),'ROOM_CAPTURE_NOT_QUIESCENT');
  // Bound aggregate private image and text allocation before base64 conversion.
  let budget=0;for(const r of rooms.values()){need(r.attachments instanceof Map&&Array.isArray(r.messages),'ROOM_CAPTURE_INVALID');for(const a of r.attachments.values()){need(integer(a.size,1,MAX_IMAGE),'ROOM_ATTACHMENT_SIZE');budget+=Math.ceil(a.size/3)*4;}for(const m of r.messages){need(str(m.text,256*1024),'ROOM_MESSAGE_INVALID');budget+=Buffer.byteLength(m.text);}}
  need(budget<=MAX_BYTES,'ROOM_CHECKPOINT_LIMIT');
  const records=[...rooms.values()].map(r=>normalizeRoom(r,{at,position:positionAt(r,at)}));
  const checkpoint={schema:1,generation,at,rooms:records};validateCheckpoint(checkpoint,at);return checkpoint;
}
export function validateCheckpoint(v,now=Date.now()){
  need(keys(v,['schema','generation','at','rooms'])&&v.schema===1&&UUID.test(v.generation||'')&&integer(v.at,1,now)&&now-v.at<=MAX_AGE&&Array.isArray(v.rooms)&&v.rooms.length<=MAX_ROOMS,'ROOM_CHECKPOINT_EXPIRED_OR_INVALID');
  let budget=0;for(const r of v.rooms){need(Array.isArray(r?.attachments)&&Array.isArray(r.messages),'ROOM_CHECKPOINT_INVALID');for(const a of r.attachments){need(str(a.data,Math.ceil(MAX_IMAGE/3)*4),'ROOM_ATTACHMENT_ENCODING');budget+=a.data.length;}for(const m of r.messages){need(str(m.text,256*1024),'ROOM_MESSAGE_INVALID');budget+=Buffer.byteLength(m.text);}}need(budget<=MAX_BYTES,'ROOM_CHECKPOINT_LIMIT');
  const rooms=v.rooms.map(r=>normalizeRoom(r,{wire:true,at:v.at}));
  need(unique(rooms,'id')&&new Set(rooms.filter(r=>r.alias).map(r=>r.alias)).size===rooms.filter(r=>r.alias).length,'ROOM_ALIAS_COLLISION');
  const ids=rooms.flatMap(r=>r.members.map(m=>m.id));need(new Set(ids).size===ids.length,'ROOM_SESSION_COLLISION');
  const links=rooms.filter(r=>r.expectedLink).map(r=>r.expectedLink);need(new Set(links).size===links.length,'ROOM_LINK_COLLISION');
  const value={schema:1,generation:v.generation,at:v.at,rooms};need(Buffer.byteLength(JSON.stringify(value))<=MAX_BYTES,'ROOM_CHECKPOINT_LIMIT');return value;
}
// Caller retains the 32-byte key privately. Authentication covers schema, timestamp and all room data.
// No credential or room contents are returned in an operation receipt.
export function sealRoomState(v,key,now=Date.now()){
  need(Buffer.isBuffer(key)&&key.length===32,'ROOM_CHECKPOINT_KEY');const data=Buffer.from(JSON.stringify(validateCheckpoint(v,now)));
  const iv=crypto.randomBytes(12),cipher=crypto.createCipheriv('aes-256-gcm',key,iv);cipher.setAAD(Buffer.from('WatchFusion-RoomContinuity-v1'));
  return Buffer.concat([Buffer.from('WFRC1'),iv,cipher.update(data),cipher.final(),cipher.getAuthTag()]);
}
export function openRoomState(bytes,key,now=Date.now()){
  need(Buffer.isBuffer(bytes)&&bytes.length>=33&&bytes.length<=MAX_BYTES+33&&bytes.subarray(0,5).toString()==='WFRC1'&&Buffer.isBuffer(key)&&key.length===32,'ROOM_CHECKPOINT_ENVELOPE');
  let value;try{const d=crypto.createDecipheriv('aes-256-gcm',key,bytes.subarray(5,17));d.setAAD(Buffer.from('WatchFusion-RoomContinuity-v1'));d.setAuthTag(bytes.subarray(-16));value=JSON.parse(Buffer.concat([d.update(bytes.subarray(17,-16)),d.final()]).toString('utf8'));}catch{throw Error('ROOM_CHECKPOINT_AUTHENTICATION');}
  return validateCheckpoint(value,now);
}
export function prepareRoomRestore(v,{now=Date.now(),build}={}){
  need(BUILD.test(build||''),'ROOM_UPDATE_BUILD_INVALID');const data=validateCheckpoint(v,now),rooms=new Map(),aliases=new Map(),sessions=new Map(),resume=[];
  for(const r of data.rooms){
    const members=new Map(r.members.map(m=>[m.id,{...m,lastSeen:now}]));
    const attachments=new Map(r.attachments.map(({data,...a})=>[a.id,{...a,bytes:Buffer.from(data,'base64')}]));
    const messages=r.messages.map(({attachmentId,...m})=>({...m,...(attachmentId?{attachment:attachments.get(attachmentId)}:{})}));
    // Pause at the captured position. A separate fresh-source/host readiness gate must resume it.
    const playback={...r.playback,paused:true,updatedAt:now};
    const room={id:r.id,alias:r.alias,createdAt:r.createdAt,lastActivity:now,hostId:r.hostId,ownerAccountId:r.ownerAccountId,ownerMemberId:r.ownerMemberId,
      temporaryHost:r.temporaryHost,revision:r.revision+1,source:{...r.source},playback,members,messages,attachments,streams:new Set()};
    rooms.set(r.id,room);if(r.alias)aliases.set(r.alias,r.id);
    for(const m of members.values())sessions.set(m.id,{memberId:m.id,publicId:m.publicId,roomId:r.id,roomCode:r.alias,joinCode:r.alias||r.id,name:m.name,accountId:m.accountId,isOwner:m.accountId===r.ownerAccountId});
    resume.push({roomId:r.id,expectedLink:r.expectedLink,playback:{...r.playback},generation:data.generation});
  }
  return {rooms,aliases,sessions,resume,generation:data.generation,build};
}
export function publishRoomUpdate(room,generation,build,at=Date.now()){
  need(UUID.test(generation||'')&&BUILD.test(build||'')&&integer(at,1,Number.MAX_SAFE_INTEGER-MAX_AGE),'ROOM_UPDATE_INVALID');
  // Internal-only. The maintenance coordinator must call this after the new service is ready.
  room.maintenanceUpdate={generation,build,expiresAt:at+MAX_AGE};
}
export function roomUpdateNotice(room,at=Date.now()){
  const m=room.maintenanceUpdate;
  return m&&m.expiresAt>at?{generation:m.generation,build:m.build,expiresAt:m.expiresAt}:null;
}
