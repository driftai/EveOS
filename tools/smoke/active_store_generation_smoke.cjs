'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');
const {fixturePage} = require('../fixtures/storage/statement_callbacks.cjs');
const {verifyStatementProtocol} = require('../fixtures/storage/statement_protocol_controls.cjs');

const ENTRY = 'eve.modular.selection.admission.v1';
const PREFIX = 'eve.modular.selection.admission-history.v1.';
const PROTOCOL = 'eveos.store.active-fixture.v1';
const DB = 'eveos-isolated-active-generation-fixture';
const OUT = path.resolve(__dirname,'../../data/runtime/smoke-results/active-store-generation.json');

async function open(context,url) {
    const page = await fixturePage(context);
    await page.goto(url);
    await page.evaluate(async ({DB,ENTRY,PREFIX,PROTOCOL}) => {
        const db = await new Promise((resolve,reject) => {
            const request = indexedDB.open(DB,1);
            request.onupgradeneeded = () => request.result.createObjectStore('fixture');
            request.onsuccess = () => resolve(request.result);
            request.onerror = () => reject(request.error);
        });
        const credentials = new Map();
        const equal = (a,b) => JSON.stringify(a)===JSON.stringify(b);
        const digest = async record => {
            const bytes = new TextEncoder().encode(JSON.stringify(record));
            return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),
                value=>value.toString(16).padStart(2,'0')).join('');
        };
        function run(mode, keys, apply) {
            return new Promise(resolve => {
                const tx = db.transaction('fixture',mode,mode==='readwrite'?{durability:'strict'}:undefined);
                const store = tx.objectStore('fixture'), result = {};
                let outcome = false, remaining = keys.length;
                tx.oncomplete = () => resolve(outcome);
                tx.onabort = () => resolve(false);
                for (const key of keys) {
                    const request=store.get(key);
                    request.onsuccess = () => {
                        result[key] = request.result;
                        if (--remaining===0) outcome=apply(result,store,tx);
                    };
                }
            });
        }
        const read = () => run('readonly',[ENTRY,'owner','companion'],value=>value);
        function init() {
            return run('readwrite',[ENTRY],(value, store) => {
                if (value[ENTRY]) return false;
                store.add({protocol:PROTOCOL,epoch:1,nonce:crypto.randomUUID(),predecessor:null},ENTRY);
                store.put('initial','owner');
                return true;
            });
        }
        async function enroll(protocol, expected) {
            if (protocol!==PROTOCOL) return null;
            const view=await read(), head=view[ENTRY];
            if (head?.protocol!==PROTOCOL || !equal(head,expected)) return null;
            const token=crypto.randomUUID();
            credentials.set(token,head);
            return token;
        }
        function write(token, operation, value, predecessor) {
            const bound=credentials.get(token);
            if (!bound) return false;
            return run('readwrite',[ENTRY,'owner','companion'],(view,store) => {
                if (!equal(view[ENTRY],bound)) return false;
                if (operation==='conditional' && view.owner!==predecessor) return false;
                if (operation==='pair') {
                    store.put(value,'owner'); store.put(value+'-companion','companion');
                } else if (operation==='remove') {
                    store.delete('companion');
                } else if (operation==='direct' || operation==='conditional') {
                    store.put(value,'owner');
                } else return false;
                return true;
            });
        }
        async function advance(expected, payload, interrupt=false, loseAck=false) {
            const pinned=await digest(expected);
            const next={protocol:PROTOCOL,epoch:expected.epoch+1,nonce:crypto.randomUUID(),predecessor:pinned};
            return (await run('readwrite',[ENTRY,PREFIX+expected.epoch,'owner'],(view,store,tx) => {
                if (!equal(view[ENTRY],expected) || view[PREFIX+expected.epoch]) return false;
                store.add({head:expected,owner:view.owner},PREFIX+expected.epoch);
                store.put(next,ENTRY); store.put(payload,'owner'); store.delete('companion');
                if (interrupt) tx.abort();
                return true;
            })) && !loseAck;
        }
        window.activeFixture = {read,enroll,write,advance,init,
            predecessor:epoch=>run('readonly',[PREFIX+epoch],view=>view[PREFIX+epoch])};
    },{DB,ENTRY,PREFIX,PROTOCOL});
    return page;
}

