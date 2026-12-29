'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const ROOM_CONN_FILE = path.resolve(__dirname, '../tools/WatchFusion/public/client/room-connection.js');

function loadRoomConnection(overrides = {}) {
    const winListeners = Object.create(null);
    const docListeners = Object.create(null);
    const statuses = [];
    const alerts = [];
    const leftReasons = [];
    const clockUpdates = [];
    const savedSessions = [];
    const removedKeys = [];
    const eventSources = [];
    const rendered = [];
    const syncedPlayback = [];
    const roomPill = makeMiniEl('button', 'roomPill');
    const lobby = makeMiniEl('div', 'lobby');
    const app = makeMiniEl('div', 'app');

    class FakeEventSource {
        constructor(url) {
            this.url = url;
            this.readyState = 1;
            this.closed = false;
            eventSources.push(this);
        }
        close() { this.closed = true; this.readyState = 2; }
    }

    const ctx = {
        console: { log() {}, warn() {}, error() {} },
        Promise, Date, Math, JSON, Number, String, Array, Object, Error, AbortController,
        encodeURIComponent,
        performance: { now: () => ctx._now },
        _now: 10000,
        setTimeout: (fn) => { ctx._timers.push(fn); return ctx._timers.length; },
        clearTimeout() {},
        setInterval: (fn) => { ctx._intervals.push(fn); return ctx._intervals.length; },
        clearInterval() {},
        requestAnimationFrame: (fn) => { fn(); return 1; },
        _timers: [],
        _intervals: [],
        EventSource: FakeEventSource,
        document: {
            visibilityState: 'visible',
            addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); },
        },
        addEventListener: (t, fn) => { (winListeners[t] = winListeners[t] || []).push(fn); },
        networkInfoReady: Promise.resolve(),
        apiUrl: (p) => `http://127.0.0.1:4100${p}`,
        eventStreamUrl: (p) => `http://127.0.0.1:4100${p}`,
        $: (id) => ({ roomPill, lobby, app }[id] || null),
        lobby, app,
        roomId: null, roomCode: null, joinCode: null, accountId: 'acc1',
        session: null, state: null, eventSource: null, remotePollTimer: null,
        remotePollBusy: false, isTryCloudflare: false, renderedChatSignature: 'old',
        setStatus: (m) => statuses.push(m),
        alert: (m) => alerts.push(m),
        replaceRoomHistory() {},
        setName() {},
        currentName: () => 'Drift',
        displayRoomLabel: () => 'Room 42',
        loadSavedSession: () => null,
        saveRoomSession: (...args) => savedSessions.push(args),
        sessionKey: (id) => `sess:${id}`,
        storage: { remove: (k) => removedKeys.push(k) },
        updateServerClock: (...args) => clockUpdates.push(args),
        render: () => rendered.push(ctx.state?.revision),
        ensurePlayer(vid) { ctx._ensuredVideo = vid; },
        leaveRoom: (reason) => { leftReasons.push(reason); ctx.roomId = null; ctx.session = null; },
        playbackAuthorityKey: (st) => `${st?.hostId || ''}:${st?.revision || 0}`,
        syncPlaybackForAuthorityChange: (before) => syncedPlayback.push(before),
        syncPlayer: () => syncedPlayback.push('syncPlayer'),
        fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
        ...overrides,
    };
    ctx.window = ctx;
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(ROOM_CONN_FILE, 'utf8'), ctx, { filename: ROOM_CONN_FILE });
    return {
        ctx, statuses, alerts, leftReasons, clockUpdates, savedSessions, removedKeys,
        eventSources, rendered, syncedPlayback, roomPill, lobby, app, winListeners, docListeners,
    };
}

