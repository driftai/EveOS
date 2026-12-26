'use strict';
// WatchFusion read-only guards: the target projection guard only replaces a stale
// target when the viewer already tracks the live room anchor, and the freeze flight
// recorder exports bounded enums and numbers only.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const WF_CLIENT = 'tools/WatchFusion/public/client';

function load(rel, globals) {
    const ctx = vm.createContext({ ...globals });
    ctx.window = ctx;
    const abs = path.join(ROOT, WF_CLIENT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
    return ctx;
}

function projectionCase(overrides = {}) {
    const base = {
        calculated: 140, at: 12000, delay: 0, serverTime: 0,
        playback: { position: 100, rate: 1, projectedAt: 10000, paused: false, ended: false },
        source: { videoId: 'abcdefghijk' },
        coordination: { source: 'live', phaseMs: 0, authorityBuffering: false },
        player: { getPlayerState: () => 1, getVideoData: () => ({ video_id: 'abcdefghijk' }), getCurrentTime: () => 102.05 }
    };
    return { ...base, ...overrides };
}

function projectionGuard() {
    const notes = [];
    const clock = { now: 50000 };
    const ctx = load('target-projection-guard.js', {
        document: { hidden: false },
        performance: { now: () => clock.now },
        watchFusionRoomSyncLog: { note: (kind, data) => notes.push({ kind, data }) }
    });
    return { guard: ctx.WatchFusionTargetProjectionGuard, ctx, notes, clock };
}

test('target projection guard replaces a stale target only when the viewer tracks the live anchor', () => {
    const { guard, notes, clock } = projectionGuard();
    assert.equal(guard.target(projectionCase()), 102);
    assert.equal(guard.diagnostics().recoveries, 1);
    assert.equal(notes.length, 1);
    assert.deepEqual({ ...notes[0].data }, { discrepancyMs: 38000, roomOffsetMs: 50 });
    assert.equal(guard.target(projectionCase({ delay: 0.5, coordination: { source: 'live', phaseMs: 100 },
        player: { getPlayerState: () => 1, getVideoData: () => ({ video_id: 'abcdefghijk' }), getCurrentTime: () => 101.6 } })), 101.6,
        'phase and delay shift the independent projection');

    clock.now += 1000;
    guard.target(projectionCase({ player: { getPlayerState: () => 1, getVideoData: () => ({ video_id: 'abcdefghijk' }), getCurrentTime: () => 102 } }));
    assert.equal(notes.length, 1, 'notices are rate limited to one per 15 s');
    clock.now += 15000;
    guard.target(projectionCase());
    assert.equal(notes.length, 2);
    assert.equal(guard.diagnostics().recoveries, 4);
});

test('target projection guard never forces alignment without independent evidence', () => {
    const { guard, ctx } = projectionGuard();
    const player = (overrides) => ({ getPlayerState: () => 1, getVideoData: () => ({ video_id: 'abcdefghijk' }), getCurrentTime: () => 102.05, ...overrides });
    const keep = {
        'viewer not tracking the anchor': projectionCase({ player: player({ getCurrentTime: () => 102.3 }) }),
        'small discrepancy': projectionCase({ calculated: 106 }),
        'cached source': projectionCase({ coordination: { source: 'cached', phaseMs: 0 } }),
        'authority buffering': projectionCase({ coordination: { source: 'live', phaseMs: 0, authorityBuffering: true } }),
        'large phase': projectionCase({ coordination: { source: 'live', phaseMs: 200 } }),
        'player not playing': projectionCase({ player: player({ getPlayerState: () => 2 }) }),
        'different video': projectionCase({ player: player({ getVideoData: () => ({ video_id: 'zzzzzzzzzzz' }) }) }),
        'paused room': projectionCase({ playback: { position: 100, rate: 1, projectedAt: 10000, paused: true } }),
        'zero rate': projectionCase({ playback: { position: 100, rate: 0, projectedAt: 10000 } }),
        'non-finite target': projectionCase({ calculated: NaN })
    };
    for (const [why, input] of Object.entries(keep)) {
        const out = guard.target(input);
        assert.ok(Object.is(out, input.calculated), why);
    }
    ctx.document.hidden = true;
    assert.equal(guard.target(projectionCase()), 140, 'hidden documents are never corrected');
    assert.equal(guard.diagnostics().recoveries, 0);
});

function freezeRecorder(diagnostics) {
    const clock = { now: 1000 };
    const ctx = load('freeze-telemetry.js', {
        performance: { now: () => clock.now },
        watchFusionSyncDiagnostics: () => diagnostics.value
    });
    return { rec: ctx.WatchFusionFreezeTelemetry, clock };
}

test('freeze recorder classifies states and times how long each lasts', () => {
    const diagnostics = { value: { arbiter: {}, playerState: 1 } };
    const { rec, clock } = freezeRecorder(diagnostics);
    const peer = { playing: true, buffering: false, sensor: { heldMs: 900 }, positionMs: 5000, targetPositionMs: 5300 };
    const first = rec.capture(peer, { source: 'live' });
    assert.equal(first.state, 'reported-position-held');
    assert.equal(first.transition, true);
    assert.equal(first.playerErrorMs, -300);
    clock.now += 2500;
    const second = rec.capture(peer, { source: 'live' });
    assert.equal(second.transition, false);
    assert.equal(second.stateForMs, 2500);

    const states = [
        [{ playing: true, buffering: true }, {}, 'buffering'],
        [{ playing: true }, { owned: true }, 'arbiter-owned'],
        [{ playing: true }, { hostSeekGuard: 'seek-budget' }, 'host-seek-blocked'],
        [{ playing: true }, { reason: 'fine-drift-awaiting-capability' }, 'rate-capability-unavailable'],
        [{ playing: true }, { reason: 'fine-drift-unverified-source' }, 'source-evidence-unverified'],
        [{ playing: false }, {}, 'not-playing'],
        [{ playing: true, sensor: { heldMs: 300 } }, {}, 'playing']
    ];
    for (const [p, arbiter, expected] of states) {
        diagnostics.value = { arbiter };
        assert.equal(rec.capture(p, {}).state, expected, expected);
    }
});

test('freeze recorder exports only bounded tokens and numbers, and survives a broken observer', () => {
    const diagnostics = { value: { arbiter: { reason: 'https://example.com/?token=secret', phase: 'Warm Up', seeks: 2e9 }, playerRate: 1.23456 } };
    const { rec } = freezeRecorder(diagnostics);
    const out = rec.capture({ playing: true, sourceAgeMs: 9e9 }, { source: 'Live Source!', reference: 'room-clock' });
    assert.equal(out.reason, 'unknown');
    assert.equal(out.phase, null);
    assert.equal(out.source, null);
    assert.equal(out.reference, 'room-clock');
    assert.equal(out.seekCount, null);
    assert.equal(out.sourceAgeMs, null);
    assert.equal(out.playerRate, 1.235);
    assert.equal(out.headroomHint, 'no-speaker-phase');
    assert.ok(!JSON.stringify(out).includes('secret'));

    diagnostics.value = null;
    const broken = freezeRecorder({ get value() { throw new Error('observer gone'); } }).rec;
    assert.deepEqual({ ...broken.capture({}, {}) }, { state: 'observer-unavailable', transition: false });
});

test('provider registry validates providers, finds the first supporting one, and unloads it', async () => {
    const calls = [];
    const ctx = load('provider-registry.js', {
        mediaPlayback: { ensureSource: (s) => { calls.push(['ensure', s.url]); return 'loaded'; }, clear: () => calls.push(['clear']) }
    });
    const reg = ctx.watchPartyProviders;
    assert.deepEqual([...reg.list()], ['external-media']);
    assert.throws(() => reg.register({ id: 'x', supports: () => true }), /requires id, supports\(\), and load\(\)/);
    const media = { kind: 'media', url: 'https://cdn.example/v.mp4' };
    assert.equal(reg.find(media).id, 'external-media');
    assert.equal(reg.find({ kind: 'media', url: '' }), null);
    assert.equal(reg.find(media).load(media), 'loaded');
    await reg.unload(media);
    await reg.unload({ kind: 'youtube' });
    assert.deepEqual(calls, [['ensure', 'https://cdn.example/v.mp4'], ['clear']]);
    reg.register({ id: 'yt', supports: (s) => s?.kind === 'youtube', load: () => 'yt' });
    assert.equal(reg.find({ kind: 'youtube' }).id, 'yt');
    assert.ok(Object.isFrozen(reg.find({ kind: 'youtube' })));
});

test('youtube playback mode derives a canonical URL and embed or direct mode from the source', () => {
    const ctx = load('youtube-playback-mode.js', { $: () => null, state: { source: null } });
    const m = ctx.watchFusionYoutubePlaybackMode;
    const id = 'dQw4w9WgXcQ';
    assert.equal(m.sourceUrl({ url: `https://youtu.be/${id}?t=3` }), `https://www.youtube.com/watch?v=${id}`);
    assert.equal(m.sourceUrl({ originalUrl: `https://www.youtube.com/shorts/${id}` }), `https://www.youtube.com/shorts/${id}`);
    assert.equal(m.sourceUrl({ referer: 'https://example.com/', videoId: id }), `https://www.youtube.com/watch?v=${id}`);
    assert.equal(m.sourceUrl({ url: 'https://vimeo.com/123' }), '');
    assert.equal(m.mode({ url: id }), 'embed');
    assert.equal(m.mode({ kind: 'media', originalUrl: `https://www.youtube.com/watch?v=${id}` }), 'direct');
    assert.equal(m.mode({ kind: 'media', url: 'https://cdn.example/v.mp4' }), null);
    assert.equal(m.mode(), null, 'no source means no mode');
});
