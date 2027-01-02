'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function runScript(relPath, sandbox) {
    const absPath = path.join(ROOT, relPath);
    const code = fs.readFileSync(absPath, 'utf8');
    vm.runInNewContext(code, sandbox, { filename: absPath });
}

test('constellation-map.core.rewire.moves: enable, arm, drag, move, detach, parking, and summary', () => {
    const calls = { draw: 0, inspector: 0, toolbar: 0, reset: 0, refresh: [], toasts: [], moves: [], detached: [], graph: [] };
    const linkNode = { id: 'link_1', kind: 'link', x: 10, y: 20, vx: 3, vy: 4, data: { linkId: '1', workspaceId: 'main', categoryName: 'Work', folderId: 'f1' } };
    const linkNode2 = { id: 'link_2', kind: 'link', x: 15, y: 25, vx: 0, vy: 0, data: { linkId: '2', workspaceId: 'main', categoryName: 'Work', folderId: 'f1' } };
    const detachedLink = { id: 'det_1', kind: 'link', x: 50, y: 60, vx: 0, vy: 0, data: { detached: true, detachedEntryId: 'de1' } };
    const folderNode = { id: 'folder_1', kind: 'folder', x: 30, y: 40, vx: 0, vy: 0, data: { workspaceId: 'main', categoryName: 'Work', folderId: 'f1' } };
    const cardTarget = { id: 'card_2', kind: 'category', x: 100, y: 100, data: { workspaceId: 'main', categoryName: 'Art' } };
    const state = {
        nodes: [linkNode, linkNode2, detachedLink, folderNode, cardTarget],
        selected: linkNode,
        rewire: { enabled: false, dragging: false, sourceNodeId: '', sourceNodeIds: [], targetNodeId: '', validTargetIds: [], hint: '' }
    };
    let grouped = [linkNode];
    let nearest = { node: cardTarget, spec: { workspaceId: 'main', categoryName: 'Art', folderId: 'f2', targetParentId: 'f2', targetNodeId: 'card_2', label: 'Drop on Art' } };
    let noop = false;
    let folderApi = {
        moveLinksToFolderTarget: (...args) => { calls.moves.push(['links', ...args]); return true; },
        moveFolder: (...args) => { calls.moves.push(['folder', ...args]); return true; },
        transferFolderToCategory: (...args) => { calls.moves.push(['transfer', ...args]); return true; }
    };
    const rewire = {
        state,
        text: (v, d = '') => (v == null || String(v).trim() === '' ? d : String(v)),
        detached: {
            restoreDetachedEntry: (id, spec) => { calls.detached.push(['restore', id, spec]); return { selectionId: 'restored_' + id, message: 'Restored.' }; },
            attachLiveLinksToEntry: (id, ids, fid) => { calls.detached.push(['attachLinks', id, ids, fid]); return { selectionId: 'attached_' + id, message: 'Attached links.' }; },
            attachLiveFolderToEntry: (id, ws, cat, fid, pid) => { calls.detached.push(['attachFolder', id, ws, cat, fid, pid]); return { selectionId: 'attached_f_' + id, message: 'Attached folder.' }; },
            parkFolderSubtree: (ws, cat, fid) => ({ id: 'park_f', kind: 'folder', folder: { rootId: fid } }),
            parkLink: (lnk) => ({ id: 'park_l_' + lnk.id, kind: 'link' })
        },
        requestDraw: () => { calls.draw += 1; },
        renderInspector: () => { calls.inspector += 1; },
        renderToolbarState: () => { calls.toolbar += 1; },
        canRewireNode: (n) => Boolean(n && (n.kind === 'link' || n.kind === 'folder')),
        canDetachNodeToRoot: () => true,
        canDetachNodeToParking: (n) => Boolean(n && !n.data?.detached),
        getSourceNode: () => state.nodes.find((n) => n.id === state.rewire.sourceNodeId) || null,
        getSourceNodes: () => state.nodes.filter((n) => state.rewire.sourceNodeIds.includes(n.id)),
        getDetachHint: () => 'Default hint',
        computeValidTargetIds: () => ['card_2'],
        getTargetSpec: (_src, tgt) => (tgt ? nearest.spec : null),
        isNoopTarget: () => noop,
        buildSelectionIdFromMove: (src, spec) => 'moved_' + src.id + '_' + spec.categoryName,
        findNearestValidTarget: () => nearest,
        getLiveLinkByNode: (n) => ({ id: n.data.linkId, workspace: n.data.workspaceId, category: n.data.categoryName, folderId: n.data.folderId }),
        getFolderRecord: () => ({ id: 'f1', parentId: 'rootP' }),
        getFolderApi: () => folderApi,
        getGroupedSourceNodes: () => grouped,
        resetTransientRewireState: () => { calls.reset += 1; state.rewire.dragging = false; state.rewire.sourceNodeId = ''; state.rewire.sourceNodeIds = []; state.rewire.targetNodeId = ''; },
        refreshGraphAfterMove: (sel, opts) => calls.refresh.push([sel, opts]),
        showRewireToast: (msg) => calls.toasts.push(msg)
    };
    const windowObj = {
        EveConstellationMap: {
            _coreRewire: rewire,
            _graphDetached: {
                addDetachedFolderBranch: (e, pos) => calls.graph.push(['folder', e.id, pos]),
                addDetachedLinkNode: (e, pos) => calls.graph.push(['link', e.id, pos])
            }
        }
    };
    runScript('js/modules/features/constellation-map/constellation-map.core.rewire.moves.js', { window: windowObj, Number });

    assert.match(rewire.getRewireSummary(), /Chain Surgery is off/);
    assert.equal(rewire.setRewireEnabled(true), true);
    assert.equal(state.rewire.sourceNodeId, 'link_1');
    assert.match(rewire.getRewireSummary(), /Default hint/);

    // Multi-select arm + drag + update + disable restores original coords.
    grouped = [linkNode, linkNode2];
    assert.equal(rewire.beginRewireDrag(linkNode, { x: 12, y: 22 }), true);
    assert.equal(rewire.updateRewireDrag(100, 100, { x: 88, y: 99 }), true);
    assert.equal(state.rewire.targetNodeId, 'card_2');
    assert.match(rewire.getRewireSummary(), /Drop on Art/);
    assert.equal(rewire.setRewireEnabled(false), false);
    assert.equal(linkNode.x, 10);
    assert.equal(linkNode.y, 20);

    // Enable without selectable node sets idle hint.
    state.selected = null;
    assert.equal(rewire.setRewireEnabled(true), true);
    assert.match(rewire.getRewireSummary(), /Drag or click a bookmark/);

    // Drag commit on valid target for multi-links, plus snap-back on noop target.
    rewire.beginRewireDrag(linkNode, { x: 10, y: 20 });
    assert.equal(rewire.finishRewireDrag(100, 100), true);
    assert.equal(calls.moves[0][0], 'links');
    assert.deepEqual(calls.moves[0][1], ['1', '2']);
    assert.match(calls.toasts.at(-1), /Moved 2 bookmarks/);

    noop = true;
    rewire.beginRewireDrag(linkNode, { x: 10, y: 20 });
    rewire.updateRewireDrag(100, 100, { x: 77, y: 88 });
    assert.equal(rewire.finishRewireDrag(100, 100), false);
    assert.equal(linkNode.x, 10);
    assert.equal(rewire.finishRewireDrag(100, 100), false); // no armed source
    noop = false;

    // Detached restore & attach for links and folders + same-card vs cross-card folder moves.
    rewire.armNodeForRewire(detachedLink);
    assert.equal(rewire.commitArmedSourceToTarget({ workspaceId: 'main', categoryName: 'Work' }), true);
    assert.equal(calls.detached[0][0], 'restore');

    rewire.armNodeForRewire(linkNode);
    assert.equal(rewire.commitArmedSourceToTarget({ detachedEntryId: 'de1', folderId: 'df1' }, { silent: true }), true);
    assert.equal(calls.detached[1][0], 'attachLinks');

    rewire.armNodeForRewire(folderNode);
    assert.equal(rewire.commitArmedSourceToTarget({ detachedEntryId: 'de2', targetParentId: 'p2' }), true);
    assert.equal(calls.detached[2][0], 'attachFolder');

    rewire.armNodeForRewire(folderNode);
    assert.equal(rewire.commitArmedSourceToTarget({ workspaceId: 'main', categoryName: 'Work', targetParentId: 'p3' }), true);
    assert.equal(calls.moves.at(-1)[0], 'folder');

    rewire.armNodeForRewire(folderNode);
    assert.equal(rewire.commitArmedSourceToTarget({ workspaceId: 'other', categoryName: 'Music', targetParentId: '' }), true);
    assert.equal(calls.moves.at(-1)[0], 'transfer');

    // Detach to root (links & folder) and detach to parking (link & folder + already visible dedup).
    assert.equal(rewire.detachNodeToRoot(detachedLink), false);
    assert.equal(rewire.detachNodeToRoot(linkNode), true);
    assert.equal(rewire.detachNodeToRoot(folderNode), true);
    assert.equal(rewire.detachNodeToParking(folderNode), true);
    assert.equal(rewire.detachNodeToParking(linkNode), true);
    assert.deepEqual(calls.graph.map((g) => g[0]), ['folder', 'link']);
    state.nodes.push({ id: 'vis', data: { detachedEntryId: 'park_f' } });
    rewire.ensureDetachedParkingEntryVisible({ id: 'park_f', kind: 'folder' }, folderNode);
    assert.equal(calls.graph.length, 2);

    // Cancel rewire with disableMode.
    rewire.beginRewireDrag(linkNode, { x: 10, y: 20 });
    linkNode.x = 99;
    rewire.cancelRewire({ disableMode: true });
    assert.equal(linkNode.x, 10);
    assert.equal(state.rewire.enabled, false);
});