async function examineVersionBoundary(legacy,current) {
    const name=DB+'-version-boundary';
    await legacy.evaluate(name=>new Promise((resolve,reject)=>{
        const request=indexedDB.open(name,1);
        request.onupgradeneeded=()=>request.result.createObjectStore('probe');
        request.onerror=()=>reject(request.error);
        request.onsuccess=()=>{
            window.fixtureV1=request.result;
            window.fixtureV1.onversionchange=event=>{window.fixtureNextVersion=event.newVersion;};
            resolve();
        };
    }),name);
    const upgrading=current.evaluate(name=>new Promise((resolve,reject)=>{
        const request=indexedDB.open(name,2);
        request.onblocked=()=>{window.fixtureUpgradeBlocked=true;};
        request.onupgradeneeded=()=>{window.fixtureUpgradeStarted=true;};
        request.onerror=()=>reject(request.error);
        request.onsuccess=()=>{
            const version=request.result.version;
            request.result.close();
            resolve(version);
        };
    }),name);
    void upgrading.catch(()=>{});
    try {
        await current.waitForFunction(()=>window.fixtureUpgradeBlocked,{},{timeout:5000});
        assert.equal(await current.evaluate(()=>window.fixtureUpgradeStarted),undefined);
        assert.equal(await legacy.evaluate(()=>window.fixtureNextVersion),2);
    } finally {
        await legacy.evaluate(()=>window.fixtureV1.close());
    }
    assert.equal(await upgrading,2);
    const retry = async version=>legacy.evaluate(({name,version})=>new Promise(resolve=>{
        const request=version===null?indexedDB.open(name):indexedDB.open(name,version);
        request.onerror=()=>resolve(request.error.name);
        request.onsuccess=()=>{
            const opened=request.result.version;
            request.result.close();
            resolve(opened);
        };
    }),{name,version});
    assert.equal(await retry(1),'VersionError');
    assert.equal(await retry(null),2);
}

async function proveIsolatedStorage(browser,context,url,label,existing,call) {
    const destination=new URL(url);
    if (label==='http') destination.hostname='localhost';
    const isolated=label==='file' ? await browser.newContext({serviceWorkers:'block'}) : context;
    try {
        if (label==='http') await context.route(destination.href,route=>
            route.fulfill({contentType:'text/html',body:'<!doctype html><title>Owned isolated Store origin</title>'}));
        const protectedPage=await open(isolated,destination.href);
        const before=await call(existing,'read');
        assert.equal((await call(protectedPage,'read'))[ENTRY],undefined);
        assert.equal(await call(protectedPage,'init'),true);
        const admitted=await call(protectedPage,'read');
        assert.equal(admitted[ENTRY].epoch,1);
        assert.notDeepEqual(admitted[ENTRY],before[ENTRY]);
        assert.equal(await call(protectedPage,'advance',admitted[ENTRY],before.owner,true),false);
        assert.deepEqual(await call(protectedPage,'read'),admitted);
        assert.deepEqual(await call(existing,'read'),before);
        assert.equal(await call(protectedPage,'advance',admitted[ENTRY],before.owner),true);
        const successor=await call(protectedPage,'read');
        assert.equal(successor[ENTRY].epoch,2);
        assert.equal(successor.owner,before.owner);
        const recovered=await open(isolated,destination.href);
        assert.deepEqual(await call(recovered,'read'),successor);
        assert.deepEqual(await call(recovered,'predecessor',1),{head:admitted[ENTRY],owner:admitted.owner});
        const token=await call(existing,'enroll',PROTOCOL,before[ENTRY]);
        assert.equal(await call(existing,'write',token,'direct','legacy-boundary-control'),true);
        assert.deepEqual(await call(recovered,'read'),successor);
        assert.equal((await call(existing,'read')).owner,'legacy-boundary-control');
        return {interruptedCopyPreserved:true,independentSuccessor:true,coldRecovery:true,oldOriginWriteIsolated:true};
    } finally {
        if (label==='file') await isolated.close();
    }
}

