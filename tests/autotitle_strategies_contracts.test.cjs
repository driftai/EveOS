'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const AT_DIR = path.join(ROOT, 'js/modules/features/autotitle');

function makeHtmlDoc(spec = {}) {
    const bySel = spec.selectors || {};
    return {
        querySelector: (sel) => (bySel[sel] && bySel[sel][0]) || null,
        querySelectorAll: (sel) => bySel[sel] || []
    };
}

function el(attrs = {}, textContent = '') {
    return {
        textContent,
        getAttribute: (k) => (k in attrs ? attrs[k] : null)
    };
}

function makeSandbox(extra = {}) {
    const sandbox = {
        window: null,
        location: { protocol: 'http:' },
        console: { log() {}, info() {}, warn() {}, error() {} },
        URL,
        AbortController,
        DOMException,
        Promise,
        Error,
        Object,
        Array,
        Set,
        Map,
        Number,
        String,
        Boolean,
        Math,
        RegExp,
        encodeURIComponent,
        setTimeout,
        clearTimeout,
        ...extra
    };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    return sandbox;
}

function loadAt(sandbox, rel) {
    const full = path.join(AT_DIR, rel);
    vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
}

test('Autotitle UrlSlug extracts readable titles and ignores root or invalid URLs', () => {
    const sb = makeSandbox();
    loadAt(sb, 'strategies/url-slug.js');
    const slug = sb.EveOS.Autotitle.Strategies.UrlSlug;
    assert.deepEqual({ ...slug('https://example.com/articles/hello-world_guide.html') }, {
        title: 'Hello World Guide', icon: null, isFallback: true
    });
    assert.equal(slug('https://example.com/'), null);
    assert.equal(slug('not a url'), null);
});

test('Autotitle LinkMeta parses metadata payloads and fails closed on non-OK responses', async () => {
    let nextResp = {
        ok: true,
        json: async () => ({ title: '  Demo Page  ', favicon: 'https://a.test/f.ico', image: 'https://a.test/og.png', description: 'Desc' })
    };
    const sb = makeSandbox({ fetch: async () => nextResp });
    loadAt(sb, 'strategies/linkmeta.js');
    const fn = sb.EveOS.Autotitle.Strategies.LinkMeta;

    const ok = await fn('https://a.test/item');
    assert.deepEqual({ ...ok }, {
        title: 'Demo Page',
        icon: 'https://a.test/f.ico',
        coverUrl: 'https://a.test/og.png',
        description: 'Desc',
        source: 'LinkMeta'
    });

    nextResp = { ok: false, status: 503 };
    assert.equal(await fn('https://a.test/item'), null);
});

test('Autotitle MangaDexApi validates URL, races transports, resolves English alt title and cover', async () => {
    const mangaId = '12345678-1234-1234-1234-1234567890ab';
    const calls = [];
    const sb = makeSandbox({
        fetch: async (url) => {
            calls.push(url);
            if (url.startsWith('https://api.mangadex.org/')) return { ok: false, status: 403 };
            if (url.startsWith('http://127.0.0.1:8765/api/proxy')) {
                return {
                    ok: true,
                    json: async () => ({
                        data: {
                            attributes: {
                                title: { ja: 'JP Title' },
                                altTitles: [{ en: 'English Alt Title' }],
                                description: { 'en-us': 'Great series' }
                            },
                            relationships: [{ type: 'cover_art', attributes: { fileName: 'vol1.jpg' } }]
                        }
                    })
                };
            }
            throw new Error('proxy down');
        }
    });
    loadAt(sb, 'strategies/mangadex-api.js');
    const fn = sb.EveOS.Autotitle.Strategies.MangaDexApi;

    assert.equal(await fn('https://example.com/title/' + mangaId), null);
    const res = await fn(`https://mangadex.org/title/${mangaId}/demo-slug`);
    assert.equal(res.title, 'English Alt Title');
    assert.equal(res.description, 'Great series');
    assert.equal(res.coverUrl, `https://uploads.mangadex.org/covers/${mangaId}/vol1.jpg`);
    assert.equal(res.transport, 'local-proxy');
    assert.ok(calls.length >= 2);
});

