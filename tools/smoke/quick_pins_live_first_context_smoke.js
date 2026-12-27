const fs = require('fs');
const path = require('path');
const vm = require('vm');

const repoRoot = path.resolve(__dirname, '..', '..');

function assert(condition, message) {
    if (!condition) {
        console.error('ASSERT_FAILED:', message);
        process.exit(1);
    }
}

function runScript(context, relativePath) {
    const filePath = path.join(repoRoot, relativePath);
    const code = fs.readFileSync(filePath, 'utf8');
    vm.runInContext(code, context, { filename: relativePath });
}

const listeners = {};
const windowObject = {
    EveQuickPins: {},
    EveOS: {
        DatapackIndex: {
            resolveBookmarkLink(linkId) {
                if (String(linkId) === 'missing-link') return null;
                return {
                    id: String(linkId),
                    title: 'Stale Indexed Link',
                    url: 'https://stale.example.test',
                    workspace: 'main',
                    category: 'Old-Card'
                };
            }
        }
    },
    eveState: {
        config: { activeWorkspace: 'main' },
        links: [
            {
                id: 'link-1',
                title: 'Live Link',
                url: 'https://live.example.test',
                workspace: 'main',
                category: 'Amazing-Worlds'
            }
        ],
        quickPins: [
            {
                id: 'pin-bookmark-link-1',
                targetType: 'bookmark',
                targetId: 'link-1',
                scopeType: 'card',
                order: 0
            }
        ]
    },
    setTimeout: () => 0,
    clearTimeout() {},
    addEventListener(type, handler) {
        listeners[type] = listeners[type] || [];
        listeners[type].push(handler);
    },
    dispatchEvent(event) {
        (listeners[event.type] || []).forEach((handler) => handler(event));
    }
};
windowObject.window = windowObject;

const context = vm.createContext({
    console,
    window: windowObject,
    CustomEvent: class CustomEvent {
        constructor(type, options = {}) {
            this.type = type;
            this.detail = options.detail || {};
        }
    },
    renderDashboard() {},
    saveData() {}
});

[
    'js/modules/features/quick-pins/quick-pins.core.base.js',
    'js/modules/features/quick-pins/quick-pins.core.store.js',
    'js/modules/features/quick-pins/quick-pins.core.context.js',
    'js/modules/features/quick-pins/quick-pins.core.actions.js',
    'js/modules/features/quick-pins/quick-pins.core.js',
    'js/modules/features/quick-pins/quick-pins.main.presentation.js',
    'js/modules/features/quick-pins/quick-pins.main.collection.js',
    'js/modules/features/quick-pins/quick-pins.main.js'
].forEach((file) => runScript(context, file));

const pin = windowObject.EveQuickPins.getPins()[0];
const contextForPin = windowObject.EveQuickPins.getTargetContext(pin);
assert(contextForPin.categoryName === 'Amazing-Worlds', 'Quick pins should prefer live link context over stale indexed context');

const activePins = windowObject.EveQuickPins.getActiveDockPins({
    activeWorkspace: 'main',
    focusCategory: 'Amazing-Worlds'
});
assert(activePins.length === 1, 'Card-scoped bookmark pin should be visible from live context without reload');
assert(activePins[0].label === 'Live Link', 'Dock label should come from the live bookmark');

// Model-only control: a shared raw ID does not collapse different target types.
const pinModel = windowObject.EveQuickPins._core;
const sharedTarget = pinModel.buildCardTargetId('fixture-workspace', 'fixture-category');
const typedTargets = [
    { id: 'typed-bookmark', targetType: 'bookmark', targetId: sharedTarget, order: 0 },
    { id: 'typed-card', targetType: 'card', targetId: sharedTarget, order: 1 },
    { id: 'duplicate-card', targetType: 'card', targetId: sharedTarget, order: 2 }
];
const normalizedTypes = pinModel.normalizePins(typedTargets);
assert(normalizedTypes.length === 2
    && normalizedTypes[0].id === 'typed-bookmark' && normalizedTypes[0].targetType === 'bookmark'
    && normalizedTypes[1].id === 'typed-card' && normalizedTypes[1].targetType === 'card'
    && normalizedTypes.every((entry) => entry.targetId === sharedTarget),
'Quick Pins normalization should preserve distinct typed targets and deduplicate the same typed target');

// Toggling a bookmark pin removes it, re-adds it with its scope, and ignores unknown links.
const qp = windowObject.EveQuickPins;
assert(qp.toggleBookmarkPin('link-1') === false && !qp.isBookmarkPinned('link-1') && qp.getPins().length === 0, 'Toggling a pinned bookmark should unpin it');
assert(qp.getBookmarkScopeType('link-1') === 'tab', 'An unpinned bookmark should report the default tab scope');
assert(qp.toggleBookmarkPin('link-1', { scopeType: 'card' }) === true && qp.getBookmarkScopeType('link-1') === 'card', 'Re-pinning should keep the requested scope');
assert(qp.toggleBookmarkPin('missing-link') === false && qp.getPins().length === 1, 'Unknown bookmarks cannot be pinned');
assert(qp.setBookmarkScopeType('link-1', 'tab') === true && qp.getPins().length === 1 && qp.getBookmarkScopeType('link-1') === 'tab', 'Changing a pin scope should replace the pin, not duplicate it');
assert(qp.setBookmarkScopeType('missing-link', 'card') === false, 'Unknown bookmarks have no scope to change');

console.log('QUICK_PINS_LIVE_FIRST_CONTEXT_SMOKE_OK');
