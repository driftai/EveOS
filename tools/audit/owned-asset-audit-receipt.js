// Optional receipt of the actual read-only npm audit child, never wrapper stdout.
'use strict';
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { createHash } = require('node:crypto');
const { publishOwnedReport } = require('../smoke/helpers/quiet_child_suite.js');
const ROOT = path.resolve(__dirname, '../..');
const NAME = 'asset-version-audit';
const ARGV = ['node', 'tools/audit/sync-runtime-asset-versions.js'];
function generation() {
    const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.toUpperCase().startsWith('GIT_')));
    Object.assign(env, { GIT_NO_REPLACE_OBJECTS: '1', GIT_OPTIONAL_LOCKS: '0' });
    const git = (...args) => {
        const result = spawnSync('git', args, { cwd: ROOT, env, encoding: 'utf8', windowsHide: true, timeout: 15000, maxBuffer: 1048576 });
        if (result.status !== 0 || result.error) throw new Error('Git generation unavailable');
        return result.stdout.trim();
    };
    const head = git('rev-parse', 'HEAD'), tree = git('rev-parse', 'HEAD^{tree}');
    if (!/^[0-9a-f]{40}$/.test(head) || !/^[0-9a-f]{40}$/.test(tree) || git('status', '--porcelain', '-z', '--untracked-files=all') ||
        git('ls-files', '-v', '-z').split('\0').filter(Boolean).some(row => !row.startsWith('H '))) return null;
    return { head, tree };
}
function begin() {
    const ownedRun = process.env.EVEOS_EVENT_BUS_OWNED_RUN;
    const destination = process.env.EVEOS_TIMED_CHILD_REPORT_DIR;
    if (!ownedRun || !destination || process.env.EVEOS_REQUIRE_FRESH_SMOKES !== '1' ||
        process.env.npm_lifecycle_event !== 'audit:asset-versions' || process.env.npm_lifecycle_script !== ARGV.join(' ') ||
        process.argv.length !== 2 || path.resolve(process.argv[1]) !== path.join(ROOT, ARGV[1]) ||
        Object.entries(process.env).some(([k,v]) => v && (['NODE_OPTIONS','NODE_PATH','NPM_CONFIG_SCRIPT_SHELL','NPM_CONFIG_NODE_OPTIONS'].includes(k.toUpperCase()) ||
            (k.toUpperCase().startsWith('GIT_') && !['GIT_OPTIONAL_LOCKS','GIT_NO_REPLACE_OBJECTS'].includes(k.toUpperCase())))) ||
        path.basename(destination) !== 'fast.child-reports' || !ownedRun.startsWith(path.basename(path.dirname(destination)) + ':')) return null;
    try {
        const source = generation();
        return source && { source, ownedRun, destination, started: process.hrtime.bigint() };
    } catch { return null; }
}
function finish(receipt, lines) {
    if (!receipt) return;
    try {
        const current = generation();
        if (JSON.stringify(current) !== JSON.stringify(receipt.source)) return;
        const output = lines.join('\n') + '\n';
        const seconds = Number((Number(process.hrtime.bigint() - receipt.started) / 1e9).toFixed(3));
        publishOwnedReport(ROOT, receipt.destination, NAME, {
            schema: 'eveos.quiet-child-suite.v1', name: NAME, ok: true, totalSeconds: seconds, ownedRun: receipt.ownedRun,
            results: [{ id: ARGV[1], runtime: 'node', exitCode: 0, seconds, logicalArgv: ARGV,
                npmScript: 'audit:asset-versions', source: receipt.source, output,
                outputSha256: createHash('sha256').update(output, 'utf8').digest('hex') }]
        });
    } catch { /* Optional receipt cannot change audit outcome. */ }
}
module.exports = { begin, finish };
