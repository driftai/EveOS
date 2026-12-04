'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');
const { attachFileFixture } = require('../dex/qualification_browser_capture.cjs');

const root = path.resolve(__dirname,'../..');
const output = path.join(root,'data/runtime/smoke-results');
const fixture = path.join(output,'workspace-metadata-settlement.html');
const evidence = path.join(output,'workspace-metadata-settlement.json');
const origin = 'http://127.0.0.1:65432/workspace-metadata-settlement';
const fixturePage = '<!doctype html><meta charset="utf-8"><title>Workspace metadata fixture</title>';
const modules = ['indexeddb-store','storage.runtime.shared','storage.runtime.backend','storage.runtime.io',
    'workspace-metadata-guard','storage.load'].map(name => path.join(root,'js/modules/core',name+'.js'));

async function init(page, address) {
    await page.goto(address);
    for (const file of modules) {
        await page.addScriptTag(address.startsWith('file:') ? {url:pathToFileURL(file).href} : {path:file});
    }
    await page.evaluate(async () => {
        await IDBStore.init();
        window.__eveCoreDataLoaded = true;
        window.eveState = {links:[]};
    });
}

async function refuseChangedWitness(page, probe) {
    return page.evaluate(async approval => {
        const runtime=EveStorageRuntime, originalGuard=runtime.withAcknowledgedLocalGuard;
        const localKey=Object.keys(localStorage).find(name=>name.startsWith('eveWorkspaceMetadataGuardV2:'));
        const before=localStorage.getItem(localKey);
        let captured, replaced=false, restored=false;
        runtime.withAcknowledgedLocalGuard=async (db,task,intent,key)=>{
            const receiptKey=key+':settlement-v1';
            const receipt=await db.get(receiptKey);
            captured=[db,receiptKey,receipt];
            replaced=await db.set(receiptKey,{...receipt,acknowledged:'0'.repeat(64)});
            return originalGuard(db,task,intent,key);
        };
        let refused;
        try {
            const api=EveWorkspaceMetadataGuard;
            const action=approval===null
                ? api.capture({workspaces:[{id:'main',name:'Paired',subTabs:[]}]},'fixture-paired-receipt')
                : api.reconcileSettlement({...approval,confirmed:true});
            refused=await action===false;
        } finally {
            runtime.withAcknowledgedLocalGuard=originalGuard;
            if (captured) {
                const [db,key,original]=captured;
                restored=await db.set(key,original);
            }
        }
        return {refused,replaced,restored,localPreserved:localStorage.getItem(localKey)===before};
    },probe);
}

async function exerciseRetiredOwner(page) {
    return page.evaluate(async () => {
        const db=window.IDBStore, store=window.EveCoreStorage, runtime=window.EveStorageRuntime;
        const key='core_fixture-wipe-preserve', mirror='eveV22ThemeBoot';
        if (!await db.set(key,'fixture-durable')) throw Error('Fixture setup failed');
        localStorage.setItem(mirror,'fixture-local');
        const inspect=db.inspectSelectionStartup, init=db.init, startup=window.EveCoreStartupAdmission;
        const confirm=window.showConfirm, getStore=window.getCoreStorage;
        let release, entered;
        const barrier=() => {
            const reached=new Promise(resolve => { entered=resolve; });
            const pending=new Promise(resolve => { release=resolve; });
            return {reached,pause:() => { entered(); return pending; }};
        };
        try {
            const theme=barrier();
            db.inspectSelectionStartup=theme.pause;
            const mirroring=store.syncThemeBootConfig({theme:'light'});
            await theme.reached;
            runtime.retireOrdinaryWriteIntents();
            release({ok:true,reason:'journal-absent'});
            const mirrorRefused=await mirroring===false && localStorage.getItem(mirror)==='fixture-local';
            db.inspectSelectionStartup=inspect;

            const wipe=barrier();
            window.EveCoreStartupAdmission=wipe.pause;
            let replacementCalls=0;
            const clearing=store.clearAll();
            await wipe.reached;
            window.IDBStore={clear:async () => { replacementCalls++; return true; }};
            release(true);
            const replacedWipeRefused=await clearing===false && replacementCalls===0;
            window.IDBStore=db;

            const rawWipe=barrier();
            db.init=rawWipe.pause;
            const connection=await init.call(db);
            const clearingRaw=db.clear();
            await rawWipe.reached;
            window.IDBStore={};
            release(connection);
            const delayedDirectWipeRefused=await clearingRaw===false;
            window.IDBStore=db;
            db.init=init;

            const confirmation=barrier();
            window.showConfirm=confirmation.pause;
            window.getCoreStorage=()=>store;
            const confirmedWipe=clearAllData();
            await confirmation.reached;
            window.IDBStore={clear:async () => { replacementCalls++; return true; }};
            release(true);
            const changedConfirmationTargetRefused=await confirmedWipe===false && replacementCalls===0;
            window.IDBStore=db;
            const durablePreserved=await db.get(key)==='fixture-durable';
            return {mirrorRefused,replacedWipeRefused,delayedDirectWipeRefused,changedConfirmationTargetRefused,durablePreserved};
        } finally {
            window.IDBStore=db;
            db.init=init;
            db.inspectSelectionStartup=inspect;
            window.EveCoreStartupAdmission=startup;
            window.showConfirm=confirm;
            window.getCoreStorage=getStore;
        }
    });
}

