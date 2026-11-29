/* Read-only display diagnostics. No new polling, playback commands or correction authority. */
(() => {
  const modes = new Set(['windowed','wf-viewport','wf-native','native-iframe','native-element','unknown']);
  const metric = (v,max) => typeof v==='number'&&Number.isFinite(v)&&v>=0&&v<=max?Math.round(v):null;
  const finite = v => typeof v==='number'&&Number.isFinite(v);
  function mode(doc,layout,media) {
    try {
      const element=doc.fullscreenElement||doc.webkitFullscreenElement;
      const lease=layout?.fullscreenActive?.()===true;
      if(element) return String(element.tagName).toUpperCase()==='IFRAME'?'native-iframe':lease?'wf-native':'native-element';
      if(media?.webkitDisplayingFullscreen===true) return 'native-element';
      if(lease) return 'wf-viewport';
      return ('fullscreenElement' in doc||'webkitFullscreenElement' in doc||typeof media?.webkitDisplayingFullscreen==='boolean')?'windowed':'unknown';
    } catch { return 'unknown'; }
  }
  function normalize(v) {
    if(!v||typeof v!=='object'||Array.isArray(v)||!modes.has(v.mode))return null;
    const total=metric(v.total,1e9), dropped=metric(v.dropped,1e9);
    return {mode:v.mode,ageMs:metric(v.ageMs,86400000),sequence:metric(v.sequence,1e6),hidden:typeof v.hidden==='boolean'?v.hidden:null,
      tickMs:metric(v.tickMs,600000),lifetimeMaxTickMs:metric(v.lifetimeMaxTickMs,600000),total,dropped:total!==null&&dropped!==null&&dropped<=total?dropped:null};
  }
  function createSampler(doc,layout,clock,diagnostics) {
    let previous=null,since=0,sequence=0,media=null;
    function inspect() {
      const current=mode(doc,layout(),media),now=clock();
      if(previous!==current){if(previous!==null)sequence=Math.min(1e6,sequence+1);previous=current;since=now;}
      return {mode:current,ageMs:Math.min(86400000,Math.max(0,now-since)),sequence};
    }
    // Native transitions may occur between existing reports. CSS lease changes are observed at the next report.
    doc.addEventListener?.('fullscreenchange',inspect);doc.addEventListener?.('webkitfullscreenchange',inspect);
    function sample(directVideo) {
      media=directVideo||null; const value=inspect(); let quality=null,z=null;
      try {quality=media?.getVideoPlaybackQuality?.();}catch{}
      try {z=diagnostics();}catch{}
      return normalize({...value,hidden:typeof doc.hidden==='boolean'?doc.hidden:null,tickMs:z?.tickGapMs,lifetimeMaxTickMs:z?.maxTickGapMs,total:quality?.totalVideoFrames,dropped:quality?.droppedVideoFrames});
    }
    return {sample};
  }
  function attach(payload,sampler,media) {
    if(!payload?.report)return false;
    // Never trim or displace an existing timing/recovery field to fit diagnostics.
    const observation=sampler.sample(media);
    if(!observation)return false;
    const candidate={...payload.report,fullscreen:observation};
    const proposed={...payload,report:candidate};
    if(JSON.stringify(proposed).replace(/[^\x00-\x7f]/g,'xxx').length>2560)return false;
    payload.report=candidate;return true;
  }
  function fresh(peer,now,segment) {
    if(!peer||peer.playoutSegment!==segment||!finite(now)||!finite(peer.sampledAt)||now<peer.sampledAt||now-peer.sampledAt>1500)return null;
    return normalize(peer.fullscreen);
  }
  function label(peer,now,segment) {
    const current=fresh(peer,now,segment);
    return ({windowed:'Windowed page','wf-viewport':'WatchFusion viewport fullscreen','wf-native':'WatchFusion native fullscreen','native-iframe':'Native iframe fullscreen','native-element':'Native element fullscreen',unknown:'Unknown'})[current?.mode]||'Unknown / stale';
  }
  function createArchive() {
    const members=new Map();let omitted=0;
    const max=(o,k,v)=>{if(finite(v)&&v>=0)o[k]=Math.max(o[k]??0,v);};
    function observe(peers,rows,now,segment,at,spread,readUncertainty) {
      for(const peer of peers) {
        const row=rows.get(peer.member),v=fresh(peer,now,segment);
        if(!row||!finite(peer.sampledAt)||peer.playoutSegment!==segment||now<peer.sampledAt||now-peer.sampledAt>1500)continue;
        let m=members.get(peer.member);
        if(!m){if(members.size>=16){omitted=Math.min(1e9,omitted+1);continue;}
          m={slot:members.size+1,device:typeof row.device==='string'?row.device.replace(/(?:https?:\/\/|www\.)\S+/gi,'[link]').replace(/[\u0000-\u001f\u007f]/g,' ').slice(0,80):'Viewer',role:row.role==='host'?'host':'viewer',previous:null,transitions:0,firstTransition:null,lastTransition:null,buckets:{}};members.set(peer.member,m);}
        const old=m.previous;if(old&&old.session===peer.outputSession&&peer.sampledAt<=old.at)continue;
        const modeName=v?.mode||'unknown',phase=v?.ageMs!=null&&v.ageMs>=3000?'steady':'transition-or-unknown';
        const sameSession=old&&old.session===peer.outputSession;
        if(sameSession&&old.v&&v&&(old.v.mode!==v.mode||old.v.sequence!==v.sequence)){
          const transition={at,segment,from:old.v.mode,to:v.mode,observedChanges:v.sequence!==null&&old.v.sequence!==null?Math.max(0,v.sequence-old.v.sequence):null};
          m.transitions++;m.firstTransition??=transition;m.lastTransition=transition;
        }
        const key=modeName+':'+phase,b=m.buckets[key]??={samples:0,playing:0,hidden:0,buffering:0,sourceMeasured:0,sourceWithin50:0,sourceAbove100:0,sourceAbsSumMs:0,roomMeasured:0,roomWithin50:0,roomAbove100:0,tickSamples:0,tickSumMs:0,frameIntervals:0,frames:0,droppedFrames:0};
        b.firstAt??=at;b.lastAt=at;b.samples++;b.playing+=Number(row.playing===true);b.hidden+=Number(v?.hidden===true);b.buffering+=Number(row.buffering===true);
        if(v?.tickMs!=null){b.tickSamples++;b.tickSumMs+=v.tickMs;max(b,'maxTickMs',v.tickMs);}
        max(b,'maxRttMs',row.rttMs);max(b,'maxClockBoundMs',readUncertainty?.(row));max(b,'maxStallMs',row.decoderRecovery?.stallMs);
        if(row.playing&&!row.buffering&&finite(row.sourceErrorMs)){const e=Math.abs(row.sourceErrorMs);b.sourceMeasured++;b.sourceWithin50+=Number(e<=50);b.sourceAbove100+=Number(e>100);b.sourceAbsSumMs+=e;max(b,'maxSourceAbsMs',e);}
        if(row.playing&&!row.buffering&&finite(row.comparisonOffsetMs)&&finite(spread)){b.roomMeasured++;b.roomWithin50+=Number(spread<=50);b.roomAbove100+=Number(spread>100);max(b,'maxRoomSpreadMs',spread);}
        if(sameSession&&old.segment===segment&&old.v&&v&&old.v.mode===v.mode&&old.v.sequence===v.sequence&&phase==='steady'&&old.v.ageMs>=3000&&old.playing&&row.playing&&!row.buffering&&v.hidden===false&&old.v.hidden===false&&v.total!==null&&old.v.total!==null&&v.dropped!==null&&old.v.dropped!==null){
          const frames=v.total-old.v.total,dropped=v.dropped-old.v.dropped;
          if(frames>0&&dropped>=0&&dropped<=frames){b.frameIntervals++;b.frames+=frames;b.droppedFrames+=dropped;}
        }
        m.previous={session:peer.outputSession,at:peer.sampledAt,segment,v,playing:row.playing&&!row.buffering};
      }
    }
    function snapshot(){return {omittedMemberSamples:omitted,members:[...members.values()].map(({previous,...m})=>({...m,buckets:Object.fromEntries(Object.entries(m.buckets).map(([k,b])=>[k,{...b}]))}))};}
    return {observe,snapshot,clear:()=>{members.clear();omitted=0;}};
  }
  const sampler=createSampler(document,()=>window.watchFusionYoutubeLayout,()=>performance.now(),()=>window.WatchFusionZeroConverge?.diagnostics?.());
  window.WatchFusionFullscreenObservation={mode,normalize,createSampler,createArchive,fresh,label,attach:(payload,media)=>attach(payload,sampler,media)};
})();