test('Autotitle MangaFireHtml and GalleryPageHtml reject placeholder covers and select highest-scoring cover', async () => {
    const mfDoc = makeHtmlDoc({
        selectors: {
            'meta[property="og:title"]': [el({ content: 'Blade &amp; Crown' })],
            'meta[property="og:image"]': [el({ content: 'https://static.mfcdn.cc/no-cover.png' })],
            'meta[name="description"]': [el({ content: 'Action &lt;series&gt;' })],
            img: [
                el({ src: '/assets/logo.svg' }),
                el({ 'data-src': 'https://static.mfcdn.cc/cover/avif/series-1.avif' }),
                el({ srcset: 'https://static.mfcdn.cc/cover/123/_s100.jpg 1x' })
            ]
        }
    });
    const galDoc = makeHtmlDoc({
        selectors: {
            '#gn': [el({}, 'Sunset Anthology - ExampleGallery')],
            '#gd1 div': [el({ style: 'background: url("https://cdn.examplegallery.org/w/12/34/cover.webp") no-repeat' })],
            'meta[name="description"]': [el({ content: 'Gallery &quot;one&quot;' })]
        }
    });

    const sb = makeSandbox({
        DOMParser: class {
            parseFromString(html) { return html.includes('MF_DOC') ? mfDoc : galDoc; }
        }
    });
    sb.EveOS = {
        Autotitle: {
            HtmlParse: {
                fetchJsonViaXhr: async (proxyUrl) => ({
                    contents: proxyUrl.includes('mangafire')
                        ? '<!-- MF_DOC -->'
                        : '<!-- GAL_DOC --> https://cdn.examplegallery.org/w/12/34/cover.webp'
                })
            }
        }
    };
    loadAt(sb, 'strategies/mangafire-html.js');
    loadAt(sb, 'strategies/gallery-page-html.js');

    assert.equal(await sb.EveOS.Autotitle.Strategies.MangaFireHtml('https://example.com/manga/1'), null);
    const mf = await sb.EveOS.Autotitle.Strategies.MangaFireHtml('https://mangafire.to/manga/blade-crown.123');
    assert.equal(mf.title, 'Blade & Crown');
    assert.equal(mf.description, 'Action <series>');
    assert.equal(mf.coverUrl, 'https://static.mfcdn.cc/cover/avif/series-1.avif');

    assert.equal(await sb.EveOS.Autotitle.Strategies.GalleryPageHtml('https://examplegallery.org/other'), null);
    const gal = await sb.EveOS.Autotitle.Strategies.GalleryPageHtml('https://examplegallery.org/g/12345/abcdef1234/');
    assert.equal(gal.title, 'Sunset Anthology');
    assert.equal(gal.description, 'Gallery "one"');
    assert.equal(gal.coverUrl, 'https://cdn.examplegallery.org/w/12/34/cover.webp');
});

test('Autotitle cover scoring never prefers a site logo or icon over a real image', async () => {
    const mfDoc = makeHtmlDoc({
        selectors: {
            'meta[property="og:title"]': [el({ content: 'Logo Trap' })],
            img: [el({ src: 'https://static.mfcdn.cc/images/site-logo.webp' }), el({ src: 'https://example.org/a.jpg' })]
        }
    });
    const galDoc = makeHtmlDoc({
        selectors: {
            '#gn': [el({}, 'Logo Trap - ExampleGallery')],
            '#gd1 div': [el({ style: 'background: url("https://cdn.examplegallery.org/img/site-logo.webp")' })],
            'meta[property="og:image"]': [el({ content: 'https://cdn.examplegallery.org/galleries/12345/1t.jpg' })]
        }
    });
    const sb = makeSandbox({
        DOMParser: class { parseFromString(html) { return html.includes('MF_DOC') ? mfDoc : galDoc; } }
    });
    sb.EveOS = { Autotitle: { HtmlParse: {
        fetchJsonViaXhr: async (proxyUrl) => ({ contents: proxyUrl.includes('mangafire') ? '<!-- MF_DOC -->' : '<!-- GAL_DOC -->' })
    } } };
    loadAt(sb, 'strategies/mangafire-html.js');
    loadAt(sb, 'strategies/gallery-page-html.js');
    const mf = await sb.EveOS.Autotitle.Strategies.MangaFireHtml('https://mangafire.to/manga/logo-trap.1');
    assert.equal(mf.coverUrl, 'https://example.org/a.jpg');
    const gal = await sb.EveOS.Autotitle.Strategies.GalleryPageHtml('https://examplegallery.org/g/12345/abcdef1234/');
    assert.equal(gal.coverUrl, 'https://cdn.examplegallery.org/galleries/12345/1t.jpg');
});

