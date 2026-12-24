'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { execFileSync, spawnSync } = require('node:child_process');
const root = path.resolve(__dirname, '..');
const read = relative => fs.readFileSync(path.join(root, relative), 'utf8');

test('hard and growth caps still reject the TLO 1113/669-line failures', () => {
    const hard = read('tools/smoke/first_party_file_size_smoke.js');
    const growth = read('tools/smoke/first_party_file_growth_guard.js');
    assert.match(hard, /const MAX_LINES = 450/);
    assert.match(hard, /measured\.filter\(\(entry\) => entry\.lines > MAX_LINES\)/);
    assert.match(growth, /const SOFT_MAX_LINES = 440/);
    assert.match(growth, /entry\.after > SOFT_MAX_LINES && entry\.after > entry\.before/);
    assert.ok(1113 > 450 && 669 > 450);
});
test('pre-commit executes size and growth checks before admitting commits', () => {
    const hook = read('tools/hooks/pre-commit');
    assert.match(hook, /node tools\/smoke\/first_party_file_size_smoke\.js/);
    assert.match(hook, /node tools\/smoke\/first_party_file_growth_guard\.js/);
    assert.match(hook, /node tools\/audit\/eveos_repo_hygiene_guard\.mjs/);
    assert.match(hook, /tools\/dex\/dex\.py admit/);
    assert.match(hook, /exit 1/);
});

test('mandatory DEX admission refuses an unavailable interpreter', (t) => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'eveos-admission-shell-'));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const hook = read('tools/hooks/pre-commit');
    const start = hook.indexOf('dex_py='), end = hook.indexOf('# Refresh exact source pins');
    assert.ok(start >= 0 && end > start, 'Admission block missing');
    const block = hook.slice(start, end).replace(/\r\n/g, '\n');
    const shell = process.platform === 'win32'
        ? execFileSync('git', ['var', 'GIT_SHELL_PATH'], { encoding: 'utf8' }).trim()
        : '/bin/sh';
    const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => k.toLowerCase() !== 'path'));
    env.PATH = dir;
    const outcome = spawnSync(shell, ['-c', block], { cwd: dir, env, encoding: 'utf8', windowsHide: true });
    assert.equal(outcome.status, 1, outcome.stderr);
    assert.match(outcome.stderr, /Python is required for mandatory DEX admission/);
});
test('privacy guard rejects private paths and partially staged personal Markdown', (t) => {
    const scratch = fs.mkdtempSync(path.join(os.tmpdir(), 'eveos-privacy-index-'));
    t.after(() => fs.rmSync(scratch, { recursive: true, force: true }));
    const env = { ...process.env, GIT_INDEX_FILE: path.join(scratch, 'index') };
    const git = (args, options = {}) => execFileSync('git', args, { cwd: root, env, encoding: 'utf8', ...options }).trim();
    git(['read-tree', 'HEAD']);
    const blob = git(['hash-object', '-w', '--stdin'], { input: 'Synthetic path: C:/Users/PrivateFixture/notes.md\n' });
    for (const file of ['nested/.claude/sessions/example.jsonl', 'config/agents/iris/RUNTIME.json',
        'config/agents/tlo/session.json', 'tools/Nexus-Browser/APP-ORIGIN.md']) {
        git(['update-index', '--add', '--cacheinfo', `100644,${blob},${file}`]);
    }
    const result = spawnSync(process.execPath, ['tools/audit/eveos_repo_hygiene_guard.mjs'], { cwd: root, env, encoding: 'utf8' });
    assert.equal(result.status, 1, result.stderr);
    assert.match(result.stderr, /private\/runtime path is tracked: nested\/\.claude\/sessions\/example\.jsonl/);
    assert.match(result.stderr, /unreviewed agent configuration is tracked: config\/agents\/iris\/RUNTIME\.json/);
    assert.match(result.stderr, /unreviewed agent configuration is tracked: config\/agents\/tlo\/session\.json/);
    assert.match(result.stderr, /personal home-directory path in public documentation: tools\/Nexus-Browser\/APP-ORIGIN\.md/);
    assert.doesNotMatch(result.stderr, /PrivateFixture/);
});
test('pre-push enforces exact lane, origin SHA, clean tree and scoped structural checks', () => {
    const hook = read('tools/hooks/pre-push');
    for (const marker of ['origin', 'refs/heads/eve/nexus-machine-spaces',
        'refs/remotes/origin/eve/nexus-machine-spaces', 'merge-base --is-ancestor',
        'status --porcelain=v1', 'eveos_publication_scope.py', 'genesis --verify', 'EVEOS_PUBLICATION_GUARD_OK']) {
        assert.ok(hook.includes(marker), 'Missing publication protection: ' + marker);
    }
    assert.match(hook, /\[ "\$seen" -ne 1 \]/);
    assert.match(hook, /base_oid=\$remote_oid/);
    assert.match(hook, /eveos_publication_scope\.py --base "\$base_oid"/);
    assert.match(hook, /exit 1/);
});
test('pre-push retains the candidate SHA after reading stdin to EOF', () => {
    const hook = read('tools/hooks/pre-push');
    assert.match(hook, /candidate_oid=\$\(git rev-parse HEAD\)/);
    assert.match(hook, /\[ "\$local_oid" != "\$candidate_oid" \]/);
    assert.match(hook, /\[ "\$\(git rev-parse HEAD\)" != "\$candidate_oid" \]/);
    assert.doesNotMatch(hook, /\[ "\$\(git rev-parse HEAD\)" != "\$local_oid" \]/);
    assert.match(hook, /EVEOS_PUBLICATION_GUARD_OK \$candidate_oid/);
});
test('pre-push clears hook-exported Git selectors before qualification', () => {
    const hook = read('tools/hooks/pre-push');
    const unset = hook.indexOf('unset $(git rev-parse --local-env-vars)');
    assert.ok(unset > 0, 'pre-push must unset Git local env vars');
    assert.ok(unset < hook.indexOf('eveos_publication_scope.py'), 'unset must precede qualification');
});
test('structural suite always includes publication-contract regressions', () => {
    const scripts = JSON.parse(read('package.json')).scripts;
    assert.equal(scripts['test:publication-hooks'], 'node --test tests/publication_hooks.test.js');
    assert.ok(scripts['test:guardrails'].startsWith('npm run --silent test:guardrails:shared && '));
    assert.ok(scripts['test:guardrails:shared'].startsWith('npm run --silent test:publication-hooks && '));
    assert.equal(scripts['hooks:install'], 'git config --local core.hooksPath tools/hooks');
});

require('./publication_staged_snapshot.test.js');
