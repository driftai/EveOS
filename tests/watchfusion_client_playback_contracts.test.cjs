const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const vm = require('node:vm');

function element() {
    return {
        dataset: {}, listeners: {}, children: [], classList: { add() {}, remove() {}, toggle() {} },
        style: { setProperty(k, v) { this[k] = v; }, removeProperty(k) { delete this[k]; } },
        setAttribute(k, v) { this[k] = v; }, addEventListener(k, cb) { this.listeners[k] = cb; },
        removeEventListener(k) { delete this.listeners[k]; },
        querySelector: () => null, querySelectorAll: () => [],
        append(...nodes) { this.children.push(...nodes); }, appendChild(node) { this.append(node); },
        replaceChildren(...nodes) { this.children = nodes; }, remove() { this.removed = true; },
        async play() {}
    };
}

test('linked host audio waits for a pending volume control unless the room is pinned', () => {
    const { ctx, room, advance } = client();
    const state = { hostId: 'host', linkedSourceActive: true, playback: { volume: 48, muted: true } };
    room('room', { memberId: 'host' }, state);
    ctx.watchFusionLinkedTab = { active: () => true, pendingControl: key => key === 'volume' };
    const writes = [];
    const player = { getVolume: () => 61, isMuted: () => false,
        setVolume: v => writes.push(v), mute: () => writes.push('mute') };
    assert.equal(ctx.applyRoomAudioState(player), true);
    assert.deepEqual(writes, []);
    state.roomAudioPinned = true;
    ctx.applyRoomAudioState(player);
    ctx.applyRoomAudioState(player);
    assert.deepEqual(writes, [48, 'mute']);
    advance(700);
    ctx.applyRoomAudioState(player);
    assert.deepEqual(writes, [48, 'mute', 48, 'mute']);
});

test('a stalled source suppresses repeat updates and emits one diagnostic per stall', () => {
    const { ctx } = client('linked-mirror-guard');
    const events = [];
    ctx.watchFusionRoomSyncLog = { note: (kind, detail) => events.push([kind, detail.positionMs]) };
    const guard = ctx.WatchFusionLinkedMirrorGuard;
    const repeat = currentTime => guard.stalledRepeat({ publish: true, reason: 'drift' }, { currentTime }, 'source');
    assert.equal(repeat(2.5), false);
    assert.equal(repeat(2.5), true);
    assert.equal(repeat(2.5), true);
    assert.equal(repeat(3.5), false);
    assert.equal(repeat(3.5), true);
    assert.equal(guard.diagnostics().stallHeld, 3);
    assert.deepEqual(events, [['source-stall-held', 2500], ['source-stall-held', 3500]]);
});

function loadPlaybackScript(ctx, name) {
    const filename = path.resolve(__dirname, '../tools/WatchFusion/public', name + '.js');
    vm.runInContext(fs.readFileSync(filename, 'utf8'), ctx, { filename });
}

test('viewer drift evidence becomes stable across samples and resets on a source change', () => {
    const { ctx, room, advance } = client('viewer-timing-math');
    const playback = { position: 30, projectedAt: ctx.Date.now(), rate: 1, paused: false };
    const state = { hostId: 'host', playback, source: { videoId: 'AAAAAAAAAAA' }, presentationEpoch: 1 };
    room('room', { memberId: 'viewer' }, state);
    ctx.render = () => {};
    ctx.setStatus = () => {};
    ctx.requestViewerPlayback = () => {};
    ctx.player = { getPlayerState: () => 1, getDuration: () => 600, getPlaybackRate: () => 1,
        getCurrentTime: () => 29.92 + (ctx.Date.now() - playback.projectedAt) / 1000 };
    vm.runInContext('ytPlayer = player; ytPlayerReady = true;', ctx);
    loadPlaybackScript(ctx, 'playback-sync');
    for (let i = 0; i < 5; i++) {
        ctx.applyAdaptiveViewerSync();
        advance(250);
    }
    const stable = ctx.watchFusionSyncDiagnostics();
    assert.equal(stable.sampleCount, 5);
    assert.equal(stable.stable, true);
    assert.ok(Math.abs(stable.filteredDriftSec - 0.08) < 1e-6);
    state.source.videoId = 'BBBBBBBBBBB';
    ctx.applyAdaptiveViewerSync();
    const next = ctx.watchFusionSyncDiagnostics();
    assert.equal(next.sampleCount, 1);
    assert.equal(next.stable, false);
});

