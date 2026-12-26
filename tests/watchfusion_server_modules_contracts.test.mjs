import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import * as wfConfig from '../tools/WatchFusion/src/server/config.js';
import { parseYoutubeUrl, youtubeUrlFromId } from '../tools/WatchFusion/src/server/youtube.js';
import { directMediaProvider } from '../tools/WatchFusion/src/server/direct-media-provider.js';
import { findMediaProvider, listMediaProviders, registerMediaProvider } from '../tools/WatchFusion/src/server/media-provider-registry.js';
import { discoverBackend, hardenNuvioYoutubeProxyHtml, isNuvioBuilt, parsePropertiesFile } from '../tools/WatchFusion/src/server/nuvio-config.js';
import { createPlayoutCoordinator, TIMING_VERSION } from '../tools/WatchFusion/src/server/playout-coordinator.js';
import { clientBuild, createRoomUpdateCoordinator, publisherReady, stampClientBundle } from '../tools/WatchFusion/src/server/room-update-coordinator.js';

test('WatchFusion config, youtube parser, and media provider registry resolve expected routes', async () => {
  assert.ok(Number.isInteger(wfConfig.PORT) && wfConfig.PORT >= 1 && wfConfig.PORT <= 65535);
  assert.equal(wfConfig.MAX_MESSAGES, 100);
  assert.ok(wfConfig.PUBLIC.endsWith('public'));

  assert.equal(parseYoutubeUrl('dQw4w9WgXcQ'), 'dQw4w9WgXcQ');
  assert.equal(parseYoutubeUrl('https://youtu.be/dQw4w9WgXcQ?t=12'), 'dQw4w9WgXcQ');
  assert.equal(parseYoutubeUrl('https://www.youtube.com/watch?v=dQw4w9WgXcQ'), 'dQw4w9WgXcQ');
  assert.equal(parseYoutubeUrl('https://m.youtube.com/shorts/dQw4w9WgXcQ'), 'dQw4w9WgXcQ');
  assert.equal(parseYoutubeUrl('https://youtube.com/embed/dQw4w9WgXcQ'), 'dQw4w9WgXcQ');
  assert.equal(parseYoutubeUrl('https://example.com/watch?v=dQw4w9WgXcQ'), null);
  assert.equal(parseYoutubeUrl(''), null);
  assert.equal(youtubeUrlFromId('dQw4w9WgXcQ'), 'https://www.youtube.com/watch?v=dQw4w9WgXcQ');

  const ids = listMediaProviders();
  assert.ok(ids.includes('direct-media') && ids.includes('youtube') && ids.includes('browser-page'));
  assert.throws(() => registerMediaProvider({ id: 'bad' }), TypeError);

  const mp4 = 'https://cdn.example.com/video/sample.mp4';
  assert.equal(directMediaProvider.supports(mp4), true);
  assert.equal(directMediaProvider.supports('https://example.com/page'), false);
  const directRes = await directMediaProvider.resolve(mp4);
  assert.equal(directRes.ok, true);
  assert.equal(directRes.results[0].server, 'cdn.example.com');
  const directBad = await directMediaProvider.resolve('https://example.com/watch');
  assert.equal(directBad.ok, false);

  const ytProv = findMediaProvider('https://youtu.be/dQw4w9WgXcQ');
  assert.equal(ytProv.id, 'youtube');
  const ytRes = await ytProv.resolve('https://youtu.be/dQw4w9WgXcQ');
  assert.equal(ytRes.ok, true);
  assert.equal(ytRes.results[0].videoId, 'dQw4w9WgXcQ');
  assert.equal(findMediaProvider('https://example.com/episode/1').id, 'browser-page');
});

test('WatchFusion nuvio-config parses property files, checks dist completeness, and hardens youtube proxy HTML', async () => {
  assert.deepEqual(await discoverBackend(''), {});
  assert.deepEqual(await discoverBackend('http://127.0.0.1:9999'), {});
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'wf-nuvio-cfg-'));
  try {
    const props = path.join(dir, 'nuvio.properties');
    fs.writeFileSync(props, '# comment\nNUVIO_SUPABASE_URL = "https://api.example.tv"\nSUPPORT_URL: https://help.example\n', 'utf8');
    const parsed = parsePropertiesFile(props);
    assert.equal(parsed.NUVIO_SUPABASE_URL, 'https://api.example.tv');
    assert.equal(parsed.SUPPORT_URL, 'https://help.example');
    assert.deepEqual(parsePropertiesFile(path.join(dir, 'missing.props')), {});

    assert.equal(isNuvioBuilt(dir), false);
    for (const name of ['index.html', 'app.bundle.js', 'core-js.bundle.js', 'nuvio.env.js']) {
      fs.writeFileSync(path.join(dir, name), 'ok', 'utf8');
    }
    assert.equal(isNuvioBuilt(dir), true);

    const rawHtml = [
      'var pageOrigin = String((location && location.origin) || "").trim();',
      'var widgetReferrer = pageOriginIsHttp ? location.href : "https://www.youtube.com";',
      'var autoplay = params.autoplay !== "0";',
      'if (autoplay) { event.target.playVideo(); }',
      '}, 4500);',
    ].join('\n');
    const hardened = hardenNuvioYoutubeProxyHtml(rawHtml);
    assert.match(hardened, /var pageOrigin = "https:\/\/nuvio\.tv";/);
    assert.match(hardened, /var autoplay = false;/);
    assert.doesNotMatch(hardened, /playVideo\(\)/);
    assert.match(hardened, /\}, 2500\);/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('WatchFusion playout-coordinator tracks transport segments, linked source phase, mirror confirmation, and peer cohort', () => {
  assert.match(TIMING_VERSION, /^v13\./);
  const coord = createPlayoutCoordinator();
  const seg1 = coord.transport({ position: 10, rate: 1, paused: false, ended: false, updatedAt: 1000 });
  assert.equal(seg1, 1);

  // Feed 5 steady advancing linked readings over 1.6s (phase +40ms).
  for (let i = 0; i < 5; i++) {
    const t = 1200 + i * 400;
    coord.observe('linked', {
      sampledAt: t,
      positionMs: 10000 + (t - 1000) + 40,
      ready: true,
      playing: true,
      buffering: false,
      uncertaintyMs: 12,
      outputSession: 'out-1',
    }, t + 10);
  }
  const state = coord.coordinate({ now: 2850, authority: 'linked', viewers: new Set(['v1', 'v2']), allowHoldback: true });
  assert.equal(state.source, 'live');
  assert.equal(state.phaseMs, 40);
  assert.ok(state.uncertaintyMs <= 20);

  const confirmed = coord.confirmedMirrorPosition(2000, 11.04, 1, 2850);
  assert.ok(confirmed !== null && Math.abs(confirmed - 11.89) < 0.05);

  // Transport discontinuity increments segment and clears stale reference.
  const seg2 = coord.transport({ position: 90, rate: 1, paused: false, ended: false, updatedAt: 3000 }, true);
  assert.equal(seg2, 2);
  const afterReset = coord.coordinate({ now: 3100, authority: 'linked', viewers: new Set(), allowHoldback: false });
  assert.equal(afterReset.source, 'none');
});

