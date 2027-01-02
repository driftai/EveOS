#!/usr/bin/env node
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import quietChildSuite from './helpers/quiet_child_suite.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const RESULT_DIR = path.join(ROOT, 'data', 'runtime', 'smoke-results');
const CACHE_FILE = path.join(RESULT_DIR, 'fast-pass-cache.json');
const MAX_FAILURE_LINES = 38;
const MAX_FAILURE_LINE_CHARS = 700;
const MAX_CAPTURE_CHARS = 3 * 1024 * 1024;
// Docs-only edits should not invalidate a reusable fast code-smoke pass.
const CODE_EXTENSIONS = new Set(['.js', '.mjs', '.cjs', '.py', '.html', '.css', '.json', '.bat', '.ps1']);
const FINGERPRINT_FILES = new Set(['requirements.txt', 'package.json', 'package-lock.json', 'config/eveos-ports.json']);
const SKIP_PARTS = ['/node_modules/', '/data/runtime/', '/test-results/', '/.git/', '/js/vendor/', '/public/vendor/'];

const PROFILES = Object.freeze({
  fast: ['test:guardrails', 'smoke:regressions', 'smoke:capability-surfaces', 'smoke:capability-behavior', 'smoke:local-moe', 'smoke:agent-nexus', 'smoke:nexus-browser', 'smoke:watchfusion'],
  deep: [
    'test:guardrails', 'smoke:regressions', 'smoke:control-plane', 'smoke:selective-reload-browser', 'smoke:capability-surfaces', 'smoke:capability-behavior',
    'smoke:core-storage', 'smoke:knowledge-cache', 'smoke:world-book', 'smoke:nexus-functional',
    'smoke:audioflix-backup-roundtrip', 'smoke:local-moe', 'smoke:agent-nexus', 'smoke:search-monitor', 'smoke:audioflix-state', 'smoke:audioflix-playback',
    'smoke:audioflix-piano', 'smoke:piano-queue', 'smoke:piano-metadata', 'smoke:nexus-browser', 'smoke:watchfusion',
    // Checks no other lane ran (dex lanes, 2026-12-23); most guard code nothing else reaches.
    'smoke:agent-nexus-browser', 'smoke:api-bridge-reconciliation', 'smoke:api-browser-cache-display',
    'smoke:api-search-state-reinforcement', 'smoke:audioflix-hotkeys', 'smoke:audioflix-local-service-contracts',
    'smoke:audioflix-mocked-contracts', 'smoke:audioflix-offline-core-integrity',
    'smoke:audioflix-queue-view-pointer-browser', 'smoke:backup-topology-reconciliation',
    'smoke:bookmark-browser-integrity', 'smoke:camofox-local-installer', 'smoke:card-launch-scope',
    'smoke:content-actions-integrity', 'smoke:dashboard-core', 'smoke:dashboard-hidden-state',
    'smoke:datapack-nebula-integrity', 'smoke:folder-dashboard-integrity', 'smoke:gemini-offline-context-integrity',
    'smoke:library-modal-integrity', 'smoke:local-ui-stragglers', 'smoke:mocked-ui-contracts',
    'smoke:nexus-integration-spine', 'smoke:nexus-linked-library-micro', 'smoke:nexus-query-diagnostics',
    'smoke:nexus-state-integrity', 'smoke:nexus-view-state-integrity', 'smoke:piano-layout-preference',
    'smoke:piano-resilience', 'smoke:piano-view-split', 'smoke:quick-ui-integrity', 'smoke:search-monitor-browser',
    'smoke:search-monitor-runtime-harness', 'smoke:selfhost-data-browser-contracts',
    'smoke:selfhost-library-browser-contracts', 'smoke:selfhost-smart-browser-contracts',
    'smoke:sidebar-pointer-integrity', 'smoke:sidebar-structure-core',
    'smoke:smoke-registry-contract', 'smoke:storage-reconciliation', 'smoke:surface-ownership',
    'smoke:workspace-ui-integrity',
    // Healthy but slow (2 to 5 min each standalone); they carry once passed.
    'smoke:bookmark-mutation-integrity', 'smoke:unidex-smart-integrity', 'smoke:workspace-scope-reconciliation'
  ],
  security: ['test:guardrails', 'smoke:server-security', 'smoke:browser-emulator-security', 'smoke:watchfusion-security', 'smoke:agent-nexus', 'smoke:nexus-browser-security'],
  'ai-control': [
    'test:guardrails',
    'smoke:service-reload',
    'smoke:selective-reload-browser',
    'smoke:chat-handoff',
    'smoke:capability-surfaces',
    'smoke:capability-behavior',
    'smoke:nexus-functional',
    'smoke:search-monitor-runtime-harness',
    'smoke:agent-nexus',
    'smoke:local-moe',
    'smoke:nexus-browser',
    'smoke:nexus-browser-security',
    'smoke:search-monitor',
    'smoke:search-monitor-browser'
  ]
});