test('solo sync distinguishes fine correction from larger drift and never commands the source', () => {
    for (const [delay, reason] of [[0.035, 'solo-zero-walk'], [0.30, 'solo-rate-refining']]) {
        const { ctx, room, advance } = client('linked-playback-sync');
        const source = 'AAAAAAAAAAA', intervals = [], controls = [], rates = [];
        room(null, null, { source: { videoId: source } });
        const position = () => 30 + (ctx.Date.now() - 100000) / 1000;
        ctx.setInterval = fn => intervals.push(fn);
        ctx.parseYoutubeInput = () => source;
        ctx.watchFusionLinkedTab = { active: () => true, applying: () => false,
            control: (...args) => controls.push(args),
            metadata: () => ({ pageUrl: 'https://example.invalid/view', paused: false,
                sampledAt: ctx.Date.now(), currentTime: position(), rate: 1 }) };
        ctx.player = { getPlayerState: () => 1, getVideoData: () => ({ video_id: source }),
            getCurrentTime: () => position() - delay, getPlaybackRate: () => 1,
            getAvailablePlaybackRates: () => [1, 1.25], setPlaybackRate: rate => rates.push(rate) };
        vm.runInContext('ytPlayer = player; ytPlayerReady = true;', ctx);
        loadPlaybackScript(ctx, 'client/solo-link-sync');
        for (let i = 0; i < 16 && !rates.length; i++) {
            advance(250);
            intervals[0]();
        }
        assert.equal(ctx.WatchFusionSoloLinkSync.diagnostics().reason, reason);
        assert.deepEqual(rates, [1.25]);
        assert.deepEqual(controls, []);
    }
});

function client(...files) {
    const elements = {}, peers = [], requests = [], actions = [], timers = new Map();
    const el = id => elements[id] ??= element();
    let now = 100000, next = 0;
    const storage = () => {
        const values = new Map();
        return {
            getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value),
            removeItem: key => values.delete(key)
        };
    };
    const ctx = vm.createContext({
        ...element(), URL, URLSearchParams, location: new URL('https://watch.example/'),
        document: { ...element(), getElementById: el, createElement: element },
        localStorage: storage(), sessionStorage: storage(),
        Date: class extends Date { static now() { return now; } }, performance: { now: () => now },
        setTimeout(fn) { timers.set(++next, fn); return next; }, clearTimeout: id => timers.delete(id),
        setInterval: () => ++next, clearInterval() {}, requestAnimationFrame: fn => fn(),
        watchPartyProviders: { register(provider) { ctx.provider = provider; } },
        WatchFusionLivePeer: class {
            constructor(options) {
                this.options = options;
                this.socket = { readyState: 1 };
                this.viewerId = 'viewer';
                peers.push(this);
            }
            control(...args) { actions.push(args); return true; }
            stop() { this.stopped = true; }
        },
        async fetch(url, opts) {
            requests.push([url, JSON.parse(opts.body)]);
            return { ok: true, json: async () => ({ id: 'source', publisherToken: 'fixture' }) };
        }
    });
    ctx.window = ctx;
    for (const name of ['core', ...files]) {
        loadPlaybackScript(ctx, 'client/' + name);
    }
    return {
        ctx, el, peers, requests, actions,
        advance: ms => { now += ms; },
        flush() { for (const [id, fn] of [...timers]) if (timers.delete(id)) fn(); },
        room(roomId, session, state) {
            ctx.fixture = { roomId, session, state };
            vm.runInContext('({roomId, session, state} = fixture)', ctx);
        }
    };
}

test('room clock qualifies coherent exchanges, rejects duplicates and expires with membership', () => {
    const { ctx, advance, room } = client();
    const clock = ctx.watchPartyClock;
    assert.equal(clock.serverAt(10), null);
    for (let i = 0; i < 3; i++) {
        const t = ctx.Date.now();
        clock.update(t + 90, t - 22, t, t + 88);
        clock.update(t + 90, t - 22, t, t + 88);
        assert.equal(clock.witnessReady(), i === 2);
        advance(100);
    }
    assert.equal(clock.sampleCount(), 3);
    assert.equal(clock.rttMs(), 20);
    assert.equal(clock.serverAt(10), 110);
    assert.equal(clock.now(), ctx.Date.now() + 100);
    assert.ok(clock.fineAllowanceMs() > 0 && clock.fineAllowanceMs() < 20);
    clock.update(100300, 100295, 100300);
    assert.equal(clock.sampleCount(), 3);
    clock.update(101000, 100278, 100300, 100998);
    assert.equal(clock.offsetBound().intervalCoherent, false);
    assert.equal(clock.precise(), false);
    assert.equal(clock.fineAllowanceMs(), null);
    room('new-room', { memberId: 'guest' }, {});
    assert.equal(clock.offsetBound(), null);
    assert.equal(clock.serverAt(10), null);
    assert.equal(ctx.roomLink('https://watch.example/'), 'https://watch.example/watch/new-room');
});

