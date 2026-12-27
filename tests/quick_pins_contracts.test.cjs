'use strict';
// Quick Pins store, context and dock-visibility contracts in an isolated realm.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const plain = (value) => JSON.parse(JSON.stringify(value));
const FILES = ['core.base', 'core.store', 'core.context', 'core.actions', 'core',
    'main.presentation', 'main.collection', 'main'];

function realm(pins = []) {
    const events = [];
    const win = {
        EveQuickPins: {},
        eveState: {
            config: { activeWorkspace: 'main' },
            links: [{ id: 'link-1', title: 'Live Link', url: 'https://live.test', workspace: 'main', category: 'Books' }],
            quickPins: pins
        },
        setTimeout: () => 0,
        clearTimeout() {},
        addEventListener() {},
        dispatchEvent(event) { events.push(event); }
    };
    win.window = win;
    const ctx = vm.createContext({
        console, window: win, renderDashboard() {}, saveData() {},
        CustomEvent: class { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } }
    });
    FILES.forEach((name) => {
        const abs = path.join(ROOT, 'js/modules/features/quick-pins/quick-pins.' + name + '.js');
        vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
    });
    return { qp: win.EveQuickPins, events };
}

test('target context rejects missing and non-object pins', () => {
    const { qp } = realm();
    assert.equal(qp.getTargetContext(null), null);
    assert.equal(qp.getTargetContext('pin-1'), null);
});

test('store writes return the stored pins and announce only real changes', () => {
    const { qp, events } = realm();
    const pin = { id: 'p1', targetType: 'bookmark', targetId: 'link-1', scopeType: 'tab', order: 0 };
    const stored = qp._core.writeStore([pin]);
    assert.equal(stored.length, 1);
    assert.equal(stored[0].targetId, 'link-1');
    qp._core.writeStore([pin]);
    qp._core.writeStore([]);
    const updates = events.filter((event) => event.type === 'eve:quick-pins-updated');
    assert.deepEqual(plain(updates.map((event) => event.detail.count)), [1, 0]);
    assert.equal(updates[0].detail.source, 'quick-pins-store');
});

test('removePin returns the remaining pins', () => {
    const { qp } = realm([
        { id: 'p1', targetType: 'bookmark', targetId: 'link-1', scopeType: 'tab', order: 0 },
        { id: 'p2', targetType: 'card', targetId: qpCard('main', 'Books'), scopeType: 'tab', order: 1 }
    ]);
    const remaining = qp.removePin('p1');
    assert.ok(Array.isArray(remaining));
    assert.deepEqual(plain(remaining.map((pin) => pin.id)), ['p2']);
});

function qpCard(workspace, category) {
    return realm().qp.buildCardTargetId(workspace, category);
}

test('card-scoped card pins show only on their own card', () => {
    const target = qpCard('main', 'Books');
    const { qp } = realm([{ id: 'c1', targetType: 'card', targetId: target, scopeType: 'card', order: 0 }]);
    const ids = (focusCategory) => qp.getActiveDockPins({ activeWorkspace: 'main', focusCategory })
        .map((pin) => pin.id);
    assert.deepEqual(plain(ids('Books')), ['c1']);
    assert.deepEqual(plain(ids('Movies')), []);
});
