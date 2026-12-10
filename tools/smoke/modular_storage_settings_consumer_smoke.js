'use strict';
// Offline Settings consumer contracts; the native UFS settings lane owns real HTTP proof.
const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const { test } = require('node:test');
const root = path.resolve(__dirname, '../..');
const storeBase = 'js/modules/features/modular-state-sync/modular-state-sync.';
const modalBase = 'js/modules/modals/modal-settings.modular.';
function fixture(status = { signature: 'legacy', fileCount: 1 }) {
    const fields = new Map(Object.entries({ modularStorePathInput: { value: 'new-root' }, modularStoreCreateIfMissing: { checked: false },
        modularLayerPathInput: { value: 'new-backup' }, modularLayerScope: { value: 'store' } }));
    let observed = status, saved = 0, picker = 0, confirms = 0, accepted = true, selected = 'old-root', sync = true, pull = true;
    const toasts = [], requests = [], config = { modularStateRootPath: 'old-root', modularLayerPath: 'old-backup' };
    const ns = { sharedReady: true, engineReady: true, apiReady: true, state: {}, constants: {}, init() {},
        isHttpContext: () => ctx.location.protocol === 'http:', isEnabled: () => false, hasTransactionJournalFence: () => false,
        getRemoteStatus: async () => { if (observed instanceof Error) throw observed; return observed; },
        requestJson: async (url, opts) => {
            requests.push({ url, method: opts?.method || 'GET', body: opts?.body });
            if (url.includes('/pick-folder')) return { ok: true, payload: { ok: true, path: 'picked-root' } };
            if (url.includes('/path')) {
                if (opts?.method === 'POST') selected = JSON.parse(opts.body).path;
                return { ok: true, payload: { ok: true, activePath: selected, rootPath: selected, layerPath: selected, selection:{layer:'store'}, status: observed } };
            }
            throw Error('unexpected request');
        }, pullRemoteState: async () => true, pushLocalState: async () => true, captureStateHash: () => 'legacy-hash',
        syncNow: async () => { if (sync instanceof Error) throw sync; return sync; }, pullNow: async () => pull };
    const ctx = vm.createContext({ URLSearchParams, console, location: { protocol:'http:', reload() {} }, config,
        document:{readyState:'complete',getElementById:id=>fields.get(id)||null},
        EveDataStore:{_modularSync:ns}, setTimeout:()=>0, saveConfig:()=>saved++, showToast:(message,kind)=>toasts.push({message,kind}),
        showConfirm:async()=>{confirms++;return accepted;}, activateDataPackFolderFromPicker:async()=>{picker++;return {ok:false,canceled:true};} });
    ctx.window=ctx;
    for (const file of [storeBase+'engine.sync.js',storeBase+'api.store.js',storeBase+'core.js',modalBase+'store.path.js',modalBase+'ui.js',modalBase+'store.actions.js']) {
        vm.runInContext(fs.readFileSync(path.join(root,file),'utf8'),ctx,{filename:file});
    }
    // The offline legacy tests exercise consumer dispatch, not the old disk backend.
    ns.pullRemoteState = async () => true; ns.pushLocalState = async () => true;
    return {ctx,ns,api:ctx.EveDataStore.ModularSync,config,fields,requests,toasts, get saved(){return saved;},get picker(){return picker;},get confirms(){return confirms;},
        setStatus:v=>observed=v,setSync:v=>sync=v,setPull:v=>pull=v,setAccepted:v=>accepted=v,
        posts:()=>requests.filter(r=>r.method==='POST'),last:()=>toasts.at(-1)?.kind};
}
test('recognized legacy advisory enables only legacy mode',async()=>{const h=fixture();assert.equal(await h.api.getStoreOperationMode(),'legacy');});
test('missing malformed unknown and rejected status hold',async()=>{for(const status of [null,{}, {signature:' '},{protocol:'future',signature:'x'},new Error('offline')])assert.equal(await fixture(status).api.getStoreOperationMode(),'held');});
test('transaction mode is sticky and downgrade is held',async()=>{const h=fixture({protocol:'transaction-v3'});assert.equal(await h.api.getStoreOperationMode(),'transaction-v3');h.setStatus({signature:'old'});assert.equal(await h.api.getStoreOperationMode(),'held');assert.equal((await h.api.setStorePath('other')).ok,false);assert.equal(h.posts().length,0);});
test('path observation latches transaction mode before later status downgrade',async()=>{const h=fixture({protocol:'transaction-v3'});assert.equal((await h.api.getStorePath()).ok,true);h.setStatus({signature:'old'});assert.equal((await h.api.getStorePath()).ok,false);assert.equal(await h.api.getStoreOperationMode(),'held');});
test('legacy confirmed typed path uses server API and saves only after success',async()=>{const h=fixture();await h.ctx.applyModularStorePath();assert.equal(h.confirms,2);assert.equal(h.posts().length,1);assert.equal(h.posts()[0].url,'/api/eve-state/modular/path');assert.equal(h.config.modularStateRootPath,'new-root');assert.equal(h.saved,1);assert.equal(h.last(),'success');assert.equal(h.picker,0);});
test('legacy blank path uses server picker not local activation',async()=>{const h=fixture();h.fields.get('modularStorePathInput').value='';await h.ctx.applyModularStorePath();assert.deepEqual(h.posts().map(x=>x.url),['/api/eve-state/modular/pick-folder','/api/eve-state/modular/path']);assert.equal(h.config.modularStateRootPath,'picked-root');assert.equal(h.picker,0);});
test('HTTP selection cancellation does not dispatch selection',async()=>{const h=fixture();h.setAccepted(false);await h.ctx.applyModularStorePath();assert.equal(h.posts().length,0);assert.equal(h.saved,0);});
test('HTTP fallback does not run when API absent',async()=>{const h=fixture();h.ctx.EveDataStore.ModularSync=undefined;await h.ctx.applyModularStorePath();await h.ctx.pullModularStateNow();assert.equal(h.picker,0);assert.equal(h.posts().length,0);});
test('file mode retains local picker and path preference behavior',async()=>{const h=fixture();h.ctx.location.protocol='file:';h.ctx.saveSettingsModularStorePathDraft();h.ctx.saveSettingsModularLayerPathDraft();assert.equal(h.config.modularStateRootPath,'new-root');assert.equal(h.config.modularLayerPath,'new-backup');assert.equal(h.saved,2);await h.ctx.applyModularStorePath();assert.equal(h.picker,1);});
test('file-mode Store sync does not start or dispatch HTTP work', async () => {
    const h=fixture(), dispatch=()=>assert.fail('file mode attempted remote work');
    h.ctx.location.protocol='file:';
    Object.assign(h.ns,{ensureConfigDefaults(){},isEnabled:()=>true,getRemoteStatus:dispatch,requestJson:dispatch});
    Object.assign(h.ctx,{setInterval:dispatch,addEventListener:dispatch});
    for (const owner of ['engine.runtime.js','api.context.sync.js']) {
        const file=storeBase+owner;
        vm.runInContext(fs.readFileSync(path.join(root,file),'utf8'),h.ctx,{filename:file});
    }
    await h.ns.init();
    h.ns.startPolling();
    assert.equal(await h.ns.contextSyncApi.syncNow(),false);
    assert.equal(await h.ns.contextSyncApi.pullNow(),false);
    assert.equal(h.saved,0);
});
test('boolean and structured successes are distinguished from failures',async()=>{for(const [v,ok] of [[true,true],[{ok:true},true],[false,false],[{ok:false,error:'held'},false],[{},false],[null,false],[new Error('lost ACK'),false]]){const h=fixture();h.setSync(v);await h.ctx.syncModularStateNow();assert.equal(h.last(),ok?'success':'error');}});
test('held load does not imply success or an unchanged remote',async()=>{const h=fixture();h.setPull(false);await h.ctx.pullModularStateNow();assert.equal(h.last(),'warning');assert.match(h.toasts.at(-1).message,/unverified|not verified|No verified/);});
test('HTTP root and destination drafts never persist config',async()=>{const h=fixture();h.ctx.saveSettingsModularStorePathDraft();h.ctx.saveSettingsModularLayerPathDraft();await h.ctx.refreshModularStorePathFromServer();assert.equal(h.saved,0);assert.equal(h.config.modularStateRootPath,'old-root');assert.equal(h.config.modularLayerPath,'old-backup');});
