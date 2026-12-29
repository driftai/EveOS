'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const IG_FILE = path.resolve(__dirname, '../js/modules/features/audioflix/audioflix.audio.url.instagram.js');

function loadInstagram(overrides = {}) {
    const winListeners = Object.create(null);
    const statuses = [];
    const playbackErrors = [];
    let progressCount = 0;
    const host = makeMiniEl('div', '', { className: 'audioflix-provider-frame' });
    const cache = new Map();
    const shapes = new Map();
    let resolveResult = null;
    const forgotten = [];

    const ctx = {
        console: { log() {}, warn() {}, error() {} },
        Map, Set, Array, Object, String, Number, Math, JSON, Error, Promise,
        setTimeout: (fn) => { fn(); return 1; },
        clearTimeout() {},
        setInterval: (fn) => { ctx._intervals.push(fn); return ctx._intervals.length; },
        clearInterval() {},
        _intervals: [],
        addEventListener: (t, fn) => { (winListeners[t] = winListeners[t] || []).push(fn); },
        removeEventListener: (t, fn) => { if (winListeners[t]) winListeners[t] = winListeners[t].filter((x) => x !== fn); },
        document: {
            createElement: (tag) => {
                const node = makeMiniEl(tag);
                if (tag === 'video') {
                    node.load = () => {};
                    node.play = async () => { node.paused = false; };
                    node.pause = () => { node.paused = true; };
                    node.paused = true;
                    node.currentTime = 0;
                    node.duration = 25;
                }
                return node;
            },
            createTextNode: (t) => ({ nodeType: 3, textContent: t }),
        },
        EveAudioflixInstagramPlaylists: {
            parseUrls: (u) => (String(u || '').includes('instagram.com/reel/') ? ['https://www.instagram.com/reel/ABC123/'] : []),
        },
        EveAudioflixNative: {
            resolveInstagramVideo: async () => resolveResult,
            getProxyUrl: (u) => `http://127.0.0.1:8765/api/proxy?url=${encodeURIComponent(u)}`,
        },
        EveAudioflixInstagramCache: {
            shape: (u) => shapes.get(u) || null,
            rememberShape: (u, w, h) => shapes.set(u, { width: w, height: h }),
            remember: (u, res) => cache.set(u, res),
            recall: (u) => cache.get(u) || null,
            forget: (u) => { forgotten.push(u); cache.delete(u); },
        },
        ...overrides,
    };
    ctx.window = ctx;
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(IG_FILE, 'utf8'), ctx, { filename: IG_FILE });
    const view = { active: null, playback: { paused: true, currentTime: 0, duration: 0 } };
    const ctrl = ctx.EveAudioflixInstagramPlayback.create({
        ensureStage: () => host,
        setStageStatus: (msg, isErr) => statuses.push([msg, !!isErr]),
        emitPlayback: (msg, isErr) => playbackErrors.push([msg, !!isErr]),
        emitProgress: () => { progressCount += 1; },
        view,
    });
    return {
        ns: ctx.EveAudioflixInstagramPlayback,
        ctrl, ctx, host, view, statuses, playbackErrors, winListeners, shapes, cache, forgotten,
        setResolveResult: (r) => { resolveResult = r; },
        getProgressCount: () => progressCount,
    };
}

test('EveAudioflixInstagramPlayback covers direct video, offline cache fallback, focus/embed inspector, MEASURE sizing, and ratios', async () => {
    const env = loadInstagram();
    const { ns, ctrl, host, view, winListeners } = env;
    const item = { url: 'https://www.instagram.com/reel/ABC123/', title: 'Cool Reel', volume: 0.8 };

    assert.equal(ns.canonical(item.url), 'https://www.instagram.com/reel/ABC123/');
    assert.equal(ns.embedUrl(item.url), 'https://www.instagram.com/reel/ABC123/embed/?utm_source=ig_embed');
    await assert.rejects(() => ctrl.playInstagram({ url: 'https://example.com/nope' }), /valid Instagram/);

    // 1. Live direct video playback
    env.setResolveResult({ ok: true, videoUrl: 'https://cdn.ig/video.mp4', duration: 30 });
    await ctrl.playInstagram(item);
    const video = host.querySelector('video.audioflix-instagram-video');
    assert.ok(video);
    assert.match(video.src, /api\/proxy/);
    video.dispatch('loadedmetadata');
    assert.deepEqual(env.shapes.get(ns.canonical(item.url)), { width: 640, height: 360 });
    env.ctx._intervals.at(-1)();
    assert.equal(view.playback.duration, 25);
    view.active.player.setCurrentTime(5);
    view.active.player.setVolume(0.4);
    assert.equal(video.currentTime, 5);
    assert.equal(video.volume, 0.4);

    // 2. Fallback to focus embed when resolver offline and cached URL expires
    env.setResolveResult(null);
    env.shapes.clear();
    await ctrl.playInstagram(item);
    assert.equal(env.forgotten.length, 1);
    const frame = host.querySelector('iframe.audioflix-instagram-embed');
    assert.ok(frame);
    const stage = host.querySelector('.audioflix-instagram-focus-stage');
    // MEASURE postMessage sizes stage and learns height
    for (const fn of winListeners.message || []) {
        fn({ source: frame.contentWindow, data: JSON.stringify({ type: 'MEASURE', details: { height: 772 } }) });
    }
    assert.equal(stage.style.height, '500px');
    assert.equal(stage.style.width, '100%');
    await view.active.player.pause();
    assert.equal(frame.src, 'about:blank');
    await view.active.player.play();
    assert.equal(view.playback.paused, false);

    // 3. Open Reel inspector -> switch modes (embed, direct error, focus), manual ratio buttons, and close
    host.querySelector('[data-reel-open]').click();
    await new Promise((r) => setTimeout(r, 10));
    host.querySelector('[data-reel-mode="embed"]').click();
    assert.ok(host.querySelector('iframe.audioflix-instagram-embed'));
    host.querySelector('[data-reel-mode="direct"]').click();
    await new Promise((r) => setTimeout(r, 10));
    assert.ok(env.playbackErrors.some(([m]) => /Direct Video needs/i.test(m)));

    host.querySelector('[data-reel-mode="focus"]').click();
    host.querySelector('[data-reel-ratio="wide"]').click();
    assert.equal(host.querySelector('.audioflix-instagram-focus-stage').style.aspectRatio, '16 / 9');
    host.querySelector('[data-reel-close]').click();
    await new Promise((r) => setTimeout(r, 10));
    assert.ok(host.querySelector('[data-reel-open]'));
});
