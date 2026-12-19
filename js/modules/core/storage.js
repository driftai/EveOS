const EveStorageRuntime = window.EveStorageRuntime || {};
const EVE_LINKS_KEY = EveStorageRuntime.EVE_LINKS_KEY || 'eveV22Data';
const EVE_CONFIG_KEY = EveStorageRuntime.EVE_CONFIG_KEY || 'eveV22Config';
const EVE_BOOKMARK_FOLDERS_KEY = EveStorageRuntime.EVE_BOOKMARK_FOLDERS_KEY || 'eveV22BookmarkFolders';
const EVE_QUICK_PINS_KEY = EveStorageRuntime.EVE_QUICK_PINS_KEY || 'eveV22QuickPins';
const EVE_CONSTELLATION_DETACHED_KEY = EveStorageRuntime.EVE_CONSTELLATION_DETACHED_KEY || 'eveV22ConstellationDetached';
const EVE_NOTES_KEY = EveStorageRuntime.EVE_NOTES_KEY || 'eveV22Notes';
const EVE_THEME_BOOT_KEY = EveStorageRuntime.EVE_THEME_BOOT_KEY || 'eveV22ThemeBoot';
const smartCompress = typeof EveStorageRuntime.smartCompress === 'function'
    ? EveStorageRuntime.smartCompress
    : function (value) { return typeof value === 'string' ? value : JSON.stringify(value); };

var _lastCoreStateSignature = '';
var _lastCoreStateSnapshot = null;
var _lastCorePersistedSignature = '';
var _pendingCoreSave = null;
var _lastConfigSignature = '';
var _lastConfigSnapshot = null;
var _pendingConfigSave = null;
var _lastConfigMutationSignature = '';
var _lastConfigMutationSnapshot = null;
var _configRequestSequence = 0;

function markCoreStateClean(snapshot) {
    var currentSnapshot = snapshot || buildCoreStateSnapshot();
    _lastCoreStateSignature = buildStateSignature(currentSnapshot);
    _lastCoreStateSnapshot = cloneCoreStateForDelta(currentSnapshot, _lastCoreStateSignature);
    if (!_pendingCoreSave) _lastCorePersistedSignature = _lastCoreStateSignature;
}

function durableConfigSnapshot(current) {
    if (!current?.audioflix || typeof window.EveAudioflixState?.durableSnapshot !== 'function') return current;
    return { ...current, audioflix: window.EveAudioflixState.durableSnapshot(current.audioflix) };
}

function markConfigClean(nextConfig) {
    _configRequestSequence += 1;
    var currentConfig = durableConfigSnapshot(nextConfig || config || {});
    _lastConfigSignature = buildStateSignature(currentConfig);
    _lastConfigSnapshot = cloneConfigForDelta(currentConfig, _lastConfigSignature);
    _lastConfigMutationSignature = _lastConfigSignature;
    _lastConfigMutationSnapshot = _lastConfigSnapshot;
}

// Capture the original runtime and keyed credentials before debounce or owner queuing.
const coreSaveKeys = [EVE_LINKS_KEY, EVE_BOOKMARK_FOLDERS_KEY, EVE_QUICK_PINS_KEY, EVE_CONSTELLATION_DETACHED_KEY];
function resolveOwnerCoreStorage() {
    return typeof getCoreStorage === 'function' ? getCoreStorage() : window.EveCoreStorage || window.EveStorageRuntime?.coreStorage || null;
}
function captureOwnerSave(keys) {
    const runtime = window.EveStorageRuntime, storage = resolveOwnerCoreStorage();
    if (window.__eveCoreStartupHold) return null;
    const credentials = new Map();
    const fallbackGuard = !storage ? runtime?.withOrdinaryFallbackGuard : undefined;
    if (typeof runtime?.captureOrdinaryWriteIntent === 'function') {
        if (!storage) return keys.length === 1 && keys[0] === EVE_CONFIG_KEY && typeof fallbackGuard === 'function'
            ? { runtime, storage, credentials, fallbackGuard } : null;
        if (typeof storage._idbKey !== 'function') return null;
        for (const key of keys) {
            const id = storage._idbKey(key), token = runtime.captureOrdinaryWriteIntent(id);
            if (!token) return null;
            credentials.set(key, { id, token });
        }
    }
    return { runtime, storage, credentials, fallbackGuard };
}
function ownerSaveCurrent(owner) {
    return !!owner && !window.__eveCoreStartupHold && owner.runtime === window.EveStorageRuntime &&
        owner.storage === resolveOwnerCoreStorage() && (owner.storage || owner.fallbackGuard === owner.runtime?.withOrdinaryFallbackGuard) && [...owner.credentials.values()].every(({id, token}) =>
            owner.runtime.isOrdinaryWriteIntentCurrent(token, id));
}
function ownerSaveOptions(owner, key) {
    return owner.credentials.has(key) ? {ordinaryIntent: owner.credentials.get(key).token} : {};
}

