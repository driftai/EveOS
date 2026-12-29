'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const SCRIPT = path.resolve(__dirname, '../tools/Nexus-Browser/public/machine-request-view-ui.js');

function runHarness() {
    const body = makeMiniEl('body');
    const legacy = makeMiniEl('div', 'machineSpaceRequests');
    const roomList = makeMiniEl('div', 'dexRoomList');
    const roomItem = makeMiniEl('div', '', { className: 'dex-room-item active' });
    roomItem.dataset.roomId = 'room-1';
    roomList.appendChild(roomItem);
    const spaceSelect = makeMiniEl('select', 'machineSpaceSelect', { value: 'space-1' });
    const dexPanel = makeMiniEl('div', 'dexModePanel');
    dexPanel.dataset.humanInput = 'enabled';
    body.append(legacy, roomList, spaceSelect, dexPanel);

    legacy.insertAdjacentElement = (_pos, node) => { body.insertBefore(node, legacy); return node; };

    const sockets = [];
    const sent = [];
    const timers = [];

    class FakeWS {
        static OPEN = 1;
        constructor(url) {
            this.url = url;
            this.readyState = FakeWS.OPEN;
            this.listeners = Object.create(null);
            sockets.push(this);
        }
        addEventListener(t, fn) { (this.listeners[t] = this.listeners[t] || []).push(fn); }
        send(raw) { sent.push(JSON.parse(raw)); }
        emit(t, ev = {}) { for (const fn of this.listeners[t] || []) fn(ev); }
    }

    const confirms = [];
    const prompts = [];
    const ctx = {
        console: { log() {}, warn() {}, error() {} },
        Date, Math, JSON, Map, Set, Array, Object, String, Number, Promise,
        crypto: { randomUUID: () => `uuid-${sent.length + 1}` },
        location: { protocol: 'http:', host: '127.0.0.1:9085' },
        WebSocket: FakeWS,
        MutationObserver: class { observe() {} },
        setTimeout: (fn) => { timers.push(fn); return timers.length; },
        clearTimeout() {},
        document: {
            body,
            createElement: (tag) => makeMiniEl(tag),
            getElementById: (id) => ({
                machineSpaceRequests: legacy, dexRoomList: roomList,
                machineSpaceSelect: spaceSelect, dexModePanel: dexPanel,
            }[id] || body.querySelector('#' + id)),
        },
        BrowserAiBridgeUiSocket: { uiHolderId: 'ui-holder-1' },
        BrowserAiBridgeMachineHumanGate: { authorize: (p) => ({ ...p, authorized: true }) },
        BrowserAiBridgeMachineDialog: {
            confirm: async (title, detail) => { confirms.push([title, detail]); return true; },
            prompt: async (msg) => { prompts.push(msg); return 'CHK-99'; },
        },
    };
    ctx.window = ctx;
    ctx.globalThis = ctx;
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(SCRIPT, 'utf8'), ctx, { filename: SCRIPT });
    return { ctx, body, legacy, roomItem, spaceSelect, dexPanel, sockets, sent, timers, confirms, prompts };
}