test('relay samples bound transit age and reject impossible timing before projecting position', () => {
    const { ctx } = client('linked-playback-sync');
    const sync = ctx.WatchFusionLinkedPlaybackSync;
    const sample = {
        sampledAt: 1000, publisherSentAt: 1100, relayReceivedAt: 4100,
        currentTime: 8, rate: 1.5, serverSampledAt: 3950, uncertaintyMs: 15
    };
    const coarse = sync.relaySample(sample, 5000, 4300);
    assert.equal(coarse.sampleClock, 'relay-bounded');
    assert.equal(coarse.sampledAt, 4700);
    const fine = sync.relaySample(sample, 5000, 4300, 20);
    assert.equal(fine.sampleClock, 'server-qualified');
    assert.equal(fine.relayAgeGapMs, 50);
    assert.equal(sync.projectedPosition(fine, 5150), 8.75);
    assert.equal(sync.projectedPosition(fine, 6800), 8);
    assert.equal(sync.projectedPosition({ ...fine, paused: true }, 5150), 8);
    for (const server of [3500, 6101]) assert.equal(sync.relaySample(sample, 5000, server), null);
    assert.equal(sync.relaySample({ ...sample, serverSampledAt: 4200 }, 5000, 4300, 20), null);
    assert.equal(sync.youtubePlan(coarse, 3, 8, { now: 5000 }).play, false);
    assert.equal(sync.mediaPlan({ ...coarse, rate: 9 }, 8, { now: 5000 }).rate, 2);
    const sensor = sync.createMediaConvergence();
    assert.deepEqual([0, 300, 600, 2400].map(t => sensor.rate(1, 0.3, t)), [1, 1, 1.04, 1]);
    assert.equal(sync.positionJumped(13, { at: 10, position: 10, playing: true }, 510), true);
    assert.equal(sync.positionJumped(13, { at: 10, position: 10, playing: true }, 2510), false);
});

test('seek retry requires continuous progress, is spent once and rearms after convergence', () => {
    const { ctx } = client('linked-playback-sync');
    const governor = ctx.WatchFusionLinkedPlaybackSync.createAutoRoomGovernor();
    governor.reset('track');
    governor.onSeek(0);
    const observe = (t, drift = 1, buffering = false) =>
        governor.observe({ nowMs: 1000 * t, current: t, playing: true, stable: true, drift, buffering });
    for (const t of [6, 7, 8]) assert.equal(observe(t).retry, false);
    assert.equal(observe(9, 1, true).reason, 'buffering-or-not-playing');
    for (const t of [10, 11, 12]) assert.equal(observe(t).retry, false);
    assert.equal(observe(13).retry, true);
    governor.onSeek(13000);
    assert.equal(observe(23).reason, 'retry-budget-used');
    assert.equal(observe(24, 0.02).settled, true);
    assert.equal(governor.snapshot().attempts, 0);
});

test('attached player commands apply transport, rate and volume once and release echo suppression', () => {
    const { ctx, actions, flush } = client('linked-playback-sync', 'commands');
    const follow = ctx.watchFusionYoutubeFollow;
    assert.equal(follow({}), false);
    ctx.player = {
        getCurrentTime: () => 5, getPlayerState: () => 1, getPlaybackRate: () => 1, getVolume: () => 40,
        seekTo: t => actions.push(['seek', t]), pauseVideo: () => actions.push(['pause']),
        setPlaybackRate: v => actions.push(['rate', v]), setVolume: v => actions.push(['volume', v])
    };
    vm.runInContext('ytPlayer = player; ytPlayerReady = true', ctx);
    ctx.watchFusionLinkedTab = { setApplying: (v, kind) => actions.push([v, kind]) };
    assert.equal(follow({ currentTime: 50, paused: false, sampledAt: 98000 }), true);
    assert.equal(actions.length, 0);
    assert.equal(follow({ currentTime: 12, paused: true, rate: 3, volume: -1 }), true);
    flush();
    assert.deepEqual(actions, [[true, undefined], ['seek', 12], ['rate', 2], ['volume', 0], ['pause'], [false, undefined]]);
    actions.length = 0;
    follow({ currentTime: 5, paused: false, sampledAt: 100000, volume: 0.65 });
    flush();
    assert.deepEqual(actions, [[true, 'solo-audio'], ['volume', 65], [false, 'solo-audio']]);
});

