window.EveAudioflixUrlPlayback = window.EveAudioflixUrlPlayback || {};
(function () {
    'use strict';
    const ns = window.EveAudioflixUrlPlayback;
    if (ns.ready) return;
    const SCRIPT_TIMEOUT_MS = 12000;
    const YOUTUBE_FILE_MESSAGE = 'YouTube requires an HTTPS/app identity that a plain file:// page cannot send. Use Play on YouTube, replace this track URL with a direct media URL, cache a local copy, or start EveOS localhost to play it inside Audioflix.';
    const { loadScript, loadYouTubeApi } = window.EveAudioflixUrlLoaders;
    const { providerFor, youtubeId, shouldPreferBrowser } = window.EveAudioflixUrlProviders;
    const outputVolume = (value) => window.EveAudioflixOutputPort?.effective?.(value) ?? Math.max(0, Math.min(1, Number(value ?? 1)));
    function itemKey(item) { return String(item?.id || item?.url || ''); }
    function routedOutputNote() {
        const s = window.EveAudioflixState?.ensure?.() || {};
        return (s.preferredSinkId || (s.nativeBridgeEnabled === true && s.nativeOutputId)) ? ' Note: provider players cannot follow the routed output, so this audio uses the system default device.' : '';
    }
    function createController(options = {}) {
        const independentLayer = options.independentLayer === true;
        let active = null;
        let generation = 0;
        let timer = 0;
        let requestedInternalView = false;
        let externalTransport = false;
        let playbackRate = 1;
        const playback = { item: null, currentTime: 0, duration: 0, paused: true, provider: '' };
        const view = window.EveAudioflixInternalPlayer?.createController?.({
            onClose: () => hideInternalView(),
            onToggle: () => externalTransport ? (window.EveAudioflixAudio?.getPlaybackState?.()?.paused ? window.EveAudioflixAudio?.resume?.() : window.EveAudioflixAudio?.pause?.()) : (playback.paused ? resume() : pause()),
            onSeek: (value) => externalTransport ? window.EveAudioflixAudio?.seek?.(value) : seek(value),
            getVolumeItem: () => playback.item,
            onVolume: (value, metadata) => externalTransport ? window.EveAudioflixAudio?.updateItemVolume?.(playback.item?.id, value, metadata) : setVolume(value, metadata),
            onRate: (value) => setRate(value),
            onStep: (delta) => options.onStep?.(delta),
            onJump: (index) => options.onJump?.(index)
        });
        const emitPlayback = (status, error = false, detail = {}) => options.onPlayback?.({
            status, item: playback.item, provider: playback.provider, browserOnly: true, error, ...detail
        });
        const emitProgress = () => {
            view?.sync?.(playback);
            options.onProgress?.({ ...playback, browserOnly: true });
        };
        function ensureStage(item, provider, visual = true) {
            if (!view) throw new Error('Audioflix internal player is unavailable. Reload EveOS and try again.');
            const host = view.open(item, provider, {
                expanded: requestedInternalView,
                visible: requestedInternalView
            });
            view.setVisualVisible(visual);
            host.replaceChildren();
            return host;
        }
        function setStageStatus(message, isError = false) {
            view?.setStatus?.(message, isError);
        }
        function clearTimer() {
            if (timer) clearInterval(timer);
            timer = 0;
        }
        function resetPlayback(item, provider) {
            Object.assign(playback, { item, currentTime: 0, duration: Number(item.resolvedDuration || 0) || 0, paused: true, provider });
        }
        async function stop(options = {}) {
            generation++;
            clearTimer();
            const session = active;
            active = null;
            if (!independentLayer) window.EveAudioflixAudio?.getMusicCapture?.()?.stop?.();
            try {
                if (session?.kind === 'direct') { session.player.pause(); window.EveAudioflixLocalPlayback?.clearMediaSource?.(session.player); }
                else if (session?.kind === 'youtube') { session.cancel?.(); session.player.destroy?.(); }
                else if (session?.kind === 'soundcloud') session.player.pause?.();
                else if (['vimeo', 'spotify', 'instagram'].includes(session?.kind)) await session.player.destroy?.();
            } catch { }
            playback.paused = true;
            emitProgress();
            if (options?.closeView || !requestedInternalView) {
                requestedInternalView = false;
                view?.hide?.();
            }
        }
        const playDirect = window.EveAudioflixUrlDirect.create({
            playback, ensureStage, setStageStatus, emitPlayback, emitProgress,
            internalView: () => requestedInternalView, rate: () => playbackRate, outputVolume,
            activate: session => { active = session; },
            retire: session => { if (active === session) active = null; },
            active: () => active, onPlayer: options.onPlayer
        });

        async function playYouTube(item, request) {
            const retired = () => generation !== request;
            const id = youtubeId(item.url);
            if (!id) throw new Error('This YouTube URL does not contain a playable video ID.');
            if (location.protocol === 'file:') {
                ensureStage(item, 'YouTube');
                setStageStatus('Connecting through the EveOS localhost provider host...');
                const bridge = await view.connectYouTubeBridge(item, id, {
                    expanded: requestedInternalView,
                    visible: requestedInternalView,
                    onReady(detail) {
                        if (retired()) return;
                        playback.duration = Number(detail.duration) || 0;
                        setStageStatus('Playing with YouTube inside EveOS.' + routedOutputNote());
                        emitProgress();
                    },
                    onProgress(detail) {
                        if (retired()) return;
                        playback.currentTime = Number(detail.currentTime) || 0;
                        playback.duration = Number(detail.duration || playback.duration) || 0;
                        emitProgress();
                    },
                    onState(state) {
                        if (retired()) return;
                        playback.paused = state !== 'playing';
                        if (state === 'playing') emitPlayback(`Playing ${playback.item?.title || item.title || 'YouTube audio'} with YouTube`);
                        else if (state === 'paused') emitPlayback('Paused');
                        else if (state === 'ended') emitPlayback('Ended');
                        emitProgress();
                    },
                    onError(error) {
                        if (retired()) return;
                        playback.paused = true;
                        setStageStatus(error.message, true);
                        emitPlayback(error.message, true);
                        emitProgress();
                    }
                });
                if (retired()) { bridge?.destroy?.(); return; }
                if (!bridge) {
                    if (window.EveAudioflixNative?.resolveUrl) {
                        try {
                            setStageStatus('Resolving direct YouTube audio stream via EveOS bridge...');
                            const resolved = await window.EveAudioflixNative.resolveUrl(item.url, true);
                            if (retired()) return;
                            if (resolved && resolved.ok && resolved.audioUrl) {
                                const proxyUrl = /^https?:\/\//i.test(resolved.audioUrl) ? (window.EveAudioflixNative?.getProxyUrl?.(resolved.audioUrl) || resolved.audioUrl) : resolved.audioUrl;
                                setStageStatus(`Playing stream — "${resolved.title || item.title}"`);
                                return await playDirect({ ...item, url: proxyUrl, rawAudioUrl: resolved.audioUrl, originalUrl: item.url, resolvedDuration: resolved.duration });
                            }
                        } catch {}
                    }
                    if (retired()) return;
                    playback.paused = true;
                    setStageStatus(YOUTUBE_FILE_MESSAGE, true);
                    emitPlayback(YOUTUBE_FILE_MESSAGE, true);
                    emitProgress();
                    const error = new Error(YOUTUBE_FILE_MESSAGE);
                    error.eveReported = true;
                    throw error;
                }
                active = { kind: 'youtube', player: bridge };
                return;
            }
            const host = ensureStage(item, 'YouTube');
            await loadYouTubeApi();
            if (retired()) return;
            await new Promise((resolve, reject) => {
                let settled = false;
                const finish = (error) => {
                    if (settled) return;
                    settled = true;
                    error ? reject(error) : resolve();
                };
                const playerVars = { autoplay: 1, controls: 1, playsinline: 1, rel: 0 };
                if (/^https?:$/.test(location.protocol)) playerVars.origin = location.origin;
                const player = new window.YT.Player(host, {
                    width: 480,
                    height: 270,
                    videoId: id,
                    playerVars,
                    events: {
                        onReady(event) {
                            if (retired() || active?.player !== event.target) return;
                            active = { kind: 'youtube', player: event.target };
                            event.target.setVolume(Math.round(Math.max(0, Math.min(1, Number(item.volume ?? 1))) * 100));
                            event.target.playVideo();
                            playback.duration = Number(event.target.getDuration?.() || 0) || 0;
                            setStageStatus('Playing with YouTube\'s browser player.' + routedOutputNote());
                            finish();
                        },
                        onStateChange(event) {
                            if (retired() || active?.player !== event.target) return;
                            const states = window.YT.PlayerState || {};
                            playback.paused = event.data !== states.PLAYING;
                            if (event.data === states.PLAYING) emitPlayback(`Playing ${playback.item?.title || item.title || 'YouTube audio'} with YouTube`);
                            if (event.data === states.PAUSED) emitPlayback('Paused');
                            if (event.data === states.ENDED) emitPlayback('Ended');
                            emitProgress();
                        },
                        onError(event) {
                            if (active?.player !== event.target) return;
                            const message = event.data === 153
                                ? YOUTUBE_FILE_MESSAGE
                                : `YouTube could not play this link (error ${event.data}).`;
                            clearTimer();
                            try { event.target?.destroy?.(); } catch { }
                            active = null;
                            playback.paused = true;
                            setStageStatus(message, true);
                            emitPlayback(message, true, { terminal: settled === true, item: playback.item });
                            emitProgress();
                            const error = new Error(message);
                            error.eveReported = true;
                            finish(error);
                        }
                    }
                });
                active = { kind: 'youtube', player, cancel: () => finish() };
            });
            if (retired() || active?.kind !== 'youtube') return;
            clearTimer();
            timer = setInterval(() => {
                if (active?.kind !== 'youtube') return;
                playback.currentTime = Number(active.player.getCurrentTime?.() || 0) || 0;
                playback.duration = Number(active.player.getDuration?.() || playback.duration) || 0;
                emitProgress();
            }, 250);
        }

        const { playSoundCloud, playVimeo } = window.EveAudioflixUrlWidgets.create({
            ensureStage, setStageStatus, emitPlayback, emitProgress, loadScript, SCRIPT_TIMEOUT_MS,
            view: {
                get active() { return active; }, set active(v) { active = v; },
                get playback() { return playback; }
            }
        });
        const providerView = { get active() { return active; }, set active(v) { active = v; }, get playback() { return playback; } };
        const providerDeps = { ensureStage, setStageStatus, emitPlayback, emitProgress, view: providerView, independentLayer };
        const spotifyAdapter = window.EveAudioflixSpotifyPlayback?.create?.(providerDeps), instagramAdapter = window.EveAudioflixInstagramPlayback?.create?.({ ...providerDeps, isInternalView: () => requestedInternalView });
        const playSpotify = spotifyAdapter?.playSpotify || (async () => { throw new Error('Spotify playback support is not loaded yet.'); });
        const playInstagram = instagramAdapter?.playInstagram || (async () => { throw new Error('Instagram playback support is not loaded yet.'); });

        async function play(item, playOptions = {}) {
            externalTransport = false;
            const provider = providerFor(item?.url);
            if (!provider) throw new Error('This URL cannot be played directly by the browser.');
            requestedInternalView = playOptions.internalView === true;
            if (active && itemKey(playback.item) === itemKey(item)) {
                if (requestedInternalView && provider === 'direct') {
                    ensureStage(item, 'Direct audio', false);
                    setStageStatus('Playing this linked audio inside EveOS.');
                } else if (requestedInternalView) view?.setExpanded?.(true);
                else if (provider !== 'direct') view?.setTransportOnly?.(true);
                else view?.hide?.();
                if (playback.paused) await resume();
                return true;
            }
            if (active?.kind === 'youtube' && provider === 'youtube' && typeof active.player?.loadVideoById === 'function') {
                const nextId = youtubeId(item.url);
                if (!nextId) throw new Error('This YouTube URL does not contain a playable video ID.');
                resetPlayback(item, provider);
                view?.open?.(item, 'YouTube', { expanded: requestedInternalView, visible: requestedInternalView });
                view?.setVisualVisible?.(true);
                if (requestedInternalView) view?.setExpanded?.(true); else view?.setTransportOnly?.(true);
                setVolume(item.volume ?? 1);
                active.player.loadVideoById(nextId);
                emitProgress();
                return true;
            }
            if (active?.kind === 'spotify' && provider === 'spotify' && active.player?.loadItem) {
                resetPlayback(item, provider);
                if (requestedInternalView) view?.setExpanded?.(true); else view?.setTransportOnly?.(true);
                await active.player.loadItem(item);
                setVolume(item.volume ?? 1);
                return true;
            }
            const stopping = stop(), request = generation;
            await stopping;
            if (request !== generation) return false;
            resetPlayback(item, provider);
            try {
                if (provider === 'youtube') await playYouTube(item, request);
                else if (provider === 'spotify') await playSpotify(item);
                else if (provider === 'instagram') await playInstagram(item);
                else if (provider === 'soundcloud') await playSoundCloud(item);
                else if (provider === 'vimeo') await playVimeo(item);
                else await playDirect(item);
                if (request !== generation) return false;
                setVolume(item.volume ?? 1);
                return true;
            } catch (error) {
                if (request !== generation) return false;
                clearTimer();
                const session = active;
                active = null;
                try {
                    if (session?.kind === 'direct') {
                        session.player.pause?.();
                        window.EveAudioflixLocalPlayback?.clearMediaSource?.(session.player);
                    }
                    else if (session?.kind === 'youtube') session.player.destroy?.();
                    else if (session?.kind === 'soundcloud') session.player.pause?.();
                    else if (['vimeo', 'spotify', 'instagram'].includes(session?.kind)) await session.player.destroy?.();
                } catch { }
                playback.paused = true;
                emitProgress();
                if (provider === 'direct') {
                    const originalError = error;
                    error = new Error('This URL did not expose browser-playable audio. Use a direct media URL (such as MP3, M4A, OGG, WAV, or WebM), cache the track locally, or start EveOS localhost to resolve the page.');
                    error.cause = originalError;
                }
                if (!error?.eveReported) {
                    const message = error?.message || 'The linked track could not be played in this browser.';
                    if (provider !== 'direct' || requestedInternalView) setStageStatus(message, true);
                    emitPlayback(message, true);
                }
                throw error;
            }
        }
        async function resume() {
            if (!active) return false;
            if (active.kind === 'direct') await active.player.play();
            else if (active.kind === 'youtube') active.player.playVideo?.();
            else if (active.kind === 'soundcloud') active.player.play?.();
            else if (['vimeo', 'spotify', 'instagram'].includes(active.kind)) await active.player.play?.();
            playback.paused = false;
            emitProgress();
            return true;
        }
        async function pause() {
            if (!active) return false;
            if (active.kind === 'direct') active.player.pause();
            else if (active.kind === 'youtube') active.player.pauseVideo?.();
            else if (active.kind === 'soundcloud') active.player.pause?.();
            else if (['vimeo', 'spotify', 'instagram'].includes(active.kind)) await active.player.pause?.();
            playback.paused = true;
            emitPlayback('Paused');
            emitProgress();
            return true;
        }
        async function seek(seconds) {
            if (!active) return false;
            const target = Math.max(0, Math.min(Number(seconds || 0), playback.duration || Infinity));
            if (active.kind === 'direct') active.player.currentTime = target;
            else if (active.kind === 'youtube') active.player.seekTo?.(target, true);
            else if (active.kind === 'soundcloud') active.player.seekTo?.(target * 1000);
            else if (['vimeo', 'spotify', 'instagram'].includes(active.kind)) await active.player.setCurrentTime?.(target);
            playback.currentTime = target;
            emitProgress();
            return true;
        }
        function setVolume(volume, options = {}) {
            if (!active || !(window.EveAudioflixVolumeTarget?.allows?.(playback.item, options) ?? options.type === undefined)) return;
            if (options.itemId !== undefined && String(options.itemId) !== String(playback.item?.id)) return;
            const safe = Math.max(0, Math.min(1, Number(volume || 0)));
            if (options.persist !== false && playback.item?.id !== undefined && playback.item?.id !== null) {
                window.EveAudioflixState?.setItemVolume?.(playback.item.type || 'music', playback.item.id, safe);
            }
            const audible = outputVolume(safe);
            if (active.kind === 'direct') active.player.volume = audible;
            else if (active.kind === 'youtube' || active.kind === 'soundcloud') active.player.setVolume?.(Math.round(audible * 100));
            else if (['vimeo', 'spotify', 'instagram'].includes(active.kind)) active.player.setVolume?.(audible)?.catch?.(() => {});
            if (playback.item) playback.item.volume = safe;
            view?.setVolume?.(safe);
        }
        function setRate(rate) {
            const safe = Math.max(0.25, Math.min(4, Number(rate) || 1));
            playbackRate = safe;
            view?.setRate?.(safe);
            if (!active) return;
            if (active.kind === 'direct') active.player.playbackRate = safe;
            else if (active.kind === 'youtube' || active.kind === 'vimeo') active.player.setPlaybackRate?.(safe)?.catch?.(() => {});
        }
        function presentExternal(item, status = {}) {
            if (!item || !view) return false;
            requestedInternalView = true; externalTransport = true;
            const frame = view.open(item, 'External', { expanded: true, visible: true });
            frame?.replaceChildren(); view.setVisualVisible(false);
            view.setStatus('Playback controlled by EveOS.');
            Object.assign(playback, { item, provider: status.provider || 'external', currentTime: Number(status.currentTime || 0), duration: Number(status.duration || 0), paused: status.paused !== false });
            view.sync(playback); return true;
        }
        window.addEventListener?.('eve:audioflix-progress', () => {
            if (!externalTransport || !requestedInternalView) return;
            const now = window.EveAudioflixAudio?.getPlaybackState?.();
            if (now?.item?.id == null || String(now.item.id) !== String(playback.item?.id)) return;
            Object.assign(playback, { ...now }); view?.sync?.(playback);
        });
        function hideInternalView() {
            requestedInternalView = false; externalTransport = false;
            if (active && active.kind !== 'direct') view?.setTransportOnly?.(true);
            else view?.hide?.();
            return true;
        }

        async function destroy() { await stop({ closeView: true }); view?.destroy?.(); }

        return {
            play, openInternalView: (item) => play(item, { internalView: true }), presentExternal, pause, resume, seek, stop, destroy, setVolume,
            setRate, getRate: () => playbackRate,
            isInternalViewOpen: () => requestedInternalView && (externalTransport || view?.isOpen?.() === true),
            hideInternalView,
            closeInternalView: hideInternalView,
            setQueue: (entries, index) => view?.setQueue?.(entries, index),
            canHandle: (item) => !!providerFor(item?.url),
            shouldPreferBrowser,
            isActive: () => !!active,
            getAudioElement: () => active?.kind === 'direct' ? active.player : null,
            matches: (itemOrId) => typeof itemOrId === 'object'
                ? itemKey(playback.item) === itemKey(itemOrId)
                : String(playback.item?.id || '') === String(itemOrId || ''),
            getPlaybackState: () => ({ ...playback, browserOnly: true })
        };
    }

    Object.assign(ns, { ready: true, providerFor, youtubeId, createController });
})();
