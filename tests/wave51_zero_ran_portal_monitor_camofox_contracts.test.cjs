'use strict';
/* Wave 51 behavioral contracts for 4 zero-ran modules (runtime-asset-reachability-audit, camofox doctor, monitor_loader, audioProgressUpdater). */
const test = require('node:test');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

test('runtime-asset-reachability-audit runs unmodified against live repo in JSON and text modes', () => {
    const scriptPath = path.join(ROOT, 'tools/audit/runtime-asset-reachability-audit.js');
    const jsonOut = execFileSync(process.execPath, [scriptPath, '--json'], {
        cwd: ROOT, encoding: 'utf8', timeout: 8000,
    });
    const report = JSON.parse(jsonOut);
    assert.ok(Array.isArray(report.roots) && report.roots.length >= 1);
    assert.equal(report.disconnected.length, 0);
    assert.equal(report.unresolved.length, 0);

    const textOut = execFileSync(process.execPath, [scriptPath], {
        cwd: ROOT, encoding: 'utf8', timeout: 8000,
    });
    assert.match(textOut, /RUNTIME_ASSET_REACHABILITY_OK/);
});

test('camofox doctor verifies runtime and browser checks and fails closed on missing artifacts', () => {
    const scriptPath = path.join(ROOT, 'tools/camofox-runtime/scripts/doctor.cjs');
    const raw = fs.readFileSync(scriptPath, 'utf8');
    // Preserve exact byte length of the shebang line so V8 offsets stay aligned if inspected.
    const runnable = raw.replace(/^#![^\r\n]*/, (m) => '//' + ' '.repeat(Math.max(0, m.length - 2)));

    function runDoctor({ argv = ['node', 'doctor.cjs'], existsMap = {}, pkgJson = '{"version":"1.2.3"}', manifestJson = '{"version":"1.0","release":"r1"}', dbOk = 1 } = {}) {
        const logs = [];
        const errs = [];
        const proc = { argv, platform: 'win32', exitCode: 0 };
        const fakeFs = {
            existsSync: (p) => Boolean(existsMap[path.basename(p)] ?? existsMap[p]),
            readFileSync: (p) => path.basename(p) === 'package.json' ? pkgJson : manifestJson,
        };
        const fakeModule = {
            createRequire: () => () => class FakeDb {
                prepare() { return { get: () => ({ ok: dbOk }) }; }
                close() {}
            },
        };
        const sandbox = {
            __dirname: path.dirname(scriptPath),
            process: proc,
            console: { log: (...a) => logs.push(a.join(' ')), error: (...a) => errs.push(a.join(' ')) },
            require: (id) => (id === 'node:fs' ? fakeFs : id === 'node:module' ? fakeModule : require(id)),
        };
        vm.runInNewContext(runnable, sandbox, { filename: scriptPath });
        return { exitCode: proc.exitCode, logs, errs };
    }

    // Healthy full check.
    const okAll = runDoctor({
        existsMap: { 'server.js': true, 'version.json': true, 'camoufox.exe': true },
    });
    assert.equal(okAll.exitCode, 0);
    assert.ok(okAll.logs.some((l) => l.includes('CAMOFOX_NODE_RUNTIME_OK') && l.includes('1.2.3')));
    assert.ok(okAll.logs.some((l) => l.includes('CAMOFOX_LOCAL_BROWSER_OK')));

    // --runtime fails closed when server.js missing or sqlite check fails.
    const missSrv = runDoctor({ argv: ['node', 'doctor.cjs', '--runtime'], existsMap: { 'server.js': false } });
    assert.equal(missSrv.exitCode, 1);
    assert.ok(missSrv.errs.some((e) => e.includes('server.js is missing')));

    const badDb = runDoctor({ argv: ['node', 'doctor.cjs', '--runtime'], existsMap: { 'server.js': true }, dbOk: 0 });
    assert.equal(badDb.exitCode, 1);
    assert.ok(badDb.errs.some((e) => e.includes('better-sqlite3')));

    // --browser fails closed when manifest/exe missing or manifest invalid.
    const missBrowser = runDoctor({ argv: ['node', 'doctor.cjs', '--browser'], existsMap: { 'version.json': false } });
    assert.equal(missBrowser.exitCode, 1);
    assert.ok(missBrowser.errs.some((e) => e.includes('CAMOFOX_INSTALL_INCOMPLETE')));

    const badManifest = runDoctor({
        argv: ['node', 'doctor.cjs', '--browser'],
        existsMap: { 'version.json': true, 'camoufox.exe': true },
        manifestJson: '{"version":""}',
    });
    assert.equal(badManifest.exitCode, 1);
    assert.ok(badManifest.errs.some((e) => e.includes('manifest is invalid')));
});

test('server monitor_loader injects stylesheet and loads monitor scripts sequentially', () => {
    const filePath = path.join(ROOT, 'server/server_monitor_files/monitor_loader.js');
    const headNodes = [];
    const bodyNodes = [];
    const logs = [];
    const errs = [];
    const doc = {
        createElement: (tag) => ({ tag, rel: '', href: '', src: '', onload: null, onerror: null }),
        head: { appendChild: (n) => headNodes.push(n) },
        body: { appendChild: (n) => bodyNodes.push(n) },
    };
    vm.runInNewContext(fs.readFileSync(filePath, 'utf8'), {
        document: doc,
        console: { log: (...a) => logs.push(a.join(' ')), error: (...a) => errs.push(a.join(' ')) },
    }, { filename: filePath });

    assert.equal(headNodes.length, 1);
    assert.equal(headNodes[0].rel, 'stylesheet');
    assert.match(headNodes[0].href, /server_monitor_files\/css\/monitor_styles\.css/);

    // Drive all 5 sequential script onload steps + exercise onerror logging.
    assert.equal(bodyNodes.length, 1);
    bodyNodes[0].onerror(new Error('transient'));
    assert.equal(errs.length, 1);
    for (let i = 0; i < 5; i += 1) {
        bodyNodes[i].onload();
    }
    assert.equal(bodyNodes.length, 5);
    assert.ok(logs.some((l) => l.includes('All monitor scripts loaded.')));
});

test('audioProgressUpdater tracks progress, clamps completion idempotently, and handles stops/errors', () => {
    const filePath = path.join(ROOT, 'js/modules/gemini/agentic/audio_proc/audio_progress_ui/audioProgressUpdater.js');
    const frames = [];
    const cancelled = [];
    const errs = [];
    const sandbox = {
        requestAnimationFrame: (fn) => { frames.push(fn); return frames.length; },
        cancelAnimationFrame: (id) => { cancelled.push(id); },
        formatTime: (sec) => {
            const s = Math.max(0, Math.floor(sec));
            return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
        },
        Math,
        console: { log() {}, error: (...a) => errs.push(a.join(' ')) },
    };
    vm.runInNewContext(fs.readFileSync(filePath, 'utf8'), sandbox, { filename: filePath });

    // Early returns for null/not-playing and missing required elements.
    sandbox.startProgressUpdates(null);
    sandbox.startProgressUpdates({ isPlaying: false });
    sandbox.startProgressUpdates({ isPlaying: true, animationFrame: 99 });
    assert.deepEqual(cancelled, [99]);
    assert.equal(errs.length, 1);

    // Active playback -> mid tick (at 3.0s log threshold) -> completion tick -> idempotent completion.
    let completedCount = 0;
    const icon = { textContent: 'pause' };
    const container = {
        isPlaying: true,
        audioSource: { active: true },
        audioContext: { currentTime: 13.0 },
        playbackStartTime: 10.0,
        playbackStartPosition: 0.0,
        audioDuration: 10.0,
        progressBar: { style: { width: '0%' } },
        timeDisplay: { textContent: '' },
        playButton: { querySelector: () => icon },
        animationFrame: null,
        onPlaybackComplete: () => { completedCount += 1; },
    };
    sandbox.startProgressUpdates(container);
    assert.equal(frames.length, 1);
    frames[0](); // 3s / 10s = 30%
    assert.equal(container.progressBar.style.width, '30%');
    assert.equal(container.timeDisplay.textContent, '00:03 / 00:10');
    assert.equal(frames.length, 2);

    // Advance past duration -> triggers completion cleanup & callback once.
    container.audioContext.currentTime = 25.0;
    frames[1]();
    assert.equal(icon.textContent, 'play_arrow');
    assert.equal(container.progressBar.style.width, '0%');
    assert.equal(container.timeDisplay.textContent, '00:00 / 00:10');
    assert.equal(container.isPlaying, false);
    assert.equal(container.audioSource, null);
    assert.equal(completedCount, 1);

    // Already stopped container exits immediately without throwing; broken audioContext logs error.
    frames[1]();
    assert.equal(completedCount, 1);

    const broken = {
        isPlaying: true,
        audioSource: {},
        get audioContext() { throw new Error('ctx-lost'); },
        playbackStartTime: 0,
        playbackStartPosition: 0,
        audioDuration: 5,
        progressBar: { style: { width: '' } },
        timeDisplay: { textContent: '' },
    };
    sandbox.startProgressUpdates(broken);
    frames.at(-1)();
    assert.ok(errs.length >= 2);
});