function argValue(args, name, fallback = '') {
  const index = args.indexOf(name);
  return index >= 0 && args[index + 1] ? args[index + 1] : fallback;
}

function gitFiles(args) {
  const result = spawnSync('git', args, { cwd: ROOT, encoding: 'utf8', windowsHide: true });
  return result.status === 0 ? String(result.stdout || '').split(/\r?\n/).filter(Boolean) : [];
}

function trackedInputs() {
  const candidates = new Set([
    ...gitFiles(['ls-files']),
    ...gitFiles(['ls-files', '--others', '--exclude-standard'])
  ]);
  return [...candidates]
    .map((relative) => relative.replace(/\\/g, '/'))
    .filter((relative) => CODE_EXTENSIONS.has(path.extname(relative).toLowerCase()) || FINGERPRINT_FILES.has(relative))
    .filter((relative) => !SKIP_PARTS.some((part) => `/${relative}`.includes(part)))
    .sort();
}

function commandIdentity(command, args) {
  const result = spawnSync(command, args, {
    cwd: ROOT,
    encoding: 'utf8',
    windowsHide: true,
    timeout: 15000
  });
  if (result.status !== 0) return '';
  return String(result.stdout || result.stderr || '').trim();
}

function pythonIdentity() {
  const candidates = process.platform === 'win32'
    ? [['python', ['--version']], ['py', ['-3', '--version']]]
    : [['python3', ['--version']], ['python', ['--version']]];
  for (const [command, args] of candidates) {
    const identity = commandIdentity(command, args);
    if (identity) return identity;
  }
  return '';
}

function runtimeFingerprintFacts() {
  const envKeys = [
    'PW_BROWSER_NAME', 'PLAYWRIGHT_BROWSER_NAME',
    'PW_BROWSER_CHANNEL', 'PLAYWRIGHT_BROWSER_CHANNEL',
    'PW_EXECUTABLE_PATH', 'PLAYWRIGHT_EXECUTABLE_PATH',
    'PW_CDP_ENDPOINT', 'PLAYWRIGHT_CDP_ENDPOINT',
    'PW_BROWSER_WS_ENDPOINT', 'PLAYWRIGHT_BROWSER_WS_ENDPOINT'
  ];
  return {
    platform: process.platform,
    arch: process.arch,
    osRelease: os.release(),
    node: process.versions.node,
    python: pythonIdentity(),
    browserEnv: Object.fromEntries(envKeys.map((key) => [key, process.env[key] || '']))
  };
}

function inputFingerprint() {
  const hash = crypto.createHash('sha256');
  hash.update(JSON.stringify(runtimeFingerprintFacts()) + '\n');
  for (const relative of trackedInputs()) {
    const absolute = path.join(ROOT, relative);
    let stat;
    try { stat = fs.statSync(absolute); } catch { continue; }
    if (!stat.isFile()) continue;
    hash.update(`${relative}:${stat.size}\n`);
    hash.update(fs.readFileSync(absolute));
  }
  return hash.digest('hex');
}

