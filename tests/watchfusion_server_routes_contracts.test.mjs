import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import { Readable } from 'node:stream';
import { EventEmitter } from 'node:events';
import https from 'node:https';
import dns from 'node:dns/promises';

import {
  safeRoomId,
  safeRoomAlias,
  clampName,
  createRoom,
  deleteRoom,
  broadcast,
  joinMember,
  projectedPosition,
  publicState,
  leaveMember,
  scheduleLeaveMember,
  cancelPendingLeave,
} from '../tools/WatchFusion/src/server/room-store.js';
import {
  captureRoomState,
  validateCheckpoint,
  sealRoomState,
  openRoomState,
  prepareRoomRestore,
  publishRoomUpdate,
  roomUpdateNotice,
} from '../tools/WatchFusion/src/server/room-continuity.js';
import {
  sanitizeFullscreen,
  sanitizeHostRecovery,
  sanitizeSensor,
  sanitizeMemberPrecision,
  sanitizeDecoderRecovery,
  collectRecoveryEvents,
  recoveryHistory,
  noteRejection,
  roster,
} from '../tools/WatchFusion/src/server/presentation-report-schema.js';
import {
  presentationScope,
  observeLinkedPlayout,
  handlePresentation,
} from '../tools/WatchFusion/src/server/presentation-routes.js';
import { isM3u8Response, rewriteM3u8 } from '../tools/WatchFusion/src/server/media-routes.js';
import {
  addonProxyTimeoutMs,
  isAllowedAddonApiTarget,
  handleNuvioAddonProxy,
} from '../tools/WatchFusion/src/server/nuvio-proxy.js';
import { nuvioMediaProvider } from '../tools/WatchFusion/src/server/nuvio-media-provider.js';
import { handleSystemRoute } from '../tools/WatchFusion/src/server/system-routes.js';

function fakeRes() {
  return {
    status: 0,
    headers: {},
    body: '',
    headersSent: false,
    writableEnded: false,
    writeHead(status, headers = {}) {
      this.status = status;
      this.headers = headers;
      this.headersSent = true;
    },
    end(payload = '') {
      this.body = String(payload || '');
      this.writableEnded = true;
    },
  };
}

function fakeReq(method, bodyObj = null, extra = {}) {
  const payload = bodyObj === null ? '' : JSON.stringify(bodyObj);
  const req = Readable.from(payload ? [Buffer.from(payload)] : []);
  req.method = method;
  req.headers = { host: '127.0.0.1:9087', ...(extra.headers || {}) };
  req.socket = extra.socket || { remoteAddress: '127.0.0.1' };
  return req;
}

test('room events reach the joined socket only until it disconnects', async t => {
  const previous = globalThis.watchPartyRealtime;
  t.after(() => {
    if (previous === undefined) delete globalThis.watchPartyRealtime;
    else globalThis.watchPartyRealtime = previous;
  });
  const { attachRealtime } = await import('../tools/WatchFusion/src/server/realtime.js');
  const { room } = createRoom('EVENTS');
  t.after(() => deleteRoom(room.id, room));
  const { session } = joinMember(room, { name: 'Guest', accountId: 'fixture' });
  const heartbeat = t.mock.method(globalThis, 'setInterval', () => ({ unref() {} }));
  const sockets = attachRealtime(new EventEmitter());
  heartbeat.mock.restore();
  t.after(() => sockets.close());
  const received = [];
  const socket = Object.assign(new EventEmitter(), { readyState: 1, send: raw => received.push(JSON.parse(raw)) });
  t.after(() => socket.emit('close'));
  sockets.emit('connection', socket);
  socket.emit('message', JSON.stringify({ type: 'join', roomId: room.id, memberId: session.memberId }));
  assert.equal(received.shift().type, 'state');
  const event = { type: 'chat', text: 'hello' };
  broadcast(room, event);
  socket.emit('close');
  broadcast(room, { type: 'chat', text: 'late' });
  assert.deepEqual(received, [event]);
});

test('an addon timeout ends the upstream request and reports one gateway timeout', async t => {
  t.mock.method(dns, 'lookup', async () => [{ address: '93.184.216.34', family: 4 }]);
  const upstream = new EventEmitter();
  upstream.end = () => {};
  upstream.destroy = error => upstream.emit('error', error);
  const request = t.mock.method(https, 'request', () => upstream);
  const res = fakeRes();
  const end = t.mock.method(res, 'end');
  await handleNuvioAddonProxy(fakeReq('GET'), res, 'https://slow-addon.invalid/manifest.json');
  assert.equal(request.mock.calls[0].arguments[1].timeout, 4000);
  upstream.emit('timeout');
  assert.equal(res.status, 504);
  assert.equal(JSON.parse(res.body).error, 'Addon API proxy timeout');
  upstream.emit('error', new Error('late failure'));
  assert.equal(end.mock.callCount(), 1);
});