test('machine-request-view-ui renders unified requests, approvals, output paging, filters, and fallback on error/close', async () => {
    const h = runHarness();
    const panel = h.body.querySelector('.machine-request-view-panel');
    assert.ok(panel);
    assert.equal(h.sockets.length, 1);

    const ws = h.sockets[0];
    ws.emit('open');
    assert.equal(h.sent[0].type, 'hello');
    assert.equal(h.sent[0].authorized, true);

    // Flush watchRoom + scheduleRefresh timers -> sends machine_room_snapshot + machine_request_view
    while (h.timers.length) h.timers.shift()();
    const viewReq = h.sent.find((m) => m.type === 'machine_request_view');
    assert.ok(viewReq);
    assert.equal(viewReq.roomId, 'room-1');
    assert.equal(viewReq.spaceId, 'space-1');

    // Deliver unified request view with high-risk approval item + preview item + nextCursor
    ws.emit('message', {
        data: JSON.stringify({
            type: 'machine_request_view',
            requestId: viewReq.requestId,
            roomId: 'room-1',
            spaceId: 'space-1',
            nextCursor: 'cur-2',
            items: [
                {
                    id: 'req-1', kind: 'terminal', state: 'approval-required',
                    summary: 'rm -rf temp', resultSummary: 'waiting', createdAt: '2026-12-28',
                    provenance: {
                        requestId: 'r1', sourceMessageId: 'msg1', actorName: 'Nova',
                        terminalId: 't1', processEpoch: 'epoch-123456789012345678901234',
                        grantId: 'g1', capability: 'exec', commandDigest: 'sha-cmd', outputId: 'out-1',
                    },
                    raw: { approvalId: 'app-1', risk: 'high', challenge: 'CHK-99', preview: 'preview line' },
                },
            ],
        }),
    });
    assert.equal(h.legacy.hidden, true);
    assert.match(panel.querySelector('[data-request-view-status]').textContent, /1 request shown · more available/);

    // Approve high-risk command (confirm + challenge prompt) & Deny button
    const buttons = panel.querySelectorAll('.machine-request-actions button');
    const allowBtn = buttons.find((b) => b.textContent === 'Allow once');
    const denyBtn = buttons.find((b) => b.textContent === 'Deny');
    const outBtn = buttons.find((b) => b.textContent === 'View output');
    assert.ok(allowBtn && denyBtn && outBtn);

    allowBtn.click();
    await new Promise((r) => setTimeout(r, 15));
    const allowMsg = h.sent.find((m) => m.type === 'machine_approve_command' && m.decision === 'allow-once');
    assert.ok(allowMsg);
    assert.equal(allowMsg.challenge, 'CHK-99');

    denyBtn.click();
    assert.ok(h.sent.some((m) => m.type === 'machine_approve_command' && m.decision === 'deny'));

    // Output paging appends continuation chunk
    outBtn.click();
    assert.ok(h.sent.some((m) => m.type === 'machine_output_page' && m.outputId === 'out-1' && m.offset === 0));
    ws.emit('message', { data: JSON.stringify({ type: 'machine_output_page', outputId: 'out-1', offset: 0, text: 'line1\n', nextOffset: 6, totalChars: 12 }) });
    ws.emit('message', { data: JSON.stringify({ type: 'machine_output_page', outputId: 'out-1', offset: 6, text: 'line2\n', nextOffset: null, totalChars: 12 }) });
    assert.equal(panel.querySelector('pre.machine-output').textContent, 'line1\nline2\n');

    // Load more appends items; filter/reset controls trigger new request_view
    const moreBtn = panel.querySelector('[data-request-view-more]');
    assert.equal(moreBtn.hidden, false);
    moreBtn.click();
    const appendReq = h.sent.at(-1);
    assert.equal(appendReq.cursor, 'cur-2');
    ws.emit('message', {
        data: JSON.stringify({
            type: 'machine_request_view', requestId: appendReq.requestId, roomId: 'room-1', spaceId: 'space-1',
            nextCursor: null, items: [{ id: 'req-2', kind: 'filesystem', state: 'completed', summary: 'read file' }],
        }),
    });
    assert.match(panel.querySelector('[data-request-view-status]').textContent, /2 requests shown/);

    // Filter change + Enter key + Reset
    const kindSel = panel.querySelector('[data-request-view-kind]');
    const actorInp = panel.querySelector('[data-request-view-actor]');
    kindSel.value = 'terminal';
    kindSel.dispatch('change');
    assert.equal(h.sent.at(-1).kind, 'terminal');
    actorInp.value = 'Eve';
    actorInp.dispatch('keydown', { key: 'Enter' });
    assert.equal(h.sent.at(-1).actor, 'Eve');
    panel.querySelector('[data-request-view-reset]').click();
    assert.equal(actorInp.value, '');

    // Error response falls back to legacy view; socket close resets phase to reconnecting
    const errReqId = h.sent.at(-1).requestId;
    ws.emit('message', { data: JSON.stringify({ type: 'error', requestId: errReqId, code: 'UNAVAILABLE', message: 'offline' }) });
    assert.equal(h.legacy.hidden, false);

    ws.emit('close');
    assert.match(panel.querySelector('[data-request-view-status]').textContent, /reconnecting/i);
});
