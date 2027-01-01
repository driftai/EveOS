'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { EventEmitter } = require('node:events');

const ROOT = path.resolve(__dirname, '..');

function preserveShebangOffsets(raw) {
    const nl = raw.indexOf('\n');
    if (!raw.startsWith('#!') || nl < 0) return raw;
    const head = raw.slice(0, nl);
    const cr = head.endsWith('\r') ? '\r' : '';
    const bodyLen = head.length - cr.length;
    return '//' + ' '.repeat(Math.max(0, bodyLen - 2)) + cr + raw.slice(nl);
}

test('nexus bridge-supervisor: PID claim, health checks, IPC preservation, fail-limit restart & shutdown', async () => {
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'wf-sup-'));
    try {
        const spawnedChildren = [];
        let healthResponses = [false, true, false, false, false, false];
        let ipcResponse = { ok: true, listening: true, sessionId: 'sess-1' };
        let intervalCallback = null;
        const timers = [];
        const logs = [];
        const exitCodes = [];
        const procEvents = new EventEmitter();
        const fakeProc = {
            pid: process.pid,
            execPath: process.execPath,
            env: { NEXUS_BROWSER_SUPERVISOR_INTERVAL: '50', NEXUS_BROWSER_SUPERVISOR_FAIL_LIMIT: '2' },
            stdout: { write: () => {} },
            stderr: { write: () => {} },
            kill: (pid, sig) => { if (pid === 999999) throw new Error('ESRCH'); return true; },
            on: (e, fn) => procEvents.on(e, fn),
            exit: (code) => { exitCodes.push(code); }
        };

        const abs = path.join(ROOT, 'tools/Nexus-Browser/scripts/bridge-supervisor.js');
        const source = preserveShebangOffsets(fs.readFileSync(abs, 'utf8'));
        const mockReq = (id) => {
            if (id === 'node:child_process') {
                return {
                    spawn: () => {
                        const ch = new EventEmitter();
                        ch.pid = 4000 + spawnedChildren.length;
                        ch.stdout = new EventEmitter();
                        ch.stderr = new EventEmitter();
                        ch.killed = false;
                        ch.kill = () => { ch.killed = true; };
                        spawnedChildren.push(ch);
                        return ch;
                    }
                };
            }
            if (id === 'node:fs') return fs;
            if (id === 'node:path') return path;
            if (id === './qualification-supervisor') {
                return { createQualificationSupervisorControl: () => ({ handle: () => {}, clearChild: () => {} }) };
            }
            if (id === './runtime-log') return { createRuntimeLog: () => ({ append: (s) => logs.push(s) }) };
            if (id === './supervisor-child-health') {
                return { createChildHealthProbe: () => ({ handle: () => false, clearChild: () => {}, probe: async () => ipcResponse }) };
            }
            if (id === '../runtime-config') {
                return { urls: () => ({ health: 'http://127.0.0.1:19999/health' }), dataDir: () => tmpDir };
            }
            return require(id);
        };

        const ctx = vm.createContext({
            require: mockReq,
            __dirname: path.dirname(abs),
            __filename: abs,
            process: fakeProc,
            console: { log: (m) => logs.push(m), error: (m) => logs.push(m) },
            AbortController,
            fetch: async () => {
                const ok = healthResponses.length ? healthResponses.shift() : false;
                return { ok };
            },
            setTimeout: (fn, ms) => { const t = { fn, ms, unref() { return this; } }; timers.push(t); return t; },
            clearTimeout: () => {},
            setInterval: (fn) => { intervalCallback = fn; return 1; },
            clearInterval: () => {}
        });
        vm.runInContext(source, ctx, { filename: abs });
        await new Promise((r) => setImmediate(r));
        assert.equal(spawnedChildren.length, 1);
        assert.ok(fs.existsSync(path.join(tmpDir, 'supervisor.pid')));
        assert.equal(typeof intervalCallback, 'function');

        // Emit stdout/stderr/message on child
        spawnedChildren[0].stdout.emit('data', 'child out');
        spawnedChildren[0].stderr.emit('data', 'child err');
        spawnedChildren[0].emit('message', { type: 'ping' });

        // 1. Healthy check resets failures
        await intervalCallback();
        // 2. Unhealthy HTTP but IPC alive preserves child
        await intervalCallback();
        assert.equal(spawnedChildren[0].killed, false);
        // 3. IPC fails twice -> kills doomed child and schedules restart
        ipcResponse = { ok: false, listening: false };
        await intervalCallback();
        await intervalCallback();
        assert.equal(spawnedChildren[0].killed, true);
        // Fire scheduled restart timer -> spawns 2nd child, then simulate exit
        const restartTimer = timers.find((t) => t.ms === 1000);
        assert.ok(restartTimer);
        restartTimer.fn();
        assert.equal(spawnedChildren.length, 2);
        spawnedChildren[1].emit('exit', 1, null);

        // Shutdown cleans up PID file
        procEvents.emit('SIGTERM');
        assert.equal(fs.existsSync(path.join(tmpDir, 'supervisor.pid')), false);
    } finally {
        fs.rmSync(tmpDir, { recursive: true, force: true });
    }
});

