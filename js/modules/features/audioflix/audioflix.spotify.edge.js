// Official Spotify Embed policy: licensed Edge Beta app window + Windows process audio endpoint.
// This window has a separate lifecycle from the managed Spotify Engine.
window.EveAudioflixSpotifyEdge = window.EveAudioflixSpotifyEdge || {};
(function () {
  'use strict';
  const ns = window.EveAudioflixSpotifyEdge;
  if (ns.ready) return;
  const media = () => window.EveAudioflixSpotifyMedia;
  const native = () => window.EveAudioflixNative;
  const handoff = () => window.EveAudioflixSpotifyEdgeHandoff;
  const policyOf = item => window.EveAudioflixPlaybackPolicy?.resolve?.(item) || {};
  const spotify = item => media()?.fromItem?.(item);
  const gain = value => window.EveAudioflixSpotifyVolume?.effectiveGain?.(value)
    ?? Math.max(0, Math.min(1, Number(value) || 0));
  let installed = false, active = false, starting = false, item = null;
  let epoch = 0, pollTimer = 0, pollFlight = false, lastState = '', lastRoute = false, missingStatuses = 0;
  let volumeFlight = false, volumePending = null, seekFlight = false, seekPending = null, playbackRevision = 0;
  let lastEndedRevision = -1, windowToggle = null, windowHidden = false, edgePanel = null, edgePanelExpanded = false;
  let playback = { item: null, paused: true, currentTime: 0, duration: 0, ended: false,
    provider: 'spotify', browserOnly: true, edgeEmbed: true };
  const fire = (event, detail) => window.dispatchEvent(new CustomEvent(event, { detail }));
  const progress = () => fire('eve:audioflix-progress', { ...playback });
  function notify(status, error = false, detail = {}) {
    fire('eve:audioflix-playback', { status, item, provider: 'spotify', browserOnly: true,
      edgeEmbed: true, error, ...detail });
  }
  async function request(action, payload = {}, timeout = 15000) {
    if (!native()?.request) throw new Error('EveOS local bridge is unavailable. Open EveOS through localhost.');
    const result = await native().request('/api/audioflix/spotify-edge/command', {
      method: 'POST', timeout, body: JSON.stringify({ action, payload })
    });
    if (!result?.ok) throw new Error(result?.reason || result?.message || 'Spotify Edge Beta transport failed.');
    return result;
  }
  // White is an approved monochrome Spotify mark on this dark control.
  // The orange housing belongs to EveOS; the official logo is never recolored.
  const SPOTIFY_ICON = 'https://storage.googleapis.com/pr-newsroom-wp/1/2023/05/Spotify_Primary_Logo_RGB_White.png';
  function updateWindowToggle() {
    if (!windowToggle) return;
    windowToggle.disabled = !active;
    windowToggle.title = windowHidden ? 'Show the Spotify Edge Beta player' : 'Hide the Spotify Edge Beta player';
    windowToggle.setAttribute('aria-label', windowToggle.title);
    windowToggle.textContent = windowHidden ? 'Show Spotify' : 'Hide Spotify';
  }
  function mountWindowToggle() {
    // The dedicated Edge player can be controlled from Internal Player only;
    // no floating button obscures AudioFlix's library, game, or Nexus surfaces.
    if (!edgePanelExpanded || !edgePanel || typeof document === 'undefined') return;
    const stage = edgePanel.getStage?.();
    const controls = stage?.querySelector?.('header > div:last-child');
    if (!controls) return;
    if (windowToggle && controls.contains?.(windowToggle)) { updateWindowToggle(); return; }
    const button = document.createElement('button');
    button.type = 'button'; button.dataset.edgeWindowToggle = 'true';
    button.style.cssText = 'border:1px solid #b78645;border-radius:16px;background:#59391f;color:#fff;padding:5px 10px;cursor:pointer';
    button.addEventListener('click', () => {
      if (!active || button.disabled) return;
      const action = windowHidden ? 'show' : 'hide';
      button.disabled = true;
      request(action, {}, 8000).then(() => {
        windowHidden = action === 'hide'; updateWindowToggle();
        notify(action === 'show' ? 'Spotify Edge Beta window shown.' : 'Spotify Edge Beta window hidden.');
      }).catch(error => notify(`Spotify window control: ${error.message}`, true))
        .finally(updateWindowToggle);
    });
    controls.prepend(button); windowToggle = button; updateWindowToggle();
  }
  function mountQueueControls() {
    if (!edgePanelExpanded || !edgePanel || typeof document === 'undefined') return;
    const stage = edgePanel.getStage?.();
    const tools = stage?.querySelector?.('.audioflix-provider-tools');
    if (!tools) return;
    for (const [action, title] of [['toggle-internal-shuffle', 'Shuffle order'],
                                    ['loop-music-group', 'Loop group']]) {
      if (tools.querySelector?.(`[data-edge-queue-action="${action}"]`)) continue;
      const button = document.createElement('button');
      button.type = 'button'; button.dataset.edgeQueueAction = action;
      button.textContent = title;
      button.addEventListener('click', () => {
        window.EveAudioflix?.queueConnection?.action?.(action);
        syncEdgePanel();
      });
      tools.append(button);
    }
  }
  // The existing AudioFlix transport view is presentation, not another Spotify
  // iframe. Keep the single Edge host as the sole provider and audio output.
  function panelController(audio) {
    if (edgePanel) return edgePanel;
    const factory = window.EveAudioflixInternalPlayer?.createController;
    if (typeof factory !== 'function') throw new Error('The EveOS Internal Player is unavailable. Reload EveOS.');
    edgePanel = factory({
      onClose: () => closeEdgePanel(),
      onToggle: () => (playback.paused ? audio.resume() : audio.pause()),
      onStep: delta => window.EveAudioflix?.queueConnection?.step?.(delta),
      onJump: index => window.EveAudioflix?.queueConnection?.jump?.(index),
      onSeek: seconds => audio.seek(seconds),
      getVolumeItem: () => item,
      onVolume: (level, options = {}) => {
        if (!item) return;
        const bounded = Math.max(0, Math.min(1, Number(level) || 0));
        if (options.persist !== false && item.id != null)
          window.EveAudioflixState?.setItemVolume?.(item.type || 'music', item.id, bounded);
        audio.updateItemVolume(item.id, bounded, options);
      },
      // The official Spotify embed does not expose a reliable rate setting.
      onRate: () => edgePanel?.setStatus?.('Spotify controls playback speed in its own player.')
    });
    return edgePanel;
  }
  function syncEdgePanel() {
    if (!edgePanelExpanded || !edgePanel || !active) return;
    edgePanel.sync?.({ ...playback });
    const queue = window.EveAudioflix?.queueConnection?.snapshot?.();
    edgePanel.setQueue?.(queue?.entries || [], queue?.currentIndex ?? 0);
    const stage = edgePanel.getStage?.();
    // Keep the same controls as the managed Spotify queue, even if the user
    // opens the panel before starting Play Group. Disable unavailable actions.
    for (const [offset, selector] of [[-1, '[data-url-player-action="prev"]'],
                                      [1, '[data-url-player-action="next"]']]) {
      const button = stage?.querySelector?.(selector);
      if (!button) continue;
      button.hidden = false;
      button.disabled = !queue?.entries?.length || (offset < 0
        ? queue.currentIndex <= 0 : queue.currentIndex >= queue.entries.length - 1);
    }
    const tools = stage?.querySelector?.('.audioflix-provider-tools');
    if (tools) tools.hidden = false;
    const usable = Array.isArray(queue?.entries) && queue.entries.length > 0;
    for (const action of ['toggle-internal-shuffle', 'loop-music-group']) {
      const button = stage?.querySelector?.(`[data-edge-queue-action="${action}"]`);
      if (!button) continue;
      button.disabled = !usable;
      const on = action === 'toggle-internal-shuffle' ? queue?.shuffle === true : queue?.loop === true;
      button.setAttribute?.('aria-pressed', String(on));
      button.textContent = (action === 'toggle-internal-shuffle' ? 'Shuffle order' : 'Loop group') + (on ? ' on' : '');
    }
  }
  function showEdgePanel(audio) {
    if (!active || !item) return false;
    const view = panelController(audio);
    const frame = view.open(item, 'Spotify', { expanded: true, visible: true });
    // Never embed Spotify a second time in the EveOS UI: the native Edge app
    // window retains session, output, queue ownership, and authorization.
    frame?.replaceChildren?.();
    view.setVisualVisible?.(false);
    view.setStatus?.('Spotify plays through the dedicated Edge window and your selected CABLE output.');
    const rate = view.getStage?.()?.querySelector?.('.audioflix-provider-rate');
    if (rate) { rate.disabled = true; rate.title = 'Playback speed is controlled by Spotify'; }
    edgePanelExpanded = true;
    mountWindowToggle(); mountQueueControls();
    syncEdgePanel();
    return true;
  }
  function closeEdgePanel() {
    edgePanelExpanded = false;
    edgePanel?.hide?.();
    return true;
  }
  function update(status) {
    if (status?.identity && spotify(item)?.spotifyUri !== status.identity) return;
    if (Number.isSafeInteger(status?.mediaRevision)) playbackRevision = status.mediaRevision;
    const state = status?.state || {};
    windowHidden = status?.windowHidden === true;
    if (active) updateWindowToggle();
    playback.currentTime = Math.max(0, Number(state.currentTime || 0));
    playback.duration = Math.max(0, Number(state.duration || playback.duration || item?.duration || 0));
    playback.paused = state.paused !== false;
    playback.ended = state.ended === true;
    const key = `${status.status}/${playback.paused ? 'paused' : 'playing'}`;
    if (key !== lastState) {
      lastState = key;
      if (status.status === 'route-error') notify(status.message || 'CABLE output could not be assigned.', true);
      else if (status.status === 'route-pending') notify(status.message || 'Waiting for Spotify audio on CABLE.');
      else if (playback.paused === false) notify(`Playing ${item?.title || 'Spotify track'} through Edge`);
      else notify(status.message || 'Spotify card is ready; automatic Play will be attempted.');
    }
    if (status.routeConfirmed && !lastRoute) {
      lastRoute = true;
      notify(`Spotify Edge Beta audio routed to ${status.deviceName || 'selected output'}`);
    }
    window.EveAudioflixSpotifyEdgeFailures?.observe?.(status, item, notify);
    progress();
    syncEdgePanel();
    if (state.ended === true && status.endedRevision === status.mediaRevision
        && Number.isSafeInteger(status.endedRevision) && status.endedRevision >= 0
        && lastEndedRevision !== status.endedRevision && !starting) {
      lastEndedRevision = status.endedRevision;
      // Existing EveOS QueueCompletion consumes only this exact item+run.
      notify('Ended');
    }
  }
  function exactItem(identity) {
    const list = window.EveAudioflixState?.ensure?.()?.music || [];
    const matches = list.filter(entry => policyOf(entry).spotifyMethod === 'embed'
      && spotify(entry)?.spotifyUri === identity);
    const queue = window.EveAudioflix?.queueConnection?.snapshot?.();
    const queueId = queue?.entries?.[queue.currentIndex]?.id;
    return matches.find(entry => String(entry.id) === String(queueId))
      || (item && matches.find(entry => String(entry.id) === String(item.id)))
      || (matches.length === 1 ? matches[0] : null);
  }
  function adopt(result) {
    const recovered = exactItem(result?.identity);
    if (!recovered) return false;
    const queue = window.EveAudioflix?.queueConnection?.snapshot?.();
    const queueOwns = queue?.isPlaying === true
      && String(queue.entries?.[queue.currentIndex]?.id) === String(recovered.id);
    active = true; item = recovered; starting = false; missingStatuses = 0;
    playbackRevision = Number.isSafeInteger(result.mediaRevision) ? result.mediaRevision : 0;
    playback = { item, currentTime: 0, duration: Number(item.duration || 0), paused: true,
      ended: false, provider: 'spotify', browserOnly: true, edgeEmbed: true };
    lastState = ''; lastRoute = false;
    if (result?.state?.ended === true && !queueOwns) lastEndedRevision = result.endedRevision;
    update(result);
    notify(`Reconnected to ${item.title || 'the active Spotify card'} in Edge Beta.`);
    return true;
  }
  function ensurePolling() { if (!pollTimer) pollTimer = setInterval(poll, 1000); }
  async function poll() {
    if (pollFlight) return; pollFlight = true; const observed = epoch;
    try {
      const result = await native()?.request?.('/api/audioflix/spotify-edge/status',
        { method: 'GET', timeout: 2500 });
      if (starting || observed !== epoch) return;
      if (!result?.running) {
        if (!active || ++missingStatuses < 3) return;
        active = false;
        notify('Spotify Edge Beta is unavailable. EveOS will keep checking this exact owner.', true);
      } else {
        missingStatuses = 0;
        if (!window.EveAudioflixSpotifyEdgeQueue?.reconcile?.(result)) { if (active) update(result); else adopt(result); }
      }
    } catch { /* Preserve a running provider during a transient server status failure. */ } finally { pollFlight = false; }
  }
  async function stopEdge() {
    volumePending = null; seekPending = null;
    if (!active && !starting) return;
    ++epoch;
    try { await request('stop', {}, 9000); }
    catch (error) {
      notify(`Spotify Edge Beta stop needs attention: ${error.message}`, true);
      active = true; // fail closed; do not open a second provider over the first
      throw error;
    }
    closeEdgePanel();
    active = false; starting = false; item = null;
    lastRoute = false; lastState = '';
    playback = { item: null, paused: true, currentTime: 0, duration: 0, ended: false,
      provider: 'spotify', browserOnly: true, edgeEmbed: true };
    if (windowToggle) windowToggle.disabled = true;
    windowHidden = false; lastEndedRevision = -1;
  }
  async function playEdge(nextItem, original, resolvedPolicy) {
    volumePending = null; seekPending = null;
    const identity = spotify(nextItem); window.EveAudioflixSpotifyEdgeFailures?.begin?.(nextItem);
    if (!identity) return original.playItem(nextItem);
    const current = ++epoch;
    // A second Play during an in-flight first Play is still a switch intent.
    // Never call global stopAll merely because the first startup is pending.
    const reuse = active;
    starting = true;
    if (!reuse) await original.stopAll();
    if (current !== epoch) return false;
    const selected = resolvedPolicy || policyOf(nextItem);
    if (selected.outputMode === 'custom' && selected.outputKind === 'browser') {
      starting = false;
      throw new Error('Official Spotify Embed requires a native output port.');
    }
    const deviceId = selected.outputKind === 'native' && /^sd:\d+$/.test(String(selected.outputId || ''))
      ? selected.outputId : '';
    try {
      if (!reuse) {
        await handoff().releaseIdleManagedEngineBeforeEmbed();
        if (current !== epoch) return false;
      }
      // The same owned Edge app window and native CABLE route are retained.
      // Distinct queue entries with an identical Spotify URL still get new revisions.
      const result = await request(reuse ? 'switch' : 'play', {
        ...identity, deviceId, gain: gain(nextItem.volume ?? 1)
      }, 25000);
      if (current !== epoch) return false;
      if (!result.running) throw new Error('Spotify Edge Beta host is not running.');
      active = true; item = nextItem; lastEndedRevision = -1; window.EveAudioflixSpotifyEdgeQueue?.claimPageOwner?.(result);
      playback = { item, currentTime: 0, duration: Number(item.duration || 0), paused: true, ended: false,
        provider: 'spotify', browserOnly: true, edgeEmbed: true };
      lastState = ''; windowHidden = result.windowHidden === true;
      updateWindowToggle();
      if (edgePanelExpanded) {
        const frame = edgePanel?.open?.(item, 'Spotify', { expanded: true, visible: true });
        frame?.replaceChildren?.();
        edgePanel?.setVisualVisible?.(false);
        edgePanel?.setStatus?.('Playing through the existing Spotify Edge Beta window.');
        mountWindowToggle(); mountQueueControls();
        syncEdgePanel();
      }
      notify(reuse ? 'Updating song in the existing Spotify Edge Beta window.'
        : 'Opening official Spotify card in Edge; attempting Play.');
      update(result);
      ensurePolling();
      window.EveAudioflixState?.recordPlay?.(nextItem);
      return true;
    } catch (error) {
      if (current === epoch) {
        // Keep ownership of an already running host on failed switch: the old
        // song may still be audible; never launch a duplicate or auto-skip it.
        if (!reuse) active = false;
        notify(`Official Spotify Embed failed: ${error.message}`, true);
      }
      throw error;
    } finally { if (current === epoch) starting = false; }
  }
  function install() {
    if (installed || !window.EveAudioflixAudio?.ready || !media()?.ready || !native()?.ready) return false;
    installed = true;
    const audio = window.EveAudioflixAudio;
    const original = {
      playItem: audio.playItem.bind(audio),
      layerPlay: typeof audio.layerPlay === 'function' ? audio.layerPlay.bind(audio) : null,
      openInternalView: audio.openInternalView.bind(audio),
      pause: audio.pause.bind(audio), resume: audio.resume.bind(audio),
      seek: audio.seek.bind(audio), stopAll: audio.stopAll.bind(audio),
      stopItemLayers: audio.stopItemLayers.bind(audio),
      updateItemVolume: audio.updateItemVolume.bind(audio),
      getPlaybackState: audio.getPlaybackState.bind(audio),
      getStatus: audio.getStatus?.bind(audio)
    };
    const originalView = {
      isOpen: audio.isInternalViewOpen?.bind(audio),
      hide: audio.hideInternalView?.bind(audio),
      close: audio.closeInternalView?.bind(audio),
      syncQueue: audio.syncQueueView?.bind(audio)
    };
    audio.isInternalViewOpen = () => (active && edgePanelExpanded) || originalView.isOpen?.() === true;
    audio.hideInternalView = () => active && edgePanelExpanded ? closeEdgePanel() : originalView.hide?.();
    audio.closeInternalView = () => active && edgePanelExpanded ? closeEdgePanel() : originalView.close?.();
    audio.syncQueueView = (...args) => {
      const result = originalView.syncQueue?.(...args);
      syncEdgePanel();
      return result;
    };
    audio.playItem = async function edgePlay(nextItem) {
      if (policyOf(nextItem).spotifyMethod !== 'embed' || !spotify(nextItem)) {
        if (active || starting) await stopEdge();
        return original.playItem(nextItem);
      }
      return playEdge(nextItem, original, policyOf(nextItem));
    };
    if (original.layerPlay) audio.layerPlay = async function edgeLayer(nextItem) {
      if (policyOf(nextItem).spotifyMethod !== 'embed' || !spotify(nextItem))
        return original.layerPlay(nextItem);
      // Explicit Spotify mode owns one browser host. Layer cards must not silently
      // construct an in-page iframe beside it.
      try { return await audio.playItem(nextItem); }
      catch (error) { notify(`Official Spotify Embed: ${error.message}`, true, { terminal: true }); return false; }
    };
    audio.openInternalView = async function edgeInternal(nextItem) {
      if (policyOf(nextItem).spotifyMethod !== 'embed' || !spotify(nextItem)) {
        if (active || starting) await stopEdge();
        return original.openInternalView(nextItem);
      }
      const selectedId = String(item?.id ?? '');
      const incomingId = String(nextItem?.id ?? '');
      const samePlayback = active && !starting && selectedId === incomingId
        && spotify(item)?.spotifyUri === spotify(nextItem)?.spotifyUri;
      // The Open inside EveOS button is *not* another Play intent. Only an
      // explicit different queue item should command a Spotify source switch.
      if (!samePlayback && await audio.playItem(nextItem) === false) return false;
      return showEdgePanel(audio);
    };
    audio.pause = async function edgePause() {
      if (!active) return original.pause();
      await request('pause'); notify('Pause requested in Spotify’s official embed.');
      return true;
    };
    audio.resume = async function edgeResume() {
      if (!active) return original.resume();
      await request('resume');
      notify('Trying Spotify’s own Play control. Use the card if automatic Play is unavailable.');
      return true;
    };
    audio.restartCurrent = async function edgeRestart(track) {
      if (!active || starting) return false;
      return playEdge(track || item, original, policyOf(track || item));
    };
    function drainEdgeSeek() {
      if (seekFlight || !seekPending) return;
      const intent = seekPending; seekPending = null; seekFlight = true;
      const work = intent.epoch === epoch && intent.revision === playbackRevision
        ? request('seek', intent.payload, 5000) : Promise.resolve();
      Promise.resolve(work).catch(error => { if (intent.epoch === epoch) notify(`Seek failed: ${error.message}`, true); })
        .finally(() => { seekFlight = false; drainEdgeSeek(); });
    }
    audio.seek = async function edgeSeek(seconds) {
      if (!active) return original.seek(seconds);
      const target = Math.max(0, Number(seconds || 0));
      if (target === 0 && playback.ended === true) return audio.restartCurrent(item);
      seekPending = { epoch, revision: playbackRevision, payload: {
        seconds: target, spotifyUri: spotify(item)?.spotifyUri, revision: playbackRevision } };
      drainEdgeSeek();
      return true;
    };
    audio.stopAll = async function edgeStop() {
      if (active || starting) await stopEdge();
      return original.stopAll();
    };
    audio.stopItemLayers = async function edgeStopItem(id, preserveProvider = false) {
      if (!preserveProvider && (active || starting) && String(item?.id) === String(id)) await stopEdge();
      return original.stopItemLayers(id, preserveProvider);
    };
    // One in-flight write + one latest intent, scoped to the active owner/revision.
    // Volume never creates a new Spotify load, Pause, Stop, or route assignment.
    function drainEdgeVolume() {
      if (volumeFlight || !volumePending) return;
      const intent = volumePending; volumePending = null; volumeFlight = true;
      const work = intent.epoch === epoch ? request('volume', intent.payload, 5000) : Promise.resolve();
      Promise.resolve(work).catch(error => { if (intent.epoch === epoch) notify(error.message, true); })
        .finally(() => { volumeFlight = false; drainEdgeVolume(); });
    }
    audio.updateItemVolume = function edgeVolume(id, value, options = {}) {
      if (!active || String(item?.id || '') !== String(id || ''))
        return original.updateItemVolume(id, value, options);
      if (!(window.EveAudioflixVolumeTarget?.allows?.(item, options) ?? options.type === undefined)) return;
      const safe = Math.max(0, Math.min(1, Number(value) || 0));
      item.volume = safe;
      volumePending = { epoch, payload: { gain: gain(safe), spotifyUri: spotify(item)?.spotifyUri, revision: playbackRevision } };
      drainEdgeVolume();
    };
    audio.getPlaybackState = () => active ? { ...playback } : original.getPlaybackState();
    if (original.getStatus) audio.getStatus = () => active
      ? { ...original.getStatus(), item, playback: { ...playback }, spotifyEdge: ns.snapshot() }
      : original.getStatus();
    ensurePolling(); void poll();
    return true;
  }
  Object.assign(ns, { ready: true, install, stop: stopEdge, adoptQueueReceipt: adopt,
    show: () => request('show'), hide: () => request('hide'),
    snapshot: () => ({ active, starting, item, playback: { ...playback }, lastRoute, windowHidden }) });
  if (!install()) window.addEventListener('load', install, { once: true });
})();
