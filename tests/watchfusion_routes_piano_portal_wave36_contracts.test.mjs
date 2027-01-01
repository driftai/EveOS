import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { Readable } from 'node:stream';
import { pathToFileURL } from 'node:url';

import { getRoom } from '../tools/WatchFusion/src/server/room-store.js';
import { handleRoomImageRoute } from '../tools/WatchFusion/src/server/room-image-routes.js';
import { handleMediaRoute, isM3u8Response, rewriteM3u8 } from '../tools/WatchFusion/src/server/media-routes.js';

function makeReq(method, urlPath, headers = {}, body = null, remoteAddress = '127.0.0.1') {
  const chunks = body === null ? [] : [Buffer.isBuffer(body) ? body : Buffer.from(body)];
  const stream = Readable.from(chunks);
  stream.method = method;
  stream.url = urlPath;
  stream.headers = { host: '127.0.0.1:4123', ...headers };
  stream.socket = { remoteAddress };
  return stream;
}

function makeRes() {
  const res = { status: 0, headers: {}, body: Buffer.alloc(0), headersSent: false };
  res.writeHead = (code, hdrs = {}) => {
    res.status = code;
    res.headersSent = true;
    for (const [k, v] of Object.entries(hdrs)) res.headers[k.toLowerCase()] = v;
  };
  res.end = (chunk) => {
    if (chunk !== undefined) res.body = Buffer.isBuffer(chunk) ? chunk : Buffer.from(String(chunk));
  };
  res.json = () => JSON.parse(res.body.toString('utf8'));
  return res;
}

const PNG_BYTES = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 1]);
const JPG_BYTES = Buffer.from([0xff, 0xd8, 0xff, 0xe0, 0, 1]);
const GIF_BYTES = Buffer.from('GIF89a\x01\x00\x01\x00', 'ascii');
const WEBP_BYTES = Buffer.from('RIFF\x0c\x00\x00\x00WEBP', 'ascii');

