const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const AF_DIR = 'js/modules/features/audioflix';

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('audioflix.state.schema normalizes identities, policies, lossless music items, and deduped bindings', () => {
    const ctx = vm.createContext({ window: {}, Date, Math });
    loadFile(ctx, `${AF_DIR}/audioflix.state.schema.js`);
    const s = ctx.window.EveAudioflixStateSchema;
    assert.equal(s.ready, true);

    assert.equal(s.text('  hi  ', 'fb'), 'hi');
    assert.equal(s.text('', 'fb'), 'fb');
    assert.equal(s.normalizeVolume(1.8), 1);
    assert.equal(s.normalizeVolume(-0.2), 0);
    assert.equal(s.normalizeVolume('bad', 0.6), 0.6);

    const trackRef = s.spotifyRef('https://open.spotify.com/intl-en/track/4cOdK2wGLETKBW3PvgPWqT?si=1');
    assert.equal(trackRef.type, 'track');
    assert.equal(trackRef.uri, 'spotify:track:4cOdK2wGLETKBW3PvgPWqT');
    const epRef = s.spotifyRef('spotify:episode:7abc123XYZ');
    assert.equal(epRef.type, 'episode');
    assert.equal(s.spotifyRef('https://example.com/song.mp3'), null);

    const idTrack = s.mediaIdentity({ url: 'https://open.spotify.com/track/abc123' });
    assert.equal(idTrack.sourceProvider, 'spotify');
    assert.equal(idTrack.sourcePlayable, true);
    assert.equal(s.identityKey({ url: 'https://open.spotify.com/track/abc123' }), 'spotify:track:abc123');

    const idLocalOnly = s.mediaIdentity({ sourceProvider: 'spotify', sourceMediaType: 'local', sourceMediaId: 'loc1' });
    assert.equal(idLocalOnly.sourcePlayable, false);
    assert.equal(idLocalOnly.sourceAvailability, 'metadata-only');
    assert.equal(s.isRetained({ title: 'No url or id' }), false);
    assert.equal(s.isRetained({ sourceProvider: 'spotify', sourceMediaId: 'loc1' }), true);

    const helpers = s.create({ text: s.text, normalizeVolume: s.normalizeVolume, id: s.id });
    const gPol = helpers.cleanPlaybackPolicy({ spotifyMethod: 'electron', outputMode: 'custom', outputId: 'dev1', outputLabel: 'DAC', priority: 5000 }, { global: true });
    assert.equal(gPol.spotifyMethod, 'embed');
    assert.equal(gPol.priority, 1000);
    assert.equal(gPol.outputId, 'dev1');
    const pPol = helpers.cleanPlaybackPolicy({ sourcePreference: 'original' }, { partial: true });
    assert.deepEqual({ ...pPol }, { sourcePreference: 'original' });

    const scopePols = helpers.cleanScopePolicies({ 'WorkSpace::Card': { spotifyMethod: 'managed' }, '': { priority: 1 } });
    assert.equal(scopePols['workspace::card'].spotifyMethod, 'managed');

    // Episode must NOT leak into legacy spotifyTrackId; music boundedItems stays lossless while soundboard caps to max.
    const epItem = helpers.cleanItem({ sourceProvider: 'spotify', sourceUri: 'spotify:episode:EP99', classifiers: ['Talk', 'Talk'], duration: 120 }, 'music');
    assert.equal(epItem.spotifyTrackId, '');
    assert.deepEqual([...epItem.classifiers], ['Talk']);
    assert.equal(helpers.boundedItems([{ url: 'a' }, { url: 'b' }, { url: 'c' }], 'sound', 2).length, 2);
    assert.equal(helpers.boundedItems([{ url: 'a' }, { url: 'b' }, { url: 'c' }], 'music', 2).length, 3);

    const bindings = helpers.boundedBindings([
        { audioId: 'm1', audioType: 'music', scopeType: 'card', workspaceId: 'Main', categoryName: 'Chill' },
        { audioId: 'm1', audioType: 'music', scopeType: 'card', workspaceId: 'main', categoryName: 'chill' },
        { audioId: '', audioType: 'music' },
    ], 10);
    assert.equal(bindings.length, 1);
    assert.equal(helpers.cleanPort({ path: 'C:/Music' }).nickname, 'Unnamed Port');
});

