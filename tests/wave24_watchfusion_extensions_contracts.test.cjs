'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const ROOT = path.resolve(__dirname, '..');

function runRel(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('watchfusion survivors: bootstrap ready flag & EveWatchFusionReload.install export', () => {
    const ctx = vm.createContext({
        console: { warn() {}, log() {}, error() {} },
        Object, Array, Set, Map, String, Number, Boolean, Promise,
        addEventListener: () => {},
        setTimeout: () => 1,
        clearTimeout: () => {},
        document: {
            head: { appendChild: () => {} },
            body: { appendChild: () => {} },
            getElementById: () => null,
            querySelector: () => null,
            querySelectorAll: () => [],
            addEventListener: () => {},
            createElement: (tag) => makeMiniEl(tag),
        },
        EveWatchFusion: { refresh: async () => ({}) },
    });
    ctx.window = ctx;

    runRel(ctx, 'js/modules/features/watchfusion/watchfusion.bootstrap.js');
    assert.equal(ctx.__eveWatchFusionBootstrapReady, true);

    runRel(ctx, 'js/modules/features/watchfusion/watchfusion.reload.js');
    assert.equal(typeof ctx.EveWatchFusionReload?.install, 'function');
    assert.equal(ctx.EveWatchFusionReload.ready, true);
});

test('tools/extensions assemble.cjs survivor: rejects module source escaping EveOS root', () => {
    const { plan } = require('../tools/extensions/assemble.cjs');
    const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'eveos-ext-assemble-'));
    try {
        const extDir = path.join(tmpRoot, 'extension');
        fs.mkdirSync(extDir, { recursive: true });
        fs.writeFileSync(path.join(extDir, 'manifest.base.json'), JSON.stringify({ manifest_version: 3, name: 'Test', version: '1.0' }));
        fs.writeFileSync(path.join(extDir, 'modules.json'), JSON.stringify({
            modules: [{ id: 'escape-mod', source: '../outside-eveos' }],
        }));
        assert.throws(() => plan(tmpRoot), /Module source must be inside EveOS/);
    } finally {
        fs.rmSync(tmpRoot, { recursive: true, force: true });
    }
});

test('extension preparation batches literal source selection and rechecks the actual package', () => {
    const filename = path.join(ROOT, 'tools/extensions/assemble.cjs');
    const modules = ['tool', 'tool-extra'].map(id => ({ id, source: id, entry: 'worker.js' }));
    const data = new Map([['extension/modules.json', JSON.stringify({ modules })],
        ['extension/manifest.base.json', '{}'], ['extension/manifest.json', '{}'],
        ['tool/manifest.json', '{}'], ['tool-extra/manifest.json', '{}'],
        ['tool/worker.js', 'a'], ['tool-extra/worker.js', 'b'], ['tool/é space.css', 'css']]);
    const key = file => path.relative(ROOT, file).split(path.sep).join('/');
    const writes = [], calls = [];
    const disk = {
        readFileSync(file, encoding) {
            const bytes = Buffer.from(data.get(key(file)));
            return encoding ? bytes.toString(encoding) : bytes;
        },
        existsSync: file => data.has(key(file)),
        mkdirSync() {},
        lstatSync: () => ({ isSymbolicLink: () => false }),
        writeFileSync(file, bytes) { writes.push(key(file)); data.set(key(file), bytes); },
    };
    const git = { execFileSync(command, args) {
        calls.push([command, ...args]);
        return [...data.keys()].filter(name => name.startsWith('tool')).join('\0') + '\0';
    } };
    const sandbox = { Buffer, module: {}, __dirname: path.dirname(filename),
        require: id => ({ 'node:fs': disk, 'node:child_process': git }[id] || require(id)) };
    vm.runInNewContext(fs.readFileSync(filename, 'utf8'), sandbox, { filename });
    const { plan, prepare } = sandbox.module.exports;
    const expected = plan();
    assert.equal(calls.length, 1);
    assert.deepEqual(calls[0].slice(-3), ['--', 'tool', 'tool-extra']);
    for (const arg of ['--exclude-standard', '--cached', '--others', '-z']) assert(calls[0].includes(arg));
    assert.equal(String(expected.files.get('modules/tool/é space.css')), 'css');
    assert.equal(String(expected.files.get('modules/tool-extra/worker.js')), 'b');
    assert(![...expected.files.keys()].some(name => name.includes('..')));
    assert.throws(() => prepare(), /manifest is stale/);
    assert.deepEqual(writes, []);
    const manifest = JSON.stringify(expected.manifest, null, 2).replaceAll('\n', '\r\n') + '\r\n';
    data.set('extension/manifest.json', manifest);
    prepare();
    assert(!writes.includes('extension/manifest.json'));
    calls.length = writes.length = 0;
    prepare();
    assert.equal(calls.length, 2, 'one selection before assembly and a fresh readback after');
    assert.deepEqual(writes, []);
    data.delete('extension/modules/tool/worker.js');
    disk.writeFileSync = () => data.set('extension/modules/tool/worker.js', 'corrupt');
    assert.throws(() => prepare(), /asset is stale/);
});

test('extension browser scratch survives through use, then retires on success, failure and setup errors', async () => {
    const { withPackage } = require('../tools/extensions/qualify-browser.cjs');
    const result = fs.mkdtempSync(path.join(os.tmpdir(), 'eveos-browser-owner-'));
    const variant = { id: 'nexus-standalone', source: 'fixture', nexus: '' };
    const config = path.join(result, variant.source, 'runtime-config.js');
    const original = 'const port = 1234;';
    try {
        fs.mkdirSync(path.join(result, 'prior-run'));
        fs.mkdirSync(path.dirname(config));
        fs.writeFileSync(config, original);
        fs.writeFileSync(path.join(result, variant.source, 'manifest.json'), '{}');
        const check = async (temp, pkg) => {
            assert.equal(pkg, path.join(temp, 'package'));
            assert.match(fs.readFileSync(path.join(pkg, 'runtime-config.js'), 'utf8'), /const port = 9999;/);
            fs.mkdirSync(path.join(temp, 'profile'));
            await Promise.resolve();
            assert(fs.existsSync(path.join(pkg, 'manifest.json')));
        };
        await withPackage(result, variant, 9999, check, result);
        await assert.rejects(withPackage(result, variant, 9999, async (...args) => {
            await check(...args);
            throw Error('failed launch');
        }, result), /failed launch/);
        await assert.rejects(withPackage(result, { ...variant, source: 'missing-source' }, 9999, check, result), /ENOENT/);
        assert.deepEqual(fs.readdirSync(result).sort(), ['fixture', 'prior-run']);
        assert.equal(fs.readFileSync(config, 'utf8'), original);
    } finally {
        fs.rmSync(result, { recursive: true });
    }
});