test('WatchFusion room-image-routes validates uploads, local paths, downloads, and clipboard gates', async (t) => {
  const room = getRoom('W36IMG');
  room.hostId = 'host-1';
  const member = { id: 'host-1', name: 'Host' };
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'wf-img-w36-'));
  t.after(() => fs.rmSync(tmpDir, { recursive: true, force: true }));

  assert.equal(await handleRoomImageRoute(makeReq('GET', '/'), makeRes(), ['', 'api', 'rooms', 'other'], room, member), false);

  let res = makeRes();
  await handleRoomImageRoute(makeReq('POST', '/api/rooms/W36IMG/attachments', { 'content-type': 'text/plain' }, 'hi'), res, ['', 'api', 'rooms', 'attachments'], room, member);
  assert.equal(res.status, 415);

  res = makeRes();
  await handleRoomImageRoute(makeReq('POST', '/api/rooms/W36IMG/attachments', { 'content-type': 'image/png' }, JPG_BYTES), res, ['', 'api', 'rooms', 'attachments'], room, member);
  assert.equal(res.status, 415);

  let pngId = null;
  for (const [type, bytes, name] of [
    ['image/png', PNG_BYTES, 'bad%E0%A4%A/name\x07.png'],
    ['image/jpeg', JPG_BYTES, ''],
    ['image/gif', GIF_BYTES, 'anim.gif'],
    ['image/webp', WEBP_BYTES, 'pic.webp'],
  ]) {
    res = makeRes();
    await handleRoomImageRoute(
      makeReq('POST', '/api/rooms/W36IMG/attachments', { 'content-type': type, 'x-file-name': name }, bytes),
      res, ['', 'api', 'rooms', 'attachments'], room, member,
    );
    assert.equal(res.status, 201);
    if (type === 'image/png') pngId = res.json().attachmentId;
  }

  res = makeRes();
  await handleRoomImageRoute(makeReq('GET', `/api/rooms/W36IMG/attachments/${pngId}`), res, ['', 'api', 'rooms', 'attachments', pngId], room, member);
  assert.equal(res.status, 200);
  assert.equal(res.headers['x-content-type-options'], 'nosniff');
  assert.deepEqual(res.body, PNG_BYTES);

  res = makeRes();
  await handleRoomImageRoute(makeReq('HEAD', `/api/rooms/W36IMG/attachments/${pngId}`), res, ['', 'api', 'rooms', 'attachments', pngId], room, member);
  assert.equal(res.status, 200);
  assert.equal(res.body.length, 0);

  res = makeRes();
  await handleRoomImageRoute(makeReq('GET', '/api/rooms/W36IMG/attachments/missing'), res, ['', 'api', 'rooms', 'attachments', 'missing'], room, member);
  assert.equal(res.status, 404);

  res = makeRes();
  await handleRoomImageRoute(makeReq('DELETE', `/api/rooms/W36IMG/attachments/${pngId}`), res, ['', 'api', 'rooms', 'attachments', pngId], room, member);
  assert.equal(res.status, 405);

  res = makeRes();
  await handleRoomImageRoute(
    makeReq('POST', '/api/rooms/W36IMG/attachments/path', {}, JSON.stringify({ path: 'C:\\a.png' }), '198.51.100.2'),
    res, ['', 'api', 'rooms', 'attachments', 'path'], room, member,
  );
  assert.equal(res.status, 403);

  for (const badPath of ['', 'relative.png', '\\\\server\\share\\x.png', 'file://not valid%%%']) {
    res = makeRes();
    await handleRoomImageRoute(
      makeReq('POST', '/api/rooms/W36IMG/attachments/path', {}, JSON.stringify({ path: badPath })),
      res, ['', 'api', 'rooms', 'attachments', 'path'], room, member,
    );
    assert.equal(res.status, 400);
  }

  res = makeRes();
  await handleRoomImageRoute(makeReq('POST', '/api/rooms/W36IMG/attachments/path', {}, JSON.stringify({ path: tmpDir })), res, ['', 'api', 'rooms', 'attachments', 'path'], room, member);
  assert.equal(res.status, 400);

  const badFile = path.join(tmpDir, 'bad.bin');
  fs.writeFileSync(badFile, 'not-an-image');
  res = makeRes();
  await handleRoomImageRoute(makeReq('POST', '/api/rooms/W36IMG/attachments/path', {}, JSON.stringify({ path: badFile })), res, ['', 'api', 'rooms', 'attachments', 'path'], room, member);
  assert.equal(res.status, 415);

  res = makeRes();
  await handleRoomImageRoute(makeReq('POST', '/api/rooms/W36IMG/attachments/path', {}, JSON.stringify({ path: path.join(tmpDir, 'nope.png') })), res, ['', 'api', 'rooms', 'attachments', 'path'], room, member);
  assert.equal(res.status, 404);

  const goodFile = path.join(tmpDir, 'local.png');
  fs.writeFileSync(goodFile, PNG_BYTES);
  res = makeRes();
  await handleRoomImageRoute(makeReq('POST', '/api/rooms/W36IMG/attachments/path', {}, JSON.stringify({ path: pathToFileURL(goodFile).href })), res, ['', 'api', 'rooms', 'attachments', 'path'], room, member);
  assert.equal(res.status, 201);

  for (const [hdrs, ip] of [
    [{ 'cf-ray': 'abc' }, '127.0.0.1'],
    [{ host: 'evil.example' }, '127.0.0.1'],
    [{ origin: 'https://evil.example' }, '127.0.0.1'],
    [{ origin: 'not a url' }, '127.0.0.1'],
    [{}, '198.51.100.2'],
  ]) {
    res = makeRes();
    await handleRoomImageRoute(makeReq('POST', `/api/rooms/W36IMG/attachments/${pngId}/copy-local`, hdrs, null, ip), res, ['', 'api', 'rooms', 'attachments', pngId, 'copy-local'], room, member);
    assert.equal(res.status, 403);
  }
  res = makeRes();
  await handleRoomImageRoute(makeReq('POST', '/api/rooms/W36IMG/attachments/missing/copy-local', { origin: 'null' }), res, ['', 'api', 'rooms', 'attachments', 'missing', 'copy-local'], room, member);
  assert.equal(res.status, 404);
});

