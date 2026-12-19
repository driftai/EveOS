#!/usr/bin/env node
'use strict';

const path = require('node:path');
const { createHash, randomUUID } = require('node:crypto');
const { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } = require('node:fs');
const os = require('node:os');
const nodeAssert = require('node:assert/strict');
const { pathToFileURL } = require('node:url');
const { spawnSync } = require('node:child_process');

const ROOT = path.resolve(__dirname, '..', '..');
const RUNNER = path.join(ROOT, 'tools', 'smoke', 'eveos_chat_handoff.mjs');

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

const result = spawnSync(process.execPath, [RUNNER, '--plan', '--profile', 'none', '--script', 'smoke:regressions'], {
  cwd: ROOT,
  encoding: 'utf8',
  windowsHide: true,
  timeout: 30_000
});

const output = [result.stdout, result.stderr].filter(Boolean).join('\n');
assert(result.status === 0, `chat handoff plan failed: ${output || result.error?.message || 'unknown error'}`);
assert(output.includes('EVEOS CHAT HANDOFF PLAN'), 'chat handoff plan marker missing');
assert(output.includes('PROFILE none'), 'chat handoff profile marker missing');
assert(
  output.includes('RUN test:guardrails -> smoke:regressions'),
  'focused chat handoff did not prepend structural guardrails'
);
assert(/HEAD [0-9a-f]{40}/i.test(output), 'chat handoff exact HEAD missing');

const aiControl = spawnSync(process.execPath, [RUNNER, '--plan', '--profile', 'ai-control'], {
  cwd: ROOT,
  encoding: 'utf8',
  windowsHide: true,
  timeout: 30_000
});
const aiOutput = [aiControl.stdout, aiControl.stderr].filter(Boolean).join('\n');
assert(aiControl.status === 0, `ai-control handoff plan failed: ${aiOutput || aiControl.error?.message || 'unknown error'}`);
assert(aiOutput.includes('PROFILE ai-control'), 'ai-control profile marker missing');
assert(aiOutput.includes('RUN test:ai-control'), 'ai-control handoff did not resolve to the focused test profile');

for (const [args, profile, command] of [
  [['--base', 'HEAD'], 'affected', 'qualify:affected:timed'],
  [['--final'], 'none', 'verify']
]) {
  const preview = spawnSync(process.execPath, [RUNNER, '--plan', ...args], {
    cwd: ROOT, encoding: 'utf8', windowsHide: true, timeout: 30_000
  });
  assert(preview.status === 0, preview.stderr || preview.error?.message || 'handoff preview failed');
  const lines = preview.stdout.split(/\r?\n/);
  assert(lines.includes(`PROFILE ${profile}`) && lines.includes(`RUN ${command}`),
    'the default handoff must be scoped and a release must run verify once');
  if (profile === 'affected') {
    assert(lines.some(line => line.startsWith('AFFECTED ')), 'affected handoff preview lost its selected gates');
    assert(lines.some(line => /^BASE [0-9a-f]{40}$/i.test(line)), 'affected handoff preview lost its exact base SHA');
  }
}

const missingImpact = 'missing impact ' + randomUUID() + '.json';
assert(!existsSync(path.join(ROOT, missingImpact)), 'missing-impact control must not exist');
for (const [args, diagnostic] of [
  [['--dex-impact', missingImpact], 'together with a 64-hex'],
  [['--dex-impact', missingImpact, '--dex-impact-sha256', 'a'.repeat(64)], missingImpact]
]) {
  const preview = spawnSync(process.execPath, [RUNNER, '--plan', '--base', 'HEAD', ...args], {
    cwd: ROOT, encoding: 'utf8', windowsHide: true, timeout: 30_000
  });
  assert(preview.status === 2 && preview.stderr.includes(diagnostic),
    'affected plan must reject incomplete DEX inputs and forward an exact receipt path to its native verifier');
}

