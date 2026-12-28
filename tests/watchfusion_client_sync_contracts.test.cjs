const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const SYNC_LOG_PATH = path.join(ROOT, 'tools/WatchFusion/public/client/sync-room-log.js');

function makeElement(id = '') {
    const listeners = {};
    return {
        id,
        open: true,
        value: '',
        textContent: '',
        hidden: false,
        disabled: false,
        className: '',
        selectionStart: 0,
        selectionEnd: 0,
        style: {},
        addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
        dispatch(type, ev = {}) { return Promise.all((listeners[type] || []).map(fn => fn(ev))); },
        focus() {},
        select() { this.selectionStart = 0; this.selectionEnd = this.value.length; },
        after() {},
        children: [],
        appendChild(child) { this.children.push(child); },
        remove() {},
        setAttribute() {},
    };
}

function createSyncLogHarness(downloadApi = {}) {
    let perfNow = 10000;
    let serverNow = 100000;
    const elements = {
        syncRoomLog: makeElement('syncRoomLog'),
        syncRoomLogText: makeElement('syncRoomLogText'),
        syncRoomLogCopy: makeElement('syncRoomLogCopy'),
        syncRoomLogClear: makeElement('syncRoomLogClear'),
        syncRoomLogCount: makeElement('syncRoomLogCount'),
    };
    const docListeners = {};
    const state = {
        hostId: 'host-1',
        linkedSourceActive: true,
        presentationEpoch: 1,
        playoutSegment: 2,
        roomAudioPinned: true,
        source: { videoId: 'vid-abc', title: 'Track https://example.com/secret Live' },
        playback: { position: 20, projectedAt: 100000, rate: 1, paused: false, ended: false, volume: 80, muted: false },
        members: [{ id: 'host-1', name: 'HostPC' }, { id: 'view-1', name: 'LivingTV' }],
    };
    const linkedMeta = {
        title: 'Demo Song https://youtu.be/xyz',
        pageUrl: 'https://music.example/watch?v=1',
        index: 1,
        queueLength: 5,
        duration: 180,
        currentTime: 20,
        sampledAt: Date.now(),
        tabMuted: true,
        paused: false,
        sampleClock: 'server-qualified',
        relayAgeGapMs: 4,
        sourcePlayerSilenced: true,
        volume: 0.5,
    };
    const windowObj = {
        parent: null,
        watchFusionLinkedTab: { active: () => true, metadata: () => linkedMeta },
        WatchFusionPrecisionPolicy: { comparisonPosition: (peer) => peer.positionMs },
        watchFusionPlayout: {
            status: () => ({ reference: 'linked-tab' }),
            sourceErrorMs: (peer) => peer.positionMs - peer.roomPositionMs,
        },
        WatchFusionHostPeerRecovery: { diagnostics: () => ({ outcome: 'settled', stage: 'done', attempts: 1 }) },
        WatchFusionHostSourceConverge: { diagnostics: () => ({ outcome: 'settled', attempts: 1, residualMs: 5 }) },
        WatchFusionFreezeTelemetry: { capture: () => ({ state: 'healthy', guard: '', owner: 'none', transition: false }), reset() {} },
        WatchFusionZeroConverge: {
            version: 'v1',
            diagnostics: () => ({ reason: 'locked', pulses: 2, strikes: 0, medianMs: 4, madMs: 1, active: false, actuator: { verdict: 'verified', verificationReason: 'settled', residualMs: 4 } }),
        },
        watchFusionViewerArbiter: { snapshot: () => ({ locked: true, timelineErrorMs: 5, reason: 'locked', model: { rateHonored: true, rateGain: 1 } }) },
        WatchFusionSensorProvenance: {
            activityEvidence: ({ rows }) => ({ localParticipation: 'active', sourceContinuity: rows.length > 1 ? 'viewer-source-within-50' : 'source-unverified', coverageGapMs: 0 }),
        },
        watchFusionPresentation: { build: 'wf-06jid', serverBuild: () => 'wf-06jid' },
        navigator: {},
    };
    windowObj.parent = windowObj;

    const ctx = vm.createContext({
        ...downloadApi,
        window: windowObj,
        document: {
            hidden: false,
            activeElement: null,
            body: { appendChild() {} },
            getElementById: (id) => elements[id] || null,
            createElement: (tag) => makeElement(tag),
            addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); },
            removeEventListener() {},
        },
        navigator: windowObj.navigator,
        performance: { now: () => perfNow },
        Date,
        setTimeout: (fn) => { fn(); return 1; },
        clearTimeout() {},
        roomId: 'room-42',
        session: { memberId: 'host-1', publicId: 'host-1' },
        state,
        isHost: () => true,
        estimatedServerNow: () => serverNow,
        ytPlayer: { getPlaybackRate: () => 1, getAvailablePlaybackRates: () => [0.5, 1, 1.25] },
        console,
    });
    vm.runInContext(fs.readFileSync(SYNC_LOG_PATH, 'utf8'), ctx, { filename: SYNC_LOG_PATH });
    return {
        api: ctx.window.watchFusionRoomSyncLog,
        elements,
        state,
        linkedMeta,
        ctx,
        setPerfNow: (v) => { perfNow = v; },
        setServerNow: (v) => { serverNow = v; },
    };
}

