'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');
const {fixturePage: openFixturePage} = require('../fixtures/storage/statement_callbacks.cjs');
const { browserFixtureCapture } = require('../dex/qualification_browser_capture.cjs');
const {verifyIndexedDbContracts,observedOpen,verifyRetiredRevisionAfterReload,readLegacySettlementWitness,
    verifyLegacySettlementFaults,verifyWorkspaceMetadataReads} = require('../fixtures/storage/indexeddb_contracts.cjs');
const {exerciseEmptyMetadata,exerciseRejectedSettlementInputs,verifyWithoutPageLocation} = require('../fixtures/storage/workspace_metadata_inputs.cjs');
const {storageBoundary,reviewedRestoreAfterTabLoss} = require('../fixtures/storage/workspace_metadata_isolation.cjs');
const root = path.resolve(__dirname,'../..');
const output = process.env.EVEOS_STORAGE_FIXTURE_OUTPUT ? path.resolve(process.env.EVEOS_STORAGE_FIXTURE_OUTPUT) :
    path.join(root,'data/runtime/smoke-results');
const fixture = path.join(output,'workspace-metadata-settlement.html');
const evidence = path.join(output,'workspace-metadata-settlement.json');
const origin = 'http://127.0.0.1:65432/workspace-metadata-settlement';
const fixturePage = '<!doctype html><meta charset="utf-8"><title>Workspace metadata fixture</title>';
const modules = ['indexeddb-selection-promotion','indexeddb-store','storage.runtime.shared','storage.runtime.backend','storage.runtime.io',
    'workspace-metadata-guard','storage.load'].map(name => path.join(root,'js/modules/core',name+'.js'));
modules.push(...['scraper/storage/storage-manager','scraper/storage/cache-core-components/cc-maintenance',
    ...['capture.clone','capture','apply.shared','native-reservation'].map(name=>'data-state/data-state.'+name)].map(name=>path.join(root,'js/modules/features',name+'.js')));
const scriptPaths=new Map(modules.map(file=>['/'+path.relative(root,file).split(path.sep).join('/'),file]));

async function loadScripts(page,address,reload=false) {
    await (reload ? page.reload() : page.goto(address));
    const urls=address.startsWith('file:') ? modules.map(file=>pathToFileURL(file).href) :
        [...scriptPaths.keys()].map(name=>new URL(name,address).href);
    for (const url of urls) await page.addScriptTag({url});
}
function routeOwnedFixture(context, addresses=[origin]) {
    const origins=new Set(addresses.map(address=>new URL(address).origin));
    return context.route('**/*',route=>{
        const url=route.request().url();
        if (addresses.includes(url)) return route.fulfill({status:200,contentType:'text/html',body:fixturePage});
        const request=new URL(url);
        const file=origins.has(request.origin) && scriptPaths.get(request.pathname);
        return file ? route.fulfill({path:file,contentType:'text/javascript; charset=utf-8'}) : route.abort();
    });
}

