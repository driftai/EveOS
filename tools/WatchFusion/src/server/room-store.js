import crypto from 'node:crypto';
import {
  MAX_CHAT_HISTORY_CHARS,
  MAX_CHAT_IMAGE_BYTES,
  MAX_CHAT_MESSAGE_CHARS,
  MAX_MESSAGES,
  MAX_ROOM_IMAGE_BYTES,
  MEMBER_STALE_MS,
  ROOM_TTL_MS
} from './config.js';
import { now } from './http-utils.js';
import { presentationScope } from './presentation-routes.js';
import { summarizeRoomActivity } from './maintenance-activity.js';
import { captureRoomState, prepareRoomRestore, publishRoomUpdate, roomUpdateNotice } from './room-continuity.js';
import {createRoomUpdateCoordinator} from './room-update-coordinator.js';

const rooms = new Map();
const roomAliases = new Map();
const deletedRooms = new Map();
const sessions = new Map();
const pendingLeaves = new Map();
let maintenanceRestore = null, maintenanceUpdates = null;

export const id = () => crypto.randomUUID();

export function safeRoomId(raw) {
  const value = String(raw || '').trim().toUpperCase();
  return /^[A-Z0-9_-]{3,32}$/.test(value) ? value : null;
}

export function safeRoomAlias(raw) {
  const value = String(raw || '').trim().toUpperCase();
  return /^[0-9]{1,12}$/.test(value) ? value : null;
}

export function clampName(value) {
  return String(value || 'Guest').trim().replace(/[<>]/g, '').slice(0, 32) || 'Guest';
}

export function makeInternalRoomId() { return crypto.randomBytes(4).toString('hex').slice(0, 6).toUpperCase(); }
export function resolveRoomId(raw) { const requested = safeRoomId(raw); return requested ? (roomAliases.get(requested) || requested) : null; }
export function hasRoom(roomId) { return rooms.has(roomId); }
export function freshPlayback(previous = {}) {
  const rawVolume = Number(previous.volume);
  return {
    paused: true, ended: false, position: 0, rate: 1,
    volume: Number.isFinite(rawVolume) ? Math.min(100, Math.max(0, rawVolume)) : 100,
    muted: !!previous.muted,
    updatedAt: now()
  };
}

export function getRoom(roomId, {touch = true} = {}) {
  let room = rooms.get(roomId);
  if (!room) {
    room = {
      id: roomId, alias: null, createdAt: now(), lastActivity: now(), hostId: null,
      ownerAccountId: null, ownerMemberId: null, temporaryHost: false, revision: 0,
      source: { type: 'youtube', videoId: null, originalUrl: null },
      playback: freshPlayback(),
      members: new Map(), messages: [], attachments: new Map(), streams: new Set()
    };
    rooms.set(roomId, room);
  }
  if (touch) room.lastActivity = now();
  return room;
}

export function projectedPosition(room, atTime = now()) {
  const playback = room.playback;
  if (playback.paused || playback.ended) return playback.position;
  return Math.max(0, playback.position + ((atTime - playback.updatedAt) / 1000) * playback.rate);
}

export function publicState(room) {
  const serverTime = now();
  const publicMembers = [...room.members.values()].map(member => ({
    id: member.publicId,
    name: member.name,
    joinedAt: member.joinedAt,
    isOwner: member.accountId === room.ownerAccountId
  }));
  const presentation = presentationScope(room);
  return {
    roomId: room.id,
    roomCode: room.alias || null,
    joinCode: room.alias || room.id,
    hostId: room.members.get(room.hostId)?.publicId || null,
    revision: room.revision || 0,
    serverTime,
    source: room.source,
    linkedSourceActive: !!room.linkedSourceId,
    roomAudioPinned: !!room.linkedSourceId && room.linkedAudioIntent?.sourceId === room.linkedSourceId,
    presentationEpoch: presentation.epoch,
    playoutSegment: presentation.playout.transport(room.playback),
    // Project the position to the exact same server timestamp we publish.
    // Using a second now() here makes the position a few milliseconds newer than projectedAt,
    // then viewers legitimately advance from projectedAt again and double-count that tiny lead.
    playback: { ...room.playback, position: projectedPosition(room, serverTime), updatedAt: room.playback.updatedAt, projectedAt: serverTime },
    members: publicMembers,
    temporaryHost: !!room.temporaryHost,
    ...(roomUpdateNotice(room,serverTime)?{maintenanceUpdate:roomUpdateNotice(room,serverTime)}:{}),
    messages: room.messages.map(({ id: msgId, memberId, name, text, attachment, at }) => ({
      id: msgId,
      memberId: room.members.get(memberId)?.publicId || null,
      name,
      text,
      attachment: attachment ? {
        id: attachment.id,
        name: attachment.name,
        type: attachment.type,
        size: attachment.size,
        url: `/api/rooms/${encodeURIComponent(room.id)}/attachments/${encodeURIComponent(attachment.id)}`
      } : null,
      at
    }))
  };
}

