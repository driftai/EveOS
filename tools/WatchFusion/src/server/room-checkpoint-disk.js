// Explicit, one-generation maintenance recovery. This directory is private to the local operator.
// No routes, credential export, background capture, automatic replay or source handoff.
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import crypto from 'node:crypto';
import {sealRoomState,openRoomState} from './room-continuity.js';
import {sealSourceHandoff,openSourceHandoff} from './room-source-handoff.js';
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const MAX=64*1024*1024+33;
const need=(v,c)=>{if(!v)throw Error(c);};
const defaultBase=()=>process.env.LOCALAPPDATA||process.env.XDG_DATA_HOME||path.join(os.homedir(),'.local','share');
function noLinks(file){
  for(let p=path.resolve(file);;p=path.dirname(p)){
    try{need(!fs.lstatSync(p).isSymbolicLink(),'ROOM_DISK_LINK_FORBIDDEN');}catch(e){if(e.code!=='ENOENT')throw e;}
    if(path.dirname(p)===p)break;
  }
}
function dirFor({root,port,generation,base=defaultBase()}){
  need(typeof root==='string'&&path.isAbsolute(root)&&typeof base==='string'&&path.isAbsolute(base)&&Number.isInteger(port)&&port>0&&port<=65535&&typeof generation==='string'&&UUID.test(generation),'ROOM_DISK_SCOPE_INVALID');
  const canonical=fs.realpathSync(root),hash=crypto.createHash('sha256').update(process.platform==='win32'?canonical.toLowerCase():canonical).digest('hex').slice(0,32);
  const parent=path.join(base,'EveOS','Private','WatchFusion-RoomContinuity-v1',hash,String(port));
  const dir=path.join(parent,generation.toLowerCase());noLinks(dir);return {parent,dir};
}
function writeNew(file,bytes){
  noLinks(file);const fd=fs.openSync(file,'wx',0o600);
  try{fs.writeFileSync(fd,bytes);fs.fsyncSync(fd);}finally{fs.closeSync(fd);}
}
function readBound(file,max,exact=null){
  noLinks(file);const fd=fs.openSync(file,fs.constants.O_RDONLY|(fs.constants.O_NOFOLLOW||0));
  try{const s=fs.fstatSync(fd);need(s.isFile()&&s.size<=max&&(exact===null||s.size===exact),'ROOM_DISK_FILE_INVALID');
    const b=fs.readFileSync(fd);need(b.length===s.size,'ROOM_DISK_FILE_CHANGED');return b;}finally{fs.closeSync(fd);}
}
// On POSIX sync directory entries as well. Windows does not provide a portable directory fsync.
function syncDir(dir){if(process.platform==='win32')return;const fd=fs.openSync(dir,'r');try{fs.fsyncSync(fd);}finally{fs.closeSync(fd);}}
function mark(dir,name){writeNew(path.join(dir,name),Buffer.from('WFRC1\n'));syncDir(dir);}
function marker(dir,name){return readBound(path.join(dir,name),6,6).toString()==='WFRC1\n';}
export function persistRoomCheckpoint(options){
  const {checkpoint,now=Date.now()}=options;
  need(checkpoint?.generation===options.generation,'ROOM_DISK_GENERATION_MISMATCH');
  const {parent,dir}=dirFor(options),key=crypto.randomBytes(32),sealed=sealRoomState(checkpoint,key,now);
  const pairings=options.pairings===undefined?null:sealSourceHandoff(checkpoint,options.pairings,key,now);
  fs.mkdirSync(parent,{recursive:true,mode:0o700});noLinks(parent);
  // Bound storage, retain incomplete or claimed records for explicit recovery, never auto-delete.
  need(fs.readdirSync(parent).length<8,'ROOM_DISK_RETENTION_LIMIT');
  fs.mkdirSync(dir,{mode:0o700});syncDir(parent);
  writeNew(path.join(dir,'key.bin'),key);writeNew(path.join(dir,'checkpoint.bin'),sealed);
  // Verify disk bytes and authentication before publishing the ready marker.
  const verified=openRoomState(readBound(path.join(dir,'checkpoint.bin'),MAX),readBound(path.join(dir,'key.bin'),32,32),now);
  need(verified.generation===options.generation,'ROOM_DISK_GENERATION_MISMATCH');
  if(pairings){writeNew(path.join(dir,'pairings.bin'),pairings);openSourceHandoff(verified,readBound(path.join(dir,'pairings.bin'),32801),key,now);}
  mark(dir,'ready');
  return {generation:verified.generation,rooms:verified.rooms.length,ready:true};
}
function claim(options,allowSources=false){
  const {dir}=dirFor(options),now=options.now??Date.now();
  need(marker(dir,'ready'),'ROOM_DISK_NOT_READY');
  need(!fs.existsSync(path.join(dir,'claimed')),'ROOM_DISK_ALREADY_CLAIMED');
  const key=readBound(path.join(dir,'key.bin'),32,32),cp=openRoomState(readBound(path.join(dir,'checkpoint.bin'),MAX),key,now);
  need(cp.generation===options.generation,'ROOM_DISK_GENERATION_MISMATCH');
  const linked=cp.rooms.some(r=>r.expectedLink);
  need(!linked||allowSources&&fs.existsSync(path.join(dir,'pairings.bin')),'ROOM_DISK_SOURCE_HANDOFF_REQUIRED');
  const pairs=linked?openSourceHandoff(cp,readBound(path.join(dir,'pairings.bin'),32801),key,now):[];
  // An exclusive marker is the durable claim. A crash retains it; no automatic replay.
  mark(dir,'claimed');return {cp,pairs};
}
export function claimRoomCheckpoint(options){return claim(options).cp;}
// The selector is outside the generation directory (and its retention count).
// It is written only by the terminal operator after verified shutdown, before
// the registered service controller starts the next process. No HTTP exposure.
function selectorPath(options){
  const {parent}=dirFor({...options,generation:'00000000-0000-0000-0000-000000000000'});
  const file=parent+'.startup.json';noLinks(file);return file;
}
export function selectedRoomStartup(options){
  const file=selectorPath(options);if(!fs.existsSync(file))return null;
  const v=JSON.parse(readBound(file,256).toString('utf8'));
  need(v&&Object.keys(v).length===2&&v.schema===1&&UUID.test(v.generation||''),'ROOM_DISK_SELECTOR_INVALID');
  const {dir}=dirFor({...options,generation:v.generation});
  need(marker(dir,'ready')&&!fs.existsSync(path.join(dir,'retired')),'ROOM_DISK_SELECTOR_INVALID');
  return v.generation;
}
export function selectRoomStartup(options){
  const {dir}=dirFor(options),file=selectorPath(options);
  need(marker(dir,'ready')&&!fs.existsSync(path.join(dir,'claimed'))&&!fs.existsSync(path.join(dir,'retired')),'ROOM_DISK_SELECTOR_NOT_READY');
  // Validate the entire encrypted record before publishing the selector.
  const key=readBound(path.join(dir,'key.bin'),32,32),now=options.now??Date.now(),cp=openRoomState(readBound(path.join(dir,'checkpoint.bin'),MAX),key,now);
  need(cp.generation===options.generation,'ROOM_DISK_GENERATION_MISMATCH');
  if(cp.rooms.some(r=>r.expectedLink))openSourceHandoff(cp,readBound(path.join(dir,'pairings.bin'),32801),key,now);
  writeNew(file,Buffer.from(JSON.stringify({schema:1,generation:options.generation})));syncDir(path.dirname(file));
  need(selectedRoomStartup(options)===options.generation,'ROOM_DISK_SELECTOR_READBACK');
  return {generation:options.generation,selected:true};
}
// Called only after verified playback commit in the recovered process. An
// incomplete cleanup is retained for explicit recovery; never delete a sibling.
export function retireSelectedRoomStartup(options){
  const {dir,parent}=dirFor(options),file=selectorPath(options);
  need(selectedRoomStartup(options)===options.generation&&marker(dir,'claimed')&&marker(dir,'restored'),'ROOM_DISK_RETIRE_SCOPE');
  const allowed=new Set(['key.bin','checkpoint.bin','pairings.bin','ready','claimed','restored']);
  const entries=fs.readdirSync(dir,{withFileTypes:true});need(entries.every(e=>allowed.has(e.name)&&e.isFile()&&!e.isSymbolicLink()),'ROOM_DISK_RETIRE_CONTENT');
  mark(dir,'retired');fs.unlinkSync(file);syncDir(path.dirname(file));
  for(const e of entries)fs.unlinkSync(path.join(dir,e.name));fs.unlinkSync(path.join(dir,'retired'));fs.rmdirSync(dir);syncDir(parent);
  return {generation:options.generation,retired:true};
}
export function restoreStartupRoomState(options,restore,restoreSources){
  need(typeof restore==='function','ROOM_DISK_RESTORE_CALLBACK');
  const {cp,pairs}=claim(options,typeof restoreSources==='function'),result=restore(cp,options.build??'wf-rc1');
  need(result?.generation===cp.generation&&Array.isArray(result.resume)&&result.resume.length===cp.rooms.length,'ROOM_DISK_RESTORE_WITNESS');
  if(pairs.length){const witness=restoreSources(cp,pairs);need(witness?.generation===cp.generation&&witness.links===pairs.length,'ROOM_DISK_SOURCE_RESTORE_WITNESS');}
  mark(dirFor(options).dir,'restored');
  // No room IDs, chat, member secrets, key, or source data leave this private interface.
  return {generation:cp.generation,rooms:cp.rooms.length,restored:true,playbackHeld:true,...(pairs.length?{links:pairs.length}:{})};
}
