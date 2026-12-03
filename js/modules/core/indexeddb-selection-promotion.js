// Validate and apply a held native terminal promotion inside the owning IndexedDB transaction.
(function () {
    'use strict';
    const journal = 'eve.modular.transaction.pending.v1';
    const audioStage = 'eve.modular.selection.audio.v1';
    const coreKeys = ['eveV22Data', 'eveV22BookmarkFolders', 'eveV22QuickPins', 'eveV22ConstellationDetached',
        'eveV22Config', 'eveLibraryData', 'eveLibraryConnections'].map(key => 'core_' + key);
    const digest = /^[a-f0-9]{64}$/;
    const idPattern = /^[a-f0-9]{32}$/;
    const backendPattern = /^v3:[a-f0-9]{64}:[1-9][0-9]{0,17}:[a-f0-9]{64}$/;
    const noncePattern = /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/;
    const reservationFields = ['schema','kind','id','epoch','backendGeneration','archiveDigest','coreDigest','hydrationDigest','recoveryDigest','nonce'];
    const markerFields = ['schema','kind','id','epoch','archiveDigest','coreDigest'];
    const matches = (pattern,value) => typeof value==='string' && pattern.test(value);
    // Capture only own, enumerable data properties; never re-read caller-owned
    // identity across an asynchronous transaction or a reconciliation attempt.
    function exactRecord(value, fields) {
        if (!value || typeof value!=='object' || Reflect.ownKeys(value).length!==fields.length) return null;
        const result = {};
        for (const key of fields) {
            const d = Object.getOwnPropertyDescriptor(value,key);
            if (!d?.enumerable || !Object.hasOwn(d,'value')) return null;
            result[key]=d.value;
        }
        return Object.freeze(result);
    }
    function heldIdentity(value) {
        const r=exactRecord(value,reservationFields);
        return r?.schema===1 && r.kind==='native-terminal-admission-reserved' && r.epoch===2
            && matches(idPattern,r.id) && matches(backendPattern,r.backendGeneration) && matches(noncePattern,r.nonce)
            && [r.archiveDigest,r.coreDigest,r.hydrationDigest,r.recoveryDigest].every(v=>matches(digest,v)) ? r : null;
    }
    function exactPredecessor(value,archive,record) {
        const m=exactRecord(value,markerFields);
        return m?.schema===1 && m.kind==='native-selection-terminal' && m.epoch===1 && m.epoch+1===record.epoch
            && m.id===record.id && m.archiveDigest===record.archiveDigest && m.coreDigest===record.coreDigest
            && archive?.schema===1 && archive.kind==='native-selection-archived' && archive.id===record.id
            && archive.evidenceDigest===record.archiveDigest && archive.seal?.id===record.id
            && archive.seal.generation===record.backendGeneration && archive.capsule?.recoveryDigest===record.recoveryDigest;
    }

    function prepareLegacyOwners(key, value, lease, options) {
        const {insertOnly, backupKey, writes, requireSelectionAdmission, absentKeys, witnesses, stages} = options;
        const sync = window.EveDataStore?._modularSync;
        const current = () => !window.EveAudioflixState && window.EveDataStore?._modularSync === sync
            && sync?.isReviewedSelectionLeaseCurrent?.(lease,value?.id,value?.generation) === true;
        if (lease?.decision !== 'persist-legacy-reviewed-owners' || !current() || !insertOnly
            || backupKey || requireSelectionAdmission || value?.schema !== 1 || !/^[a-f0-9]{32}$/.test(value.id)
            || key !== 'eve.modular.selection.legacy-owner-archive.v1.'+value.id
            || typeof value.targetFingerprint !== 'string' || !/^[1-9][0-9]{0,17}:[a-f0-9]{64}$/.test(value.targetFingerprint)
            || lease.generation.slice(68) !== value.targetFingerprint
            || writes.length !== coreKeys.length || !coreKeys.every(name => writes.some(write => write.key === name))
            || witnesses.length !== writes.length+1 || !witnesses.some(witness => witness.key === journal)
            || ![...stages,'eve.modular.selection.terminal.v1'].every(name => absentKeys.includes(name))) return null;
        return current;
    }

    function prepare(value, lease, options) {
        const { insertOnly, backupKey, writes, requireSelectionAdmission, absentKeys,
            witnesses, blobWitnesses, blobKeys, stages } = options;
        const sync = window.EveDataStore?._modularSync;
        const current = () => window.EveDataStore?._modularSync === sync
            && sync?.isReviewedSelectionLeaseCurrent?.(lease, value?.id, lease?.generation) === true;
        if (lease?.decision !== 'promote-native-terminal' || !current() || !insertOnly
            || backupKey || writes.length || requireSelectionAdmission || absentKeys.length
            || value?.schema !== 1 || value.kind !== 'native-selection-terminal' || value.epoch !== 1
            || Object.keys(value).length !== 6 || !/^[a-f0-9]{32}$/.test(value.id)
            || !digest.test(value.archiveDigest) || !digest.test(value.coreDigest)) return null;
        const required = [journal, ...stages, 'eve.modular.transaction.archive.v1.' + value.id,
            ...coreKeys, ...blobKeys];
        if (witnesses.length !== required.length || blobWitnesses.length !== 2
            || !required.every(key => witnesses.some(witness => witness.key === key))) return null;
        return {
            current,
            commit(store) {
                store.put({ schema: 1, kind: 'clear', id: value.id }, journal);
                for (const stage of stages) store.delete(stage);
            }
        };
    }

    // Blob reads complete outside IndexedDB request callbacks. Keep the single
    // strict write transaction alive briefly, then decide in an active callback.
    function compareAudioBlobs(store, comparisons, commit) {
        if (!comparisons.length) { commit(); return; }
        let accepted;
        const expires = performance.now() + 3000;
        Promise.all(comparisons.map(compare => Promise.resolve().then(compare)))
            .then(results => { accepted = results.every(v => v === true); }, () => { accepted = false; });
        const check = () => {
            if (performance.now() >= expires || accepted === false) return;
            if (accepted === true) commit();
            else store.count(audioStage).onsuccess = check;
        };
        check();
    }

    // Reserve the next generation without granting it. The terminal and archive
    // remain untouched. A held reservation is insert-only, never a writer token.
    async function reserveHeldAdmission(record, lease, verify, stillCurrent) {
        try {
            const sealed=heldIdentity(record);
            if (!sealed || typeof verify!=='function' || typeof stillCurrent!=='function') return false;
            const owner=window.IDBStore, sync=window.EveDataStore?._modularSync;
            const decision=lease?.decision, reconciling=decision==='reconcile-native-terminal-admission';
            if ((!reconciling && decision!=='reserve-native-terminal-admission')
                || lease.id!==sealed.id || lease.generation!==sealed.backendGeneration) return false;
            const slot='eve.modular.selection.admission.v1', terminal='eve.modular.selection.terminal.v1';
            const stages=['prepare','core','knowledge','audio'].map(k=>'eve.modular.selection.'+k+'.v1');
            const archive='eve.modular.transaction.archive.v1.'+sealed.id;
            const mirror='audioflix-recovery-v1:eveAudioflixFallbackState';
            const keys=[terminal,archive,journal,...stages,...coreKeys,mirror,mirror+':structure'];
            const hold=window.__eveCoreStartupHold;
            const current=()=>window.IDBStore===owner && window.EveDataStore?._modularSync===sync
                && !!hold && window.__eveCoreStartupHold===hold && lease.decision===decision
                && lease.id===sealed.id && lease.generation===sealed.backendGeneration
                && sync?.isReviewedSelectionLeaseCurrent?.(lease,sealed.id,sealed.backendGeneration)===true && stillCurrent()===true;
            if (!current()) return false;
            const db=await owner.init();
            if (!current()) return false;
            return await new Promise(resolve => {
                const tx = db.transaction('keyval','readwrite',{durability:'strict'}), store = tx.objectStore('keyval');
                let written=false;
                tx.oncomplete=()=>resolve(written);
                tx.onabort=tx.onerror=()=>resolve(false);
                const rows=keys.map(key=>({key,count:store.count(key),read:store.get(key)}));
                const count=store.count(slot), read=store.get(slot);
                read.onsuccess=()=>{
                    try {
                        if (count.result!==(reconciling?1:0) || !current() || rows.some(r=>![0,1].includes(r.count.result))) return;
                        const existing=reconciling ? heldIdentity(read.result) : null;
                        if (reconciling && (!existing || !reservationFields.every(k=>existing[k]===sealed[k]))) return;
                        const view=Object.fromEntries(rows.map(r=>[r.key,r.count.result===1?{present:true,value:r.read.result}:{present:false}]));
                        if (!exactPredecessor(view[terminal].value,view[archive].value,sealed)) return;
                        // Revalidate the exact core, archive and mirror bodies from this transaction.
                        compareAudioBlobs(store,[()=>verify(view)],()=>{
                            try { if (current()) { if (!reconciling) store.add(sealed,slot); written=true; } }
                            catch { tx.abort(); }
                        });
                    } catch { tx.abort(); }
                };
            });
        } catch { return false; }
    }

    window.EveIndexedDbSelectionPromotion = Object.freeze({ prepare, prepareLegacyOwners, compareAudioBlobs, reserveHeldAdmission });
})();
