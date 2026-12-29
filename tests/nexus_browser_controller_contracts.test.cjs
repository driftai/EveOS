const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function browser() {
    const elements = new Map(), sent = [], sockets = [], workspace = {};
    const storage = () => {
        const data = new Map();
        return {
            getItem: k => data.get(k) ?? null, setItem: (k, v) => data.set(k, v), removeItem: k => data.delete(k)
        };
    };
    function element() {
        return {
            value: '', textContent: '', dataset: {}, events: {}, children: [], classList: { toggle() {} },
            addEventListener(name, handler) { this.events[name] = handler; },
            setAttribute(name, value) { this[name] = value; },
            append(...nodes) { this.children.push(...nodes); },
            prepend(node) { this.children.unshift(node); },
            replaceChildren(...nodes) { this.children = nodes; },
            insertAdjacentElement() {},
            querySelector(selector) {
                if (selector === '.message-body') return this.children.find(n => n.className === 'message-body');
                if (selector.startsWith('[data-machine-message-id=')) {
                    return this.children.find(n => n.dataset.machineMessageId === selector.split('"')[1]);
                }
                if (selector === '[data-machine-more]') return this.children.find(n => n.dataset.machineMore);
                if (selector.startsWith('[data-') || selector === '.dex-room-item.active') return el(selector);
                return null;
            },
            remove() { this.removed = true; }
        };
    }
    function el(id) {
        if (!elements.has(id)) elements.set(id, element());
        return elements.get(id);
    }
    const ctx = vm.createContext({
        document: { body: element(), getElementById: el, createElement: element, querySelector: () => null },
        sessionStorage: storage(), localStorage: storage(), location: new URL('https://nexus.example/?mode=dex'),
        URLSearchParams, atob, CSS: { escape: String }, Option: class {
            constructor(text, value) { Object.assign(this, { text, value }); }
        },
        MutationObserver: class { observe() {} }, requestAnimationFrame: fn => fn(),
        setTimeout: () => 1, clearTimeout() {}, setInterval: () => 2, clearInterval() {},
        BrowserAiBridgeWorkspaceHandoff: { register: (name, client) => { workspace[name] = client; } },
        BrowserAiBridgeMachineDialog: { confirm: async () => false, prompt: async () => null },
        BrowserAiBridgeUiSocket: {
            createClient(options) {
                sockets.push(options);
                return { connect() {}, stop() {}, send(msg) { sent.push(msg); return true; } };
            }
        },
        WebSocket: class {
            static OPEN = 1;
            constructor(url) { this.url = url; this.readyState = 1; sockets.push(this); }
            addEventListener(type, cb) { this[type] = cb; }
            send(data) { sent.push(JSON.parse(data)); }
        }
    });
    ctx.window = ctx;
    function load(...names) {
        for (const name of names) {
            const filename = path.resolve(__dirname, '../tools/Nexus-Browser/public', name + '.js');
            vm.runInContext(fs.readFileSync(filename, 'utf8'), ctx, { filename });
        }
    }
    return { ctx, el, sent, sockets, workspace, load };
}

