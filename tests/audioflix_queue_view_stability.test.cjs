'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
// The early page owner runs before the internal controller. Do not also
// enqueue a no-op re-evaluation from the later feature manifest.
const queuePath = 'js/modules/features/audioflix/audioflix.audio.internal.queue.js';
const controllerPath = 'js/modules/features/audioflix/audioflix.audio.internal.js';
const html = fs.readFileSync(path.join(ROOT, 'EveOS.html'), 'utf8');
const declaredScripts = [...html.matchAll(/<script\b[^>]*\bsrc="([^"]+)"/g)]
    .map(match => match[1].split('?')[0]);
assert.equal(declaredScripts.filter(file => file === queuePath).length, 1);
assert.ok(declaredScripts.indexOf(controllerPath) > declaredScripts.indexOf(queuePath));
const manifestWindow = {};
const manifestParts = declaredScripts.filter(file => file.startsWith('js/config/manifest/scripts.parts/'));
assert.ok(manifestParts.includes('js/config/manifest/scripts.parts/03-feature-modules.js'));
for (const part of manifestParts) {
    vm.runInNewContext(fs.readFileSync(path.join(ROOT, part), 'utf8'), { window: manifestWindow });
}
assert.ok(manifestWindow.EveModuleManifestScriptChunks.every(chunk =>
    chunk.every(src => src.split('?')[0] !== queuePath)),
    'the early Queue View owner must not be enqueued again by the registered manifest parts');


const source = fs.readFileSync(
    path.join(ROOT, 'js/modules/features/audioflix/audioflix.queue.completion.js'),
    'utf8'
);
const internalSource = fs.readFileSync(
    path.join(ROOT, 'js/modules/features/audioflix/audioflix.audio.internal.js'),
    'utf8'
);

let renders = 0;
let repeatOne = false;
let renderedButton = null;
const window = {
    EveAudioflixQueueCompletion: {},
    EveAudioflixInternalPlayer: {
        createController() {
            return {
                setQueue(entries, currentIndex) {
                    renders += 1;
                    renderedButton = Object.freeze({
                        render: renders,
                        index: Number(currentIndex) || 0,
                        ids: (Array.isArray(entries) ? entries : []).map((entry) => String(entry?.id ?? ''))
                    });
                }
            };
        }
    },
    EveAudioflix: {
        queueConnection: {
            snapshot: () => ({ repeatOne })
        }
    }
};

vm.runInNewContext(source, { window, console, Promise }, {
    filename: 'audioflix.queue.completion.js'
});

assert.equal(window.EveAudioflixInternalPlayer.__eveStableQueueViewInstalled, true,
    'queue stability hook must install before URL playback creates its controller');

const controller = window.EveAudioflixInternalPlayer.createController({});
const alphaBeta = [{ id: 'a', title: 'Alpha' }, { id: 'b', title: 'Beta' }];
controller.setQueue(alphaBeta, 0);
assert.equal(renders, 1, 'first queue render passes through');
const firstButton = renderedButton;

controller.setQueue(alphaBeta, 0);
controller.setQueue(alphaBeta.map(entry => ({ ...entry })), 0);
assert.equal(renders, 1, 'semantic no-op syncs preserve the existing queue row DOM');
assert.strictEqual(renderedButton, firstButton,
    'semantic no-op syncs must preserve the exact rendered queue button/node identity');

controller.setQueue(alphaBeta, 1);
assert.equal(renders, 2, 'current-index changes still render');
assert.notStrictEqual(renderedButton, firstButton,
    'a real current-index change may replace queue rows');

repeatOne = true;
controller.setQueue(alphaBeta, 1);
assert.equal(renders, 3, 'repeat-one presentation changes still render');

controller.setQueue([{ id: 'a', title: 'Alpha' }, { id: 'b', title: 'Beta renamed' }], 1);
assert.equal(renders, 4, 'title changes still render');

controller.setQueue([{ id: 'b', title: 'Beta renamed' }, { id: 'a', title: 'Alpha' }], 1);
assert.equal(renders, 5, 'queue reorder still renders');

controller.setQueue([], 0);
assert.equal(renders, 6, 'leaving queue mode still renders');
controller.setQueue([], 0);
assert.equal(renders, 6, 'empty queue no-op sync stays stable');

const delegatedQueueJumpDispatches = internalSource.match(
    /action === 'queue-jump'\) options\.onJump\?\.\(Number\(button\.dataset\.queueIndex \|\| 0\)\)/g
) || [];
assert.equal(delegatedQueueJumpDispatches.length, 1,
    'one delegated queue-jump click must dispatch exactly one onJump call');
assert.match(internalSource, /stage\.addEventListener\('click'/,
    'queue-jump activation must remain delegated from the stable player stage');
const queueRendererSource = fs.readFileSync(path.join(ROOT, queuePath), 'utf8');
assert.match(internalSource, /EveAudioflixInternalQueue\.create\(ensureStage\)/,
    'the controller must use the early queue renderer');
const rendererWindow = {};
vm.runInNewContext(queueRendererSource, { window: rendererWindow });
const queueList = { innerHTML: '', childNodes: [] };
const button = { setAttribute() {}, toggleAttribute() {} };
const stage = { hidden: false, classList: { contains: () => false },
    querySelector: selector => selector === '.audioflix-provider-queue-list' ? queueList : button,
    querySelectorAll: () => [] };
rendererWindow.EveAudioflixInternalQueue.create(() => stage)
    .setQueue([{ id: 'a', title: 'Alpha' }, { id: 'b', title: 'Beta' }], 1);
assert.equal([...queueList.innerHTML.matchAll(/<button\b[^>]*data-url-player-action="queue-jump"/g)].length, 2,
    'two queue entries must render exactly two queue-jump buttons');
for (const index of [0, 1]) {
    assert.ok(queueList.innerHTML.includes(`<button type="button" data-url-player-action="queue-jump" data-queue-index="${index}">`),
        `Up Next row ${index} must remain an actionable queue-jump button`);
}

console.log('AUDIOFLIX_QUEUE_VIEW_STABILITY_OK renders=6 redundantSyncsSuppressed=true stableNode=true singleJumpDispatch=true');
