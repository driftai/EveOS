import test from 'node:test';
import assert from 'node:assert/strict';
import { installSyntheticAudioFixtureBridge } from '../tools/qualification/audioflix_library_synthetic_audio.mjs';

test('audioflix_library_synthetic_audio installs playback bridge, emits events, updates volume, and stops cleanly', async () => {
    const prevWindow = globalThis.window;
    const prevCustomEvent = globalThis.CustomEvent;
    const events = [];
    const audio = {};
    globalThis.CustomEvent = class FakeCustomEvent {
        constructor(type, init = {}) {
            this.type = type;
            this.detail = init.detail;
        }
    };
    globalThis.window = {
        EveAudioflixAudio: audio,
        dispatchEvent(ev) {
            events.push({ type: ev.type, detail: ev.detail });
            return true;
        },
    };
    try {
        installSyntheticAudioFixtureBridge();
        assert.equal(typeof globalThis.window.__installLibrarySyntheticAudio, 'function');
        globalThis.window.__installLibrarySyntheticAudio();

        // Initial idle state.
        assert.deepEqual(audio.getPlaybackState(), {
            item: null,
            paused: true,
            volume: 1,
            duration: 0,
            currentTime: 0,
            browserOnly: false,
        });

        // stopAll while idle emits nothing.
        assert.equal(await audio.stopAll(), true);
        assert.equal(events.length, 0);

        // playItem sets state, default volume, and emits playback + progress events.
        const track = { id: 'trk-1', title: 'Ambient Pulse' };
        assert.equal(await audio.playItem(track), true);
        assert.deepEqual(audio.getPlaybackState(), {
            item: track,
            paused: false,
            volume: 1,
            duration: 120,
            currentTime: 12,
            browserOnly: false,
        });
        assert.equal(events.length, 2);
        assert.equal(events[0].type, 'eve:audioflix-playback');
        assert.equal(events[0].detail.status, 'Playing Ambient Pulse');
        assert.equal(events[1].type, 'eve:audioflix-progress');
        assert.equal(events[1].detail.currentTime, 12);

        // updateItemVolume ignores non-matching id and updates matching id.
        audio.updateItemVolume('other-id', 0.25);
        assert.equal(audio.getPlaybackState().volume, 1);
        audio.updateItemVolume('trk-1', 0.4);
        assert.equal(audio.getPlaybackState().volume, 0.4);

        // stopItemLayers ignores non-matching id, stops matching id and emits Stopped.
        assert.equal(await audio.stopItemLayers('other-id'), true);
        assert.equal(audio.getPlaybackState().paused, false);
        assert.equal(await audio.stopItemLayers('trk-1'), true);
        assert.equal(audio.getPlaybackState().paused, true);
        assert.equal(audio.getPlaybackState().item, null);
        assert.equal(events.at(-2).detail.status, 'Stopped');
        assert.equal(events.at(-1).detail.paused, true);

        // playItem with explicit volume & fallback title, then stopAll stops and emits.
        await audio.playItem({ id: 42, volume: 0.65 });
        assert.equal(audio.getPlaybackState().volume, 0.65);
        assert.equal(events.at(-2).detail.status, 'Playing audio');
        await audio.stopAll();
        assert.equal(audio.getPlaybackState().paused, true);
        assert.equal(events.at(-2).detail.status, 'Stopped');

        // attachWaveform is a safe no-op.
        assert.equal(audio.attachWaveform(), undefined);
    } finally {
        if (prevWindow === undefined) delete globalThis.window;
        else globalThis.window = prevWindow;
        if (prevCustomEvent === undefined) delete globalThis.CustomEvent;
        else globalThis.CustomEvent = prevCustomEvent;
    }
});
