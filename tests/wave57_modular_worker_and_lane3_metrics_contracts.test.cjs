'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const childProcess = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

test('lane3-runtime-metrics computes CPU clocks, deltas, port PID lookup, Windows/POSIX snapshots, and bounded sampler lifecycle', async () => {
  const modPath = path.join(ROOT, 'tools/qualification/lane3-runtime-metrics.cjs');
  const origExec = childProcess.execFileSync;
  const origPlatform = Object.getOwnPropertyDescriptor(process, 'platform');

  try {
    let calls = [];
    let shouldThrow = false;
    childProcess.execFileSync = (cmd, args) => {
      if (shouldThrow) throw new Error('no-tool');
      calls.push({ cmd, args });
      if (cmd === 'powershell.exe') {
        const script = String(args[args.length - 1] || '');
        if (script.includes('Get-NetTCPConnection')) return '4242\n';
        return JSON.stringify([
          { ProcessId: 4242, ParentProcessId: 1, Name: 'python.exe', WorkingSetSize: 102400, KernelModeTime: 500000, UserModeTime: 500000, CreationDate: 't0' },
          { ProcessId: 4243, ParentProcessId: 4242, Name: 'node.exe', WorkingSetSize: 51200, KernelModeTime: 200000, UserModeTime: 300000, CreationDate: 't0' },
        ]);
      }
      if (cmd === 'lsof') return '7777\n';
      if (cmd === 'ps') {
        return [
          '7777 1 100 00:01:00 Thu Jan 01 00:00:00 2027 python',
          '7778 7777 50 1-00:00:10 Thu Jan 01 00:00:00 2027 node',
        ].join('\n');
      }
      throw new Error(`unexpected cmd ${cmd}`);
    };

    delete require.cache[require.resolve(modPath)];
    const metrics = require(modPath);

    // cpuClockMs variants
    assert.equal(metrics.cpuClockMs('01:02'), 62000);
    assert.equal(metrics.cpuClockMs('01:02:03'), 3723000);
    assert.equal(metrics.cpuClockMs('2-00:00:05'), (2 * 86400 + 5) * 1000);
    assert.equal(metrics.cpuClockMs('bad'), null);

    // cpuDelta baseline + matched + counter-decrease skip
    assert.deepEqual(metrics.cpuDelta(null, [], 100), { cpuDeltaMs: null, cpuPercentOneCore: null, cpuMatchedProcesses: 0 });
    const prev = [{ pid: 10, startedAt: 's1', cpuTimeMs: 100 }, { pid: 11, startedAt: 's1', cpuTimeMs: 500 }];
    const curr = [{ pid: 10, startedAt: 's1', cpuTimeMs: 350 }, { pid: 11, startedAt: 's1', cpuTimeMs: 100 }];
    const d = metrics.cpuDelta(prev, curr, 500);
    assert.equal(d.cpuDeltaMs, 250);
    assert.equal(d.cpuPercentOneCore, 50);
    assert.equal(d.cpuMatchedProcesses, 1);

    // Windows portPid + sampler lifecycle + maxSamples ring buffer
    Object.defineProperty(process, 'platform', { value: 'win32', configurable: true });
    assert.equal(metrics.portPid('bad'), 0);
    assert.equal(metrics.portPid(8765), 4242);

    const sampler = metrics.createRuntimeSampler({ backendPort: 8765, controllerRootPids: [4242], intervalMs: 1000, maxSamples: 1 });
    await sampler.start('phase-a');
    const snap = await sampler.stop();
    assert.equal(snap.backendPid, 4242);
    assert.equal(snap.sampleCount, 2);
    assert.equal(snap.retainedSampleCount, 1);
    assert.equal(snap.samples[0].rssBytes, 153600);

    // POSIX portPid + posixSnapshot + missing backendPid warning
    Object.defineProperty(process, 'platform', { value: 'linux', configurable: true });
    assert.equal(metrics.portPid(8765), 7777);
    const posixSampler = metrics.createRuntimeSampler({ backendPort: 8765, intervalMs: 1000 });
    await posixSampler.start('linux-run');
    const pSnap = await posixSampler.stop();
    assert.equal(pSnap.samples[0].processCount, 2);

    shouldThrow = true;
    assert.equal(metrics.portPid(8765), 0);
    const warnSampler = metrics.createRuntimeSampler({ backendPort: 9999 });
    assert.equal(warnSampler.snapshot().warnings.length, 1);
  } finally {
    childProcess.execFileSync = origExec;
    if (origPlatform) Object.defineProperty(process, 'platform', origPlatform);
    delete require.cache[require.resolve(modPath)];
  }
});

