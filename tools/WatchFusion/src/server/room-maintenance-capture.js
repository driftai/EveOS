// Process-local admission gate. Maintenance never exports room data or pairing tokens.
// The caller must authenticate through the existing terminal-only maintenance route.
import {createMaintenancePlayback} from './room-maintenance-playback.js';
export const MAINTENANCE_CLOSE_REASON='Maintenance reconnect';
export function createMaintenanceCapture(){
  let active=0,hold=null;const playback=createMaintenancePlayback();
  const reject=code=>({ok:false,code});
  function enterHttp(){active++;let done=false;return ()=>{if(!done){done=true;active--;}};}
  function status(){
    if(!hold)return {ok:true,held:false};
    const disconnected=hold.sockets.every(s=>s.readyState===3);
    return {ok:true,held:true,generation:hold.generation,rooms:hold.rooms,links:hold.links,disconnected,readyToStop:disconnected&&hold.closed};
  }
  function suspend({captureRooms,captureSources,persist,sockets}){
    if(hold)return reject('ROOM_MAINTENANCE_ALREADY_HELD');
    // This HTTP request is the only in-flight request. No await is permitted below:
    // realtime handlers and pruning cannot interleave with capture, fsync and hold.
    if(active!==1)return reject('ROOM_MAINTENANCE_HTTP_BUSY');
    let cp,pairs,targets,witness;
    try{
      cp=captureRooms();pairs=captureSources(cp);targets=[...new Set(sockets())];
      if(targets.some(s=>!s||typeof s.close!=='function'||!Number.isInteger(s.readyState)))return reject('ROOM_MAINTENANCE_SOCKET_INVALID');
      witness=persist(cp,pairs);
      if(witness?.ready!==true||witness.generation!==cp.generation||witness.rooms!==cp.rooms.length)return reject('ROOM_MAINTENANCE_DISK_UNVERIFIED');
    }catch{return reject('ROOM_MAINTENANCE_CAPTURE_BLOCKED');}
    hold={generation:cp.generation,rooms:cp.rooms.length,links:pairs.length,sockets:targets,closed:false};
    // Hold remains latched even if a close throws. Never fall back to permanent unlink.
    try{for(const socket of targets)if(socket.readyState===0||socket.readyState===1)socket.close(1012,MAINTENANCE_CLOSE_REASON);hold.closed=true;}catch{return reject('ROOM_MAINTENANCE_CLOSE_UNVERIFIED');}
    return status();
  }
  return Object.freeze({enterHttp,held:()=>hold!==null,exclusive:()=>active===1,playback,status,suspend});
}
