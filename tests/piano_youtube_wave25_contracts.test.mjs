import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

test('Piano-Auto-Player web/youtube_piano.js: deps, diagnostics, session, Spotify route, transcription & bot-challenge retry', async (t) => {
    const prevDoc = globalThis.document;
    const prevWin = globalThis.window;
    const prevFetch = globalThis.fetch;
    const prevLS = globalThis.localStorage;
    const prevPrompt = globalThis.prompt;

    const els = new Map();
    const handlers = new Map();
    const ids = [
        'youtubeAccessMode', 'youtubeQualityMode', 'youtubeEngineMode', 'mediaRouteMode', 'pianoLayout',
        'alternateSourceQuery', 'alternateSourceBtn', 'alternateSourceMessage', 'alternateSourceResults',
        'youtubeRetryActions', 'runDiagnosticsBtn', 'openSessionModalBtn', 'youtubeDiagOutput',
        'youtubeSessionState', 'clearSessionBtn', 'hifiConfidenceCard', 'hifiConfidenceHeadline',
        'hifiConfidenceMeta', 'hifiConfidenceBars', 'hifiConfidenceDetails',
    ];
    for (const id of ids) {
        const el = makeMiniEl(id.includes('Btn') ? 'button' : 'div', id);
        el.replaceChildren = function (...n) { this.children = n; };
        el.append = function (...n) { n.forEach((x) => this.appendChild(x)); };
        const hmap = {};
        handlers.set(id, hmap);
        const origAdd = el.addEventListener.bind(el);
        el.addEventListener = (type, fn) => { (hmap[type] ||= []).push(fn); origAdd(type, fn); };
        els.set(id, el);
    }
    els.get('youtubeAccessMode').value = 'auto';
    els.get('youtubeQualityMode').value = 'rhythm_accurate';
    els.get('youtubeEngineMode').value = 'auto_hifi';
    els.get('mediaRouteMode').value = 'fallback';
    els.get('pianoLayout').value = '61';
    const disclosure = makeMiniEl('details');
    disclosure.open = false;

    const lsMap = new Map([['piano_youtube_session', 'SID=legacy']]);
    const openedUrls = [];
    let botChallenge = false;
    let sessionCookies = 0;

    globalThis.localStorage = {
        getItem: (k) => (lsMap.has(k) ? lsMap.get(k) : null),
        setItem: (k, v) => lsMap.set(k, String(v)),
        removeItem: (k) => lsMap.delete(k),
    };
    globalThis.prompt = () => 'SAPISID=abc; SID=xyz';
    globalThis.window = { open: (u) => openedUrls.push(u) };
    globalThis.document = {
        getElementById: (id) => els.get(id) || null,
        querySelector: (sel) => (sel === '.alternate-source-disclosure' ? disclosure : null),
        createElement: (tag) => {
            const el = makeMiniEl(tag);
            el.append = function (...n) { n.forEach((x) => this.appendChild(x)); };
            return el;
        },
    };
    globalThis.fetch = async (url, opts = {}) => {
        const u = String(url);
        const json = async (data) => ({ ok: true, status: 200, json: async () => data, text: async () => JSON.stringify(data) });
        if (u.startsWith('/api/youtube/dependencies')) {
            return json({ ready: true, yt_dlp_version: '2026.12', js_runtime_name: 'node', js_runtime_version: '22', po_provider: true, po_provider_name: 'bgutil', po_provider_version: '1.0', alternate_search: { ready: true }, hifi_ready: true, hifi_version: '0.2', hifi_device: 'cuda' });
        }
        if (u.startsWith('/api/youtube/diagnostics')) {
            return json({
                dependencies: { yt_dlp_version: '2026.12', js_runtime_name: 'node', hifi_ready: true },
                profiles: { chrome: [{ profile: 'Default', name: 'Main', is_signed_in: true, user_name: 'Drift', db_status: 'ok' }], edge: [] },
                session: { total_cookies: 4, has_account_cookies: true, account_cookie_names: ['SID'] },
            });
        }
        if (u.startsWith('/api/youtube/session/clear')) {
            sessionCookies = 0;
            return json({ ok: true });
        }
        if (u.startsWith('/api/youtube/session') && opts.method === 'POST') {
            sessionCookies = 5;
            return json({ session: { total_cookies: 5, has_account_cookies: true } });
        }
        if (u.startsWith('/api/youtube/session')) {
            return json({ session: { total_cookies: sessionCookies, has_account_cookies: sessionCookies > 0 } });
        }
        if (u.startsWith('/api/media/resolve')) {
            if (u.includes('spotify.com')) {
                return json({ kind: 'spotify', title: 'Moonlight Sonata', artist: 'Beethoven', query: 'Moonlight Sonata Beethoven', direct_audio: false });
            }
            return json({ kind: 'youtube', title: 'Clair de Lune', query: 'Clair de Lune', direct_audio: true });
        }
        if (u.startsWith('/api/alternate-sources')) {
            return json({
                results: [
                    { title: 'Moonlight Sonata Piano', url: 'https://archive.org/details/moonlight', host: 'Archive.org', confidence: 'exact', score: 9.0, snippet: 'Solo piano' },
                ],
            });
        }
        if (u === '/api/youtube') {
            const body = JSON.parse(opts.body || '{}');
            if (botChallenge && String(body.url).includes('youtube.com')) {
                return { ok: false, status: 400, json: async () => ({ error: 'Sign in to confirm you are not a bot' }), text: async () => JSON.stringify({ error: 'Sign in to confirm you are not a bot' }) };
            }
            return json({ id: 'job-1', status: 'complete', result: { title: 'Clair de Lune', sheet: 'a b c', youtube_access_method: 'session', transcription_engine: 'hifi', hifi_agreement_f1: 0.92, hifi_model_agreements: 14, hifi_source_space_layout: '88' } });
        }
        if (u.startsWith('/api/youtube/status')) {
            return json({ id: 'job-1', status: 'complete', result: { title: 'Done', sheet: 'a' } });
        }
        return json({});
    };

    t.after(() => {
        globalThis.document = prevDoc;
        globalThis.window = prevWin;
        globalThis.fetch = prevFetch;
        globalThis.localStorage = prevLS;
        globalThis.prompt = prevPrompt;
    });

    const { setupYoutubePiano } = await import('../tools/Piano-Auto-Player/web/youtube_piano.js');
    const form = makeMiniEl('form');
    const input = makeMiniEl('input');
    const message = makeMiniEl('div');
    const button = makeMiniEl('button');
    const loadedSongs = [];

    const apiCtrl = setupYoutubePiano({
        form, input, message, button, searchInput: makeMiniEl('input'),
        onSong: async (res, meta) => { loadedSongs.push([res, meta]); },
    });
    await new Promise((r) => setImmediate(r));
    assert.match(message.textContent, /Ready · live media transcription/);
    assert.equal(lsMap.has('piano_youtube_session'), false); // legacy cookie migrated

    // Empty input guard
    input.value = '';
    await apiCtrl.transcribe('');
    assert.match(message.textContent, /Paste a YouTube/);

    // Diagnostics button
    await handlers.get('runDiagnosticsBtn').click[0]();
    assert.match(els.get('youtubeDiagOutput').textContent, /Browser Profiles/);
    assert.match(els.get('youtubeDiagOutput').textContent, /Account keys: SID/);

    // Direct transcription success + rich status formatting
    await apiCtrl.transcribe('https://www.youtube.com/watch?v=abc123');
    assert.equal(loadedSongs.length, 1);
    assert.match(message.textContent, /model agreement 92\.0%/);

    // Spotify URL resolves and auto-discovers + transcribes exact public alternate
    await apiCtrl.transcribe('https://open.spotify.com/track/xyz');
    assert.equal(loadedSongs.length, 2);
    assert.equal(disclosure.open, true);

    // Bot challenge in live mode renders auth retry buttons (Import + Chrome/Edge/Firefox)
    els.get('mediaRouteMode').value = 'live';
    botChallenge = true;
    await apiCtrl.transcribe('https://www.youtube.com/watch?v=bot123');
    assert.ok(els.get('youtubeRetryActions').children.length >= 4);

    // Bot challenge in fallback mode auto-discovers and transcribes the public alternate
    els.get('mediaRouteMode').value = 'fallback';
    await apiCtrl.transcribe('https://www.youtube.com/watch?v=bot456');
    assert.equal(loadedSongs.length, 3);
    botChallenge = false;

    // Clear session button
    await handlers.get('clearSessionBtn').click[0]();
    assert.match(message.textContent, /cleared/i);
});
