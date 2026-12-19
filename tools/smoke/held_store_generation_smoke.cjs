'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');
const {fixturePage} = require('../fixtures/storage/statement_callbacks.cjs');

const root = path.resolve(__dirname,'../..');
const lock = 'eve.modular.selection-resolution.v1';
const head = 'eve.modular.selection.admission.v1';
const past = 'eve.modular.selection.admission-history.v1.';
const terminal = 'eve.modular.selection.terminal.v1';
const journal = 'eve.modular.transaction.pending.v1';
const id = 'a'.repeat(32);
const identity = {
    schema:1, kind:'native-terminal-admission-reserved', id, epoch:2,
    backendGeneration:`v3:${'b'.repeat(64)}:2:${'c'.repeat(64)}`,
    archiveDigest:'d'.repeat(64), coreDigest:'e'.repeat(64),
    hydrationDigest:'f'.repeat(64), recoveryDigest:'1'.repeat(64),
    nonce:'12345678-1234-4123-8123-123456789abc'
};

async function load(context,url) {
    const page = await fixturePage(context);
    await page.goto(url);
    for (const file of ['indexeddb-selection-promotion.js','indexeddb-store.js']) {
        await page.addScriptTag({path:path.join(root,'js/modules/core',file)});
    }
    await page.evaluate(async ({lock,head,past}) => {
        let active = null;
        window.EveDataStore = {_modularSync:{
            isReviewedSelectionLeaseCurrent: (lease,id,generation) =>
                lease===active && lease.id===id && lease.generation===generation
        }};
        window.runHeldFixture = (record,decision='advance-native-held-admission',flags={}) =>
            navigator.locks.request(lock,{mode:'exclusive',ifAvailable:true},async heldLock=>{
                if (!heldLock) return false;
                const lease = Object.freeze({decision,id:record.id,generation:record.backendGeneration});
                window.__eveCoreStartupHold = {reason:'fixture-held'};
                active = lease;
                const original = IDBObjectStore.prototype.put;
                const getAllKeys = IDBObjectStore.prototype.getAllKeys;
                window.heldRequestError=null;
                window.heldHistoryScopeObserved=false;
                if (flags.auditHistory) IDBObjectStore.prototype.getAllKeys = function(range,limit) {
                    window.heldHistoryScopeObserved=range?.lower===past && range?.upper===past.slice(0,-1)+'/'
                        && !range.lowerOpen && range.upperOpen && limit===64;
                    return getAllKeys.call(this,range,limit);
                };
                if (flags.abort || flags.requestError) IDBObjectStore.prototype.put = function(value,key) {
                    if (flags.requestError && key===head) {
                        const request=this.add(value,key);
                        request.addEventListener('error',()=>{window.heldRequestError=request.error?.name;});
                        return request;
                    }
                    const result=original.call(this,value,key);
                    if (key===head) this.transaction.abort();
                    return result;
                };
                try {
                    const verify = async view => {
                        if (flags.delay) await new Promise(resolve=>{window.releaseHeldFixture=resolve;});
                        if (flags.loseLease) active=null;
                        return view['eve.modular.transaction.pending.v1']?.value?.kind==='clear';
                    };
                    const result = await window.EveIndexedDbSelectionPromotion.reserveHeldAdmission(record,lease,verify,()=>true);
                    return !flags.loseAck && result;
                } finally {
                    if (flags.abort || flags.requestError) IDBObjectStore.prototype.put=original;
                    if (flags.auditHistory) IDBObjectStore.prototype.getAllKeys=getAllKeys;
                    active=null;
                }
            });
        window.writeOwnedFixtureBytes = async ({put={},remove=[]}) => {
            const db = await IDBStore.init();
            return new Promise((resolve,reject)=>{
                const tx=db.transaction('keyval','readwrite'), store=tx.objectStore('keyval');
                tx.oncomplete=resolve; tx.onabort=()=>reject(tx.error);
                for(const [key,value] of Object.entries(put)) store.put(value,key);
                for(const key of remove) store.delete(key);
            });
        };
        await IDBStore.init();
    },{lock,head,past});
    return page;
}

const submit = (page,record,decision,flags) => page.evaluate(({record,decision,flags}) =>
    window.runHeldFixture(record,decision,flags),{record,decision,flags});
const raw = (page,key) => page.evaluate(key=>IDBStore.get(key),key);
const digest = (page,record) => page.evaluate(value=>EveIndexedDbSelectionPromotion.heldAdmissionDigest(value),record);
const seed = (page,put,remove=[]) => page.evaluate(value=>window.writeOwnedFixtureBytes(value),{put,remove});
async function next(page,record,nonce) {
    return {...record,schema:2,epoch:record.epoch+1,nonce,predecessorDigest:await digest(page,record)};
}