test('nexus terminal-relay-dev: progress lifecycle, autoConnect, interrupt & main branch orchestration', async () => {
    const relayDev = require('../tools/Nexus-Browser/scripts/terminal-relay-dev');
    const core = require('../tools/Nexus-Browser/scripts/terminal-driver-core');
    const validation = require('../tools/Nexus-Browser/scripts/terminal-driver-validation');
    const processTools = require('../tools/Nexus-Browser/scripts/terminal-driver-process');
    const doctor = require('../tools/Nexus-Browser/scripts/terminal-relay-doctor');
    const storage = require('../tools/Nexus-Browser/scripts/terminal-relay-storage');
    const appTargets = require('../tools/Nexus-Browser/app-targets/manager');
    const appTargetBinding = require('../tools/Nexus-Browser/app-targets/app-target-binding');

    assert.equal(relayDev.failed({ results: [{ status: 'PASS' }] }), false);
    assert.equal(relayDev.failed({ results: [{ status: 'FAIL' }] }), true);
    assert.equal(relayDev.manualConnectRequested(['--manual-connect']), true);
    assert.equal(relayDev.manualConnectRequested([]), false);

    // Progress + interruptActiveProgress with in-memory storage mock
    let storedProg = null;
    const memStore = { writeProgress: (p) => { storedProg = { ...p }; }, readProgress: () => storedProg };
    const prog = relayDev.createProgress(memStore);
    prog.stage('restart', 'Restarting', 2, { detail: 'd', etaMs: 3000 });
    assert.equal(prog.snapshot().stage, 'restart');
    assert.equal(relayDev.interruptActiveProgress('SIGINT', memStore, process.pid + 999), false);
    assert.equal(relayDev.interruptActiveProgress('SIGINT', memStore, process.pid), true);
    assert.equal(storedProg.code, 'RELAY_PROCESS_INTERRUPTED');
    prog.complete({ status: 'LOCAL_ONLY', replyLength: 42 });
    assert.equal(storedProg.status, 'COMPLETE');
    prog.fail('stopped', 'ERR');
    assert.equal(storedProg.status, 'FAILED');

    // autoConnect success & failure + bindingProgress
    const bound = await relayDev.autoConnect({
        appTargetsApi: { listAppTargets: async () => [{ id: 't1' }] },
        bindingApi: {
            restorePersistedBinding: () => ({
                mode: 'persisted',
                binding: { id: 't1', providerId: 'chatgpt-desktop', providerName: 'ChatGPT', title: 'Chat', concreteTargetIdentity: { processId: 123, windowHandle: '0x1', conversationTitle: 'Main' } }
            })
        },
        storageApi: { readTargetSelection: () => null }
    });
    assert.equal(relayDev.bindingProgress(bound).pid, 123);
    await assert.rejects(() => relayDev.autoConnect({
        appTargetsApi: { listAppTargets: async () => [] },
        bindingApi: { restorePersistedBinding: () => ({ binding: null }) },
        storageApi: { readTargetSelection: () => null }
    }), /AUTO_BIND_FAILED|did not produce/);

    // Non-TTY waitForReconnect rejects
    if (!process.stdin.isTTY) {
        await assert.rejects(() => relayDev.waitForReconnect(), /interactive terminal/);
    }

    // Patch dependencies to drive main() through validation fail, restart fail, unhealthy doctor & happy pass
    const orig = {
        writeProg: storage.writeProgress, readSel: storage.readTargetSelection,
        createCtx: core.createContext, runRelay: core.runRelayAfterValidation,
        execVal: validation.execute, runNpm: processTools.runNpm,
        inspectBind: doctor.inspectBinding, printDoc: doctor.printDoctorReport,
        listTargets: appTargets.listAppTargets, restoreBind: appTargetBinding.restorePersistedBinding
    };
    const prevExit = process.exitCode;
    try {
        storage.writeProgress = () => {};
        storage.readTargetSelection = () => null;
        core.createContext = () => ({ results: [] });
        doctor.printDoctorReport = () => {};
        appTargets.listAppTargets = async () => [{ id: 't1' }];
        appTargetBinding.restorePersistedBinding = () => ({
            mode: 'auto', binding: { id: 't1', providerId: 'chatgpt-desktop', title: 'Win', pid: 99, concreteTargetIdentity: { processId: 99 } }
        });

        // 1. Validation throws -> FAIL
        validation.execute = async () => { throw new Error('val boom'); };
        const r1 = await relayDev.main([]);
        assert.equal(r1.relay, null);

        // 2. Restart fails
        validation.execute = async (ctx) => { ctx.onStepStart?.({ label: 'step1' }); ctx.onStepFinish?.({ status: 'PASS', label: 'step1' }); ctx.onNotice?.({ label: 'n1' }); return { branch: 'main' }; };
        processTools.runNpm = async (ctx) => { ctx.onStepStart?.({ label: 'verified Nexus restart' }); return { status: 'FAIL' }; };
        const r2 = await relayDev.main([]);
        assert.equal(r2.doctor, null);

        // 3. Doctor unhealthy
        processTools.runNpm = async () => ({ status: 'PASS' });
        doctor.inspectBinding = async () => ({ ok: false, binding: 'MISMATCH', reason: 'stale' });
        const r3 = await relayDev.main([]);
        assert.equal(r3.relay, null);

        // 4. Full happy path with relay events
        doctor.inspectBinding = async () => ({ ok: true, binding: 'OK' });
        core.runRelayAfterValidation = async (_meta, ctx) => {
            ctx.onRelayEvent?.({ type: 'target_verified' });
            ctx.onRelayEvent?.({ type: 'prompt_accepted' });
            ctx.onRelayEvent?.({ type: 'response_partial', text: 'hi' });
            ctx.onRelayEvent?.({ type: 'response_final', text: 'hello world' });
            return { relay: { status: 'PASS', replyLength: 11 } };
        };
        const r4 = await relayDev.main([]);
        assert.equal(r4.relay.status, 'PASS');
    } finally {
        storage.writeProgress = orig.writeProg;
        storage.readTargetSelection = orig.readSel;
        core.createContext = orig.createCtx;
        core.runRelayAfterValidation = orig.runRelay;
        validation.execute = orig.execVal;
        processTools.runNpm = orig.runNpm;
        doctor.inspectBinding = orig.inspectBind;
        doctor.printDoctorReport = orig.printDoc;
        appTargets.listAppTargets = orig.listTargets;
        appTargetBinding.restorePersistedBinding = orig.restoreBind;
        process.exitCode = prevExit;
    }
});

