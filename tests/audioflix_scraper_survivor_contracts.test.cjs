const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const AF_DIR = 'js/modules/features/audioflix';
const SC_DIR = 'js/modules/features/scraper';

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('audioflix codec cache, playlist-import modes, info modal, and ready guards behave cleanly', async () => {
    let fetchCalls = 0;
    const decodedBuf = { duration: 10, length: 48000, numberOfChannels: 1, sampleRate: 48000, getChannelData: () => new Float32Array(48000) };
    const ctx = vm.createContext({
        window: {},
        Float32Array,
        Int16Array,
        Uint8Array,
        DataView,
        ArrayBuffer,
        fetch: async () => {
            fetchCalls += 1;
            return { ok: true, arrayBuffer: async () => new ArrayBuffer(16) };
        },
        console: { warn() {}, log() {}, error() {} },
    });

    // Audio codec: caches decoded buffer and ignores second load due to ns.ready guard.
    loadFile(ctx, `${AF_DIR}/audioflix.audio.codec.js`);
    const codec = ctx.window.EveAudioflixAudioCodec;
    assert.equal(codec.ready, true);
    const fakeCtx = () => ({ decodeAudioData: async () => decodedBuf });
    const b1 = await codec.getDecodedBuffer('https://a.test/1.mp3', fakeCtx);
    const b2 = await codec.getDecodedBuffer('https://a.test/1.mp3', fakeCtx);
    assert.equal(b1, decodedBuf);
    assert.equal(b2, decodedBuf);
    assert.equal(fetchCalls, 1);
    const sentinel = codec.getDecodedBuffer;
    loadFile(ctx, `${AF_DIR}/audioflix.audio.codec.js`);
    assert.equal(ctx.window.EveAudioflixAudioCodec.getDecodedBuffer, sentinel);

    // Playlist import UI renders all 4 modes cleanly.
    loadFile(ctx, `${AF_DIR}/audioflix.ui.playlist-import.js`);
    const pi = ctx.window.EveAudioflixPlaylistImportUi;
    assert.equal(pi.ready, true);
    const esc = (s) => String(s || '');
    assert.match(pi.render({ mode: 'youtube', esc, state: { musicPlaylists: [{ provider: 'youtube' }] } }), /Sync All Playlists/);
    assert.match(pi.render({ mode: 'wpl', esc, values: { wplUrl: 'C:/a.wpl' } }), /Import WPL Playlist/);
    assert.match(pi.render({ mode: 'spotify', esc, values: { spotifyStatus: 'Ready' } }), /Import Spotify Playlist/);
    assert.match(pi.render({ mode: 'instagram', esc, values: { instagramGroup: 'Reels' } }), /Import Video Collection/);

    // Info modal attaches ready=true and renders group assignment checklist.
    loadFile(ctx, `${AF_DIR}/audioflix.ui.modal.js`);
    assert.equal(ctx.window.EveAudioflixUiModal.ready, true);
    const modal = ctx.window.EveAudioflixUiModal.create({
        esc,
        state: () => ({ music: [{ id: 'm1' }], soundboard: [] }),
        groupsOf: () => ['Focus'],
        allGroups: () => ['Focus', 'Chill'],
        localizeFormOpen: () => ({ open: false }),
        deleteConfirmId: () => '',
        closeSvg: 'X',
        internalViewButton: () => '',
        uiLoc: { renderSongLocalizations: () => '' },
        uiClass: { renderSongSection: () => '' },
        renderLocalizeForm: () => '',
    });
    const assignHtml = modal.renderGroupAssign({ id: 'm1', title: 'Track' }, 'music');
    assert.match(assignHtml, /data-af-group="Focus" checked/);
    assert.match(assignHtml, /data-af-group="Chill"/);

    // Instagram ready guards prevent re-initialization on second load.
    ctx.window.EveAudioflixInstagramUrl = { ready: true, marker: 1 };
    loadFile(ctx, `${AF_DIR}/audioflix.audio.url.instagram.js`);
    assert.equal(ctx.window.EveAudioflixInstagramUrl.marker, 1);
    ctx.window.EveAudioflixInstagramPlaylistsUi = { ready: true, marker: 2 };
    loadFile(ctx, `${AF_DIR}/audioflix.playlists.instagram.ui.js`);
    assert.equal(ctx.window.EveAudioflixInstagramPlaylistsUi.marker, 2);
});

