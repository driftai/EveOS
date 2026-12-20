// Native output selection and activation are deliberately separate. Choosing a Windows endpoint
// configures the optional route; only the explicit Use Native Route action may suppress normal
// browser/system playback. This keeps file:// and localhost audible without VB-CABLE/Voicemeeter.
window.EveAudioflixNativeRouteState = window.EveAudioflixNativeRouteState || {};

(function () {
    'use strict';

    const ns = window.EveAudioflixNativeRouteState;
    if (ns.ready) return;

    ns.create = function create(deps) {
        const { state, update, maybeWarm, isBridgeOffline } = deps;

        function bridgePreferenceReady() {
            return window.__eveCoreDataLoaded === true && !window.__eveCoreDataLoading
                && !window.__eveCoreStartupHold && !window.EveCoreStorage?._wipeBusy;
        }

        // Startup status polling may use a verified bridge before the library is loaded.
        // Only a fresh request from the current library can remember a discovered port.
        function captureBridgePreference(current) {
            const runtime = window.EveStorageRuntime;
            if (!runtime || !bridgePreferenceReady()) return null;
            const db = window.IDBStore;
            const saved = current.nativeBridgeBase;
            return function remember(base) {
                if (base === saved || !bridgePreferenceReady() || runtime !== window.EveStorageRuntime
                    || db !== window.IDBStore || state() !== current || current.nativeBridgeBase !== saved) return;
                update({ nativeBridgeBase: base }, 'audioflix-native-bridge-base');
            };
        }

        function browserRouteMode(current) {
            return current.preferredSinkId ? 'browser-selective' : 'browser';
        }

        function selectNativeOutput(deviceId, label) {
            const current = state();
            const selected = !!deviceId;
            const enabled = selected && current.nativeBridgeEnabled === true;
            const result = update({
                nativeBridgeEnabled: enabled,
                nativeOutputId: String(deviceId || ''),
                nativeOutputLabel: String(label || '').trim(),
                nativeSuppressBrowserPlayback: enabled && current.nativeSuppressBrowserPlayback === true,
                nativeRouteDefaultV2Applied: true,
                routeMode: enabled ? 'native-bridge' : browserRouteMode(current)
            }, 'audioflix-native-output');
            if (enabled) maybeWarm();
            return result;
        }

        function selectNativeInput(deviceId, label) {
            return update({
                nativeInputId: String(deviceId || ''),
                nativeInputLabel: String(label || '').trim()
            }, 'audioflix-native-input');
        }

        function setNativeBridgeEnabled(enabled) {
            const current = state();
            const active = enabled === true && !!current.nativeOutputId;
            const result = update({
                nativeBridgeEnabled: active,
                nativeSuppressBrowserPlayback: active,
                nativeRouteDefaultV2Applied: true,
                routeMode: active ? 'native-bridge' : browserRouteMode(current)
            }, 'audioflix-native-bridge-toggle');
            if (active) maybeWarm();
            return result;
        }

        function shouldSuppressBrowserPlayback() {
            if (isBridgeOffline()) return false;
            const current = state();
            return current.nativeBridgeEnabled === true
                && current.nativeSuppressBrowserPlayback === true
                && !!current.nativeOutputId;
        }

        return { captureBridgePreference, selectNativeOutput, selectNativeInput, setNativeBridgeEnabled, shouldSuppressBrowserPlayback };
    };

    ns.ready = true;
})();
