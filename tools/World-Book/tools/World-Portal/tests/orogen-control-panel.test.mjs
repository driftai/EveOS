import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { wireControlPanel } from '../outer/orogen/js/control-panel.js';
import { detailFromSlider, detailWarningLevel, shouldSkipClimateForDetail } from '../outer/orogen/js/detail-scale.js';

test('detail warning bands and automatic climate cutoff keep their strict boundaries', () => {
    assert.equal(detailFromSlider(0), 5000);
    assert.equal(detailFromSlider(1000), 2560000);
    for (const [touch, orange, red] of [[false, 640000, 1280000], [true, 200000, 500000]]) {
        assert.equal(detailWarningLevel(orange, touch), '');
        assert.equal(detailWarningLevel(orange + 1, touch), 'orange');
        assert.equal(detailWarningLevel(red, touch), 'orange');
        assert.equal(detailWarningLevel(red + 1, touch), 'red');
    }
    assert.equal(shouldSkipClimateForDetail(300000), false);
    assert.equal(shouldSkipClimateForDetail(300001), true);
});

function fixture(test, width) {
    const classes = new Set();
    const handlers = new Map();
    const node = name => ({
        addEventListener(event, fn) { handlers.set(name + ':' + event, fn); },
        offsetHeight: 380,
        style: {},
        setPointerCapture() {},
        releasePointerCapture() {},
        classList: {
            add: value => classes.add(value),
            remove: value => classes.delete(value),
            contains: value => classes.has(value),
            toggle(value) {
                if (classes.delete(value)) return false;
                classes.add(value);
                return true;
            }
        }
    });
    const panel = node('panel'), toggle = node('toggle'), handle = node('handle');
    let frame;
    for (const [key, value] of Object.entries({
        window: { innerWidth: width },
        document: { getElementById: key => ({ sidebarToggle: toggle, ui: panel, sheetHandle: handle })[key] },
        getComputedStyle: () => ({ transform: panel.style.transform || 'none' }),
        DOMMatrix: class { constructor(transform) { this.m42 = Number.parseFloat(transform.slice(11)) || 0; } },
        requestAnimationFrame: fn => { frame = fn; return 1; },
        cancelAnimationFrame: () => { frame = undefined; }
    })) {
        const descriptor = Object.getOwnPropertyDescriptor(globalThis, key);
        Object.defineProperty(globalThis, key, { configurable: true, writable: true, value });
        test.after(() => descriptor ? Object.defineProperty(globalThis, key, descriptor) : delete globalThis[key]);
    }
    return {
        panel, toggle, classes, emit(key, event = {}) { handlers.get(key)({ preventDefault() {}, ...event }); },
        flush() { const callback = frame; frame = undefined; callback?.(); }
    };
}

test('Generate and Import each wire the shared panel once and keep separate entry points', () => {
    for (const [page, module] of [['index', 'main'], ['import', 'import-main']]) {
        const root = new URL('../outer/orogen/', import.meta.url);
        const html = readFileSync(new URL(page + '.html', root), 'utf8');
        const source = readFileSync(new URL('js/' + module + '.js', root), 'utf8');
        assert.ok(html.includes('src="js/' + module + '.js"'));
        const imported = source.match(/import\s*\{([^}]+)\}\s*from '\.\/control-panel\.js'/)?.[1];
        assert.ok(imported?.split(',').some(name => name.trim() === 'wireControlPanel'));
        assert.equal([...source.matchAll(/wireControlPanel\(\)/g)].length, 1);
    }
});

test('desktop toggle updates its label without mobile collapse', t => {
    const ui = fixture(t, 900);
    const collapseOnMobile = wireControlPanel();
    collapseOnMobile();
    assert.equal(ui.classes.has('collapsed'), false);
    ui.emit('toggle:click');
    assert.equal(ui.toggle.title, 'Show panel');
    assert.equal(ui.classes.has('collapsed'), true);
    ui.emit('toggle:click');
    assert.equal(ui.toggle.title, 'Collapse panel');
    assert.equal(ui.classes.has('collapsed'), false);
});

test('mobile sheet starts collapsed, handles tap and clears a cancelled drag', t => {
    const ui = fixture(t, 600);
    const collapseOnMobile = wireControlPanel();
    assert.equal(ui.classes.has('collapsed'), true);
    ui.emit('handle:click');
    assert.equal(ui.classes.has('collapsed'), false);
    ui.emit('handle:pointerdown', { pointerId: 1, clientY: 100 });
    ui.emit('handle:pointermove', { pointerId: 1, clientY: 150 });
    ui.flush();
    assert.equal(ui.panel.style.transform, 'translateY(50px)');
    ui.emit('handle:pointercancel', { pointerId: 1 });
    assert.equal(ui.panel.style.transform, '');
    assert.equal(ui.classes.has('dragging'), false);
    collapseOnMobile();
    assert.equal(ui.classes.has('collapsed'), true);
});