async function init(page,address,reload=false) {
    await loadScripts(page,address,reload);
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
            replaced=await db.set(receiptKey,{...receipt,id:'0'.repeat(32)});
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
            const replacement={clear:async () => { replacementCalls++; return true; }};
            const clearing=store.clearAll();
            await wipe.reached;
            window.IDBStore=replacement;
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
            window.IDBStore=replacement;
            release(true);
            const changedConfirmationTargetRefused=await confirmedWipe===false && replacementCalls===0;
            window.IDBStore=db;
            const durablePreserved=await db.get(key)==='fixture-durable';
            const replacementControl=await replacement.clear()===true && replacementCalls===1;
            return {mirrorRefused,replacedWipeRefused,delayedDirectWipeRefused,changedConfirmationTargetRefused,durablePreserved,replacementControl};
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

async function openAfterInterruptedSettlement(context, writer, address, failures, capture,label) {
    const pending=await writer.evaluate(async () => {
        const api=EveWorkspaceMetadataGuard, set=Storage.prototype.setItem;
        Storage.prototype.setItem=function (key,value) {
            if (key.startsWith('eveWorkspaceMetadataGuardV2:')) throw new DOMException('Fixture mirror held','QuotaExceededError');
            return set.call(this,key,value);
        };
        sessionStorage.setItem('dex-metadata-unrelated-control','ok');
        try {
            const saved=await api.capture({workspaces:[{id:'main',name:'After restart',subTabs:[]}]},'fixture-interrupted');
            return {saved,witness:await api.inspectSettlement()};
        } finally { Storage.prototype.setItem=set; }
    });
    assert.equal(pending.saved,false);
    assert.equal(pending.witness.status,'recoverable');
    if (label==='file') {
        await verifyLegacySettlementFaults(writer);
        pending.witness=await readLegacySettlementWitness(writer);
    }
    await capture.writer(label+'-writer');
    await writer.close();
    const reopened=await openFixturePage(context);
    reopened.on('pageerror',error=>failures.push(error.message));
    await reopened.goto(address);
    const collect=await capture.outcome.attach(reopened,address);
    await init(reopened,address,true);
    const settled=await reopened.evaluate(async approval => {
        const api=EveWorkspaceMetadataGuard, before=api.currentSnapshot().workspaces[0].name;
        const sameWitness=JSON.stringify(await api.inspectSettlement())===JSON.stringify(approval);
        const settled=await api.reconcileSettlement({...approval,confirmed:true});
        const current=api.currentSnapshot().workspaces[0].name;
        return {before,sameWitness,settled,current,navigation:performance.getEntriesByType('navigation')[0]?.type};
    },pending.witness);
    await collect(label+'-reopened');
    return settled;
}
async function exerciseDatasetGuard(page) {
    return page.evaluate(async ()=>{
        const api=EveWorkspaceMetadataGuard, state=window.eveState;
        const config={workspaces:[{id:'main',name:'Main',subTabs:[{id:'owned',name:'Owned',groupId:'team',subTabs:[]}]}],
            sidebarGroups:[{id:'team',name:'Team'}],sidebarManualOrder:{root:[],parents:{}}};
        window.eveState={config,links:[{workspace:'owned'}]};
        try {
            const adopted=await api.adoptCurrent('Fixture dataset');
            const overview=api.status(), listed=api.slots().some(slot=>slot.id===adopted.id && slot.active);
            const invalidGroup=await api.capture({...config,sidebarGroups:[]},'invalid-group');
            window.eveState.links=[{workspace:'missing'}];
            const invalidBookmark=await api.capture(config,'invalid-bookmark');
            window.eveState.links=[];
            const shrink=await api.capture(config,'suspicious-bookmark-loss');
            const preserved=api.currentSnapshot().bookmarkCount===1 &&
                api.status().lastBlocked.startsWith('Suspicious shrink');
            const selected=await api.selectSlot('default');
            return {adopted:adopted.workspaceNodes===2 && adopted.bookmarks===1,
                listed,slotSelected:overview.slotId===adopted.id,invalidGroup,invalidBookmark,shrink,preserved,
                restored:selected.slotId==='default'};
        } finally {window.eveState=state;}
    });
}
async function exerciseVersionChange(page) {
    return page.evaluate(async () => {
        const api=window.IDBStore, runtime=window.EveStorageRuntime, metadata=window.EveWorkspaceMetadataGuard;
        const original=await api.init(), key='core_fixture-wipe-preserve';
        const intent=runtime.captureOrdinaryWriteIntent(key);
        const mirror=Object.keys(localStorage).find(name=>name.startsWith('eveWorkspaceMetadataGuardV2:'));
        const previous=localStorage.getItem(mirror);
        const payload={workspaces:[{id:'main',name:'Committed before reload',subTabs:[]}]};
        const nativeSetIf=api.setIf;
        let replacement, written;
        api.setIf=async function (...args) {
            if (!await nativeSetIf.apply(api,args)) return false;
            written={key:args[0],record:args[1],receipt:args[3].companion};
            replacement=await new Promise((resolve,reject)=>{
                const upgrade=indexedDB.open(original.name,original.version+1);
                upgrade.onerror=()=>reject(upgrade.error);
                upgrade.onblocked=()=>reject(Error('Managed connection did not yield'));
                upgrade.onsuccess=()=>resolve(upgrade.result);
            });
            return true;
        };
        try {
            const settled=await metadata.capture(payload,'fixture-version-succession');
            if (!replacement || !written) throw Error('Fixture did not cross a durable metadata acknowledgment');
            const read = name=>new Promise((resolve,reject)=>{
                const request=replacement.transaction('keyval','readonly').objectStore('keyval').get(name);
                request.onerror=()=>reject(request.error);
                request.onsuccess=()=>resolve(request.result);
            });
            const [retained,record,receipt]=await Promise.all([read(key),read(written.key),read(written.receipt.key)]);
            const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify(receipt)));
            const receiptSha256=Array.from(new Uint8Array(hash),byte=>byte.toString(16).padStart(2,'0')).join('');
            const approval={...receipt,receiptSha256,confirmed:true};
            return {held:window.__eveCoreStartupHold?.reason==='indexeddb-version-changed',
                available:api.isAvailable(),intentCurrent:runtime.isOrdinaryWriteIntentCurrent(intent,key),
                delayedWrite:await api.set(key,'retired',{ordinaryIntent:intent}),retained,
                settled,predecessorPreserved:localStorage.getItem(mirror)===previous,
                pairPreserved:JSON.stringify(record)===JSON.stringify(written.record) &&
                    JSON.stringify(receipt)===JSON.stringify(written.receipt.value),
                staleApproval:await metadata.reconcileSettlement(approval)};
        } finally {
            api.setIf=nativeSetIf;
            replacement?.close();
        }
    });
}
async function exerciseMissingIndexedDb(browser,label,address) {
    const context=await browser.newContext();
    try {
        if (label==='http') await routeOwnedFixture(context);
        await context.addInitScript(()=>Object.defineProperty(window,'indexedDB',{value:undefined,configurable:true}));
        const page=await openFixturePage(context);
        await loadScripts(page,address);
        return await page.evaluate(async()=>{
            window.__eveCoreDataLoaded=true;
            window.eveState={links:[]};
            const api=window.EveWorkspaceMetadataGuard;
            const saved=await api.capture({workspaces:[{id:'main',name:'No IDB',subTabs:[]}]},'fixture-no-indexeddb');
            const local=Object.keys(localStorage).some(key=>key.startsWith('eveWorkspaceMetadataGuardV2:'));
            return {saved,local,status:(await api.inspectSettlement()).status};
        });
    } finally {await context.close();}
}