test('audioflix.transport formats times, persists durations, renders controls, and syncs playback state', async () => {
    const updates = [];
    const windowObj = {
        EveAudioflixState: {
            normalizeVolume: (v, fb = 1) => Math.max(0, Math.min(1, Number(v ?? fb))),
            ensure: () => ({ music: [{ id: 'm1', duration: 0 }] }),
            updateItem: (t, id, patch) => updates.push({ t, id, patch }),
        },
        EveAudioflixFsPorts: { fileUrlForPath: async (p) => `file://${p}` },
        EveAudioflixAudioSource: { needsResolution: () => true },
        EveAudioflixNative: { resolveUrl: async () => ({ duration: 245 }) },
    };
    class FakeAudio {
        set src(_v) { queueMicrotask(() => { this.duration = 95; this.onloadedmetadata?.(); }); }
        removeAttribute() {}
        load() {}
    }
    const ctx = vm.createContext({ window: windowObj, Audio: FakeAudio, setTimeout, clearTimeout });
    loadFile(ctx, `${AF_DIR}/audioflix.transport.js`);
    const tr = ctx.window.EveAudioflixTransport;

    assert.equal(tr.formatTime(0), '0:00');
    assert.equal(tr.formatTime(65), '1:05');
    assert.equal(tr.formatTime(3661), '1:01:01');
    assert.equal(tr.spotifyProviderOwned(), false);

    const localItem = { id: 'm1', type: 'music', localPath: '/a.mp3', duration: 0 };
    assert.equal(await tr.probeItem(localItem, 'music'), 95);
    assert.equal(updates.length, 1);
    const resolvedItem = { id: 'm2', type: 'music', url: 'https://provider.test/track/1', duration: 0 };
    assert.equal(await tr.probeItem(resolvedItem, 'music', { resolveProvider: true }), 245);
    windowObj.EveAudioflixAudioSource.needsResolution = () => false;
    const directHttp = { id: 'm3', type: 'music', url: 'https://cdn.test/direct.mp3', duration: 0 };
    assert.equal(await tr.probeItem(directHttp, 'music'), 95);
    const dataItem = { id: 'm4', type: 'music', url: 'data:audio/wav;base64,AA==', duration: 0 };
    assert.equal(await tr.probeItem(dataItem, 'music'), 95);

    const html = tr.render({ id: 'm1', title: 'Song', volume: 0.75, duration: 95 }, 'music');
    assert.match(html, /data-af-transport-id="m1"/);
    assert.match(html, /1:35/);
    assert.match(html, /75%/);

    const curLabel = { textContent: '0:00' };
    const durLabel = { textContent: '--:--' };
    const slider = {
        dataset: { afId: 'm1' },
        max: '95',
        value: '30',
        disabled: true,
        style: { props: {}, setProperty(k, v) { this.props[k] = v; }, removeProperty(k) { delete this.props[k]; } },
        closest: () => ({ querySelector: () => curLabel }),
        hasAttribute: () => false,
        removeAttribute() {},
    };
    tr.preview(slider);
    assert.equal(slider.dataset.afSeeking, 'true');
    assert.equal(curLabel.textContent, '0:30');
    tr.finishSeek(slider);
    assert.equal(slider.dataset.afSeeking, undefined);

    const card = { toggled: [], classList: { toggle(c, f) { card.toggled.push([c, f]); } } };
    const transportEl = {
        dataset: { afTransportId: 'm1', afDuration: '95' },
        closest: () => card,
        querySelector: (sel) => (sel === '.audioflix-seek-slider' ? slider : sel === '.audioflix-time-current' ? curLabel : durLabel),
    };
    const root = { querySelectorAll: (sel) => (sel === '[data-af-transport-id]' ? [transportEl] : []) };
    tr.sync(root, { item: { id: 'm1', type: 'music', duration: 95 }, currentTime: 45, duration: 95 });
    assert.equal(slider.disabled, false);
    assert.equal(curLabel.textContent, '0:45');
    assert.equal(durLabel.textContent, '1:35');
    assert.deepEqual(card.toggled, [['is-current', true]]);
});

