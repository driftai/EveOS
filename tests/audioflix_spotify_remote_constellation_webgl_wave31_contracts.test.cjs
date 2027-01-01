'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

test('audioflix.spotify.remote: relay handshake, pairing approval, command send, expiry disconnect & cooldown', async () => {
    const winListeners = new Map();
    const docListeners = new Map();
    const iframes = [];
    const postedToIframe = [];
    const openedWindows = [];
    const storageMap = new Map();
    const sessionMap = new Map();

    class FakePort {
        constructor() { this.sent = []; this.closed = false; this.onmessage = null; }
        start() {}
        postMessage(msg) { this.sent.push(msg); }
        close() { this.closed = true; }
    }
    const channels = [];
    class FakeMessageChannel {
        constructor() {
            this.port1 = new FakePort();
            this.port2 = new FakePort();
            channels.push(this);
        }
    }

    const win = {
        __EveAudioflixSpotifyRelayReadyTimeoutMs: 250,
        __EveAudioflixSpotifyUnavailableCooldownMs: 1000,
        EveAudioflixState: { ensure: () => ({ nativeBridgeBase: 'http://127.0.0.1:8765', libraryScopeId: 'scope-1' }) },
        EveAudioflixSpotifyStatusWatch: { isCurrentState: () => true },
        addEventListener: (t, fn) => { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
        removeEventListener: (t, fn) => { if (winListeners.has(t)) winListeners.set(t, winListeners.get(t).filter((f) => f !== fn)); },
        open: (...args) => { openedWindows.push(args); return { closed: false }; }
    };
    const doc = {
        visibilityState: 'visible',
        documentElement: {
            appendChild(el) {
                iframes.push(el);
                return el;
            }
        },
        createElement(tag) {
            const listeners = new Map();
            return {
                tagName: tag.toUpperCase(), hidden: false, tabIndex: 0, src: '',
                setAttribute() {},
                addEventListener: (t, fn) => { listeners.set(t, fn); },
                emit: (t) => listeners.get(t)?.(),
                remove() { this.removed = true; },
                contentWindow: {
                    postMessage: (msg, origin, transfer) => postedToIframe.push({ msg, origin, transfer })
                }
            };
        },
        addEventListener: (t, fn) => { if (!docListeners.has(t)) docListeners.set(t, []); docListeners.get(t).push(fn); }
    };

    const abs = path.join(ROOT, 'js/modules/features/audioflix/audioflix.spotify.remote.js');
    const ctx = vm.createContext({
        window: win, document: doc, URL,
        location: { protocol: 'http:', origin: 'http://127.0.0.1:8765', pathname: '/index.html' },
        localStorage: { getItem: (k) => storageMap.get(k) ?? null, setItem: (k, v) => storageMap.set(k, String(v)), removeItem: (k) => storageMap.delete(k) },
        sessionStorage: { getItem: (k) => sessionMap.get(k) ?? null, setItem: (k, v) => sessionMap.set(k, String(v)) },
        crypto: { randomUUID: () => 'uuid-1' },
        MessageChannel: FakeMessageChannel,
        setTimeout, clearTimeout, setInterval: () => 1, clearInterval: () => {}
    });
    ctx.globalThis = ctx;
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });

    const remote = win.EveAudioflixSpotifyRemote;
    assert.equal(remote.ready, true);
    const updates = [];
    const unsub = remote.subscribe((v) => updates.push(v));

    // 1. Connect -> iframe error marks unavailable cooldown -> retry clears cooldown
    const pFail = remote.connect();
    iframes.at(-1).emit('error');
    await assert.rejects(() => pFail, /Could not load/);
    assert.equal(remote.snapshot().status, 'unavailable');

    // Visibility change clears unavailable cache
    docListeners.get('visibilitychange')?.forEach((fn) => fn());
    assert.equal(remote.snapshot().status, 'idle');

    // 2. Connect -> relay ready -> pairing-required -> openApproval -> waitUntilReady -> ready
    const pPair = remote.retry();
    const activeIframe = iframes.at(-1);
    for (const fn of winListeners.get('message') || []) {
        fn({ source: activeIframe.contentWindow, origin: 'http://127.0.0.1:8765', data: { type: 'eveos:spotify-relay-ready', protocolVersion: 1 } });
    }
    await new Promise((r) => setImmediate(r));
    assert.equal(postedToIframe.at(-1).msg.type, 'eveos:spotify-relay-connect');
    const port1 = channels.at(-1).port1;
    port1.onmessage({ data: { type: 'pairing-required', code: 'PAIR-9', approvalUrl: 'http://127.0.0.1:8765/approve' } });
    const pairSnap = await pPair;
    assert.equal(pairSnap.approvalRequired, true);
    assert.equal(remote.openApproval(), true);
    assert.equal(openedWindows.length, 1);

    // Send while awaiting approval returns approvalRequired payload
    const blockedSend = await remote.send('play');
    assert.equal(blockedSend.ok, false);
    assert.equal(blockedSend.approvalRequired, true);

    // Transition to ready resolves waitUntilReady
    const pReady = remote.waitUntilReady(5000);
    port1.onmessage({ data: { type: 'ready', clientId: 'client-1', mode: 'direct' } });
    const readySnap = await pReady;
    assert.equal(readySnap.connected, true);

    // 3. Send status command & receive result
    const pStatus = remote.status();
    const cmdMsg = port1.sent.at(-1);
    assert.equal(cmdMsg.command.action, 'status');
    port1.onmessage({ data: { type: 'result', requestId: cmdMsg.requestId, result: { ok: true, engine: 'edge', playing: true } } });
    const st = await pStatus;
    assert.equal(st.playing, true);
    assert.equal(remote.snapshot().lastState.engine, 'edge');

    // 4. Authorization expired result retires grant & disconnects
    const pExp = remote.send('pause');
    const expMsg = port1.sent.at(-1);
    port1.onmessage({ data: { type: 'result', requestId: expMsg.requestId, result: { ok: false, authorizationExpired: true } } });
    const expRes = await pExp;
    assert.equal(expRes.authorizationExpired, true);
    assert.equal(remote.snapshot().connected, false);

    // 5. Connection error path + pagehide cleanup
    const pErr = remote.connect({ force: true });
    for (const fn of winListeners.get('message') || []) {
        fn({ source: iframes.at(-1).contentWindow, origin: 'http://127.0.0.1:8765', data: { type: 'eveos:spotify-relay-ready', protocolVersion: 1 } });
    }
    await new Promise((r) => setImmediate(r));
    channels.at(-1).port1.onmessage({ data: { type: 'connection-error', message: 'relay offline' } });
    await assert.rejects(() => pErr, /relay offline/);

    winListeners.get('pagehide')?.forEach((fn) => fn());
    unsub();
    assert.ok(updates.length >= 4);
});