async function run(browser,label,address,outcome) {
    const context = await browser.newContext();
    const failures = [];
    try {
        if (label === 'http') await routeOwnedFixture(context);
        const writer = await openFixturePage(context), peer = await openFixturePage(context);
        for (const page of [writer,peer]) page.on('pageerror',error => failures.push(error.message));
        const captures=await Promise.all([outcome.attach(writer,address),outcome.attach(peer,address)]);
        await Promise.all([init(writer,address),init(peer,address)]);
        const empty=await exerciseEmptyMetadata(writer);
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
            try {
                sessionStorage.setItem('dex-metadata-unrelated-control','ok');
                saved = await api.capture(config('Acknowledged'),'fixture-acknowledgement-loss');
            }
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
            changedConfirmationTargetRefused:true,durablePreserved:true,replacementControl:true});
        const cold=await openAfterInterruptedSettlement(context,writer,address,failures,{writer:captures[0],outcome},label);
        assert.deepEqual(cold,{before:'Paired',sameWitness:true,settled:true,current:'After restart',navigation:'reload'});
        const rejected=await exerciseRejectedSettlementInputs(peer);
        assert.deepEqual(rejected,{deniedByLock:true,deniedByTransaction:true,deniedOnError:true,malformedPreserved:true,
            malformedReadHeld:true,invalidPayloadsRefused:true,
            durablePreserved:true,localPreserved:true});
        const dataset=await exerciseDatasetGuard(peer);
        assert.deepEqual(dataset,{adopted:true,listed:true,slotSelected:true,invalidGroup:false,invalidBookmark:false,
            shrink:false,preserved:true,restored:true});
        const readContracts=await verifyWorkspaceMetadataReads(peer);
        const versionChange=await exerciseVersionChange(peer);
        assert.deepEqual(versionChange,{held:true,available:false,intentCurrent:false,delayedWrite:false,retained:'fixture-durable',
            settled:false,predecessorPreserved:true,pairPreserved:true,staleApproval:false});
        const withoutDb=await exerciseMissingIndexedDb(browser,label,address);
        assert.deepEqual(withoutDb,{saved:false,local:false,status:'unavailable'});
        assert.deepEqual(failures,[]);
        await captures[1](label+'-peer');
        const reloadPage=await openFixturePage(context);
        await reloadPage.goto(address);
        const collectRetired=await outcome.attach(reloadPage,address);
        const retiredReload=await verifyRetiredRevisionAfterReload(peer,reloadPage,()=>loadScripts(reloadPage,address,true));
        await collectRetired(label+'-retired-reload');
        return {origin:label,lossObserved:true,offlinePreserved:true,approvalValidated:true,changedWitnessRefused:true,
            competingWritableContexts:succeeded.length,settledContexts:1,predecessorPreserved:true,replayRefused:true,
            changedWriteReceiptRefused:true,replacementOwnerRefused:true,retiredOwner:retired,coldSettlement:cold,
            versionChange,retiredReload,withoutDb,empty,rejected,dataset,readContracts};
    } finally { await context.close(); }
}