async function openAfterInterruptedSettlement(context, writer, address, failures) {
    const pending=await writer.evaluate(async () => {
        const api=EveWorkspaceMetadataGuard, set=Storage.prototype.setItem;
        Storage.prototype.setItem=function (key,value) {
            if (key.startsWith('eveWorkspaceMetadataGuardV2:')) throw new DOMException('Fixture mirror held','QuotaExceededError');
            return set.call(this,key,value);
        };
        try {
            const saved=await api.capture({workspaces:[{id:'main',name:'After restart',subTabs:[]}]},'fixture-interrupted');
            return {saved,witness:await api.inspectSettlement()};
        } finally { Storage.prototype.setItem=set; }
    });
    assert.equal(pending.saved,false);
    assert.equal(pending.witness.status,'recoverable');
    await writer.close();
    const reopened=await context.newPage();
    reopened.on('pageerror',error=>failures.push(error.message));
    await init(reopened,address);
    return reopened.evaluate(async approval => {
        const api=EveWorkspaceMetadataGuard, before=api.currentSnapshot().workspaces[0].name;
        const sameWitness=JSON.stringify(await api.inspectSettlement())===JSON.stringify(approval);
        const settled=await api.reconcileSettlement({...approval,confirmed:true});
        const current=api.currentSnapshot().workspaces[0].name;
        return {before,sameWitness,settled,current};
    },pending.witness);
}