export function broadcast(room, event) {
  const payload = `data: ${JSON.stringify(event)}\n\n`;
  for (const stream of room.streams) stream.write(payload);
  try { globalThis.watchPartyRealtime?.(room.id, event); } catch {}
}

export function broadcastState(room) {
  room.revision = (Number(room.revision) || 0) + 1;
  broadcast(room, { type: 'state', state: publicState(room) });
}

export function createRoom(requestedRoomId, requestedAlias) {
  if (requestedAlias && roomAliases.has(requestedAlias)) return { error: 'room number is already in use' };
  const desiredId = /^[0-9]{1,12}$/.test(requestedRoomId) ? makeInternalRoomId() : requestedRoomId;
  if (rooms.has(desiredId)) return { error: 'room ID is already in use' };
  const room = getRoom(desiredId);
  if (requestedAlias) { room.alias = requestedAlias; roomAliases.set(requestedAlias, desiredId); }
  return { room };
}

export function joinMember(room, { requestedMemberId = '', requestedAlias = null, requestedRoomId = '', accountId, name }) {
  const aliasChanged = !!requestedAlias && requestedAlias !== room.alias;
  if (requestedAlias) {
    const mapped = roomAliases.get(requestedAlias);
    if (mapped && mapped !== room.id) return { error: 'room number is already in use' };
    room.alias = requestedAlias;
    roomAliases.set(requestedAlias, room.id);
  }
  const cleanAccountId = typeof accountId === 'string' && /^[A-Za-z0-9_-]{8,80}$/.test(accountId) ? accountId : id();
  const requestedMember = requestedMemberId && room.members.get(requestedMemberId);
  if (requestedMember && requestedMember.accountId !== cleanAccountId) {
    return { error: 'session identity mismatch' };
  }
  const accountMember = [...room.members.values()].find(member => member.accountId === cleanAccountId);
  const existing = requestedMember || accountMember;
  const memberId = existing?.id || id();
  cancelPendingLeave(room, memberId);
  const cleanName = clampName(name || existing?.name);
  const previousHost = room.hostId;
  const changed = !existing || existing.name !== cleanName;
  if (existing) {
    existing.name = cleanName;
    existing.lastSeen = now();
  } else {
    room.members.set(memberId, { id: memberId, publicId: id(), accountId: cleanAccountId, name: cleanName, joinedAt: now(), lastSeen: now() });
  }
  if (!room.ownerAccountId) {
    room.ownerAccountId = cleanAccountId;
  }
  if (room.ownerAccountId === cleanAccountId) room.ownerMemberId = memberId;
  if (!room.hostId || !room.members.has(room.hostId)) {
    room.hostId = memberId;
    room.temporaryHost = room.ownerAccountId !== cleanAccountId;
  }
  const session = {
    memberId,
    publicId: room.members.get(memberId).publicId,
    roomId: room.id,
    roomCode: room.alias || null,
    joinCode: room.alias || room.id,
    name: cleanName,
    accountId: cleanAccountId,
    isOwner: cleanAccountId === room.ownerAccountId
  };
  sessions.set(memberId, session);
  room.lastActivity = now();
  return { session, changed: changed || aliasChanged || previousHost !== room.hostId };
}

export function getMember(room, memberId) {
  const member = room.members.get(memberId);
  if (member) member.lastSeen = now();
  return member;
}

export function getTransferTarget(room, publicId) {
  return [...room.members.values()].find(member => member.publicId === publicId);
}

