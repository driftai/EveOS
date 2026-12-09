'use strict';

const assert = require('node:assert/strict');
const {fixturePage: openFixturePage} = require('./statement_callbacks.cjs');

function readStoredWitness(page) {
    return page.evaluate(async () => {
        const scope = window.EveWorkspaceMetadataGuard.status().scope, db = window.IDBStore;
        const local = localStorage.getItem('eveWorkspaceMetadataGuardV2:' + encodeURIComponent(scope));
        const digest = async value => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',
            new TextEncoder().encode(value))), byte => byte.toString(16).padStart(2,'0')).join('');
        const keys = (await db.keys()).filter(key => key.startsWith('core_eveWorkspaceMetadataGuardV2_') &&
            !key.endsWith(':settlement-v1'));
        for (const key of keys) {
            const companion = key + ':settlement-v1';
            const pair = await db.readPair(key,companion);
            const record = pair?.[key]?.value, receipt = pair?.[companion]?.value;
            if (record?.scope !== scope) continue;
            const recordSha256 = await digest(JSON.stringify(record));
            if (receipt?.scope !== scope || receipt.acknowledged !== recordSha256 || JSON.stringify(record) !== local) {
                throw Error('Durable Workspace metadata or its exact receipt differs');
            }
            return {recordSha256,receiptSha256:await digest(JSON.stringify(receipt)),
                previous:record.slots[record.active].previous?.workspaces[0]?.name ?? null};
        }
        throw Error('Expected scoped Workspace metadata is missing');
    });
}

async function storageBoundary(browser, addresses, hooks) {
    const sourceContext = await browser.newContext({serviceWorkers:'block'});
    const sourceUrl = new URL(addresses.source);
    const sharedContext = sourceUrl.protocol==='http:';
    const distinctOrigin = sourceUrl.origin!==new URL(addresses.destination).origin;
    const originLabel = !sharedContext ? 'file' : distinctOrigin ? 'http' : 'same-origin-scopes';
    let destinationContext = sourceContext;
    try {
        if (sharedContext) await hooks.route(sourceContext, Object.values(addresses));
        else destinationContext = await browser.newContext({serviceWorkers:'block'});
        const oldPage = await openFixturePage(sourceContext);
        const newPage = await openFixturePage(destinationContext);
        const oldTrace = await hooks.attach(oldPage, addresses.source);
        const newTrace = await hooks.attach(newPage, addresses.destination);
        await hooks.init(oldPage, addresses.source);
        await hooks.init(newPage, addresses.destination);
        const written = await oldPage.evaluate(async () => {
            const api = window.EveWorkspaceMetadataGuard;
            await api.capture({workspaces:[{id:'main',name:'Known predecessor',subTabs:[]}],
                sidebarOrderMode:'manual',sidebarExpanded:true}, 'fixture-predecessor');
            return api.currentSnapshot();
        });
        assert.equal(written.workspaces[0].name,'Known predecessor');
        const backup = await readStoredWitness(oldPage);
        const scope = await newPage.evaluate(async (snapshot) => {
            const api = window.EveWorkspaceMetadataGuard, db = window.IDBStore;
            const empty = api.currentSnapshot()===null && (await api.inspectSettlement()).status==='no-durable-copy';
            const before = db.setIf;
            let interrupted;
            try {
                db.setIf=async()=>false;
                interrupted = !await api.capture(snapshot,'fixture-interrupted-successor') &&
                    api.currentSnapshot()===null && (await api.inspectSettlement()).status==='no-durable-copy';
            } finally {db.setIf=before;}
            const saved = await api.capture(snapshot,'fixture-confirmed-successor');
            return {empty,interrupted,saved,scope:api.status().scope};
        },written);
        assert.deepEqual({empty:scope.empty,interrupted:scope.interrupted,saved:scope.saved},
            {empty:true,interrupted:true,saved:true});
        assert.equal(scope.scope!==written.scope,addresses.source!==addresses.destination);
        const successor = await readStoredWitness(newPage);
        assert.notEqual(successor.receiptSha256,backup.receiptSha256);
        await oldTrace(originLabel+'-predecessor-before-reload');
        await hooks.init(oldPage, addresses.source, true);
        assert.deepEqual(await readStoredWitness(oldPage),backup);
        const delayed = await oldPage.evaluate(async () => {
            const api = window.EveWorkspaceMetadataGuard;
            const preserved = api.currentSnapshot().workspaces[0].name==='Known predecessor';
            localStorage.setItem('eveFixtureOldClientBoundary', 'legacy-context-write');
            const later = await api.capture({workspaces:[{id:'main',name:'Late predecessor write',subTabs:[]}]},'fixture-old-write');
            return {preserved,later};
        });
        assert.deepEqual(delayed,{preserved:true,later:true});
        assert.equal((await readStoredWitness(oldPage)).previous,'Known predecessor');
        await newTrace(originLabel+'-successor-before-reload');
        await hooks.init(newPage, addresses.destination, true);
        const cold = await newPage.evaluate(async () => {
            const api = window.EveWorkspaceMetadataGuard;
            const snapshot = api.currentSnapshot();
            return {name:snapshot.workspaces[0].name,order:snapshot.sidebarOrderMode,
                expanded:snapshot.sidebarExpanded,status:(await api.inspectSettlement()).status,
                legacyWrite:localStorage.getItem('eveFixtureOldClientBoundary'),
                navigation:performance.getEntriesByType('navigation')[0]?.type};
        });
        const independentStorage = distinctOrigin || !sharedContext;
        assert.deepEqual(cold,{name:'Known predecessor',order:'manual',expanded:true,status:'current',
            legacyWrite:independentStorage ? null : 'legacy-context-write',navigation:'reload'});
        assert.deepEqual(await readStoredWitness(newPage),successor);
        await oldTrace(originLabel+'-isolated-predecessor');
        return {distinctOrigin,independentStorage,independentMetadataScopes:true,
            interruptedDestinationPreserved:true,
            sourcePreserved:true,latePredecessorWriteIsolated:true,coldSuccessorRecovered:true,
            protectedStorageControl:true,predecessorBackupReceiptSha256:backup.receiptSha256,
            successorReceiptSha256:successor.receiptSha256,recoveredRecordSha256:successor.recordSha256};
    } finally {
        if (destinationContext!==sourceContext) await destinationContext.close();
        await sourceContext.close();
    }
}

