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
    for (const name of files) { const full = path.join(dir, name); vm.runInContext(fs.readFileSync(full, 'utf8'), context, { filename: full }); }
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

test('ScraperEngine reuses HtmlParse cover scoring, rejection, and inline extraction', async () => {
    const { strategies, parse } = load(['allorigins.js', 'scraper-engine.js'], () => ({ status: 200, text: async () => '' }));
    assert.equal(typeof parse.resolveAssetUrl, 'function');
    assert.equal(typeof parse.scoreCoverCandidate, 'function');
    assert.equal(typeof parse.isRejectedCoverUrl, 'function');
    assert.equal(typeof parse.extractInlineImageCandidates, 'function');
    assert.equal(parse.resolveAssetUrl('url(&quot;/covers/hero.webp&quot;)', 'https://example.test/p'), 'https://example.test/covers/hero.webp');
    assert.equal(parse.isRejectedCoverUrl('https://cdn.example.test/cover/12/_s1.jpg'), true);
    assert.equal(parse.isRejectedCoverUrl('https://cdn.example.test/cover/webp/hero.webp'), false);
    assert.ok(parse.scoreCoverCandidate('https://cdn.example.test/cover/webp/hero.webp') > parse.scoreCoverCandidate('https://cdn.example.test/logo.png'));
    const inline = parse.extractInlineImageCandidates('style="background:url(\'/covers/poster.jpg\')"', 'https://example.test/item');
    assert.equal(inline[0].url, 'https://example.test/covers/poster.jpg');
    assert.equal(typeof strategies.ScraperEngine, 'function');
});