test('WatchFusion room-store validates IDs, manages joins/host handover, projects playback, and cancels pending leaves', () => {
  assert.equal(safeRoomId('abc_12'), 'ABC_12');
  assert.equal(safeRoomId('x'), null);
  assert.equal(safeRoomAlias('4242'), '4242');
  assert.equal(safeRoomAlias('abc'), null);
  assert.equal(clampName('  <Alice>  '), 'Alice');
  assert.equal(clampName(''), 'Guest');

  const idTag = `WF_${crypto.randomBytes(4).toString('hex').toUpperCase()}`;
  const aliasTag = String(Math.floor(100000 + Math.random() * 800000));
  const created = createRoom(idTag, aliasTag);
  assert.ok(created.room);
  assert.match(createRoom(idTag, null).error, /already in use/);
  assert.match(createRoom(`${idTag}2`, aliasTag).error, /already in use/);

  const room = created.room;
  const j1 = joinMember(room, { accountId: 'acct_owner_0001', name: 'Owner' });
  const j2 = joinMember(room, { accountId: 'acct_guest_0002', name: 'Viewer' });
  assert.equal(j1.session.isOwner, true);
  assert.equal(j2.session.isOwner, false);
  assert.equal(room.hostId, j1.session.memberId);
  assert.match(
    joinMember(room, { requestedMemberId: j1.session.memberId, accountId: 'acct_other_9999', name: 'Spoof' }).error,
    /mismatch/
  );

  room.playback = { paused: false, ended: false, position: 10, rate: 1.5, volume: 80, muted: false, updatedAt: 1000 };
  assert.equal(projectedPosition(room, 3000), 13);
  const pub = publicState(room);
  assert.equal(pub.roomId, room.id);
  assert.equal(pub.members.length, 2);

  assert.equal(scheduleLeaveMember(room, j2.session.memberId, 5000), true);
  assert.equal(cancelPendingLeave(room, j2.session.memberId), true);
  assert.equal(cancelPendingLeave(room, j2.session.memberId), false);

  leaveMember(room, j1.session.memberId);
  assert.equal(room.hostId, j2.session.memberId);
  assert.equal(room.temporaryHost, true);
  leaveMember(room, j2.session.memberId);
});

test('WatchFusion room-continuity captures, validates, seals/opens AES-GCM checkpoints, and prepares restore', () => {
  const now = Date.now();
  const hostId = crypto.randomUUID();
  const publicId = crypto.randomUUID();
  const msgId = crypto.randomUUID();
  const attId = crypto.randomUUID();
  const pngBytes = Buffer.from([137, 80, 78, 71, 1, 2, 3, 4]);
  const room = {
    id: 'CONT_ROOM_1',
    alias: '7771',
    createdAt: now - 5000,
    lastActivity: now - 1000,
    hostId,
    ownerAccountId: 'acct_cont_0001',
    ownerMemberId: hostId,
    temporaryHost: false,
    revision: 3,
    source: { type: 'youtube', videoId: 'dQw4w9WgXcQ', originalUrl: 'https://youtu.be/dQw4w9WgXcQ' },
    playback: { paused: false, ended: false, position: 25, rate: 1, volume: 90, muted: false, updatedAt: now - 1000 },
    members: new Map([[hostId, { id: hostId, publicId, accountId: 'acct_cont_0001', name: 'Host', joinedAt: now - 5000, lastSeen: now }]]),
    messages: [{ id: msgId, memberId: hostId, name: 'Host', text: 'hi', attachment: { id: attId }, at: now - 500 }],
    attachments: new Map([[attId, { id: attId, name: 'a.png', type: 'image/png', size: pngBytes.length, bytes: pngBytes }]]),
    streams: new Set(),
  };

  const cp = captureRoomState({
    rooms: new Map([[room.id, room]]),
    pendingLeaves: new Map(),
    positionAt: () => 26.5,
    at: now,
  });
  assert.equal(validateCheckpoint(cp, now).rooms[0].playback.position, 26.5);

  const key = crypto.randomBytes(32);
  const sealed = sealRoomState(cp, key, now);
  const opened = openRoomState(sealed, key, now);
  assert.equal(opened.generation, cp.generation);

  const tampered = Buffer.from(sealed);
  tampered[tampered.length - 1] ^= 0xff;
  assert.throws(() => openRoomState(tampered, key, now), /ROOM_CHECKPOINT_AUTHENTICATION/);
  assert.throws(() => openRoomState(sealed, crypto.randomBytes(32), now), /ROOM_CHECKPOINT_AUTHENTICATION/);

  const restored = prepareRoomRestore(opened, { now, build: 'wf-rc-test1' });
  const rRoom = restored.rooms.get('CONT_ROOM_1');
  assert.equal(rRoom.playback.paused, true);
  assert.equal(rRoom.revision, 4);
  assert.equal(rRoom.messages[0].attachment.bytes.equals(pngBytes), true);

  publishRoomUpdate(rRoom, cp.generation, 'wf-rc-test1', now);
  assert.equal(roomUpdateNotice(rRoom, now + 100).build, 'wf-rc-test1');
  assert.equal(roomUpdateNotice(rRoom, now + 11 * 60 * 1000), null);
});

