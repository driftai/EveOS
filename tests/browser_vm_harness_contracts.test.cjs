const test = require('node:test');
const assert = require('node:assert/strict');
const { createBrowserVm, loadIntoVm, makeFakeElement } = require('./helpers/browser_vm_harness.cjs');

test('browser_vm_harness provides standard browser globals, element helpers, and repo-relative VM loading', () => {
    const harness = createBrowserVm({ autoCreateElements: true, storage: { k: 'v' } });
    assert.equal(harness.localStorage.getItem('k'), 'v');
    const el = harness.doc.getElementById('box');
    el.classList.toggle('open');
    assert.equal(el.classList.contains('open'), true);
    el.setAttribute('aria-expanded', 'true');
    assert.equal(el.getAttribute('aria-expanded'), 'true');

    const child = makeFakeElement('span');
    el.appendChild(child);
    assert.equal(child.parentElement, el);
    child.remove();
    assert.equal(el.children.length, 0);

    // Loads a real EveOS browser module cleanly without manual stub boilerplate
    loadIntoVm(harness, 'js/modules/features/scraper/utils/event-bus.js');
    const bus = harness.win.EventBus || harness.ctx.EventBus;
    assert.equal(bus.init(), bus);
    assert.equal(bus._initialized, true);
    assert.ok(harness.logs.log.length >= 1);
});
