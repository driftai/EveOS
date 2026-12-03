// Validate and apply a held native terminal promotion inside the owning IndexedDB transaction.
(function () {
    'use strict';
    const journal = 'eve.modular.transaction.pending.v1';
    const audioStage = 'eve.modular.selection.audio.v1';
    const coreKeys = ['eveV22Data', 'eveV22BookmarkFolders', 'eveV22QuickPins', 'eveV22ConstellationDetached',
        'eveV22Config', 'eveLibraryData', 'eveLibraryConnections'].map(key => 'core_' + key);
    const digest = /^[a-f0-9]{64}$/;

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
        const owner = window.IDBStore, sync = window.EveDataStore?._modularSync;
        const reconciling = lease?.decision==='reconcile-native-terminal-admission';
        const slot = 'eve.modular.selection.admission.v1', terminal = 'eve.modular.selection.terminal.v1';
        const stages = ['prepare','core','knowledge','audio'].map(k => 'eve.modular.selection.'+k+'.v1');
        const archive = 'eve.modular.transaction.archive.v1.'+record?.id;
        const mirror = 'audioflix-recovery-v1:eveAudioflixFallbackState';
        const keys = [terminal,archive,journal,...stages,...coreKeys,mirror,mirror+':structure'];
        const current = () => window.IDBStore===owner && window.EveDataStore?._modularSync===sync
            && !!window.__eveCoreStartupHold && sync?.isReviewedSelectionLeaseCurrent?.(lease,record.id,record.backendGeneration)===true
            && stillCurrent()===true;
        try {
            if ((!reconciling && lease?.decision!=='reserve-native-terminal-admission') || typeof verify!=='function' || typeof stillCurrent!=='function'
                || record?.schema!==1 || record.kind!=='native-terminal-admission-reserved' || Object.keys(record).length!==10
                || record.epoch!==2 || !/^[a-f0-9]{32}$/.test(record.id) || typeof record.nonce!=='string' || !/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(record.nonce)
                || ![record.archiveDigest,record.coreDigest,record.hydrationDigest,record.recoveryDigest].every(v=>typeof v==='string'&&digest.test(v))
                || !current()) return false;
            const sealed = Object.freeze({...record}), db = await owner.init();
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
                        if (reconciling && (!read.result || Object.keys(read.result).length!==10
                            || !Object.keys(sealed).every(k=>Object.hasOwn(read.result,k)&&read.result[k]===sealed[k]))) return;
                        const view=Object.fromEntries(rows.map(r=>[r.key,r.count.result===1?{present:true,value:r.read.result}:{present:false}]));
                        const marker=view[terminal].value;
                        if (marker?.schema!==1 || marker.kind!=='native-selection-terminal' || marker.id!==sealed.id
                            || marker.epoch+1!==sealed.epoch || marker.archiveDigest!==sealed.archiveDigest
                            || marker.coreDigest!==sealed.coreDigest || view[archive].value?.evidenceDigest!==sealed.archiveDigest) return;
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