test('WatchFusion presentation-report-schema and presentation-routes sanitize telemetry and handle calibration', async () => {
  assert.equal(sanitizeFullscreen({ mode: 'wf-viewport', total: 100, dropped: 120 }).dropped, null);
  assert.equal(sanitizeFullscreen({ mode: 'bad-mode' }), null);
  assert.equal(sanitizeHostRecovery({ outcome: 'ok', stage: 'verify', attempts: 2, linkedSource: { outcome: 'locked' } }).linkedSource.outcome, 'locked');
  assert.equal(sanitizeSensor({ domain: 'video-frame', clockState: 'bounded', timelineState: 'advancing', audibleOutput: 'player', heldMs: 10 }).domain, 'video-frame');
  assert.equal(sanitizeMemberPrecision({ reason: 'steady', medianMs: 12, active: true }).active, true);
  assert.equal(sanitizeDecoderRecovery({ outcome: 'recovered', steps: 1, stallSteps: 2 }).steps, 1);

  const now = Date.now();
  const host = { id: 'h1', publicId: 'pub-h1', name: 'Alice https://evil.test/x', lastSeen: now };
  const viewer = { id: 'v1', publicId: 'pub-v1', name: 'Bob', lastSeen: now };
  const room = {
    id: 'PRES_1',
    hostId: 'h1',
    linkedSourceId: null,
    source: { type: 'youtube', videoId: 'dQw4w9WgXcQ', originalUrl: null },
    playback: { paused: false, ended: false, position: 10, rate: 1, volume: 100, muted: false, updatedAt: now - 500 },
    members: new Map([['h1', host], ['v1', viewer]]),
  };

  const ack = collectRecoveryEvents(room, host, [{ id: '12345678-aaaa', kind: 'reload-issued', ageMs: 50, segment: 1, step: 1, errorMs: 20 }], now);
  assert.deepEqual(ack, ['12345678-aaaa']);
  assert.match(recoveryHistory(room, now)[0].device, /\[link\]/);

  const entry = presentationScope(room);
  noteRejection(entry, 'clock-skew');
  assert.equal(roster(entry, room, now).rejections['clock-skew'], 1);

  // GET rejected 405; wrong epoch rejected 409; skewed clock rejected 400.
  const res405 = fakeRes();
  await handlePresentation(fakeReq('GET'), res405, room, host, now);
  assert.equal(res405.status, 405);

  const res409 = fakeRes();
  await handlePresentation(fakeReq('POST', { epoch: 999 }), res409, room, host, now);
  assert.equal(res409.status, 409);

  const resSkew = fakeRes();
  await handlePresentation(fakeReq('POST', {
    epoch: entry.epoch,
    report: { outputSession: 'sess-12345', mode: 'youtube', sampledAt: now - 9000, rate: 1, positionMs: 10000, roomPositionMs: 10000 },
  }), resSkew, room, host, now);
  assert.equal(resSkew.status, 400);

  // Valid host & viewer reports + host proposal + viewer dismiss.
  const seg = entry.playout.transport(room.playback);
  for (const [m, outSess] of [[host, 'sess-host-01'], [viewer, 'sess-view-01']]) {
    const r = fakeRes();
    await handlePresentation(fakeReq('POST', {
      epoch: entry.epoch,
      segment: seg,
      diagnostics: true,
      trace: true,
      report: {
        outputSession: outSess,
        mode: 'youtube',
        sampledAt: now - 20,
        rate: 1,
        positionMs: 10500,
        roomPositionMs: 10500,
        ready: true,
        playing: true,
        follows: true,
        rttMs: 20,
      },
    }), r, room, m, now);
    assert.equal(r.status, 200);
    const body = JSON.parse(r.body);
    assert.ok(Array.isArray(body.peers));
    assert.ok(Array.isArray(body.recoveryHistory));
  }

  // Non-host proposal forbidden; host proposal accepted.
  const res403 = fakeRes();
  await handlePresentation(fakeReq('POST', {
    epoch: entry.epoch,
    proposal: { id: 'prop-123456', target: 'pub-v1', outputSession: 'sess-view-01', adjustmentMs: 40, observedMs: 42, uncertaintyMs: 10 },
  }), res403, room, viewer, now);
  assert.equal(res403.status, 403);

  const resProp = fakeRes();
  await handlePresentation(fakeReq('POST', {
    epoch: entry.epoch,
    proposal: { id: 'prop-123456', target: 'pub-v1', outputSession: 'sess-view-01', adjustmentMs: 40, observedMs: 42, uncertaintyMs: 10 },
  }), resProp, room, host, now);
  assert.equal(resProp.status, 200);

  // Linked playout observation bumps scope when linkedSourceId changes.
  room.linkedSourceId = 'lnk-abc';
  observeLinkedPlayout(room, { sampledAt: now, positionMs: 10500, ready: true, playing: true, uncertaintyMs: 10, tabMuted: true }, now);
  assert.ok(presentationScope(room).epoch > entry.epoch);
});

