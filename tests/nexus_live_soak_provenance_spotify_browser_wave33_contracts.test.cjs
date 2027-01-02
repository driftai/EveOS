'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { EventEmitter } = require('node:events');

const ROOT = path.resolve(__dirname, '..');

function withMockedCache(mocks, fn) {
    const saved = new Map();
    for (const [id, exportsObj] of Object.entries(mocks)) {
        const resolved = require.resolve(id);
        saved.set(resolved, require.cache[resolved]);
        require.cache[resolved] = { id: resolved, filename: resolved, loaded: true, exports: exportsObj };
    }
    return Promise.resolve().then(fn).finally(() => {
        for (const [resolved, prev] of saved) {
            if (prev) require.cache[resolved] = prev; else delete require.cache[resolved];
        }
    });
}

test('Nexus live-qualify.js: blocked, full disposable & warm recovery qualification flows', async () => {
    const livePath = path.join(ROOT, 'tools/Nexus-Browser/scripts/live-qualify.js');
    const clientPath = path.join(ROOT, 'tools/Nexus-Browser/scripts/live-qualification-client.js');
    const cleanupPath = path.join(ROOT, 'tools/Nexus-Browser/scripts/live-qualification-cleanup.js');
    const providersPath = path.join(ROOT, 'tools/Nexus-Browser/extension/providers.js');

    let extConnected = true;
    let sessionSeq = 0;
    let closeFn = null;
    let msgListeners = [];

    class FakeClient {
        async connect() { this.sessionId = 'sess-' + (++sessionSeq); this._open = true; return this; }
        isOpen() { return this._open; }
        onMessage(fn) { msgListeners.push(fn); return () => { msgListeners = msgListeners.filter((x) => x !== fn); }; }
        waitForClose() { return new Promise((r) => { closeFn = r; }); }
        send(payload) {
            if (payload.type === 'qualification_ledger_query') {
                queueMicrotask(() => msgListeners.forEach((fn) => fn({
                    type: 'turn_ledger_result', requestId: payload.requestId, turnRequestId: payload.turnRequestId,
                    entry: { requestId: payload.turnRequestId, status: 'dispatched', dispatchAttempts: 1 }
                })));
            } else if (payload.type === 'qualification_capture_latest') {
                queueMicrotask(() => msgListeners.forEach((fn) => fn({
                    type: 'capture_result', requestId: payload.requestId, text: 'Recovered assistant reply!'
                })));
            }
            return true;
        }
        async requestEvent(req) {
            if (req.type === 'qualification_capture_latest') return { type: 'capture_result', text: 'baseline' };
            if (req.type === 'qualification_ledger_query') return { type: 'turn_ledger_result', entry: { dispatchAttempts: 1 } };
            return { type: 'error', message: 'unexpected' };
        }
        async rpc(req) {
            if (req.type === 'qualification_begin') return { ok: true, data: { tabId: 10, url: 'https://muse.test/chat', foregroundBefore: 1, createdActive: false } };
            if (req.type === 'qualification_state_fingerprint') return { ok: true, data: { roomFingerprint: 'fp1' } };
            if (req.type === 'qualification_close_target') return { ok: true, data: { foregroundAfter: 1, unrelatedTabsMissing: 0 } };
            if (req.type === 'qualification_ensure_target') return { ok: true, data: { tabId: 11, url: 'https://muse.test/chat', providerId: 'muse', created: true, backgroundOnly: true, foregroundNow: 1 } };
            if (req.type === 'qualification_select_recovery_target') return { ok: true, data: { tabId: 22, url: 'https://muse.test/warm', targetMode: 'preexisting-warm', focusSteal: false, exactUrl: true } };
            if (req.type === 'qualification_arm_restart') return { ok: true, data: { turnRequestId: req.turnRequestId } };
            if (req.type === 'qualification_send_prompt') { queueMicrotask(() => { this._open = false; closeFn?.(); }); return { ok: true }; }
            if (req.type === 'qualification_resume') return { ok: true, data: { tabId: 11, url: 'https://muse.test/chat', recoveryTarget: { tabId: 22, url: 'https://muse.test/warm' } } };
            if (req.type === 'qualification_inspect') return { ok: true, data: { promptSubmissions: 1 } };
            return { ok: true, data: {} };
        }
    }

    await withMockedCache({
        [providersPath]: {
            getProvider: (id) => id === 'muse'
                ? { id: 'muse', name: 'Muse', urlPrefixes: ['https://muse.test/chat'], capabilities: { chat: true, captureLatest: true }, qualification: { live: true, exactOnce: true, warmRecovery: true, urlPrefix: 'https://muse.test/chat' } }
                : null
        },
        [clientPath]: {
            QualificationClient: FakeClient,
            delay: async () => {},
            diagnostics: async () => ({ extensionConnected: extConnected }),
            waitForRestart: async () => ({ serverSessionId: 'sess-restarted' }),
            withTimeout: (p) => p
        },
        [cleanupPath]: {
            cleanupQualification: async () => ({ status: 'PASS', roomRemoved: true, qualificationTabsRemoved: true, permanentRoomsUntouched: true, previousTargetRestored: true })
        }
    }, async () => {
        delete require.cache[require.resolve(livePath)];
        const { runQualification } = require(livePath);

        assert.equal((await runQualification({ providerId: 'unknown' })).status, 'BLOCKED');
        extConnected = false;
        assert.equal((await runQualification({ providerId: 'muse', timeoutMs: 2000 })).status, 'BLOCKED');
        extConnected = true;
        const ok1 = await runQualification({ providerId: 'muse', timeoutMs: 3000, recoveryTarget: 'disposable' });
        assert.equal(ok1.status, 'PASS');
        assert.equal(ok1.postDispatchRecovery.captureRecovery, true);
        const ok2 = await runQualification({ providerId: 'muse', timeoutMs: 3000, recoveryTarget: 'warm', warmTabId: 22 });
        assert.equal(ok2.status, 'PASS');
    });
    delete require.cache[require.resolve(livePath)];
});

