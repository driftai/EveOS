import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

// Set up minimal DOM before importing sheet_progress.js so boot() + setup() run cleanly too.
const head = makeMiniEl('head');
const body = makeMiniEl('body');
const textarea = makeMiniEl('textarea', 'sheetInput', {
    value: '[abc] d-e | {fg}\n\nh',
    scrollTop: 0, scrollLeft: 0, offsetHeight: 340,
});
textarea.setAttribute('placeholder', 'Paste sheet...');
body.appendChild(textarea);

const winListeners = Object.create(null);
const rafCallbacks = [];
let mutationCb = null;

globalThis.ResizeObserver = class { observe() {} };
globalThis.MutationObserver = class { constructor(cb) { mutationCb = cb; } observe() {} };
globalThis.requestAnimationFrame = (fn) => { rafCallbacks.push(fn); return rafCallbacks.length; };
globalThis.document = {
    readyState: 'complete',
    head,
    body,
    getElementById: (id) => (id === 'sheetInput' ? textarea : body.querySelector('#' + id) || head.querySelector('#' + id)),
    createElement: (tag) => makeMiniEl(tag, '', { clientHeight: 200, scrollHeight: 480, scrollTop: 0, scrollLeft: 0, offsetHeight: 20 }),
    createTextNode: (text) => ({ nodeType: 3, textContent: text }),
    addEventListener: () => {},
};
globalThis.window = {
    addEventListener: (t, fn) => { (winListeners[t] = winListeners[t] || []).push(fn); },
    dispatchEvent: (ev) => { for (const fn of winListeners[ev.type] || []) fn(ev); return true; },
};

const mod = await import('../tools/Piano-Auto-Player/web/sheet_progress.js');

function flushRaf() {
    let guard = 0;
    while (rafCallbacks.length && guard < 20) {
        rafCallbacks.shift()();
        guard += 1;
    }
}

test('buildSheetEventRanges parses expressive and grid profiles accurately', () => {
    const expr = mod.buildSheetEventRanges('  [abc] [d e] {fg} -- || h  ', 'expressive');
    assert.equal(expr[0].kind, 'chord');
    assert.equal(expr[0].index, 1);
    assert.ok(expr.some((e) => e.kind === 'fast'));
    assert.ok(expr.some((e) => e.kind === 'pause' && e.value === '-'));
    assert.ok(expr.some((e) => e.kind === 'pause' && e.value === '|'));
    assert.equal(expr.at(-1).kind, 'note');

    const grid = mod.buildSheetEventRanges('[ab] {cd} -_| e', 'grid');
    assert.equal(grid[0].kind, 'chord');
    assert.ok(grid.some((e) => e.kind === 'fast'));
    assert.ok(grid.some((e) => e.kind === 'pause' && e.value === '_'));
    assert.equal(grid.at(-1).kind, 'note');
    assert.deepEqual(mod.buildSheetEventRanges('[ab] c', 'roblox_grid'), mod.buildSheetEventRanges('[ab] c', 'letter_grid'));
});

test('buildSheetProgressPreview matches runtimeTotal profile and paginates dense sheets', () => {
    const sample = 'a b c d e f';
    const gridTotal = mod.buildSheetEventRanges(sample, 'grid').length;
    const matched = mod.buildSheetProgressPreview(sample, 'expressive', 3, gridTotal, 100);
    assert.equal(matched.mapped, true);
    assert.equal(matched.profile, 'grid');
    assert.equal(matched.index, 3);
    assert.ok(matched.currentStart >= 0 && matched.currentEnd > matched.currentStart);
    assert.equal(matched.events.length, gridTotal);

    const longSheet = Array.from({ length: 220 }, (_, i) => (i % 2 === 0 ? 'a' : 'b')).join(' ');
    const longTotal = mod.buildSheetEventRanges(longSheet, 'grid').length;
    const paged = mod.buildSheetProgressPreview(longSheet, 'grid', 150, longTotal, 120);
    assert.equal(paged.mapped, true);
    assert.ok(paged.text.length <= 120);
    assert.ok(paged.events.length > 0 && paged.events.length <= 160);

    const unmapped = mod.buildSheetProgressPreview('a b', 'unknown_profile', 1, 999, 80);
    assert.equal(unmapped.mapped, false);
    assert.equal(unmapped.profile, 'expressive');
    assert.deepEqual(unmapped.events, []);
});

test('setup(textarea) renders highlights, tracks status/seek/rebuild/scroll events, and handles empty placeholder', () => {
    flushRaf();
    assert.ok(head.querySelector('#sheetProgressStyles'));
    assert.equal(textarea.dataset.sheetProgressReady, '1');
    const wrapper = body.querySelector('.sheet-progress-editor');
    const layer = wrapper.querySelector('.sheet-progress-layer');
    assert.ok(layer);
    assert.ok(layer.querySelectorAll('.sheet-progress-event').length > 0);

    // Status playing highlights current & played spans
    globalThis.window.dispatchEvent({
        type: 'piano:sheet-progress-status',
        detail: { status: 'playing', current_index: 3, timing_profile: 'expressive', total_events: 9 },
    });
    flushRaf();
    const cur = layer.querySelector('[data-event-index="3"]');
    assert.ok(cur && cur.classList.contains('current'));
    assert.ok(layer.querySelector('[data-event-index="1"]').classList.contains('played'));

    // Seek event moves highlight
    globalThis.window.dispatchEvent({ type: 'piano:sheet-progress-seek', detail: { index: 2 } });
    flushRaf();
    assert.ok(layer.querySelector('[data-event-index="2"]').classList.contains('current'));

    // Idle with resume_index keeps resume highlight; complete scrolls to bottom
    globalThis.window.dispatchEvent({ type: 'piano:sheet-progress-status', detail: { status: 'idle', resume_index: 4 } });
    flushRaf();
    assert.ok(layer.querySelector('[data-event-index="4"]').classList.contains('current'));

    globalThis.window.dispatchEvent({ type: 'piano:sheet-progress-status', detail: { status: 'complete' } });
    flushRaf();
    assert.equal(textarea.scrollTop, 280);

    // Bidirectional scroll sync, profile mutation observer, rebuild, and empty input placeholder
    textarea.scrollTop = 55;
    textarea.scrollLeft = 12;
    textarea.dispatch('scroll');
    assert.equal(layer.scrollTop, 55);
    assert.equal(layer.scrollLeft, 12);

    layer.scrollTop = 90;
    layer.dispatch('scroll');
    assert.equal(textarea.scrollTop, 90);

    textarea.dataset.timingProfile = 'grid';
    mutationCb?.([{ type: 'attributes', attributeName: 'data-timing-profile' }]);
    globalThis.window.dispatchEvent({ type: 'piano:sheet-rebuild' });
    flushRaf();

    textarea.value = '';
    textarea.dispatch('input');
    flushRaf();
    assert.equal(layer.classList.contains('empty'), true);
    assert.equal(layer.textContent, 'Paste sheet...');
});