test('nexus dexctl: parseArgs, sourceFrom, commandFrom & WebSocket control helpers', async () => {
    const dexctl = require('../tools/Nexus-Browser/scripts/dexctl');

    // parseArgs flags + options + help
    assert.equal(dexctl.parseArgs([]).commandName, 'help-cli');
    const p1 = dexctl.parseArgs(['send', 'hello', 'world', '--agy-pid', '1234', '--no-relay', '--tool-result', '--read-result']);
    assert.equal(p1.commandName, 'send');
    assert.equal(p1.options.agyPid, '1234');
    assert.equal(p1.options.relay, false);
    assert.equal(p1.options.toolResult, true);
    assert.equal(p1.options.readResult, true);
    assert.throws(() => dexctl.parseArgs(['status', '--room']), /requires a value/);

    // sourceFrom
    const src = dexctl.sourceFrom({ agyPid: '42' });
    assert.equal(src.targetId, 'local:antigravity-existing:42');
    assert.throws(() => dexctl.sourceFrom({}), /Provide --agy-pid/);

    // commandFrom matrix
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['onboard', '--room', 'r1'])).action, 'onboard');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['rooms'])).action, 'rooms');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['targets'])).action, 'targets');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['create-room', 'War', 'Room'])).name, 'War Room');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['rename-room', 'New', '--room', 'r1'])).action, 'rename_room');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['configure-room', '--room', 'r1', '--max-turns', '5', '--context-messages', '10', '--auto-relay', 'true', '--user-name', 'Drift'])).autoRelay, true);
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['status', '--room', 'r1'])).action, 'status');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['tool-result-status', 'req-1', '--read-result'])).includeText, true);
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['checkpoint', 'saved'])).note, 'saved');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['read-checkpoint'])).action, 'read_checkpoint');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['rename-self', 'Astro'])).name, 'Astro');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['relay-self', 'on'])).enabled, true);
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['clear-chat'])).action, 'clear_chat');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['delete-room', 'r1'])).room, 'r1');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['use-room', 'r1'])).action, 'use_room');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['add-agent', '--room', 'r1', '--target-class', 'local-origin', '--target-id', 't1', '--name', 'Eve'])).action, 'add_agent');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['rename-agent', '--room', 'r1', '--member', 'm1', '--name', 'Iris'])).action, 'rename_agent');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['set-agent-relay', 'off', '--room', 'r1', '--member', 'm1'])).enabled, false);
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['remove-agent', '--room', 'r1', '--member', 'm1'])).action, 'remove_agent');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['stop-relay', '--room', 'r1'])).action, 'stop_relay');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['continue-relay', '--room', 'r1', '--turns', '3'])).turns, '3');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['resume', 'go'])).relay, true);
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['report-post-idle', 'job-1', '--result', 'success', '--summary', 'done', '--doctor-ok', 'true', '--global-idle', 'true', '--adapter-revision', '2'])).adapterRevision, 2);
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['post-idle-status'])).action, 'post_idle_status');
    assert.equal(dexctl.commandFrom(dexctl.parseArgs(['help'])).action, 'help');
    assert.throws(() => dexctl.commandFrom(dexctl.parseArgs(['bogus'])), /Unknown command/);

    // Fake WebSocket helpers: runExtensionReload, runDisposableRoomCleanup, runPassiveRecoveryResolution
    class FakeWs extends EventEmitter {
        constructor() { super(); this.sent = []; queueMicrotask(() => this.emit('open')); }
        send(raw) {
            const msg = JSON.parse(raw);
            this.sent.push(msg);
            if (msg.type === 'reload_extension') {
                queueMicrotask(() => {
                    this.emit('message', JSON.stringify({ type: 'reloading_extension' }));
                    this.emit('message', JSON.stringify({ type: 'bridge_status', connected: false }));
                    this.emit('message', JSON.stringify({ type: 'bridge_status', connected: true }));
                });
            } else if (msg.type === 'cleanup_disposable_rooms') {
                queueMicrotask(() => this.emit('message', JSON.stringify({ type: 'cleanup_disposable_rooms_result', requestId: msg.requestId, ok: true, removed: 2 })));
            } else if (msg.type === 'resolve_passive_recovery') {
                queueMicrotask(() => this.emit('message', JSON.stringify({ type: 'resolve_passive_recovery_result', requestId: msg.requestId, ok: true })));
            }
        }
        close() {}
    }
    const reloadRes = await dexctl.runExtensionReload(2000, FakeWs, async () => ({ ok: false }));
    assert.equal(reloadRes.ok, true);
    const cleanupRes = await dexctl.runDisposableRoomCleanup(2000, FakeWs);
    assert.equal(cleanupRes.removed, 2);
    if (typeof dexctl.runPassiveRecoveryResolution === 'function') {
        const recRes = await dexctl.runPassiveRecoveryResolution({ roomId: 'r1', recoveryRequestId: 'turn-1' }, 2000, FakeWs);
        assert.equal(recRes.ok, true);
    }
});
