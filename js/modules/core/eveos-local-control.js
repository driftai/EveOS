(function () {
    'use strict';

    if (window.EveOSLocalControl) return;

    const HEALTH_PATH = '/api/control-plane/health';
    const STATUS_PATH = '/api/control-plane/status';
    const PROTOCOL_URL = 'eveos-control://start';
    let ensurePromise = null;
    let bootstrapAttemptedAt = 0;
    // Set by requestLaunch() and CONSUMED by the ensure() that follows it, so one button press
    // produces exactly one Windows prompt. Deliberately a one-shot flag rather than a time window:
    // a window would also swallow the user's second click when the first attempt failed.
    let launchAlreadyRequested = false;

    function validPort(value) {
        const numeric = Number(value);
        return Number.isInteger(numeric) && numeric > 0 && numeric <= 65535 ? numeric : 0;
    }

    function registryPort(name, fallback = 0) {
        return validPort(window.EveOSPortRegistry?.get?.(name, fallback)) || validPort(fallback);
    }

    function port() {
        return validPort(window.config?.bridges?.localControlPort)
            || validPort(window.config?.bridges?.geminiControlPort)
            || registryPort('GEMINI_CONTROL_PORT', 9082);
    }

    function baseUrl() {
        return `http://127.0.0.1:${port()}`;
    }

    async function fetchJson(url, options, timeoutMs) {
        const networkFetch = window.GeminiServerNetwork?.fetchJson;
        if (networkFetch) return networkFetch(url, options, timeoutMs);

        const controller = new AbortController();
        const timer = window.setTimeout(() => controller.abort(), timeoutMs || 1200);
        try {
            const response = await fetch(url, {
                cache: 'no-store',
                ...options,
                signal: controller.signal
            });
            const payload = await response.json().catch(() => ({}));
            if (!response.ok) {
                throw new Error(payload.message || `Request failed (${response.status})`);
            }
            return payload;
        } finally {
            window.clearTimeout(timer);
        }
    }

    async function status(timeoutMs) {
        const payload = await fetchJson(`${baseUrl()}${STATUS_PATH}`, null, timeoutMs || 4000);
        if (payload?.service !== 'eveos-control-plane' || payload?.controllerAvailable !== true) {
            throw new Error('A different service is using the EveOS control port.');
        }
        return {
            ...payload,
            baseUrl: baseUrl()
        };
    }

    async function health(timeoutMs) {
        const payload = await fetchJson(`${baseUrl()}${HEALTH_PATH}`, null, timeoutMs || 1000);
        if (payload?.service !== 'eveos-control-plane' || payload?.controllerAvailable !== true) {
            throw new Error('A different service is using the EveOS control port.');
        }
        return payload;
    }

    // Share only simultaneous reads of the exact WatchFusion control origin.
    const watchFusionReads = new Map();
    function watchFusionStatus() {
        const url = `${baseUrl()}/api/watchfusion/status`;
        let pending = watchFusionReads.get(url);
        if (!pending) {
            pending = fetchJson(url, {}, 6000).finally(() => watchFusionReads.delete(url));
            watchFusionReads.set(url, pending);
        }
        return pending;
    }

    function invokeProtocol() {
        bootstrapAttemptedAt = Date.now();
        const frame = document.createElement('iframe');
        frame.hidden = true;
        frame.setAttribute('aria-hidden', 'true');
        frame.style.display = 'none';
        document.body.appendChild(frame);
        try {
            frame.contentWindow.location.href = PROTOCOL_URL;
        } catch (error) {
            // A browser that refuses outright throws here; the caller's timeout handles it.
        }
        window.setTimeout(() => frame.remove(), 1000);
    }

    function requestLaunch() {
        launchAlreadyRequested = true;
        invokeProtocol();
    }

    async function waitUntilReady(timeoutMs, onProgress) {
        const deadline = Date.now() + (timeoutMs || 45000);
        let lastError = null;
        while (Date.now() < deadline) {
            await new Promise((resolve) => window.setTimeout(resolve, 500));
            try {
                await health(1000);
                const snapshot = await status(5000);
                onProgress?.(snapshot);
                return snapshot;
            } catch (error) {
                lastError = error;
                onProgress?.(null);
            }
        }
        throw new Error(lastError?.message || 'EveOS local control did not become ready.');
    }

    async function ensure(options) {
        // Consume the explicit grant even when the initial probe succeeds. Otherwise a
        // later passive refresh could resurrect Local Control after the user stops it.
        const launchRequested = launchAlreadyRequested;
        launchAlreadyRequested = false;
        try {
            await health(options?.probeTimeoutMs || 1000);
            return await status(options?.statusTimeoutMs || 5000);
        } catch (error) {
            // Offline is observational unless an explicit user action grants one launch.
        }

        const userInitiated = options?.userInitiated === true || launchRequested;
        if (!userInitiated) {
            const error = new Error(
                'EveOS Local Control is off. Start it manually from Search Monitor when you want local tools online.'
            );
            error.code = 'EVEOS_LOCAL_CONTROL_MANUAL_START_REQUIRED';
            throw error;
        }

        if (!ensurePromise) {
            ensurePromise = (async function () {
                options?.onLaunching?.();
                if (!launchRequested) invokeProtocol();
                try {
                    return await waitUntilReady(options?.timeoutMs, options?.onProgress);
                } catch (error) {
                    throw new Error(
                        'EveOS Local Control did not start. Use the Search Monitor Local Control button '
                        + 'or run tools\\batch\\start-eveos-control.bat when you want it online.'
                    );
                }
            })().finally(function () {
                ensurePromise = null;
            });
        }
        return ensurePromise;
    }

    window.EveOSLocalControl = Object.freeze({
        port,
        baseUrl,
        fetchJson,
        health,
        status,
        ensure,
        requestLaunch,
        watchFusionStatus,
        getBootstrapAttemptedAt: () => bootstrapAttemptedAt
    });
})();
