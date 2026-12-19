'use strict';
const assert = require('node:assert/strict');
async function verifyIndexedDbContracts(page) {
    return page.evaluate(async () => {
        const db=window.IDBStore;
        const connection=await db.init();
        const key='core_eveV22Data', pending='eve.modular.transaction.pending.v1';
        const id='a'.repeat(32), archive='eve.modular.transaction.archive.v1.'+id;
        const expected='v3:'+'b'.repeat(64)+':absent';
        const fence='eve.modular.transaction.v3-seen';
        const record={schema:1,kind:'save',id,expected,wire:'{"fixture":true}'};
        const cases=[];
        const check=(name,outcome)=>{
            if (!outcome) throw Error('IndexedDB fixture '+name);
            cases.push(name);
        };
        const raw = (puts, deletes=[])=>new Promise((resolve,reject)=>{
            const tx=connection.transaction('keyval','readwrite'), store=tx.objectStore('keyval');
            tx.oncomplete=resolve;
            tx.onabort=()=>reject(tx.error);
            for (const [name,value] of Object.entries(puts)) store.put(value,name);
            for (const name of deletes) store.delete(name);
        });
        try {
            check('ready',db.getStatus().ready && db.isAvailable());
            check('stored-undefined',await db.set(key,undefined) && await db.hasKey(key) &&
                await db.get(key)===undefined && await db.hasKey('missing')===false);
            const snapshot=await db.readSelectionCoreSnapshot({
                terminalId:id,includeKnowledge:true,includeAudio:true,includeMirrors:true});
            check('snapshot-presence',snapshot[key]?.present && Object.hasOwn(snapshot[key],'value') &&
                snapshot[key].value===undefined && snapshot[archive]?.present===false &&
                snapshot['eve.modular.selection.audio.v1']?.present===false &&
                snapshot['eve.modular.selection.knowledge.v1']?.present===false &&
                snapshot['audioflix-recovery-v1:eveAudioflixFallbackState:structure']?.present===false);
            check('snapshot-invalid-id',await db.readSelectionCoreSnapshot({terminalId:'wrong'})===null);
            check('prepare-conditional-backup',await db.set(key,'old') && await db.set('fixture-witness','token'));
            const plan={backupKey:'fixture-backup:1',backupPrefix:'fixture-backup:',backupLimit:1,
                absentKeys:['fixture-blocker'],witnesses:[{key:'fixture-witness',accept:value=>value==='token'}]};
            check('conditional-backup',await db.setIf(key,'new',value=>value==='old',plan) &&
                await db.get(key)==='new' && await db.get(plan.backupKey)==='old');
            check('conditional-backup-limit',await db.setIf(key,'overflow',()=>true,
                {...plan,backupKey:'fixture-backup:2'})===false &&
                await db.get(key)==='new' && !await db.hasKey('fixture-backup:2'));
            const pair=await db.readPair(key,plan.backupKey);
            check('readonly-pair-is-exact',pair[key].present && pair[key].value==='new' &&
                pair[plan.backupKey].present && pair[plan.backupKey].value==='old' && await db.readPair(key,key)===null);
            const makeEntries=Object.fromEntries;
            try {
                Object.fromEntries=function (entries) {
                    const mapped=makeEntries(entries);
                    if (Object.hasOwn(mapped,key) && Object.hasOwn(mapped,plan.backupKey))
                        throw Error('Fixture failed to materialize the acknowledged snapshot');
                    return mapped;
                };
                check('failed-readonly-materialization-leaves-records-intact',await db.readPair(key,plan.backupKey)===null &&
                    await db.get(key)==='new' && await db.get(plan.backupKey)==='old');
                check('unaffected-readonly-pair-still-materializes',
                    (await db.readPair(key,'fixture-witness'))['fixture-witness'].value==='token');
            } finally {Object.fromEntries=makeEntries;}
            const first={key:'fixture-pair:a',value:undefined}, second={key:'fixture-pair:b',value:'other'};
            check('pair-atomic',await db.insertPairIfAbsent(first,second,()=>true) &&
                await db.hasKey(first.key) && await db.get(second.key)==='other');
            check('pair-replay-preserves-undefined',await db.insertPairIfAbsent(first,{key:'fixture-pair:c',value:1},()=>true)===false &&
                !await db.hasKey('fixture-pair:c') && await db.remove(second.key) && !await db.hasKey(second.key));
            check('pair-error-rolls-back',await db.insertPairIfAbsent(second,{key:'fixture-pair:c',value:()=>{}},()=>true)===false &&
                !await db.hasKey(second.key) && !await db.hasKey('fixture-pair:c'));
            await raw({[pending]:record});
            check('ordinary-recovery-journal',(await db.inspectSelectionStartup()).reason==='nonselection-recovery' &&
                await db.set('fixture-recovery',true,{requireSelectionAdmission:true}));
            const clear={schema:1,kind:'clear',id};
            await raw({[pending]:clear});
            check('clear-journal',(await db.inspectSelectionStartup()).reason==='journal-clear');
            const count=IDBObjectStore.prototype.count;
            try {
                IDBObjectStore.prototype.count=function (candidate) {
                    if (candidate===archive) throw Error('Fixture interrupted the archive read');
                    return count.call(this,candidate);
                };
                check('interrupted-archive-read-holds-inspection',(await db.inspectSelectionStartup()).reason==='journal-unverified' &&
                    (await db.get(pending)).kind==='clear');
            } finally {IDBObjectStore.prototype.count=count;}
            await raw({[archive]:record});
            check('nonselection-archive',(await db.inspectSelectionStartup()).reason==='nonselection-archive' && await db.clear()===false);
            await raw({[archive]:{...record,wire:'{' }});
            check('malformed-archive-is-preserved',(await db.inspectSelectionStartup()).reason==='selection-or-invalid-archive' &&
                await db.remove(archive)===false && (await db.get(archive)).wire==='{');
            await raw({[pending]:undefined},[archive]);
            check('unverified-journal',(await db.inspectSelectionStartup()).reason==='journal-unverified');
            await raw({},[pending]);
            localStorage.setItem(fence,'1');
            check('missing-fenced-journal',await db.clear()===false &&
                await db.set('fixture-blocked',true,{requireSelectionAdmission:true})===false &&
                window.__eveCoreStartupHold?.reason==='missing-fenced-journal' &&
                !await db.hasKey('fixture-blocked') && await db.hasKey(key));
            await raw({[pending]:clear});
            window.__eveCoreStartupHold=null;
            check('confirmed-clear-empties-owned-fixture',await db.clear() && (await db.keys()).length===0);
            localStorage.removeItem(fence);
            check('uncloneable-write-is-aborted',await db.set('invalid',()=>{})===false &&
                !await db.hasKey('invalid'));
            check('uncloneable-guarded-write-is-aborted',
                await db.set('invalid-guarded',()=>{},{requireSelectionAdmission:true})===false &&
                !await db.hasKey('invalid-guarded'));
            check('conditional-duplicate-key-refused',await db.setIf(key,'invalid',()=>true,{absentKeys:[key]})===false &&
                !await db.hasKey(key));
            check('durable-sentinel',await db.set(key,'durable'));
            const knowledge='fixture_wikiCacheStore', runtime=window.EveStorageRuntime;
            const retired=runtime.captureOrdinaryWriteIntent(knowledge);
            check('guarded-knowledge-write',await db.set(knowledge,'current',{ordinaryIntent:retired}));
            runtime.retireOrdinaryWriteIntents();
            check('retired-knowledge-remove-refused',await db.remove(knowledge,{ordinaryIntent:retired})===false &&
                await db.get(knowledge)==='current');
            check('current-knowledge-remove',await db.remove(knowledge,
                {ordinaryIntent:runtime.captureOrdinaryWriteIntent(knowledge)})===true && !await db.hasKey(knowledge));
            const manager=window.StorageManager, alias='fixture_wikiEntries', keyName='global_'+alias;
            const waitForDb=manager._waitForIndexedDb;
            const submitted={entries:['original']};
            let release;
            manager._waitForIndexedDb=()=>new Promise(resolve=>{ release=()=>resolve(db); });
            try {
                const stale=manager.saveHeavyData(alias,{entries:['stale']});
                runtime.retireOrdinaryWriteIntents();
                release();
                check('manager-retired-alias-refused',await stale===false && !await db.hasKey(keyName));
                const current=manager.saveHeavyData(alias,submitted);
                submitted.entries.push('edited after queueing');
                release();
                check('manager-alias-snapshot-persisted',await current===true &&
                    JSON.stringify(await db.get(keyName))==='{"entries":["original"]}');
                const remove=manager.deleteHeavyData(alias);
                runtime.retireOrdinaryWriteIntents();
                release();
                check('manager-retired-alias-removal-refused',await remove===false && await db.hasKey(keyName));
            } finally {
                manager._waitForIndexedDb=waitForDb;
                await db.remove(keyName);
            }
            check('manager-compatibility-durable-roundtrip',await manager.saveToCacheStore({entries:['fixture']}) &&
                (await manager.loadFromCacheStore()).entries[0]==='fixture' && await manager.deleteHeavyData('wikiCacheStore'));
            const importKeys=['test_import_wikiEntries','test_import_wikiCategories'];
            const batch=importKeys.map(key=>({key,value:'original',intent:runtime.captureOrdinaryWriteIntent(key)}));
            check('managed-import-commits-together',await db.setKnowledgeBatch(batch) &&
                (await Promise.all(importKeys.map(key=>db.get(key)))).every(value=>value==='original'));
            localStorage.setItem(importKeys[0],JSON.stringify('original'));
            check('managed-import-matching-legacy-copy-preserved',await db.setKnowledgeBatch(batch) &&
                localStorage.getItem(importKeys[0])===JSON.stringify(await db.get(importKeys[0])));
            localStorage.setItem(importKeys[1],'legacy predecessor');
            check('managed-import-refusal-keeps-both-sections',await db.setKnowledgeBatch(batch.map(row=>({...row,value:'new'})))===false &&
                (await Promise.all(importKeys.map(key=>db.get(key)))).every(value=>value==='original'));
            localStorage.removeItem(importKeys[1]);
            localStorage.removeItem(importKeys[0]);
            check('managed-import-transaction-aborts-all-puts',await db.setKnowledgeBatch([
                {...batch[0],value:'must roll back'}, {...batch[1],value:()=>{}}
            ])===false && (await Promise.all(importKeys.map(key=>db.get(key)))).every(value=>value==='original'));
            runtime.retireOrdinaryWriteIntents();
            check('managed-import-retired-batch-refused',await db.setKnowledgeBatch(batch)===false &&
                (await Promise.all(importKeys.map(key=>db.get(key)))).every(value=>value==='original'));
            const [keepKey,dropKey]=importKeys;
            const row=(key,operation)=>({key,intent:runtime.captureOrdinaryWriteIntent(key),...operation});
            const mixed=(value)=>[row(dropKey,{remove:true}),row(keepKey,{value})];
            const neighbor='test_import_other_wikiEntries';
            await db.set(neighbor,'unrelated');
            try {
                localStorage.setItem(dropKey,JSON.stringify('original'));
                check('scoped-replace-legacy-delete-conflict-held',await db.setKnowledgeBatch(mixed('new'))===false
                    && await db.get(dropKey)==='original' && await db.get(keepKey)==='original');
                localStorage.removeItem(dropKey);
                check('scoped-replace-cross-scope-held',await db.setKnowledgeBatch([row(dropKey,{remove:true}),
                    row(neighbor,{value:'not allowed'})])===false && await db.get(neighbor)==='unrelated');
                check('scoped-replace-write-failure-rolls-back-delete',await db.setKnowledgeBatch(mixed(()=>{}))===false
                    && await db.get(dropKey)==='original' && await db.get(keepKey)==='original');
                const stale=mixed('stale');
                runtime.retireOrdinaryWriteIntents();
                check('scoped-replace-stale-intent-held',await db.setKnowledgeBatch(stale)===false
                    && await db.get(dropKey)==='original' && await db.get(keepKey)==='original');
                check('scoped-replace-commits-exact-scope',await db.setKnowledgeBatch(mixed('new'))
                    && !await db.hasKey(dropKey) && await db.get(keepKey)==='new' && await db.get(neighbor)==='unrelated');
            } finally {
                localStorage.removeItem(dropKey);
                await Promise.all([...importKeys,neighbor].map(key=>db.remove(key)));
            }
            const restore=window.EveDataStore.applyKnowledgeState, scope='reviewed_import', [restoreKey,retained,missing]=
                ['wikiEntries','wikiCategories','wikiCacheStore'].map(field=>scope+'_'+field);
            const candidate={scopedStorage:{[scope]:{wikiCategories:['restored']}}};
            const reviewed={confirmed:true,before:{wikiEntries:['before'],wikiCategories:['before']}};
            const apply=()=>restore(candidate,scope,reviewed);
            try {
                await db.set(restoreKey,['before']); await db.set(retained,['before']);
                Object.defineProperty(navigator,'locks',{value:undefined,configurable:true});
                try { check('reviewed-restore-requires-selection-lock',await apply()===false &&
                    await db.setKnowledgeBatch([row(restoreKey,{remove:true})])===false && await db.hasKey(restoreKey)); }
                finally { delete navigator.locks; }
                await db.set(missing,undefined);
                check('reviewed-restore-refuses-unlisted-predecessor',await apply()===false
                    && await db.hasKey(restoreKey) && await db.hasKey(missing));
                await db.remove(missing);
                const alias=scope.toUpperCase()+'_wikiCategories'; localStorage.setItem(alias,JSON.stringify(['restored']));
                try { check('reviewed-restore-holds-legacy-alias',await apply()===false && await db.hasKey(restoreKey)); }
                finally { localStorage.removeItem(alias); }
                localStorage.setItem(retained,JSON.stringify(['restored']));
                check('reviewed-restore-holds-legacy-mirror',await apply()===false && await db.hasKey(restoreKey));
                localStorage.removeItem(retained);
                const original=db.setKnowledgeBatch;
                db.setKnowledgeBatch=async function (rows) {
                    const ack=await original.call(this,rows); runtime.retireOrdinaryWriteIntents(); return ack;
                };
                try {
                    check('reviewed-restore-interrupted-handoff',await apply()===false && !await db.hasKey(restoreKey)
                        && (await db.get(retained))?.[0]==='restored');
                } finally { db.setKnowledgeBatch=original; }
                const put=IDBObjectStore.prototype.put, del=IDBObjectStore.prototype.delete;
                try {
                    IDBObjectStore.prototype.put=IDBObjectStore.prototype.delete=()=>{ throw Error('Replay must not mutate'); };
                    check('reviewed-restore-retry-acknowledges-exact-target',await apply()===true);
                } finally { IDBObjectStore.prototype.put=put; IDBObjectStore.prototype.delete=del; }
                await db.set(retained,['newer writer']);
                check('reviewed-restore-retry-refuses-divergence',await apply()===false && (await db.get(retained))[0]==='newer writer');
            } finally {
                localStorage.removeItem(retained);
                await Promise.all([restoreKey,retained,missing].map(key=>db.remove(key)));
            }
            const protectedCache='cache_dex-fixture_wikiEntries', ordinaryCache='cache_dex-fixture_page';
            localStorage.setItem(protectedCache,'known');
            localStorage.setItem(ordinaryCache,'temporary');
            await db.set(protectedCache,'known');
            await db.set(ordinaryCache,'temporary');
            try {
                await window.CCMaintenance.clearPrefixedCache('dex-fixture_');
                check('cache-cleanup-preserves-managed-physical-aliases',localStorage.getItem(protectedCache)==='known' &&
                    await db.get(protectedCache)==='known' && localStorage.getItem(ordinaryCache)===null &&
                    !await db.hasKey(ordinaryCache));
                window.CCMaintenance.clearAllCache();
                check('bulk-cache-cleanup-preserves-managed-aliases',localStorage.getItem(protectedCache)==='known');
            } finally {
                localStorage.removeItem(protectedCache);
                localStorage.removeItem(ordinaryCache);
                await db.remove(protectedCache);
                await db.remove(ordinaryCache);
            }
            const cache='wikiCacheStore', legacyKeys=[cache,'wikiDataStore','wikiEntries','fandomDomains',knowledge];
            for (const name of legacyKeys) if (localStorage.getItem(name)!==null)
                throw Error('Legacy knowledge fixture requires empty storage');
            try {
                const update=(name,change,physical)=>runtime.updateLegacyKnowledge(name,change,physical);
                for (const name of legacyKeys.slice(0,4))
                    check('legacy-save-'+name,await update(name,()=>({keep:1,remove:2})) &&
                        JSON.parse(localStorage.getItem(name)).keep===1);
                check('legacy-selective-delete',await update(cache,value=>({keep:value.keep})) &&
                    localStorage.getItem(cache)==='{"keep":1}');
                check('legacy-clear-preserves-neighbors',await update(cache,()=>({})) &&
                    localStorage.getItem(cache)==='{}' && !!localStorage.getItem('wikiDataStore'));
                check('legacy-scoped-placement',await update(cache,()=>({scoped:1}),knowledge) &&
                    localStorage.getItem(knowledge)==='{"scoped":1}' && localStorage.getItem(cache)==='{}');
                const results=await Promise.all([update(cache,()=>({first:1})),update(cache,()=>({second:2}))]);
                check('legacy-competing-predecessor-refused',results[0]===true && results[1]===false &&
                    localStorage.getItem(cache)==='{"first":1}');
                let queued;
                await navigator.locks.request('eve.modular.selection-resolution.v1',()=>{
                    queued=update(cache,()=>({stale:1}));
                    runtime.retireOrdinaryWriteIntents();
                });
                check('legacy-retired-generation-refused',await queued===false && localStorage.getItem(cache)==='{"first":1}');
                localStorage.setItem(fence,'1');
                check('legacy-migrated-generation-refused',await update(cache,()=>({migrated:1}))===false &&
                    localStorage.getItem(cache)==='{"first":1}');
                localStorage.removeItem(fence);
                await raw({[pending]:record});
                check('legacy-recovery-resumes',await update(cache,()=>({recovered:1})) &&
                    localStorage.getItem(cache)==='{"recovered":1}' && (await db.get(pending)).id===record.id);
                localStorage.setItem(cache,'{');
                check('legacy-malformed-kept',await update(cache,()=>({}))===false && localStorage.getItem(cache)==='{');
                check('legacy-foreign-key-refused',await update('fixture-foreign',()=>({}))===false &&
                    localStorage.getItem('fixture-foreign')===null);
            } finally {
                localStorage.removeItem(fence);
                for (const name of legacyKeys) localStorage.removeItem(name);
                await raw({},[pending]);
            }
            check('conditional-companion-fault-rolls-back',
                await db.setIf(key,'new',value=>value==='durable',
                    {backupKey:'fixture-rollback',companion:{key:'fixture-companion',value:()=>{},accept:()=>true}})===false &&
                await db.get(key)==='durable' && !await db.hasKey('fixture-rollback') &&
                !await db.hasKey('fixture-companion'));
            const audioStage='eve.modular.selection.audio.v1';
            const audioKeys=['audioflix-recovery-v1:eveAudioflixFallbackState','audioflix-recovery-v1:eveAudioflixFallbackState:structure'];
            await raw(Object.fromEntries(audioKeys.map((name,index)=>[name,new Blob(['fixture-audio-'+index])])));
            const options={insertOnly:true,witnesses:audioKeys.map((name,index)=>({key:name,
                accept:value=>value instanceof Blob,acceptExactBlob:async value=>await value.text()==='fixture-audio-'+index}))};
            try {
                const declined={...options,witnesses:[options.witnesses[0],{...options.witnesses[1],acceptExactBlob:async()=>false}]};
                check('blob-witness-refusal-leaves-stage-absent',
                    await db.setIf(audioStage,{receipt:'rejected'},value=>value===undefined,declined)===false &&
                    !await db.hasKey(audioStage));
                const owner=window.EveIndexedDbSelectionPromotion;
                window.EveIndexedDbSelectionPromotion={...owner,compareAudioBlobs(){throw Error('Interrupted fixture witness');}};
                try {
                    check('blob-witness-launch-failure-rolls-back',
                        await db.setIf(audioStage,{receipt:'interrupted'},value=>value===undefined,options)===false &&
                        !await db.hasKey(audioStage));
                } finally {window.EveIndexedDbSelectionPromotion=owner;}
                check('exact-blob-witness-commits-owned-stage',
                    await db.setIf(audioStage,{receipt:'accepted'},value=>value===undefined,options)===true &&
                    (await db.get(audioStage)).receipt==='accepted');
            } finally {await raw({},[audioStage,...audioKeys]);}
            const readLocal=Storage.prototype.getItem;
            Storage.prototype.getItem=function (name) {
                if (name===fence) throw new DOMException('Fixture storage access refused','SecurityError');
                return readLocal.call(this,name);
            };
            try {
                check('unavailable-fence-preserves-durable-record',
                    await db.setIf(key,'blocked',()=>true,{requireSelectionAdmission:true})===false &&
                    await db.clear()===false && await db.get(key)==='durable' &&
                    localStorage.getItem('unrelated-fixture-probe')===null);
            } finally { Storage.prototype.getItem=readLocal; }
            connection.close();
            check('closed-connection-refuses-durable-operations',await db.get(key)===undefined &&
                await db.hasKey(key)===null && (await db.inspectSelectionStartup()).reason==='journal-unavailable' &&
                await db.readPair(key,'fixture-other')===null && await db.readSelectionCoreSnapshot()===null &&
                await db.remove(key)===false &&
                await db.clear()===false && (await db.keys()).length===0 && await db.setIf(key,'new',()=>true)===false);
            const durable=await new Promise((resolve,reject)=>{
                const reopen=indexedDB.open(connection.name,connection.version);
                reopen.onerror=()=>reject(reopen.error);
                reopen.onsuccess=()=>{
                    const fresh=reopen.result;
                    const read=fresh.transaction('keyval').objectStore('keyval').get(key);
                    read.onerror=()=>reject(read.error);
                    read.onsuccess=()=>resolve(read.result);
                    fresh.close();
                };
            });
            check('reopened-preserves-durable-sentinel',durable==='durable');
            return cases;
        } finally {
            localStorage.removeItem(fence);
            connection.close();
        }
    });
}
async function observedOpen(page) {
    return page.evaluate(async ()=>{
        try { await window.IDBStore.init(); return 'opened'; }
        catch (error) { return error.name; }
    });
}
async function verifyRetiredRevisionAfterReload(previous,page,reopen) {
    const original=await previous.evaluate(()=>EveWorkspaceMetadataGuard.currentSnapshot());
    assert.ok(original);
    await reopen();
    const opened=await observedOpen(page);
    const status=await page.evaluate(async()=>{
        const api=IDBStore, metadata=EveWorkspaceMetadataGuard;
        window.__eveCoreDataLoaded=true;
        window.eveState={links:[]};
        return {available:api.isAvailable(),inspect:(await metadata.inspectSettlement()).status,
            current:metadata.currentSnapshot(),snapshot:await api.readSelectionCoreSnapshot(),
            written:await api.set('fixture-post-reload','refuse',{requireSelectionAdmission:true})};
    });
    assert.deepEqual({opened,...status},{opened:'VersionError',available:false,inspect:'unavailable',
        current:original,snapshot:null,written:false});
    return {schemaIncompatible:true,localPredecessorPreserved:true,durableWriteRefused:true};
}
async function readLegacySettlementWitness(page) {
    return page.evaluate(async ()=>{
        const db=window.IDBStore, api=window.EveWorkspaceMetadataGuard;
        const key=(await db.keys()).find(name=>name.endsWith(':settlement-v1'));
        const receipt=await db.get(key);
        if (receipt?.schema!=='eveos.workspace-metadata.settlement.v2') throw Error('Fixture requires an acknowledged receipt');
        const {id,...legacy}=receipt;
        legacy.schema='eveos.workspace-metadata.settlement.v1';
        if (!await db.set(key,legacy)) throw Error('Fixture could not retain the legacy receipt');
        const witness=await api.inspectSettlement();
        if (witness.status!=='recoverable') throw Error('Legacy durable acknowledgment was not recoverable');
        return witness;
    });
}
async function verifyLegacySettlementFaults(page) {
    await page.evaluate(async ()=>{
        const db=window.IDBStore;
        const key=(await db.keys()).find(name=>name.endsWith(':settlement-v1'));
        const local=Object.keys(localStorage).find(name=>name.startsWith('eveWorkspaceMetadataGuardV2:'));
        window.restoreLegacyFixture={key,local,localBytes:localStorage.getItem(local),receipt:await db.get(key),set:db.set};
        db.set=async()=>false;
    });
    try {
        await assert.rejects(readLegacySettlementWitness(page),/could not retain the legacy receipt/);
        await page.evaluate(()=>{
            const original=window.restoreLegacyFixture;
            window.IDBStore.set=original.set;
            localStorage.setItem(original.local,'fixture unreadable predecessor');
        });
        await assert.rejects(readLegacySettlementWitness(page),/acknowledgment was not recoverable/);
    } finally {
        await page.evaluate(async ()=>{
            const original=window.restoreLegacyFixture;
            const db=window.IDBStore;
            db.set=original.set;
            localStorage.setItem(original.local,original.localBytes);
            if (!await db.set(original.key,original.receipt)) throw Error('Fixture original receipt restoration refused');
            delete window.restoreLegacyFixture;
        });
    }
}
async function verifyWorkspaceMetadataReads(page) {
    const snapshots=await page.evaluate(async ()=>{
        const api=EveWorkspaceMetadataGuard, key='eveWorkspaceMetadataGuardV1';
        const local=Object.keys(localStorage).find(name=>name.startsWith('eveWorkspaceMetadataGuardV2:'));
        const predecessor=localStorage.getItem(local);
        localStorage.setItem(key,'{');
        const invalid=!api.status().legacySnapshotAvailable && api.legacySnapshot()===null;
        localStorage.setItem(key,JSON.stringify({latest:{label:'fixture previous generation'}}));
        try {
            const visible=api.status().legacySnapshotAvailable && api.legacySnapshot()?.label==='fixture previous generation';
            let unknown=false;
            try { await api.selectSlot('fixture-missing-slot'); } catch (error) { unknown=error.message==='Unknown datapack slot'; }
            const copy=api.currentSnapshot();
            copy.workspaces[0].name='Uncommitted caller mutation';
            const detached=api.currentSnapshot().workspaces[0].name!==copy.workspaces[0].name;
            return {invalid,visible,unknown,detached,unchanged:localStorage.getItem(local)===predecessor};
        } finally { localStorage.removeItem(key); }
    });
    assert.deepEqual(snapshots,{invalid:true,visible:true,unknown:true,detached:true,unchanged:true});
    const [download,name]=await Promise.all([
        page.waitForEvent('download'),page.evaluate(()=>EveWorkspaceMetadataGuard.download())
    ]);
    assert.equal(download.suggestedFilename(),name);
    const stream=await download.createReadStream();
    const parts=[];
    for await (const bytes of stream) parts.push(bytes);
    const saved=JSON.parse(Buffer.concat(parts).toString('utf8'));
    const exact=await page.evaluate(()=>JSON.parse(
        localStorage.getItem(Object.keys(localStorage).find(key=>key.startsWith('eveWorkspaceMetadataGuardV2:')))));
    assert.deepEqual(saved,exact);
    await download.delete();
    return {legacyReadOnly:true,malformedLegacyRefused:true,missingSlotRefused:true,detachedSnapshot:true,
        downloadMatchesCommittedMirror:true};
}
module.exports={verifyIndexedDbContracts,observedOpen,verifyRetiredRevisionAfterReload,readLegacySettlementWitness,
    verifyLegacySettlementFaults,verifyWorkspaceMetadataReads};
