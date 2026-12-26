'use strict';
const { describe, test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { execFileSync, spawnSync } = require('node:child_process');
const root = path.resolve(__dirname, '..');
const read = relative => fs.readFileSync(path.join(root, relative), 'utf8');
const cleanGitEnv = (extra = {}) => ({
    ...Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^GIT_(?:DIR|WORK_TREE|COMMON_DIR|INDEX_FILE|OBJECT_DIRECTORY|ALTERNATE_OBJECT_DIRECTORIES|NAMESPACE|PREFIX)$/i.test(k))),
    ...extra
});

describe('publication hooks contracts', { concurrency: true }, () => {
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
        ? execFileSync('git', ['var', 'GIT_SHELL_PATH'], { cwd: dir, encoding: 'utf8', env: cleanGitEnv() }).trim()
        : '/bin/sh';
    const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => k.toLowerCase() !== 'path'));
    env.PATH = dir;
    const outcome = spawnSync(shell, ['-c', block], { cwd: dir, env, encoding: 'utf8', windowsHide: true });
    assert.equal(outcome.status, 1, outcome.stderr);
    assert.match(outcome.stderr, /Python is required for mandatory DEX admission/);
});
test('privacy guard rejects private paths and partially staged personal Markdown', (t) => {
    // Run against an isolated fixture repo so unrelated repo edits never invalidate hook unit tests.
    const scratch = fs.mkdtempSync(path.join(os.tmpdir(), 'eveos-privacy-fixture-'));
    t.after(() => fs.rmSync(scratch, { recursive: true, force: true }));
    const guardRel = 'tools/audit/eveos_repo_hygiene_guard.mjs';
    fs.mkdirSync(path.join(scratch, 'tools', 'audit'), { recursive: true });
    fs.copyFileSync(path.join(root, guardRel), path.join(scratch, guardRel));
    fs.copyFileSync(path.join(root, '.gitignore'), path.join(scratch, '.gitignore'));
    fs.writeFileSync(path.join(scratch, 'package.json'), '{"scripts":{}}\n', 'utf8');
    const env = cleanGitEnv();
    const git = (args, options = {}) => execFileSync('git', args, { cwd: scratch, env, encoding: 'utf8', windowsHide: true, ...options }).trim();
    git(['init', '-q']);
    const blob = git(['hash-object', '-w', '--stdin'], { input: 'Synthetic path: C:/Users/PrivateFixture/notes.md\n' });
    for (const file of ['nested/.claude/sessions/example.jsonl', 'config/agents/iris/RUNTIME.json',
        'config/agents/tlo/session.json', 'tools/Nexus-Browser/APP-ORIGIN.md']) {
        git(['update-index', '--add', '--cacheinfo', `100644,${blob},${file}`]);
    }
    const result = spawnSync(process.execPath, [guardRel], { cwd: scratch, env, encoding: 'utf8', windowsHide: true });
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
        'status --porcelain=v1', 'eveos_publication_scope.py', 'genesis --verify',
        'npm run publish:lane', 'EVEOS_PUBLICATION_GUARD_OK']) {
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
    assert.equal(scripts['test:publication-hooks'], 'node --test --test-reporter=dot tests/publication_hooks.test.js');
    assert.ok(scripts['test:guardrails'].startsWith('npm run --silent test:guardrails:shared && '));
    assert.ok(scripts['test:guardrails:shared'].startsWith('npm run --silent test:publication-hooks && '));
    assert.equal(scripts['hooks:install'], 'node tools/setup/eveos_author_identity.mjs --apply');
    assert.equal(scripts['author:check'], 'node tools/setup/eveos_author_identity.mjs --check');
    assert.equal(scripts['publish:lane'], 'node tools/setup/eveos_publish.mjs');
    assert.equal(scripts['dex:guardrails'], 'python -B tools/qualification/eveos_publication_scope.py --guardrails');
    assert.equal(scripts['dex:cells'], 'python -B tools/dex/dex.py cells');
    assert.equal(scripts['test:fast'], 'npm run test:smoke');
});

test('pre-commit and pre-push default to EveOS Internal authoring with explicit personal opt-in', (t) => {
    const preCommit = read('tools/hooks/pre-commit');
    const prePush = read('tools/hooks/pre-push');
    assert.match(preCommit, /EveOS Internal <eveos-internal@example\.invalid>/);
    assert.match(preCommit, /EVEOS_ALLOW_PERSONAL_AUTHOR/);
    assert.match(prePush, /EveOS Internal <eveos-internal@example\.invalid>/);
    assert.match(prePush, /EVEOS_ALLOW_PERSONAL_AUTHOR/);

    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'eveos-author-policy-'));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const cleanEnv = cleanGitEnv();
    const run = (cmd, args, extra = {}) => spawnSync(cmd, args, {
        cwd: dir, encoding: 'utf8', windowsHide: true,
        env: { ...cleanEnv, GIT_CONFIG_NOSYSTEM: '1', GIT_CONFIG_GLOBAL: path.join(dir, 'empty-global'), ...extra }
    });
    fs.writeFileSync(path.join(dir, 'empty-global'), '');
    assert.equal(run('git', ['init', '-q']).status, 0);
    // 1. Author identity helper detects drift before --apply and passes after --apply.
    const helper = path.join(root, 'tools/setup/eveos_author_identity.mjs');
    assert.equal(run(process.execPath, [helper, '--check', '--repo', dir]).status, 1);
    const applied = run(process.execPath, [helper, '--apply', '--repo', dir]);
    assert.equal(applied.status, 0, applied.stderr);
    assert.match(applied.stdout, /EVEOS_AUTHOR_IDENTITY_OK/);
    assert.equal(run(process.execPath, [helper, '--check', '--repo', dir]).status, 0);

    // 2. Pre-commit author block rejects personal identity by default, accepts EveOS Internal, and honors EVEOS_ALLOW_PERSONAL_AUTHOR=1.
    const start = preCommit.indexOf('# Enforce EveOS Internal'), end = preCommit.indexOf('# Block oversize files');
    assert.ok(start >= 0 && end > start, 'Author guard block missing in pre-commit');
    const block = preCommit.slice(start, end).replace(/\r\n/g, '\n');
    const shell = process.platform === 'win32'
        ? execFileSync('git', ['var', 'GIT_SHELL_PATH'], { cwd: dir, encoding: 'utf8', env: cleanEnv }).trim()
        : '/bin/sh';
    const personalEnv = {
        GIT_AUTHOR_NAME: 'Drift', GIT_AUTHOR_EMAIL: 'personal@example.com',
        GIT_COMMITTER_NAME: 'Drift', GIT_COMMITTER_EMAIL: 'personal@example.com'
    };
    const blocked = run(shell, ['-c', block], personalEnv);
    assert.equal(blocked.status, 1, 'personal author must be blocked by default');
    assert.match(blocked.stderr, /COMMIT BLOCKED: Git author is not EveOS Internal/);
    const optedIn = run(shell, ['-c', block], { ...personalEnv, EVEOS_ALLOW_PERSONAL_AUTHOR: '1' });
    assert.equal(optedIn.status, 0, optedIn.stderr);
    const internal = run(shell, ['-c', block]);
    assert.equal(internal.status, 0, internal.stderr);
});
});

require('./publication_staged_snapshot.test.js');
