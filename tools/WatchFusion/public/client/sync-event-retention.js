/* Redacted repeated observation retention. Never coalesce controls or outcomes. */
(() => {
  'use strict';
  const MAX_GAP_MS=20000, MAX_SPAN_MS=60000, MAX_KEYS=16;
  function create() {
    const recent=new Map(), outcomes=new Map(); let hostKey=null;
    const evidenceKinds=new Set(['rejoin-landing','zero-actuator-verified','zero-actuator-verification-lost','zero-actuator-measurement-rearmed','host-rejoin-settled','host-rejoin-rejected','host-source-settled','host-source-landing-incomplete','tv-decoder-recovered','tv-decoder-budget-spent','correction-deadline-missed']);
    function archive(row){
      const song=row.song?.observedSong;if(!Number.isSafeInteger(song)||song<1||!evidenceKinds.has(row.kind))return;
      let track=outcomes.get(song);if(!track){track=new Map();outcomes.set(song,track);if(outcomes.size>32)outcomes.delete(outcomes.keys().next().value);}
      const point={at:row.at,segment:row.segmentSequence,reason:typeof row.reason==='string'&&/^[a-z-]{1,48}$/.test(row.reason)?row.reason:null};
      for(const k of ['errorMs','beforeMs','residualMs','progressMs','leadMs','landedShortMs','releaseLeadMs','releaseErrMs','holdMs','durationMs','attempts','step'])if(Number.isFinite(row[k]))point[k]=row[k];
      const prior=track.get(row.kind);track.set(row.kind,{kind:row.kind,count:(prior?.count||0)+1,first:prior?.first||point,last:point});
    }
    function snapshot(){return [...outcomes].map(([observedSong,kinds])=>({observedSong,outcomes:[...kinds.values()]}));}
    function reset(){recent.clear();hostKey=null;}
    function append(events,row,fields){
      archive(row);
      const repeatable=row.kind==='host-rejoin-gated'||(row.kind==='linked-acquisition'&&/^source-(?:relay-lag|send-skipped|server-loop-delay|relay-rejected)$/.test(fields.reason||''));
      if(!repeatable){reset();events.push(row);return false;}
      const key=JSON.stringify([row.kind,row.segmentSequence,row.song?.observedSong,fields.peerCount,fields.observedPeerCount,fields.attempts,
        Object.entries(fields).map(([k,v])=>[k,typeof v==='number'?'number':v])]);
      if(row.kind==='host-rejoin-gated'&&hostKey!==key){
        if(hostKey!==null)recent.delete(hostKey);hostKey=key;
      }
      const prior=recent.get(key), at=Date.parse(row.at), idx=prior?events.indexOf(prior):-1;
      let merged=false;
      if(idx>=0 && at>=Date.parse(prior.at) && at-Date.parse(prior.at)<=MAX_GAP_MS && at-Date.parse(prior.firstAt||prior.at)<=MAX_SPAN_MS){
        const ranges={};
        for(const [k,v] of Object.entries(fields)){
          if(typeof v!=='number'||typeof prior[k]!=='number')continue;
          const previous=prior.repeatRanges?.[k]||[prior[k],prior[k]];
          ranges[k]=[Math.min(previous[0],v),Math.max(previous[1],v)];
        }
        // Replace rather than mutate: an in-flight cooperative export may hold the old row.
        row={...row,firstAt:prior.firstAt||prior.at,repeatCount:(prior.repeatCount||1)+1,repeatRanges:ranges};
        if(Number.isFinite(fields.sequence))row.sequenceTotal=(prior.sequenceTotal??prior.sequence)+fields.sequence;
        events.splice(idx,1);merged=true;
      }
      recent.set(key,row);
      if(recent.size>MAX_KEYS)recent.delete(recent.keys().next().value);
      events.push(row);return merged;
    }
    return {append,reset,snapshot,clearArchive:()=>outcomes.clear()};
  }
  // Retain compact independent failure evidence after the rolling detail window expires.
  // Never bridge a missing interval or imply that an unmeasured player was in sync.
  function summarizeFailure(track,row){
    const spread=row.timelineSpreadMs, comparable=row.expectedMemberCount>=2&&row.timelinePlayerCount===row.expectedMemberCount&&Number.isFinite(spread);
    const viewer=row.activity?.maxViewerSourceErrorMs, at=Date.parse(row.at), history=track.failureEvidence||{};
    const badRoom=comparable&&spread>100, badSource=Number.isFinite(viewer)&&viewer>100;
    if(!badRoom&&!badSource){if(history.active)track.failureEvidence={...history,active:false};return;}
    if(!Number.isFinite(at))return;
    const word=v=>typeof v==='string'&&/^[a-z0-9-]{1,48}$/.test(v)?v:null;
    const evidence={at:row.at,segment:row.segmentSequence,roomSpreadMs:badRoom?spread:null,viewerSourceErrorMs:badSource?viewer:null,
      visibility:word(row.activity?.visibility),source:word(row.source),members:(row.peers||[]).slice(0,8).map(p=>({role:word(p.role),action:word(p.action),trial:word(p.memberPrecision?.rateTrial),recovery:word(p.decoderRecovery?.outcome),sourceErrorMs:Number.isFinite(p.sourceErrorMs)?p.sourceErrorMs:null}))};
    const old=history.latest, gap=at-Date.parse(old?.last?.at), contiguous=history.active&&old&&gap>0&&gap<=10000&&old.last.segment===row.segmentSequence&&old.badRoom===badRoom&&old.badSource===badSource;
    const peak=e=>Math.max(e.roomSpreadMs||0,e.viewerSourceErrorMs||0);
    const latest=contiguous?{...old,last:evidence,samples:old.samples+1,durationMs:at-Date.parse(old.first.at),worst:peak(evidence)>peak(old.worst)?evidence:old.worst}:
      {first:evidence,last:evidence,worst:evidence,samples:1,durationMs:0,badRoom,badSource};
    const longest=!history.longest||latest.durationMs>=history.longest.durationMs?latest:history.longest;
    track.failureEvidence={active:true,episodes:(history.episodes||0)+Number(!contiguous),latest,longest};
  }
  // Role-level sampled evidence, not a device identity or an acoustic measurement.
  function summarizePrecision(track,row){
    if(row.source!=='live'||row.activity?.localParticipation==='room-paused')return;
    const old=track.precisionEvidence||{}, roles={...old}, word=v=>typeof v==='string'&&/^[a-z0-9-]{1,48}$/.test(v)?v:null;
    for(const p of row.peers||[]){if(!['host','viewer'].includes(p.role)||!p.playing||p.buffering||!Number.isFinite(p.reportAgeMs)||p.reportAgeMs<0||p.reportAgeMs>1500||!Number.isFinite(p.sourceErrorMs))continue;
      const before=roles[p.role], point={at:row.at,segment:row.segmentSequence,sourceErrorMs:p.sourceErrorMs,action:word(p.action),reason:word(p.memberPrecision?.reason),trial:word(p.memberPrecision?.rateTrial)};
      const reasons={...before?.reasons}, k=point.reason||'unknown', key=Object.hasOwn(reasons,k)||Object.keys(reasons).length<15?k:'other';reasons[key]=(reasons[key]||0)+1;
      roles[p.role]={samples:(before?.samples||0)+1,first:before?.first||point,last:point,worst:!before||Math.abs(point.sourceErrorMs)>Math.abs(before.worst.sourceErrorMs)?point:before.worst,reasons};
    }
    if(roles.host||roles.viewer)track.precisionEvidence=roles;
  }
  // Long idle periods need a heartbeat, not active-playback diagnostic cadence.
  function sampleInterval(row,paused,burst,critical){return burst?500:critical?1100:paused&&row.activity?.localParticipation==='room-paused'&&row.peers.length>0&&row.peers.every(p=>!p.playing&&!p.buffering)?30000:4500;}
  globalThis.WatchFusionSyncEventRetention={create,summarizeFailure,summarizePrecision,sampleInterval};
})();