test('Machine Spaces scopes snapshots and keeps preparation separate from the one-command decision', async () => {
    const { ctx, el, sent, sockets, workspace, load } = browser();
    el('targetClassSelect').value = 'terminal-origin';
    el('.dex-room-item.active').dataset.roomId = 'r';
    load('machine-spaces-ui');
    const client = workspace['machine-spaces'];
    client.resume();
    client.resume();
    assert.equal(sockets.length, 1);
    const socket = sockets[0];
    socket.onPhase({ phase: 'connected' });
    socket.onOpen();
    assert.deepEqual(sent.map(m => m.type), ['request_machine_targets', 'machine_room_snapshot']);
    const target = { id: 't', title: 'Example', type: 'shell', cwd: 'workspace' };
    const update = busy => socket.onMessage({ type: 'machine_targets_update', targets: [{ ...target, busy }] });
    update(true);
    assert.equal(el('sendPrompt').disabled, true);
    assert.equal(el('interruptTerminal').disabled, false);
    update(false);
    assert.equal(el('sendPrompt').disabled, false);
    const snapshot = roomId => socket.onMessage({
        type: 'machine_room_snapshot', roomId, spaces: [{ id: 'old', archived: true }, { id: 's', name: 'Space' }]
    });
    snapshot('other');
    assert.equal(el('machineSpaceSelect').value, '');
    snapshot('r');
    assert.equal(el('machineSpaceSelect').value, 's');
    assert.equal(el('machineAttach').disabled, true);
    el('dexModePanel').dataset.humanInput = 'enabled';
    snapshot('r');
    assert.equal(el('machineAttach').disabled, false);
    el('prompt').value = '  echo example ';
    const prepare = ctx.BrowserAiBridgeMachineSpacesUi.prepareBase;
    async function decide(risk) {
        prepare();
        const request = sent.at(-1);
        assert.equal(request.type, 'machine_prepare_command');
        assert.equal(request.targetId, 't');
        assert.equal(request.command, 'echo example');
        await socket.onMessage({ ...request, type: 'machine_command_prepared', approvalId: 'a', risk });
        assert.equal(sent.at(-1).type, 'machine_approve_command');
        return sent.at(-1).decision;
    }
    assert.equal(await decide('low'), 'deny');
    ctx.BrowserAiBridgeMachineDialog.confirm = async () => true;
    assert.equal(await decide('high'), 'deny');
    assert.equal(el('prompt').value.trim(), 'echo example');
    ctx.BrowserAiBridgeMachineDialog.prompt = async () => '  sample  ';
    assert.equal(await decide('high'), 'allow-once');
    assert.equal(sent.at(-1).challenge, 'sample');
    assert.equal(el('prompt').value, '');
    const page = { type: 'machine_output_page', requestId: 'req', outputId: 'out', stream: 'combined' };
    socket.onMessage({ ...page, text: 'ab', nextOffset: 2, totalChars: 4 });
    const article = el('transcript').children.at(-1);
    article.children.at(-1).events.click();
    assert.equal(sent.at(-1).offset, 2);
    socket.onMessage({ ...page, text: 'cd', offset: 2 });
    assert.equal(article.querySelector('.message-body').textContent, 'abcd');
    socket.onMessage({ ...page, text: 'new', offset: 0 });
    assert.equal(article.querySelector('.message-body').textContent, 'new');
    client.suspend();
    assert.equal(el('sendPrompt').disabled, true);
});

test('supervised jobs filter snapshots by space and preserve read-only output access', () => {
    const { el, sent, sockets, load } = browser();
    el('.dex-room-item.active').dataset.roomId = 'r';
    el('machineSpaceSelect').value = 's';
    load('machine-supervised-jobs-ui');
    const socket = sockets[0];
    assert.equal(socket.url, 'wss://nexus.example/ws');
    socket.open();
    el('machineSpaceSelect').events.change();
    assert.deepEqual(sent.at(-1), { type: 'machine_supervised_jobs', roomId: 'r', spaceId: 's' });
    const handle = payload => socket.message({ data: JSON.stringify(payload) });
    const job = { jobId: 'j', state: 'queued', roomId: 'r', spaceId: 's', result: { outputId: 'o' } };
    handle({ type: 'machine_supervised_jobs', jobs: [job, { ...job, roomId: 'x' }, { ...job, spaceId: 'y' }] });
    const list = el('[data-supervised-jobs]');
    assert.equal(list.children.length, 1);
    const buttons = list.children[0].children[3].children;
    assert.equal(buttons.find(b => b.textContent === 'Start supervised').disabled, true);
    const view = buttons.find(b => b.textContent === 'View output');
    assert.equal(view.disabled, false);
    view.events.click();
    assert.deepEqual(sent.at(-1), { type: 'machine_output_page', roomId: 'r', outputId: 'o', offset: 0, stream: 'combined' });
    const page = { type: 'machine_output_page', outputId: 'o' };
    handle({ ...page, text: 'first', nextOffset: 5 });
    list.children[0].children.at(-1).events.click();
    assert.equal(sent.at(-1).offset, 5);
    handle({ ...page, offset: 5, text: ' second', nextOffset: null });
    assert.equal(list.children[0].children.at(-1).textContent, 'first second');
    handle({ type: 'machine_governor_receipts', runs: Array.from({ length: 18 }, (_, runId) => ({ runId })) });
    assert.equal(el('[data-governor-evidence]').children.length, 16);
    socket.close();
    assert.match(list.innerHTML, /reconnecting/);
    assert.ok(sent.every(m => ['hello', 'machine_supervised_jobs', 'machine_output_page'].includes(m.type)));
});