function makePeer(id, offsetMs, overrides = {}) {
    return Object.assign({
        member: id,
        playing: true,
        buffering: false,
        ready: true,
        sampledAt: 99800,
        positionMs: 20000 + offsetMs,
        roomPositionMs: 20000,
        targetPositionMs: 20000,
        rate: 1,
        rttMs: 12,
        sourceAgeMs: 100,
        startupWaitMs: 400,
        startupPhase: 'fine-locked',
        audioReadiness: 'unlocked',
        corrections: 1,
        audible: true,
        clientBuild: 'wf-06jid',
        sensor: { domain: 'media', heldMs: 0, cadenceMs: 250, clockBoundMs: 15, clockState: 'bounded', timelineState: 'advancing', timelineRatePct: 100, audibleOutput: 'player' },
    }, overrides);
}

test('a large manual export saves the captured JSON once and releases its download URL', async () => {
    const downloads = [], revoked = [];
    let file;
    const { ctx, elements } = createSyncLogHarness({ Blob, URL: {
        createObjectURL(blob) { file = blob; return 'blob:fixture'; }, revokeObjectURL: url => revoked.push(url)
    } });
    const save = elements.syncRoomLog.children.find(el => el.id === 'syncRoomLogSave');
    assert.ok(save?.hidden);
    const payload = { generatedAt: '2026-01-01T10:00:00Z', snapshots: [{ text: 'x'.repeat(270000) }], events: [] };
    ctx.window.WatchFusionSoloDiagnostics = { active: () => true, payload: () => payload,
        logView: () => ({ display: 'summary', count: 1 }) };
    ctx.document.createElement = tag => ({ ...makeElement(tag), click() { downloads.push([this.href, this.download]); } });
    await elements.syncRoomLogCopy.dispatch('click');
    assert.equal(save.hidden, false);
    payload.snapshots[0].text = 'later activity';
    await save.dispatch('click');
    await save.dispatch('click');
    assert.equal(file.type, 'application/json');
    assert.equal(JSON.parse(await file.text()).snapshots[0].text.length, 270000);
    assert.deepEqual(downloads, [['blob:fixture', 'WatchFusion-Room-2026-01-01T10-00-00Z.json']]);
    assert.deepEqual(revoked, ['blob:fixture']);
    assert.equal(save.hidden, true);
});

test('sync-room-log observes aligned peers, redacts song URLs, qualifies plateau, and exports v3 trace', () => {
    const h = createSyncLogHarness();
    const coord = { reference: 'linked-tab', source: 'live', sourceReferenceAt: 99700, uncertaintyMs: 20, timingVersion: 'v13.10.8', phaseMs: 4 };
    const roster = { members: 2, reporting: 2, rejections: { stale: 1 } };

    // Feed 6 steady samples across 25 seconds to qualify stable-timeline-offset plateau.
    for (let i = 0; i < 6; i++) {
        const now = 100000 + i * 5000;
        h.setServerNow(now);
        h.setPerfNow(10000 + i * 5000);
        h.state.playback.projectedAt = now;
        h.linkedMeta.sampledAt = Date.now();
        h.api.observe(
            [makePeer('host-1', 10, { sampledAt: now - 100 }), makePeer('view-1', 25, { sampledAt: now - 100 })],
            { ...coord, sourceReferenceAt: now - 100 },
            roster,
            i === 0 ? [{ id: 'ev1', kind: 'reload', device: 'TV https://bad.link', at: now, segment: 2, step: 1, errorMs: 120 }] : [],
        );
    }

    const payload = JSON.parse(h.api.export());
    assert.equal(payload.format, 'WatchFusion room sync trace v3');
    assert.equal(payload.snapshots.length, 6);
    const last = payload.snapshots.at(-1);
    assert.equal(last.groupPhase, 'aligned');
    assert.equal(last.fullRoomPhase, 'full-room-within-50');
    assert.equal(last.linkedSourceEvidence.mode, 'live-linked-source');
    assert.equal(last.linkedSourceEvidence.audioRoute, 'room-player');
    assert.equal(last.playbackPlateau.state, 'stable-timeline-offset');
    assert.equal(last.playbackPlateau.targetBand, 'within-50');
    assert.equal(last.song.title, 'Demo Song [link]');
    assert.equal(last.song.playlistIndex, 2);
    assert.equal(last.song.playlistTotal, 5);
    assert.equal(last.song.remainingMs, 160000);
    assert.equal(payload.trackSummaries[0].qualifiedWithin50, 6);
    assert.equal(payload.events.some((e) => e.kind === 'remote-decoder-reload' && e.device === 'TV [link]'), true);
    assert.match(h.elements.syncRoomLogText.value, /aligned/);
    assert.match(h.elements.syncRoomLogCount.textContent, /6 snapshots/);
});