async function exercise(browser,url,label) {
    const context = await browser.newContext({acceptDownloads:false,serviceWorkers:'block'});
    await context.route('**/*', route => route.request().url()===url && url.startsWith('http:')
        ? route.fulfill({contentType:'text/html',body:'<!doctype html><title>Held generation test</title>'})
        : url.startsWith('file:') && route.request().url()===url ? route.continue() : route.abort());
    const cases = [];
    try {
        const a = await load(context,url), b = await load(context,url);
        const archive = 'eve.modular.transaction.archive.v1.'+id;
        await seed(a,{
            [terminal]:{schema:1,kind:'native-selection-terminal',id,epoch:1,archiveDigest:identity.archiveDigest,coreDigest:identity.coreDigest},
            [archive]:{schema:1,kind:'native-selection-archived',id,evidenceDigest:identity.archiveDigest,
                seal:{id,generation:identity.backendGeneration},capsule:{recoveryDigest:identity.recoveryDigest}},
            [journal]:{schema:1,kind:'clear',id},
            'unrelated-owned-fixture':'preserve'
        });
        assert.equal(await submit(a,identity,'reserve-native-terminal-admission',{auditHistory:true}),true);
        assert.equal(await a.evaluate(()=>window.heldHistoryScopeObserved),true);
        assert.equal(await raw(b,'unrelated-owned-fixture'),'preserve');
        cases.push('exact-initial-head');
        const third=await next(a,identity,'12345678-1234-4123-8123-123456789abd');
        const fourth=await next(a,third,'12345678-1234-4123-8123-123456789abe');
        assert.equal(await submit(a,{...third,predecessorDigest:'2'.repeat(64)}),false);
        assert.equal(await submit(a,{...third,epoch:4}),false);
        assert.equal(await submit(a,{...third,nonce:identity.nonce}),false);
        assert.equal(await submit(a,{...third,kind:'native-terminal-admission-active'}),false);
        assert.deepEqual(await raw(a,head),identity);
        assert.equal(await raw(a,past+2),undefined);
        cases.push('forged-skipped-reused-active-refused');

        assert.equal(await submit(a,third,undefined,{loseLease:true}),false);
        assert.deepEqual(await raw(b,head),identity);
        assert.equal(await raw(b,past+2),undefined);
        cases.push('lease-loss-leaves-no-partial-history');
        assert.equal(await submit(a,third,undefined,{abort:true}),false);
        assert.deepEqual(await raw(b,head),identity);
        assert.equal(await raw(b,past+2),undefined);
        cases.push('transaction-abort-restores-head-and-history');
        assert.equal(await submit(a,third,undefined,{requestError:true}),false);
        assert.equal(await a.evaluate(()=>window.heldRequestError),'ConstraintError');
        assert.deepEqual(await raw(b,head),identity);
        assert.equal(await raw(b,past+2),undefined);
        cases.push('native-request-error-rolls-back-head-and-history');
        const writing=submit(a,third,undefined,{delay:true});
        try {
            await a.waitForFunction(()=>typeof window.releaseHeldFixture==='function');
            assert.equal(await submit(b,third),false);
        } finally {
            await a.evaluate(()=>window.releaseHeldFixture?.());
            assert.equal(await writing,true);
        }
        cases.push('competing-context-held');
        assert.deepEqual(await raw(b,past+2),identity);
        assert.deepEqual(await raw(b,head),third);
        assert.equal(await submit(b,third),false);
        cases.push('monotonic-head-and-predecessor-readback');

        assert.equal(await submit(b,fourth,undefined,{loseAck:true}),false);
        assert.deepEqual(await raw(a,past+3),third);
        assert.deepEqual(await raw(a,head),fourth);
        await a.reload();
        await a.close();
        const cold = await load(context,url);
        assert.equal(await submit(cold,fourth,'reconcile-native-terminal-admission'),true);
        assert.deepEqual(await raw(cold,past+2),identity);
        assert.deepEqual(await raw(cold,head),fourth);
        cases.push('lost-ack-cold-reconciliation');
        await seed(cold,{[past+2]:{...identity,nonce:'12345678-1234-4123-8123-123456789abf'}});
        assert.equal(await submit(cold,fourth,'reconcile-native-terminal-admission'),false);
        assert.deepEqual(await raw(cold,head),fourth);
        cases.push('corrupt-ancestor-held');

        const guards = await cold.evaluate(async ({past,head}) => [
            await IDBStore.set(past+2,{}),
            await IDBStore.setIf(past+2,{},()=>true),
            await IDBStore.remove(past+2),
            await IDBStore.insertPairIfAbsent({key:past+2,value:{}},{key:'fixture-unrelated',value:{}},()=>true),
            await IDBStore.remove(head)
        ],{past,head});
        assert.deepEqual(guards,[false,false,false,false,false]);
        await seed(cold,{},[head,terminal]);
        const orphan=await cold.evaluate(async ()=>{
            window.__eveCoreStartupHold=null;
            const startup=await IDBStore.inspectSelectionStartup();
            return [startup.reason,await IDBStore.set('ordinary-fixture',1),await IDBStore.remove('ordinary-fixture')];
        });
        assert.deepEqual(orphan,['terminal-epoch-requires-admission',false,false]);
        assert.ok(await raw(cold,past+2));
        cases.push('protected-history-and-orphan-fence');
        return {label,cases};
    } finally {
        await context.close();
    }
}

(async()=>{
    const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'eve-held-generation-'));
    const html=path.join(tmp,'fixture.html');
    fs.writeFileSync(html,'<!doctype html><title>Held generation test</title>');
    let browser;
    const artifact=path.join(root,'data/runtime/smoke-results/held-store-generation.json');
    try {
        browser=await chromium.launch({headless:true});
        const results=[
            await exercise(browser,'http://127.0.0.1:49141/','routed-http'),
            await exercise(browser,pathToFileURL(html).href,'file')
        ];
        fs.mkdirSync(path.dirname(artifact),{recursive:true});
        fs.writeFileSync(artifact,JSON.stringify({status:'PASS_HELD',browser:browser.version(),results},null,2));
        console.log('HELD_STORE_GENERATION_PASS '+results.reduce((total,row)=>total+row.cases.length,0));
    } finally {
        try { await browser?.close(); }
        finally {
            fs.unlinkSync(html);
            fs.rmdirSync(tmp);
        }
    }
})().catch(error=>{
    console.error('HELD_STORE_GENERATION_FAIL '+String(error.stack).split('\n').slice(0,35).join('\n'));
    process.exitCode=1;
});