async function testGeneratedImpact() {
  const { createDexHandoffImpact } = await import(pathToFileURL(path.join(__dirname, 'eveos_chat_handoff_impact.mjs')));
  const { previewScopedHandoff } = createDexHandoffImpact(ROOT, null, {});
  const base = '0'.repeat(40);
  const pair = ['prior fixture', 'a'.repeat(64), 'current fixture', 'b'.repeat(64)];
  const scoped = ['--', '--base', base];
  const stdout = '{"schema":"eveos.dex.invalidation-plan.v1","candidates":[]}\n';
  const pin = createHash('sha256').update(stdout).digest('hex');
  const childOutput = JSON.stringify({ gates: [{ label: 'fixture' }], metadata: { changedFiles: [] } });
  const good = { status: 0, stdout: childOutput };
  let receipt;
  let seen;
  function invoke(command, args) {
    nodeAssert.equal(command, 'python');
    nodeAssert.equal(path.basename(args[1]), 'pinned_scorecard_impact.py');
    nodeAssert.deepEqual(args.slice(2), ['--repo', ROOT, '--base', base, '--scorecard-pair', ...pair]);
    return { status: 0, stdout };
  }
  function capture(args, result) {
    const receiptArg = args[4];
    receipt = process.platform === 'win32' ? receiptArg.slice(1, -1) : receiptArg;
    nodeAssert.equal(readFileSync(receipt, 'utf8'), stdout);
    nodeAssert.deepEqual(args, [...scoped, '--dex-impact', receiptArg, '--dex-impact-sha256', pin, '--plan']);
    seen = true;
    return result;
  }
  const observed = previewScopedHandoff(scoped, pair, base, { invoke, preview: args => capture(args, good) });
  nodeAssert.equal(observed.digest, pin);
  nodeAssert.equal(observed.affected.gates[0].label, 'fixture');
  nodeAssert.ok(seen && !existsSync(path.dirname(receipt)), 'temporary DEX receipt survived successful preview');
  nodeAssert.throws(() => previewScopedHandoff(scoped, pair, base, {
    invoke, preview: args => capture(args, { status: 2, stderr: 'fixture child refusal' })
  }), /fixture child refusal/);
  nodeAssert.ok(!existsSync(path.dirname(receipt)), 'temporary DEX receipt survived refused preview');
  nodeAssert.throws(() => previewScopedHandoff(scoped, pair, base, {
    invoke: () => ({ status: 2, stderr: 'fixture generation refusal' }),
    preview: () => { throw new Error('ordinary fallback must never run'); }
  }), /fixture generation refusal/);
  const ordinary = previewScopedHandoff(scoped, null, base, {
    invoke: () => { throw new Error('no-input preview must not generate a receipt'); },
    preview: args => { nodeAssert.deepEqual(args, [...scoped, '--plan']); return good; }
  });
  nodeAssert.equal(ordinary.digest, undefined);

  for (const args of [
    ['--profile', 'fast'], ['--profile', 'affected', '--final'],
    ['--dex-impact', missingImpact, '--dex-impact-sha256', 'c'.repeat(64)]
  ]) {
    const refusal = spawnSync(process.execPath, [RUNNER, '--plan', '--dex-impact-scorecards', ...pair, ...args], {
      cwd: ROOT, encoding: 'utf8', windowsHide: true, timeout: 30_000
    });
    nodeAssert.equal(refusal.status, 2);
    nodeAssert.match(refusal.stderr, /requires affected handoff without --final or explicit DEX impact/);
    nodeAssert.doesNotMatch(refusal.stdout, /AFFECTED |DEX IMPACT SHA256/);
  }
}

function testHandoffSourceState() {
  const parent = path.resolve(os.tmpdir());
  const fixture = mkdtempSync(path.join(parent, 'eveos-handoff-source-'));
  const env = { ...process.env, GIT_CONFIG_NOSYSTEM: '1',
    GIT_CONFIG_GLOBAL: process.platform === 'win32' ? 'NUL' : '/dev/null',
    GIT_ALLOW_PROTOCOL: 'file' };
  try {
    for (const [name, child, exitCode, outcome] of [
      ['healthy', 'process.exit(0)', 0, 'COMPLETE'],
      ['child-failure', 'process.exit(7)', 1, 'FAILED'],
      ['source-unavailable', "require('node:fs').writeFileSync('.git/HEAD', 'invalid fixture HEAD')", 3, 'INCOMPLETE']
    ]) {
      const cwd = path.join(fixture, name);
      const scripts = path.join(cwd, 'tools', 'smoke');
      mkdirSync(scripts, { recursive: true });
      for (const file of ['eveos_chat_handoff.mjs', 'eveos_chat_handoff_impact.mjs']) {
        copyFileSync(path.join(__dirname, file), path.join(scripts, file));
      }
      writeFileSync(path.join(cwd, '.gitignore'), 'data/\n');
      writeFileSync(path.join(cwd, 'package.json'), JSON.stringify({
        name: 'handoff-source-fixture', scripts: { 'qualify:affected:timed': 'node child.cjs' }
      }));
      writeFileSync(path.join(cwd, 'child.cjs'), child);
      for (const args of [['init', '-qb', 'main'], ['add', '.'],
        ['-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture'],
        ['remote', 'add', 'origin', '.']]) {
        const git = spawnSync('git', args, { cwd, env, encoding: 'utf8', windowsHide: true, timeout: 15_000 });
        nodeAssert.equal(git.status, 0, git.stderr || git.error?.message);
      }
      const trial = spawnSync(process.execPath, [path.join(scripts, 'eveos_chat_handoff.mjs'), '--profile', 'affected'],
        { cwd, env, encoding: 'utf8', windowsHide: true, timeout: 30_000 });
      nodeAssert.equal(trial.status, exitCode, name + ': ' + trial.stdout + trial.stderr);
      const receipts = path.join(cwd, 'data', 'runtime', 'smoke-results');
      const receipt = readdirSync(receipts).find(file => /^chat-handoff-.*\.json$/.test(file));
      nodeAssert.ok(receipt, name + ': missing receipt');
      const report = JSON.parse(readFileSync(path.join(receipts, receipt), 'utf8'));
      nodeAssert.equal(report.handoffStatus, outcome, name);
      if (name === 'source-unavailable') {
        nodeAssert.equal(report.pass, 1, 'successful child must remain visible');
        nodeAssert.equal(report.postState.sourceStateVerified, false);
        nodeAssert.match(trial.stdout, /POST_WORKTREE UNKNOWN/);
      }
    }
  } finally {
    nodeAssert.equal(path.dirname(path.resolve(fixture)), parent);
    nodeAssert.match(path.basename(fixture), /^eveos-handoff-source-/);
    rmSync(fixture, { recursive: true, force: true });
  }
}

testGeneratedImpact().then(testHandoffSourceState).then(
  () => console.log('EVEOS_CHAT_HANDOFF_SMOKE_OK'),
  error => { console.error(error); process.exitCode = 1; }
);
