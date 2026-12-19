'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const { createRequire } = require('node:module');

const ROOT = path.resolve(__dirname, '..');
const AUDIT = 'tools/audit/sync-runtime-asset-versions.js';
const requireAudit = createRequire(path.join(ROOT, AUDIT));
const PARTS = 'js/config/manifest/scripts.parts/';
const STATS = PARTS + '06-library-stats.js';
const read = file => fs.readFileSync(path.join(ROOT, file), 'utf8');
const auditSource = read(AUDIT);
const stripQuery = value => value.split(/[?#]/, 1)[0];
const chunks = Object.fromEntries(['02-dashboard-categories.js', '09-api-search.js', '06-library-stats.js'].map(name => {
    const file = PARTS + name;
    const window = {};
    vm.runInNewContext(read(file), { window }, { filename: file });
    return [file, Array.from(window.EveModuleManifestScriptChunks.flat(), stripQuery)];
}));

// Exercise the unmodified audit entrypoint with controlled manifest callbacks.
// Only graph construction is replaced; no file writes, runtime load or real
// asset-version audit is claimed by this deterministic prerequisite contract.
function audit(inputs) {
    const errors = [];
    let code;
    const graphFixture = {
        stripQuery,
        buildReachabilityGraph(_entries, { onManifestEvaluated }) {
            for (const [name, rows] of Object.entries(inputs)) {
                onManifestEvaluated(name, Buffer.from(read(name)), rows);
            }
            return { graph: new Map(), reachable: new Set() };
        }
    };
    vm.runInNewContext(auditSource, {
        require(name) { return name === './runtime-asset-graph' ? graphFixture : requireAudit(name); },
        process: { argv: [], env: {}, exit(value) { code = value; } },
        console: { log() {}, error(value) { errors.push(String(value)); } }
    }, { filename: AUDIT });
    assert.ok(Number.isInteger(code), 'audit must return its actual exit status');
    return { code, errors };
}

function swap(rows, a, b) {
    const result = [...rows];
    const left = result.indexOf(a), right = result.indexOf(b);
    assert.ok(left >= 0 && right >= 0 && left !== right, `missing fixture member: ${a} or ${b}`);
    [result[left], result[right]] = [result[right], result[left]];
    return result;
}

function assertEdge(file, a, b) {
    const rows = chunks[file];
    assert.ok(rows.indexOf(a) >= 0 && rows.indexOf(a) < rows.indexOf(b));
    for (const [kind, changed] of [
        ['reversed', swap(rows, a, b)],
        ['missing provider', rows.filter(row => row !== a)],
        ['missing dependent', rows.filter(row => row !== b)],
        ['duplicate provider', [...rows, a]],
        ['duplicate dependent', [...rows, b]]
    ]) {
        const result = audit({ ...chunks, [file]: changed });
        assert.equal(result.code, 1, `${kind}: ${a} -> ${b}`);
        assert.ok(result.errors.some(message => message.includes(a) && message.includes(b)),
            `specific prerequisite must refuse ${kind}: ${a} -> ${b}`);
        assert.equal(audit(chunks).code, 0, 'exact restoration must pass');
    }
}

const prefix = 'js/modules/features/library/stats/stats-calc.shared';
const member = name => `${prefix}${name ? '.' + name : ''}.js`;

test('Stats boot edges refuse reversal, absence and multiplicity', () => {
    assert.equal(audit(chunks).code, 0);
    for (const [a, b] of [['core', 'utils'], ['origin', 'utils'], ['utils', 'metrics'], ['metrics', '']]) {
        assertEdge(STATS, member(a), member(b));
    }
    assert.equal(audit({ ...chunks, [STATS]: swap(chunks[STATS], member('core'), member('origin')) }).code, 0,
        'independent providers must not acquire an artificial total order');
});

test('existing category and API boot edges retain the same refusal contract', () => {
    assertEdge(PARTS + '02-dashboard-categories.js',
        'js/modules/ui/dashboard/categories/folder-view-v2.scope.shared.js',
        'js/modules/ui/dashboard/categories/folder-view-v2.scope.links.js');
    assertEdge(PARTS + '09-api-search.js',
        'js/modules/features/api-search/api-cache.shared.js',
        'js/modules/features/api-search/api-cache.storage.js');
});
