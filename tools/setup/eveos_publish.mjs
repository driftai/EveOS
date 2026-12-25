#!/usr/bin/env node
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

export const DEFAULT_BRANCH = 'eve/nexus-machine-spaces';
const DEFAULT_ROOT = fs.realpathSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..'));

function cleanGitEnv(extra = {}) {
    const env = { ...process.env, ...extra };
    for (const key of Object.keys(env)) {
        if (/^GIT_(?:DIR|WORK_TREE|COMMON_DIR|INDEX_FILE|OBJECT_DIRECTORY|ALTERNATE_OBJECT_DIRECTORIES|NAMESPACE|PREFIX)$/.test(key)) {
            delete env[key];
        }
    }
    return env;
}

function runGit(cwd, args, { inherit = false, env = {} } = {}) {
    return spawnSync('git', ['-C', cwd, ...args], {
        encoding: 'utf8',
        windowsHide: true,
        stdio: inherit ? 'inherit' : 'pipe',
        env: cleanGitEnv(env)
    });
}

function mustGit(cwd, args, label) {
    const res = runGit(cwd, args);
    if (res.status !== 0) {
        throw new Error(`${label || 'git ' + args[0]} failed: ${(res.stderr || res.stdout || '').trim()}`);
    }
    return String(res.stdout || '').trim();
}

function hashFile(filePath) {
    if (!fs.existsSync(filePath)) return 'MISSING';
    const stat = fs.lstatSync(filePath);
    if (stat.isDirectory()) return 'DIR';
    return crypto.createHash('sha256').update(fs.readFileSync(filePath)).digest('hex');
}

function snapshotDirtyFiles(repoRoot) {
    const out = mustGit(repoRoot, ['status', '--porcelain=v1', '--untracked-files=normal', '-z'], 'git status');
    const paths = [];
    for (const entry of out.split('\0').filter(Boolean)) {
        const rel = entry.slice(3);
        if (rel) paths.push(rel);
    }
    const hashes = {};
    for (const rel of paths.sort()) {
        hashes[rel] = hashFile(path.join(repoRoot, rel));
    }
    return hashes;
}

function createLink(target, linkPath) {
    if (!fs.existsSync(target)) return false;
    fs.mkdirSync(path.dirname(linkPath), { recursive: true });
    fs.symlinkSync(target, linkPath, process.platform === 'win32' ? 'junction' : 'dir');
    return true;
}

function safeUnlinkLinks(links) {
    for (const linkPath of links.slice().reverse()) {
        try {
            if (fs.lstatSync(linkPath).isSymbolicLink()) {
                if (process.platform === 'win32') fs.rmdirSync(linkPath);
                else fs.unlinkSync(linkPath);
            }
        } catch {
            // Already removed or never created.
        }
    }
}

function linkOrCopyFile(src, dest) {
    fs.mkdirSync(path.dirname(dest), { recursive: true });
    try {
        fs.linkSync(src, dest);
    } catch {
        fs.copyFileSync(src, dest);
    }
}

function prunePublishFootprints(fpPath) {
    // Keep dex-publish-cache slim (~2 MB vs ~19 MB) by retaining only guardrail-sized checks,
    // cutting per-guardrail locked JSON parse/dump I/O ~10x without affecting main's footprints.
    try {
        const raw = fs.readFileSync(fpPath, 'utf8');
        if (raw.length < 4 * 1024 * 1024) return;
        const doc = JSON.parse(raw);
        if (!doc || typeof doc.checks !== 'object') return;
        const kept = {};
        let dropped = 0;
        for (const [k, v] of Object.entries(doc.checks)) {
            if (k.startsWith('npm run --silent smoke:') || /browser_smoke\.(?:c|m)?js\b/.test(k)) {
                dropped += 1;
                continue;
            }
            kept[k] = v;
        }
        if (dropped > 0) {
            const tmp = `${fpPath}.${process.pid}.slim.tmp`;
            fs.writeFileSync(tmp, JSON.stringify({ ...doc, checks: kept }), 'utf8');
            fs.renameSync(tmp, fpPath);
        }
    } catch { /* Best-effort cache slimming; never fail publication. */ }
}

