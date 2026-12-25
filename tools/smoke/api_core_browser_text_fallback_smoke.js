const { createApiCoreContext, makeResponse } = require('./helpers/api-core-fixture.cjs');

function assert(condition, message) {
    if (!condition) {
        console.error('ASSERT_FAILED:', message);
        process.exit(1);
    }
}

const fetchCalls = [];
const targetUrl = 'https://comick.dev/comic/01-kingdom';
const camofoxUrl = 'http://127.0.0.1:3038/api/camofox?format=json&url=' + encodeURIComponent(targetUrl);
const blockedHtml = '<html><title>Just a moment...</title><body>Performing security verification</body></html>';
const snapshotText = 'Kingdom\nTags\nShow less\nWar/s\nChina\nWorld Building\nReferrers\nraw';

async function fetchStub(url, options = {}) {
    fetchCalls.push({ url, options });

    if (url === 'http://127.0.0.1:8765/api/status') return makeResponse(false, {}, 404);
    if (url === 'http://127.0.0.1:3037/api/status') return makeResponse(false, {}, 404);
    if (url === 'http://127.0.0.1:3038/api/status') return makeResponse(true, { status: 'ok', service: 'camofox-bridge' });
    if (url === 'http://127.0.0.1:3039/api/status') return makeResponse(false, {}, 404);

    if (url === targetUrl) {
        return makeResponse(true, blockedHtml);
    }

    if (url === 'https://api.codetabs.com/v1/proxy/?quest=' + encodeURIComponent(targetUrl)) {
        return makeResponse(true, blockedHtml);
    }

    if (url === 'https://api.allorigins.win/raw?url=' + encodeURIComponent(targetUrl)) {
        return makeResponse(true, blockedHtml);
    }

    if (url === camofoxUrl) {
        return makeResponse(true, {
            metadata: { source: 'Camofox' },
            snapshot: snapshotText
        });
    }

    throw new Error('Unexpected fetch: ' + url);
}

const context = createApiCoreContext(fetchStub);

(async () => {
    const Core = context.window.EveOS.API.Core;
    const text = await Core.fetchTextWithFallback(targetUrl, {}, 'ComicK Page failed');

    assert(text === snapshotText, 'Browser text fallback must preserve the entire Camofox snapshot for blocked pages');
    assert(fetchCalls.some((call) => call.url === camofoxUrl), 'Browser text fallback should reach Camofox for blocked ComicK pages');

    console.log('API_CORE_BROWSER_TEXT_FALLBACK_SMOKE_OK');
})();