async function runWithIndexedDbContracts(browser,label,address,capture) {
    const result=await run(browser,label,address,capture);
    const context=await browser.newContext({serviceWorkers:'block'});
    try {
        if (label==='http') await routeOwnedFixture(context);
        const page=await openFixturePage(context);
        const collect=await capture.attach(page,address);
        await init(page,address);
        assert.equal(await observedOpen(page),'opened');
        result.indexedDbContracts=await verifyIndexedDbContracts(page);
        await collect(label+'-indexeddb-contracts');
        return result;
    } finally {await context.close();}
}

(async () => {
    verifyWithoutPageLocation(root);
    fs.mkdirSync(output,{recursive:true});
    fs.writeFileSync(fixture,fixturePage);
    let browser;
    try {
        browser=await chromium.launch({headless:true});
        const rows = [];
        const capture=browserFixtureCapture(root,'workspace-metadata-settlement');
        rows.push(await runWithIndexedDbContracts(browser,'http',origin,capture));
        const file=pathToFileURL(fixture).href;
        rows.push(await runWithIndexedDbContracts(browser,'file',file,capture));
        const hooks={init,route:routeOwnedFixture,attach:(page,address)=>capture.attach(page,address)};
        const isolation={
            http:await storageBoundary(browser,{source:origin,destination:origin.replace(':65432',':65433')},hooks),
            file:await storageBoundary(browser,{source:file,destination:file},hooks),
            sameOriginScopes:await storageBoundary(browser,{source:origin,destination:origin+'-sibling'},hooks)
        };
        const interruptedRestore={http:await reviewedRestoreAfterTabLoss(browser,origin,hooks),file:await reviewedRestoreAfterTabLoss(browser,file,hooks)};
        capture.finish();
        fs.writeFileSync(evidence,JSON.stringify({status:'PASS',rows,isolation,interruptedRestore},null,2));
        console.log('WORKSPACE_METADATA_SETTLEMENT_PASS http=1 file=1');
    } catch (error) {
        fs.writeFileSync(evidence,JSON.stringify({status:'FAILED',reason:String(error.stack||error)},null,2));
        throw error;
    } finally { await browser?.close(); }
})().catch(error => {
    console.error('WORKSPACE_METADATA_SETTLEMENT_FAIL '+error.message);
    process.exitCode = 1;
});
