#!/usr/bin/env node
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import process from 'node:process';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const RESULT_DIR = path.join(ROOT, 'data', 'runtime', 'smoke-results');
const PACKAGE_PATH = path.join(ROOT, 'package.json');
const PORTS_PATH = path.join(ROOT, 'config', 'eveos-ports.json');
const MAX_CAPTURE_CHARS = 8 * 1024 * 1024;
const MAX_FAILURE_LINES = 42;
const DEFAULT_TIMEOUT_MS = 30 * 60 * 1000;
const PRIMARY_BRANCHES = new Set(['main', 'eve/nexus-machine-spaces']);

const PROFILE_SCRIPTS = Object.freeze({
  none: [],
  affected: ['qualify:affected:timed'],
  fast: ['test:smoke'],
  deep: ['test:deep'],
  security: ['test:security'],
  'ai-control': ['test:ai-control']
});

function argValues(args, name) {
  const values = [];
  for (let i = 0; i < args.length; i += 1) {
    if (args[i] === name && args[i + 1]) values.push(args[++i]);
  }
  return values;
}

function argValue(args, name, fallback = '') {
  const values = argValues(args, name);
  return values.length ? values[values.length - 1] : fallback;
}

function run(command, args, options = {}) {
  const startedAt = Date.now();
  const result = spawnSync(command, args, {
    cwd: ROOT,
    encoding: 'utf8',
    windowsHide: true,
    windowsVerbatimArguments: options.windowsVerbatimArguments ?? false,
    timeout: options.timeout ?? DEFAULT_TIMEOUT_MS,
    maxBuffer: MAX_CAPTURE_CHARS,
    env: options.env || process.env
  });
  return {
    status: result.status,
    signal: result.signal || '',
    error: result.error?.message || '',
    stdout: String(result.stdout || ''),
    stderr: String(result.stderr || ''),
    durationMs: Date.now() - startedAt
  };
}

function git(args) {
  const result = run('git', args, { timeout: 60_000 });
  return result.status === 0 ? result.stdout.trim() : '';
}

function commandVersion(command, args) {
  const result = run(command, args, { timeout: 15_000 });
  return result.status === 0 ? (result.stdout || result.stderr).trim() : '';
}

function pythonVersion() {
  for (const command of (process.platform === 'win32' ? ['python', 'py'] : ['python3', 'python'])) {
    const args = command === 'py' ? ['-3', '--version'] : ['--version'];
    const version = commandVersion(command, args);
    if (version) return version;
  }
  return '';
}

function playwrightVersion() {
  try {
    const lock = JSON.parse(fs.readFileSync(path.join(ROOT, 'package-lock.json'), 'utf8'));
    return String(lock.packages?.['node_modules/playwright']?.version || '');
  } catch {
    return '';
  }
}

function packageScripts() {
  try {
    return JSON.parse(fs.readFileSync(PACKAGE_PATH, 'utf8')).scripts || {};
  } catch {
    return {};
  }
}

function changedFiles(base) {
  if (!base) return [];
  const mergeBase = git(['merge-base', base, 'HEAD']);
  if (!mergeBase) return [];
  return git(['diff', '--name-only', `${mergeBase}..HEAD`]).split(/\r?\n/).filter(Boolean);
}

function fetchOrigin() {
  const result = run('git', ['fetch', '--quiet', 'origin'], { timeout: 120_000 });
  return {
    ok: result.status === 0,
    error: result.error || result.stderr.trim()
  };
}

function parseWindowsListeners(ports) {
  if (process.platform !== 'win32') return [];
  const result = run('netstat', ['-ano', '-p', 'tcp'], { timeout: 30_000 });
  if (result.status !== 0) return [];
  const wanted = new Set(ports.map((port) => Number(port)));
  const listeners = [];
  for (const line of result.stdout.split(/\r?\n/)) {
    if (!/LISTENING/i.test(line)) continue;
    const parts = line.trim().split(/\s+/);
    if (parts.length < 5) continue;
    const local = parts[1];
    const match = local.match(/:(\d+)$/);
    const port = match ? Number(match[1]) : 0;
    if (!wanted.has(port)) continue;
    listeners.push({ port, local, pid: Number(parts[4]) || 0 });
  }
  return listeners.sort((a, b) => a.port - b.port || a.pid - b.pid);
}

