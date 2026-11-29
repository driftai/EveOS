// Maintenance-only transport proof. No seek, rate change, retry or ordinary sync authority.
const requireState=(v,code)=>{if(!v)throw Error(code);};
const goodNumber=v=>typeof v==='number'&&Number.isFinite(v);
const close=(a,b,t)=>goodNumber(a)&&goodNumber(b)&&Math.abs(a-b)<=t;
const mediaKey=room=>JSON.stringify(room.source||null);
const ids=room=>[...room.members.keys()].sort().join('|');
function witness(entry,at,after=null){
  const {room,stream,link}=entry,m=stream?.metadata,w=stream?.maintenanceTransportWitness;
  if(!room||!stream||room.linkedSourceId!==link||stream.id!==link||stream.roomId!==room.id||stream.linkedMemberId!==room.hostId||!room.members.has(room.hostId)||!entry.mediaMatches()||stream.publisher?.readyState!==1||w?.socket!==stream.publisher||w.seq!==m?.deliverySeq||!Number.isSafeInteger(w.seq)||w.seq<=0||w.explicit!==true||!goodNumber(m.relayReceivedAt)||at-m.relayReceivedAt<0||at-m.relayReceivedAt>1500||m.tabMuted!==true||m.buffering!==false||m.status||!goodNumber(m.currentTime)||m.currentTime<0||m.currentTime>1e9||typeof m.paused!=='boolean'||typeof m.ended!=='boolean'||!close(m.rate,entry.intent.rate,.01))return null;
  // Require a current clock-qualified sample after the actual control dispatch.
  if(!goodNumber(m.serverSampledAt)||!goodNumber(m.uncertaintyMs)||m.uncertaintyMs<0||m.uncertaintyMs>75||m.serverSampledAt>at+50||at-m.serverSampledAt>1500)return null;
  if(after&&(w.socket!==after.socket||w.seq<=after.seq||m.serverSampledAt-m.uncertaintyMs<after.at))return null;
  return {socket:w.socket,seq:w.seq,at,sampled:m.serverSampledAt,position:m.currentTime,paused:m.paused,ended:m.ended};
}
function scope(entry){return entry.lookup()===entry.room&&entry.room.hostId===entry.host&&ids(entry.room)===entry.members&&(entry.room.linkedSourceId||null)===entry.link&&mediaKey(entry.room)===entry.media&&entry.room.playback?.rate===entry.intent.rate&&entry.room.playback?.volume===entry.intent.volume&&entry.room.playback?.muted===entry.intent.muted;}
function setup(records,at,kind){
  requireState(Array.isArray(records)&&records.length<=16&&new Set(records.map(e=>e.room?.id)).size===records.length,'ROOM_PLAYBACK_SCOPE');
  return records.map(r=>{
    const e={...r,host:r.room.hostId,members:ids(r.room),media:mediaKey(r.room),before:null,after:null,observed:null};
    requireState(scope(e)&&typeof e.intent.paused==='boolean'&&typeof e.intent.ended==='boolean'&&goodNumber(e.intent.position),'ROOM_PLAYBACK_SCOPE');
    const expectedPaused=kind==='resume'?true:e.intent.paused;
    requireState(e.room.playback.paused===expectedPaused&&e.room.playback.ended===e.intent.ended,'ROOM_PLAYBACK_INTENT_CHANGED');
    if(e.link){const s=witness(e,at);requireState(s&&s.paused===expectedPaused&&s.ended===e.intent.ended&&close(s.position,e.intent.position,kind==='pause'?2:.35),'ROOM_PLAYBACK_SOURCE_UNVERIFIED');e.before=s;}
    return e;
  });
}
export function createMaintenancePlayback({clock=Date.now,timeoutMs=30000}={}){
  let pause=null,resume=null,commitAttempted=false,committed=false;
  const deny=code=>({ok:false,code});
  function inspect(job,at=clock()){
    if(!job)return {state:'idle',ready:false,links:0,confirmed:0};
    const links=job.entries.filter(e=>e.link);let confirmed=0,invalid=job.failed||at<job.at||at-job.at>=timeoutMs;
    for(const e of job.entries){
      if(!scope(e)||e.room.playback.paused!==(job.kind==='resume'?true:e.intent.paused)||e.room.playback.ended!==e.intent.ended){invalid=true;continue;}
      if(!e.link)continue;
      const s=witness(e,at,e.after);
      const wantedPaused=job.kind==='pause'||e.intent.paused||e.intent.ended;
      if(!s||s.socket!==e.before.socket||s.paused!==wantedPaused||s.ended!==e.intent.ended)continue;
      const delta=s.position-e.before.position,elapsed=Math.max(0,at-job.at)/1000;
      if(delta<-.25||delta>Math.max(.35,elapsed*e.intent.rate+1))continue;
      if(wantedPaused){if(!e.after&&!close(s.position,e.before.position,.15)){invalid=true;continue;}if(!e.observed)e.observed=s;else if(s.seq>e.observed.seq&&!close(s.position,e.observed.position,.15)){invalid=true;continue;}if(s.seq<=e.observed.seq||s.sampled-e.observed.sampled<100)continue;}
      else {if(!e.observed)e.observed=s;if(s.seq<=e.observed.seq||s.sampled-e.observed.sampled<100||s.position-e.observed.position<.04)continue;}
      confirmed++;
    }
    if(invalid)job.failed=true;
    return {state:invalid?'blocked':confirmed===links.length?'verified':'awaiting-source',ready:!invalid&&confirmed===links.length,links:links.length,confirmed};
  }
  function begin(kind,records,dispatch,at){
    const entries=setup(records,at,kind),job={kind,entries,at,failed:false};
    // Latch before dispatch; an exception or lost reply must never retry.
    if(kind==='pause')pause=job;else resume=job;
    try{for(const e of entries){if(!e.link||e.intent.paused||e.intent.ended)continue;const s=e.before;e.after={socket:s.socket,seq:s.seq,at};dispatch(e,kind==='pause'?'pause':'play');}}catch{job.failed=true;return deny('ROOM_PLAYBACK_DISPATCH_UNVERIFIED');}
    return {ok:true,...inspect(job,at)};
  }
  function beginPause(records,dispatch,at=clock()){
    if(pause)return deny('ROOM_PLAYBACK_PAUSE_ALREADY_DISPATCHED');
    try{return begin('pause',records,dispatch,at);}catch{return deny('ROOM_PLAYBACK_PAUSE_BLOCKED');}
  }
  function pausePositions(records,at=clock()){
    requireState(inspect(pause,at).ready,'ROOM_PLAYBACK_PAUSE_UNVERIFIED');
    requireState(records.length===pause.entries.length,'ROOM_PLAYBACK_SCOPE');
    const positions=new Map();for(const e of pause.entries){const r=records.find(r=>r.room===e.room);requireState(r&&r.link===e.link&&r.intent.paused===e.intent.paused&&r.intent.ended===e.intent.ended,'ROOM_PLAYBACK_SCOPE');if(e.link)positions.set(e.room.id,witness(e,at,e.after).position);}
    return positions;
  }
  function beginResume(records,ready,dispatch,at=clock()){
    if(resume||commitAttempted||pause)return deny('ROOM_PLAYBACK_RESUME_ALREADY_DISPATCHED');
    if(ready!==true)return deny('ROOM_PLAYBACK_MEMBERS_NOT_READY');
    try{return begin('resume',records,dispatch,at);}catch{return deny('ROOM_PLAYBACK_RESUME_BLOCKED');}
  }
  function finishResume(ready,apply,at=clock()){
    if(commitAttempted)return deny('ROOM_PLAYBACK_COMMIT_ALREADY_ATTEMPTED');
    if(ready!==true||!inspect(resume,at).ready)return deny('ROOM_PLAYBACK_RESUME_UNVERIFIED');
    const entries=resume.entries.map(e=>({room:e.room,intent:e.intent,position:e.link?witness(e,at,e.after).position:e.intent.position}));
    // No second apply, even if the commit response is lost.
    commitAttempted=true;try{apply(entries,at);committed=true;}catch{return deny('ROOM_PLAYBACK_COMMIT_UNVERIFIED');}return {ok:true,committed:true,rooms:entries.length};
  }
  return Object.freeze({beginPause,pausePositions,beginResume,finishResume,preparing:()=>!!pause,cancelPause:()=>{pause=null;return {ok:true};},status:()=>({pause:inspect(pause),resume:committed?{state:'committed',ready:true}:commitAttempted?{state:'commit-unverified',ready:false}:inspect(resume)})});
}
