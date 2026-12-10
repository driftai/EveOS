window.EveAudioflixState = window.EveAudioflixState || {};
(function () {
    'use strict';

    const ns = window.EveAudioflixState;
    if (ns.ready) return;

    const STORAGE_KEY = 'eveAudioflixFallbackState';
    const MAX_SOUNDBOARD = 240;
    const MAX_SCOPE_BINDINGS = 20000;
    const MAX_RECENT = 60;
    let cachedRoot = null, cachedState = null;
    let fallbackState = null;
    let revision = 0;
    let replacementIntent = null;
    const span = name => { try { return window.EveAudioflixDiagnostics?.span?.(name); } catch { return null; } };

    function getConfigRoot() {
        if (window.eveState?.config && typeof window.eveState.config === 'object') return window.eveState.config;
        if (typeof config !== 'undefined' && config && typeof config === 'object') return config;
        return null;
    }

    function fallbackRead() {
        const guard = window.EveAudioflixStateRecovery, recovery = window.EveAudioflixRecoveryMirror;
        const legacy = (recovery?.readLegacy?.(STORAGE_KEY, guard) || guard?.read(STORAGE_KEY))?.state || {};
        const mirror = recovery?.peek(STORAGE_KEY)?.state;
        return mirror && guard ? guard.prefer(legacy, mirror, STORAGE_KEY) : legacy;
    }

    function fallbackWrite(state, options, eager = false) {
        if (eager && options?.allowDestructive === true) replacementIntent = { state, options };
        if (eager && fallbackWriteAsync && window.EveStorageRuntime?.withOrdinaryFallbackGuard) return;
        const guard = window.EveAudioflixStateRecovery;
        if (!guard) {
            console.warn('[Audioflix] recovery guard missing — not persisting, to avoid data loss.');
            return { written: false, kind: 'guard', reason: 'recovery guard not loaded' };
        }
        const projectionDone = span('state:persist:projection'), durable = mutations.durableProjection(state); projectionDone?.(false);
        const mirrorDone = span('state:persist:mirror'), result = guard.write(STORAGE_KEY, durable, options);
        if (result?.written) fallbackState = getConfigRoot() ? fallbackRead() : state;
        mirrorDone?.(result?.written !== true); return result;
    }

    const fallbackWriteAsync = window.EveAudioflixRecoveryMirror?.createWriter({
        key: STORAGE_KEY, fallbackWrite, span, project: state => mutations.durableProjection(state),
        intent: state => replacementIntent?.state === state ? replacementIntent : null,
        accepted(state, intent) {
            fallbackState = getConfigRoot() ? null : state;
            if (replacementIntent === intent) replacementIntent = null;
        }
    });

    const { text, normalizeVolume, id, bool } = window.EveAudioflixStateSchema;

    // Per-item cleaners live in a sibling module and share these coerce/clamp/id primitives.
    const { cleanItem, cleanPort, boundedItems, boundedBindings, cleanPlaybackPolicy, cleanScopePolicies } = window.EveAudioflixStateSchema.create({ text, normalizeVolume, id });
    function normalize(raw, destination = false) {
        const source = raw && typeof raw === 'object' ? raw : {};
        const tree = window.EveAudioflixGroupTree;
        const soundboardGroups = Array.isArray(source.soundboardGroups)
            ? [...new Set(source.soundboardGroups.map((g) => text(g, '')).filter(Boolean))] : [];
        const musicGroups = Array.isArray(source.musicGroups)
            ? [...new Set(source.musicGroups.map((g) => text(g, '')).filter(Boolean))] : [];
        const legacyMusicFocus = text(source.activeFrontendMusicGroup, '');
        const legacyArtist = legacyMusicFocus.startsWith('smart:artist:') ? legacyMusicFocus : '';
        const legacyClassifier = legacyMusicFocus.startsWith('class:') ? legacyMusicFocus : '';
        const soundboard = boundedItems(source.soundboard, 'sound', MAX_SOUNDBOARD), music = boundedItems(source.music, 'music');
        const incomingHotkeys = source.portHotkeys && typeof source.portHotkeys === 'object' && !Array.isArray(source.portHotkeys) ? { ...source.portHotkeys } : {}, catalogHotkeys = { ...incomingHotkeys }; for (const item of [...soundboard, ...music]) if (item.hotkey && !(item.id in catalogHotkeys)) catalogHotkeys[item.id] = item.hotkey;
        const portHotkeys = destination ? window.EveAudioflixHotkeyJournal.projectDestination(source, soundboard, music)?.assignments
            : window.EveAudioflixHotkeyJournal?.reconcile?.(catalogHotkeys) || catalogHotkeys;
        if (!portHotkeys) return null;
        for (const item of [...soundboard, ...music]) {
            if (portHotkeys[item.id] === null) item.hotkey = ''; // Explicit per-item clear tombstone.
            else if (text(portHotkeys[item.id], '')) item.hotkey = text(portHotkeys[item.id], '');
            else if (item.hotkey) portHotkeys[item.id] = item.hotkey;
        }
        return {
            schemaVersion: 3, durabilityRevision: Math.max(0, Number(source.durabilityRevision || 0) || 0), durabilityUpdatedAt: Math.max(0, Number(source.durabilityUpdatedAt || 0) || 0),
            enabled: source.enabled !== false, outputVolume: normalizeVolume(source.outputVolume, 1),
            routeMode: source.nativeRouteDefaultV2Applied === true && ['browser', 'browser-selective', 'vb-cable', 'manual', 'native-bridge'].includes(source.routeMode) ? source.routeMode : 'browser',
            preferredSinkId: source.nativeRouteDefaultV2Applied === true ? text(source.preferredSinkId, '') : '',
            preferredSinkLabel: source.nativeRouteDefaultV2Applied === true ? text(source.preferredSinkLabel, '') : '',
            nativeBridgeEnabled: source.nativeRouteDefaultV2Applied === true && bool(source.nativeBridgeEnabled),
            nativeOutputId: text(source.nativeOutputId, ''),
            nativeOutputLabel: text(source.nativeOutputLabel, ''),
            nativeInputId: text(source.nativeInputId, ''),
            nativeInputLabel: text(source.nativeInputLabel, ''),
            nativeSuppressBrowserPlayback: source.nativeRouteDefaultV2Applied === true && source.nativeSuppressBrowserPlayback === true, nativeRouteDefaultV2Applied: true,
            nativeBridgeBase: text(source.nativeBridgeBase, ''),
            geminiVoicePortEnabled: source.nativeRouteDefaultV2Applied === true && bool(source.geminiVoicePortEnabled),
            geminiVoiceMonitorEnabled: source.geminiVoiceMonitorEnabled !== false,
            geminiVoiceMonitorSinkId: text(source.geminiVoiceMonitorSinkId, ''),
            geminiVoiceMonitorSinkLabel: text(source.geminiVoiceMonitorSinkLabel, ''),
            geminiVoiceMonitorVolume: normalizeVolume(source.geminiVoiceMonitorVolume, 0.75),
            // Mode 2 (Text Brain -> Live Voice) is the DEFAULT conversation mode: the 1M-token
            // text brain does the thinking and holds the relayed EveOS context; the live model
            // just voices its reply. One-time migration: states saved BEFORE this default carried
            // 'direct-live' merely as the old default, so 'direct-live' is only respected once
            // the migration flag exists (i.e. the user re-chose it after the switch).
            geminiConversationMode: source.geminiModeDefaultV2Applied === true
                ? (source.geminiConversationMode === 'direct-live' ? 'direct-live' : 'text-brain-live-voice')
                : 'text-brain-live-voice',
            geminiModeDefaultV2Applied: true,
            soundboard,
            music,
            recentPlays: (Array.isArray(source.recentPlays) ? source.recentPlays : []).slice(-MAX_RECENT),
            ports: (Array.isArray(source.ports) ? source.ports : []).map(cleanPort),
            browserFolders: (Array.isArray(source.browserFolders) ? source.browserFolders : [])
                .map((folder) => ({
                    id: text(folder?.id, ''),
                    nickname: text(folder?.nickname, 'Sound folder'),
                    purpose: folder?.purpose === 'music' ? 'music' : 'sound',
                    addedAt: Number(folder?.addedAt || 0) || 0
                }))
                .filter((folder) => !!folder.id),
            portVolumes: source.portVolumes && typeof source.portVolumes === 'object' ? source.portVolumes : {},
            exposedPortedSounds: source.exposedPortedSounds && typeof source.exposedPortedSounds === 'object' ? source.exposedPortedSounds : {},
            portHotkeys,
            soundboardViewMode: ['backend', 'frontend'].includes(source.soundboardViewMode) ? source.soundboardViewMode : 'backend',
            soundboardGroups,
            soundGroupParents: tree?.normalizeParents?.(soundboardGroups, source.soundGroupParents) || (source.soundGroupParents && typeof source.soundGroupParents === 'object' ? source.soundGroupParents : {}),
            soundGroupMap: source.soundGroupMap && typeof source.soundGroupMap === 'object'
                ? Object.fromEntries(Object.entries(source.soundGroupMap)
                    .map(([k, v]) => [k, Array.isArray(v) ? [...new Set(v.map((g) => text(g, '')).filter(Boolean))] : []])
                    .filter(([, v]) => v.length))
                : {},
            activeFrontendGroup: text(source.activeFrontendGroup, ''),
            musicViewMode: ['backend', 'frontend'].includes(source.musicViewMode) ? source.musicViewMode : 'backend',
            musicPlaylists: (Array.isArray(source.musicPlaylists) ? source.musicPlaylists : [])
                .map((entry) => ({
                    id: text(entry?.id, ''),
                    url: text(entry?.url, ''),
                    playlistId: text(entry?.playlistId, ''),
                    title: text(entry?.title, 'Playlist'),
                    provider: text(entry?.provider, 'youtube'),
                    group: text(entry?.group, ''),
                    folder: text(entry?.folder, ''),
                    owner: text(entry?.owner, ''),
                    description: text(entry?.description, ''),
                    image: text(entry?.image, ''),
                    embedUrl: text(entry?.embedUrl, ''),
                    scrapeSource: text(entry?.scrapeSource, ''),
                    lastSyncedAt: Number(entry?.lastSyncedAt || 0) || 0,
                    trackCount: Number(entry?.trackCount || 0) || 0
                }))
                .filter((entry) => !!entry.id && !!entry.url),
            musicPortConnections: (Array.isArray(source.musicPortConnections) ? source.musicPortConnections : [])
                .map((entry) => ({
                    id: text(entry?.id, ''),
                    path: text(entry?.path, ''),
                    folder: text(entry?.folder, ''),
                    browserFolderId: text(entry?.browserFolderId, ''),
                    browserRootName: text(entry?.browserRootName, ''),
                    lastSyncedAt: Number(entry?.lastSyncedAt || 0) || 0,
                    trackCount: Number(entry?.trackCount || 0) || 0
                }))
                .filter((entry) => !!entry.id && !!entry.path),
            musicFolders: window.EveAudioflixStateRecovery?.folderRegistry?.(source) || [],
            musicGroups,
            musicGroupParents: tree?.normalizeParents?.(musicGroups, source.musicGroupParents) || (source.musicGroupParents && typeof source.musicGroupParents === 'object' ? source.musicGroupParents : {}),
            musicGroupMap: source.musicGroupMap && typeof source.musicGroupMap === 'object'
                ? Object.fromEntries(Object.entries(source.musicGroupMap)
                    .map(([k, v]) => [k, Array.isArray(v) ? [...new Set(v.map((g) => text(g, '')).filter(Boolean))] : []])
                    .filter(([, v]) => v.length))
                : {},
            activeFrontendMusicGroup: (legacyArtist || legacyClassifier) ? '' : legacyMusicFocus,
            activeFrontendMusicArtist: text(source.activeFrontendMusicArtist, legacyArtist),
            activeFrontendMusicClassifier: text(source.activeFrontendMusicClassifier, legacyClassifier),
            activeMusicFolderScope: text(source.activeMusicFolderScope, ''),
            soundLab: window.EveAudioflixSoundLabState?.normalize?.(source.soundLab) || {},
            // "Keep both" duplicate acknowledgements: sorted "idA|idB" pair keys left as separate items.
            dupDismissedPairs: Array.isArray(source.dupDismissedPairs) ? [...new Set(source.dupDismissedPairs.map((p) => text(p, '')).filter(Boolean))].slice(-2000) : [],
            // Manual music classifier definitions (names). Automatic classifiers are derived.
            musicClassifiers: Array.isArray(source.musicClassifiers)
                ? [...new Set(source.musicClassifiers.map((c) => text(c, '')).filter(Boolean))].slice(0, 200)
                : [],
            // Playlist/local-file health markers can independently mirror onto song cards.
            showPlaylistMarkersOnCard: source.showPlaylistMarkersOnCard === true,
            showLocalMissingMarkersOnCard: source.showLocalMissingMarkersOnCard === true,
            localizeDir: text(source.localizeDir, ''), // last folder used to save localized mp3s (reused as the prompt default)
            // Per-scope remembered localization folders; preserve them through normalize().
            localizeScopeDirs: (source.localizeScopeDirs && typeof source.localizeScopeDirs === 'object' && !Array.isArray(source.localizeScopeDirs))
                ? Object.fromEntries(Object.entries(source.localizeScopeDirs).map(([k, v]) => [text(k), text(v)]).filter(([k, v]) => k && v))
                : {},
            scopeBindings: boundedBindings(source.scopeBindings, MAX_SCOPE_BINDINGS),
            playbackPolicy: cleanPlaybackPolicy(source.playbackPolicy, { global: true }), playbackScopePolicies: cleanScopePolicies(source.playbackScopePolicies),
            hotkeyBypassCombo: text(source.hotkeyBypassCombo, ''), hotkeyTransportCombo: text(source.hotkeyTransportCombo, ''), lastAudioflixTab: ['soundboard', 'music', 'piano', 'soundlab', 'router'].includes(source.lastAudioflixTab) ? source.lastAudioflixTab : 'soundboard',
            counters: {
                plays: Number(source.counters?.plays || 0) || 0,
                routedGeminiEvents: Number(source.counters?.routedGeminiEvents || 0) || 0
            }
        };
    }
    function ensure() {
        const root = getConfigRoot();
        if (!root) {
            if (!fallbackState) {
                fallbackState = normalize(fallbackRead());
                fallbackState = window.EveAudioflixStateRecovery?.restoreStructure?.(STORAGE_KEY, fallbackState) || fallbackState;
                revision += 1;
            }
            return fallbackState;
        }
        if (cachedState && root.audioflix === cachedState) return root === cachedRoot ? cachedState : syncRootOrFallback(cachedState);
        const hasDatapackState = Object.prototype.hasOwnProperty.call(root, 'audioflix'), fallback = fallbackState || fallbackRead();
        cachedRoot = root;
        cachedState = normalize(hasDatapackState ? (window.EveAudioflixStateRecovery?.prefer?.(root.audioflix, fallback, STORAGE_KEY) || root.audioflix) : fallback);
        cachedState = window.EveAudioflixStateRecovery?.restoreStructure?.(STORAGE_KEY, cachedState) || cachedState;
        root.audioflix = cachedState;
        revision += 1;
        return cachedState;
    }
    function installState(rawState) {
        const next = normalize(rawState);
        mutations.cancelPendingVolumes();
        const root = getConfigRoot();
        if (root) {
            root.audioflix = next;
            cachedRoot = root;
            cachedState = next;
        } else {
            fallbackState = next;
        }
        return next;
    }

    const persistence = window.EveAudioflixPersistenceScheduler.create({
        ensure, fallbackWrite, fallbackWriteAsync, span,
        touchDurability: () => {
            const durable = ensure(); durable.durabilityRevision = window.EveAudioflixStateRecovery?.nextRevision?.(STORAGE_KEY, durable) || (Number(durable.durabilityRevision || 0) + 1); durable.durabilityUpdatedAt = Date.now(); revision += 1;
        },
        persistTracked: work => mutations.persistTracked(work)
    });
    function persistNow(reason) { return persistence.flush(reason); }
    function scheduleSave(reason) { return persistence.schedule(reason); }

    function syncRootOrFallback(state) {
        const root = getConfigRoot();
        if (root) {
            root.audioflix = state;
            cachedRoot = root;
            cachedState = state;
        } else {
            fallbackState = state;
            fallbackWrite(state, undefined, true);
        }
        return state;
    }

    function update(patch, reason) {
        const state = ensure();
        Object.assign(state, patch || {});
        if (['music', 'soundboard', 'musicGroupMap', 'soundGroupMap'].some(key => Object.prototype.hasOwnProperty.call(patch || {}, key))) window.EveAudioflixLibraryIndex.invalidate(state);
        const next = syncRootOrFallback(state); if (Object.prototype.hasOwnProperty.call(patch || {}, 'lastAudioflixTab')) writeLegacyStructure(next);
        scheduleSave(reason);
        return next;
    }

    function replaceState(rawState, reason, options = {}) {
        const next = installState(rawState), guard = window.EveAudioflixStateRecovery;
        if (options.authoritative === true) { next.durabilityRevision = guard?.nextRevision?.(STORAGE_KEY, next) || (Number(next.durabilityRevision || 0) + 1); next.durabilityUpdatedAt = Date.now(); }
        const root = getConfigRoot();
        if (window.config && typeof window.config === 'object' && window.config !== root) window.config.audioflix = next;
        fallbackWrite(next, options.authoritative === true ? { allowEmpty: true, allowDestructive: true } : undefined, true);
        scheduleSave(reason || 'audioflix-replace');
        return next;
    }

    function replaceDatapackState(rawState, reason) {
        if (rawState && typeof rawState === 'object') { const old = ensure(), preserved = { ...(old.portHotkeys || {}) };
            for (const [id, combo] of Object.entries(rawState.portHotkeys || {})) if (text(combo, '') || combo === null) preserved[id] = combo;
            return replaceState({ ...rawState, portHotkeys: preserved, lastAudioflixTab: rawState.lastAudioflixTab || old.lastAudioflixTab }, reason, { authoritative: true }); }
        const current = ensure();
        return replaceState(Object.assign({}, current, {
            soundboard: [],
            music: [],
            recentPlays: [],
            ports: [],
            browserFolders: [],
            portVolumes: {},
            exposedPortedSounds: {},
            portHotkeys: {},
            soundboardGroups: [],
            soundGroupParents: {},
            soundGroupMap: {},
            activeFrontendGroup: '',
            musicFolders: [],
            musicGroups: [],
            musicGroupParents: {},
            musicGroupMap: {},
            musicPlaylists: [],
            musicPortConnections: [],
            musicClassifiers: [],
            dupDismissedPairs: [],
            activeFrontendMusicGroup: '',
            activeFrontendMusicArtist: '',
            activeFrontendMusicClassifier: '', activeMusicFolderScope: '',
            soundLab: window.EveAudioflixSoundLabState?.normalize?.({}) || {},
            localizeDir: '',
            localizeScopeDirs: {},
            scopeBindings: [],
            playbackPolicy: cleanPlaybackPolicy({}, { global: true }), playbackScopePolicies: {},
            counters: Object.assign({}, current.counters, { plays: 0 })
        }), reason, { authoritative: true });
    }

    const mutations = window.EveAudioflixStateMutations.create({
        ensure, boundedItems, syncRootOrFallback, scheduleSave, text, normalizeVolume, soundboardLimit: MAX_SOUNDBOARD, storageKey: STORAGE_KEY,
        recovery: () => window.EveAudioflixStateRecovery
    });
    const { addItem, setItemVolume, previewItemVolume, commitItemVolume, previewPortVolume, commitPortVolume } = mutations;

    function removeItem(type, itemId) {
        const state = ensure();
        const isMusic = type === 'music';
        const key = isMusic ? 'music' : 'soundboard';
        const wanted = window.EveAudioflixLibraryIndex.idKey(itemId);
        state[key] = (state[key] || []).filter((item) => window.EveAudioflixLibraryIndex.idKey(item.id) !== wanted);
        window.EveAudioflixLibraryIndex.remove(state, type, itemId);
        const mapKey = isMusic ? 'musicGroupMap' : 'soundGroupMap';
        if (state[mapKey] && typeof state[mapKey] === 'object') delete state[mapKey][wanted];
        state.scopeBindings = (state.scopeBindings || []).filter((binding) => !(
            window.EveAudioflixLibraryIndex.idKey(binding.audioId) === wanted && binding.audioType === (isMusic ? 'music' : 'sound')
        ));
        if (state.localizeScopeDirs && typeof state.localizeScopeDirs === 'object') delete state.localizeScopeDirs[`song:${itemId}`];
        state.dupDismissedPairs = (state.dupDismissedPairs || []).filter((pair) => !String(pair).split('|').includes(wanted));
        syncRootOrFallback(state);
        scheduleSave(`audioflix-remove-${type}`);
        return ensure();
    }

    function addPort(port) {
        const state = ensure();
        state.ports = [...(state.ports || []), cleanPort(port)].filter((p) => !!p.path);
        scheduleSave('audioflix-add-port');
        return state.ports[state.ports.length - 1];
    }

    function removePort(portId) {
        const state = ensure();
        state.ports = (state.ports || []).filter((p) => p.id !== portId);
        scheduleSave('audioflix-remove-port');
        return ensure();
    }

    function recordPlay(item) {
        const state = ensure();
        const played = cleanItem(item, item?.type === 'music' ? 'music' : 'sound');
        played.lastPlayedAt = Date.now();
        state.recentPlays = [...(state.recentPlays || []), {
            id: played.id,
            type: played.type,
            title: played.title,
            at: played.lastPlayedAt
        }].slice(-MAX_RECENT);
        state.counters.plays += 1;
        const entry = window.EveAudioflixLibraryIndex.get(state, played.type).getById(played.id);
        if (entry) entry.lastPlayedAt = played.lastPlayedAt;
        scheduleSave('audioflix-play');
    }

    function recordGeminiAudioEvent() {
        const state = ensure();
        state.counters.routedGeminiEvents += 1;
        scheduleSave('audioflix-gemini-audio');
    }
    function clearGeminiAudioEvents() {
        const state = ensure();
        state.counters.routedGeminiEvents = 0;
        scheduleSave('audioflix-clear-gemini-events');
        return ensure();
    }
    function setItemExposed(type, itemId, exposed) {
        const state = ensure();
        const key = type === 'music' ? 'music' : 'soundboard';
        const entry = window.EveAudioflixLibraryIndex.get(state, type).getById(itemId);
        if (entry) {
            entry.exposed = exposed;
            window.EveAudioflixLibraryIndex.upsert(state, type, entry);
        }
        state.exposedPortedSounds = state.exposedPortedSounds || {};
        state.exposedPortedSounds[itemId] = exposed;
        scheduleSave('audioflix-exposed');
        return ensure();
    }
    function setItemHotkey(type, itemId, hotkey, options = {}) {
        const state = ensure(), combo = text(hotkey, '').toLowerCase();
        if (!combo && options.explicitClear !== true) return state;
        const entry = window.EveAudioflixLibraryIndex.get(state, type).getById(itemId);
        if (entry) entry.hotkey = combo;
        state.portHotkeys = state.portHotkeys || {}; state.portHotkeys[itemId] = combo || null;
        window.EveAudioflixHotkeyJournal?.record?.(itemId, combo || null);
        writeLegacyStructure(state); scheduleSave('audioflix-hotkey');
        return ensure();
    }
    function writeLegacyStructure(state) {
        const write = window.EveAudioflixRecoveryMirror?.writeLegacyStructure || window.EveAudioflixStateRecovery?.writeStructure;
        return write?.(STORAGE_KEY, state, () => state === cachedState || state === fallbackState);
    }
    const groupOps = window.EveAudioflixStateGroups.create({ ensure, text, scheduleSave, syncRootOrFallback,
        getItem: (type, id) => window.EveAudioflixLibraryIndex.get(ensure(), type).getById(id),
        noteItem: (type, item) => window.EveAudioflixLibraryIndex.upsert(ensure(), type, item),
        registerFolder: (state, item) => mutations.registerFolder(state, item),
        invalidate: type => window.EveAudioflixLibraryIndex.invalidate(ensure(), type) });
    window.addEventListener('pagehide', () => {
        mutations.finalizePendingVolumes();
        if (persistence.hasPending()) void persistNow('audioflix-pagehide');
    });
    window.EveAudioflixRecoveryMirror?.protectPendingClose(ensure, persistence.hasUnmirrored);
    Object.assign(ns, {
        ready: true,
        ensure,
        update,
        flush: persistNow,
        replaceState,
        replaceDatapackState,
        previewDatapackHotkeys: raw => window.EveAudioflixStateSchema.previewDatapackHotkeys(raw, boundedItems, MAX_SOUNDBOARD),
        installHeldTerminalConfig(next, lease) {
            if (!window.__eveCoreStartupHold || lease?.decision !== 'hydrate-native-terminal-held' || !window.EveDataStore?._modularSync?.isReviewedSelectionLeaseCurrent(lease,lease.id,lease.generation) || !ns.capturePersistenceWitness('terminal-admission') || !next?.audioflix) return null;
            const old = [window.eveState.config,cachedRoot,cachedState,fallbackState,revision];
            window.eveState.config = next;
            cachedRoot = next; cachedState = next.audioflix;
            fallbackState = null; revision += 1;
            return () => { window.eveState.config = old[0]; [cachedRoot,cachedState,fallbackState,revision] = old.slice(1); };
        },
        previewDatapackState: raw => window.EveAudioflixStateSchema.previewDestination(raw, normalize),
        addItem,
        removeItem,
        addPort,
        removePort,
        recordPlay,
        recordGeminiAudioEvent,
        clearGeminiAudioEvents, normalizeVolume, setItemVolume, previewItemVolume, commitItemVolume, previewPortVolume, commitPortVolume,
        setItemExposed, setItemHotkey, ...groupOps,
        getSnapshot: function () { return JSON.parse(JSON.stringify(ensure())); },
        durableSnapshot: mutations.durableSnapshot,
        // Serialize immediately; unlike durableSnapshot, this projection may retain live aliases.
        durableProjectionForSerialization: mutations.durableProjection,
        getRevision: function () { return revision; },
        capturePersistenceWitness(mode) {
            const root = getConfigRoot(), state = cachedState, stamp = revision, volume = mutations.volumeWitness?.(), cold = mode === 'terminal-admission';
            const hold = window.__eveCoreStartupHold, cache = cachedRoot, raw = root?.audioflix, fallback = fallbackState, intent = replacementIntent, coldSelection = mode === 'cold-native-selection' && ['selection-pending', 'selection-preparation-retained'].includes(hold?.reason);
            const current = () => window.EveAudioflixState === ns && !!root && root === getConfigRoot() && state === cachedState && stamp === revision && Number.isSafeInteger(volume) && mutations.volumeWitness?.() === volume && (coldSelection ? window.__eveCoreStartupHold === hold && !cache && !cachedRoot && !state && !raw && !root.audioflix && !fallback && !fallbackState && !intent && !replacementIntent : cold ? !!hold && window.__eveCoreStartupHold === hold && cache === cachedRoot && raw === root.audioflix && fallback === fallbackState && !intent && !replacementIntent : root === cachedRoot && !!state && root.audioflix === state);
            return persistence.captureIdleWitness?.(current) || null;
        },
        isPersistenceWitnessCurrent: token => persistence.isIdleWitnessCurrent?.(token) === true,
        isTextBrainMode: function () { return ensure().geminiConversationMode === 'text-brain-live-voice'; }
    });
})();