async function reviewedRestoreAfterTabLoss(browser,address,hooks) {
    const context=await browser.newContext({serviceWorkers:'block'});
    try {
        if (new URL(address).protocol==='http:') await hooks.route(context,[address]);
        const first=await openFixturePage(context);
        await hooks.init(first,address);
        const start=first.evaluate(async () => {
            const db=window.IDBStore, apply=window.EveDataStore.applyKnowledgeState, commit=db.setKnowledgeBatch;
            const scope='cold_reviewed', removed=scope+'_wikiEntries', keep=scope+'_wikiCategories';
            if (!await db.set(removed,['prior']) || !await db.set('cold_neighbor_wikiEntries',['untouched']))
                throw Error('Could not prepare the cold restore');
            db.setKnowledgeBatch=async function (rows) {
                window.__fixtureCommitted=await commit.call(this,rows);
                return new Promise(()=>{});
            };
            return apply({scopedStorage:{[scope]:{wikiCategories:['target']}}},scope,{confirmed:true,before:{wikiEntries:['prior']}});
        }).then(()=> 'ACKNOWLEDGED',()=> 'TAB_CLOSED');
        await first.waitForFunction(()=>window.__fixtureCommitted===true);
        await first.close();
        assert.equal(await start,'TAB_CLOSED');

        const reopened=await openFixturePage(context);
        await hooks.init(reopened,address);
        const settled=await reopened.evaluate(async () => {
            const db=window.IDBStore, scope='cold_reviewed';
            const put=IDBObjectStore.prototype.put, del=IDBObjectStore.prototype.delete;
            try {
                IDBObjectStore.prototype.put=IDBObjectStore.prototype.delete=()=>{ throw Error('Cold retry must not mutate'); };
                const result=await window.EveDataStore.applyKnowledgeState({scopedStorage:{[scope]:{wikiCategories:['target']}}},
                    scope,{confirmed:true,before:{wikiEntries:['prior']}});
                return {acknowledged:result,removed:!await db.hasKey(scope+'_wikiEntries'),
                    target:await db.get(scope+'_wikiCategories'),neighbor:await db.get('cold_neighbor_wikiEntries')};
            } finally { IDBObjectStore.prototype.put=put; IDBObjectStore.prototype.delete=del; }
        });
        assert.deepEqual(settled,{acknowledged:true,removed:true,target:['target'],neighbor:['untouched']});
        return {closedBeforeCallerAcknowledgement:true,confirmedInFreshTab:true,noRetryMutation:true,neighborUnchanged:true};
    } finally { await context.close(); }
}

module.exports = {storageBoundary,reviewedRestoreAfterTabLoss};