test('linked tab limits attachment to hosts, expires pending seeks and retires old peers', async () => {
    const { ctx, room, peers, requests, el, actions, advance, flush } = client('linked-playback-sync', 'linked-tab');
    const link = ctx.watchFusionLinkedTab;
    room('room', { publicId: 'guest' }, { hostId: 'owner' });
    await link.start();
    assert.equal(requests.length, 0);
    assert.equal(link.active(), false);
    room(null, null, {});
    await link.start();
    assert.equal(link.active(), true);
    assert.equal(link.diagnostics().peerReady, true);
    assert.equal(el('linkTabBtn')['aria-pressed'], 'true');
    assert.equal(link.control('seek', NaN), false);
    assert.equal(link.control('seek', 32), true);
    assert.equal(link.pendingControl('seek'), true);
    link.queueVolume(0.3);
    link.queueVolume(0.6, true);
    flush();
    assert.deepEqual(actions, [['seek', 32], ['volume', 0.6]]);
    advance(4201);
    assert.equal(link.pendingControl('seek'), false);
    link.reconnect();
    assert.equal(peers[0].stopped, true);
    assert.equal(peers.length, 2);
    await link.stop();
    assert.equal(peers[1].stopped, true);
    assert.equal(link.active(), false);
    assert.equal(el('liveControls').hidden, true);
    assert.deepEqual(requests.map(([url]) => url), ['/api/live', '/api/live/source/stop']);
});

test('live source reuses only the same membership, renders source actions and gates device delay', async () => {
    const { ctx, el, peers, room, actions } = client('live-source');
    const source = { kind: 'live', mode: 'audioflix', streamId: 'track' };
    const join = memberId => room('room', { memberId }, { source, hostId: 'owner' });
    join('guest');
    assert.equal(ctx.provider.supports(source), true);
    assert.equal(ctx.provider.supports({ kind: 'file' }), false);
    await ctx.provider.load(source);
    await ctx.provider.load(source);
    assert.equal(peers.length, 1);
    assert.equal(peers[0].options.jitterBufferTargetMs, 60);
    el('liveSeek').value = '20';
    el('liveSeek').onchange();
    assert.deepEqual(actions, []);
    join('owner');
    await ctx.provider.load(source);
    assert.equal(peers[0].stopped, true);
    const receiver = peers[1].options;
    receiver.onMetadata({
        title: 'Demo', duration: 125, currentTime: 65, paused: true,
        actions: [{ id: 'repeat', label: 'Repeat', pressed: true }, {}],
        queue: [{ title: 'One' }, { title: 'Two' }], index: 1, canReorder: true
    });
    assert.equal(el('liveTime').textContent, '1:05 / 2:05');
    assert.equal(el('liveSourceActions').children.length, 1);
    assert.equal(el('liveSourceActions').children[0]['aria-pressed'], 'true');
    assert.equal(el('liveQueue').children[1].children[1].children[1].disabled, true);
    el('liveSeek').onchange();
    assert.deepEqual(actions, [['seek', 65]]);
    receiver.onAudioSync({ available: true, peers: 2, delayMs: 103 });
    assert.equal(el('liveAudioSyncValue').textContent, 'Auto +105 ms');
    receiver.onAudioSync({ available: true, peers: 3, delayMs: 200 });
    assert.equal(el('liveAudioSyncValue').textContent, 'Auto +145 ms');
    el('liveAudioSyncAuto').onchange({ currentTarget: { checked: false } });
    el('liveAudioSync').oninput({ currentTarget: { value: 1500 } });
    receiver.onAudioSync({ available: true, peers: 2, delayMs: 20 });
    assert.equal(el('liveAudioSyncValue').textContent, '+1000 ms');
    await assert.rejects(ctx.watchFusionLive.share(source), /Reconnect/);
    await ctx.provider.unload();
    assert.equal(peers[1].stopped, true);
    assert.equal(el('liveVideo').srcObject, null);
});

test('layout fits replacement frames, scopes native recovery and releases listeners', () => {
    const { ctx, room, el } = client('youtube-layout');
    const layout = ctx.watchFusionYoutubeLayout;
    const host = el('playerHost');
    let frame = element();
    Object.assign(host, { isConnected: true, clientWidth: 1280, clientHeight: 600,
        querySelector: selector => selector === 'iframe#player' ? frame : null });
    room('room', { publicId: 'viewer' }, { source: { videoId: 'clip' } });
    layout.activate(host);
    assert.deepEqual([frame.style.width, frame.style.height], ['1066px', '600px']);
    frame = element();
    host.clientWidth = 640;
    layout.refresh();
    assert.deepEqual([frame.style.width, frame.style.height], ['640px', '360px']);
    assert.equal(layout.beginMediaRecovery(), null);
    ctx.document.fullscreenElement = frame;
    const ticket = layout.beginMediaRecovery();
    assert.ok(ticket);
    assert.equal(layout.beginMediaRecovery(), ticket);
    layout.cancelMediaRecovery(ticket);
    assert.equal(layout.captureReload('room', 'other'), false);
    assert.equal(layout.captureReload('room', 'viewer'), true);
    assert.equal(layout.exportPresentationEvidence().viewport, false);
    ctx.document.fullscreenElement = null;
    layout.deactivate();
    assert.equal(frame.style.width, undefined);
    assert.equal(ctx.document.listeners.fullscreenchange, undefined);
});