function seedReuseCache(mainRoot, workdir) {
    const srcObs = path.join(mainRoot, 'data', 'runtime', 'dex-observations');
    const srcPub = path.join(mainRoot, 'data', 'runtime', 'dex-publish-cache');
    const dstObs = path.join(workdir, 'data', 'runtime', 'dex-observations');
    // Keep clean-clone publication footprints isolated from main's mixed-LF/WIP local footprints
    // so repeated publish:lane runs carry 100% of untouched guardrails without CRLF ping-pong.
    const pubFp = path.join(srcPub, 'footprints.json');
    if (fs.existsSync(pubFp)) prunePublishFootprints(pubFp);
    const fpSource = fs.existsSync(pubFp) ? srcPub : srcObs;
    if (!fs.existsSync(srcObs) && !fs.existsSync(srcPub)) return null;
    fs.mkdirSync(dstObs, { recursive: true });
    let fpSeed = null;
    const srcFp = path.join(fpSource, 'footprints.json');
    if (fs.existsSync(srcFp)) {
        const dstFp = path.join(dstObs, 'footprints.json');
        // Zero-copy hardlink is atomic-safe because check_reuse_store writes via temp+os.replace.
        linkOrCopyFile(srcFp, dstFp);
        const st = fs.statSync(dstFp);
        fpSeed = { ino: st.ino, size: st.size, mtimeMs: st.mtimeMs, fromPub: fpSource === srcPub };
    }
    // Omit copying main's multi-MB store.json upfront: workdir records only newly executed checks,
    // which syncBackReuseCache merges as a compact delta when present.
    const srcShards = path.join(fpSource, 'footprints-cases');
    if (fs.existsSync(srcShards)) {
        const dstShards = path.join(dstObs, 'footprints-cases');
        fs.mkdirSync(dstShards, { recursive: true });
        for (const entry of fs.readdirSync(srcShards)) {
            if (entry.endsWith('.json')) {
                linkOrCopyFile(path.join(srcShards, entry), path.join(dstShards, entry));
            }
        }
    }
    return fpSeed;
}

function syncBackReuseCache(workdir, mainRoot, fpSeed) {
    const srcObs = path.join(workdir, 'data', 'runtime', 'dex-observations');
    const dstPub = path.join(mainRoot, 'data', 'runtime', 'dex-publish-cache');
    if (!fs.existsSync(srcObs)) return;
    fs.mkdirSync(dstPub, { recursive: true });
    const srcFp = path.join(srcObs, 'footprints.json');
    if (fs.existsSync(srcFp)) {
        const st = fs.statSync(srcFp);
        const unchangedPub = fpSeed && fpSeed.fromPub && st.ino === fpSeed.ino && st.size === fpSeed.size && st.mtimeMs === fpSeed.mtimeMs;
        if (!unchangedPub) {
            const tmp = path.join(dstPub, `footprints.${process.pid}.tmp`);
            fs.copyFileSync(srcFp, tmp);
            fs.renameSync(tmp, path.join(dstPub, 'footprints.json'));
        }
    }
    const srcShards = path.join(srcObs, 'footprints-cases');
    if (fs.existsSync(srcShards)) {
        const dstShards = path.join(dstPub, 'footprints-cases');
        fs.mkdirSync(dstShards, { recursive: true });
        for (const entry of fs.readdirSync(srcShards)) {
            if (!entry.endsWith('.json')) continue;
            const dest = path.join(dstShards, entry);
            if (!fs.existsSync(dest)) linkOrCopyFile(path.join(srcShards, entry), dest);
        }
    }
    const srcStore = path.join(srcObs, 'store.json');
    if (fs.existsSync(srcStore) && fs.existsSync(path.join(mainRoot, 'tools', 'dex', 'dex.py'))) {
        const py = process.platform === 'win32' ? 'python' : 'python3';
        spawnSync(py, ['-B', path.join(mainRoot, 'tools', 'dex', 'dex.py'), 'observe', '--repo', mainRoot, '--import-store', srcStore], {
            cwd: mainRoot, stdio: 'ignore', windowsHide: true, env: cleanGitEnv()
        });
    }
}