test('audioflix.soundlab.midi binds MIDI inputs, maps CC weights, debounces updates, and handles disable/restore', async () => {
    const state = { midiEnabled: true, midiInputId: 'in1', prompts: [{ id: 'p1', cc: 7, weight: 0.5 }] };
    const stateUpdates = [];
    const dispatched = [];
    let steerCalls = 0;
    let pendingTimer = null;
    const input1 = { id: 'in1', name: 'LaunchControl', manufacturer: 'Novation', state: 'connected', onmidimessage: null };
    const windowObj = {
        EveAudioflixSoundLabState: {
            ensure: () => state,
            update: (patch, reason) => { Object.assign(state, patch); stateUpdates.push({ patch, reason }); },
        },
        EveAudioflixSoundLabEngine: { queueSteering: () => { steerCalls += 1; } },
        dispatchEvent: (ev) => dispatched.push(ev),
        setTimeout: (fn) => { pendingTimer = fn; return 1; },
        clearTimeout: () => { pendingTimer = null; },
    };
    const ctx = vm.createContext({
        window: windowObj,
        navigator: { requestMIDIAccess: async () => ({ inputs: new Map([['in1', input1]]) }) },
        CustomEvent: function CustomEvent(type, init) { this.type = type; this.detail = init?.detail; },
    });
    loadFile(ctx, `${AF_DIR}/audioflix.soundlab.midi.js`);
    const midi = ctx.window.EveAudioflixSoundLabMidi;

    const snapshots = [];
    const unsub = midi.subscribe((st) => snapshots.push(st));
    assert.equal(await midi.restore(), true);
    assert.equal(typeof input1.onmidimessage, 'function');
    assert.equal(midi.getStatus().inputs[0].name, 'LaunchControl');

    // CC 7 value 127 -> weight 2.0; non-CC (0x90 note-on) ignored.
    input1.onmidimessage({ data: [0x90, 7, 100] });
    assert.equal(pendingTimer, null);
    input1.onmidimessage({ data: [0xb0, 7, 127] });
    assert.equal(typeof pendingTimer, 'function');
    pendingTimer();
    assert.equal(state.prompts[0].weight, 2);
    assert.equal(steerCalls, 1);
    assert.equal(dispatched[0].detail.promptId, 'p1');

    assert.equal(await midi.selectInput('in1'), true);
    assert.equal(await midi.setEnabled(false), false);
    assert.equal(input1.onmidimessage, null);
    assert.ok(snapshots.length >= 2);
    assert.ok(stateUpdates.length >= 3);
    unsub();
});

test('audioflix.paths ranks local candidates: folder files, shortcuts and their targets, groups, then localPath', () => {
    const ctx = vm.createContext({ window: {}, URL, decodeURIComponent });
    loadFile(ctx, `${AF_DIR}/audioflix.paths.js`);
    const p = ctx.window.EveAudioflixPaths;
    const item = {
        localPath: 'C:/Music/fallback.mp3',
        localizations: [
            { source: 'manual', path: 'D:/other/manual.mp3' },
            { source: 'group:g1', path: 'E:/groups/song.mp3' },
            { source: 'folder:f1', kind: 'shortcut', path: 'C:/Links/song.lnk', linkOf: 'F:/real/song.mp3' },
            { source: 'folder:f1', path: '"C:/Music/song.mp3"' },
            { source: 'folder:f2', path: 'https://cdn.example.com/song.mp3' },
            { source: 'group:g2', path: 'c:/music/SONG.mp3' }
        ]
    };
    assert.deepEqual([...p.localCandidates(item)], [
        'C:/Music/song.mp3', 'C:/Links/song.lnk', 'F:/real/song.mp3', 'E:/groups/song.mp3', 'D:/other/manual.mp3', 'C:/Music/fallback.mp3'
    ]);
    assert.deepEqual([...p.localCandidates({ localPath: 'C:/a.mp3' })], ['C:/a.mp3']);
});
