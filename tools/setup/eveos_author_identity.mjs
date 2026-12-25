#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

export const INTERNAL_NAME = 'EveOS Internal';
export const INTERNAL_EMAIL = 'eveos-internal@example.invalid';
export const INTERNAL_IDENT = `${INTERNAL_NAME} <${INTERNAL_EMAIL}>`;
export const HOOKS_PATH = 'tools/hooks';

const DEFAULT_ROOT = fs.realpathSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..'));

function cleanGitEnv() {
    const env = { ...process.env };
    for (const key of Object.keys(env)) {
        if (/^GIT_(?:DIR|WORK_TREE|COMMON_DIR|INDEX_FILE|OBJECT_DIRECTORY|ALTERNATE_OBJECT_DIRECTORIES|NAMESPACE|PREFIX)$/.test(key)) {
            delete env[key];
        }
    }
    return env;
}

function runGit(root, args) {
    return spawnSync('git', ['-C', root, ...args], {
        encoding: 'utf8',
        windowsHide: true,
        env: cleanGitEnv()
    });
}

function readConfig(root, scope, key) {
    const res = runGit(root, ['config', scope, '--get', key]);
    return res.status === 0 ? String(res.stdout || '').trim() : '';
}

export function isGitCheckout(root = DEFAULT_ROOT) {
    return fs.existsSync(path.join(root, '.git'));
}

export function inspectAuthoring(root = DEFAULT_ROOT) {
    if (!isGitCheckout(root)) {
        return { isGit: false, ok: true, issues: [], hooksPath: '', localName: '', localEmail: '', effectiveName: '', effectiveEmail: '' };
    }
    const hooksPath = readConfig(root, '--local', 'core.hooksPath');
    const localName = readConfig(root, '--local', 'user.name');
    const localEmail = readConfig(root, '--local', 'user.email');
    const effectiveName = readConfig(root, '--get', 'user.name') || localName;
    const effectiveEmail = readConfig(root, '--get', 'user.email') || localEmail;
    const issues = [];
    if (hooksPath !== HOOKS_PATH) {
        issues.push(`local core.hooksPath is "${hooksPath || '(unset)'}" (expected "${HOOKS_PATH}")`);
    }
    if (localName !== INTERNAL_NAME || localEmail !== INTERNAL_EMAIL) {
        issues.push(`local Git author is "${localName || '(unset)'} <${localEmail || '(unset)'}>" (expected "${INTERNAL_IDENT}")`);
    }
    return {
        isGit: true,
        ok: issues.length === 0,
        issues,
        hooksPath,
        localName,
        localEmail,
        effectiveName,
        effectiveEmail,
        expected: { hooksPath: HOOKS_PATH, name: INTERNAL_NAME, email: INTERNAL_EMAIL }
    };
}

export function applyAuthoring(root = DEFAULT_ROOT) {
    if (!isGitCheckout(root)) {
        throw new Error(`Not a Git checkout: ${root}`);
    }
    for (const [key, value] of [
        ['core.hooksPath', HOOKS_PATH],
        ['user.name', INTERNAL_NAME],
        ['user.email', INTERNAL_EMAIL]
    ]) {
        const res = runGit(root, ['config', '--local', key, value]);
        if (res.status !== 0) {
            throw new Error(`Failed setting local ${key}: ${(res.stderr || res.stdout || '').trim()}`);
        }
    }
    return inspectAuthoring(root);
}

function main() {
    const args = process.argv.slice(2);
    const apply = args.includes('--apply');
    const asJson = args.includes('--json');
    const repoIndex = args.indexOf('--repo');
    const targetRoot = repoIndex >= 0 && args[repoIndex + 1]
        ? path.resolve(args[repoIndex + 1])
        : DEFAULT_ROOT;
    const state = apply ? applyAuthoring(targetRoot) : inspectAuthoring(targetRoot);
    if (asJson) {
        console.log(JSON.stringify(state));
        process.exit(state.ok ? 0 : 1);
    }
    if (state.ok) {
        console.log(`EVEOS_AUTHOR_IDENTITY_OK hooksPath=${state.hooksPath} author="${state.localName} <${state.localEmail}>"`);
        process.exit(0);
    }
    console.error('EVEOS_AUTHOR_IDENTITY_DRIFT');
    for (const issue of state.issues) console.error(`- ${issue}`);
    console.error('Run `npm run hooks:install` (or `node tools/setup/eveos_author_identity.mjs --apply`) to restore EveOS Internal authoring.');
    process.exit(1);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
    main();
}