function reusableFastPass(fingerprint) {
  try {
    const cached = JSON.parse(fs.readFileSync(CACHE_FILE, 'utf8'));
    return cached.status === 'PASS' && cached.profile === 'fast' && cached.inputFingerprint === fingerprint
      ? cached : null;
  } catch {
    return null;
  }
}

function bounded(value, max = MAX_CAPTURE_CHARS) {
  const text = String(value || '');
  return text.length > max ? `${text.slice(0, max)}\n[truncated at ${max} characters]` : text;
}

function failureContext(value) {
  const lines = String(value || 'Unknown failure')
    .replace(/\u001b\[[0-9;]*m/g, '')
    .split(/\r?\n/)
    .map((line) => line.trimEnd())
    .filter(Boolean);
  const relevant = lines.filter((line) => /error|fail|traceback|assert|expected|received|timeout|not found|exception|diagnostic|screenshot|trace\.zip|at\s+\S+/i.test(line));
  return (relevant.length ? relevant : lines)
    .slice(0, MAX_FAILURE_LINES)
    .map((line) => line.slice(0, MAX_FAILURE_LINE_CHARS))
    .join('\n');
}

function canExpandFreshGuards() {
  if (process.env.EVEOS_SERIAL_PROFILE === '1' || process.env.DEX_FULL === '1'
      || process.env.DEX_OBSERVE === '0' || process.env.DEX_OBSERVE_ROOT || process.env.EVEOS_DEX_CAPTURE_DIR
      || !fs.existsSync(path.join(ROOT, 'tools/qualification/eveos_publication_scope.py'))) return false;
  const { scripts } = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'));
  return scripts['dex:guardrails'] === 'python -B tools/qualification/eveos_publication_scope.py --guardrails'
    && !['pre', 'post'].some(p => scripts[p + 'test:guardrails'] || scripts[p + 'dex:guardrails']);
}

function runScript(name, verbose, freshGuards) {
  const windows = process.platform === 'win32';
  const prefix = observePrefix();
  const perCheckGuardrails = name === 'test:guardrails' && prefix && prefix.includes('--reuse')
    && process.env.DEX_FULL !== '1'
    && fs.existsSync(path.join(ROOT, 'tools/qualification/eveos_publication_scope.py'));
  // Keep the owned npm stage fresh. Only its independent checks may overlap.
  const npm = freshGuards && name === 'test:guardrails' && canExpandFreshGuards()
    ? ['npm', 'run', '--silent', 'dex:guardrails', '--', '--full']
    : perCheckGuardrails
    ? [prefix[0], '-B', 'tools/qualification/eveos_publication_scope.py', '--guardrails']
    : [...(prefix || []), 'npm', 'run', '--silent', name];
  const command = windows ? (process.env.ComSpec || 'cmd.exe') : npm[0];
  const args = windows ? ['/d', '/s', '/c', npm.join(' ')] : npm.slice(1);
  // Keep the parent's console available even when the timed gate captures stdio.
  const visible = windows && process.env.EVEOS_VISIBLE_TEST_CONSOLE === '1';
  if (visible) {
    const terminal = fs.openSync('\\\\.\\CONOUT$', 'w');
    try { fs.writeSync(terminal, '[EveOS] ' + name + '\n'); }
    finally { fs.closeSync(terminal); }
  }
  const started = process.hrtime.bigint();
  const result = spawnSync(command, args, {
    cwd: ROOT,
    encoding: 'utf8',
    windowsHide: !visible,
    maxBuffer: MAX_CAPTURE_CHARS
  });
  const output = [result.stdout, result.stderr].filter(Boolean).join('\n');
  if (verbose && output) process.stdout.write(output.endsWith('\n') ? output : `${output}\n`);
  const seconds = Number(process.hrtime.bigint() - started) / 1e9;
  return { name, ok: result.status === 0, status: result.status, seconds, output,
    error: result.error?.message || '' };
}

function publishProfileTiming(profile, results, destination) {
  // These are npm wrapper outcomes, not proof that an inner suite ran freshly.
  const name = `smoke-profile-${profile}`;
  const rows = results.map(({ name: id, status: exitCode, seconds }) =>
    ({ id, runtime: 'npm', exitCode, seconds: Number(seconds.toFixed(3)) }));
  quietChildSuite.publishOwnedReport(ROOT, destination, name, {
    schema: 'eveos.quiet-child-suite.v1', name, ok: results.every(result => result.ok),
    totalSeconds: Number(rows.reduce((sum, result) => sum + result.seconds, 0).toFixed(3)),
    results: rows
  });
}

function writeFailure(profile, results) {
  fs.mkdirSync(RESULT_DIR, { recursive: true });
  const file = path.join(RESULT_DIR, `${profile}-failure.log`);
  const body = results.map((result) => [
    `===== ${result.name} (status ${result.status}) =====`,
    result.error,
    bounded(result.output)
  ].filter(Boolean).join('\n')).join('\n\n');
  fs.writeFileSync(file, body, 'utf8');
  return path.relative(ROOT, file).replace(/\\/g, '/');
}

function saveFastPass(fingerprint, passCount) {
  fs.mkdirSync(RESULT_DIR, { recursive: true });
  fs.writeFileSync(CACHE_FILE, JSON.stringify({
    timestamp: new Date().toISOString(),
    status: 'PASS',
    profile: 'fast',
    inputFingerprint: fingerprint,
    pass: passCount,
    fail: 0
  }, null, 2), 'utf8');
}

// Each script runs under `dex observe --reuse`: what it executes and reads feeds DEX, and a script
// whose last pass footprint is unchanged carries that pass instead of running again. DEX_FULL=1
// reruns everything; DEX_OBSERVE=0, a checkout without the observer, or no Python runs plainly.
let observer;
function observePrefix() {
  if (observer !== undefined) return observer;
  observer = null;
  // An owned fresh FAST run forbids preloads and never carries, so it runs plainly (no DEX_OBSERVE=0 by hand).
  const ownedFresh = process.env.EVEOS_EVENT_BUS_OWNED_RUN && process.env.EVEOS_REQUIRE_FRESH_SMOKES === '1';
  if (process.env.DEX_OBSERVE === '0' || process.env.DEX_OBSERVE_ROOT || ownedFresh) return observer;
  if (!fs.existsSync(path.join(ROOT, 'tools/dex/check_reuse.py'))) return observer;
  const python = process.platform === 'win32' ? 'python' : 'python3';
  const probe = spawnSync(python, ['--version'], { windowsHide: true });
  // A qualification lane that requires fresh smokes still records footprints but never carries.
  const reuse = process.env.EVEOS_REQUIRE_FRESH_SMOKES === '1' ? [] : ['--reuse'];
  if (!probe.error && probe.status === 0) observer = [python, '-B', 'tools/dex/dex.py', 'observe', ...reuse, '--'];
  return observer;
}

function main() {
  const args = process.argv.slice(2);
  const profile = argValue(args, '--profile', 'fast');
  const verbose = args.includes('--verbose') || args.includes('-v');
  const forceFresh = args.includes('--fresh') || args.includes('--no-reuse')
    || process.env.EVEOS_REQUIRE_FRESH_SMOKES === '1' || process.env.DEX_FULL === '1';
  const reuse = !forceFresh;
  const scoped = args.includes('--scoped');
  const additional = argValue(args, '--also-profile', '');
  if (!Object.hasOwn(PROFILES, profile) || (additional && !Object.hasOwn(PROFILES, additional))) {
    console.error(`Unknown EveOS smoke profile: ${profile}`);
    process.exit(2);
  }
  const combined = [...PROFILES[profile], ...(additional ? PROFILES[additional] : [])];
  const scripts = [...new Set(combined.map(name =>
    scoped && name === 'smoke:capability-surfaces' ? 'smoke:capability-surfaces:release' : name
  ))];
  if (args.includes('--list-scripts')) {
    console.log(JSON.stringify(scripts));
    return;
  }

  const standaloneFast = profile === 'fast' && !additional && !scoped;
  const fingerprint = standaloneFast ? inputFingerprint() : null;
  if (standaloneFast && reuse && !verbose) {
    const cached = reusableFastPass(fingerprint);
    if (cached) {
      console.log(`EVEOS SMOKE: REUSED PASS ${cached.pass} | FAIL 0 | PROFILE fast`);
      return;
    }
  }

  const scopeScript = path.join(ROOT, 'tools', 'qualification', 'eveos_publication_scope.py');
  const ownedFresh = Boolean(process.env.EVEOS_EVENT_BUS_OWNED_RUN && process.env.EVEOS_REQUIRE_FRESH_SMOKES === '1');
  const prefix = observePrefix();
  if (!ownedFresh && process.env.EVEOS_TIMED_CHILD_REPORT_DIR === undefined && !verbose
      && process.env.EVEOS_SERIAL_PROFILE !== '1' && prefix && fs.existsSync(scopeScript)) {
    const leafArgs = ['-B', scopeScript, '--scripts', ...scripts, ...(forceFresh ? ['--full'] : [])];
    const started = process.hrtime.bigint();
    const res = spawnSync(prefix[0], leafArgs, { cwd: ROOT, encoding: 'utf8', windowsHide: true, maxBuffer: MAX_CAPTURE_CHARS });
    const output = [res.stdout, res.stderr].filter(Boolean).join('\n');
    if (res.status !== 0) {
      const diagnostic = writeFailure(profile, [{ name: `profile:${profile}`, ok: false, status: res.status,
        seconds: Number(process.hrtime.bigint() - started) / 1e9, output, error: res.error?.message || '' }]);
      console.error(`EVEOS SMOKE: PASS 0 | FAIL 1 | PROFILE ${profile}`);
      console.error(failureContext(res.error?.message || output));
      console.error(`[DIAGNOSTIC] ${diagnostic}`);
      process.exit(1);
    }
    const match = output.match(/EVEOS_PROFILE_LEAVES reused=(\d+) ran=(\d+) parallel=(\d+) serial=(\d+) total=(\d+)/);
    if (match) console.log(`DEX_REUSE carried ${match[1]} | ran ${match[2]} (parallel ${match[3]}, serial ${match[4]}, leaves ${match[5]})`);
    if (standaloneFast) saveFastPass(fingerprint, scripts.length);
    console.log(`EVEOS SMOKE: PASS ${scripts.length} | FAIL 0 | PROFILE ${profile}`);
    return;
  }

  const results = [];
  for (const script of scripts) {
    const result = runScript(script, verbose, ownedFresh && scoped && profile === 'fast' && !additional);
    results.push(result);
    if (!result.ok) break;
  }

  if (process.env.EVEOS_TIMED_CHILD_REPORT_DIR !== undefined) {
    publishProfileTiming(profile, results, process.env.EVEOS_TIMED_CHILD_REPORT_DIR);
  }
  const failed = results.filter((result) => !result.ok);
  if (failed.length) {
    const diagnostic = writeFailure(profile, results);
    console.error(`EVEOS SMOKE: PASS ${results.length - failed.length} | FAIL ${failed.length} | PROFILE ${profile}`);
    for (const result of failed) {
      console.error(`[FAIL] ${result.name}`);
      console.error(failureContext(result.error || result.output));
    }
    console.error(`[DIAGNOSTIC] ${diagnostic}`);
    process.exit(1);
  }

  const reused = results.filter((result) => /DEX_REUSED /.test(result.output)).length;
  if (observePrefix()) console.log(`DEX_REUSE carried ${reused} | ran ${results.length - reused}`);
  if (standaloneFast) saveFastPass(fingerprint, results.length);
  console.log(`EVEOS SMOKE: PASS ${results.length} | FAIL 0 | PROFILE ${profile}`);
}

main();