function dexBrowser() {
    const { ctx, el, sent, sockets, load } = browser();
    const timers = [];
    let state, accepting = true;
    ctx.setTimeout = (fn, delay) => timers.push({ fn, delay });
    const client = ctx.BrowserAiBridgeUiSocket.createClient;
    ctx.BrowserAiBridgeUiSocket.createClient = options => {
        const socket = client(options);
        return { ...socket, send: msg => accepting && socket.send(msg) };
    };
    el('dexSend').click = () => el('dexSend').events.click();
    const key = 'browser-ai-bridge.dex.viewer-state.v1';
    ctx.sessionStorage.setItem(key, JSON.stringify({ draft: 'unsent', mode: 'external', scrollTop: 80 }));
    ctx.localStorage.setItem('browser-ai-bridge.dex.rooms.v1', JSON.stringify([{
        id: 'r', name: 'Example', createdAt: '2025-01-01T00:00:00Z', updatedAt: '2025-01-02T00:00:00Z',
        members: [{ id: 'author', name: 'Member' }], settings: { maxTurns: -1 }
    }]));
    ctx.BrowserAiBridgeDexMembers = { createController(options) {
        state = options.state;
        return { render() {}, renderBuilder() {}, clear() {}, isEditing: () => false };
    } };
    ctx.BrowserAiBridgeDexRoomView = { createView: () => ({ renderRooms() {}, renderTranscript() {} }) };
    load('host-access-ui', 'dex-protocol', 'dex-room-admin', 'dex-agent-continuity',
        'dex-provider-participants', 'dex-done-watch', 'dex-provider-control', 'dex-state-sync', 'dex-runtime-client',
        'dex-session-policy', 'dex-human-control', 'dex-relay-timing', 'dex-provider-health', 'dex-mode');
    const socket = sockets[0];
    function connect() {
        socket.onOpen();
        socket.onMessage({ type: 'dex_runtime_role', role: 'controller' });
        socket.onMessage({ type: 'dex_state_snapshot', snapshot: {
            version: 1, rooms: JSON.parse(ctx.localStorage.getItem('browser-ai-bridge.dex.rooms.v1'))
        } });
        assert.deepEqual(sent.splice(0).map(m => m.type), ['request_tabs', 'request_local_targets', 'request_app_targets']);
    }
    return { ctx, el, sent, state, socket, timers, key, connect, accept: value => { accepting = value; } };
}

test('Dex restores a draft once and requires a fresh scheduler snapshot after reconnect', () => {
    const { ctx, el, sent, socket, key } = dexBrowser();
    assert.equal(ctx.sessionStorage.getItem(key), null);
    assert.equal(el('dexPrompt').value, 'unsent');
    assert.equal(el('dexTranscript').scrollTop, 80);
    assert.equal(ctx.document.body.dataset.bridgeMode, 'external');
    el('dexModeTab').events.click();
    assert.equal(el('dexModePanel').hidden, false);
    assert.equal(el('dexMaxTurns').value, 1);
    socket.onOpen();
    socket.onMessage({ type: 'dex_runtime_role', role: 'controller' });
    assert.equal(el('dexSend').disabled, true);
    const snapshot = { version: 1, rooms: JSON.parse(ctx.localStorage.getItem('browser-ai-bridge.dex.rooms.v1')) };
    socket.onMessage({ type: 'dex_state_snapshot', snapshot });
    assert.match(el('dexDiagnostics').textContent, /controller/);
    assert.doesNotMatch(el('dexRoomStatus').textContent, /resyncing/);
    assert.equal(el('dexSend').disabled, false);
    socket.onPhase({ phase: 'reconnecting' });
    assert.equal(el('dexSend').disabled, true);
    assert.match(el('dexRoomStatus').textContent, /reconnecting/);
    socket.onOpen();
    assert.match(el('dexRoomStatus').textContent, /resyncing/);
    socket.onMessage({ type: 'dex_runtime_role', role: 'standby' });
    socket.onMessage({ type: 'dex_state_snapshot', snapshot });
    assert.equal(el('dexSend').disabled, true);
    assert.equal(el('dexPrompt').value, 'unsent');
    assert.ok(sent.every(m => m.type.startsWith('request_')));
});

