// Guarded AudioFlix persistence with a separate topology journal for recovery.
window.EveAudioflixStateRecovery = window.EveAudioflixStateRecovery || {};
(function () {
    'use strict';
    const ns = window.EveAudioflixStateRecovery;
    if (ns.ready) return;
    const QUARANTINE_SUFFIX = '.corrupt', STRUCTURE_SUFFIX = '.structure-v2', STRUCTURE_VERSION = 3;
    const revisionFloors = new Map(), trackStructures = new Map();
    const text = (value) => String(value ?? '').trim(), clone = (value, fallback) => {
        try { return JSON.parse(JSON.stringify(value)); } catch { return fallback; }
    }, uniq = (values) => [...new Set((values || []).map(text).filter(Boolean))];

    function countEntries(state) {
        if (!state || typeof state !== 'object') return 0;
        return Object.values(state)
            .reduce((total, value) => total + (Array.isArray(value) ? value.length : 0), 0);
    }

    function folderRegistry(state) {
        const source = state && typeof state === 'object' ? state : {};
        return uniq([
            ...(source.musicFolders || []),
            ...(source.music || []).map((item) => item?.folder || item?.card),
            ...(source.musicPortConnections || []).map((entry) => entry?.folder),
            ...(source.musicPlaylists || []).map((entry) => entry?.folder)
        ]);
    }

    function structuralScore(state) {
        if (!state || typeof state !== 'object') return 0;
        const arrays = ['music', 'soundboard', 'ports', 'browserFolders', 'musicPortConnections',
            'musicPlaylists', 'musicGroups', 'musicFolders', 'soundboardGroups', 'musicClassifiers'];
        let score = arrays.reduce((sum, key) => sum + (Array.isArray(state[key]) ? state[key].length : 0), 0);
        score += Object.keys(state.musicGroupMap || {}).length;
        score += Object.keys(state.soundGroupMap || {}).length;
        score += Object.keys(state.musicGroupParents || {}).length;
        score += Object.keys(state.soundGroupParents || {}).length;
        return score;
    }

    function quarantine(key, raw) {
        if (!raw || window.__eveCoreStartupHold) return null;
        const slot = `${key}${QUARANTINE_SUFFIX}`;
        try {
            localStorage.setItem(slot, raw);
            console.warn(`[Audioflix] Unreadable library data preserved at "${slot}" — it was NOT deleted.`);
            return slot;
        } catch (error) {
            console.error('[Audioflix] Could not preserve unreadable library data:', error);
            return null;
        }
    }

    function read(key, { quarantineDamaged = true } = {}) {
        let raw = null;
        try { raw = localStorage.getItem(key); }
        catch { return { state: {}, damaged: true, quarantinedAt: null }; }
        if (!raw) return { state: {}, damaged: false, quarantinedAt: null };
        try {
            const parsed = JSON.parse(raw);
            if (parsed && typeof parsed === 'object') return { state: parsed, damaged: false, quarantinedAt: null };
        } catch {}
        return { state: {}, damaged: true, quarantinedAt: quarantineDamaged ? quarantine(key, raw) : null };
    }

    function musicRef(item, state) {
        const folder = text(item?.folder || item?.card);
        const port = (state?.musicPortConnections || []).find((entry) => (
            folder && text(entry?.folder).toLowerCase() === folder.toLowerCase()
        ));
        return {
            id: text(item?.id),
            title: text(item?.title),
            localPath: text(item?.localPath),
            playlistId: text(item?.playlistId),
            sourceId: text(item?.sourceId),
            portConnectionId: text(port?.id),
            sourceKind: item?.isMusicPort ? 'music-port' : (item?.playlistId ? 'playlist' : 'manual'),
            folder,
            classifiers: uniq(item?.classifiers),
            groups: uniq(state?.musicGroupMap?.[item?.id] || []),
            musicPortGroup: text(item?.musicPortGroup), playbackPolicy: item?.playbackPolicy && typeof item.playbackPolicy === 'object' ? clone(item.playbackPolicy, {}) : undefined
        };
    }

    const REF_FIELDS = ['id', 'title', 'localPath', 'playlistId', 'sourceId', 'portConnectionId', 'sourceKind', 'folder', 'classifiers', 'groups', 'musicPortGroup', 'playbackPolicy'];
    const packStructure = value => ({ ...value, packedMusicRefs: 1, musicRefs: (value.musicRefs || []).map(ref => REF_FIELDS.map(field => ref[field] ?? null)) });
    const encodeLegacyStructure = value => JSON.stringify(packStructure(value));
    const unpackStructure = value => !value || value.packedMusicRefs !== 1 ? value : ({ ...value, musicRefs: (value.musicRefs || []).map(row => Object.fromEntries(REF_FIELDS.map((field, i) => [field, Array.isArray(row) ? row[i] : null]).filter(([,v]) => v !== null))) });

    function captureStructure(state, savedAt = Date.now()) {
        const source = state && typeof state === 'object' ? state : {};
        return {
            schemaVersion: STRUCTURE_VERSION,
            savedAt,
            durabilityRevision: Math.max(0, Number(source.durabilityRevision || 0) || 0),
            durabilityUpdatedAt: Math.max(0, Number(source.durabilityUpdatedAt || 0) || 0),
            ports: clone(source.ports || [], []),
            browserFolders: clone(source.browserFolders || [], []),
            musicPortConnections: clone(source.musicPortConnections || [], []),
            musicPlaylists: clone(source.musicPlaylists || [], []),
            soundboardGroups: uniq(source.soundboardGroups),
            soundGroupParents: clone(source.soundGroupParents || {}, {}),
            musicGroups: uniq(source.musicGroups),
            musicGroupParents: clone(source.musicGroupParents || {}, {}),
            musicFolders: folderRegistry(source),
            musicClassifiers: uniq(source.musicClassifiers),
            localizeScopeDirs: clone(source.localizeScopeDirs || {}, {}),
            portVolumes: clone(source.portVolumes || {}, {}),
            lastAudioflixTab: ['soundboard', 'music', 'piano', 'soundlab', 'router'].includes(source.lastAudioflixTab) ? source.lastAudioflixTab : 'soundboard',
            portHotkeys: (() => { const map = clone(source.portHotkeys || {}, {});
                for (const item of [...(source.soundboard || []), ...(source.music || [])])
                    if (text(item?.id) && text(item?.hotkey) && !Object.prototype.hasOwnProperty.call(map, item.id)) map[item.id] = text(item.hotkey);
                return map; })(),
            exposedPortedSounds: clone(source.exposedPortedSounds || {}, {}),
            scopeBindings: clone(source.scopeBindings || [], []),
            playbackPolicy: clone(source.playbackPolicy || {}, {}), playbackScopePolicies: clone(source.playbackScopePolicies || {}, {}),
            soundGroupMap: clone(source.soundGroupMap || {}, {}),
            soundPlaybackPolicies: Object.fromEntries((source.soundboard || []).filter((item) => text(item?.id) && item?.playbackPolicy && typeof item.playbackPolicy === 'object').map((item) => [text(item.id), clone(item.playbackPolicy, {})])),
            musicRefs: (source.music || []).map((item) => musicRef(item, source))
                .filter((ref) => ref.id && (ref.localPath || ref.sourceId || ref.folder || ref.groups.length || ref.classifiers.length || ref.musicPortGroup || ref.playbackPolicy))
        };
    }

    function writeStructure(key, state) {
        const slot = `${key}${STRUCTURE_SUFFIX}`;
        const structure = captureStructure(state);
        if (window.__eveCoreStartupHold) return { written: false, slot, structure, reason: "Recovery held" };
        try {
            localStorage.setItem(slot, encodeLegacyStructure(structure));
            return { written: true, slot, structure };
        } catch (error) {
            console.warn('[Audioflix] compact structural journal unavailable; the IndexedDB recovery mirror remains the fallback:', error);
            return { written: false, slot, structure, reason: String(error?.message || error) };
        }
    }

    function preferredStructure(legacy, durable) {
        if (!durable) return legacy;
        const oldRevision = Number(legacy?.durabilityRevision || 0), newRevision = Number(durable.durabilityRevision || 0);
        return !legacy || newRevision > oldRevision || (newRevision === oldRevision
            && Number(durable.durabilityUpdatedAt || 0) > Number(legacy.durabilityUpdatedAt || 0)) ? durable : legacy;
    }

    function readStructure(key) {
        const slot = `${key}${STRUCTURE_SUFFIX}`;
        const durable = window.EveAudioflixRecoveryMirror?.peek(key)?.structure;
        try {
            const raw = localStorage.getItem(slot);
            if (!raw) return durable ? clone(durable, null) : null;
            const parsed = unpackStructure(JSON.parse(raw));
            return clone(preferredStructure(parsed && typeof parsed === 'object' ? parsed : null, durable), null);
        } catch {
            return durable ? clone(durable, null) : null;
        }
    }

    // Track only the current per-key structure; detect cross-tab changes.
    function trackStructure(key) {
        const slot = `${key}${STRUCTURE_SUFFIX}`;
        const durable = window.EveAudioflixRecoveryMirror?.peek(key)?.structure;
        let raw;
        try { raw = localStorage.getItem(slot); } catch { if (!durable) { trackStructures.delete(slot); return null; } }
        if (!raw && !durable) { trackStructures.delete(slot); return null; }
        const cached = trackStructures.get(slot);
        if (cached?.raw === raw && cached.durable === durable) return cached;
        trackStructures.delete(slot);
        let structure = null;
        try { structure = unpackStructure(JSON.parse(raw)); } catch { /* Damaged data never reuses stale topology. */ }
        structure = preferredStructure(structure, durable);
        const cache = { raw, durable, structure, ids: new Map(), paths: new Map(), sources: new Map() };
        const refs = Array.isArray(structure?.musicRefs) ? structure.musicRefs : [];
        refs.forEach((ref, rank) => {
            if (!ref || typeof ref !== 'object') return;
            const entry = { ref, rank };
            if (ref.id && !cache.ids.has(ref.id)) cache.ids.set(ref.id, entry);
            const localPath = text(ref.localPath).toLowerCase();
            if (localPath && !cache.paths.has(localPath)) cache.paths.set(localPath, entry);
            const source = ref.playlistId && ref.sourceId ? JSON.stringify([ref.playlistId, ref.sourceId]) : '';
            if (source && !cache.sources.has(source)) cache.sources.set(source, entry);
        });
        if (trackStructures.size >= 8) trackStructures.delete(trackStructures.keys().next().value);
        trackStructures.set(slot, cache);
        return cache;
    }

    function mergeNamed(base, incoming, identity) {
        const out = Array.isArray(base) ? clone(base, []) : [];
        const seen = new Set(out.map((entry) => identity(entry)));
        (Array.isArray(incoming) ? incoming : []).forEach((entry) => {
            const key = identity(entry);
            if (!key || seen.has(key)) return;
            seen.add(key);
            out.push(clone(entry, entry));
        });
        return out;
    }

    function findMusic(items, ref) {
        if (ref.id) {
            const exact = items.find((item) => text(item?.id) === ref.id);
            if (exact) return exact;
        }
        if (ref.localPath) {
            const path = ref.localPath.toLowerCase();
            const exact = items.find((item) => text(item?.localPath).toLowerCase() === path);
            if (exact) return exact;
        }
        if (ref.playlistId && ref.sourceId) {
            const exact = items.find((item) => (
                text(item?.playlistId) === ref.playlistId && text(item?.sourceId) === ref.sourceId
            ));
            if (exact) return exact;
        }
        return null;
    }

    function applyStructureSnapshot(state, structure) {
        if (!state || typeof state !== 'object' || !structure || typeof structure !== 'object') return state;
        state.ports = mergeNamed(state.ports, structure.ports, (entry) => text(entry?.id || entry?.path).toLowerCase());
        state.browserFolders = mergeNamed(state.browserFolders, structure.browserFolders, (entry) => text(entry?.id).toLowerCase());
        state.musicPortConnections = mergeNamed(state.musicPortConnections, structure.musicPortConnections,
            (entry) => text(entry?.id || entry?.folder || entry?.path).toLowerCase());
        state.musicPlaylists = mergeNamed(state.musicPlaylists, structure.musicPlaylists,
            (entry) => text(entry?.id || entry?.url).toLowerCase());
        state.soundboardGroups = uniq([...(state.soundboardGroups || []), ...(structure.soundboardGroups || [])]);
        state.musicGroups = uniq([...(state.musicGroups || []), ...(structure.musicGroups || [])]);
        state.soundGroupParents = { ...(structure.soundGroupParents || {}), ...(state.soundGroupParents || {}) };
        state.musicGroupParents = { ...(structure.musicGroupParents || {}), ...(state.musicGroupParents || {}) };
        const normalizeParents = window.EveAudioflixGroupTree?.normalizeParents;
        if (normalizeParents) {
            state.soundGroupParents = normalizeParents(state.soundboardGroups, state.soundGroupParents);
            state.musicGroupParents = normalizeParents(state.musicGroups, state.musicGroupParents);
        }
        state.musicFolders = uniq([...(state.musicFolders || []), ...(structure.musicFolders || [])]);
        state.musicClassifiers = uniq([...(state.musicClassifiers || []), ...(structure.musicClassifiers || [])]);
        state.localizeScopeDirs = { ...(structure.localizeScopeDirs || {}), ...(state.localizeScopeDirs || {}) };
        state.portVolumes = { ...(structure.portVolumes || {}), ...(state.portVolumes || {}) };
            const restoredKeys = { ...(state.portHotkeys || {}) }, journalKeys = structure.portHotkeys || {}, journalNewer = Number(structure.savedAt || 0) >= Number(state.durabilityUpdatedAt || 0);
        for (const [id, value] of Object.entries(journalKeys))
            if ((value === null || text(value)) && (journalNewer || !text(restoredKeys[id]))) restoredKeys[id] = value;
        state.portHotkeys = restoredKeys; if (['soundboard', 'music', 'piano', 'soundlab', 'router'].includes(structure.lastAudioflixTab) && journalNewer) state.lastAudioflixTab = structure.lastAudioflixTab;
        for (const item of [...(state.soundboard || []), ...(state.music || [])]) {
            const key = text(item?.id), value = restoredKeys[key];
            if (!key) continue;
            if (value === null) item.hotkey = '';
            else if (text(value)) item.hotkey = text(value);
            else if (text(item.hotkey)) restoredKeys[key] = text(item.hotkey);
        }
        state.exposedPortedSounds = { ...(structure.exposedPortedSounds || {}), ...(state.exposedPortedSounds || {}) };
        state.playbackPolicy = { ...(structure.playbackPolicy || {}), ...(state.playbackPolicy || {}) }; state.playbackScopePolicies = { ...(structure.playbackScopePolicies || {}), ...(state.playbackScopePolicies || {}) };
        state.soundGroupMap = { ...(structure.soundGroupMap || {}), ...(state.soundGroupMap || {}) };
        for (const item of state.soundboard || []) {
            const restored = structure.soundPlaybackPolicies?.[text(item?.id)];
            if (restored && typeof restored === 'object' && !item.playbackPolicy) item.playbackPolicy = clone(restored, {}); }
        state.musicGroupMap = state.musicGroupMap || {};

        const music = Array.isArray(state.music) ? state.music : [];
        const idRemap = new Map();
        (structure.musicRefs || []).forEach((ref) => {
            const match = findMusic(music, ref);
            if (!match?.id) return;
            if (ref.id) idRemap.set(ref.id, match.id);
            const groups = uniq([...(state.musicGroupMap[match.id] || []), ...(ref.groups || [])]);
            if (groups.length) state.musicGroupMap[match.id] = groups;
            state.musicGroups = uniq([...(state.musicGroups || []), ...groups]);
            match.classifiers = uniq([...(match.classifiers || []), ...(ref.classifiers || [])]);
            state.musicClassifiers = uniq([...(state.musicClassifiers || []), ...(ref.classifiers || [])]);
            if (!text(match.folder || match.card) && ref.folder) match.folder = match.card = ref.folder;
            if (!text(match.musicPortGroup) && ref.musicPortGroup) match.musicPortGroup = ref.musicPortGroup;
            if (ref.playbackPolicy && typeof ref.playbackPolicy === 'object' && !match.playbackPolicy) match.playbackPolicy = clone(ref.playbackPolicy, {});
        });

        state.scopeBindings = (state.scopeBindings || []).map((binding) => {
            const remapped = idRemap.get(text(binding?.audioId));
            return remapped ? { ...binding, audioId: remapped } : binding;
        });
        const bindings = (structure.scopeBindings || []).map((binding) => {
            const next = clone(binding, binding);
            const remapped = idRemap.get(text(next?.audioId));
            if (remapped) next.audioId = remapped;
            return next;
        });
        state.scopeBindings = mergeNamed(state.scopeBindings, bindings, (entry) => [
            text(entry?.audioType), text(entry?.audioId), text(entry?.scopeType), text(entry?.workspaceId),
            text(entry?.categoryName), text(entry?.folderId), text(entry?.bookmarkId)
        ].join('::').toLowerCase());
        state.musicFolders = folderRegistry(state);
        return state;
    }

    function restoreStructure(key, state) {
        const structure = readStructure(key);
        if (!structure) return state;
        const target = clone(state && typeof state === 'object' ? state : {}, {});
        return applyStructureSnapshot(target, structure);
    }

    function applyTrackStructure(key, state, item, type) {
        if (!state || !item?.id) return false;
        const cache = trackStructure(key), structure = cache?.structure;
        if (!structure) return false;
        if (type === 'sound') {
            const groups = structure.soundGroupMap?.[item.id] || [];
            const playbackPolicy = structure.soundPlaybackPolicies?.[item.id];
            if (!groups.length && !playbackPolicy) return false;
            state.soundGroupMap = state.soundGroupMap || {};
            if (groups.length) state.soundGroupMap[item.id] = uniq([...(state.soundGroupMap[item.id] || []), ...groups]);
            state.soundboardGroups = uniq([...(state.soundboardGroups || []), ...groups]);
            if (playbackPolicy && typeof playbackPolicy === 'object' && !item.playbackPolicy) item.playbackPolicy = clone(playbackPolicy, {});
            return true;
        }
        const source = text(item.playlistId) && text(item.sourceId) ? JSON.stringify([text(item.playlistId), text(item.sourceId)]) : '';
        let match = null;
        for (const candidate of [cache.ids.get(item.id), cache.paths.get(text(item.localPath).toLowerCase()), cache.sources.get(source)]) {
            if (candidate && (!match || candidate.rank < match.rank)) match = candidate;
        }
        const ref = match?.ref;
        if (!ref) return false;
        const synthetic = {
            ...structure,
            musicRefs: [ref],
            scopeBindings: (structure.scopeBindings || []).filter((binding) => text(binding?.audioId) === ref.id)
        };
        applyStructureSnapshot(state, synthetic);
        return true;
    }

    function prefer(primary, fallback, key = '') {
        const root = primary && typeof primary === 'object' ? primary : {};
        const mirror = fallback && typeof fallback === 'object' ? fallback : {};
        const rootRev = Math.max(0, Number(root.durabilityRevision || 0) || 0);
        const mirrorRev = Math.max(0, Number(mirror.durabilityRevision || 0) || 0);
        if (key) revisionFloors.set(key, Math.max(Number(revisionFloors.get(key) || 0), rootRev, mirrorRev));
        // A core-config snapshot with no music must never outrank a populated Audioflix
        // mirror merely because an unrelated config save observed a newer revision number. A
        // deliberate full clear writes the fallback immediately too, so a richer fallback here is
        // evidence of an incomplete/partial rollback, not an intentional empty library.
        const rootMusic = Array.isArray(root.music) ? root.music.length : 0;
        const mirrorMusic = Array.isArray(mirror.music) ? mirror.music.length : 0;
        if ((rootMusic === 0 && mirrorMusic > 0 || (root.soundboard || []).length === 0 && (mirror.soundboard || []).length > 0)
            && structuralScore(mirror) > structuralScore(root)) return mirror;
        if (mirrorRev > rootRev) return mirror;
        if (rootRev > mirrorRev) return root;
        const rootTime = Math.max(0, Number(root.durabilityUpdatedAt || 0) || 0);
        const mirrorTime = Math.max(0, Number(mirror.durabilityUpdatedAt || 0) || 0);
        if (mirrorTime > rootTime) return mirror;
        if (rootTime > mirrorTime) return root;
        const rootScore = structuralScore(root);
        const mirrorScore = structuralScore(mirror);
        if ((rootRev > 0 || mirrorRev > 0) && mirrorScore > rootScore) return mirror;
        if (!rootRev && !mirrorRev && (root.music || []).length === 0 && (mirror.music || []).length > 0
            && mirrorScore > rootScore) return mirror;
        return root;
    }

    function nextRevision(key, state) {
        let floor = Number(revisionFloors.get(key) || 0);
        if (!revisionFloors.has(key)) {
            const fallback = read(key, { quarantineDamaged: false }).state || {};
            const structure = readStructure(key) || {};
            floor = Math.max(
                floor,
                Number(fallback?.durabilityRevision || 0) || 0,
                Number(structure?.durabilityRevision || 0) || 0
            );
        }
        const next = Math.max(floor, Number(state?.durabilityRevision || 0) || 0) + 1;
        revisionFloors.set(key, next);
        return next;
    }

    function validateWrite(state, existing, options = {}) {
        const incoming = countEntries(state);
        if (incoming === 0 && options.allowEmpty !== true) {
            if (existing.damaged) return { written: false, kind: 'guard', reason: 'stored data is unreadable; refusing to overwrite it' };
            if (countEntries(existing.state) > 0) {
                console.warn('[Audioflix] Refused to save an empty library over populated stored data.');
                return { written: false, kind: 'guard', reason: 'empty state would have replaced stored entries' };
            }
        }

        if (options.allowDestructive !== true) {
            const oldKeys = existing.state?.portHotkeys || {}, nextKeys = state?.portHotkeys || {};
            if (Object.entries(oldKeys).some(([id, combo]) => text(combo) && !text(nextKeys[id]) && nextKeys[id] !== null))
                return { written: false, kind: 'guard', reason: 'saved hotkeys cannot be erased by an incomplete write' };
        }
        const existingRev = Math.max(0, Number(existing.state?.durabilityRevision || 0) || 0);
        const incomingRev = Math.max(0, Number(state?.durabilityRevision || 0) || 0);
        if (options.allowDestructive !== true && existingRev > 0 && incomingRev <= existingRev
            && structuralScore(state) < structuralScore(existing.state)
            && (existing.state?.music || []).length > (state?.music || []).length) {
            console.warn('[Audioflix] Refused a stale partial rollback over richer music structure.');
            return { written: false, kind: 'guard', reason: 'stale state would have rolled back richer music structure' };
        }
        return null;
    }

    function write(key, state, options = {}) {
        if (window.__eveCoreStartupHold) return { written: false, kind: "guard", reason: "Recovery held" };
        const rejected = validateWrite(state, read(key), options);
        if (rejected) return rejected;

        writeStructure(key, state);
        if (window.__eveCoreStartupHold) return { written: false, kind: "guard", reason: "Recovery held" };
        try {
            localStorage.setItem(key, JSON.stringify(state));
            revisionFloors.set(key, Math.max(
                Number(revisionFloors.get(key) || 0),
                Number(state?.durabilityRevision || 0) || 0
            ));
            return { written: true, kind: '', reason: '' };
        } catch (error) {
            console.warn('[Audioflix] library write failed:', error);
            return { written: false, kind: 'storage', reason: String(error?.message || error) };
        }
    }

    Object.assign(ns, {
        ready: true,
        read,
        write,
        validateWrite,
        countEntries,
        captureStructure,
        encodeLegacyStructure,
        snapshotStructure: captureStructure,
        writeStructure,
        readStructure,
        applyStructureSnapshot,
        restoreStructure,
        applyTrackStructure,
        prefer,
        nextRevision,
        folderRegistry,
        STRUCTURE_SUFFIX,
        STRUCTURE_VERSION,
        QUARANTINE_SUFFIX
    });
})();