test('Nexus provider-provenance-qualify.js: full quorum + spawn + cleanup orchestration', async () => {
    const provPath = path.join(ROOT, 'tools/Nexus-Browser/scripts/provider-provenance-qualify.js');
    const dexctlPath = path.join(ROOT, 'tools/Nexus-Browser/scripts/dexctl.js');
    const wsPath = require.resolve('ws', { paths: [path.join(ROOT, 'tools/Nexus-Browser')] });
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'w33-prov-'));

    let roomMembers = [];
    let latestMsgs = [];
    let parentMemberId = null;
    let parentName = '';
    let veraName = '';
    let workflow = null;
    let presenceCount = 0;
    const prevArgv = process.argv;
    const prevExit = process.exitCode;
    const prevProg = process.env.DEX_QUALIFY_PROGRESS_FILE;
    const origWrite = process.stdout.write.bind(process.stdout);
    let capturedOut = '';

    class FakeWS extends EventEmitter {
        constructor() {
            super();
            queueMicrotask(() => this.emit('open'));
        }
        send() {
            queueMicrotask(() => {
                this.emit('message', JSON.stringify({
                    type: 'tabs_update',
                    tabs: [
                        { id: 101, providerId: 'chatgpt', url: 'https://chatgpt.com/c/1' },
                        { id: 202, providerId: 'hark', url: 'https://hark.test/c/2' }
                    ]
                }));
                this.emit('message', JSON.stringify({
                    type: 'local_targets_update',
                    targets: [{ id: 'local:1', providerId: 'local-antigravity-existing', title: 'Local' }]
                }));
            });
        }
        close() {}
    }

    process.env.DEX_QUALIFY_PROGRESS_FILE = path.join(tmpDir, 'progress.txt');
    try {
        await withMockedCache({
            [wsPath]: { WebSocket: FakeWS },
            [dexctlPath]: {
                run: async ({ command }) => {
                    if (command.action === 'create_room') {
                        roomMembers = [{ memberId: 'm-src', name: 'Terminal Qualification Source', relayEnabled: false }];
                        return { ok: true, data: { id: 'room-q1', memberDetails: [...roomMembers] } };
                    }
                    if (command.action === 'add_agent') {
                        const m = { memberId: 'm-' + command.providerId, name: command.name, providerId: command.providerId, relayEnabled: false };
                        if (command.providerId === 'chatgpt') { parentMemberId = m.memberId; parentName = m.name; }
                        if (command.providerId === 'hark') veraName = m.name;
                        roomMembers.push(m);
                        return { ok: true, data: { memberDetails: [...roomMembers] } };
                    }
                    if (command.action === 'send') {
                        const m = command.text.match(/\[\[DEX:CMD (\{.*\})\]\]/);
                        const cmd = m ? JSON.parse(m[1]) : {};
                        const exec = command.text.includes('You are Vera') ? veraName : parentName;
                        if (cmd.action === 'quorum_presence') presenceCount = 1;
                        if (cmd.action === 'spawn_agent') roomMembers.push({ memberId: 'm-child', name: cmd.name, providerId: 'chatgpt' });
                        if (cmd.action === 'quorum_open') workflow = { workflowId: cmd.workflowId, votes: [], result: { quorumMet: false } };
                        if (cmd.action === 'quorum_vote') {
                            workflow.votes.push(exec === veraName ? { agent: 'Vera', provider: 'hark', decision: 'approve' } : { agent: 'Eve', provider: 'chatgpt', decision: 'approve' });
                            if (workflow.votes.length >= 2) workflow.result = { quorumMet: true };
                        }
                        if (cmd.action) {
                            latestMsgs.push({ text: `[DEX CONTROL RECEIPT]\n${exec} · ${cmd.action} · OK: done\nControl request: req-1` });
                        }
                        return { ok: true, data: {} };
                    }
                    if (command.action === 'despawn_agent') {
                        roomMembers = roomMembers.filter((x) => x.memberId !== command.member);
                        return { ok: true, action: 'despawn_agent', data: {} };
                    }
                    if (command.action === 'status') {
                        return { ok: true, data: { id: 'room-q1', relayActive: false, waitingFor: null, recoveryPending: false, memberDetails: [...roomMembers], latest: [...latestMsgs] } };
                    }
                    if (command.action === 'quorum_status') {
                        if (command.workflowId) return { ok: true, data: workflow };
                        return {
                            ok: true,
                            data: {
                                presence: presenceCount ? [{ agent: 'Eve', provider: 'chatgpt', roomId: 'room-q1', memberId: parentMemberId, source: 'dex-provider-control', evidenceId: 'ev-1' }] : [],
                                events: presenceCount ? [{ type: 'presence', agent: 'Eve', provider: 'chatgpt', roomId: 'room-q1', memberId: parentMemberId, source: 'dex-provider-control', evidenceId: 'ev-1' }] : []
                            }
                        };
                    }
                    return { ok: true, action: command.action, data: {} };
                }
            }
        }, async () => {
            delete require.cache[require.resolve(provPath)];
            const mod = require(provPath);
            process.stdout.write = (chunk) => { capturedOut += String(chunk); return true; };
            try {
                process.argv = ['node', provPath, '--allow-room-delete'];
                await mod.main();
                assert.match(capturedOut, /PROVIDER_PROVENANCE_QUALIFICATION_BEGIN/);
                assert.match(capturedOut, /"status": "PASS"/);
                assert.ok(mod.parseArgs(['--skip-quorum', '--allow-room-delete']).skipQuorum);
            } finally {
                process.stdout.write = origWrite;
                process.argv = prevArgv;
                process.exitCode = prevExit;
            }
        });
    } finally {
        if (prevProg === undefined) delete process.env.DEX_QUALIFY_PROGRESS_FILE; else process.env.DEX_QUALIFY_PROGRESS_FILE = prevProg;
        delete require.cache[require.resolve(provPath)];
        fs.rmSync(tmpDir, { recursive: true, force: true });
    }
});