test('join validates room id, handles failure cleanup, joins cleanly, and opens SSE', async () => {
    const fetchLog = [];
    const env = loadRoomConnection({
        loadSavedSession: () => ({ memberId: 'old-m' }),
        fetch: async (url, init) => {
            fetchLog.push({ url, method: init?.method || 'GET' });
            if (url.includes('/BAD')) return { ok: false, status: 404, json: async () => ({ error: 'Not found' }) };
            if (url.endsWith('/ping')) return { ok: true, status: 200, json: async () => ({ serverTime: 5000, serverReceivedAt: 4999 }) };
            return {
                ok: true, status: 200,
                json: async () => ({
                    session: { roomId: 'ROOM42', memberId: 'm42', publicId: 'pub42', joinCode: 'J42' },
                    state: {
                        roomId: 'ROOM42', roomCode: 'J42', joinCode: 'J42', hostId: 'pub42',
                        revision: 5, serverTime: 4000, members: [{ id: 'pub42' }],
                        source: { kind: 'youtube', videoId: 'vid12345678' },
                    },
                }),
            };
        },
    });

    // Invalid code rejected
    assert.equal(await env.ctx.join('!@', 'Drift'), false);
    assert.match(env.alerts[0], /valid room code/i);

    // 404 removes stale saved session
    assert.equal(await env.ctx.join('BAD', 'Drift', null, { quiet: true }), false);
    assert.deepEqual(env.removedKeys, ['sess:BAD']);

    // Successful join populates state, UI, SSE, ping, and ensures YouTube player
    assert.equal(await env.ctx.join('room42', 'Drift'), true);
    assert.equal(env.ctx.roomId, 'ROOM42');
    assert.equal(env.lobby.hidden, true);
    assert.equal(env.app.hidden, false);
    assert.equal(env.ctx._ensuredVideo, 'vid12345678');
    assert.equal(env.eventSources.length, 1);
    assert.ok(env.clockUpdates.length >= 1);

    // applyIncomingRoomState rejects stale revision & accepts newer revision
    assert.equal(env.ctx.applyIncomingRoomState({ roomId: 'OTHER', revision: 99 }), false);
    assert.equal(env.ctx.applyIncomingRoomState({ roomId: 'ROOM42', revision: 4, serverTime: 9000 }), false);
    assert.equal(env.ctx.applyIncomingRoomState({ roomId: 'ROOM42', revision: 5, serverTime: 3999 }), false);
    assert.equal(env.ctx.applyIncomingRoomState({ roomId: 'ROOM42', revision: 6, serverTime: 4100, hostId: 'pub42' }), true);

    // SSE message updates state, onopen updates status, room-deleted leaves room
    const sse = env.eventSources[0];
    sse.onopen();
    assert.equal(env.statuses.at(-1), 'Connected');
    sse.onmessage({ data: JSON.stringify({ type: 'state', state: { roomId: 'ROOM42', revision: 7, serverTime: 4200, hostId: 'pub42' } }) });
    assert.equal(env.ctx.state.revision, 7);
    sse.onmessage({ data: JSON.stringify({ type: 'room-deleted' }) });
    assert.deepEqual(env.leftReasons, ['Room deleted by the host.']);
});

test('SSE error falls back to state polling, 401 rejoins, 410 leaves, and focus skips healthy rejoin', async () => {
    let pollStep = 0;
    const ackBodies = [];
    const env = loadRoomConnection({
        roomId: 'ROOM9', roomCode: 'R9', joinCode: 'R9',
        session: { roomId: 'ROOM9', memberId: 'm9', publicId: 'pub9' },
        state: {
            roomId: 'ROOM9', hostId: 'pub9', revision: 2, serverTime: 1000,
            members: [{ id: 'pub9' }],
            linkedSourceActive: true,
            source: { kind: 'media' },
            maintenanceUpdate: {
                build: 'b1', generation: '11111111-2222-3333-4444-555555555555', expiresAt: 1000 + 60000,
            },
        },
        WatchFusionRoomUpdate: {
            build: 'b1',
            observe: () => false,
            acknowledge: async (_st, _r, _m, linked, sendFn) => sendFn({ linked, ok: true }),
        },
        watchFusionLinkedTab: {
            active: () => true,
            restore: async () => true,
            revalidate: async () => true,
        },
        fetch: async (url) => {
            if (url.endsWith('/maintenance-ready')) {
                ackBodies.push(url);
                return { ok: true, status: 200, json: async () => ({ ok: true }) };
            }
            if (url.endsWith('/state')) {
                pollStep += 1;
                if (pollStep === 1) return { ok: false, status: 401, json: async () => ({}) };
                return { ok: false, status: 410, json: async () => ({}) };
            }
            if (url.endsWith('/join')) {
                return {
                    ok: true, status: 200,
                    json: async () => ({
                        session: { roomId: 'ROOM9', memberId: 'm9b', publicId: 'pub9' },
                        state: { roomId: 'ROOM9', hostId: 'pub9', revision: 3, serverTime: 1200, members: [{ id: 'pub9' }], source: { kind: 'media' } },
                    }),
                };
            }
            if (url.endsWith('/ping')) {
                return { ok: false, status: 401, json: async () => ({}) };
            }
            return { ok: true, status: 200, json: async () => ({}) };
        },
    });

    // Maintenance update acknowledgement validates linked host + posts ready
    const ack = await env.ctx.acknowledgeRoomUpdate();
    assert.equal(ack.ok, true);
    assert.equal(ackBodies.length, 1);

    // Ping 401 triggers bounded resumeRoomSession
    await env.ctx.pingServerClock(true);
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(env.ctx.session.memberId, 'm9b');

    // Healthy focus skips redundant resumeRoomSession
    const prevStatuses = env.statuses.length;
    env.winListeners.focus.forEach((fn) => fn());
    assert.equal(env.statuses.length, prevStatuses);

    // SSE error transitions to polling; first poll 401 rejoins, second poll 410 leaves room
    env.ctx.startSseEvents();
    env.eventSources.at(-1).onerror();
    await new Promise((r) => setTimeout(r, 15));
    assert.ok(env.ctx._intervals.length >= 1);
    await env.ctx._intervals.at(-1)();
    assert.ok(env.leftReasons.some((r) => /no longer active/i.test(r)));
});
