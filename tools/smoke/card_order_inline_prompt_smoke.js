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

const orderStore = {
    main: ['Main One', 'Main Two'],
    'ws-2': ['Alpha', 'Beta', 'Gamma', 'Delta']
};

let inlinePromptCall = null;
let saveCalls = 0;
let renderCalls = 0;
let toastMessage = null;

const context = {
    console,
    links: [],
    config: {
        activeWorkspace: 'main'
    },
    saveConfig() {
        saveCalls += 1;
    },
    renderDashboard() {
        renderCalls += 1;
    },
    window: {
        showToast(message) {
            toastMessage = message;
        },
        EveInlinePrompt: {
            async show(options) {
                inlinePromptCall = options;
                return '3';
            }
        },
        EveCategoryOrder: {
            getOrder(workspaceId) {
                return (orderStore[workspaceId] || []).slice();
            },
            moveCategoryToPosition(workspaceId, categoryName, absolutePosition) {
                const order = (orderStore[workspaceId] || []).slice();
                const index = order.indexOf(categoryName);
                if (index === -1) return false;
                const nextIndex = Math.max(0, Math.min(order.length - 1, Number(absolutePosition) - 1));
                if (index === nextIndex) return false;
                order.splice(index, 1);
                order.splice(nextIndex, 0, categoryName);
                orderStore[workspaceId] = order;
                return true;
            }
        }
    }
};

context.window.window = context.window;
context.prompt = function () {
    throw new Error('Browser prompt should not be used');
};

const vmContext = vm.createContext(context);
const code = fs.readFileSync(path.join(repoRoot, 'js/modules/core/categories.ui.js'), 'utf8');
vm.runInContext(code, vmContext, { filename: 'js/modules/core/categories.ui.js' });

async function assertPromptLifecycle() {
    const nodes = new Map(), timers = [], attributes = new Map();
    const overlayClasses = new Set(), buttonListeners = new WeakMap();
    let focusCalls = 0;
    const makeButton = id => ({
        id, cloneNode: () => makeButton(id),
        parentNode: { replaceChild(next) { nodes.set(id, next); } },
        addEventListener(name, fn) { buttonListeners.set(this, {name,fn}); }
    });
    const input = {
        value:'', focus() { focusCalls++; }, select() {},
        removeAttribute(key) { attributes.delete(key); },
        setAttribute(key,value) { attributes.set(key,value); }
    };
    const box = {style:{}};
    const overlay = {classList:{add:name=>overlayClasses.add(name),remove:name=>overlayClasses.delete(name)},
        querySelector:() => box};
    nodes.set('eve-inline-prompt-overlay', overlay);
    nodes.set('eve-inline-prompt-label', {});
    nodes.set('eve-inline-prompt-input', input);
    for (const id of ['eve-inline-prompt-ok','eve-inline-prompt-cancel']) nodes.set(id, makeButton(id));
    const runtime = vm.createContext({
        window:{innerWidth:800,innerHeight:600},
        document:{getElementById:id=>nodes.get(id)},
        setTimeout:fn=>timers.push(fn)
    });
    const file = 'js/modules/ui/inline-prompt.js';
    vm.runInContext(fs.readFileSync(path.join(repoRoot,file),'utf8'),runtime,{filename:file});
    const prompt = runtime.window.EveInlinePrompt;
    let firstResult = Symbol('unresolved');
    const first = prompt.show({label:'First',value:'old'});
    first.then(value=>{firstResult=value;});
    const second = prompt.show({label:'Second',value:0,type:'number',inputMode:'numeric'});
    await Promise.resolve();
    assert(firstResult === null, 'Replacing a prompt must cancel the previous pending request');
    assert(input.value === 0 || input.value === '0', 'A numeric zero is a real default, not an empty input');
    assert(attributes.get('inputmode') === 'numeric', 'Numeric prompt should preserve input mode');
    const key = {key:'Enter',preventDefault(){}};
    input.value = '3';
    input.onkeydown(key);
    assert(await second === '3', 'Replacement prompt must resolve with submitted value');
    while(timers.length) timers.shift()();
    assert(focusCalls === 0, 'Dismissed prompts must not reclaim focus from the page');
    assert(!overlayClasses.has('is-visible'), 'Prompt should close after submission');
    const third = prompt.show({label:'Third',value:'draft'});
    while(timers.length) timers.shift()();
    assert(focusCalls === 1, 'The current prompt alone must receive focus');
    input.onkeydown({key:'Escape',preventDefault(){}});
    assert(await third === null, 'Escape should cancel');
}
(async () => {
    const anchor = { id: 'card-order-anchor' };
    await vmContext.promptMoveCategory('Beta', 1, 'ws-2', anchor);

    assert(!!inlinePromptCall, 'Card move should use EveInlinePrompt when available');
    assert(inlinePromptCall.anchor === anchor, 'Inline prompt should stay anchored to the clicked card badge');
    assert(inlinePromptCall.type === 'number', 'Inline prompt should use numeric input');
    assert(String(inlinePromptCall.value) === '2', 'Inline prompt should preload the current card position');
    assert(String(inlinePromptCall.min) === '1', 'Inline prompt should enforce the minimum card position');
    assert(String(inlinePromptCall.max) === '4', 'Inline prompt should enforce the maximum card position');
    assert(orderStore['ws-2'].join('|') === 'Alpha|Gamma|Beta|Delta', 'Card move should apply to the clicked workspace, not the active workspace');
    assert(orderStore.main.join('|') === 'Main One|Main Two', 'Active workspace ordering should remain untouched');
    assert(saveCalls === 1, 'Successful card move should save config once');
    assert(renderCalls === 1, 'Successful card move should re-render once');
    assert(toastMessage === null, 'Valid card move should not emit a warning toast');

    await assertPromptLifecycle();
    console.log('CARD_ORDER_INLINE_PROMPT_SMOKE_OK');
})().catch((error) => {
    console.error(error && error.stack ? error.stack : error);
    process.exit(1);
});
