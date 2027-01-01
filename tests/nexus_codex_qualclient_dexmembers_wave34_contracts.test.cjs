'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { EventEmitter } = require('node:events');

const ROOT = path.resolve(__dirname, '..');

test('Nexus codex-common.js: launch resolution, execTurn, process discovery & queueAndCapture', async () => {
    const mod = require('../tools/Nexus-Browser/local-targets/codex-common.js');
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'w34-codex-'));
    try {
        assert.deepEqual(mod.splitLines(' a \r\n\n b '), ['a', 'b']);
        const fakeBin = path.join(tmpDir, 'codex.exe');
        fs.writeFileSync(fakeBin, 'bin');
        assert.equal(mod.resolveCodexLaunch({ env: { NEXUS_BROWSER_CODEX_BIN: fakeBin } }).command, fakeBin);
        const viaWhere = mod.resolveCodexLaunch({
            platform: 'win32', env: {},
            spawnSyncImpl: () => ({ status: 0, stdout: 'C:\\bin\\codex.cmd\r\nC:\\bin\\codex.exe\r\n' })
        });
        assert.match(viaWhere.command, /codex\.exe$/);
        assert.equal(mod.resolveCodexLaunch({ platform: 'linux', env: {}, spawnSyncImpl: () => ({ status: 1 }) }), null);

        const cfg = mod.codexSettings({ NEXUS_BROWSER_CODEX_MODEL: 'm1', NEXUS_BROWSER_CODEX_EFFORT: 'high', NEXUS_BROWSER_CODEX_SANDBOX: 'workspace-write' });
        assert.deepEqual(cfg, { model: 'm1', effort: 'high', sandbox: 'workspace-write' });
        assert.equal(mod.parseJsonLine('not-json'), null);
        assert.equal(mod.codexEvent({ type: 'item/completed', thread_id: 't1', item: { type: 'agent_message', content: [{ text: 'hi' }] } }).text, 'hi');
        assert.equal(mod.codexEvent({ payload: { type: 'task_complete', last_agent_message: 'done' } }).text, 'done');

        const partials = [];
        const mkChild = (lines, code = 0, stderrText = '') => {
            const ch = new EventEmitter();
            ch.stdout = Object.assign(new EventEmitter(), { setEncoding() {} });
            ch.stderr = Object.assign(new EventEmitter(), { setEncoding() {} });
            ch.stdin = {
                end() {
                    queueMicrotask(() => {
                        for (const l of lines) ch.stdout.emit('data', l + '\n');
                        if (stderrText) ch.stderr.emit('data', stderrText);
                        ch.emit('close', code);
                    });
                }
            };
            ch.kill = () => {};
            return ch;
        };
        const turnRes = await mod.execTurn({
            prompt: 'hello', ephemeral: true, cwd: tmpDir,
            launch: { command: fakeBin, shell: false },
            settings: cfg,
            onText: (t) => partials.push(t),
            spawnImpl: () => mkChild([JSON.stringify({ thread_id: 'th-1', item: { type: 'agent_message', text: 'world' } })], 0)
        });
        assert.deepEqual(turnRes, { threadId: 'th-1', text: 'world' });
        assert.deepEqual(partials, ['world']);
        await assert.rejects(() => mod.execTurn({
            prompt: 'fail', cwd: tmpDir, launch: { command: fakeBin, shell: false },
            spawnImpl: () => mkChild([], 1, 'boom err')
        }), /boom err/);
        await assert.rejects(() => mod.execTurn({ prompt: 'x', cwd: tmpDir, launch: null }), /not installed/);

        const procs = mod.discoverCodexProcesses({
            platform: 'win32',
            spawnSyncImpl: () => ({ status: 0, stdout: JSON.stringify([{ ProcessId: 42, CommandLine: 'codex resume 11111111-2222-3333-4444-555555555555' }]) })
        });
        assert.equal(procs.length, 1);
        assert.equal(mod.resumedThreadId(procs[0]), '11111111-2222-3333-4444-555555555555');
        assert.deepEqual(mod.discoverCodexProcesses({ platform: 'linux' }), []);

        // Rollout discovery + queueAndCapture
        const tid = '11111111-2222-3333-4444-555555555555';
        const sessions = path.join(tmpDir, 'sessions', '2027');
        fs.mkdirSync(sessions, { recursive: true });
        const rollout = path.join(sessions, `rollout-${tid}.jsonl`);
        fs.writeFileSync(rollout, JSON.stringify({ type: 'init' }) + '\n');
        const prevHome = process.env.CODEX_HOME;
        process.env.CODEX_HOME = tmpDir;
        try {
            assert.equal(mod.findRolloutFile(tid), rollout);
            assert.equal(mod.rolloutEvents(fs.readFileSync(rollout, 'utf8')).length, 1);
            await assert.rejects(() => mod.queueAndCapture({ threadId: tid, text: 'ping', cwd: tmpDir, launch: null }), /not installed/);
            await assert.rejects(() => mod.queueAndCapture({ threadId: '00000000-0000-0000-0000-000000000000', text: 'ping', cwd: tmpDir, launch: { command: fakeBin, shell: false } }), /locate/);
            const mkCmdChild = (code = 0, stderrText = '') => {
                const ch = new EventEmitter();
                ch.stderr = Object.assign(new EventEmitter(), { setEncoding() {} });
                ch.kill = () => {};
                queueMicrotask(() => {
                    if (stderrText) ch.stderr.emit('data', stderrText);
                    ch.emit('close', code);
                });
                return ch;
            };
            await mod.runCommand(fakeBin, ['queue'], { cwd: tmpDir, spawnImpl: () => mkCmdChild(0) });
            await assert.rejects(() => mod.runCommand(fakeBin, ['queue'], { cwd: tmpDir, spawnImpl: () => mkCmdChild(1, 'qfail') }), /qfail/);
            assert.equal(mod.completedReply([{ type: 'event_msg', payload: { type: 'task_complete', last_agent_message: 'final!' } }]), 'final!');
        } finally {
            if (prevHome === undefined) delete process.env.CODEX_HOME; else process.env.CODEX_HOME = prevHome;
        }
    } finally {
        fs.rmSync(tmpDir, { recursive: true, force: true });
    }
});