test('WatchFusion media-routes rewrites HLS manifests and enforces stream/resolve boundaries', async () => {
  assert.equal(isM3u8Response('https://cdn.example/master.m3u8'), true);
  assert.equal(isM3u8Response('https://cdn.example/play', 'application/vnd.apple.mpegurl'), true);
  assert.equal(isM3u8Response('not a url', 'video/mp4'), false);

  const rewritten = rewriteM3u8(
    '#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="key.bin"\n#EXT-X-MAP:URI=\'data:ignored\'\nseg1.ts\n\n',
    'https://cdn.example/hls/master.m3u8',
    'https://ref.example/',
  );
  assert.match(rewritten, /URI="\/api\/media\/stream\?url=https%3A%2F%2Fcdn\.example%2Fhls%2Fkey\.bin&referer=https%3A%2F%2Fref\.example%2F"/);
  assert.match(rewritten, /URI='data:ignored'/);
  assert.match(rewritten, /\n\/api\/media\/stream\?url=https%3A%2F%2Fcdn\.example%2Fhls%2Fseg1\.ts&referer=https%3A%2F%2Fref\.example%2F\n/);

  assert.equal(await handleMediaRoute(makeReq('GET', '/api/other'), makeRes(), ['api', 'other']), false);

  let res = makeRes();
  await handleMediaRoute(makeReq('GET', '/api/media/unknown'), res, ['api', 'media', 'unknown']);
  assert.equal(res.status, 404);

  res = makeRes();
  await handleMediaRoute(makeReq('GET', '/api/media/stream'), res, ['api', 'media', 'stream']);
  assert.equal(res.status, 400);

  res = makeRes();
  await handleMediaRoute(makeReq('GET', '/api/media/stream?url=http%3A%2F%2F127.0.0.1%2Fsecret.m3u8'), res, ['api', 'media', 'stream']);
  assert.equal(res.status, 400);

  res = makeRes();
  await handleMediaRoute(makeReq('POST', '/api/media/resolve', {}, JSON.stringify({ roomId: 'NOPE99', url: 'http://93.184.216.34/a.m3u8' })), res, ['api', 'media', 'resolve']);
  assert.equal(res.status, 404);
  assert.equal(res.json().code, 'ROOM_NOT_FOUND');

  const room = getRoom('W36MED');
  room.hostId = 'host-m';
  room.members.set('host-m', { id: 'host-m', name: 'Host' });
  room.members.set('guest-m', { id: 'guest-m', name: 'Guest' });

  res = makeRes();
  await handleMediaRoute(makeReq('POST', '/api/media/resolve', { 'x-member-id': 'guest-m' }, JSON.stringify({ roomId: 'W36MED', url: 'http://93.184.216.34/a.m3u8' })), res, ['api', 'media', 'resolve']);
  assert.equal(res.status, 403);
  assert.equal(res.json().code, 'HOST_REQUIRED');

  res = makeRes();
  await handleMediaRoute(makeReq('POST', '/api/media/resolve', { 'x-member-id': 'host-m' }, JSON.stringify({ roomId: 'W36MED', url: 'javascript:alert(1)' })), res, ['api', 'media', 'resolve']);
  assert.equal(res.status, 400);
  assert.equal(res.json().code, 'RESOLVE_FAILED');

  res = makeRes();
  await handleMediaRoute(makeReq('POST', '/api/media/resolve', { 'x-member-id': 'host-m' }, JSON.stringify({ roomId: 'W36MED', url: 'http://93.184.216.34/playlist.m3u8' })), res, ['api', 'media', 'resolve']);
  assert.equal(res.status, 200);
  assert.equal(res.json().provider, 'direct-media');
  assert.equal(res.json().results[0].type, 'hls');

  res = makeRes();
  await handleMediaRoute(makeReq('POST', '/api/media/resolve', {}, JSON.stringify({ url: 'http://93.184.216.34/clip.mp4' })), res, ['api', 'media', 'resolve']);
  assert.equal(res.status, 200);
  assert.equal(res.json().results[0].type, 'file');
});