test('WatchFusion media-routes, nuvio-proxy, nuvio-media-provider, and system-routes enforce transport contracts', async () => {
  assert.equal(isM3u8Response('https://cdn.example/master.m3u8', ''), true);
  assert.equal(isM3u8Response('https://cdn.example/video.mp4', 'application/vnd.apple.mpegurl'), true);
  assert.equal(isM3u8Response('https://cdn.example/video.mp4', 'video/mp4'), false);

  const rewritten = rewriteM3u8(
    '#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="keys/k.bin"\nseg1.ts\n',
    'https://cdn.example/hls/index.m3u8',
    'https://ref.example/'
  );
  assert.match(rewritten, /URI="\/api\/media\/stream\?url=https%3A%2F%2Fcdn\.example%2Fhls%2Fkeys%2Fk\.bin&referer=https%3A%2F%2Fref\.example%2F"/);
  assert.match(rewritten, /\/api\/media\/stream\?url=https%3A%2F%2Fcdn\.example%2Fhls%2Fseg1\.ts/);

  assert.equal(addonProxyTimeoutMs('https://addon.example/manifest.json'), 4000);
  assert.equal(addonProxyTimeoutMs('https://addon.example/meta/movie/tt1.json'), 5000);
  assert.equal(addonProxyTimeoutMs('https://addon.example/catalog/movie/top.json'), 8000);
  assert.equal(addonProxyTimeoutMs('https://addon.example/subtitles/movie/tt1.json'), 8000);
  assert.equal(addonProxyTimeoutMs('https://addon.example/stream/movie/tt1.json'), 12000);
  assert.equal(addonProxyTimeoutMs('https://addon.example/other'), 10000);

  assert.equal(await isAllowedAddonApiTarget('http://addon.example/manifest.json'), false);
  assert.equal(await isAllowedAddonApiTarget('https://addon.example/evil'), false);
  assert.equal(await isAllowedAddonApiTarget('https://127.0.0.1/manifest.json'), false);

  const res502 = fakeRes();
  await handleNuvioAddonProxy(fakeReq('GET'), res502, 'https://addon.example/manifest.json', 4);
  assert.equal(res502.status, 502);
  const res403 = fakeRes();
  await handleNuvioAddonProxy(fakeReq('GET'), res403, 'http://127.0.0.1/manifest.json', 0);
  assert.equal(res403.status, 403);

  assert.equal(nuvioMediaProvider.supports('nuvio://movie/1'), true);
  assert.equal(nuvioMediaProvider.supports('stremio://addon'), true);
  assert.equal(nuvioMediaProvider.supports('tt1234567'), true);
  assert.equal(nuvioMediaProvider.supports({ kind: 'nuvio' }), true);
  assert.equal(nuvioMediaProvider.supports('https://example.com/a.mp4'), false);
  const resolved = await nuvioMediaProvider.resolve('tt1234567');
  assert.equal(resolved.ok, true);
  assert.equal(resolved.results[0].provider, 'nuvio');

  const healthRes = fakeRes();
  assert.equal(handleSystemRoute(fakeReq('GET'), healthRes, ['api', 'health']), true);
  assert.equal(healthRes.status, 200);
  assert.equal(JSON.parse(healthRes.body).app, 'WatchFusion');

  const netLocalRes = fakeRes();
  assert.equal(handleSystemRoute(fakeReq('GET'), netLocalRes, ['api', 'network-info']), true);
  assert.equal(netLocalRes.status, 200);
  assert.equal(JSON.parse(netLocalRes.body).ok, true);

  const netRemoteRes = fakeRes();
  handleSystemRoute(fakeReq('GET', null, { socket: { remoteAddress: '203.0.113.5' }, headers: { host: 'example.com' } }), netRemoteRes, ['api', 'network-info']);
  assert.equal(netRemoteRes.status, 403);
});