test('Nexus headed-soak.js: list-targets, cleanup-stale & verification helpers', async () => {
    const soakPath = path.join(ROOT, 'tools/Nexus-Browser/scripts/headed-soak.js');
    const dexctlPath = path.join(ROOT, 'tools/Nexus-Browser/scripts/dexctl.js');
    const doctorPath = path.join(ROOT, 'tools/Nexus-Browser/scripts/bridge-doctor.js');
    const primePath = path.join(ROOT, 'tools/Nexus-Browser/scripts/headed-soak-prime.js');
    const cleanPath = path.join(ROOT, 'tools/Nexus-Browser/scripts/headed-soak-cleanup.js');
    const origLog = console.log;
    const origErr = console.error;
    try {
        await withMockedCache({
            [dexctlPath]: { run: async () => ({ ok: true, data: {} }) },
            [doctorPath]: {
                readDiagnostics: async () => ({
                    ok: true, extensionConnected: true, serverSessionId: 's1',
                    targets: { online: [{ id: 10, providerId: 'chatgpt', url: 'https://chatgpt.com/', active: true }], local: [{ id: 'local:1', providerId: 'local-antigravity-existing' }] },
                    durability: { incidents: { count: 0 } },
                    orchestration: { current: null, pendingRooms: [], recoveryRooms: [] }
                })
            },
            [primePath]: {
                primeTarget: async ({ tabId, providerId }) => ({ ok: true, target: { id: tabId, providerId, url: `https://${providerId}.test/c/new` } }),
                selectTarget: async () => ({ ok: true })
            },
            [cleanPath]: { cleanupStaleOffline: async () => ({ ok: true, cleaned: 1 }) }
        }, async () => {
            delete require.cache[require.resolve(soakPath)];
            const mod = require(soakPath);
            console.log = () => {};
            console.error = () => {};
            assert.equal(mod.parseArgs(['--turns', '4', '--seed-kb', '2']).turns, 4);
            assert.equal(mod.isFreshDisposableTarget({ providerId: 'chatgpt', url: 'https://chatgpt.com/' }), true);
            assert.match(mod.seedText(0, 64), /^SOAK_SEED_0/);
            const replies = [
                { senderKind: 'agent', senderId: 'm-cg', text: 'SOAK_ACK[dex-turn-1111]', at: new Date().toISOString() },
                { senderKind: 'agent', senderId: 'm-mu', text: 'SOAK_ACK[dex-turn-2222]', at: new Date().toISOString() }
            ];
            assert.equal(mod.verifyAlternation(replies, 'm-cg', 'm-mu').ok, true);
            const ledger = new Map([
                ['dex-turn-1111', [{ state: 'completed', dispatchAttempts: 1, targetId: 10 }]],
                ['dex-turn-2222', [{ state: 'completed', dispatchAttempts: 1, targetId: 20 }]]
            ]);
            assert.deepEqual(mod.verifyLedger(ledger, 2), []);
            assert.deepEqual(mod.verifyReplyContent(replies, ledger), []);
            await mod.main(['--cleanup-stale']);
            await mod.main(['--list-targets']);
        });
    } finally {
        console.log = origLog;
        console.error = origErr;
        delete require.cache[require.resolve(soakPath)];
    }
});