test('Gemini Link routes only PCM, deinterleaves stereo and schedules consecutive buffers without overlap', () => {
    const { ctx, load } = browser();
    const buffers = [], starts = [];
    ctx.AudioContext = class {
        currentTime = 2;
        createBuffer(channels, frames, rate) {
            const data = Array.from({ length: channels }, () => new Float32Array(frames));
            buffers.push(data);
            return { duration: frames / rate, getChannelData: c => data[c] };
        }
        createBufferSource() { return { connect() {}, start: t => starts.push(t) }; }
    };
    load('gemini-link-audio');
    const { handle, _replies } = ctx.BrowserAiBridgeGeminiLinkAudio;
    const msg = {
        type: 'response_audio', requestId: 'reply', providerId: 'gemini-link-chat',
        audio: Buffer.from([0, 128, 0, 64, 0, 0, 0, 192]).toString('base64'), channels: 2, sampleRate: 8000
    };
    assert.equal(handle({ ...msg, providerId: 'other' }), false);
    assert.equal(handle({ ...msg, encoding: 'unsupported' }), true);
    assert.equal(buffers.length, 0);
    assert.equal(handle(msg), true);
    assert.equal(handle(msg), true);
    assert.deepEqual(buffers[0].map(channel => [...channel]), [[-1, 0], [0.5, -0.5]]);
    assert.deepEqual(starts, [2.015, 2.015 + 2 / 8000]);
    assert.equal(_replies.get('reply').chunks.length, 2);
    assert.equal(handle({ ...msg, type: 'response_final' }), false);
});

test('Dex keeps a refused draft out of history until an explicit retry reaches the socket', () => {
    const { el, sent, state, connect, accept } = dexBrowser();
    connect();
    const room = state.rooms[0], saved = room.updatedAt;
    const prompt = el('dexPrompt');
    room.settings.autoRelay = false;
    room.settings.maxTurns = 7;
    prompt.value = '  draft text  ';
    let prevented = 0;
    const enter = shiftKey => prompt.events.keydown({ key: 'Enter', shiftKey, preventDefault() { prevented++; } });
    enter(true);
    assert.equal(prevented, 0);
    assert.equal(sent.length, 0);
    accept(false);
    enter(false);
    assert.equal(prevented, 1);
    assert.equal(prompt.value, '  draft text  ');
    assert.equal(room.messages.length, 0);
    assert.equal(room.updatedAt, saved);
    accept(true);
    connect();
    assert.equal(prompt.value, '  draft text  ');
    assert.equal(state.rooms[0].messages.length, 0);
    enter(false);
    assert.equal(prompt.value, '');
    assert.equal(sent.length, 1);
    assert.equal(sent[0].type, 'dex_relay_start');
    assert.equal(sent[0].budget, 1);
    assert.equal(sent[0].roomId, 'r');
    assert.equal(sent[0].sourceMessage.text, 'draft text');
    assert.equal(sent[0].sourceMessage.senderKind, 'user');
    assert.equal(state.rooms[0].messages.length, 1);
    assert.equal(state.rooms[0].messages[0].id, sent[0].sourceMessageId);
});

test('Dex resyncs targets on restart and saves the current view only once across asset changes', () => {
    const { ctx, el, socket, sent, timers, key } = dexBrowser();
    let reloads = 0;
    ctx.location = { reload() { reloads++; } };
    const session = (id, assetRevision) => socket.onMessage({ type: 'server_session', id, assetRevision });
    session('one', 'A');
    assert.equal(sent.length, 0);
    session('two', 'A');
    assert.deepEqual(sent.map(m => m.type), ['request_tabs', 'request_local_targets', 'request_app_targets']);
    assert.equal(ctx.sessionStorage.getItem(key), null);
    el('dexModeTab').events.click();
    el('dexPrompt').value = 'unfinished';
    el('dexTranscript').scrollTop = 417;
    session('two', 'B');
    session('two', 'C');
    assert.deepEqual(JSON.parse(ctx.sessionStorage.getItem(key)), {
        activeRoomId: 'r', mode: 'dex', draft: 'unfinished', scrollTop: 417
    });
    assert.equal(timers.length, 1);
    timers[0].fn();
    assert.equal(reloads, 1);
});