function persistCoreStateAsync(coreSnapshot, owner = captureOwnerSave(coreSaveKeys)) {
    const storage = getCoreStorage();
    if (!storage || !ownerSaveCurrent(owner)) return Promise.resolve(false);
    const snapshot = coreSnapshot && typeof coreSnapshot === 'object'
        ? coreSnapshot
        : buildCoreStateSnapshot();

    // A false result is a failed write, not a resolved success. Wait for
    // every section even on rejection: a later capture must not overtake it.
    const entries = [
        [EVE_LINKS_KEY, snapshot.links || []],
        [EVE_BOOKMARK_FOLDERS_KEY, snapshot.bookmarkFolders || {}],
        [EVE_QUICK_PINS_KEY, Array.isArray(snapshot.quickPins) ? snapshot.quickPins : []],
        [EVE_CONSTELLATION_DETACHED_KEY, snapshot.constellationDetachedChains || {}]
    ];
    return Promise.allSettled(entries.map(async ([key, value]) => storage.saveJson(key, value, {
        localFallbackKey: key, cleanupLocalKeys: [key], skipClone: key === EVE_LINKS_KEY, ...ownerSaveOptions(owner, key)
    }))).then(results => results.every(result => result.status === 'fulfilled' && result.value === true));
}

// Mutation observation and persistence acknowledgement have separate baselines.
// A partial write invalidates the accepted signature, even on a later revert.
function queueCoreStateWrite(snapshot, signature, owner) {
    if (!ownerSaveCurrent(owner)) return Promise.resolve(false);
    if (_pendingCoreSave?.signature === signature && ownerSaveCurrent(_pendingCoreSave.owner)) return _pendingCoreSave.promise;
    const previous = _pendingCoreSave;
    if (!previous && signature === _lastCorePersistedSignature) return Promise.resolve(true);
    const detached = cloneCoreStateForDelta(snapshot, signature);
    if (!detached) return Promise.resolve(false);
    let settle;
    const pending = { signature, owner, promise: new Promise(resolve => { settle = resolve; }) };
    _pendingCoreSave = pending;
    const complete = accepted => {
        accepted = accepted === true && ownerSaveCurrent(owner);
        _lastCorePersistedSignature = accepted ? signature : '';
        if (_pendingCoreSave === pending) _pendingCoreSave = null;
        settle(accepted === true);
    };
    const start = () => {
        _lastCorePersistedSignature = '';
        try { Promise.resolve(persistCoreStateAsync(detached, owner)).then(complete, () => complete(false)); }
        catch { complete(false); }
    };
    if (previous) previous.promise.then(start);
    else start();
    return pending.promise;
}

var _saveDataTimer = 0;