async function run(browser,label,address) {
    const context = await browser.newContext();
    const failures = [];
    try {
        if (label === 'http') await context.route('**/*',route => route.request().url()===origin
            ? route.fulfill({status:200,contentType:'text/html',body:fixturePage})
            : route.abort());
        const writer = await context.newPage(), peer = await context.newPage();
        for (const page of [writer,peer]) page.on('pageerror',error => failures.push(error.message));
        const capture=label==='file' && await attachFileFixture(peer,root,'workspace-metadata-settlement');
        await Promise.all([init(writer,address),init(peer,address)]);
        const authored = await writer.evaluate(async () => {
            const api = EveWorkspaceMetadataGuard;
            const config = name => ({workspaces:[{id:'main',name,subTabs:[]}]});
            if (!await api.capture(config('Original'),'fixture-original')) throw Error('Initial capture failed');
            const key = Object.keys(localStorage).find(name => name.startsWith('eveWorkspaceMetadataGuardV2:'));
            const original = localStorage.getItem(key), realSet = Storage.prototype.setItem;
            let refusedWrites = 0;
            Storage.prototype.setItem = function (name,value) {
                if (name===key) {
                    refusedWrites += 1;
                    throw new DOMException('Synthetic lost mirror acknowledgement','QuotaExceededError');
                }
                return realSet.call(this,name,value);
            };
            let saved;
            try { saved = await api.capture(config('Acknowledged'),'fixture-acknowledgement-loss'); }
            finally { Storage.prototype.setItem = realSet; }
            const probe = await api.inspectSettlement();
            const forged = await api.reconcileSettlement({...probe,predecessor:'0'.repeat(64),confirmed:true});
            const unconfirmed = await api.reconcileSettlement(probe);
            const unchanged = localStorage.getItem(key)===original;
            return { saved, refusedWrites, status:probe.status, forged, unconfirmed, unchanged, probe };
        });
        assert.deepEqual({...authored,probe:undefined},{saved:false,refusedWrites:1,status:'recoverable',
            forged:false,unconfirmed:false,unchanged:true,probe:undefined});
        assert.equal(typeof authored.probe.serialized,'undefined');
        const offline = await writer.evaluate(async () => {
            const api = EveWorkspaceMetadataGuard, native = IDBStore.isAvailable;
            const key = Object.keys(localStorage).find(name => name.startsWith('eveWorkspaceMetadataGuardV2:'));
            const before = localStorage.getItem(key);
            IDBStore.isAvailable = () => false;
            try {
                const saved = await api.capture({workspaces:[{id:'main',name:'Offline',subTabs:[]}]},'fixture-offline');
                return {saved,status:(await api.inspectSettlement()).status,preserved:localStorage.getItem(key)===before};
            } finally { IDBStore.isAvailable = native; }
        });
        assert.deepEqual(offline,{saved:false,status:'unavailable',preserved:true});
        assert.deepEqual(await refuseChangedWitness(writer,authored.probe),
            {refused:true,replaced:true,restored:true,localPreserved:true});
        const copies = await Promise.all([writer,peer].map(page =>
            page.evaluate(() => EveWorkspaceMetadataGuard.inspectSettlement())));
        assert.deepEqual(copies,[authored.probe,authored.probe]);
        const succeeded = await Promise.all([writer,peer].map(page => page.evaluate(probe =>
            EveWorkspaceMetadataGuard.reconcileSettlement({...probe,confirmed:true}),authored.probe)));
        assert.equal(succeeded.filter(Boolean).length,1,'only one cooperating context settles');
        const verified = await peer.evaluate(async probe => {
            const api = EveWorkspaceMetadataGuard;
            const stale = await api.reconcileSettlement({...probe,confirmed:true});
            const status = (await api.inspectSettlement()).status;
            const latest = api.currentSnapshot().workspaces[0].name;
            const key = Object.keys(localStorage).find(name => name.startsWith('eveWorkspaceMetadataGuardV2:'));
            const slot = JSON.parse(localStorage.getItem(key)).slots.default;
            const previous = slot.previous.workspaces[0].name;
            const next = await api.capture({workspaces:[{id:'main',name:'Next',subTabs:[]}]},'fixture-next');
            return { stale,status,latest,previous,next };
        },authored.probe);
        assert.deepEqual(verified,{stale:false,status:'current',latest:'Acknowledged',previous:'Original',next:true});
        assert.deepEqual(await refuseChangedWitness(writer,null),
            {refused:true,replaced:true,restored:true,localPreserved:true});
        const ownership = await peer.evaluate(async ()=>{
            const api=EveWorkspaceMetadataGuard, runtime=EveStorageRuntime, original=window.IDBStore;
            const witness=await api.inspectSettlement();
            const recovered=await api.reconcileSettlement({...witness,confirmed:true});
            const latest=api.currentSnapshot().workspaces[0].name;
            const key='core_fixture-owner-intent', old=runtime.captureOrdinaryWriteIntent(key);
            try {
                window.IDBStore=Object.create(original);
                const fresh=runtime.captureOrdinaryWriteIntent(key);
                const staleCurrent=runtime.isOrdinaryWriteIntentCurrent(old,key);
                const freshCurrent=runtime.isOrdinaryWriteIntentCurrent(fresh,key);
                const staleWrite=await window.IDBStore.set(key,'stale',{ordinaryIntent:old});
                const durable=await original.get(key);
                return {recovered,latest,staleCurrent,freshCurrent,staleWrite,durable};
            } finally { window.IDBStore=original; }
        });
        assert.deepEqual(ownership,{recovered:true,latest:'Paired',staleCurrent:false,freshCurrent:true,
            staleWrite:false,durable:undefined});
        const retired=await exerciseRetiredOwner(peer);
        assert.deepEqual(retired,{mirrorRefused:true,replacedWipeRefused:true,delayedDirectWipeRefused:true,
            changedConfirmationTargetRefused:true,durablePreserved:true});
        const cold=await openAfterInterruptedSettlement(context,writer,address,failures);
        assert.deepEqual(cold,{before:'Paired',sameWitness:true,settled:true,current:'After restart'});
        assert.deepEqual(failures,[]);
        if (capture) await capture('paired-metadata-and-retired-owners');
        return {origin:label,lossObserved:true,offlinePreserved:true,approvalValidated:true,changedWitnessRefused:true,
            competingWritableContexts:succeeded.length,settledContexts:1,predecessorPreserved:true,replayRefused:true,
            changedWriteReceiptRefused:true,replacementOwnerRefused:true,retiredOwner:retired,coldSettlement:cold};
    } finally { await context.close(); }
}

(async () => {
    fs.mkdirSync(output,{recursive:true});
    fs.writeFileSync(fixture,fixturePage);
    const browser = await chromium.launch({headless:true});
    try {
        const rows = [];
        rows.push(await run(browser,'http',origin));
        rows.push(await run(browser,'file',pathToFileURL(fixture).href));
        fs.writeFileSync(evidence,JSON.stringify({status:'PASS',rows},null,2));
        console.log('WORKSPACE_METADATA_SETTLEMENT_PASS http=1 file=1');
    } catch (error) {
        fs.writeFileSync(evidence,JSON.stringify({status:'FAILED',reason:String(error.stack||error)},null,2));
        throw error;
    } finally { await browser.close(); }
})().catch(error => {
    console.error('WORKSPACE_METADATA_SETTLEMENT_FAIL '+error.message);
    process.exitCode = 1;
});
