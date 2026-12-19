let ytPlayer = null;
let ytReady = false;
let ytPlayerReady = false;
let pendingVideoId = null;
let roomId = null;
let roomCode = null;
let joinCode = null;
let session = null;
function makeClientId() {
  try {
    if (globalThis.isSecureContext && globalThis.crypto?.randomUUID) {
      return globalThis.crypto.randomUUID().replaceAll('-', '');
    }
  } catch {}
  try {
    if (globalThis.crypto?.getRandomValues) {
      const bytes = new Uint8Array(16);
      globalThis.crypto.getRandomValues(bytes);
      return Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
    }
  } catch {}
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;
}
const storage = {
  get(key, fallback = null) { try { return globalThis.localStorage?.getItem(key) ?? fallback; } catch { return fallback; } },
  set(key, value) { try { globalThis.localStorage?.setItem(key, value); } catch {} },
  remove(key) { try { globalThis.localStorage?.removeItem(key); } catch {} }
};
let accountId = storage.get('wp-account-id');
if (!accountId) { accountId = makeClientId(); storage.set('wp-account-id', accountId); }
let eventSource = null;
let state = null;
let applyingRemote = false;
let playerPrimed = false;
let primingPlayer = false;
let sourceInputDirty = false;
let userGesturePrimeInstalled = false;
let autoplayWasBlocked = false;
let playerInitializing = false;
let userGesturePrimeUsed = false;
let remotePollTimer = null;
let remotePollBusy = false;
let serverClockOffsetMs = 0;
let serverClockRttMs = Infinity;
let serverClockSamples = [], serverClockReference = null;
const isTryCloudflare = /(^|\.)trycloudflare\.com$/i.test(location.hostname);
const eveosShareParams = new URLSearchParams(location.search);
const eveosShareMode = ['lan', 'cloudflare'].includes(eveosShareParams.get('eveosShareMode')) ? eveosShareParams.get('eveosShareMode') : 'local';
let eveosShareBaseUrl = null;
try {
  const candidate = new URL(eveosShareParams.get('eveosShareUrl') || '');
  if (/^https?:$/.test(candidate.protocol)) eveosShareBaseUrl = candidate.origin;
} catch {}
const PLAYER_AUDIO_PREFS_KEY = 'wp-youtube-audio-prefs-v1';
let playerAudioPrefs = loadPlayerAudioPrefs();
let suppressAudioPersistence = false;
let roomAudioGuardUntil = 0;
let roomAudioCommandTimer = null;
let roomAudioCandidateKey = '';
let linkedAudioPlayer = null, linkedAudioKey = '', linkedAudioAttempts = 0;
const $ = (id) => document.getElementById(id);
function loadPlayerAudioPrefs() {
  try {
    const raw = storage.get(PLAYER_AUDIO_PREFS_KEY);
    if (!raw) return { volume: 100, muted: false };
    const parsed = JSON.parse(raw);
    const volume = typeof parsed?.volume === 'number' && Number.isFinite(parsed.volume) ? Math.max(0, Math.min(100, parsed.volume)) : 100;
    return { volume, muted: !!parsed?.muted };
  } catch { return { volume: 100, muted: false }; }
}
function savePlayerAudioPrefs(player = ytPlayer) {
  if (!player || suppressAudioPersistence) return;
  try {
    const observed = player.getVolume?.(), muted = player.isMuted?.() ?? playerAudioPrefs.muted;
    const volume = Number.isFinite(observed) ? Math.max(0, Math.min(100, observed)) : (playerAudioPrefs.volume ?? 100);
    playerAudioPrefs = { volume, muted };
    storage.set(PLAYER_AUDIO_PREFS_KEY, JSON.stringify(playerAudioPrefs));
  } catch {}
}
function restorePlayerAudioPrefs(player = ytPlayer) {
  if (!player) return;
  const storedVolume = Number(playerAudioPrefs?.volume);
  const volume = Number.isFinite(storedVolume) ? Math.max(0, Math.min(100, storedVolume)) : 100;
  const muted = !!playerAudioPrefs?.muted;
  suppressAudioPersistence = true;
  try { player.setVolume?.(volume); muted ? player.mute?.() : player.unMute?.(); } catch {}
  setTimeout(() => { suppressAudioPersistence = false; }, 0);
}
function authoritativeRoomAudio() {
  if (!roomId || !state?.playback) return null;
  const rawVolume = state.playback.volume; return { volume: Number.isFinite(rawVolume) ? Math.min(100, Math.max(0, rawVolume)) : playerAudioPrefs.volume, muted: !!state.playback.muted };
}
function clearRoomAudioCandidate() {
  if (roomAudioCommandTimer) clearTimeout(roomAudioCommandTimer);
  roomAudioCommandTimer = null;
  roomAudioCandidateKey = '';
}
function applyRoomAudioState(player = ytPlayer, forceUnmute = false) {
  const audio = authoritativeRoomAudio();
  if (!player || !audio) return false;
  const autoplayGuard = !forceUnmute && !isHost() && autoplayWasBlocked && !userGesturePrimeUsed;
  const targetMuted = audio.muted || autoplayGuard;
  if (state?.linkedSourceActive && isHost() && window.watchFusionLinkedTab?.active?.()) {
    if (!state.roomAudioPinned && window.watchFusionLinkedTab.pendingControl?.('volume')) return true;
    const key = `${roomId}:${state.presentationEpoch}:${state.source?.videoId || state.source?.url}:${audio.volume}:${targetMuted}`;
    if (linkedAudioPlayer === player && linkedAudioKey === key) {const matches=Math.abs(Number(player.getVolume?.())-audio.volume)<=.5 && !!player.isMuted?.()===targetMuted;if(state.roomAudioPinned){if(matches){linkedAudioAttempts=0;return true;}if(linkedAudioAttempts>=2||performance.now()<roomAudioGuardUntil)return true;}else if(Number(player.getVolume?.())>0 && player.isMuted?.()===false)return true;}else linkedAudioAttempts=0;
    linkedAudioPlayer = player; linkedAudioKey = key; linkedAudioAttempts++;
  } else { linkedAudioPlayer = null; linkedAudioKey = ''; }
  clearRoomAudioCandidate();
  suppressAudioPersistence = true;
  try {
    const currentVolume = Number(player.getVolume?.());
    const volumeChanged = !Number.isFinite(currentVolume) || Math.abs(currentVolume - audio.volume) > 0.5;
    const muteChanged = !!player.isMuted?.() !== targetMuted;
    if (volumeChanged || muteChanged) roomAudioGuardUntil = performance.now() + 650;
    if (volumeChanged) player.setVolume?.(audio.volume);
    if (muteChanged) targetMuted ? player.mute?.() : player.unMute?.();
  } catch {}
  setTimeout(() => { suppressAudioPersistence = false; }, 0);
  return true;
}
function publishRoomAudioState(volume, muted) {
  if (!roomId || !session || followsRoomPlayback() || performance.now() < roomAudioGuardUntil) return;
  const nextVolume = Math.min(100, Math.max(0, Number(volume) || 0));
  const nextMuted = !!muted;
  const current = authoritativeRoomAudio();
  if (current && Math.abs(current.volume - nextVolume) <= 0.5 && current.muted === nextMuted) {
    clearRoomAudioCandidate();
    return;
  }
  const candidateKey = `${Math.round(nextVolume * 2) / 2}:${nextMuted ? 1 : 0}`;
  if (roomAudioCandidateKey === candidateKey && roomAudioCommandTimer) return;
  if (roomAudioCommandTimer) clearTimeout(roomAudioCommandTimer);
  roomAudioCandidateKey = candidateKey;
  roomAudioCommandTimer = setTimeout(() => {
    roomAudioCommandTimer = null;
    if (!roomId || !session || followsRoomPlayback() || !ytPlayer || !ytPlayerReady || performance.now() < roomAudioGuardUntil) {
      roomAudioCandidateKey = '';
      return;
    }
    let actualVolume = nextVolume;
    let actualMuted = nextMuted;
    try {
      const sampledVolume = Number(ytPlayer.getVolume?.());
      if (Number.isFinite(sampledVolume)) actualVolume = Math.min(100, Math.max(0, sampledVolume));
      actualMuted = !!ytPlayer.isMuted?.();
    } catch {}
    const actualKey = `${Math.round(actualVolume * 2) / 2}:${actualMuted ? 1 : 0}`;
    if (actualKey !== roomAudioCandidateKey) {
      roomAudioCandidateKey = '';
      publishRoomAudioState(actualVolume, actualMuted);
      return;
    }
    roomAudioCandidateKey = '';
    const latest = authoritativeRoomAudio();
    if (latest && Math.abs(latest.volume - actualVolume) <= 0.5 && latest.muted === actualMuted) return;
    command('volume', { volume: actualVolume, muted: actualMuted }).catch(() => setStatus('Room audio sync is reconnecting…'));
  }, 350);
}
function observeYouTubeAudio() {
  if (!ytPlayer || !ytPlayerReady || primingPlayer || playerInitializing) return;
  try {
    const sampledVolume = ytPlayer.getVolume?.();
    if (!Number.isFinite(sampledVolume)) return;
    const volume = Math.min(100, Math.max(0, sampledVolume));
    const muted = !!ytPlayer.isMuted?.();
    const changed = Math.abs((Number(playerAudioPrefs?.volume) || 0) - volume) > 0.5 || !!playerAudioPrefs?.muted !== muted;
    if (roomId) {
      if (isHost()) {
        if (changed && !state?.roomAudioPinned && (!state?.linkedSourceActive || (volume > 0 && !muted))) savePlayerAudioPrefs();
        const linked = state?.linkedSourceActive && window.watchFusionLinkedTab?.active?.() ? window.watchFusionLinkedTab : null;
        const expected = authoritativeRoomAudio();
        if (linked && state.roomAudioPinned && expected) {if(!applyingRemote && (Math.abs(expected.volume-volume)>.5 || expected.muted!==muted))applyRoomAudioState();}
        else if (linked && expected && !applyingRemote && !linked.applying?.() && !linked.pendingControl?.('volume') &&
            performance.now() >= roomAudioGuardUntil && !expected.muted && !muted && volume > 0 && Math.abs(expected.volume - volume) > 1) linked.control('volume', volume / 100);
        else if (!linked) publishRoomAudioState(volume, muted);
      }
    } else if (changed) savePlayerAudioPrefs();
  } catch {}
}
function medianNumber(values) {
  if (!values.length) return 0;
  const sorted = values.slice().sort((a, b) => a - b), mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}