test('Autotitle RuntimeCore helpers and shared fallbacks handle fastTitleOnly, upgrades, and Cloudflare blocks', async () => {
    const sb = makeSandbox();
    sb.EveOS = {
        Autotitle: {
            CoreUtils: {
                scoreCoverUrl: (u) => (u && u.includes('hq') ? 100 : (u ? 30 : -999)),
                normalizeAutotitleResult: (r) => (r && r.title && r.title !== 'CLOUDFLARE_BLOCK' ? { ...r } : null),
                isVideoOrContentSite: () => false,
                looksLikeGenericSiteName: (t) => t === 'Generic Site',
                mergeAutotitleMetadata: (p, c) => ({ ...(p || {}), ...(c || {}), title: p?.title || c?.title }),
                adoptAutotitleTitle: (p, c) => ({ ...(p || {}), ...c }),
                isClearlyBetterTitle: (c, p) => Boolean(c?.title && (!p?.title || c.title.length > p.title.length)),
                isWeakAutotitleResult: (r) => !r || !r.title || r.title === 'CLOUDFLARE_BLOCK' || Boolean(r.isFallback)
            }
        }
    };
    loadAt(sb, 'autotitle-core.helpers.js');
    loadAt(sb, 'autotitle-core.fallbacks.js');
    const rt = sb.EveOS.Autotitle.RuntimeCore;

    // 1. fastTitleOnly short-circuits as soon as AllOrigins returns a non-generic title.
    let corsCalled = false;
    const fastCtx = rt.createAutotitleContext('https://example.com/post/alpha', { fastTitleOnly: true }, {
        AllOrigins: async () => ({ title: 'Alpha Guide', coverUrl: '' }),
        CorsProxy: async () => { corsCalled = true; return { title: 'Longer Unused Title' }; }
    });
    const fastRes = await rt.runSharedFallbackStrategies(fastCtx);
    assert.equal(fastRes.title, 'Alpha Guide');
    assert.equal(corsCalled, false);
    const finalized = rt.finalizePrimaryResult(fastCtx);
    assert.equal(finalized.blocked, false);
    assert.equal(finalized.browserFallbackBlocked, false);

    // 2. Weak/blocked strategies fall through to Lightpanda/Camofox and preserve CLOUDFLARE_BLOCK metadata.
    const blockedCtx = rt.createAutotitleContext('https://example.com/protected', { allowSlowCover: true }, {
        AllOrigins: async () => ({ title: 'Generic Site' }),
        CorsProxy: async () => null,
        LinkMeta: async () => null,
        GoogleSearch: async () => null,
        ScraperEngine: async () => null,
        Lightpanda: async () => ({ title: 'CLOUDFLARE_BLOCK', blocked: true }),
        Camofox: async () => ({ title: 'CLOUDFLARE_BLOCK', blocked: true }),
        UrlSlug: () => ({ title: 'Protected', isFallback: true })
    });
    const blocked = await rt.runSharedFallbackStrategies(blockedCtx);
    assert.equal(blocked.title, 'CLOUDFLARE_BLOCK');
    assert.equal(blocked.lightpandaBlocked, true);
    assert.equal(blocked.camofoxBlocked, true);
    assert.equal(blocked.browserFallbackBlocked, true);

    const slugRes = rt.runUrlSlugFallback(blockedCtx);
    assert.equal(slugRes.title, 'Protected');
    assert.equal(slugRes.browserFallbackBlocked, true);

    // 3. Strategy runner retries when accept() rejects first attempt and stops once accepted.
    let tries = 0;
    const retryRes = await fastCtx.runStrategy(async () => {
        tries += 1;
        return tries === 1 ? { title: 'Weak' } : { title: 'Strong', coverUrl: 'hq.jpg' };
    }, 500, { attempts: 2, retryDelayMs: 5, accept: (r) => Boolean(r.coverUrl) });
    assert.equal(tries, 2);
    assert.equal(retryRes.title, 'Strong');
});