test('server_modules/audioflix_spotify_browser.js: full loopback HTTP route contract via mocked playwright', async () => {
    const abs = path.join(ROOT, 'server_modules/audioflix_spotify_browser.js');
    const src = fs.readFileSync(abs, 'utf8');
    const http = require('node:http');
    const tmpProf = fs.mkdtempSync(path.join(os.tmpdir(), 'w33-sp-'));
    const srv = http.createServer((_req, res) => { res.writeHead(200); res.end('ok'); });
    await new Promise((r) => srv.listen(0, '127.0.0.1', r));
    const pagePort = srv.address().port;
    const helperPort = pagePort + 1000 < 60000 ? pagePort + 1000 : pagePort - 1000;
    const token = 'test-token-1234567890-abcdef';
    const sessionId = 'sess-abc-123456';
    const fakeFrame = {
        url: () => 'https://open.spotify.com/embed/track/4cOdK2wGLETKBW3PvgPWqT',
        evaluate: async () => ({
            mediaCount: 1, playingCount: 1, reached: 1,
            media: [{ paused: false, ended: false, volume: 0.4, currentTime: 10, duration: 180 }],
            controls: [{ label: 'Play', visible: true }]
        })
    };
    const fakePage = {
        _closed: false,
        isClosed() { return this._closed; },
        url: () => `http://127.0.0.1:${pagePort}/engine.html`,
        frames: () => [fakeFrame],
        goto: async () => {},
        bringToFront: async () => {},
        evaluate: async () => ({ ok: true }),
        on() {}
    };
    const fakeCtx = {
        pages: () => [fakePage],
        newPage: async () => fakePage,
        addInitScript: async () => {},
        cookies: async () => [{ name: 'sp_dc', value: 'x' }],
        close: async () => { fakePage._closed = true; },
        on() {}
    };
    const fakeProc = new EventEmitter();
    Object.assign(fakeProc, {
        argv: ['node', abs, '--port', String(helperPort), '--session', sessionId, '--profile', tmpProf, '--page', `http://127.0.0.1:${pagePort}/engine.html`, '--owner-pid', String(process.pid)],
        env: { EVEOS_SPOTIFY_BROWSER_TOKEN: token },
        platform: process.platform, ppid: process.pid, exitCode: 0, exit() {}
    });
    const fakeReq = (id) => {
        if (id === 'playwright') return { chromium: {} };
        if (id === 'playwright/package.json') return { version: '1.0.0' };
        if (id === './audioflix_spotify_browser_startup.js') return {
            EDGE_LAUNCH_TIMEOUT_MS: 5000, CHROMIUM_LAUNCH_TIMEOUT_MS: 5000, NAVIGATION_TIMEOUT_MS: 5000,
            launchManagedContext: async () => fakeCtx,
            prepareManagedPage: async () => fakePage,
            edgeBetaExecutable: () => ''
        };
        if (id === './audioflix_spotify_engine_output_host.js') return {
            create: async () => ({
                start: async () => ({ ok: true }), stop: async () => ({ ok: true }), shutdown: async () => {},
                status: async () => ({ active: false }), activeMode: () => 'standard'
            })
        };
        if (id === './audioflix_spotify_playback_activation.js') return {
            headlessRequestedFromPageUrl: () => true, isLikelyPlayControl: () => true,
            handleTransportWithActivation: async () => ({ ok: true, action: 'play' })
        };
        if (id === './audioflix_spotify_playback_preemption.js') return { handleInterrupt: async () => ({ ok: true }) };
        if (id === './audioflix_spotify_managed_import.js') return { scrapeManagedPlaylist: async () => ({ ok: true, count: 2, tracks: [] }) };
        if (id === './audioflix_spotify_browser_transport.js') return { engineSnapshot: async () => ({ status: 'playing', generation: 1, currentTime: 5, duration: 180 }) };
        if (id === './audioflix_spotify_browser_owner.js') return { ownerAlive: () => true };
        return require(id.startsWith('.') ? path.resolve(path.dirname(abs), id) : id);
    };
    const ctx = vm.createContext({
        require: Object.assign(fakeReq, { main: null }),
        module: { exports: {} },
        exports: {},
        __dirname: path.dirname(abs),
        __filename: abs,
        process: fakeProc,
        console: { log() {}, error() {}, warn() {} },
        Buffer, URL, setTimeout, clearTimeout, setInterval, clearInterval, setImmediate, fetch
    });
    ctx.require.main = ctx.module;
    try {
        vm.runInContext(src, ctx, { filename: abs });
        const call = async (p, method = 'GET', body = null, tok = token) => {
            const res = await fetch(`http://127.0.0.1:${helperPort}${p}`, {
                method,
                headers: { 'x-eveos-spotify-token': tok, 'content-type': 'application/json' },
                body: body ? JSON.stringify(body) : undefined
            });
            return { status: res.status, json: await res.json() };
        };
        const deadline = Date.now() + 4000;
        let authCheck = null;
        while (Date.now() < deadline) {
            try {
                authCheck = await call('/status', 'GET', null, 'wrong');
                break;
            } catch (err) {
                if (Date.now() >= deadline) throw err;
                await new Promise((r) => setTimeout(r, 25));
            }
        }
        assert.equal(authCheck.status, 403);
        const st = await call('/status');
        assert.equal(st.status, 200);
        assert.equal(st.json.ok, true);
        assert.equal((await call('/volume', 'POST', { sessionId, volume: 0.4, spotifyUri: 'spotify:track:4cOdK2wGLETKBW3PvgPWqT' })).json.ok, true);
        assert.equal((await call('/volume', 'POST', { sessionId: 'bad', volume: 0.4 })).json.ok, false);
        assert.equal((await call('/provider-capture/start', 'POST', {})).json.ok, true);
        assert.equal((await call('/provider-capture/stop', 'POST', {})).json.ok, true);
        assert.equal((await call('/transport', 'POST', { action: 'play' })).json.ok, true);
        assert.equal((await call('/transport-interrupt', 'POST', {})).json.ok, true);
        assert.equal((await call('/playlist', 'POST', { url: 'https://open.spotify.com/playlist/abc' })).json.ok, true);
        assert.equal((await call('/open', 'POST', { pageUrl: `http://127.0.0.1:${pagePort}/engine.html` })).json.ok, true);
        assert.equal((await call('/open', 'POST', { pageUrl: 'https://evil.test/' })).json.ok, false);
        assert.equal((await call('/auth', 'POST', { openLogin: true })).json.ok, true);
        assert.equal((await call('/nope', 'POST', {})).status, 404);
        assert.equal((await call('/shutdown', 'POST', {})).json.ok, true);
        await new Promise((r) => setTimeout(r, 40));
    } finally {
        await new Promise((r) => srv.close(r));
        fs.rmSync(tmpProf, { recursive: true, force: true });
    }
});