test('Nexus live-qualification-client.js: QualificationClient RPC, timeouts, reconnect & diagnostics', async () => {
    const clientPath = path.join(ROOT, 'tools/Nexus-Browser/scripts/live-qualification-client.js');
    const wsPath = require.resolve('ws', { paths: [path.join(ROOT, 'tools/Nexus-Browser')] });
    const prevWs = require.cache[wsPath];
    const prevFetch = globalThis.fetch;

    class MockWS extends EventEmitter {
        static OPEN = 1;
        constructor(url) {
            super();
            this.url = url;
            this.readyState = 1;
            this.sent = [];
            queueMicrotask(() => this.emit('open'));
        }
        send(raw) {
            const msg = JSON.parse(raw);
            this.sent.push(msg);
            if (msg.type === 'hello') {
                queueMicrotask(() => this.emit('message', JSON.stringify({ type: 'qualification_hello', serverSessionId: 's-1' })));
            } else if (msg.type === 'ping_rpc') {
                queueMicrotask(() => this.emit('message', JSON.stringify({ type: 'qualification_result', requestId: msg.requestId, ok: true })));
            }
        }
        close() {
            this.readyState = 3;
            queueMicrotask(() => this.emit('close'));
        }
    }

    require.cache[wsPath] = { id: wsPath, filename: wsPath, loaded: true, exports: { WebSocket: MockWS } };
    let diagCount = 0;
    globalThis.fetch = async () => ({
        ok: true, status: 200,
        json: async () => ({ serverSessionId: ++diagCount >= 2 ? 's-2' : 's-1', extensionConnected: true })
    });
    try {
        delete require.cache[require.resolve(clientPath)];
        const mod = require(clientPath);
        await mod.delay(1);
        assert.equal(await mod.withTimeout(Promise.resolve(7), 200, 'ok'), 7);
        await assert.rejects(() => mod.withTimeout(new Promise(() => {}), 15, 'slow'), /slow timed out/);

        const client = new mod.QualificationClient('ws://127.0.0.1:9999');
        const seen = [];
        const off = client.onMessage((m) => seen.push(m.type));
        await client.connect(500);
        assert.equal(client.isOpen(), true);
        assert.equal(client.sessionId, 's-1');
        const rpcRes = await client.rpc({ type: 'ping_rpc' }, 500);
        assert.equal(rpcRes.ok, true);
        assert.ok(seen.includes('qualification_result'));
        off();
        const waitClose = client.waitForClose(500);
        client.close();
        await waitClose;
        assert.equal(client.isOpen(), false);
        assert.equal(client.send({ type: 'noop' }), false);
        await assert.rejects(() => client.rpc({ type: 'ping_rpc' }), /not open/);

        const diag = await mod.waitForRestart('s-1', 1500);
        assert.equal(diag.serverSessionId, 's-2');
    } finally {
        if (prevWs) require.cache[wsPath] = prevWs; else delete require.cache[wsPath];
        delete require.cache[require.resolve(clientPath)];
        globalThis.fetch = prevFetch;
    }
});

