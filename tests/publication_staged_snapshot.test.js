'use strict';
const { describe, test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');

const repo = path.resolve(__dirname, '..');
function run(root, executable, args, options = {}) {
    const { env: extraEnv = {}, ...spawnOptions } = options;
    const env = { ...process.env, ...extraEnv };
    // Git exports repository-scoped variables while hooks run. Those variables
    // must not leak into this deliberately independent fixture repository.
    for (const key of ['GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR', 'GIT_PREFIX']) delete env[key];
    return new Promise((resolve, reject) => {
        const child = spawn(executable, args, { cwd: root, windowsHide: true, env, ...spawnOptions });
        let stdout = '', stderr = '';
        child.stdout?.on('data', (chunk) => { stdout += chunk.toString('utf8'); });
        child.stderr?.on('data', (chunk) => { stderr += chunk.toString('utf8'); });
        child.on('error', reject);
        child.on('close', (status) => resolve({ status, stdout, stderr }));
    });
}
async function git(root, ...args) {
    const result = await run(root, 'git', args);
    assert.equal(result.status, 0, result.stderr);
    return result.stdout.trim();
}
function writeLines(file, count) {
    fs.writeFileSync(file, `${'const n = 1;\n'.repeat(count)}`, 'utf8');
}
async function makeFixture(t, baseline) {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'eveos-staged-guard-'));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const smoke = path.join(root, 'tools', 'smoke');
    fs.mkdirSync(smoke, { recursive: true });
    for (const file of [
        'first_party_staged_snapshot.js',
        'first_party_file_size_smoke.js',
        'first_party_file_growth_guard.js'
    ]) {
        fs.copyFileSync(path.join(repo, 'tools', 'smoke', file), path.join(smoke, file));
    }
    await git(root, 'init', '-q');
    await git(root, 'config', 'user.name', 'EveOS Internal');
    await git(root, 'config', 'user.email', 'eveos-internal@example.invalid');
    const target = path.join(root, 'example.js');
    writeLines(target, baseline);
    await git(root, 'add', '.');
    await git(root, 'commit', '-qm', 'fixture baseline');
    return { root, target };
}
function scan(root, file, env = {}) {
    return run(root, process.execPath, [
        path.join(root, 'tools', 'smoke', file), '--staged'
    ], { env: { ...process.env, ...env } });
}