test('sync-room-log detects peer anomalies, burst notes, scope resets, and clear button', () => {
    const h = createSyncLogHarness();
    h.api.note('zero-converge-pulse', { reason: 'trim', errorMs: 35, badKey: 'ignored', badVal: 'INVALID SPACE' });
    h.api.note('disallowed-kind', { reason: 'nope' });

    // Trigger burst sampling window + multiple peer anomaly signals.
    h.setServerNow(100000);
    h.setPerfNow(12500);
    assert.equal(h.api.wantsSample(), true);
    h.linkedMeta.tabMuted = false;
    h.api.observe(
        [
            makePeer('host-1', 100, { sampledAt: 96000, rate: 1.5, corrections: 2, audible: true, seekHealth: { recoveryAttempts: 1, lastRecoveryBiasMs: 50 }, sensor: { domain: 'media', heldMs: 500, clockBoundMs: 20, clockState: 'bounded', timelineState: 'held', audibleOutput: 'both' } }),
            makePeer('view-1', 220, { sampledAt: 99900, buffering: true, startupPhase: 'decoder-stalled', audioReadiness: 'needs-gesture', recentCorrection: 'tv-decoder-settling', decoderRecovery: { outcome: 'terminal-recovery-spent', steps: 2, stallMs: 7000 } }),
        ],
        { reference: 'linked-tab', source: 'live', sourceReferenceAt: 99900, uncertaintyMs: 20 },
        { members: 2, reporting: 2 },
    );

    const payload = JSON.parse(h.api.export());
    assert.equal(payload.events.some((e) => e.kind === 'zero-converge-pulse' && e.errorMs === 35 && !('badKey' in e)), true);
    assert.equal(payload.events.some((e) => e.kind === 'disallowed-kind'), false);
    const hostPeer = payload.snapshots[0].peers.find((p) => p.role === 'host');
    const viewPeer = payload.snapshots[0].peers.find((p) => p.role === 'viewer');
    assert.ok(hostPeer.signals.includes('STALE_PLAYER_REPORT'));
    assert.ok(hostPeer.signals.includes('POSITION_HELD'));
    assert.ok(hostPeer.signals.includes('PLAYBACK_RATE_MISMATCH'));
    assert.ok(hostPeer.signals.includes('POSSIBLE_DOUBLE_LAPTOP_AUDIO'));
    assert.ok(hostPeer.signals.includes('KEYFRAME_RECOVERY_1'));
    assert.ok(viewPeer.signals.includes('BUFFERING'));
    assert.ok(viewPeer.signals.includes('DECODER_PROGRESS_UNVERIFIED'));
    assert.ok(viewPeer.signals.includes('AUDIO_GESTURE_REQUIRED'));
    assert.equal(viewPeer.correctionOwner, 'bounded-decoder-rescue');
    assert.equal(payload.snapshots[0].linkedSourceEvidence.audioRoute, 'double-audio-risk');

    // Clear resets snapshots and events cleanly.
    h.elements.syncRoomLogClear.dispatch('click');
    assert.equal(h.elements.syncRoomLogCount.textContent, '0 snapshots · 0 transitions');
    assert.equal(h.elements.syncRoomLogText.value, '');
    const cleared = JSON.parse(h.api.export());
    assert.equal(cleared.snapshots.length, 0);
    assert.equal(cleared.events.length, 0);
});
