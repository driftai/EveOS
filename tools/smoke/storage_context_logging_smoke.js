/**
 * storage_context_logging_smoke.js
 *
 * A single search logged "StorageManager: Context set to [...]" several hundred times.
 *
 * Scoped cache reads and writes wrap every operation in a push/pop: set the context to the category
 * being read, do the work, then restore the previous one. Each half logged unconditionally. Worse,
 * the two halves differ only in case -- normalizeCategoryName lowercases, the restored value does
 * not -- so the log alternated [NewTest] / [newtest] forever without anything actually changing.
 *
 * Hundreds of console.log calls during one search is not free with devtools attached, and it buried
 * every other message in the log.
 *
 * The fix is deliberately narrow: only the LOGGING is suppressed. The assignment still happens
 * whenever the value differs at all, because getScopedStorageValue in api-manager-prefs.js compares
 * the context case-SENSITIVELY -- normalising what gets stored would quietly move it onto its
 * manual-prefix branch. Same keys either way, but not a change worth making silently.
 */
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..', '..');
const SOURCE = 'js/modules/features/scraper/storage/storage-manager.js';

function assert(condition, message) {
    if (!condition) throw new Error('ASSERT FAILED: ' + message);
}

function loadManager() {
    const logs = [];
    const persisted = new Map();
    const sandbox = {
        console: { log: (m) => logs.push(String(m)), warn() {}, error() {} },
        localStorage: { getItem: key => persisted.get(key) ?? null,
            setItem: (key,value) => persisted.set(key,String(value)), removeItem: key => persisted.delete(key) },
        CustomEvent: function () {},
        setTimeout, clearTimeout
    };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    vm.runInContext(fs.readFileSync(path.join(ROOT,SOURCE),'utf8'),sandbox,{filename:SOURCE});
    // The module prints its own init line on load; only context lines are under test here.
    const contextLines = () => logs.filter((line) => line.includes('Context set to'));
    return {
        manager: sandbox.StorageManager,
        sandbox,
        logs: { get length() { return contextLines().length; }, at: (i) => contextLines()[i] }
    };
}

async function verifyKnowledgeOwnership() {
    const {manager,sandbox} = loadManager(), writes = [];
    const key = 'global_wikiCacheStore';
    const cache = sandbox.localStorage;
    const active = new WeakMap();
    const db = {
        async set(name,value,options) { writes.push([name,value,options.ordinaryIntent]); return true; },
        async remove(name,options) { writes.push([name,'remove',options.ordinaryIntent]); return true; }
    };
    sandbox.IDBStore = db;
    sandbox.EveStorageRuntime = {
        captureOrdinaryWriteIntent(name) {
            const intent = {};
            active.set(intent,{name,owner:sandbox.IDBStore});
            return intent;
        },
        isOrdinaryWriteIntentCurrent(intent,name) {
            const original = active.get(intent);
            return original?.name===name && original.owner===sandbox.IDBStore;
        },
        withAcknowledgedLocalGuard(owner,task,intent,name) {
            return owner===sandbox.IDBStore && this.isOrdinaryWriteIntentCurrent(intent,name) && task();
        }
    };
    let resolve;
    manager._waitForIndexedDb = () => new Promise(done => { resolve=done; });
    const deferred = manager.saveHeavyData('wikiCacheStore',{old:true});
    sandbox.IDBStore = {...db};
    resolve(sandbox.IDBStore);
    assert(await deferred===false && writes.length===0,'queued write cannot acquire a replacement owner');
    const delayedRemoval = manager.deleteHeavyData('wikiCacheStore');
    sandbox.IDBStore = db;
    resolve(db);
    assert(await delayedRemoval===false && writes.length===0,'queued removal cannot acquire a replacement owner');
    manager._waitForIndexedDb = async () => db;
    cache.setItem(key,'predecessor');
    assert(await manager.saveHeavyData('wikiCacheStore',{current:true})===true && cache.getItem(key)===null,
        'current owner commits and acknowledges the predecessor');
    assert(active.get(writes[0][2])?.name===key,'durable save receives the original scoped intent');
    cache.setItem(key,'predecessor');
    assert(await manager.deleteHeavyData('wikiCacheStore')===true && cache.getItem(key)===null &&
        active.get(writes[1][2])?.name===key,'current removal keeps the original scoped intent through settlement');
    db.set = async () => { cache.setItem(key,'newer predecessor'); return true; };
    assert(await manager.saveHeavyData('wikiCacheStore',{current:true})===false &&
        cache.getItem(key)==='newer predecessor','acknowledgment cannot delete a changed mirror');
}

async function main() {
    const { manager, logs } = loadManager();

    // ---- a real change is still reported; you must be able to see the context move ----
    manager.setCategoryContext('Root');
    manager.setCategoryContext('NewTest');
    assert(logs.length === 2, `a genuine context change is logged (got ${logs.length})`);
    assert(logs.at(1).includes('NewTest'), 'the new context appears in the line');

    // ---- the push/pop dance around 200 cache operations must stay quiet ----
    const before = logs.length;
    for (let i = 0; i < 200; i += 1) {
        manager.setCategoryContext('newtest');          // push (normalizeCategoryName lowercases)
        manager.setCategoryContext('NewTest');          // pop  (restores the original casing)
    }
    assert(logs.length === before,
        `400 scoped push/pops that change no storage prefix log nothing (got ${logs.length - before})`);

    // ---- ...but the value is still tracked exactly, for the case-sensitive comparison ----
    assert(manager.categoryContext === 'NewTest',
        'the exact casing is preserved, so getScopedStorageValue keeps taking its loadData branch');
    manager.setCategoryContext('newtest');
    assert(manager.categoryContext === 'newtest',
        'a differing value is still assigned even when it is only a case change');

    // ---- and both casings resolve to one storage key, which is why suppressing is safe ----
    assert(manager._getPrefixedKey('wikiEntries') === 'newtest_wikiEntries',
        'the prefix is lowercased, so the alternating casings addressed the same key all along');

    // ---- a genuinely new category speaks up again ----
    const quiet = logs.length;
    manager.setCategoryContext('Another Card');
    assert(logs.length === quiet + 1, 'moving to a different category is reported');
    assert(manager._getPrefixedKey('wikiEntries') === 'another_card_wikiEntries',
        'whitespace still normalises to underscores in the key');

    // ---- null restore (no previous context) must not throw ----
    manager.setCategoryContext(null);
    assert(manager.categoryContext === null, 'clearing the context is allowed');
    assert(manager._getPrefixedKey('wikiEntries') === 'global_wikiEntries',
        'a cleared context falls back to the global prefix rather than crashing');

    await verifyKnowledgeOwnership();
    console.log('STORAGE_CONTEXT_LOGGING_SMOKE_OK');
}

main().catch(error=>{ console.error(error.message); process.exitCode=1; });