test('constellation-map webgl three effects: SolarisEffect & TokamakEffect updateFrame & resize contracts', () => {
    class StubThreeSceneEffect {
        constructor() {
            this.running = true;
            this.pointer = { x: 0.8, y: 0.2 };
            this.fxValues = { glow: 1.5, speed: 2.0, parallax: 1.2 };
        }
        getFxValue(k) { return this.fxValues[k]; }
        updatePointerIdle(t) { this._idleT = t; }
    }
    const win = {
        innerWidth: 1280,
        innerHeight: 720,
        devicePixelRatio: 2,
        EveConstellationMap: { _fxBase: { ThreeSceneEffect: StubThreeSceneEffect, NOISE_GLSL: '' } }
    };
    const abs = path.join(ROOT, 'js/modules/features/constellation-map/constellation-map.fx.effects.webgl.three.js');
    const ctx = vm.createContext({ window: win, Math });
    ctx.globalThis = ctx;
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });

    const { SolarisEffect, TokamakEffect } = win.EveConstellationMap._fxWebGlThree;
    assert.equal(typeof SolarisEffect, 'function');
    assert.equal(typeof TokamakEffect, 'function');

    // SolarisEffect.updateFrame updates shader uniforms, rotation, camera parallax, bloom & afterimage
    const sol = new SolarisEffect();
    let lookedAt = null;
    sol.coreMat = { uniforms: { time: { value: 0 } } };
    sol.shellMat = { uniforms: { time: { value: 0 } } };
    sol.coreGroup = { rotation: { x: 0, y: 0 } };
    sol.camera = { position: { x: 0, y: 10, z: 120 }, lookAt: (...a) => { lookedAt = a; } };
    sol.bloomPass = { strength: 0 };
    sol.afterimage = { uniforms: { damp: { value: 0 } } };
    sol.updateFrame(3.0);
    assert.equal(sol.coreMat.uniforms.time.value, 6.0);
    assert.equal(sol.shellMat.uniforms.time.value, 6.0);
    assert.ok(sol.coreGroup.rotation.y > 0);
    assert.deepEqual(lookedAt, [0, 0, 0]);
    assert.ok(Math.abs(sol.bloomPass.strength - (0.9 + 1.5 * 0.7)) < 1e-6);
    assert.ok(sol.afterimage.uniforms.damp.value >= 0.82);

    // TokamakEffect.resize & updateFrame
    const tok = new TokamakEffect();
    let projUpdated = 0, compSized = null, rendSized = null;
    tok.renderer = { setPixelRatio() {}, setSize: (w, h) => { rendSized = [w, h]; } };
    tok.camera = { aspect: 1, position: { x: 0, y: 0, z: 150 }, updateProjectionMatrix: () => { projUpdated += 1; }, lookAt() {} };
    tok.composer = { setSize: (w, h) => { compSized = [w, h]; } };
    tok.shellMat = { uniforms: { time: { value: 0 } } };
    tok.shell = { rotation: { x: 0, y: 0 } };
    tok.bloomPass = { strength: 0 };
    tok.resize();
    assert.deepEqual(rendSized, [1280, 720]);
    assert.deepEqual(compSized, [1280, 720]);
    assert.equal(projUpdated, 1);
    tok.updateFrame(2.5);
    assert.equal(tok.shellMat.uniforms.time.value, 5.0);
    assert.ok(tok.shell.rotation.x > 0 && tok.shell.rotation.y > 0);
    assert.ok(tok.bloomPass.strength > 0.74);
});