test('audioflix.soundlab.engine: config omission, routing, playback, chunks, backpressure, and recovery', async () => {
    const events = [];
    const nativeSent = [];
    const ops = { play: 0, pause: 0, stop: 0, reset: 0, stopStream: 0, captureStart: 0, captureStop: 0, driftSync: 0, driftStop: 0, steerQueue: [] };
    let suppressBrowser = true;
    let nativeEnabled = true;
    let captureActive = false;
    let sessionPlayFail = false;
    let sinkIds = [];
    let connCallbacks = null;
    let contCallbacks = null;

    class FakeGain {
        constructor() { this.gain = { value: 1, setTargetAtTime: (v) => { this.gain.value = v; } }; }
        connect() {}
    }
    class FakeAudioContext {
        constructor() { this.currentTime = 0; this.state = 'suspended'; this.destination = {}; }
        createGain() { return new FakeGain(); }
        createAnalyser() { return { fftSize: 0, smoothingTimeConstant: 0, connect() {} }; }
        createMediaStreamDestination() { return { stream: { id: 'rec-stream' } }; }
        async setSinkId(id) { sinkIds.push(id); }
        async resume() { this.state = 'running'; }
        async suspend() { this.state = 'suspended'; }
    }

    const fakeSession = {
        play: () => { if (sessionPlayFail) throw new Error('play failed'); ops.play += 1; },
        pause: () => { ops.pause += 1; },
        stop: () => { ops.stop += 1; },
        resetContext: () => { ops.reset += 1; }
    };
    const soundStateData = {
        masterVolume: 0.75,
        bufferSeconds: 4,
        effects: { reverb: 0.2 },
        modulation: {},
        continuity: { enabled: true },
        prompts: [{ text: '  synthwave  ', weight: 1.5 }, { text: '', weight: 1 }],
        config: {
            guidance: 4, temperature: 1.1, topK: 40, musicGenerationMode: 'QUALITY',
            muteBass: true, muteDrums: false, onlyBassAndDrums: false,
            bpm: 110, density: 0.6, brightness: 0.7, scale: 'C_MAJOR_A_MINOR', seed: 42,
            autoParams: { bpm: true, density: false, brightness: true }
        }
    };

    const windowObj = {
        AudioContext: FakeAudioContext,
        dispatchEvent: (ev) => events.push(ev),
        EveAudioflixSoundLabState: {
            ensure: () => soundStateData,
            update: (patch) => Object.assign(soundStateData, patch)
        },
        EveAudioflixState: { ensure: () => ({ preferredSinkId: 'sink-A', nativeBridgeEnabled: nativeEnabled }) },
        EveAudioflixSoundLabSdk: { getApiKey: () => 'k-123', setApiKey: (v) => Boolean(v), load: async () => ({}) },
        EveAudioflixSoundLabEffects: { create: () => ({ input: { connect() {} }, output: { connect() {} }, apply: () => true, metrics: () => ({ wet: 0.2 }) }) },
        EveAudioflixSoundLabPlayback: {
            create: () => ({
                start() {}, pause() {}, stop() {},
                enqueue: (buf) => (buf.drop ? 2 : 0),
                metrics: () => ({ queued: 1 }),
                timeline: () => ({ elapsedSeconds: 3, generatedSeconds: 5, bufferedSeconds: 2, running: true, jitterMs: 1, underruns: 0, lowWaterSeconds: 0.5 })
            })
        },
        EveAudioflixSoundLabNativeCapture: {
            create: () => ({
                isActive: () => captureActive,
                start: async () => { ops.captureStart += 1; },
                stop: async () => { ops.captureStop += 1; },
                getStats: () => ({ active: captureActive })
            })
        },
        EveAudioflixSoundLabModulation: { create: () => ({ start() {} }) },
        EveAudioflixSoundLabSteering: {
            create: (cfg) => ({
                apply: async () => { cfg.getPrompts(); cfg.getConfig(); },
                queue: (o) => ops.steerQueue.push(o),
                clear() {}, reset() {}
            })
        },
        EveAudioflixSoundLabDrift: {
            create: () => ({
                sync: () => { ops.driftSync += 1; },
                stop: () => { ops.driftStop += 1; },
                rebase: (c) => c
            })
        },
        EveAudioflixSoundLabContinuity: {
            create: (cfg) => {
                contCallbacks = cfg;
                return { markConnected() {}, setIntent() {}, onDisconnect() {}, cancel() {}, getState: () => ({ ok: true }) };
            }
        },
        EveAudioflixSoundLabConnection: {
            create: (cfg) => {
                connCallbacks = cfg;
                return {
                    connect: async () => { await cfg.configureSession(fakeSession); return fakeSession; },
                    getSession: () => fakeSession,
                    disconnect() {},
                    getState: () => ({ connected: true })
                };
            }
        },
        EveAudioflixSoundLabCodec: {
            pcm16ToAudioBuffer: (_ctx, data) => {
                if (data === 'bad') throw new Error('corrupt pcm');
                return { drop: data === 'drop' };
            },
            transformPcm16Base64: (data) => 'x:' + data
        },
        EveAudioflixNative: {
            shouldSuppressBrowserPlayback: () => suppressBrowser,
            stopStream: async () => { ops.stopStream += 1; },
            sendGeminiChunk: async (data) => { nativeSent.push(data); }
        }
    };

    runScript('js/modules/features/audioflix/audioflix.soundlab.engine.js', {
        window: windowObj, CustomEvent, Promise, Date, Number, Math, String, Object, Set
    });
    const eng = windowObj.EveAudioflixSoundLabEngine;
    assert.equal(eng.ready, true);
    assert.equal(eng.getApiKey(), 'k-123');
    assert.equal(eng.setApiKey('k-9'), true);
    assert.equal(eng.setMasterVolume(1.5), 1);

    // Auto parameters omitted, non-auto included, scale & seed preserved.
    const cfg = eng.buildMusicConfig();
    assert.equal('bpm' in cfg, false);
    assert.equal('brightness' in cfg, false);
    assert.equal(cfg.density, 0.6);
    assert.equal(cfg.scale, 'C_MAJOR_A_MINOR');
    assert.equal(cfg.seed, 42);

    const seen = [];
    const unsub = eng.subscribe((s) => seen.push(s.phase));
    let subCalls = 0;
    eng.subscribe(() => { subCalls += 1; if (subCalls > 1) throw new Error('ignore subscriber fail'); });
    assert.equal(eng.getTimeline().running, false);

    // Play initializes audio, routes sink, starts native capture, and plays live session.
    assert.equal(await eng.play(), true);
    assert.equal(ops.play, 1);
    assert.equal(ops.captureStart, 1);
    assert.equal(ops.driftSync, 1);
    assert.ok(sinkIds.length >= 1 && sinkIds.every((id) => id === 'sink-A'));
    assert.equal(eng.getRecordingStream().id, 'rec-stream');
    assert.ok(eng.getAnalyser());
    assert.ok(eng.getAudioContext());

    // applyOutputRoute updates suppression state when native changes.
    suppressBrowser = false;
    assert.equal(await eng.applyOutputRoute(), true);

    // applyScene transient + steer options.
    assert.equal(eng.applyScene(null), false);
    assert.equal(eng.applyScene({ effects: { reverb: 0.5 }, masterVolume: 0.4 }, { transient: true, steer: true }), true);
    assert.equal(ops.steerQueue.length, 1);
    assert.equal(eng.applyEffects({ reverb: 0.1 }), true);

    // Incoming filtered prompt, dropped chunk counter, native chunk backpressure, and decode error.
    connCallbacks.onMessage({
        filteredPrompt: { text: 'blocked', filteredReason: 'safety' },
        serverContent: { audioChunks: [{ data: 'drop' }, { data: 'ok1' }, { data: 'bad' }] }
    });
    assert.equal(eng.getStatus().filteredPrompt, 'blocked');
    assert.equal(eng.getStatus().droppedChunks, 2);
    assert.equal(eng.getStatus().phase, 'error');
    for (let i = 0; i < 15; i += 1) {
        connCallbacks.onMessage({ serverContent: { audioChunks: [{ data: 'c' + i }] } });
    }
    await new Promise((r) => setTimeout(r, 20));
    assert.ok(nativeSent.length > 0 && nativeSent.length <= 14);

    // Disconnect callback + continuity recovery path.
    connCallbacks.onClose({ message: 'socket closed' });
    assert.equal(eng.getStatus().connectionState, 'disconnected');
    await contCallbacks.recover();
    assert.equal(eng.getStatus().playing, true);

    // Pause, resetContext, stop, failed play error handling, and disconnect.
    await eng.pause();
    assert.equal(eng.getStatus().phase, 'paused');
    eng.resetContext();
    assert.equal(ops.reset, 1);
    await eng.stop();
    assert.equal(eng.getStatus().phase, 'ready');
    assert.equal(eng.getDiagnostics().connection.connected, true);
    assert.equal(eng.getTimeline().elapsedSeconds, 3);
    assert.equal(eng.rebaseDrift('shift'), 'shift');
    assert.ok(eng.getDrift());

    sessionPlayFail = true;
    await assert.rejects(() => eng.play(), /play failed/);
    assert.equal(eng.getStatus().phase, 'error');
    sessionPlayFail = false;

    await eng.disconnect();
    assert.equal(eng.getStatus().phase, 'idle');
    unsub();
    assert.ok(seen.length > 3 && events.length > 3);
});