test('scraper search-coordinator, cw-sync, cpm-utils, cpt-tester, and cors-proxy-tester enforce delegation and checks', async () => {
    const updated = [];
    const wikiReloads = [];
    const registered = [];
    const logs = [];
    const windowObj = {
        location: { hostname: 'localhost', protocol: 'file:' },
        SearchCoordinatorCache: { isEffectivelyCached: (d, q) => d === 'wiki.test' && q === 'hit' },
        SearchCoordinatorManaged: {
            searchManagedWikipedia: async (_e, q) => [{ q, src: 'wiki' }],
            searchManagedFandom: async (_d, q) => [{ q, src: 'fandom' }],
        },
        SearchManager: {
            _fetchLiveWikipediaEntryData: async (title) => (title === 'Live' ? { title } : null),
        },
        WikiManager: { wikiEntries: [{ title: 'Live' }], reloadWikiStatus: async (title) => wikiReloads.push(title) },
        ModuleRegistry: { register: (name) => registered.push(name) },
        CPTCommon: {
            constructProxyUrl: (target, base) => `${base}${encodeURIComponent(target)}`,
            fetchWithTimeout: async (url) => ({
                ok: true,
                status: 200,
                text: async () => (url.includes('captcha')
                    ? `<html><title>google</title>unusual traffic ${'x'.repeat(1100)}</html>`
                    : `<html><title>google</title>search ${'x'.repeat(1100)}</html>`),
            }),
        },
        CPTManager: { testGoogleAccessForProxies: async (p) => p.map((u) => ({ url: u, accessible: true })) },
    };
    const ctx = vm.createContext({
        window: windowObj,
        SearchCoordinator: (windowObj.SearchCoordinator = {}),
        document: { readyState: 'complete' },
        SearchCoordinatorCache: windowObj.SearchCoordinatorCache,
        SearchCoordinatorManaged: windowObj.SearchCoordinatorManaged,
        SearchManager: windowObj.SearchManager,
        WikiManager: windowObj.WikiManager,
        ModuleRegistry: windowObj.ModuleRegistry,
        CPTCommon: windowObj.CPTCommon,
        CPTManager: windowObj.CPTManager,
        fetch: windowObj.CPTCommon.fetchWithTimeout,
        performance: { now: () => 100 },
        Date,
        AbortController,
        setTimeout,
        clearTimeout,
        console: { log: (...a) => logs.push(a.join(' ')), warn() {}, error() {} },
    });

    loadFile(ctx, `${SC_DIR}/features/search-manager/search-coordinator.js`);
    loadFile(ctx, `${SC_DIR}/storage/cache-wikipedia-components/cw-sync.js`);
    loadFile(ctx, `${SC_DIR}/utils/cors-proxy/components/cpm-utils.js`);
    loadFile(ctx, `${SC_DIR}/utils/cors-proxy-tester-components/cpt-tester.js`);
    loadFile(ctx, `${SC_DIR}/utils/cors-proxy/cors-proxy-tester.js`);

    // SearchCoordinator delegation
    const sc = ctx.window.SearchCoordinator;
    assert.equal(sc.isEffectivelyCached('wiki.test', 'hit'), true);
    assert.equal((await sc._searchManagedWikipedia([], 'berserk', {}))[0].src, 'wiki');
    assert.equal((await sc._searchManagedFandom([], 'naruto', {}))[0].src, 'fandom');

    // CWSync live fetch + WikiManager fallback
    assert.equal(typeof ctx.window.CWSync.updateAllWikiEntries, 'function');
    const count = await ctx.window.CWSync.updateAllWikiEntries(async (t, d) => updated.push([t, d]));
    assert.equal(count, 1);
    assert.equal(updated[0][0], 'Live');
    ctx.window.SearchManager = null;
    ctx.SearchManager = null;
    ctx.window.WikiManager.wikiEntries = [{ title: 'Fallback' }];
    const count2 = await ctx.window.CWSync.updateAllWikiEntries(async () => {});
    assert.equal(count2, 1);
    assert.deepEqual(wikiReloads, ['Fallback']);

    // CPMUtils file:// one-time log guard + localhost detection
    const u = ctx.window.CPMUtils;
    u.checkLocalDevMode();
    assert.equal(u.isFileProtocol(), true);
    assert.equal(u.isLocalDevMode(), true);
    assert.equal(ctx.window._cpmFileProtocolLogged, true);
    const logsAfterFirst = logs.length;
    u.checkLocalDevMode();
    assert.equal(logs.length, logsAfterFirst); // file:// banner logged only once

    // CPTTester + CORSProxyTester facade registration & deprecated _constructProxyUrl
    assert.equal(typeof ctx.window.CPTTester.testGoogleAccess, 'function');
    const gOk = await ctx.window.CPTTester.testGoogleAccess('https://good.proxy/?url=');
    assert.equal(gOk.accessible, true);
    const gCap = await ctx.window.CPTTester.testGoogleAccess('https://captcha.proxy/?url=');
    assert.equal(gCap.captchaDetected, true);
    assert.ok(registered.includes('CORSProxyTester'));
    assert.equal(ctx.window.CORSProxyTester._constructProxyUrl('https://a.test', 'https://p/?u='), 'https://p/?u=https%3A%2F%2Fa.test');
    const gList = await ctx.window.CORSProxyTester.testGoogleAccessForProxies(['https://good.proxy/']);
    assert.equal(gList[0].accessible, true);
});
