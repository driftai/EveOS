import http from 'node:http';
import { PORT, HOST, LAN_MODE, PROJECT_ROOT } from './src/server/config.js';
import { applyApiCors, isApiRequest, json, readBody } from './src/server/http-utils.js';
import {
  isHtmlNavigation,
  isVirtualAddress,
  lanUrls,
  localCanonicalHostUrl,
  originForRequest,
  preferredLanAddress,
  logNetworkStartup, withNetworkSnapshot
} from './src/server/network.js';
import { pruneRooms, restoreMaintenanceRooms, beginMaintenanceRoomUpdates, acknowledgeMaintenanceRoom, maintenancePlaybackPending } from './src/server/room-store.js';
import { restoreStartupRoomState, selectedRoomStartup } from './src/server/room-checkpoint-disk.js';
import {createMaintenanceCapture} from './src/server/room-maintenance-capture.js';
import { handleMaintenanceSurface } from './src/server/maintenance-surface.js';
import { handleMediaRoute } from './src/server/media-routes.js';
import { handleMediaStateRoute } from './src/server/media-state-route.js';
import { handleNuvioRoute } from './src/server/nuvio-routes.js';
import { handleVoxelVisionRoute } from './src/server/voxelvision-routes.js';
import { handleRoomRoute } from './src/server/room-routes.js';
import { sendFile, roomClientBuild } from './src/server/static-files.js';
import { handleSystemRoute } from './src/server/system-routes.js';
import { handleSetupRoute } from './src/server/setup-routes.js';
import { attachLiveStreams, handleLiveRoute, restoreMaintenanceSources, restoredHostClaimed } from './src/server/live-streams.js';
import { attachRealtime } from './src/server/realtime.js';

function shouldRedirectToCanonicalHost(req, url) {
  if (isApiRequest(req) || !isHtmlNavigation(req)) return null;
  // EveOS intentionally chooses the WatchFusion hostname for embedded and detached
  // views. Preserve it so those two contexts can share one browser origin/state
  // instead of forcing the iframe onto the sslip canonical host.
  if (url.searchParams.get('eveos') === '1' || url.searchParams.get('eveosDetached') === '1') return null;
  const requestHost = originForRequest(req), physicalLan = preferredLanAddress();
  const physicalHost = physicalLan ? lanUrls(physicalLan, PORT).host : null;
  const localHost = localCanonicalHostUrl(PORT);
  const isPhysicalIpHost = physicalLan && requestHost === physicalLan;
  const isVirtualIpHost = isVirtualAddress(requestHost);
  const isRetiredVirtualSslip = /^192-168-128-1\.sslip\.io$/i.test(requestHost);
  const isSslipLoopback = /^127-0-0-1\.sslip\.io$/i.test(requestHost);
  if (requestHost === 'localhost' || isSslipLoopback) return `${localHost}${url.pathname}${url.search}`;
  if (physicalHost && (isPhysicalIpHost || isVirtualIpHost || isRetiredVirtualSslip)) return `${physicalHost}${url.pathname}${url.search}`;
  return null;
}

