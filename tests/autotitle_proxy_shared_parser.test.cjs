'use strict';
// CorsProxy and AllOrigins share one HTML parser; both must read the same page the same way.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const dir = path.join(__dirname, '..', 'js/modules/features/autotitle/strategies');
const page = `<html><head><title>Ignored &amp; fallback</title>
<meta property="og:title" content="Solo Leveling &amp; Friends">
<link rel="icon" href="/favicon.ico">
<meta property="og:image" content="/covers/solo-cover.jpg">
</head><body></body></html>`;

function load(files, respond) {
    const calls = [];
    const context = {
        window: {}, URL, console: { log() {}, info() {}, warn() {} },
        fetch: async (url) => { calls.push(url); return respond(url); },
    };
    vm.createContext(context);
    for (const name of files) vm.runInContext(fs.readFileSync(path.join(dir, name), 'utf8'), context, { filename: name });
    return { strategies: context.window.EveOS.Autotitle.Strategies, parse: context.window.EveOS.Autotitle.HtmlParse, calls };
}

test('CorsProxy reads a page exactly as AllOrigins does, through the shared parser', async () => {
    const { strategies, parse, calls } = load(['allorigins.js', 'corsproxy.js'], (url) => ({
        status: 200,
        json: async () => ({ contents: page }),
        text: async () => page,
    }));
    assert.equal(typeof parse.extractCover, 'function');
    assert.ok(Object.isFrozen(parse));
    const target = 'https://example.test/manga/solo';
    const viaProxy = await strategies.CorsProxy(target);
    const viaOrigins = await strategies.AllOrigins(target);
    const expected = { title: 'Solo Leveling & Friends', icon: 'https://example.test/favicon.ico',
                       coverUrl: 'https://example.test/covers/solo-cover.jpg' };
    assert.deepEqual({ ...viaProxy }, expected);
    assert.deepEqual({ ...viaOrigins }, expected);
    assert.ok(calls[0].startsWith('https://corsproxy.io/?'));
});

test('CorsProxy still fails closed on a blocked proxy and a blocked title', async () => {
    const blocked = load(['allorigins.js', 'corsproxy.js'], () => ({ status: 429, text: async () => '' }));
    assert.equal(await blocked.strategies.CorsProxy('https://example.test/'), null);
    const denied = load(['allorigins.js', 'corsproxy.js'], () => ({
        status: 200, text: async () => '<title>403 Forbidden</title>' }));
    assert.equal(await denied.strategies.CorsProxy('https://example.test/'), null);
});