test('Autotitle CoreUtils sanitizes URLs, scores covers/icons, trims suffixes, and merges metadata', () => {
    const sb = makeSandbox();
    loadAt(sb, 'autotitle-utils.js');
    const u = sb.EveOS.Autotitle.CoreUtils;

    assert.equal(u.toTitleCaseSlug('my-great_story.html'), 'My Great Story');
    assert.equal(u.decodeHtmlEntities('A &amp; B &lt;C&gt; &#39;D&#39; &quot;E&quot;'), 'A & B <C> \'D\' "E"');
    assert.equal(u.sanitizeAssetUrlValue('url("https://cdn.test/img.webp")'), 'https://cdn.test/img.webp');
    assert.equal(u.normalizeComparableUrl('https://cdn.test/img.webp?w=100#top'), 'https://cdn.test/img.webp');

    const mdHints = u.getUrlHints('https://mangadex.org/title/12345678-1234-1234-1234-1234567890ab/blade-crown');
    assert.equal(mdHints.siteName, 'MangaDex');
    assert.equal(mdHints.titleFromSlug, 'Blade Crown');
    assert.match(mdHints.coverUrl, /og\.mangadex\.org\/og-image\/manga\//);

    assert.equal(u.isLikelyIconUrl('https://a.test/favicon.ico'), true);
    assert.equal(u.isRejectedIconUrl('file:///C:/a/favicon.ico'), true);
    assert.equal(u.isLikelyCoverUrl('https://uploads.mangadex.org/covers/1/v1.jpg'), true);
    assert.equal(u.isRejectedCoverUrl('https://cdn.test/no-cover.png'), true);
    assert.ok(u.scoreCoverUrl('https://uploads.mangadex.org/covers/1/v1.jpg') > u.scoreCoverUrl('https://a.test/favicon.ico'));
    assert.equal(
        u.pickBetterCoverUrl('https://a.test/thumb.jpg', 'https://uploads.mangadex.org/covers/1/v1.jpg', 'https://mangadex.org/title/1'),
        'https://uploads.mangadex.org/covers/1/v1.jpg'
    );

    assert.equal(u.looksLikeGenericSiteName('Example', 'https://www.example.com/articles/123'), true);
    assert.equal(u.looksLikeGenericSiteName('Real Article Title', 'https://www.example.com/articles/123'), false);
    assert.equal(u.isWeakAutotitleResult({ title: 'CLOUDFLARE_BLOCK' }, 'https://example.com/a'), true);
    assert.equal(u.isWeakAutotitleResult({ title: 'Great Guide', isFallback: false }, 'https://example.com/a'), false);
    assert.equal(u.isClearlyBetterTitle({ title: 'Detailed Guide to Systems' }, { title: 'Guide' }, 'https://example.com/a'), true);

    const adopted = u.adoptAutotitleTitle(
        { title: 'Old', icon: 'https://a.test/favicon.ico', description: 'Keep' },
        { title: 'Much Better Title', coverUrl: 'https://uploads.mangadex.org/covers/1/v1.jpg' },
        'https://mangadex.org/title/1'
    );
    assert.equal(adopted.title, 'Much Better Title');
    assert.equal(adopted.icon, 'https://a.test/favicon.ico');
    assert.equal(adopted.coverUrl, 'https://uploads.mangadex.org/covers/1/v1.jpg');
});