function _saveDataImmediate(options = {}, owner = captureOwnerSave(coreSaveKeys)) {
    if (!ownerSaveCurrent(owner)) return Promise.resolve(false);
    const skipRender = !!options.skipRender;
    const skipSuggestions = !!options.skipSuggestions;
    const forceRender = !!options.forceRender;
    const mutationSource = normalizeMutationSource(options.source || options.reason, 'saveData');
    const finishPerf = window.EvePerformanceMonitor?.startOperation?.('saveData', {
        source: mutationSource,
        skipRender
    });
    const snapshot = buildCoreStateSnapshot();
    const signature = buildStateSignature(snapshot);
    const dirty = signature !== _lastCoreStateSignature;

    const previousSnapshot = _lastCoreStateSnapshot;
    if (dirty) {
        _lastCoreStateSignature = signature;
        _lastCoreStateSnapshot = cloneCoreStateForDelta(snapshot, signature);
    }
    // Queue the captured revision before dispatching synchronous listeners.
    const persistPromise = queueCoreStateWrite(snapshot, signature, owner);
    if (dirty) {
        const delta = (options.meta && options.meta.dataDelta && typeof options.meta.dataDelta === 'object')
            ? options.meta.dataDelta
            : buildCoreDataDelta(previousSnapshot, snapshot);
        if (!options.meta?.skipEditHistory && window.EveEditHistory && typeof window.EveEditHistory.recordDataMutation === 'function') {
            window.EveEditHistory.recordDataMutation({
                before: previousSnapshot,
                after: snapshot,
                delta,
                source: mutationSource,
                meta: options.meta
            });
        }
        dispatchStateMutation(mutationSource, {
            kind: 'data',
            immediate: options.immediate !== false,
            meta: buildStateMutationMeta(options.meta, delta)
        });
    }

    const shouldRefresh = dirty || forceRender;

    // In perf mode, skip the full DOM rebuild; actions handle their own UI updates.
    if (window._evePerfMode && !forceRender) {
        finishPerf?.({ dirty, skippedByPerfMode: true });
        return persistPromise;
    }

    if (shouldRefresh && !skipRender && typeof renderDashboard === 'function') {
        window.__eveDashboardRenderHint = { kind: 'data-mutation' };
        renderDashboard();
    }
    if (shouldRefresh && !skipSuggestions && typeof updateSuggestions === 'function') updateSuggestions();
    finishPerf?.({ dirty });
    return persistPromise;
}

function saveData(options = {}) {
    const skipRender = !!options.skipRender;
    const skipSuggestions = !!options.skipSuggestions;
    const forceRender = !!options.forceRender;
    const immediate = !!options.immediate;
    const mutationSource = normalizeMutationSource(options.source || options.reason, 'saveData');
    const mutationMeta = options.meta && typeof options.meta === 'object' ? options.meta : null;

    const owner = captureOwnerSave(coreSaveKeys);
    if (_saveDataTimer) clearTimeout(_saveDataTimer);
    if (immediate) {
        _saveDataTimer = 0;
        return _saveDataImmediate({ skipRender, skipSuggestions, forceRender, immediate, source: mutationSource, meta: mutationMeta }, owner);
    }

    // The delayed and immediate lanes share the same acknowledgement contract.
    _saveDataTimer = setTimeout(function () {
        _saveDataTimer = 0;
        _saveDataImmediate({ skipRender, skipSuggestions, forceRender, immediate: false,
            source: mutationSource, meta: mutationMeta }, owner);
    }, 100);
}

var _saveConfigTimer = 0;

function saveConfig(options) {
    var opts = options && typeof options === 'object' ? options : {};
    const owner = captureOwnerSave([EVE_CONFIG_KEY]);
    if (_saveConfigTimer) {
        clearTimeout(_saveConfigTimer);
        _saveConfigTimer = 0;
    }
    if (opts.immediate) {
        return _saveConfigImmediate(opts, owner);
    }
    _saveConfigTimer = setTimeout(function () {
        _saveConfigTimer = 0;
        _saveConfigImmediate(opts, owner);
    }, 150);
    return null;
}

function detachConfigForWrite(value) {
    if (typeof structuredClone === 'function') {
        try { return structuredClone(value); } catch (error) { /* Retain JSON-config compatibility. */ }
    }
    var seen = new Map();
    function copy(current) {
        if (!current || typeof current !== 'object') return current;
        if (seen.has(current)) return seen.get(current);
        if (Object.prototype.toString.call(current) === '[object Date]') return new Date(current.getTime());
        var next = Array.isArray(current) ? [] : {};
        seen.set(current, next);
        Object.keys(current).forEach(function (key) { next[key] = copy(current[key]); });
        return next;
    }
    return copy(value);
}

function queueConfigWrite(signature, capturedConfig, write, getCapturedConfig, owner) {
    var previous = _pendingConfigSave;
    var resolveSave;
    var pending = { signature, owner, promise: new Promise(function (resolve) { resolveSave = resolve; }) };
    _pendingConfigSave = pending;
    function complete(accepted, error) {
        if (error) console.error('Core Storage: Failed to persist config', error);
        accepted = accepted === true && ownerSaveCurrent(owner);
        if (accepted) {
            _lastConfigSignature = signature;
            _lastConfigSnapshot = getCapturedConfig ? getCapturedConfig() : capturedConfig;
            if (window.EveWorkspaceMetadataGuard?.capture && _lastConfigSnapshot) {
                window.EveWorkspaceMetadataGuard.capture(_lastConfigSnapshot, 'config-save');
            }
        }
        if (_pendingConfigSave === pending) _pendingConfigSave = null;
        resolveSave(accepted);
    }
    function start() {
        try {
            if (!ownerSaveCurrent(owner)) return complete(false);
            Promise.resolve(write()).then(function (accepted) {
                complete(accepted === true);
            }, function (error) { complete(false, error); });
        } catch (error) { complete(false, error); }
    }
    // The initial backend call remains synchronous; later conflicting payloads
    // cannot reach even an unordered backend before their predecessor settles.
    if (previous) previous.promise.then(start);
    else start();
    return pending.promise;
}