function enableRoomEdits({ el, sent, socket }) {
    el('dexHumanToggle').events.click();
    const request = sent.pop();
    assert.equal(request.type, 'dex_human_input_request');
    assert.equal(request.roomId, 'r');
    const lease = { roomId: 'r', token: 'room-grant', actorId: 'operator', generation: 1, serverEpoch: 3,
        expiresAt: new Date(Date.now() + 60000).toISOString(),
        operations: ['state:edit', 'relay:continue', 'relay:stop', 'room:delete'] };
    socket.onMessage({ type: 'dex_human_input_status', status: 'active', requestId: request.requestId, lease });
}

test('Dex saves one budget revision, scopes edits to the room and relocks on disconnect', () => {
    const ui = dexBrowser();
    const { el, sent, socket, state, timers } = ui;
    ui.connect();
    const room = state.rooms[0];
    const click = id => el(id).events.click();
    el('dexRoomName').value = 'locked';
    click('dexSaveRoom');
    assert.equal(room.name, 'Example');
    enableRoomEdits(ui);
    el('dexRoomName').value = '  Design  ';
    el('dexUserName').value = 'Editor';
    el('dexMaxTurns').value = '6';
    el('dexMiddleAgent').value = 'author';
    el('dexAutoRelay').checked = true;
    click('dexSaveRoom');
    click('dexSaveRoom');
    assert.equal(room.name, 'Design');
    assert.equal(room.settings.budgetRevision, 1);
    assert.equal(room.settings.middleAgentMode, 'manual');
    assert.equal(room.settings.middleAgentMemberId, 'author');
    timers.find(t => t.delay < 1000).fn();
    click('dexSend');
    assert.equal(sent[1].budget, 6);
    assert.equal(sent[1].sourceMessage.senderName, 'Editor');
    assert.equal(sent[1].authorization, undefined);
    click('dexContinueRelay');
    click('dexStopRelay');
    assert.deepEqual(sent.map(m => m.type), ['dex_state_put', 'dex_relay_start', 'dex_relay_continue', 'dex_relay_stop']);
    assert.equal(sent[2].budget, 6);
    for (const m of [sent[0], sent[2], sent[3]]) {
        assert.equal(m.roomId, 'r');
        assert.equal(m.authorization.token, 'room-grant');
    }
    socket.onPhase({ phase: 'reconnecting' });
    click('dexStopRelay');
    click('dexContinueRelay');
    assert.equal(sent.length, 4);
    assert.equal(el('dexSaveRoom').disabled, true);
});

test('Dex excludes app mirrors from both target events and ignores stale provider health', () => {
    const { socket, state, sent, el } = dexBrowser();
    const target = { id: 8, providerId: 'gemini' };
    const mirror = { id: 9, providerId: 'chatgpt', appMirror: true };
    const post = socket.onMessage;
    post({ type: 'tabs_update', tabs: [mirror, target], target: mirror });
    assert.deepEqual(state.tabs, [target]);
    assert.equal(state.onlineTarget, null);
    post({ type: 'target_selected', target: mirror });
    assert.equal(state.onlineTarget, null);
    post({ type: 'target_selected', target: { ...target } });
    const update = { type: 'provider_health_update', tabId: '8', providerId: 'gemini', health: { state: 'ready' } };
    post(update);
    post({ ...update, providerId: 'chatgpt', health: { state: 'offline' } });
    assert.equal(state.onlineTarget.health.state, 'ready');
    assert.equal(state.tabs[0].health.state, 'ready');
    post({ type: 'target_selected', target: null });
    assert.equal(state.onlineTarget, null);
    assert.equal(sent.length, 0);
    el('dexRefreshTargets').events.click();
    assert.deepEqual(sent.map(m => m.type), ['request_tabs', 'request_local_targets', 'request_app_targets']);
    assert.equal(sent[2].force, true);
});