function makeDomNode(tag = 'div') {
  const classes = new Set(), attrs = new Map(), listeners = new Map();
  const node = {
    tagName: tag.toUpperCase(), dataset: {}, style: {}, children: [], innerHTML: '', className: '',
    classList: {
      add: (c) => classes.add(c), remove: (c) => classes.delete(c), has: (c) => classes.has(c),
      toggle: (c, v) => { if (v === undefined) (classes.has(c) ? classes.delete(c) : classes.add(c)); else if (v) classes.add(c); else classes.delete(c); },
    },
    setAttribute: (k, v) => attrs.set(k, String(v)), getAttribute: (k) => attrs.get(k) ?? null,
    append: (...items) => node.children.push(...items),
    addEventListener: (ev, fn) => { if (!listeners.has(ev)) listeners.set(ev, []); listeners.get(ev).push(fn); },
    emit: (ev, payload = {}) => { const e = { preventDefault() {}, ...payload }; for (const fn of listeners.get(ev) || []) fn(e); },
    allNodes() { const out = []; for (const c of node.children) { out.push(c); if (c.allNodes) out.push(...c.allNodes()); } return out; },
    querySelector(sel) { const m = sel.match(/\[data-midi="(\d+)"\]/); return m ? node.allNodes().find((n) => n.dataset.midi === m[1]) || null : null; },
    querySelectorAll(sel) { return sel === '.preview-active' ? node.allNodes().filter((n) => n.classList.has('preview-active')) : []; },
  };
  return node;
}

test('Piano web controller drives LocalPianoOutput, PerformanceRecorder, 61/88 layout, and keyboard bindings', async (t) => {
  const prevWin = globalThis.window, prevDoc = globalThis.document, winListeners = new Map();
  globalThis.window = {
    addEventListener(ev, fn) { if (!winListeners.has(ev)) winListeners.set(ev, []); winListeners.get(ev).push(fn); },
    emit(ev, payload) { const e = { preventDefault() {}, ...payload }; for (const fn of winListeners.get(ev) || []) fn(e); },
  };
  globalThis.document = { activeElement: { tagName: 'BODY' }, createElement: (tag) => makeDomNode(tag) };
  t.after(() => { globalThis.window = prevWin; globalThis.document = prevDoc; });

  const pianoMod = await import('../tools/Piano-Auto-Player/web/piano.js');
  const soundCalls = [];
  const fakeSound = {
    unlock: () => { soundCalls.push('unlock'); return true; }, ensure: () => soundCalls.push('ensure'),
    setSound: (id) => soundCalls.push(`set:${id}`), prepare: () => Promise.resolve(true),
    label: () => 'Grand', isSampled: () => true, audioTime: () => 4.2,
    downMidi: (m, id) => soundCalls.push(`down:${m}:${id}`), upMidi: (id) => soundCalls.push(`up:${id}`),
    scheduleMidi: (m, id) => { soundCalls.push(`sched:${m}:${id}`); return true; }, allOff: () => soundCalls.push('allOff'),
  };

  const container = makeDomNode('div'), snapshots = [];
  const recorder = new pianoMod.PerformanceRecorder((snap) => snapshots.push(snap), fakeSound);
  pianoMod.renderPiano(container, recorder, '88');
  assert.equal(container.dataset.layout, '88');
  assert.equal(container.allNodes().filter((n) => n.tagName === 'BUTTON').length, 88);

  const output = new pianoMod.LocalPianoOutput(container, fakeSound);
  assert.equal(output.unlock(), true);
  output.setSound('acoustic_grand');
  assert.equal(await output.prepareSound(), true);
  assert.equal(output.soundLabel(), 'Grand');
  assert.equal(output.isSampled(), true);
  assert.equal(output.audioTime(), 4.2);
  output.downToken('1t'); output.upToken('1t');
  output.highlightToken('1'); output.unhighlightToken('1');
  assert.equal(output.scheduleToken('1', 's1', 1, 0.2), true);
  assert.equal(output.scheduleToken('~', 's2', 1, 0.2), false);
  output.downMidi(60); output.allOff();
  assert.equal(container.querySelector('[data-midi="60"]').getAttribute('aria-pressed'), 'false');

  recorder.setSound('grand'); recorder.unlock(); await recorder.prepareSound();
  recorder.start();
  recorder.noteDown('t', recorder.startedAt + 10); recorder.noteDown('t', recorder.startedAt + 15);
  recorder.noteUp('t', recorder.startedAt + 50);
  const key60 = container.querySelector('[data-midi="60"]');
  key60.emit('pointerdown', { pointerId: 1 }); key60.emit('pointerup', { pointerId: 1 });
  const stopped = recorder.stop();
  assert.equal(stopped.recording, false);
  assert.equal(stopped.events.length, 2);

  pianoMod.bindPhysicalPiano(recorder, container, () => '88');
  recorder.start();
  globalThis.document.activeElement = { tagName: 'INPUT' };
  globalThis.window.emit('keydown', { key: '1', ctrlKey: true, code: 'Digit1' });
  assert.equal(recorder.downTimes.size, 0);
  globalThis.document.activeElement = { tagName: 'BODY' };
  globalThis.window.emit('keydown', { key: '1', ctrlKey: true, code: 'Digit1' });
  globalThis.window.emit('keyup', { key: '1', ctrlKey: true, code: 'Digit1' });
  assert.equal(recorder.stop().events[0].midi_notes[0], 21);

  recorder.load([{ key: '1', midi_notes: [36], at_ms: 0, duration_ms: 20 }]);
  assert.equal(recorder.snapshot().events.length, 1);
  recorder.clear();
  assert.equal(recorder.snapshot().events.length, 0);
});