test('modular-state-sync.capture.worker workerMain hashes nested types, caches sections, ignores volatile keys, and rejects invalid inputs', () => {
  const absPath = path.join(ROOT, 'js/modules/features/modular-state-sync/modular-state-sync.capture.worker.js');
  const code = fs.readFileSync(absPath, 'utf8');
  const windowObj = {
    addEventListener() {},
    TextEncoder,
    Worker: undefined,
    Blob: undefined,
    URL: undefined,
  };
  const ctx = vm.createContext({
    window: windowObj,
    globalThis: windowObj,
    Object, Array, Map, Set, Math, Error, TypeError, Promise, Number, String, JSON,
    ArrayBuffer, Uint8Array, TextEncoder, TextDecoder,
    setTimeout, clearTimeout,
  });
  vm.runInContext(code, ctx, { filename: absPath });
  const workerCode = windowObj.EveModularCaptureWorker._sourceForTests();
  const responses = [];
  const selfObj = {
    onmessage: null,
    postMessage(msg) { responses.push(msg); },
  };
  // Prepend 4 newlines so workerMain line numbers align with modular-state-sync.capture.worker.js!
  const workerCtx = vm.createContext({
    self: selfObj,
    Object, Array, Map, Set, Math, Error, TypeError, Number, String, JSON,
    ArrayBuffer, Uint8Array, TextDecoder,
  });
  vm.runInContext('\n\n\n\n' + workerCode, workerCtx, { filename: absPath });

  // Non-hash-parts ignored
  selfObj.onmessage({ data: { type: 'ping' } });
  assert.equal(responses.length, 0);

  // Hash string + ArrayBuffer + Uint8Array view, ignoring volatile keys ('date', 'generatedAt', 'lastUpdated')
  const enc = new TextEncoder();
  const buf = enc.encode(JSON.stringify({ a: 1, b: [true, false, null, 'txt'], date: '2026-01-01', lastUpdated: 1 })).buffer;
  const view = enc.encode(JSON.stringify({ nested: { x: 2, generatedAt: 'old' } }));
  selfObj.onmessage({ data: { type: 'hash-parts', id: 1, entries: [['secA', buf], ['secB', view], ['lastUpdated', '"t1"']] } });
  assert.equal(responses[0].ok, true);
  assert.match(responses[0].hash, /^sections-v1:[0-9a-f]{16}$/);

  // Volatile change yields identical hash & reuses sectionCache for unchanged secA
  const view2 = enc.encode(JSON.stringify({ nested: { x: 2, generatedAt: 'new' } }));
  selfObj.onmessage({ data: { type: 'hash-parts', id: 2, entries: [['secA', buf], ['secB', view2], ['lastUpdated', '"t2"']] } });
  assert.equal(responses[1].hash, responses[0].hash);

  // Error paths: non-array entries, duplicate keys, non-string key, invalid value type
  selfObj.onmessage({ data: { type: 'hash-parts', id: 3, entries: 'bad' } });
  assert.equal(responses[2].ok, false);
  selfObj.onmessage({ data: { type: 'hash-parts', id: 4, entries: [['k', '1'], ['k', '2']] } });
  assert.equal(responses[3].ok, false);
  selfObj.onmessage({ data: { type: 'hash-parts', id: 5, entries: [[123, '1']] } });
  assert.equal(responses[4].ok, false);
  selfObj.onmessage({ data: { type: 'hash-parts', id: 6, entries: [['k', {}]] } });
  assert.equal(responses[5].ok, false);
});