export function createServer() {
  const maintenance=createMaintenanceCapture();
  async function handleRequest(req, res) {
    try {
      res.setHeader('Referrer-Policy', 'strict-origin-when-cross-origin');
      applyApiCors(req, res);
      if (req.method === 'OPTIONS' && isApiRequest(req)) {
        res.writeHead(204);
        return res.end();
      }
      const url = new URL(req.url || '/', `http://${req.headers.host || 'localhost'}`);
      const parts = url.pathname.split('/').filter(Boolean);
      const canonicalTarget = shouldRedirectToCanonicalHost(req, url);
      if (canonicalTarget) {
        res.writeHead(302, { Location: canonicalTarget, 'Cache-Control': 'no-store' });
        return res.end();
      }

      if (await handleLiveRoute(req, res, parts) !== false) return;
      if (handleSystemRoute(req, res, parts)) return;
      if (await handleSetupRoute(req, res, parts) !== false) return;
      if (await handleMediaRoute(req, res, parts) !== false) return;
      if (await handleMediaStateRoute(req, res, parts) !== false) return;

      const nuvioHandled = await handleNuvioRoute(req, res, url.pathname, url);
      if (nuvioHandled !== false) return;

      const voxelVisionHandled = await handleVoxelVisionRoute(req, res, url.pathname);
      if (voxelVisionHandled !== false) return;

      if (parts[0] === 'api' && parts[1] === 'rooms' && parts[2] && parts[3]==='maintenance-ready' && parts.length===4) {
        if(req.method!=='POST'||req.headers['sec-fetch-site']==='cross-site'||(req.headers.origin&&req.headers.origin!==`http://${req.headers.host}`&&req.headers.origin!==`https://${req.headers.host}`))return json(res,403,{ok:false});
        const body=await readBody(req,{maxBytes:1024});
        const ok=acknowledgeMaintenanceRoom(parts[2],String(req.headers['x-member-id']||''),body,restoredHostClaimed);
        return json(res,ok?200:409,{ok});
      }
      if (parts[0] === 'api' && parts[1] === 'rooms' && parts[2]) {
        const handled = await handleRoomRoute(req, res, url, parts);
        if (handled !== false) return;
      }

      if (req.method === 'GET' || req.method === 'HEAD') return sendFile(req, res);
      return json(res, 404, { error: 'not found' });
    } catch (error) {
      if (error?.code === 'PAYLOAD_TOO_LARGE') return json(res, 413, { error: error.message });
      console.error(error);
      return json(res, 500, { error: 'server error' });
    }
  }
  const server = http.createServer(async (req, res) => {
    // Only the frequent read-only health/network discovery requests use the
    // worker snapshot. Privileged setup and other routes retain live authorization.
    const target = String(req.url || '').split('?')[0];
    if(handleMaintenanceSurface(req,res,target,maintenance.held()))return;
    const terminal=target==='/api/live/maintenance-unlink';
    if(!terminal&&maintenance.playback.preparing()&&!['GET','HEAD','OPTIONS'].includes(req.method)&&!/^\/api\/rooms\/[^/]+\/ping$/.test(target))return json(res,503,{error:'Maintenance playback held'});
    if(!terminal&&maintenancePlaybackPending()&&!['GET','HEAD','OPTIONS'].includes(req.method)&&(/^\/api\/rooms\/[^/]+\/(command|create)$/.test(target)||/^\/api\/live(?:$|\/(?![^/]+\/reclaim$))/.test(target)))return json(res,503,{error:'Maintenance playback held'});
    const finish=maintenance.enterHttp();try{
    // A direct loopback health check with no browser/forwarded origin needs no
    // interface enumeration at all; keep local control responsive if discovery is slow.
    const directLoopbackHealth = target === '/api/health' &&
      /^(?:127\.0\.0\.1|localhost|127-0-0-1\.sslip\.io)(?::\d+)?$/i.test(String(req.headers.host || '')) &&
      /^(?:127\.0\.0\.1|::1|::ffff:127\.0\.0\.1)$/i.test(String(req.socket?.remoteAddress || '')) &&
      !req.headers.origin && !req.headers['x-forwarded-host'];
    // Read-only discovery and navigation must never enumerate adapters on the relay loop.
    // Mutating authorization routes retain their original fresh, synchronous checks.
    const readNetwork = ['GET','HEAD'].includes(req.method) && (target === '/api/setup/status' || target === '/__nuvio__/diagnostics' || target === '/__wrapper__/diagnostics' || target.startsWith('/voxelvision/api/') || (!isApiRequest(req) && isHtmlNavigation(req)));
    if (!directLoopbackHealth && (target === '/api/health' || target === '/api/network-info' || readNetwork)) {
      try { return await withNetworkSnapshot(() => handleRequest(req, res)); }
      catch { return json(res, 503, { error:'Network interface probe unavailable' }); }
    }
    return await handleRequest(req, res);
    }finally{finish();}
  });

  attachLiveStreams(server,maintenance);
  attachRealtime(server,maintenance);
  const prune=setInterval(()=>{if(!maintenance.held()&&!maintenance.playback.preparing())pruneRooms();},10000);prune.unref();server.once('close',()=>clearInterval(prune));
  return server;
}

if (process.argv[1] && process.argv[1].endsWith('server.js')) {
  void startStandalone().catch(()=>{process.exitCode=2;console.error('WF_ROOM_STARTUP_BLOCKED');});
}
async function startStandalone(){
  let admitted=true,restoreWitness=null,build=null;
  const selected=selectedRoomStartup({root:PROJECT_ROOT,port:PORT});
  if(selected){
    if(Object.hasOwn(process.env,'WATCHFUSION_ROOM_RESTORE_GENERATION'))throw Error('ROOM_STARTUP_SELECTION_CONFLICT');
    process.env.WATCHFUSION_ROOM_RESTORE_GENERATION=selected;
    process.env.WATCHFUSION_ROOM_COORDINATE='1';process.env.WATCHFUSION_ROOM_PLAYBACK='1';
  }
  if(Object.hasOwn(process.env,'WATCHFUSION_ROOM_RESTORE_GENERATION')){
    try{
      // Coordination is explicitly selected by the maintenance runner. Existing
      // checkpoint-only recovery remains available for isolated qualification.
      if(process.env.WATCHFUSION_ROOM_COORDINATE==='1')build=await roomClientBuild();
      restoreWitness=restoreStartupRoomState({root:PROJECT_ROOT,port:PORT,generation:process.env.WATCHFUSION_ROOM_RESTORE_GENERATION,...(build?{build}:{})},restoreMaintenanceRooms,restoreMaintenanceSources);
      console.log('WF_ROOM_STARTUP_RESTORE '+JSON.stringify(restoreWitness));
    }catch{admitted=false;process.exitCode=2;console.error('WF_ROOM_STARTUP_RESTORE_BLOCKED');}
  }
  if(admitted){
    const appServer = createServer();
    appServer.listen(PORT, HOST, () => {
      if(build&&restoreWitness){try{beginMaintenanceRoomUpdates(restoreWitness.generation,build);console.log('WF_ROOM_UPDATE_ANNOUNCED');}catch{console.error('WF_ROOM_UPDATE_ANNOUNCE_BLOCKED');appServer.close();process.exitCode=2;return;}}
      logNetworkStartup({ port: PORT, host: HOST, lanMode: LAN_MODE });
    });
  }
}
