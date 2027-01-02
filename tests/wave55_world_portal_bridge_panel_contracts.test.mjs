import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

import { createGeographyPanel } from '../tools/World-Book/tools/World-Portal/assets/js/ui/geography-panel.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

test('eveos-host-bridge accepts world-book context, persists to sessionStorage, notifies parent, and handles storage/JSON errors', () => {
  const absPath = path.join(ROOT, 'tools/World-Book/tools/World-Portal/assets/js/eveos-host-bridge.js');
  const code = fs.readFileSync(absPath, 'utf8');

  const store = new Map();
  let failSet = false;
  const posted = [];
  const dispatched = [];
  const listeners = {};
  const windowObj = {
    parent: { postMessage: (msg, origin) => posted.push({ msg, origin }) },
    addEventListener: (type, fn) => { listeners[type] = fn; },
    dispatchEvent: (ev) => dispatched.push(ev),
  };
  const sessionStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => {
      if (failSet) throw new Error('quota');
      store.set(k, String(v));
    },
  };
  const ctx = vm.createContext({
    window: windowObj,
    sessionStorage,
    CustomEvent,
    JSON,
    Object,
  });
  vm.runInContext(code, ctx, { filename: absPath });

  // Embedded iframe notifies parent ready
  assert.equal(posted.length, 1);
  assert.deepEqual(JSON.parse(JSON.stringify(posted[0])), { msg: { type: 'world-portal:ready' }, origin: '*' });
  assert.equal(windowObj.WorldPortalEveOS.getContext(), null);

  // Ignore invalid messages
  listeners.message({ data: null });
  listeners.message({ data: { type: 'other', context: {} } });
  listeners.message({ data: { type: 'world-book:context', context: 'not-object' } });
  assert.equal(dispatched.length, 0);

  // Valid context persists and dispatches CustomEvent
  listeners.message({ data: { type: 'world-book:context', context: { worldId: 'w-1', title: 'Atlas' } } });
  assert.equal(dispatched.length, 1);
  assert.equal(dispatched[0].type, 'worldportal:world-book-context');
  assert.deepEqual(JSON.parse(JSON.stringify(windowObj.WorldPortalEveOS.getContext())), { worldId: 'w-1', title: 'Atlas' });

  // Storage write error still dispatches event; malformed JSON returns null
  failSet = true;
  listeners.message({ data: { type: 'world-book:context', context: { worldId: 'w-2' } } });
  assert.equal(dispatched.length, 2);
  store.set('eveosWorldBookContext', '{bad-json');
  assert.equal(windowObj.WorldPortalEveOS.getContext(), null);
});

test('geography-panel renders countries, filters case-insensitively, handles Antarctica empty state, and clears', () => {
  const prevDoc = globalThis.document;
  const makeEl = (id = '') => {
    const el = {
      id,
      hidden: true,
      textContent: '',
      value: '',
      className: '',
      type: '',
      children: [],
      listeners: {},
      addEventListener(t, fn) { this.listeners[t] = fn; },
      appendChild(c) { this.children.push(c); },
      replaceChildren() { this.children = []; },
    };
    return el;
  };
  const els = {
    geographyPanel: makeEl('geographyPanel'),
    geographyTitle: makeEl('geographyTitle'),
    geographySummary: makeEl('geographySummary'),
    countrySearch: makeEl('countrySearch'),
    countryList: makeEl('countryList'),
    clearGeographySelection: makeEl('clearGeographySelection'),
  };
  globalThis.document = {
    getElementById: (id) => els[id],
    createElement: (tag) => makeEl(tag),
  };
  try {
    const selected = [];
    let cleared = 0;
    const panel = createGeographyPanel({
      onCountrySelect: (c) => selected.push(c.code),
      onClear: () => { cleared += 1; },
    });

    const countries = [
      { code: 'JP', name: 'Japan' },
      { code: 'BR', name: 'Brazil' },
    ];
    panel.show({ name: 'Earth' }, { name: 'Asia' }, countries);
    assert.equal(els.geographyPanel.hidden, false);
    assert.equal(els.countrySearch.hidden, false);
    assert.equal(els.countryList.children.length, 2);
    assert.match(els.geographyTitle.textContent, /Earth › Asia/);

    // Filter search input
    els.countrySearch.value = 'jap';
    els.countrySearch.listeners.input();
    assert.equal(els.countryList.children.length, 1);
    els.countryList.children[0].listeners.click();
    assert.deepEqual(selected, ['JP']);

    // Empty countries (Antarctica) hides search
    panel.show({ name: 'Earth' }, { name: 'Antarctica' }, []);
    assert.equal(els.countrySearch.hidden, true);
    assert.match(els.geographySummary.textContent, /Antarctica/);

    // Clear and hide
    els.clearGeographySelection.listeners.click();
    assert.equal(cleared, 1);
    panel.hide();
    assert.equal(els.geographyPanel.hidden, true);
    assert.equal(els.countryList.children.length, 0);
  } finally {
    globalThis.document = prevDoc;
  }
});