function persistConfigCapture(storage, storageConfig, capturedConfig, owner) {
    // Legacy direct callers omit the envelope; explicit invalid envelopes never reissue.
    if (arguments.length < 4) owner = captureOwnerSave([EVE_CONFIG_KEY]);
    if (!ownerSaveCurrent(owner) || owner.storage !== storage) return false;
    if (storage) {
        return storage.saveJson(EVE_CONFIG_KEY, storageConfig, {
            skipClone: !!capturedConfig,
            localFallbackKey: EVE_CONFIG_KEY,
            cleanupLocalKeys: [EVE_CONFIG_KEY],
            mirrorLocalKey: EVE_THEME_BOOT_KEY,
            mirrorValue: storage.getThemeBootConfig(storageConfig),
            mirrorPruneRatio: 0.05, ...ownerSaveOptions(owner, EVE_CONFIG_KEY)
        });
    }
    const write = () => {
        try {
            localStorage.setItem(EVE_CONFIG_KEY, smartCompress(storageConfig));
        } catch (error) {
            const quota = error.name === 'QuotaExceededError' || error.name === 'NS_ERROR_DOM_QUOTA_REACHED' || error.code === 22;
            if (!quota || typeof window.CCMaintenance?.emergencyPrune !== 'function') throw error;
            window.CCMaintenance.emergencyPrune(0.3);
            localStorage.setItem(EVE_CONFIG_KEY, JSON.stringify(storageConfig));
        }
        return true;
    };
    if (window.EveStorageRuntime?.withOrdinaryFallbackGuard) return window.EveStorageRuntime.withOrdinaryFallbackGuard(() => ownerSaveCurrent(owner) && write());
    if (window.__eveCoreStartupHold || window.__eveCoreAdmissionObserved || window.IDBStore?.isAvailable?.()
        || localStorage.getItem('eve.modular.transaction.v3-seen') === '1') return false;
    return write();
}

function saveConfigCooperatively(options, source, finishPerf, signature, sequence, fallbackConfig, owner) {
    var capturedConfig = null;
    var conflictingPending = !!_pendingConfigSave;
    var current = function () {
        return ownerSaveCurrent(owner) && sequence === _configRequestSequence
            && (typeof options.isCurrent !== 'function' || options.isCurrent());
    };
    var yieldTask = function () { return window.EveCooperativeWork?.yieldTask?.() || Promise.resolve(); };
    return queueConfigWrite(signature, null, async function () {
        try {
            await yieldTask();
            if (!current()) return false;
            capturedConfig = cloneConfigForDelta(null, signature);
            var storageConfig = capturedConfig || fallbackConfig;
            if (!storageConfig) storageConfig = JSON.parse(signature);
            await yieldTask();
            if (!current()) return false;
            var mutationDirty = signature !== _lastConfigMutationSignature;
            var unacknowledgedMutation = _lastConfigMutationSignature !== _lastConfigSignature;
            var configDelta = buildConfigDelta(_lastConfigMutationSnapshot, storageConfig);
            await yieldTask();
            if (!current()) return false;
            if (mutationDirty) {
                if (!options.meta?.skipEditHistory && window.EveEditHistory?.recordConfigMutation) {
                    window.EveEditHistory.recordConfigMutation({ before: _lastConfigMutationSnapshot,
                        after: storageConfig, delta: configDelta, source, meta: options.meta });
                }
                _lastConfigMutationSignature = signature;
                _lastConfigMutationSnapshot = capturedConfig;
                dispatchStateMutation(source, {
                    kind: 'config', immediate: !!options.immediate,
                    captureReceipt: conflictingPending || unacknowledgedMutation ? null
                        : window.EveDataStore?._modularSync?.offerConfigSnapshot?.(signature, configDelta),
                    meta: buildStateMutationMeta(options.meta, null, configDelta)
                });
            }
            await yieldTask();
            if (!current()) return false;
            if (!conflictingPending && signature === _lastConfigSignature) return true;
            return await persistConfigCapture(getCoreStorage(), storageConfig, capturedConfig, owner);
        } finally { finishPerf?.({ dirty: true, cooperative: true, retired: !current() }); }
    }, function () { return capturedConfig; }, owner);
}

