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
        window: {}, URL, AbortController, setTimeout, clearTimeout,
        console: { log() {}, info() {}, warn() {}, debug() {}, error() {} },
        fetch: async (url) => { calls.push(url); return respond(url); },
    };
    vm.createContext(context);
    for (const name of files) { const full = path.join(dir, name); vm.runInContext(fs.readFileSync(full, 'utf8'), context, { filename: full }); }
    return { strategies: context.window.EveOS.Autotitle.Strategies, parse: context.window.EveOS.Autotitle.HtmlParse,
        runtime: context.window.EveOS.Autotitle.RuntimeCore, calls };
}

function loadCore(respond) {
    const manifest = path.resolve(__dirname, '../js/config/manifest/scripts.parts/10-autotitle.js');
    const window = {};
    vm.runInNewContext(fs.readFileSync(manifest, 'utf8'), { window });
    const files = window.EveModuleManifestScriptChunks[0].map(url => url.split('?')[0]);
    const end = files.indexOf('js/modules/features/autotitle/autotitle-core.js');
    assert.ok(end > 0);
    return load(files.slice(0, end + 1).map(file => path.relative(dir, path.resolve(__dirname, '..', file))), respond);
}

test('Lightpanda cancellation affects only its caller and a completed lookup can be retried', async () => {
    let release;
    const { strategies, calls } = loadCore(() => new Promise(resolve => { release = title => resolve({
        ok: true, headers: { get: () => 'application/json' },
        json: async () => ({ metadata: { title }, usedRenderedExtraction: true }),
    }); }));
    const url = 'https://example.test/story?a=1&b=2';
    const owner = new AbortController();
    const cancelled = strategies.Lightpanda(url, owner.signal);
    const active = strategies.Lightpanda(url);
    owner.abort();
    release('  Rivers &amp; Roads  ');
    assert.equal(await cancelled, null);
    const story = await active;
    assert.equal(calls.length, 1);
    assert.equal(new URL(calls[0], url).searchParams.get('url'), url);
    assert.equal(story.title, 'Rivers & Roads');
    assert.equal(story.canonicalUrl, url);
    assert.equal(story.usedRenderedExtraction, true);
    const retry = strategies.Lightpanda(url);
    assert.equal(calls.length, 2);
    release('Just a moment...');
    const blocked = await retry;
    assert.equal(blocked.blocked, true);
    assert.equal(blocked.title, 'CLOUDFLARE_BLOCK');
});

test('MicroLink keeps cover art separate from icons and rejects tracking images', async () => {
    const image = 'https://example.test/cover.jpg';
    const meta = { title: 'Rivers and Roads', image: { url: image }, logo: { url: 'https://example.test/pixel.png' } };
    const { strategies } = loadCore(() => ({ ok: true, json: async () => ({ status: 'success', data: meta }) }));
    const first = await strategies.GoogleSearch('https://example.test/story');
    assert.equal(first.coverUrl, image);
    assert.equal(first.icon, null);
    meta.logo.url = 'https://example.test/favicon.ico';
    delete meta.image;
    const second = await strategies.GoogleSearch('https://example.test/story');
    assert.equal(second.icon, meta.logo.url);
    assert.equal(second.coverUrl, null);
});

test('cover recovery stops after a strong cover and respects a blocked browser', async () => {
    const { runtime, strategies } = loadCore(() => { throw Error('unexpected request'); });
    const tried = [];
    const ctx = {
        isBrowserHtmlMode: true, allowSlowCover: true, lightpandaAttempted: true, strats: strategies,
        primaryResult: { title: 'Saved title' }, needsCoverUpgrade: row => !row.coverUrl,
        shouldSkipBrowserProxyFallbacks: () => false, normalizeCamofoxResult: row => row,
        mergeAutotitleMetadata: (row, next) => ({ ...row, coverUrl: next.coverUrl }),
        hasStrongCoverResult: row => !!row.coverUrl,
        async runStrategy(fn) { tried.push(fn); return { coverUrl: 'https://example.test/cover.jpg' }; },
    };
    await runtime.runCoverRecoveryStrategies({ ...ctx, lightpandaBlocked: true });
    assert.deepEqual(tried, []);
    await runtime.runCoverRecoveryStrategies(ctx);
    assert.deepEqual(tried, [strategies.Camofox]);
    assert.deepEqual(ctx.primaryResult, { title: 'Saved title', coverUrl: 'https://example.test/cover.jpg' });
});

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