export function publishLane({
    repoRoot = DEFAULT_ROOT,
    remote = 'origin',
    branch = DEFAULT_BRANCH,
    dryRun = false,
    extraEnv = {}
} = {}) {
    const root = fs.realpathSync(repoRoot);
    const ref = `refs/heads/${branch}`;
    const trackingRef = `refs/remotes/${remote}/${branch}`;
    const currentBranch = mustGit(root, ['branch', '--show-current'], 'branch check');
    if (currentBranch !== branch) {
        throw new Error(`Expected active branch ${branch}, found ${currentBranch || '(detached)'}`);
    }
    const head = mustGit(root, ['rev-parse', 'HEAD'], 'HEAD check');
    const base = mustGit(root, ['rev-parse', trackingRef], 'tracking ref check');
    if (head === base) {
        console.log(`EVEOS_PUBLISH_UP_TO_DATE ${branch} ${head.slice(0, 12)}`);
        return { mode: 'up-to-date', head, base, preservedCount: 0 };
    }
    if (runGit(root, ['merge-base', '--is-ancestor', base, head]).status !== 0) {
        throw new Error(`Non-fast-forward: ${trackingRef} (${base.slice(0, 12)}) is not an ancestor of HEAD (${head.slice(0, 12)})`);
    }
    const allowPersonal = (extraEnv.EVEOS_ALLOW_PERSONAL_AUTHOR ?? process.env.EVEOS_ALLOW_PERSONAL_AUTHOR ?? '0') === '1';
    if (!allowPersonal) {
        const expected = 'EveOS Internal <eveos-internal@example.invalid> | EveOS Internal <eveos-internal@example.invalid>';
        const logOut = mustGit(root, ['log', '--format=%h %an <%ae> | %cn <%ce>', `${base}..${head}`], 'author precheck');
        const bad = logOut.split(/\r?\n/).filter((line) => line && !line.includes(expected));
        if (bad.length) {
            throw new Error(
                `Outgoing commit is not authored/committed as EveOS Internal (${bad[0]}). ` +
                `Run 'npm run hooks:install' or pass EVEOS_ALLOW_PERSONAL_AUTHOR=1.`
            );
        }
    }

    const pushArgs = ['push', ...(dryRun ? ['--dry-run'] : []), remote, `${ref}:${ref}`];
    const dirtyBefore = snapshotDirtyFiles(root);
    const dirtyCount = Object.keys(dirtyBefore).length;

    // Fast path: clean working tree pushes directly without any ephemeral checkout.
    if (dirtyCount === 0) {
        const direct = runGit(root, pushArgs, { inherit: true, env: extraEnv });
        if (direct.status !== 0) {
            throw new Error(`Direct push failed with exit code ${direct.status}`);
        }
        console.log(`EVEOS_PUBLISH_OK mode=direct branch=${branch} head=${head.slice(0, 12)} preservedWip=0`);
        return { mode: 'direct', head, base, preservedCount: 0 };
    }

    const remoteUrl = mustGit(root, ['remote', 'get-url', remote], 'remote url');
    const parserRes = runGit(root, ['config', '--local', '--get', 'eveos.dexFlowParser']);
    const flowParser = parserRes.status === 0 ? String(parserRes.stdout || '').trim() : '';

    const tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'eveos-publish-'));
    const workdir = path.join(tempRoot, 'checkout');
    const createdLinks = [];
    let pushAttempted = false;
    let fpSeed = null;
    try {
        console.log(`EVEOS_PUBLISH_ISOLATE head=${head.slice(0, 12)} base=${base.slice(0, 12)} preservedWip=${dirtyCount}`);
        mustGit(tempRoot, ['-c', 'checkout.workers=0', '-c', 'core.fscache=true', 'clone', '--local', '--shared', '--no-hardlinks', '--quiet', '--branch', branch, root, workdir], 'shared clone');
        mustGit(workdir, ['remote', 'set-url', remote, remoteUrl], 'set remote url');
        mustGit(workdir, ['update-ref', trackingRef, base], 'pin tracking ref');
        mustGit(workdir, ['config', '--local', 'core.hooksPath', 'tools/hooks'], 'enable hooks');
        if (flowParser) {
            mustGit(workdir, ['config', '--local', 'eveos.dexFlowParser', flowParser], 'propagate parser config');
        }

        // Share node_modules via a zero-copy junction; keep data/runtime real and omit .venv so venv-identity tests stay isolated.
        for (const rel of ['node_modules']) {
            const target = path.join(root, rel);
            const linkPath = path.join(workdir, rel);
            if (createLink(target, linkPath)) {
                createdLinks.push(linkPath);
            }
        }
        fpSeed = seedReuseCache(root, workdir);

        pushAttempted = true;
        const pushed = runGit(workdir, pushArgs, { inherit: true, env: extraEnv });
        if (pushed.status !== 0) {
            throw new Error(`Isolated push failed with exit code ${pushed.status}`);
        }
        if (!dryRun) {
            mustGit(root, ['update-ref', trackingRef, head], 'advance main tracking ref');
        }
    } finally {
        if (pushAttempted && !dryRun) {
            try { syncBackReuseCache(workdir, root, fpSeed); } catch { /* Best-effort cache preservation. */ }
        }
        safeUnlinkLinks(createdLinks);
        fs.rmSync(tempRoot, { recursive: true, force: true });
    }

    const dirtyAfter = snapshotDirtyFiles(root);
    if (JSON.stringify(dirtyBefore) !== JSON.stringify(dirtyAfter)) {
        throw new Error('PRESERVED_WIP_DRIFT: local uncommitted files changed during isolated publication');
    }
    console.log(`EVEOS_PUBLISH_OK mode=isolated-shared branch=${branch} head=${head.slice(0, 12)} preservedWip=${dirtyCount}`);
    return { mode: 'isolated-shared', head, base, preservedCount: dirtyCount };
}

function main() {
    const args = process.argv.slice(2);
    const dryRun = args.includes('--dry-run');
    const repoIdx = args.indexOf('--repo');
    const branchIdx = args.indexOf('--branch');
    const repoRoot = repoIdx >= 0 && args[repoIdx + 1] ? path.resolve(args[repoIdx + 1]) : DEFAULT_ROOT;
    const branch = branchIdx >= 0 && args[branchIdx + 1] ? args[branchIdx + 1] : DEFAULT_BRANCH;
    try {
        publishLane({ repoRoot, branch, dryRun });
    } catch (error) {
        console.error(`EVEOS_PUBLISH_FAILED: ${error.message}`);
        process.exit(1);
    }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
    main();
}
