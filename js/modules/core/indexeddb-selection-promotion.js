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

    window.EveIndexedDbSelectionPromotion = Object.freeze({ prepare, prepareLegacyOwners, compareAudioBlobs });
})();