test('Nexus public/dex-members.js: exact/stale bindings, fingerprints & controller edit/save/remove', () => {
    const abs = path.join(ROOT, 'tools/Nexus-Browser/public/dex-members.js');
    const src = fs.readFileSync(abs, 'utf8');
    const mkNode = (tag = 'div') => {
        const ev = new Map();
        const node = {
            tagName: tag.toUpperCase(), className: '', textContent: '', value: '', checked: false, disabled: false,
            children: [], options: [],
            add(opt, idx) {
                if (typeof idx === 'number') this.options.splice(idx, 0, opt);
                else this.options.push(opt);
                if (!this.value && this.options.length) this.value = this.options[0].value;
            },
            replaceChildren(...xs) { this.children = [...xs]; this.options = []; },
            append(...xs) { this.children.push(...xs); },
            addEventListener(t, fn) { ev.set(t, fn); },
            click() { ev.get('click')?.(); },
            querySelector(sel) {
                if (sel === 'strong') return this._strong || (this._strong = mkNode('strong'));
                if (sel === 'span') return this._span || (this._span = mkNode('span'));
                return this.children.find((c) => c.tagName.toLowerCase() === sel) || null;
            },
            set innerHTML(_v) {}
        };
        return node;
    };
    const win = {};
    const ctx = vm.createContext({
        window: win,
        document: { createElement: (t) => mkNode(t) },
        Option: class { constructor(text, value) { this.text = text; this.value = value; } },
        Map, Set, Math, String, Array, Object, Number, Boolean
    });
    vm.runInContext(src, ctx, { filename: abs });
    const api = ctx.BrowserAiBridgeDexMembers;

    const appBinding = { targetClassId: 'app-origin', providerId: 'chatgpt-desktop', targetId: 'app-1', concreteTargetIdentity: { processId: 12, windowHandle: '0x1', conversationAnchor: 'anc-1', conversationTitle: 'Chat' } };
    assert.equal(api.exactBinding(appBinding, { ...appBinding, concreteTargetIdentity: { processId: 12, windowHandle: '0x1', conversationAnchors: ['anc-1'] } }), true);
    assert.equal(api.exactBinding(appBinding, { ...appBinding, concreteTargetIdentity: { processId: 12, windowHandle: '0x1', conversationAnchors: ['anc-2'] } }), false);
    const onlineB = { targetClassId: 'online-origin', providerId: 'chatgpt', targetId: 10, url: 'https://chatgpt.com/c/1' };
    assert.equal(api.staleBinding(onlineB, { targetClassId: 'online-origin', providerId: 'chatgpt', targetId: 10, url: 'https://chatgpt.com/c/2' }), true);
    assert.equal(api.staleRoomCount([{ id: 'r1', name: 'Room', members: [{ binding: onlineB }] }], { targetClassId: 'online-origin', providerId: 'chatgpt', targetId: 10, url: 'https://chatgpt.com/c/2' }, 'r1'), 1);
    assert.match(api.stableMemberId(onlineB), /^agent-[0-9a-f]+$/);
    assert.equal(api.hasBindingConflict([{ id: 'm1', binding: onlineB }], onlineB), true);
    assert.equal(api.rebindMember({ id: 'm1', name: 'Old' }, 'New', onlineB).name, 'New');

    const room = { id: 'r1', members: [{ id: 'm1', name: 'Eve', binding: onlineB, relayEnabled: true }], agentCheckpoints: { m1: 1 } };
    const state = {
        providers: [{ id: 'chatgpt', name: 'ChatGPT' }],
        tabs: [{ id: 10, providerId: 'chatgpt', providerName: 'ChatGPT', title: 'Chat', url: 'https://chatgpt.com/c/1' }, { id: 11, providerId: 'chatgpt', providerName: 'ChatGPT', title: 'Chat2', url: 'https://chatgpt.com/c/2' }],
        appTypes: [{ id: 'chatgpt-app', name: 'ChatGPT App' }],
        appTargets: [{ id: 'app-1', targetTypeId: 'chatgpt-app', providerId: 'chatgpt-desktop', providerName: 'ChatGPT App', pid: 12, capabilities: { exactConversationIdentity: true }, concreteTargetIdentity: { conversationTitle: 'Chat', conversationAnchor: 'anc-1' } }],
        localTypes: [{ id: 'codex', name: 'Codex' }],
        localTargets: [{ id: 'loc-1', targetTypeId: 'codex', providerId: 'codex', title: 'Codex Local' }]
    };
    const el = {
        dexMemberClass: mkNode('select'), dexMemberType: mkNode('select'), dexMemberTarget: mkNode('select'),
        dexMemberName: mkNode('input'), dexMemberRelayEnabled: Object.assign(mkNode('input'), { checked: true }),
        dexMemberList: mkNode('div'), dexAddMember: mkNode('button'), dexCancelMemberEdit: Object.assign(mkNode('button'), { hidden: true })
    };
    const logs = [];
    let persisted = 0;
    const ctrl = api.createController({
        state, el, protocol: { cleanName: (v, fb) => String(v || fb || '').trim() }, activeRoom: () => room, persist: () => { persisted += 1; },
        log: (m) => logs.push(m), renderAll() {}, uid: () => 'uid-2'
    });
    ctrl.renderBuilder({ targetClassId: 'online-origin' });
    ctrl.renderBuilder({ targetClassId: 'app-origin' });
    ctrl.renderBuilder({ targetClassId: 'local-origin' });
    ctrl.render(room);
    assert.equal(el.dexMemberList.children.length, 1);
    el.dexMemberClass.value = 'online-origin';
    ctrl.renderBuilder({ targetClassId: 'online-origin', targetId: '11' });
    el.dexMemberName.value = 'Eve2';
    el.dexMemberTarget.value = '11';
    el.dexAddMember.click();
    assert.equal(room.members.length, 2);
    // Edit + Remove buttons
    ctrl.render(room);
    el.dexMemberList.children[0].children[1].children[0].click(); // Edit
    el.dexMemberList.children[0].children[1].children[1].click(); // Remove
    assert.equal(room.members.length, 1);
    assert.ok(persisted >= 2);
});

