'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

test('WatchFusion browser-extension/live-peer.js: publisher, viewer, ICE queue, stats diagnostics, audioSyncSample & reconnect', async () => {
    const sockets = [];
    const peers = [];
    const statuses = [];
    const clocks = [];
    const audioSyncs = [];
    const metadatas = [];
    const controls = [];
    const streams = [];
    let readyCount = 0;
    let tid = 0;
    const timers = new Map();

    class FakeWS {
        constructor(url) {
            this.url = String(url);
            this.readyState = 0;
            this.sent = [];
            this.closedWith = null;
            sockets.push(this);
        }
        send(raw) { this.sent.push(JSON.parse(raw)); }
        open() { this.readyState = 1; this.onopen?.(); }
        msg(data) { this.onmessage?.({ data: typeof data === 'string' ? data : JSON.stringify(data) }); }
        close(code = 1000, reason = '') {
            this.readyState = 3;
            this.closedWith = { code, reason };
            this.onclose?.({ code, reason });
        }
    }

    class FakeMediaStream {
        constructor(tracks = []) { this._tracks = tracks; }
        getTracks() { return this._tracks; }
        getAudioTracks() { return this._tracks.filter((t) => t.kind === 'audio'); }
    }

    class FakeRTCPeerConnection {
        constructor(cfg) {
            this.cfg = cfg;
            this.connectionState = 'new';
            this.senders = [];
            this.remoteDescription = null;
            this.localDescription = null;
            this.addedIce = [];
            this.closed = false;
            this._stats = new Map([
                ['out-v', { type: 'outbound-rtp', kind: 'video', framesEncoded: 120, totalEncodeTime: 1.5, qualityLimitationReason: 'none', bytesSent: 50000, retransmittedPacketsSent: 0 }],
                ['in-v', { type: 'inbound-rtp', kind: 'video', framesDecoded: 118, framesDropped: 2, jitter: 0.01, jitterBufferDelay: 1.2, jitterBufferTargetDelay: 0.06, jitterBufferMinimumDelay: 0.02, jitterBufferEmittedCount: 60, framesPerSecond: 30, packetsLost: 0, concealedSamples: 0, insertedSamplesForDeceleration: 0, estimatedPlayoutTimestamp: 1000, totalProcessingDelay: 0.5 }],
                ['in-a', { type: 'inbound-rtp', kind: 'audio', framesDecoded: 200, framesDropped: 0, jitter: 0.005, jitterBufferDelay: 2.0, jitterBufferTargetDelay: 0.06, jitterBufferMinimumDelay: 0.02, jitterBufferEmittedCount: 100, framesPerSecond: 50, packetsLost: 0, concealedSamples: 1, insertedSamplesForDeceleration: 0, estimatedPlayoutTimestamp: 1700000000000, totalProcessingDelay: 0.2 }],
                ['cp', { type: 'candidate-pair', state: 'succeeded', nominated: true, currentRoundTripTime: 0.012, availableOutgoingBitrate: 8000000 }],
            ]);
            peers.push(this);
        }
        addTrack(track) {
            const sender = {
                track,
                params: { encodings: [{}] },
                replaced: [],
                getParameters() { return this.params; },
                async setParameters(p) { this.params = p; },
                async replaceTrack(t) { this.track = t; this.replaced.push(t); },
            };
            this.senders.push(sender);
            return sender;
        }
        getSenders() { return this.senders; }
        async createOffer() { return { type: 'offer', sdp: 'v=0-offer' }; }
        async createAnswer() { return { type: 'answer', sdp: 'v=0-answer' }; }
        async setLocalDescription(d) { this.localDescription = d; }
        async setRemoteDescription(d) { this.remoteDescription = d; }
        async addIceCandidate(c) { this.addedIce.push(c); }
        async getStats() { return this._stats; }
        close() { this.closed = true; }
    }

    const ctx = vm.createContext({
        Object, Array, Map, Set, String, Number, Boolean, Math, Date, JSON, URL, Promise, Error,
        WebSocket: FakeWS,
        MediaStream: FakeMediaStream,
        RTCPeerConnection: FakeRTCPeerConnection,
        setInterval: () => ++tid,
        clearInterval: () => {},
        setTimeout: (fn) => { const id = ++tid; timers.set(id, fn); return id; },
        clearTimeout: (id) => { timers.delete(id); },
    });
    ctx.globalThis = ctx;
    const abs = path.join(ROOT, 'tools/WatchFusion/browser-extension/live-peer.js');
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });

    // 1. Publisher flow: HTTPS -> wss, join, ready, viewer offer + tuneSender, replaceVideoTrack, diagnostics
    const videoTrack1 = { kind: 'video', id: 'v1' };
    const audioTrack1 = { kind: 'audio', id: 'a1' };
    const pub = new ctx.WatchFusionLivePeer({
        base: 'https://wf.local:3000',
        id: 'chan-1',
        token: 'tok-1',
        roomId: 'room-1',
        memberId: 'host-1',
        stream: new FakeMediaStream([videoTrack1, audioTrack1]),
        maxVideoBitrate: 4000000,
        maxVideoFramerate: 60,
        onStatus: (m) => statuses.push(m),
        onReady: () => { readyCount += 1; },
        onClock: (m, now) => clocks.push([m, now]),
        onAudioSync: (m) => audioSyncs.push(m),
        onMetadata: (m) => metadatas.push(m),
        onControl: (a, v) => controls.push([a, v]),
    });
    assert.match(sockets[0].url, /^wss:\/\/wf\.local:3000\/live-ws$/);
    sockets[0].open();
    assert.equal(sockets[0].sent[0].role, 'publisher');

    await pub.receive({ type: 'ready', peer: 'host-peer', iceServers: [{ urls: 'stun:local' }] });
    assert.equal(readyCount, 1);
    assert.equal(sockets[0].sent[1].type, 'ping');

    await pub.receive({ type: 'pong', sentAt: 100 });
    await pub.receive({ type: 'status', status: 'Live ready' });
    await pub.receive({ type: 'audio-sync', drift: 4 });
    await pub.receive({ type: 'metadata', metadata: { title: 'Ep 1' } });
    await pub.receive({ type: 'control', action: 'pause', value: true });
    assert.equal(clocks.length, 1);
    assert.equal(audioSyncs.length, 1);
    assert.equal(metadatas[0].title, 'Ep 1');
    assert.deepEqual(controls[0], ['pause', true]);

    // Viewer joins -> publisher creates offer and tunes video sender
    await pub.receive({ type: 'viewer', peer: 'v-peer-1' });
    assert.equal(peers.length, 1);
    const vSender = peers[0].senders.find((s) => s.track.kind === 'video');
    assert.equal(vSender.params.encodings[0].maxBitrate, 4000000);
    assert.equal(vSender.params.encodings[0].maxFramerate, 60);
    assert.equal(sockets[0].sent.at(-1).signal.description.type, 'offer');

    // Replace video track updates existing peer sender
    const videoTrack2 = { kind: 'video', id: 'v2' };
    await pub.replaceVideoTrack(videoTrack2);
    assert.equal(vSender.track.id, 'v2');

    // ICE candidate & connected state & diagnostics + audioSyncSample + helper sends
    peers[0].onicecandidate({ candidate: { toJSON: () => ({ candidate: 'c1' }) } });
    assert.equal(sockets[0].sent.at(-1).signal.candidate.candidate, 'c1');
    peers[0].connectionState = 'connected';
    peers[0].onconnectionstatechange();
    assert.ok(statuses.includes('Live · connected'));

    const diag = await pub.diagnostics();
    assert.equal(diag[0].outboundVideo.framesEncoded, 120);
    assert.equal(diag[0].inboundVideo.framesDecoded, 118);
    assert.equal(diag[0].inboundAudio.framesDecoded, 200);
    assert.equal(diag[0].route.currentRoundTripTime, 0.012);

    const sample = await pub.audioSyncSample();
    assert.equal(sample.estimatedPlayoutTimestamp, 1700000000000);
    assert.equal(sample.jitterBufferDelayMs, 20);
    assert.equal(pub.control('seek', 12), true);
    pub.syncAudio(sample);
    pub.metadata({ title: 'Ep 2' });
    await pub.receive({ type: 'left', peer: 'v-peer-1' });
    assert.equal(peers[0].closed, true);
    pub.stop();

    // 2. Viewer flow: queues early ICE candidate, answers offer, applies jitterBufferTarget, handles invalid JSON & failed peer reconnect
    const viewer = new ctx.WatchFusionLivePeer({
        base: 'http://wf.local:3000',
        id: 'chan-1',
        token: 'tok-2',
        jitterBufferTargetMs: 120,
        onStatus: (m) => statuses.push(m),
        onStream: (s) => streams.push(s),
    });
    const vSock = sockets.at(-1);
    vSock.open();
    assert.equal(vSock.sent[0].role, 'viewer');

    // ICE candidate before remoteDescription is queued, then flushed on offer
    await viewer.receive({ type: 'signal', peer: 'pub-1', signal: { candidate: { candidate: 'early-ice' } } });
    const vPeer = peers.at(-1);
    assert.equal(vPeer.addedIce.length, 0);
    await viewer.receive({ type: 'signal', peer: 'pub-1', signal: { description: { type: 'offer', sdp: 'v=0' } } });
    assert.equal(vPeer.addedIce.length, 1);
    assert.equal(vSock.sent.at(-1).signal.description.type, 'answer');

    // ontrack sets jitterBufferTarget and forwards stream
    const receiver = { jitterBufferTarget: 0 };
    const fakeStream = { id: 'stream-1' };
    vPeer.ontrack({ receiver, streams: [fakeStream] });
    assert.equal(receiver.jitterBufferTarget, 120);
    assert.equal(streams[0].id, 'stream-1');

    // Invalid JSON closes socket with 4002 and schedules reconnect
    vSock.msg('{not-json');
    assert.equal(vSock.closedWith.code, 4002);
    assert.ok(timers.size >= 1);
    const retryFn = [...timers.values()].at(-1);
    retryFn();
    assert.equal(sockets.length, 3);
    viewer.stop();
});