function portSnapshot() {
  try {
    const registry = JSON.parse(fs.readFileSync(PORTS_PATH, 'utf8')).ports || {};
    const records = Object.entries(registry).map(([key, value]) => ({
      key,
      port: Number(value?.port) || 0,
      service: String(value?.service || '')
    })).filter((record) => record.port > 0);
    const listeners = parseWindowsListeners(records.map((record) => record.port));
    return records.map((record) => ({
      ...record,
      listeners: listeners.filter((listener) => listener.port === record.port)
    }));
  } catch {
    return [];
  }
}

function environmentSnapshot(base, fetchResult) {
  const status = git(['status', '--short']);
  const head = git(['rev-parse', 'HEAD']);
  const originMain = git(['rev-parse', 'origin/main']);
  return {
    recordedAt: new Date().toISOString(),
    branch: git(['branch', '--show-current']),
    head,
    originMain,
    syncedToOriginMain: fetchResult?.ok === true && !!head && head === originMain,
    fetchOrigin: fetchResult,
    worktreeClean: !status,
    worktreeStatus: status.split(/\r?\n/).filter(Boolean),
    base: base || '',
    changedFiles: changedFiles(base),
    platform: process.platform,
    arch: process.arch,
    osRelease: os.release(),
    node: process.version,
    npm: commandVersion(process.platform === 'win32' ? 'npm.cmd' : 'npm', ['--version']),
    python: pythonVersion(),
    playwright: playwrightVersion(),
    ports: portSnapshot()
  };
}

function npmCommand(script, env, timeout, args = []) {
  const command = process.platform === 'win32' ? (process.env.ComSpec || 'cmd.exe') : 'npm';
  const npmArgs = ['run', '--silent', script, ...args];
  return run(command, process.platform === 'win32' ? ['/d', '/s', '/c', `npm ${npmArgs.join(' ')}`] : npmArgs,
    { env, timeout, windowsVerbatimArguments: process.platform === 'win32' && args.includes('--dex-impact') });
}