describe('publication staged snapshots and shadow publish', { concurrency: true }, () => {
test('oversized staged blob is rejected even when the worktree is tiny', async (t) => {
    const { root, target } = await makeFixture(t, 1);
    writeLines(target, 1113);
    await git(root, 'add', 'example.js');
    writeLines(target, 1); // partially-staged attack: worktree no longer oversized
    const outcome = await scan(root, 'first_party_file_size_smoke.js');
    assert.notEqual(outcome.status, 0);
    assert.match(outcome.stderr, /1113.*example\.js/);
});

test('440-to-441-line staged growth is rejected despite a smaller worktree', async (t) => {
    const { root, target } = await makeFixture(t, 440);
    writeLines(target, 441);
    await git(root, 'add', 'example.js');
    writeLines(target, 1);
    const outcome = await scan(root, 'first_party_file_growth_guard.js', {
        EVEOS_GUARDRAIL_BASE: 'HEAD'
    });
    assert.notEqual(outcome.status, 0);
    assert.match(outcome.stderr, /440 -> 441 lines/);
});

test('compliant staged file passes both snapshot gates', async (t) => {
    const { root, target } = await makeFixture(t, 439);
    writeLines(target, 440);
    await git(root, 'add', 'example.js');
    for (const file of ['first_party_file_size_smoke.js', 'first_party_file_growth_guard.js']) {
        const outcome = await scan(root, file, { EVEOS_GUARDRAIL_BASE: 'HEAD' });
        assert.equal(outcome.status, 0, outcome.stderr);
    }
});

test('pre-commit wires both staged snapshot gates', () => {
    const hook = fs.readFileSync(path.join(repo, 'tools', 'hooks', 'pre-commit'), 'utf8');
    assert.match(hook, /first_party_file_size_smoke\.js --staged/);
    assert.match(hook, /first_party_file_growth_guard\.js --staged/);
});

async function sealedPublicationFixture(t) {
    const { root, target } = await makeFixture(t, 1);
    const origin = fs.mkdtempSync(path.join(os.tmpdir(), 'eveos-sealed-origin-'));
    t.after(() => fs.rmSync(origin, { recursive: true, force: true }));
    const branch = 'eve/nexus-machine-spaces';
    await git(root, 'config', 'core.hooksPath', '.git/hooks');
    await git(root, 'branch', '-M', branch);
    await git(root, 'init', '--bare', '-q', origin);
    await git(root, 'remote', 'add', 'origin', origin);
    // Unrelated checks are doubles in this disposable repo; the actual hook decides the push.
    function write(file, body) {
        const dest = path.join(root, file);
        fs.mkdirSync(path.dirname(dest), { recursive: true });
        fs.writeFileSync(dest, body, 'utf8');
    }
    write('tools/qualification/eveos_publication_scope.py', 'print("FIXTURE_PUBLICATION_OK")\n');
    write('tools/dex/dex.py', 'print("FIXTURE_GENESIS_OK")\n');
    const seal = 'tools/dex/genesis.json', original = '{"fixture":"sealed"}\n';
    write(seal, original);
    async function commit() {
        await git(root, 'add', '-A');
        await git(root, 'commit', '-qm', 'fixture change');
    }
    await commit();
    await git(root, 'push', '-u', 'origin', branch);
    const hook = path.join(root, '.git', 'hooks', 'pre-push');
    fs.copyFileSync(path.join(repo, 'tools', 'hooks', 'pre-push'), hook);
    fs.chmodSync(hook, 0o755);
    function push() { return run(root, 'git', ['push', 'origin', branch]); }
    return { root, target, seal, original, write, commit, push };
}

test('published Genesis is immutable across outgoing history, including restored bytes', async (t) => {
    const f = await sealedPublicationFixture(t);
    writeLines(f.target, 2);
    await f.commit();
    const allowed = await f.push();
    assert.equal(allowed.status, 0, allowed.stderr);
    f.write(f.seal, '{"fixture":"replaced"}\n');
    await f.commit();
    const changed = await f.push();
    assert.notEqual(changed.status, 0);
    assert.match(changed.stderr, /published DEX Genesis changed in outgoing history/);
    f.write(f.seal, f.original);
    await f.commit();
    const restored = await f.push();
    assert.notEqual(restored.status, 0);
    assert.match(restored.stderr, /published DEX Genesis changed in outgoing history/);
});

test('published Genesis cannot disappear from a push candidate', async (t) => {
    const f = await sealedPublicationFixture(t);
    await git(f.root, 'rm', f.seal);
    await f.commit();
    const removed = await f.push();
    assert.notEqual(removed.status, 0);
    assert.match(removed.stderr, /published DEX Genesis changed in outgoing history/);
});

test('pre-push blocks non-EveOS Internal outgoing commits by default and allows explicit personal opt-in', async (t) => {
    const f = await sealedPublicationFixture(t);
    writeLines(f.target, 3);
    await git(f.root, 'add', 'example.js');
    const c = await run(f.root, 'git', ['-c', 'user.name=Drift', '-c', 'user.email=personal@example.com', 'commit', '-qm', 'personal test']);
    assert.equal(c.status, 0, c.stderr);
    const blocked = await f.push();
    assert.notEqual(blocked.status, 0);
    assert.match(blocked.stderr, /not authored\/committed as EveOS Internal/);
    const allowed = await run(f.root, 'git', ['push', 'origin', 'eve/nexus-machine-spaces'], {
        env: { EVEOS_ALLOW_PERSONAL_AUTHOR: '1' }
    });
    assert.equal(allowed.status, 0, allowed.stderr);
});

test('eveos_publish publishes clean HEAD directly and isolates dirty WIP via zero-copy shared junctions without touching WIP or observations', async (t) => {
    const f = await sealedPublicationFixture(t);
    // Copy actual pre-push into tracked tools/hooks/pre-push so the isolated shared clone executes it.
    f.write('tools/hooks/pre-push', fs.readFileSync(path.join(repo, 'tools', 'hooks', 'pre-push'), 'utf8'));
    fs.chmodSync(path.join(f.root, 'tools', 'hooks', 'pre-push'), 0o755); // matches --chmod=+x where core.fileMode is true
    f.write('.gitignore', 'data/runtime/\nnode_modules/\n.venv/\n');
    await git(f.root, 'add', 'tools/hooks/pre-push', '.gitignore');
    await git(f.root, 'update-index', '--chmod=+x', 'tools/hooks/pre-push');
    await git(f.root, 'commit', '-qm', 'wire tracked pre-push');
    await git(f.root, 'config', 'core.hooksPath', 'tools/hooks');
    const pubScript = path.join(repo, 'tools', 'setup', 'eveos_publish.mjs');

    // 1. Clean tree uses direct mode.
    const direct = await run(f.root, process.execPath, [pubScript, '--repo', f.root]);
    assert.equal(direct.status, 0, direct.stderr + direct.stdout);
    assert.match(direct.stdout, /EVEOS_PUBLISH_OK mode=direct/);

    // 2. Dirty WIP + live shared dex-observations store uses isolated-shared mode.
    writeLines(f.target, 5);
    await f.commit();
    const expectedHead = await git(f.root, 'rev-parse', 'HEAD');
    const obsDir = path.join(f.root, 'data', 'runtime', 'dex-observations');
    fs.mkdirSync(obsDir, { recursive: true });
    fs.writeFileSync(path.join(obsDir, 'store.json'), '{"sentinel":true}\n', 'utf8');
    // Create both modified tracked WIP and untracked WIP.
    fs.writeFileSync(f.target, '// live local dirty wip\n', 'utf8');
    fs.writeFileSync(path.join(f.root, 'local-untracked-wip.js'), '// untracked wip\n', 'utf8');

    const isolated = await run(f.root, process.execPath, [pubScript, '--repo', f.root]);
    assert.equal(isolated.status, 0, isolated.stderr + isolated.stdout);
    assert.match(isolated.stdout, /EVEOS_PUBLISH_OK mode=isolated-shared shadow=created .*preservedWip=2/);
    assert.equal(await git(f.root, 'rev-parse', 'refs/remotes/origin/eve/nexus-machine-spaces'), expectedHead);
    assert.equal(fs.readFileSync(f.target, 'utf8'), '// live local dirty wip\n');
    assert.equal(fs.readFileSync(path.join(f.root, 'local-untracked-wip.js'), 'utf8'), '// untracked wip\n');
    assert.equal(fs.readFileSync(path.join(obsDir, 'store.json'), 'utf8'), '{"sentinel":true}\n');
    assert.ok(fs.existsSync(path.join(f.root, 'data', 'runtime', 'dex-publish-cache', 'shadow')),
        'reusable clean shadow checkout should persist inside dex-publish-cache');

    // 3. Subsequent isolated publish reuses the warm shadow checkout cleanly without touching local WIP.
    fs.writeFileSync(path.join(f.root, 'second-commit.js'), 'const two = 2;\n', 'utf8');
    await git(f.root, 'add', 'second-commit.js');
    await git(f.root, 'commit', '-qm', 'second clean commit while wip stays dirty');
    const secondHead = await git(f.root, 'rev-parse', 'HEAD');
    const reused = await run(f.root, process.execPath, [pubScript, '--repo', f.root]);
    assert.equal(reused.status, 0, reused.stderr + reused.stdout);
    assert.match(reused.stdout, /EVEOS_PUBLISH_OK mode=isolated-shared shadow=reused .*preservedWip=2/);
    assert.equal(await git(f.root, 'rev-parse', 'refs/remotes/origin/eve/nexus-machine-spaces'), secondHead);
    assert.equal(fs.readFileSync(f.target, 'utf8'), '// live local dirty wip\n');
    assert.equal(fs.readFileSync(path.join(f.root, 'local-untracked-wip.js'), 'utf8'), '// untracked wip\n');
});
});