function clockScope() { return [typeof roomId==='undefined'?'':roomId,typeof session==='undefined'?'':session?.memberId,typeof transportBaseUrl==='undefined'?'':transportBaseUrl].join('|'); }
function clockCurrent(r) { return !!r && !r.invalid && r.scope===clockScope() && Math.abs(Date.now()-r.local-(performance.now()-r.mono))<=2+Math.max(0,performance.now()-r.mono)*5e-4; }
function updateServerClock(serverTime, sentAt, receivedAt, receivedByServer) {
  const precise = receivedByServer != null;
  const t0 = Number(sentAt), t1 = Number(receivedByServer ?? serverTime), t2 = Number(serverTime), t3 = Number(receivedAt);
  if (![t0,t1,t2,t3].every(Number.isFinite) || t1<=0 || t2<t1 || t3<t0) return;
  const rtt=(t3-t0)-(t2-t1), localNow=Date.now(), monoNow=performance.now(), scope=clockScope();
  if (rtt<0 || t3-t0>5000 || t3>localNow || localNow-t3>5000) return;
  if (serverClockReference && !serverClockReference.invalid && !clockCurrent(serverClockReference)) {
    const stepped=serverClockReference.scope===scope; serverClockSamples=[];serverClockReference.invalid=true;serverClockRttMs=Infinity;
    if(stepped)return; // the exchange may straddle a wall-clock step
  }
  if (serverClockSamples.some(s=>s.at>t3 || (s.at===t3 && s.sent===t0))) return;
  if (!precise && serverClockSamples.some(s=>s.precise && t3-s.at<30000)) return;
  if (precise && !serverClockSamples.some(s=>s.precise)) serverClockSamples=[];
  const offset=((t1-t0)+(t2-t3))/2;
  serverClockSamples=[...serverClockSamples.filter(s=>t3-s.at<45000 && t3>=s.at),
    {rtt,offset,at:t3,precise,sent:t0,lo:t2-t3,hi:t1-t0}].slice(-12);
  const fresh=serverClockSamples.filter(s=>s.precise && localNow-s.at<=15000);
  const sorted=[...(fresh.length?fresh:serverClockSamples)].sort((a,b)=>a.rtt-b.rtt);serverClockRttMs=sorted[0].rtt;
  const low=sorted.filter(s=>s.rtt<=serverClockRttMs+Math.max(8,serverClockRttMs/4)).slice(0,5);
  let used=low, boundMs=Math.max(...low.map(s=>s.rtt/2+2+(localNow-s.at)*5e-4)), intervalCoherent=null;
  serverClockOffsetMs=medianNumber(low.map(s=>s.offset));
  // Each four-timestamp exchange brackets offset despite asymmetric delay. Expand for timestamp granularity and 500ppm drift.
  if(fresh.length>=3){
    const intervals=fresh.map(s=>{const pad=2+(localNow-s.at)*5e-4;return [s.lo-pad,s.hi+pad];});
    const lo=Math.max(...intervals.map(v=>v[0])),hi=Math.min(...intervals.map(v=>v[1]));
    used=fresh;intervalCoherent=lo<=hi;
    if(intervalCoherent){serverClockOffsetMs=(lo+hi)/2;boundMs=(hi-lo)/2;}
    else {boundMs=Math.max(...intervals.flat().map(v=>Math.abs(v-serverClockOffsetMs)));} // never certify a contradictory fit
  }
  serverClockReference={local:localNow,mono:monoNow,scope,boundMs,spreadMs:Math.max(...used.map(s=>s.offset))-Math.min(...used.map(s=>s.offset)),newestAt:Math.max(...used.map(s=>s.at)),samples:used.length,precise:used.every(s=>s.precise),intervalCoherent};
}
function estimatedServerNow() { const r=serverClockReference; return r?r.local+(performance.now()-r.mono)+serverClockOffsetMs:Date.now(); }
window.watchPartyClock = {
  offsetMs:()=>serverClockOffsetMs,
  rttMs:()=>Number.isFinite(serverClockRttMs)?serverClockRttMs:null,
  precise:()=>clockCurrent(serverClockReference)&&serverClockReference.intervalCoherent!==false&&serverClockSamples.some(s=>s.precise&&Date.now()-s.at<15000),
  witnessReady(){const r=serverClockReference,now=Date.now();return clockCurrent(r)&&r.precise&&r.samples>=3&&r.boundMs<=45&&r.intervalCoherent!==false&&(r.intervalCoherent===true||r.spreadMs<=2*r.boundMs+2)&&now>=r.newestAt&&now-r.newestAt<=15000;},
  fineAllowanceMs(){const r=serverClockReference,at=Date.now();
    return this.witnessReady()&&r.intervalCoherent===true&&serverClockSamples.filter(s=>s.precise&&at>=s.at&&at-s.at<=15000).length>=3?Math.ceil(r.boundMs+(at-r.newestAt)*5e-4+1):null;},
  sampleCount:()=>serverClockSamples.length, offsetBound:()=>{const r=serverClockReference;return clockCurrent(r)&&Number.isFinite(r.boundMs)?{boundMs:r.boundMs,spreadMs:r.spreadMs,ageMs:Date.now()-r.newestAt,samples:r.samples,precise:r.precise,intervalCoherent:r.intervalCoherent}:null;},
  now:estimatedServerNow, serverAt:localTime=>clockCurrent(serverClockReference)?Number(localTime)+serverClockOffsetMs:null,
  update:updateServerClock
};
function playbackAuthorityKey(roomState = state) {
  const source = roomState?.source || {};
  const playback = roomState?.playback || {};
  return [
    source.kind || '', source.type || '', source.videoId || '',
    source.url || '', source.streamId || '', source.mode || '',
    roomState?.linkedSourceActive === true, roomState?.playoutSegment,
    Number(playback.updatedAt) || 0,
    playback.paused === true ? 1 : 0, playback.ended === true ? 1 : 0,
    Number(playback.rate) || 1,
    Number.isFinite(Number(playback.volume)) ? Number(playback.volume) : '',
    playback.muted === true ? 1 : 0
  ].join('|');
}
function syncPlaybackForAuthorityChange(previousKey, options = {}) {
  if (!options.force && playbackAuthorityKey(state) === previousKey) return false;
  if (state?.source?.kind === 'media') window.mediaPlayback?.sync?.({ force: !!options.force });
  else syncPlayer({ force: !!options.force });
  return true;
}
window.watchFusionPlaybackAuthority = {
  key: playbackAuthorityKey,
  syncIfChanged: syncPlaybackForAuthorityChange
};
const lobby = $('lobby');
const app = $('app');
let ytApiPromise = null;
window.onYouTubeIframeAPIReady = () => {
  ytReady = !!window.YT?.Player;
  if (ytApiResolve) ytApiResolve(window.YT);
  if (state?.source?.videoId) ensurePlayer(state.source.videoId);
};
let ytApiResolve = null;
function loadYouTubeApi() {
  if (window.YT?.Player) { ytReady = true; return Promise.resolve(window.YT); }
  if (ytApiPromise) return ytApiPromise;
  ytApiPromise = new Promise((resolve, reject) => {
    ytApiResolve = resolve;
    const timeout = setTimeout(() => { ytApiResolve = null; reject(new Error('The YouTube player took too long to initialize.')); }, 10000);
    const existing = document.querySelector('script[src="https://www.youtube.com/iframe_api"]');
    if (!existing) {
      const script = document.createElement('script');
      script.src = 'https://www.youtube.com/iframe_api';
      script.async = true;
      script.onerror = () => { clearTimeout(timeout); ytApiResolve = null; reject(new Error('The YouTube player API could not be loaded.')); };
      document.head.appendChild(script);
    }
    const originalResolve = resolve;
    resolve = value => { clearTimeout(timeout); ytReady = !!value?.Player; originalResolve(value); };
  }).finally(() => { ytApiResolve = null; });
  return ytApiPromise;
}
function roomFromUrl() { const match = location.pathname.match(/^\/watch\/([A-Za-z0-9_-]{3,32})$/i); return match ? match[1].toUpperCase() : null; }
function makeRoomId() { return makeClientId().replaceAll('-', '').slice(0, 6).toUpperCase(); }
function currentName() { return storage.get('wp-name') || 'Guest'; }
function setName(value) { storage.set('wp-name', value); }
function sessionKey(id) { return `wp-session-${String(id).toUpperCase()}`; }
function loadSavedSession(id) { try { const raw=storage.get(sessionKey(id)); return raw ? JSON.parse(raw) : null; } catch { return null; } }
function saveSession(id, value) { storage.set(sessionKey(id), JSON.stringify(value)); }
function saveRoomSession(value, ...ids) {
  for (const id of new Set(ids.filter(Boolean).map(item=>String(item).toUpperCase()))) saveSession(id, value);
}
function isHost() { return !!session && (state?.hostId === session.publicId || state?.hostId === session.memberId); }
function followsRoomPlayback() { return !isHost() || state?.linkedSourceActive === true; }
function setStatus(text) { $('syncStatus').textContent = text; }
let lanBaseUrl = null;
let lanNetworkInfo = null;
let serverLanMode = false;
let transportBaseUrl = '';
let networkInfoReady = Promise.resolve();
let runtimeExposureMode = eveosShareMode;
let runtimeShareBaseUrl = eveosShareBaseUrl;
function updateLanCopyVisibility() {
  const button=$('copyLanBtn');
  if(!button)return;
  const base=lanBaseUrl||(runtimeExposureMode==='lan'?(runtimeShareBaseUrl||eveosShareBaseUrl):null);
  button.hidden=!(roomId&&session&&serverLanMode&&base);
}
function apiUrl(path) { const value=String(path||''); return transportBaseUrl ? `${transportBaseUrl}${value.startsWith('/')?value:`/${value}`}` : value; }
function eventStreamUrl(path) { return apiUrl(path); }
let networkInfoPending=null;function loadNetworkInfo(){if(!networkInfoPending)networkInfoPending=readNetworkInfo().finally(()=>{networkInfoPending=null;});return networkInfoPending;}
async function readNetworkInfo() {
  try {
    const {response:res,data}=await roomRequest(apiUrl('/api/network-info'),{cache:'no-store'},2500);
    if (!res.ok) throw new Error('network diagnostics unavailable');
    lanNetworkInfo = data;
    transportBaseUrl = data?.requestIsVirtual ? (data?.transportBridge || '') : '';
    if (transportBaseUrl) setStatus(`Virtual adapter bridged via ${transportBaseUrl}`);
    const reportedMode = ['local', 'lan', 'cloudflare'].includes(data?.exposureMode) ? data.exposureMode
      : (isTryCloudflare || eveosShareMode === 'cloudflare' ? 'cloudflare' : (data?.localOnly === false || data?.localMode === false ? 'lan' : eveosShareMode));
    runtimeExposureMode = reportedMode;
    serverLanMode = reportedMode === 'lan' || data?.localOnly === false || data?.localMode === false;
    runtimeShareBaseUrl = reportedMode === 'cloudflare' ? (data?.remoteUrl || eveosShareBaseUrl)
      : reportedMode === 'lan' ? (data?.preferredLanHost || data?.lanHosts?.[0] || data?.preferredLanAddress || data?.lanAddresses?.[0] || eveosShareBaseUrl)
        : null;
    $('runtimeMode').textContent = reportedMode === 'cloudflare' ? 'Remote' : reportedMode === 'lan' ? 'LAN' : 'Local';
    if (!serverLanMode) { lanBaseUrl=null; updateLanCopyVisibility(); return true; }
    lanBaseUrl = data?.preferredLanHost || data?.lanHosts?.[0]
      || data?.preferredLanAddress || data?.lanAddresses?.[0]
      || (reportedMode==='lan' ? (eveosShareBaseUrl || runtimeShareBaseUrl) : null);
    updateLanCopyVisibility(); return true;
  } catch {
    runtimeExposureMode = isTryCloudflare || eveosShareMode === 'cloudflare' ? 'cloudflare' : eveosShareMode === 'lan' || isReachableLanHost(location.hostname) ? 'lan' : 'local';
    $('runtimeMode').textContent = runtimeExposureMode === 'cloudflare' ? 'Remote' : runtimeExposureMode === 'lan' ? 'LAN' : 'Local';
    if (runtimeExposureMode==='lan') {
      serverLanMode=true;
      lanBaseUrl=eveosShareBaseUrl||runtimeShareBaseUrl||(isReachableLanHost(location.hostname)?location.origin:null);
    } else if (isReachableLanHost(location.hostname)) {
      serverLanMode=true;
      lanBaseUrl=location.origin;
    }
    updateLanCopyVisibility(); return false;
  }
}
function isReachableLanHost(hostname) { return /^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[0-1])\.)/.test(hostname) || /(?:^|\.)sslip\.io$/i.test(hostname); }
function shareRoomToken() { return joinCode || roomCode || roomId; }
function roomLink(baseUrl) {
  // Share the standard room URL; the server chooses the internal presentation owner.
  const shared = shareRoomToken();
  const valid = value => typeof value === 'string' && /^[A-Za-z0-9_-]{3,32}$/.test(value);
  const token = valid(shared) ? shared : valid(roomId) ? roomId : null;
  return baseUrl && token ? `${String(baseUrl).replace(/\/$/, '')}/watch/${encodeURIComponent(token)}` : null;
}
function lanRoomLink() {
  const base=lanBaseUrl||(runtimeExposureMode==='lan'?(runtimeShareBaseUrl||eveosShareBaseUrl):null);
  return roomLink(base);
}
function localRoomLink() {
  const host=lanNetworkInfo?.localEmbedHost||(isReachableLanHost(location.hostname)?location.origin:null);
  return roomLink(host||`http://127.0.0.1:${location.port||'9087'}`);
}
function shareRoomLink() {
  const token = shareRoomToken();
  if (!token) return null;
  if (runtimeShareBaseUrl && runtimeExposureMode !== 'local') return roomLink(runtimeShareBaseUrl);
  if (runtimeExposureMode === 'cloudflare' && runtimeShareBaseUrl) return roomLink(runtimeShareBaseUrl);
  if (isTryCloudflare) return roomLink(location.origin);
  if (serverLanMode && lanBaseUrl) return lanRoomLink();
  if (isReachableLanHost(location.hostname)) return roomLink(location.origin);
  if (/^(localhost|127\.0\.0\.1|127-0-0-1\.sslip\.io)$/i.test(location.hostname)) return localRoomLink() || roomLink(location.origin);
  return roomLink(location.origin);
}
function replaceRoomHistory(id = null) {
  const url = new URL(location.href);
  url.pathname = id ? `/watch/${encodeURIComponent(id)}` : '/';
  url.hash = '';
  history.replaceState({}, '', `${url.pathname}${url.search}`);
  try { if(window.parent!==window) window.parent.WatchFusionNativeRoomShell?.route?.(window,id ? String(id) : null); } catch {}
  queueMicrotask(()=>window.watchFusionEveBridge?.heartbeat?.());
}
function displayRoomLabel() { return !roomId ? 'No room' : roomCode ? `ROOM ${roomId} · ${roomCode}` : `ROOM ${roomId}`; }
async function copyText(value) {
  const text=String(value||''); if(!text) return false;
  try { if(navigator.clipboard?.writeText){ await navigator.clipboard.writeText(text); return true; } } catch {}
  try { const area=document.createElement('textarea'); area.value=text; area.setAttribute('readonly',''); area.style.position='fixed'; area.style.opacity='0'; document.body.appendChild(area); area.select(); const copied=document.execCommand('copy'); area.remove(); return copied; } catch { return false; }
}function setCopyButtonFeedback(button, copied, idleLabel='Copy') {
  if(!button)return;
  const previousTimer=Number(button.dataset.copyFeedbackTimer||0);
  if(previousTimer)clearTimeout(previousTimer);
  button.textContent=copied?'Copied ✓':'Copy failed';
  button.classList.toggle('is-copied',copied);
  button.classList.toggle('is-copy-failed',!copied);
  button.setAttribute('aria-label',copied?'Copied to clipboard':'Copy failed');
  const timer=setTimeout(()=>{
    button.textContent=idleLabel;
    button.classList.remove('is-copied','is-copy-failed');
    button.setAttribute('aria-label',idleLabel);
    delete button.dataset.copyFeedbackTimer;
  },1800);
  button.dataset.copyFeedbackTimer=String(timer);
}
async function copyJoinCode() { const code=joinCode||roomCode||roomId; if(!code)return; setStatus(await copyText(code)?`Join code ${code} copied`:`Join code: ${code}`); }
function leaveRoom(message='') {
  eventSource?.close(); eventSource=null;
  window.watchPartyRealtime?.stop?.();
  if(remotePollTimer){clearInterval(remotePollTimer);remotePollTimer=null;}
  if(pingTimer){clearInterval(pingTimer);pingTimer=null;}
  clearRoomAudioCandidate();
  roomAudioGuardUntil=0;
  roomId=null; roomCode=null; joinCode=null; session=null; playerPrimed=false; playerInitializing=false; autoplayWasBlocked=false;
  renderedChatSignature='';
  state = null;
  replaceRoomHistory();
  app.hidden=false;
  lobby.hidden=true;
  document.documentElement.classList.remove('watchfusion-room-active', 'watchfusion-room-idle');
  document.querySelector('.watch-shell')?.classList.remove('room-idle');
  if ($('roomIdleOptions')) { $('roomIdleOptions').hidden = true; $('roomIdleOptions').open = false; }
  if ($('partyPanel')) $('partyPanel').hidden = true;
  if ($('roomSplitter')) $('roomSplitter').hidden = true;
  if ($('partyDetails')) $('partyDetails').hidden = true;
  if ($('soloPartyHint')) $('soloPartyHint').hidden = false;
  if ($('startPartyBtn')) $('startPartyBtn').hidden = false;
  if ($('openRoomBtn')) $('openRoomBtn').hidden = false;
  if ($('syncBtn')) $('syncBtn').hidden = true;
  if ($('devicePlaybackTiming')) {
    $('devicePlaybackTiming').hidden = true;
    $('devicePlaybackTiming').open = false;
  }
  if ($('copyBtn')) $('copyBtn').hidden = true;
  if ($('copyLanBtn')) $('copyLanBtn').hidden = true;
  if ($('leaveRoomBtn')) $('leaveRoomBtn').hidden = true;
  if ($('deleteRoomBtn')) $('deleteRoomBtn').hidden = true;
  $('roomPill').textContent = 'Solo';
  $('roomPill').disabled = true;
  window.watchFusionPresentation?.render?.();
  window.watchFusionPlayout?.render?.(); if(message)setStatus(message);
}
function escapeHtml(v){return String(v).replace(/[&<>'"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));}