test('server_modules/audioflix_spotify_scrape.js: full embed-to-saved-session scrape & login mode', async () => {
    const abs = path.join(ROOT, 'server_modules/audioflix_spotify_scrape.js');
    const src = fs.readFileSync(abs, 'utf8');
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'w34-scr-'));
    try {
        const statusFile = path.join(tmpDir, 'status.json');
        let writtenOut = '';
        let scrollCalls = 0;
        const listeners = new Map();
        const fakePage = {
            setDefaultTimeout() {},
            on(t, fn) { listeners.set(t, fn); },
            async goto() {
                listeners.get('response')?.({
                    status: () => 200,
                    url: () => 'https://api-partner.spotify.com/pathfinder/v1/query?playlist=37i9dQZF1DXcBWIGoYBM5M',
                    headers: () => ({ 'content-type': 'application/json' }),
                    request: () => ({ postData: () => '37i9dQZF1DXcBWIGoYBM5M' }),
                    text: async () => JSON.stringify({
                        items: [{ track: { uri: 'spotify:track:4cOdK2wGLETKBW3PvgPWqT', name: 'Never Gonna Give You Up', artists: [{ name: 'Rick Astley' }], duration_ms: 213000, album: { name: 'Whenever', images: [{ url: 'https://img/1.jpg' }] } } }]
                    })
                });
            },
            async waitForTimeout() {},
            async title() { return 'Playlist | Spotify'; },
            locator(sel) {
                if (sel === 'body') return { innerText: async () => 'My Playlist\n1 song\n3:33' };
                return { allTextContents: async () => [] };
            },
            mouse: { move: async () => {}, wheel: async () => {} },
            async evaluate(fn) {
                const s = String(fn);
                if (s.includes('data-eve-spotify-scroll')) {
                    scrollCalls += 1;
                    return { height: 600, maximum: 0, position: 0, x: 100, y: 100 };
                }
                if (s.includes('tracklist-row')) {
                    return [{ id: '4cOdK2wGLETKBW3PvgPWqT', mediaType: 'track', title: 'Never Gonna Give You Up', artists: ['Rick Astley'], durationText: '3:33', url: 'https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT', image: 'https://img/1.jpg' }];
                }
                if (s.includes('h1,h2')) return { title: 'My Playlist', owner: 'Drift', image: 'https://img/1.jpg' };
                return undefined;
            }
        };
        const fakeCtx = new EventEmitter();
        fakeCtx.pages = () => [fakePage];
        fakeCtx.newPage = async () => fakePage;
        fakeCtx.close = async () => {};

        const runMode = async (modeName) => {
            writtenOut = '';
            const fakeReq = (id) => {
                if (id === 'playwright') return { chromium: {} };
                if (id === './audioflix_spotify_browser_startup') return { launchManagedContext: async () => fakeCtx };
                return require(id.startsWith('.') ? path.resolve(path.dirname(abs), id) : id);
            };
            const modObj = { exports: {} };
            const ctx = vm.createContext({
                require: Object.assign(fakeReq, { main: modObj }),
                module: modObj, exports: modObj.exports,
                __dirname: path.dirname(abs), __filename: abs,
                process: {
                    pid: process.pid,
                    argv: ['node', abs, modeName, 'https://open.spotify.com/embed/playlist/37i9dQZF1DXcBWIGoYBM5M', tmpDir, statusFile],
                    stdout: { write: (s) => { writtenOut += String(s); } },
                    stderr: { write() {} },
                    exit() {}
                },
                console: { log() {}, error() {} },
                Date, Map, Set, Promise, JSON, Math, String, Number, Array, Object, Error, RegExp, URL
            });
            vm.runInContext(src, ctx, { filename: abs });
            if (modeName === 'login') {
                await new Promise((r) => setTimeout(r, 20));
                fakeCtx.emit('close');
            }
            for (let i = 0; i < 40 && !writtenOut && modeName === 'scrape'; i++) await new Promise((r) => setTimeout(r, 15));
            await new Promise((r) => setTimeout(r, 20));
        };

        await runMode('scrape');
        const out = JSON.parse(writtenOut);
        assert.equal(out.ok, true);
        assert.equal(out.count, 1);
        assert.equal(out.title, 'My Playlist');
        assert.ok(scrollCalls >= 1);

        await runMode('login');
        assert.equal(JSON.parse(fs.readFileSync(statusFile, 'utf8')).ok, true);
    } finally {
        fs.rmSync(tmpDir, { recursive: true, force: true });
    }
});