test('World Portal createWorldPortal manages built-in Earth, custom worlds, metadata, and deletion fallbacks', async (t) => {
  const prevWin = globalThis.window;
  const prevStorage = globalThis.localStorage;
  const prevFetch = globalThis.fetch;
  const prevEvent = globalThis.CustomEvent;
  const prevIdbReq = globalThis.IDBRequest;
  const store = new Map();
  const idbRows = new Map();
  const events = [];
  class FakeIDBRequest {
    constructor(val) { this.result = val; queueMicrotask(() => this.onsuccess?.()); }
  }
  const fakeIndexedDB = {
    open() {
      const req = { result: null, onupgradeneeded: null, onsuccess: null, onerror: null };
      const db = {
        objectStoreNames: { contains: () => true },
        createObjectStore() {},
        close() {},
        transaction() {
          const tx = {
            oncomplete: null, onerror: null, onabort: null,
            abort() { this.onabort?.(); },
            objectStore: () => ({
              getAll: () => new FakeIDBRequest([...idbRows.values()]),
              put: (rec) => { idbRows.set(rec.id, rec); return new FakeIDBRequest(rec.id); },
              delete: (id) => { idbRows.delete(id); return new FakeIDBRequest(undefined); },
            }),
          };
          setImmediate(() => tx.oncomplete?.());
          return tx;
        },
      };
      req.result = db;
      queueMicrotask(() => { req.onupgradeneeded?.(); req.onsuccess?.(); });
      return req;
    },
  };
  globalThis.IDBRequest = FakeIDBRequest;
  globalThis.localStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
  };
  globalThis.CustomEvent = class CustomEvent {
    constructor(type, init = {}) { this.type = type; this.detail = init.detail; }
  };
  globalThis.window = {
    dispatchEvent: (ev) => events.push(ev),
    localStorage: globalThis.localStorage,
    indexedDB: fakeIndexedDB,
  };
  globalThis.fetch = async (url) => {
    if (String(url).includes('PROJECT-MANIFEST.json')) return { ok: true, json: async () => ({ name: 'World Portal' }) };
    if (String(url).includes('index.json')) return { ok: true, json: async () => ({ countries: [] }) };
    return { ok: false, status: 404, json: async () => ({}) };
  };
  t.after(() => {
    globalThis.window = prevWin;
    globalThis.localStorage = prevStorage;
    globalThis.fetch = prevFetch;
    globalThis.CustomEvent = prevEvent;
    globalThis.IDBRequest = prevIdbReq;
  });

  const { createWorldPortal } = await import('../tools/World-Book/tools/World-Portal/assets/js/world/world-portal.js');
  const state = { selectedContinentId: 'europe', selectedCountryCode: 'FR', zoom: 2 };
  const portal = createWorldPortal(state);
  await portal.initialize();

  assert.equal(portal.activeWorldId, 'earth');
  assert.equal(portal.getProjectManifest().name, 'World Portal');
  assert.equal(state.selectedContinentId, null);
  assert.ok(portal.getContinents().length > 0);
  const firstContinent = portal.getContinents()[0];
  assert.equal(portal.selectContinent(firstContinent.id).id, firstContinent.id);
  const countries = portal.getCountries(firstContinent.id);
  if (countries.length) assert.equal(portal.selectCountry(countries[0].code).code, countries[0].code);

  assert.throws(() => portal.renameActiveWorld('Terra'), /fixed/);
  assert.throws(() => portal.replaceActiveMetadata({}), /read-only/);
  await assert.rejects(() => portal.saveActiveWorld(), /built in/);
  await assert.rejects(() => portal.removeWorld('earth'), /cannot be removed/);
  await assert.rejects(() => portal.addWorld({ id: 'earth' }), /invalid/);

  await portal.addWorld({
    id: 'Aethel',
    name: 'Aethelgard',
    surface: { textureUrl: 'assets/aethel.png' },
    metadata: {
      continents: [{ id: 'north', name: 'North' }],
      countriesByContinent: { north: [{ code: 'NR', name: 'Nordia' }] },
      countryGeography: { NR: { polygons: [[[0, 0]]], rivers: [], lakes: [], stats: { area: 12 } } },
    },
  }, { persist: false, activate: true });

  assert.equal(portal.activeWorldId, 'aethel');
  assert.equal(portal.getWorlds().length, 2);
  await assert.rejects(() => portal.addWorld({ id: 'aethel' }), /already exists/);

  portal.renameActiveWorld('Aethelgard Prime');
  assert.equal(portal.getActiveWorld().name, 'Aethelgard Prime');
  assert.throws(() => portal.renameActiveWorld('   '), /cannot be empty/);
  portal.updateActiveViewState({ zoom: 5, selectedCountryCode: 'NR' });
  assert.deepEqual(portal.getActiveViewState(), { zoom: 5 });

  const countryRecord = await portal.loadCountryRecord('nr');
  assert.equal(countryRecord.layers.measurements.area, 12);
  await assert.rejects(() => portal.loadCountryRecord('ZZ'), /not owned/);

  const materialized = await portal.materializeActiveWorld();
  assert.equal(materialized.id, 'aethel');
  assert.equal(portal.describe().world.id, 'aethel');

  portal.replaceActiveMetadata({
    continents: [{ id: 'south', name: 'South' }],
    countriesByContinent: { south: [{ code: 'SR', name: 'Sura' }] },
    countryGeography: {},
  });
  await assert.rejects(() => portal.loadCountryRecord('SR'), /does not contain geography/);
  assert.equal(portal.getActiveSurface().textureSource, 'assets/aethel.png');
  assert.equal(await portal.loadCountryGeographyIndex(), null);
  assert.equal(portal.getGeographyIndex(), null);

  await portal.removeWorld('aethel');
  assert.equal(portal.activeWorldId, 'earth');
  assert.equal(portal.getWorld('aethel'), null);
  assert.ok(events.some((ev) => ev.type === 'world-portal-state-change'));
});