function relevantFailureLines(output) {
  const lines = String(output || '')
    .replace(/\u001b\[[0-9;]*m/g, '')
    .split(/\r?\n/)
    .map((line) => line.trimEnd())
    .filter(Boolean);
  const matched = lines.filter((line) => /error|fail|traceback|assert|expected|received|timeout|exception|not found|blocked|conflict|diagnostic|screenshot|trace\.zip|at\s+\S+/i.test(line));
  return (matched.length ? matched : lines).slice(-MAX_FAILURE_LINES);
}

function safeFileStamp() {
  return new Date().toISOString().replace(/[:.]/g, '-');
}

function writeArtifacts(report, outputs) {
  fs.mkdirSync(RESULT_DIR, { recursive: true });
  const stamp = safeFileStamp();
  const jsonPath = path.join(RESULT_DIR, `chat-handoff-${stamp}.json`);
  const logPath = path.join(RESULT_DIR, `chat-handoff-${stamp}.log`);
  const latestPath = path.join(RESULT_DIR, 'LAST-CHAT-HANDOFF.txt');
  fs.writeFileSync(jsonPath, JSON.stringify(report, null, 2) + '\n', 'utf8');
  fs.writeFileSync(logPath, outputs.join('\n\n'), 'utf8');
  fs.writeFileSync(latestPath, renderTextReport(report, {
    jsonPath: rel(jsonPath),
    logPath: rel(logPath)
  }) + '\n', 'utf8');
  return { jsonPath: rel(jsonPath), logPath: rel(logPath), latestPath: rel(latestPath) };
}

function rel(filePath) {
  return path.relative(ROOT, filePath).replace(/\\/g, '/');
}

function renderTextReport(report, artifacts = {}) {
  const env = report.environment;
  const lines = [
    'EVEOS_CHAT_HANDOFF',
    `HEAD ${env.head || 'unknown'}`,
    env.scopeOrigin
      ? `ORIGIN ${env.scopeOrigin.ref} ${env.scopeOrigin.head || 'unknown'} (${env.scopeOrigin.ancestor ? 'ancestor' : 'MISMATCH'})`
      : `ORIGIN_MAIN ${env.originMain || 'unknown'} (${env.syncedToOriginMain ? 'aligned' : 'MISMATCH'})`,
    `WORKTREE ${env.worktreeClean ? 'clean' : 'DIRTY'}`,
    `ENV ${env.platform}/${env.arch} | ${env.node || 'node?'} | ${env.python || 'python?'} | Playwright ${env.playwright || '?'}`,
    `PLAN ${report.plan.join(' -> ') || '(none)'}`,
    `RESULT PASS ${report.pass} | FAIL ${report.fail} | SKIP ${report.skip}`
  ];
  for (const item of report.results) {
    lines.push(`${item.ok ? 'PASS' : 'FAIL'} ${item.script} ${(item.durationMs / 1000).toFixed(1)}s${item.status === null ? ' (no exit status)' : ''}`);
  }
  if (env.changedFiles.length) lines.push(`CHANGED ${env.changedFiles.join(', ')}`);
  if (!env.worktreeClean) lines.push(...env.worktreeStatus.map((line) => `DIRTY ${line}`));
  if (report.postState) {
    lines.push(`POST_HEAD ${report.postState.head || 'unknown'}`);
    lines.push(`POST_WORKTREE ${report.postState.worktreeClean ? 'clean' : 'DIRTY'}`);
    if (!report.postState.worktreeClean) {
      lines.push(...report.postState.worktreeStatus.map((line) => `POST_DIRTY ${line}`));
    }
  }
  const failed = report.results.find((item) => !item.ok);
  if (failed) {
    lines.push('FAILURE_CONTEXT');
    lines.push(...failed.failureContext.map((line) => `  ${line}`));
  }
  if (artifacts.jsonPath) lines.push(`JSON ${artifacts.jsonPath}`);
  if (artifacts.logPath) lines.push(`LOG ${artifacts.logPath}`);
  return lines.join('\n');
}

function buildPlan(args, scripts) {
  const explicit = argValues(args, '--script');
  const profileDefault = explicit.length || args.includes('--final') ? 'none' : 'affected';
  const profile = argValue(args, '--profile', profileDefault).toLowerCase();
  if (!Object.hasOwn(PROFILE_SCRIPTS, profile)) {
    throw new Error(`Unknown profile '${profile}'. Use affected, none, fast, deep, security, or ai-control.`);
  }
  const plan = [];
  if (profile === 'none' && explicit.length) plan.push('test:guardrails');
  plan.push(...explicit, ...PROFILE_SCRIPTS[profile]);
  if (args.includes('--final')) plan.push('verify');
  const deduped = [...new Set(plan)];
  for (const script of deduped) {
    if (!Object.hasOwn(scripts, script)) throw new Error(`Unknown npm script '${script}'.`);
  }
  return { profile, plan: deduped };
}

function dexImpactArgs(args, scoped) {
  const flags = ['--dex-impact', '--dex-impact-sha256'];
  const values = new Map();
  for (let i = 0; i < args.length; i++) {
    const [flag, value] = args[i].split(/=(.*)/s);
    if (!flags.includes(flag)) continue;
    const supplied = value ?? args[++i];
    if (values.has(flag) || !supplied || supplied.startsWith('-')) {
      throw new Error('Provide each DEX impact option exactly once with a value.');
    }
    values.set(flag, supplied);
  }
  if (!values.size) return [];
  if (!scoped || args.includes('--final')) {
    throw new Error('DEX impact inputs require affected handoff without --final.');
  }
  const [receipt, pin] = flags.map(flag => values.get(flag));
  if (!receipt || !/^[0-9a-f]{64}$/i.test(pin || '')) {
    throw new Error('Provide --dex-impact together with a 64-hex --dex-impact-sha256 digest.');
  }
  return formatDexImpactArgs(receipt, pin);
}

function formatDexImpactArgs(receipt, pin) {
  // npmCommand uses cmd.exe on Windows. The new path must be a literal, not shell syntax.
  if (process.platform === 'win32' && (!/^[A-Za-z0-9_./\\: -]+$/.test(receipt) || receipt.endsWith('\\'))) {
    throw new Error('Use a supported literal Windows path for the DEX impact receipt.');
  }
  const pathArg = process.platform === 'win32' ? '"' + receipt + '"' : receipt;
  return ['--dex-impact', pathArg, '--dex-impact-sha256', pin.toLowerCase()];
}

function scorecardImpactPair(args, scoped, explicit) {
  const key = '--dex-impact-scorecards';
  const hits = args.flatMap((arg, i) => arg === key || arg.startsWith(key + '=') ? [i] : []);
  if (!hits.length) return null;
  const values = args.slice(hits[0] + 1, hits[0] + 5);
  if (hits.length !== 1 || args[hits[0]] !== key || values.length !== 4
      || values.some(value => !value || value.startsWith('-'))
      || [values[1], values[3]].some(pin => !/^[0-9a-f]{64}$/i.test(pin))) {
    throw new Error('Provide --dex-impact-scorecards with prior directory, prior SHA-256, current directory and current SHA-256.');
  }
  if (!scoped || args.includes('--final') || explicit.length) {
    throw new Error('Scorecard impact requires affected handoff without --final or explicit DEX impact.');
  }
  return [path.resolve(ROOT, values[0]), values[1].toLowerCase(), path.resolve(ROOT, values[2]), values[3].toLowerCase()];
}

function generateDexImpact(pair, base, planOnly, invoke = run) {
  const result = invoke('python', ['-B', path.join(ROOT, 'tools', 'dex', 'invalidation.py'),
    '--repo', ROOT, '--base', base, '--scorecard-pair', ...pair], { timeout: 30_000 });
  if (result.status !== 0) throw new Error(result.stderr || result.error || 'Pinned scorecard impact generation failed.');
  const digest = createHash('sha256').update(result.stdout, 'utf8').digest('hex');
  const staging = planOnly ? os.tmpdir() : RESULT_DIR;
  if (!planOnly) fs.mkdirSync(staging, { recursive: true });
  const directory = fs.mkdtempSync(path.join(staging, 'dex-impact-'));
  const receipt = path.join(directory, 'impact.json');
  try {
    const args = formatDexImpactArgs(receipt, digest);
    fs.writeFileSync(receipt, result.stdout, { flag: 'wx' });
    return { args, receipt, directory, digest };
  } catch (error) {
    fs.rmSync(receipt, { force: true });
    fs.rmdirSync(directory);
    throw error;
  }
}

export function previewScopedHandoff(scopedArgs, pair, base, {
  invoke = run,
  preview = args => npmCommand('qualify:affected:timed', process.env, 30_000, args)
} = {}) {
  const generated = pair && generateDexImpact(pair, base, true, invoke);
  try {
    const result = preview([...scopedArgs, ...(generated ? generated.args : []), '--plan']);
    if (result.status !== 0) throw new Error(result.stderr || result.error || 'Affected plan failed.');
    return { affected: JSON.parse(result.stdout), digest: generated?.digest };
  } finally {
    if (generated) {
      fs.unlinkSync(generated.receipt);
      fs.rmdirSync(generated.directory);
    }
  }
}

function main() {
  const args = process.argv.slice(2);
  const scripts = packageScripts();
  const { profile, plan } = buildPlan(args, scripts);
  const scoped = profile === 'affected';
  const impactArgs = dexImpactArgs(args, scoped);
  const scorecardPair = scorecardImpactPair(args, scoped, impactArgs);
  const compareCurrentBranch = scoped || (plan.length === 1 && plan[0] === 'verify');
  let base = argValue(args, '--base', '');
  const verbose = args.includes('--verbose') || args.includes('-v');
  const planOnly = args.includes('--plan');
  const fetchResult = planOnly ? { ok: true, skipped: true } : fetchOrigin();
  const branch = git(['branch', '--show-current']);
  const originRef = `refs/remotes/origin/${branch}`;
  const scopeOrigin = compareCurrentBranch ? {ref: originRef, head: git(['rev-parse', '--verify', originRef])} : null;
  if (scoped) {
    const ref = base || scopeOrigin.head || 'HEAD';
    base = git(['rev-parse', '--verify', '--end-of-options', `${ref}^{commit}`]);
    if (!/^[0-9a-f]{40}$/i.test(base)) throw new Error(`Invalid affected base '${ref}'.`);
  }
  if (scopeOrigin) scopeOrigin.ancestor = Boolean(scopeOrigin.head &&
    run('git', ['merge-base', '--is-ancestor', scopeOrigin.head, 'HEAD'], {timeout: 60_000}).status === 0);
  const environment = environmentSnapshot(base, fetchResult);
  if (scopeOrigin) environment.scopeOrigin = scopeOrigin;
  const scopedArgs = ['--', '--base', base, ...(args.includes('--fresh') ? ['--fresh'] : []), ...impactArgs];

  if (planOnly) {
    console.log('EVEOS CHAT HANDOFF PLAN');
    console.log(`HEAD ${environment.head || 'unknown'}`);
    console.log(`PROFILE ${profile}`);
    console.log(`RUN ${plan.join(' -> ') || '(none)'}`);
    if (scoped) {
      const { affected, digest } = previewScopedHandoff(scopedArgs, scorecardPair, base);
      if (digest) console.log('DEX IMPACT SHA256 ' + digest);
      console.log('AFFECTED ' + affected.gates.map(gate => gate.label).join(' -> '));
      console.log('BASE ' + base);
      if (affected.metadata.changedFiles.length) console.log('CHANGED ' + affected.metadata.changedFiles.join(', '));
    } else if (environment.changedFiles.length) console.log(`CHANGED ${environment.changedFiles.join(', ')}`);
    return;
  }

  if (!(compareCurrentBranch ? PRIMARY_BRANCHES.has(environment.branch) : environment.branch === 'main') && !args.includes('--allow-branch')) {
    const expected = compareCurrentBranch ? [...PRIMARY_BRANCHES].join(' or ') : 'main';
    console.error(`EVEOS CHAT HANDOFF REFUSED: expected ${expected}, found '${environment.branch || 'unknown'}'. Use --allow-branch only when intentional.`);
    process.exit(2);
  }

  if (scopeOrigin && (!fetchResult.ok || !scopeOrigin.ancestor) && !args.includes('--allow-diverged')) {
    console.error(`EVEOS CHAT HANDOFF REFUSED: ${originRef} must be fetched and be an ancestor of HEAD.`);
    process.exit(2);
  }
  if (!scopeOrigin && environment.fetchOrigin?.ok && !environment.syncedToOriginMain && !args.includes('--allow-diverged')) {
    console.error('EVEOS CHAT HANDOFF REFUSED: local HEAD does not match freshly fetched origin/main.');
    console.error(`  HEAD        ${environment.head || 'unknown'}`);
    console.error(`  origin/main ${environment.originMain || 'unknown'}`);
    console.error('  Reconcile/pull the intended revision first, or use --allow-diverged only when intentional.');
    process.exit(2);
  }

  if (!environment.worktreeClean && !args.includes('--allow-dirty')) {
    console.error('EVEOS CHAT HANDOFF REFUSED: worktree is dirty. Commit/reconcile it first, or rerun with --allow-dirty when intentional.');
    for (const line of environment.worktreeStatus) console.error(`  ${line}`);
    process.exit(2);
  }

  if (scorecardPair) {
    const generated = generateDexImpact(scorecardPair, base, false);
    scopedArgs.push(...generated.args);
    environment.generatedDexImpact = { path: generated.receipt, sha256: generated.digest };
  }
  const timeoutValue = Number(argValue(args, '--timeout-ms', String(DEFAULT_TIMEOUT_MS)));
  const timeoutMs = Number.isFinite(timeoutValue) && timeoutValue > 0 ? timeoutValue : DEFAULT_TIMEOUT_MS;
  const results = [];
  const outputs = [];
  for (const script of plan) {
    const result = npmCommand(script, { ...process.env, EVEOS_CHAT_HANDOFF: '1', EVEOS_CHAT_TEST_TIMEOUT_MS: String(timeoutMs) },
      timeoutMs, scoped && script === 'qualify:affected:timed' ? scopedArgs : []);
    const output = [result.stdout, result.stderr, result.error].filter(Boolean).join('\n');
    const item = {
      script,
      ok: result.status === 0,
      status: result.status,
      signal: result.signal,
      durationMs: result.durationMs,
      failureContext: result.status === 0 ? [] : relevantFailureLines(output)
    };
    results.push(item);
    outputs.push(`===== ${script} | status ${result.status} | ${(result.durationMs / 1000).toFixed(1)}s =====\n${output}`);
    if (verbose && output) process.stdout.write(output.endsWith('\n') ? output : `${output}\n`);
    if (!item.ok) break;
  }

  const postStatus = git(['status', '--short']);
  const postState = {
    head: git(['rev-parse', 'HEAD']),
    worktreeClean: !postStatus,
    worktreeStatus: postStatus.split(/\r?\n/).filter(Boolean)
  };
  const report = {
    schemaVersion: 1,
    profile,
    plan,
    environment,
    postState,
    results,
    pass: results.filter((item) => item.ok).length,
    fail: results.filter((item) => !item.ok).length,
    skip: Math.max(0, plan.length - results.length)
  };
  const artifacts = writeArtifacts(report, outputs);
  console.log(renderTextReport(report, artifacts));
  if (report.fail) process.exit(1);
  if (
    (postState.head && environment.head && postState.head !== environment.head)
    || (!postState.worktreeClean && !args.includes('--allow-post-dirty'))
  ) {
    console.error('EVEOS CHAT HANDOFF INCOMPLETE: tests passed but the tested source state changed during qualification.');
    console.error('Inspect the POST_* lines and generated diff before treating this SHA as qualified.');
    process.exit(3);
  }
}

if (process.argv[1] && fs.realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    main();
  } catch (error) {
    console.error('EVEOS CHAT HANDOFF ERROR: ' + (error?.message || error));
    process.exit(2);
  }
}
