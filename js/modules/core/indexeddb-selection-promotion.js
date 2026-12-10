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
    const successorFields = [...reservationFields,'predecessorDigest'];
    const markerFields = ['schema','kind','id','epoch','archiveDigest','coreDigest'];
    const admissionSlot = 'eve.modular.selection.admission.v1';
    const admissionHistory = 'eve.modular.selection.admission-history.v1.';
    const maxHeldEpoch = 64;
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
        const r=exactRecord(value,reservationFields) || exactRecord(value,successorFields);
        const initial=r?.schema===1 && r.epoch===2 && !Object.hasOwn(r,'predecessorDigest');
        const successor=r?.schema===2 && Number.isSafeInteger(r.epoch) && r.epoch>=3 && r.epoch<=maxHeldEpoch
            && matches(digest,r.predecessorDigest);
        return (initial || successor) && r.kind==='native-terminal-admission-reserved'
            && matches(idPattern,r.id) && matches(backendPattern,r.backendGeneration) && matches(noncePattern,r.nonce)
            && [r.archiveDigest,r.coreDigest,r.hydrationDigest,r.recoveryDigest].every(v=>matches(digest,v)) ? r : null;
    }
    function exactPredecessor(value,archive,record) {
        const m=exactRecord(value,markerFields);
        return m?.schema===1 && m.kind==='native-selection-terminal' && m.epoch===1
            && m.id===record.id && m.archiveDigest===record.archiveDigest && m.coreDigest===record.coreDigest
            && archive?.schema===1 && archive.kind==='native-selection-archived' && archive.id===record.id
            && archive.evidenceDigest===record.archiveDigest && archive.seal?.id===record.id
            && archive.seal.generation===record.backendGeneration && archive.capsule?.recoveryDigest===record.recoveryDigest;
    }

    async function heldAdmissionDigest(record) {
        const sealed=heldIdentity(record);
        if (!sealed) return null;
        const bytes=await window.crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify(sealed)));
        return Array.from(new Uint8Array(bytes),byte=>byte.toString(16).padStart(2,'0')).join('');
    }

    function admissionHistoryRange() {
        if (typeof IDBKeyRange==='undefined') return null;
        return IDBKeyRange.bound(admissionHistory,admissionHistory.slice(0,-1)+'/',false,true);
    }

    function countAdmissionHistory(store) {
        const range=admissionHistoryRange();
        return range && store.count(range);
    }

    const sameHeldScope = (left,right) => ['id','backendGeneration','archiveDigest','coreDigest','hydrationDigest','recoveryDigest']
        .every(key=>left[key]===right[key]);

    async function verifiedHistory(history, head, successor) {
        const seen=new Set();
        let previous=null;
        for (const [index,raw] of [...history,head].entries()) {
            const record=heldIdentity(raw);
            if (!record || record.epoch!==index+2 || !sameHeldScope(record,head) || seen.has(record.nonce)
                || (previous && record.predecessorDigest!==await heldAdmissionDigest(previous))) return false;
            seen.add(record.nonce);
            previous=record;
        }
        return !successor || (successor.epoch===head.epoch+1 && sameHeldScope(head,successor) && !seen.has(successor.nonce)
            && successor.predecessorDigest===await heldAdmissionDigest(head));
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
            const advancing=decision==='advance-native-held-admission', needsHead=reconciling || advancing;
            if ((!needsHead && decision!=='reserve-native-terminal-admission')
                || (!reconciling && sealed.schema!==(advancing?2:1))
                || lease.id!==sealed.id || lease.generation!==sealed.backendGeneration) return false;
            const terminal='eve.modular.selection.terminal.v1';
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
            const historyRange=admissionHistoryRange();
            if (!historyRange) return false;
            const db=await owner.init();
            if (!current()) return false;
            return await new Promise(resolve => {
                const tx = db.transaction('keyval','readwrite',{durability:'strict'}), store = tx.objectStore('keyval');
                let written=false;
                tx.oncomplete=()=>resolve(written);
                tx.onabort=tx.onerror=()=>resolve(false);
                const rows=keys.map(key=>({key,count:store.count(key),read:store.get(key)}));
                // Read only the owned history. The cap is above every valid history
                // length, so overflow still fails the exact-length check below.
                const historyKeys=store.getAllKeys(historyRange,maxHeldEpoch),
                    count=store.count(admissionSlot), read=store.get(admissionSlot);
                read.onsuccess=()=>{
                    try {
                        if (count.result!==(needsHead?1:0) || !current() || rows.some(r=>![0,1].includes(r.count.result))) return;
                        const existing=needsHead ? heldIdentity(read.result) : null;
                        if ((needsHead && !existing) || (reconciling && JSON.stringify(existing)!==JSON.stringify(sealed))) return;
                        const view=Object.fromEntries(rows.map(r=>[r.key,r.count.result===1?{present:true,value:r.read.result}:{present:false}]));
                        if (!exactPredecessor(view[terminal].value,view[archive].value,sealed)) return;
                        const historical=historyKeys.result;
                        if (historical.length!==(existing?existing.epoch-2:0)) return;
                        const ordered=Array.from({length:historical.length},(_,index)=>admissionHistory+(index+2));
                        if (!ordered.every(key=>historical.includes(key))) return;
                        const reads=ordered.map(key=>store.get(key));
                        const finish=()=>{
                            // Keep all body, provenance and authority checks in the same transaction.
                            const checks=[()=>verify(view)];
                            if (existing) checks.push(()=>verifiedHistory(reads.map(req=>req.result),existing,advancing?sealed:null));
                            compareAudioBlobs(store,checks,()=>{
                                try {
                                    if (!current()) return;
                                    if (advancing) {
                                        store.add(existing,admissionHistory+existing.epoch);
                                        store.put(sealed,admissionSlot);
                                    } else if (!reconciling) store.add(sealed,admissionSlot);
                                    written=true;
                                } catch { tx.abort(); }
                            });
                        };
                        if (reads.length) reads.at(-1).onsuccess=finish;
                        else finish();
                    } catch { tx.abort(); }
                };
            });
        } catch { return false; }
    }

    window.EveIndexedDbSelectionPromotion = Object.freeze({prepare,prepareLegacyOwners,compareAudioBlobs,
        reserveHeldAdmission,heldAdmissionDigest,admissionHistoryRange,countAdmissionHistory});
})();
