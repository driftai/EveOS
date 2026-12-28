// Behavioural contracts for WatchFusion server route lines the DEX usefulness
// sample showed no existing check would notice if removed.
import test from 'node:test';
import assert from 'node:assert/strict';
import { Readable } from 'node:stream';

import { handleRoomRoute } from '../tools/WatchFusion/src/server/room-routes.js';
import { handleRoomImageRoute } from '../tools/WatchFusion/src/server/room-image-routes.js';
import { createRoom, deleteRoom } from '../tools/WatchFusion/src/server/room-store.js';

function response() {
  return {
    writeHead(code, headers) { this.status = code; this.headers = headers; },
    end(body) { this.raw = body; try { this.body = JSON.parse(body); } catch { this.body = body; } }
  };
}

async function request(path, method = 'GET') {
  const url = new URL('http://localhost' + path);
  const req = Object.assign(Readable.from([]), { method, headers: {} });
  const res = response();
  await handleRoomRoute(req, res, url, url.pathname.split('/').filter(Boolean));
  return res;
}

test('GET on a room returns its public state and join code', async () => {
  const { room } = createRoom('GAPCONTRACT01');
  try {
    const res = await request('/api/rooms/' + room.id);
    assert.equal(res.status, 200);
    assert.equal(res.body.ok, true);
    assert.equal(res.body.roomId, room.id);
    assert.equal(res.body.joinCode, room.alias || room.id);
    assert.equal(typeof res.body.state, 'object');
  } finally {
    deleteRoom(room.id, room);
  }
});

test('the image route ignores requests that are not for attachments', async () => {
  const req = Object.assign(Readable.from([]), { method: 'GET', headers: {} });
  const res = response();
  assert.equal(await handleRoomImageRoute(req, res, ['api', 'rooms', 'room1', 'state'], {}, null), false);
  assert.equal(res.status, undefined);
  const other = response();
  const handled = await handleRoomImageRoute(Object.assign(Readable.from([]), { method: 'DELETE', headers: {} }), other,
    ['api', 'rooms', 'room1', 'attachments', 'abc'], {}, null);
  assert.notEqual(handled, false);
  assert.equal(other.status, 405);
});