function _saveConfigImmediate(options = {}, owner = captureOwnerSave([EVE_CONFIG_KEY])) {
    if (!ownerSaveCurrent(owner)) return Promise.resolve(false);
    var mutationSource = normalizeMutationSource(options.source || options.reason, 'saveConfig');
    var finishPerf = window.EvePerformanceMonitor?.startOperation?.('saveConfig', {
        source: mutationSource
    });
    // Never swap live config while an async save runs. Only the captured payload is projected.
    var projection = window.EveAudioflixState?.durableProjectionForSerialization;
    // A serialization projection may contain live aliases. Seal every byte before yielding.
    var persistedConfig = options.cooperative && config?.audioflix && typeof projection === 'function'
        ? { ...config, audioflix: projection(config.audioflix) } : durableConfigSnapshot(config || {});
    var signature = buildStateSignature(persistedConfig);
    if (_pendingConfigSave?.signature === signature && ownerSaveCurrent(_pendingConfigSave.owner)) {
        finishPerf?.({ dirty: true, pending: true });
        return _pendingConfigSave.promise;
    }
    var requestSequence = ++_configRequestSequence;
    var conflictingPending = !!_pendingConfigSave;
    var mutationDirty = signature !== _lastConfigMutationSignature;
    var unacknowledgedMutation = _lastConfigMutationSignature !== _lastConfigSignature;
    if (!conflictingPending && !mutationDirty && signature === _lastConfigSignature) {
        finishPerf?.({ dirty: false });
        return Promise.resolve(true);
    }
    if (options.cooperative) {
        var fallbackConfig = typeof signature !== 'string' || signature.startsWith('unstable:')
            ? detachConfigForWrite(persistedConfig) : null;
        return saveConfigCooperatively(options, mutationSource, finishPerf, signature, requestSequence, fallbackConfig, owner);
    }
    var configDelta = buildConfigDelta(_lastConfigMutationSnapshot, persistedConfig);
    if (mutationDirty && !options.meta?.skipEditHistory && window.EveEditHistory && typeof window.EveEditHistory.recordConfigMutation === 'function') {
        window.EveEditHistory.recordConfigMutation({
            before: _lastConfigMutationSnapshot,
            after: persistedConfig,
            delta: configDelta,
            source: mutationSource,
            meta: options.meta
        });
    }
    var capturedConfig = cloneConfigForDelta(persistedConfig, signature);
    // Fallback captures must also detach before waiting behind another write.
    // Keep skipClone=false so the backend retains its ordinary fallback policy.
    var storageConfig = capturedConfig || detachConfigForWrite(persistedConfig);
    var storage = getCoreStorage();
    var persistPromise = !conflictingPending && signature === _lastConfigSignature
        ? Promise.resolve(true)
        : queueConfigWrite(signature, capturedConfig, function () {
            return persistConfigCapture(storage, storageConfig, capturedConfig, owner);
        }, null, owner);
    if (mutationDirty) {
        _lastConfigMutationSignature = signature;
        _lastConfigMutationSnapshot = capturedConfig;
        dispatchStateMutation(mutationSource, {
            kind: 'config',
            immediate: !!options.immediate,
            // A pending/failed predecessor may have moved modular state beyond
            // the accepted baseline, so its successor requires full capture.
            captureReceipt: conflictingPending || unacknowledgedMutation ? null
                : window.EveDataStore?._modularSync?.offerConfigSnapshot?.(signature, configDelta),
            meta: buildStateMutationMeta(options.meta, null, configDelta)
        });
    }
    finishPerf?.({ dirty: true });
    return persistPromise;
}

// Add save functions to global state object
if (window.eveState) {
    window.eveState.saveData = saveData;
    window.eveState.saveConfig = saveConfig;
}

// Load/clear routines live in storage.load.js to keep this persistence facade small.