export function leaveMember(room, memberId) {
  const member = getMember(room, memberId);
  const internalId = member?.id || memberId;
  cancelPendingLeave(room, internalId);
  room.members.delete(internalId);
  sessions.delete(internalId);
  if (room.hostId === internalId) {
    const fallback = room.members.values().next().value;
    room.hostId = fallback?.id || null;
    room.temporaryHost = !!room.hostId && room.ownerAccountId !== fallback?.accountId;
  }
  room.lastActivity = now();
}

function pendingLeaveKey(room, memberId) {
  return `${room.id}:${memberId}`;
}

export function cancelPendingLeave(room, memberId) {
  const key = pendingLeaveKey(room, memberId);
  const timer = pendingLeaves.get(key);
  if (!timer) return false;
  clearTimeout(timer);
  pendingLeaves.delete(key);
  return true;
}

export function scheduleLeaveMember(room, memberId, delayMs = MEMBER_STALE_MS) {
  const member = getMember(room, memberId);
  if (!member) return false;
  const internalId = member.id;
  cancelPendingLeave(room, internalId);
  const key = pendingLeaveKey(room, internalId);
  const timer = setTimeout(() => {
    pendingLeaves.delete(key);
    leaveMember(room, internalId);
    broadcastState(room);
  }, Math.max(1000, Number(delayMs) || 5000));
  timer.unref?.();
  pendingLeaves.set(key, timer);
  return true;
}

export function deleteRoom(roomId, room) {
  for (const memberId of room.members.keys()) cancelPendingLeave(room, memberId);
  for (const stream of room.streams) stream.end();
  room.streams.clear();
  rooms.delete(roomId);
  if (room.alias) roomAliases.delete(room.alias);
  deletedRooms.set(roomId, now());
}

export function isDeleted(roomId) { return deletedRooms.has(roomId); }
export function counts() { return { rooms: rooms.size, aliases: roomAliases.size }; }
export function maintenanceCounts() { return summarizeRoomActivity(rooms.values()); }

// Internal-only foundation: caller must first quiesce mutation and establish terminal authority.
export function captureMaintenanceRooms() {
  if ([...roomAliases].some(([alias,id])=>rooms.get(id)?.alias!==alias)) throw Error('ROOM_ALIAS_STATE_UNSUPPORTED');
  return captureRoomState({rooms,pendingLeaves,positionAt:projectedPosition});
}
export function restoreMaintenanceRooms(checkpoint,build) {
  if(rooms.size||roomAliases.size||sessions.size||pendingLeaves.size||deletedRooms.size||maintenanceRestore)throw Error('ROOM_RESTORE_CONFLICT');
  const next=prepareRoomRestore(checkpoint,{build});
  // All validation is complete before any live map is mutated.
  for(const [id,room] of next.rooms)rooms.set(id,room);
  for(const [alias,id] of next.aliases)roomAliases.set(alias,id);
  for(const [id,session] of next.sessions)sessions.set(id,session);
  maintenanceRestore={generation:next.generation,build,playbackPending:process.env.WATCHFUSION_ROOM_PLAYBACK==='1'&&process.env.WATCHFUSION_ROOM_COORDINATE==='1',resume:next.resume,expected:new Map(next.resume.map(r=>[r.roomId,{room:rooms.get(r.roomId),link:r.expectedLink}]))};
  return {generation:next.generation,resume:next.resume};
}
export function announceMaintenanceRoomUpdate(roomId,generation,build) {
  const entry=maintenanceRestore?.expected.get(roomId),room=rooms.get(roomId);
  if(!entry||entry.room!==room||maintenanceRestore.generation!==generation||maintenanceRestore.build!==build)throw Error('ROOM_UPDATE_SCOPE_MISMATCH');
  if(entry.link && room.linkedSourceId!==entry.link)throw Error('ROOM_UPDATE_LINK_NOT_RESTORED');
  // Future coordinator must also prove actual publisher and member readiness before calling.
  publishRoomUpdate(room,generation,build);maintenanceRestore.expected.delete(roomId);broadcastState(room);
}