async function examine(browser,url,label) {
    const context = await browser.newContext({serviceWorkers:'block'});
    const call = (page,method,...args) => page.evaluate(({method,args})=>activeFixture[method](...args),{method,args});
    try {
        await context.route('**/*',route=>route.request().url()!==url ? route.abort()
            : label==='file' ? route.continue() : route.fulfill({contentType:'text/html',body:'<!doctype html><title>Owned active generation fixture</title>'}));
        const a=await open(context,url), b=await open(context,url), cases=[];
        const delegatedCallback=()=>2;
        assert.equal(await a.evaluate(delegatedCallback),2);
        assert.equal(await call(a,'init'),true);
        const initialized=await call(a,'read'), first=initialized[ENTRY];
        const token=await call(a,'enroll',PROTOCOL,first);
        assert.equal(await call(a,'enroll','legacy-fixture',first),null);
        assert.equal(await call(b,'write',token,'direct','wrong-context'),false);
        assert.equal(await call(b,'write','forged','remove'),false);
        assert.deepEqual(await call(b,'read'),initialized);
        assert.equal(await call(b,'predecessor',1),undefined);
        cases.push('protocol-context-and-forgery');
        assert.equal(await call(a,'write',token,'direct','durable'),true);
        const beforeConditional=await call(b,'read');
        assert.equal(await call(a,'write',token,'conditional','unexpected','different'),false);
        assert.deepEqual(await call(b,'read'),beforeConditional);
        assert.equal(await call(a,'write',token,'conditional','checked','durable'),true);
        assert.equal(await call(a,'write',token,'pair','paired'),true);
        assert.equal((await call(b,'read')).companion,'paired-companion');
        assert.equal(await call(a,'write',token,'remove'),true);
        const beforeAbort=await call(b,'read');
        assert.deepEqual(beforeAbort,{[ENTRY]:first,owner:'paired',companion:undefined});
        cases.push('active-direct-conditional-paired-removal');
        assert.equal(await call(a,'advance',first,'partial',true),false);
        assert.deepEqual(await call(b,'read'),beforeAbort);
        assert.equal(await call(b,'predecessor',1),undefined);
        cases.push('interrupted-transition-atomic');
        const winners=await Promise.all([call(a,'advance',first,'a-winner'),call(b,'advance',first,'b-winner')]);
        assert.equal(winners.filter(Boolean).length,1);
        const second=await call(b,'read');
        assert.equal(second[ENTRY].epoch,2);
        assert.equal(second.owner,winners[0]?'a-winner':'b-winner');
        assert.equal(second.companion,undefined);
        const previous={head:first,owner:beforeAbort.owner};
        assert.deepEqual(await call(a,'predecessor',1),previous);
        for (const operation of ['direct','conditional','pair','remove']) {
            assert.equal(await call(a,'write',token,operation,'stale',second.owner),false);
            assert.deepEqual(await call(b,'read'),second);
        }
        assert.equal(await call(a,'enroll',PROTOCOL,first),null);
        assert.deepEqual(await call(b,'predecessor',1),previous);
        assert.equal(await call(b,'predecessor',2),undefined);
        cases.push('competing-successor-and-delayed-old-writer');
        assert.equal(await call(b,'advance',second[ENTRY],'paired',false,true),false);
        const cold=await open(context,url);
        const recovered=await call(cold,'read');
        assert.equal(recovered[ENTRY].epoch,3);
        assert.equal(recovered.owner,'paired');
        assert.equal(recovered.companion,undefined);
        assert.deepEqual(await call(cold,'predecessor',1),previous);
        assert.deepEqual(await call(cold,'predecessor',2),{head:second[ENTRY],owner:second.owner});
        const enrolled=await call(cold,'enroll',PROTOCOL,recovered[ENTRY]);
        assert.equal(await call(cold,'write',enrolled,'direct','after-cold-hydration'),true);
        assert.deepEqual(await call(b,'read'),{...recovered,owner:'after-cold-hydration'});
        cases.push('lost-ack-cold-hydration-and-rollback-as-successor');
        await examineVersionBoundary(a,b);
        cases.push('version-upgrade-quiescence-and-unversioned-open');
        const isolation=await proveIsolatedStorage(browser,context,url,label,cold,call);
        cases.push(label==='http' ? 'distinct-http-origin-isolation' : 'separate-browser-context-isolation');
        return {origin:label,cases,isolation};
    } finally { await context.close(); }
}

async function main() {
    const collectorControls=await verifyStatementProtocol();
    const dir=fs.mkdtempSync(path.join(os.tmpdir(),'eveos-active-generation-fixture-'));
    const file=path.join(dir,'active.html');
    fs.writeFileSync(file,'<!doctype html><title>Owned active generation fixture</title>');
    let browser;
    try {
        browser=await chromium.launch({headless:true});
        const results=[await examine(browser,'http://127.0.0.1:65433/active-generation-fixture','http'),
            await examine(browser,pathToFileURL(file).href,'file')];
        fs.mkdirSync(path.dirname(OUT),{recursive:true});
        fs.writeFileSync(OUT,JSON.stringify({status:'PASS',scope:'OWNED_FIXTURE_ONLY',
            productionAuthority:'HELD',legacyRawStorageExclusion:'UNPROVEN',collectorControls,results},null,2));
        console.log('ACTIVE_STORE_GENERATION_FIXTURE_PASS '+results.reduce((n,row)=>n+row.cases.length,0));
    } finally {
        try { await browser?.close(); }
        finally {
            fs.unlinkSync(file);
            fs.rmdirSync(dir);
        }
    }
}
main().catch(error=>{console.error('ACTIVE_STORE_GENERATION_FIXTURE_FAIL '+error.message);process.exitCode=1;});
