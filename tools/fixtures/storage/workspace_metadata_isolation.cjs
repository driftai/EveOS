'use strict';

const assert = require('node:assert/strict');
const {fixturePage: openFixturePage} = require('./statement_callbacks.cjs');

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
            await api.capture({workspaces:[{id:'main',name:'Known predecessor',subTabs:[]}]}, 'fixture-predecessor');
            return api.currentSnapshot();
        });
        assert.equal(written.workspaces[0].name,'Known predecessor');
        const scope = await newPage.evaluate(async (workspaces) => {
            const api = window.EveWorkspaceMetadataGuard, db = window.IDBStore;
            const empty = api.currentSnapshot()===null && (await api.inspectSettlement()).status==='no-durable-copy';
            const before = db.setIf;
            let interrupted;
            try {
                db.setIf=async()=>false;
                interrupted = !await api.capture({workspaces},'fixture-interrupted-successor') &&
                    api.currentSnapshot()===null && (await api.inspectSettlement()).status==='no-durable-copy';
            } finally {db.setIf=before;}
            const saved = await api.capture({workspaces},'fixture-confirmed-successor');
            return {empty,interrupted,saved,scope:api.status().scope};
        },written.workspaces);
        assert.deepEqual({empty:scope.empty,interrupted:scope.interrupted,saved:scope.saved},
            {empty:true,interrupted:true,saved:true});
        assert.equal(scope.scope!==written.scope,addresses.source!==addresses.destination);
        const delayed = await oldPage.evaluate(async () => {
            const api = window.EveWorkspaceMetadataGuard;
            const preserved = api.currentSnapshot().workspaces[0].name==='Known predecessor';
            const later = await api.capture({workspaces:[{id:'main',name:'Late predecessor write',subTabs:[]}]},'fixture-old-write');
            return {preserved,later};
        });
        assert.deepEqual(delayed,{preserved:true,later:true});
        await newTrace(originLabel+'-successor-before-reload');
        await hooks.init(newPage, addresses.destination, true);
        const cold = await newPage.evaluate(async () => {
            const api = window.EveWorkspaceMetadataGuard;
            return {name:api.currentSnapshot().workspaces[0].name,status:(await api.inspectSettlement()).status,
                navigation:performance.getEntriesByType('navigation')[0]?.type};
        });
        assert.deepEqual(cold,{name:'Known predecessor',status:'current',navigation:'reload'});
        await oldTrace(originLabel+'-isolated-predecessor');
        return {distinctOrigin,independentStorage:distinctOrigin || !sharedContext,independentMetadataScopes:true,
            interruptedDestinationPreserved:true,
            sourcePreserved:true,latePredecessorWriteIsolated:true,coldSuccessorRecovered:true};
    } finally {
        if (destinationContext!==sourceContext) await destinationContext.close();
        await sourceContext.close();
    }
}

module.exports = {storageBoundary};