test('WatchFusion room-update-coordinator stamps builds, enforces member acks, host link reclaim, and publisher readiness', () => {
  const gen = '11111111-2222-3333-4444-555555555555';
  const stamped = stampClientBundle('console.log(1);', gen);
  assert.equal(stamped.build, clientBuild('console.log(1);', gen));
  assert.match(stamped.bundle, /window\.WatchFusionRoomBuild=/);
  assert.throws(() => clientBuild('x', 'not-a-uuid'), /ROOM_UPDATE_BUILD_INPUT/);

  const room = {
    id: 'r1',
    hostId: 'h1',
    linkedSourceId: 'lnk-1',
    source: { videoId: 'abc' },
    members: new Map([['h1', {}], ['v1', {}]]),
  };
  const coord = createRoomUpdateCoordinator({
    generation: gen,
    build: stamped.build,
    records: [{ room, link: 'lnk-1' }],
    lookup: (id) => (id === 'r1' ? room : null),
    now: 5000,
    ttl: 10000,
  });

  // Host ack rejected unless hostLinkRestored is true AND reclaimed callback passes.
  assert.equal(coord.acknowledge('r1', 'h1', { generation: gen, build: stamped.build, hostLinkRestored: false }, 5100, () => true), false);
  assert.equal(coord.acknowledge('r1', 'h1', { generation: gen, build: stamped.build, hostLinkRestored: true }, 5100, () => false), false);
  assert.equal(coord.acknowledge('r1', 'h1', { generation: gen, build: stamped.build, hostLinkRestored: true }, 5100, () => true), true);
  assert.equal(coord.acknowledge('r1', 'v1', { generation: gen, build: stamped.build, hostLinkRestored: false }, 5200), true);

  const st = coord.status(() => true, 5300);
  assert.equal(st.allMembersAcknowledged, true);
  assert.equal(st.allPublishersReady, true);
  assert.equal(coord.status(() => true, 20000).expired, true);

  const socket = { readyState: 1 };
  const stream = {
    id: 'lnk-1',
    roomId: 'r1',
    linkedMemberId: 'h1',
    publisher: socket,
    recoveryPublisherWitness: { socket, seq: 3 },
    restoredPublisherOrigin: 'orig-1',
    maintenancePublisherOrigin: 'orig-1',
    metadata: { deliverySeq: 3, relayReceivedAt: 5250, tabMuted: true, buffering: false },
  };
  assert.equal(publisherReady(room, 'lnk-1', stream, true, 5300), true);
  assert.equal(publisherReady(room, 'lnk-1', stream, false, 5300), false);
  assert.equal(publisherReady(room, 'lnk-1', stream, true, 9000), false);
});

test('public media links reject unsupported schemes and embedded credentials before any lookup', async () => {
  const { assertPublicHttpUrl } = await import('../tools/WatchFusion/src/server/public-url.js');
  for (const url of ['ftp://192.0.2.1/media', 'https://viewer@192.0.2.1/media', 'http://:example@192.0.2.1/media']) {
    await assert.rejects(assertPublicHttpUrl(url), /without embedded credentials/);
  }
  await assert.rejects(assertPublicHttpUrl('http://127.0.0.1/media'), /loopback/);
});

test('linked buffering creates one recovery per stall and ignores viewer-only buffering', () => {
  const coord = createPlayoutCoordinator();
  coord.transport({ position: 10, rate: 1, paused: false, ended: false, updatedAt: 1000 });
  const report = (time, buffering, id = 'linked') => coord.observe(id, {
    sampledAt: time, positionMs: 9000 + time, ready: true, playing: !buffering,
    buffering, uncertaintyMs: 10, outputSession: 'player'
  }, time);
  const recovery = now => coord.coordinate({ now, authority: 'linked', viewers: new Set(['viewer']) }).sourceRecovery;
  report(1100, true, 'viewer');
  for (let t = 1200; t <= 2800; t += 400) report(t, false);
  assert.equal(recovery(2850), null);
  for (const [start, sequence] of [[3000, 1], [5500, 2]]) {
    report(start, true);
    report(start + 100, true);
    assert.equal(recovery(start + 150), null);
    for (let delta = 200; delta <= 1800; delta += 400) report(start + delta, false);
    assert.deepEqual(recovery(start + 1850), { sequence, ageMs: 1750 });
  }
});