export function beginMaintenanceRoomUpdates(generation,build){
  if(!maintenanceRestore||maintenanceUpdates||maintenanceRestore.generation!==generation||maintenanceRestore.build!==build)throw Error('ROOM_UPDATE_START_SCOPE');
  const records=[...maintenanceRestore.expected.values()];
  maintenanceUpdates=createRoomUpdateCoordinator({generation,build,records,lookup:id=>rooms.get(id)});
  for(const {room} of records)announceMaintenanceRoomUpdate(room.id,generation,build);
}
export function acknowledgeMaintenanceRoom(roomId,memberId,body,hostReclaimed){return maintenanceUpdates?.acknowledge(roomId,memberId,body,Date.now(),hostReclaimed)===true;}
export function maintenanceUpdateStatus(sourceReady){return maintenanceUpdates?.status(sourceReady)??null;}
export function maintenancePlaybackPending(){return maintenanceRestore?.playbackPending===true;}
export function maintenancePlaybackRecords(){
  if(!maintenancePlaybackPending()||!maintenanceUpdates)throw Error('ROOM_PLAYBACK_RECOVERY_NOT_SELECTED');
  return maintenanceRestore.resume.map(r=>({room:rooms.get(r.roomId),link:r.expectedLink,intent:r.playback}));
}
export function commitMaintenancePlayback(entries,at){
  if(!maintenancePlaybackPending()||entries.length!==maintenanceRestore.resume.length||!entries.every(e=>rooms.get(e.room.id)===e.room&&e.room.playback.paused&&Number.isFinite(e.position)))throw Error('ROOM_PLAYBACK_COMMIT_SCOPE');
  for(const e of entries)e.room.playback={...e.intent,position:e.position,updatedAt:at};
  maintenanceRestore.playbackPending=false;for(const e of entries)broadcastState(e.room);
}

export function pruneRooms() {
  const nowMs = now(), cutoff = nowMs - ROOM_TTL_MS;
  for (const [roomId, deletedAt] of deletedRooms) {
    if (deletedAt < nowMs - 120000) deletedRooms.delete(roomId);
  }
  for (const [roomId, room] of rooms) {
    let membersChanged = false;
    for (const [memberId, member] of room.members) {
      if (member.lastSeen < nowMs - MEMBER_STALE_MS) {
        cancelPendingLeave(room, memberId);
        room.members.delete(memberId);
        sessions.delete(memberId);
        membersChanged = true;
      }
    }
    if (room.hostId && !room.members.has(room.hostId)) {
      const fallback = room.members.values().next().value;
      room.hostId = fallback?.id || null;
      room.temporaryHost = !!room.hostId && room.ownerAccountId !== fallback?.accountId;
    }
    if (room.members.size === 0 && room.streams.size === 0 && room.lastActivity < cutoff) {
      rooms.delete(roomId);
      if (room.alias) roomAliases.delete(room.alias);
    } else if (membersChanged) {
      broadcastState(room);
    }
  }
}

export function appendChat(room, member, text) {
  const clean = String(text || '').trim();
  if (!clean || clean.length > MAX_CHAT_MESSAGE_CHARS) return false;
  room.messages.push({ id: id(), memberId: member.id, name: member.name, text: clean, at: now() });
  pruneMessageHistory(room);
  return true;
}

function removeMessage(room, index = 0) {
  const [removed] = room.messages.splice(index, 1);
  if (removed?.attachment?.id) room.attachments.delete(removed.attachment.id);
  return removed;
}

function pruneMessageHistory(room) {
  while (room.messages.length > MAX_MESSAGES) removeMessage(room);
  let historyChars = room.messages.reduce((total, message) => total + message.text.length, 0);
  while (historyChars > MAX_CHAT_HISTORY_CHARS && room.messages.length > 1) {
    historyChars -= removeMessage(room).text.length;
  }
  let imageBytes = [...room.attachments.values()].reduce((total, attachment) => total + attachment.size, 0);
  while (imageBytes > MAX_ROOM_IMAGE_BYTES && room.messages.length > 1) {
    const index = room.messages.findIndex(message => message.attachment);
    if (index < 0) break;
    imageBytes -= removeMessage(room, index).attachment.size;
  }
}

export function appendImageChat(room, member, { bytes, name, type }) {
  if (!Buffer.isBuffer(bytes) || !bytes.length || bytes.length > MAX_CHAT_IMAGE_BYTES) return null;
  const attachment = { id: id(), bytes, name, type, size: bytes.length };
  room.attachments.set(attachment.id, attachment);
  room.messages.push({ id: id(), memberId: member.id, name: member.name, text: '', attachment, at: now() });
  pruneMessageHistory(room);
  return attachment;
}

export function getRoomAttachment(room, attachmentId) {
  return room.attachments.get(String(attachmentId || '')) || null;
}
