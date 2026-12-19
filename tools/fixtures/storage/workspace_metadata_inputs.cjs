'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function verifyWithoutPageLocation(root) {
    const source = path.join(root, 'js/modules/core/workspace-metadata-guard.js');
    const window = {}, messages = [];
    vm.runInNewContext(fs.readFileSync(source, 'utf8'), {
        window, console: { warn: message => messages.push(message) }
    }, { filename: source });
    assert.equal(window.EveWorkspaceMetadataGuard, undefined);
    assert.deepEqual(messages, ['[EveWorkspaceMetadataGuard] No page location; mirror not installed']);
}

async function exerciseEmptyMetadata(page) {
    const result = await page.evaluate(async () => {
        const api = window.EveWorkspaceMetadataGuard;
        const empty = api.currentSnapshot() === null && api.status().savedAt === null;
        const durableEmpty = (await api.inspectSettlement()).status === 'no-durable-copy';
        let downloadRefused = false;
        try { api.download(); }
        catch (error) { downloadRefused = error.message === 'No scoped metadata snapshot available'; }
        return { empty, durableEmpty, downloadRefused };
    });
    assert.deepEqual(result, { empty: true, durableEmpty: true, downloadRefused: true });
    return result;
}

async function exerciseRejectedSettlementInputs(page) {
    return page.evaluate(async () => {
        const db = window.IDBStore, api = window.EveWorkspaceMetadataGuard, setIf = db.setIf;
        const key = Object.keys(localStorage).find(name => name.startsWith('eveWorkspaceMetadataGuardV2:'));
        const raw = localStorage.getItem(key);
        const payload = { workspaces: [{ id: 'main', name: 'Refused', subTabs: [] }] };
        const durableKey = (await db.keys()).find(name => name.startsWith('core_eveWorkspaceMetadataGuardV2_') &&
            !name.endsWith(':settlement-v1'));
        const readDurable = async () => JSON.stringify(await db.readPair(durableKey, durableKey + ':settlement-v1'));
        const before = await readDurable();
        const deniedByLock = await navigator.locks.request('eve.workspace.metadata.' + durableKey,
            { mode: 'exclusive' }, async () => await api.capture(payload, 'fixture-busy') === false);
        let deniedByTransaction, deniedOnError;
        try {
            db.setIf = async () => false;
            deniedByTransaction = await api.capture(payload, 'fixture-denied') === false;
            db.setIf = async () => { throw Error('Fixture transaction interrupted'); };
            deniedOnError = await api.capture(payload, 'fixture-interrupted-before-ack') === false;
        } finally { db.setIf = setIf; }
        const circular = { workspaces: [{ id: 'main', name: 'Circular', subTabs: [] }] };
        circular.workspaces[0].subTabs.push(circular.workspaces[0]);
        const invalidInputs = [circular,
            { workspaces: [{ id: 'main', name: 'Broken children', subTabs: {} }] },
            { workspaces: [{ id: 'main', name: 'Duplicate', subTabs: [{ id: 'main', name: 'Again', subTabs: [] }] }] },
            { workspaces: [{ id: 'main', name: 'Recovered ws_1', subTabs: [] }] }];
        let invalidPayloadsRefused = true;
        for (const invalid of invalidInputs) {
            if (await api.capture(invalid, 'fixture-invalid-payload') !== false) invalidPayloadsRefused = false;
        }
        let malformedPreserved, malformedReadHeld;
        try {
            localStorage.setItem(key, 'fixture-malformed');
            const unusedDigest = '0'.repeat(64);
            malformedReadHeld = api.currentSnapshot() === null && (await api.inspectSettlement()).status === 'unavailable' &&
                !await api.reconcileSettlement({ confirmed: true, predecessor: unusedDigest, acknowledged: unusedDigest,
                    receiptSha256: unusedDigest });
            malformedPreserved = await api.capture(payload, 'fixture-malformed') === false &&
                localStorage.getItem(key) === 'fixture-malformed';
        } finally { localStorage.setItem(key, raw); }
        return { deniedByLock, deniedByTransaction, deniedOnError, malformedPreserved, malformedReadHeld, invalidPayloadsRefused,
            durablePreserved: await readDurable() === before, localPreserved: localStorage.getItem(key) === raw };
    });
}

module.exports = { exerciseEmptyMetadata, exerciseRejectedSettlementInputs, verifyWithoutPageLocation };
