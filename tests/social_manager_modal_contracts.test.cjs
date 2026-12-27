'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function openManager() {
    const events = {}, decisions = [], external = [], warnings = [];
    const children = [], styles = [], classes = new Set();
    const popup = {
        classList: { add: name => classes.add(name), remove: name => classes.delete(name) },
        style: { removeProperty() {} },
        querySelector: selector => selector === '.popup-content' && { appendChild: child => children.push(child) }
    };
    const controls = {};
    const elements = { instaPopup: popup, popupFrame: {}, popupTitle: {}, popupRealLink: {} };
    const doc = {
        body: { style: {} }, head: { appendChild: style => styles.push(style) },
        getElementById: id => elements[id] || [...styles, ...children].find(el => el.id === id),
        createElement(tag) {
            if (tag === 'style') return {};
            return {
                set innerHTML(html) {
                    for (const [, role] of html.matchAll(/data-role="([^"]+)"/g)) controls[role] = {};
                },
                querySelector: selector => controls[selector.match(/data-role="([^"]+)"/)[1]]
            };
        }
    };
    const win = {
        openPopup: (id, site) => external.push([id, site]),
        approveOne: id => decisions.push(['approve', id]),
        removeOneNew: id => decisions.push(['deny', id]),
        markAsNA: id => decisions.push(['na', id])
    };
    const listen = (type, fn) => { (events[type] ||= []).push(fn); };
    const emit = (type, event) => events[type]?.forEach(fn => fn(event));
    const frame = { contentWindow: win, contentDocument: doc, dataset: {}, addEventListener: listen };
    const modal = { style: {} };
    const tokens = { '--accent': '#40f0aa' };
    const ctx = vm.createContext({
        URL, atob, addEventListener: listen,
        console: { warn: (...args) => warnings.push(args) },
        document: {
            documentElement: { classList: { contains: () => false } },
            getElementById: id => ({ socialManagerFrame: frame, socialManagerModal: modal })[id]
        },
        getComputedStyle: () => ({ getPropertyValue: key => tokens[key] || '' }),
        EveOS: { API: { Core: { getPopupViewerUrl: async url => 'http://localhost/view?url=' + encodeURIComponent(url) } } },
        SocialManagerEmbeddedHtmlB64: Buffer.from('<main>Social ✨</main>').toString('base64')
    });
    ctx.window = ctx;
    for (const name of ['social-manager-modal.helpers.js', 'social-manager-modal.js']) {
        const filename = path.join(__dirname, '../js/modules/features/social-manager', name);
        vm.runInContext(fs.readFileSync(filename, 'utf8'), ctx, { filename });
    }
    ctx.openSocialManagerModal();
    emit('load');
    assert.deepEqual(warnings, []);
    return { ctx, doc, win, modal, frame, emit, tokens, styles, children, events, controls, decisions, external, classes };
}

test('frame load applies the host theme and reopening updates it without stacking styles or controls', () => {
    const { ctx, doc, frame, tokens, styles, children, events } = openManager();
    assert.equal(frame.srcdoc, '<main>Social ✨</main>');
    const theme = doc.getElementById('eveSocialThemeBridge');
    assert.match(theme.textContent, /--primary:\s*#40f0aa/);
    tokens['--accent'] = '#583bc1';
    ctx.openSocialManagerModal();
    assert.match(theme.textContent, /--primary:\s*#583bc1/);
    assert.equal(styles.length, 2);
    assert.equal(children.length, 1);
    assert.equal(events.load.length, 1);
});

test('approve, deny and N/A act on the current account and release the embedded view', async () => {
    const { doc, win, controls, decisions, external, classes } = openManager();
    for (const action of ['approve', 'deny', 'na']) {
        const id = 'person-' + action;
        await win.openPopup(id, 'instagram');
        assert.ok(classes.has('active'));
        assert.equal(controls.status.textContent, 'Bridge view active');
        assert.equal(doc.getElementById('popupRealLink').href, 'https://instagram.com/' + id);
        assert.match(doc.getElementById('popupFrame').src, /^http:\/\/localhost\/view\?/);
        controls[action].onclick();
        assert.deepEqual(decisions.splice(0), [[action, id]]);
        assert.ok(!classes.has('active'));
        assert.equal(doc.getElementById('popupFrame').src, '');
        assert.equal(doc.body.style.overflow, '');
        assert.equal(controls.status.textContent, 'Bridge view ready');
    }
    assert.deepEqual(external, []);
});

test('an unavailable viewer hands the account to the original popup and Escape dismisses the modal', async () => {
    const { ctx, modal, win, external, classes, emit } = openManager();
    delete ctx.EveOS.API.Core.getPopupViewerUrl;
    await win.openPopup('42', 'x');
    assert.deepEqual(external, [['42', 'x']]);
    assert.equal(classes.has('active'), false);
    emit('keydown', { key: 'Enter' });
    assert.equal(modal.style.display, 'flex');
    emit('keydown', { key: 'Escape' });
    assert.equal(modal.style.display, 'none');
});
