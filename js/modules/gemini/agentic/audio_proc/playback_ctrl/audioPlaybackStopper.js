// js/modules/gemini/audio_playback_controls/audioPlaybackStopper.js

function stopAudioPlayback(container) {
    if (!container) return;
    try {
        console.log(`[stopAudioPlayback] Stopping container`, container);
    } catch (e) { console.log('[stopAudioPlayback] Stopping container (log failed)'); }

    // Cancel animation frame first
    if (container.animationFrame) {
        cancelAnimationFrame(container.animationFrame);
        container.animationFrame = null;
    }

    // Then stop the audio source
    if (container.audioSource) {
        const source = container.audioSource;
        container.audioSource = null;
        if (container.audioContext?.currentSource === source) container.audioContext.currentSource = null;
        try {
            console.log('[stopAudioPlayback] Calling audioSource.stop()');
            source.stop();
        } catch (e) {
            console.error('Error stopping audio source:', e);
        }
    }

    // If the Native Bridge (CABLE bypass) is armed, the sound the user actually hears drains from
    // the bridge's streaming queue on the server — NOT this browser AudioBufferSourceNode — so
    // stopping the source alone left it playing while only the icon flipped. Flush the bridge's
    // Gemini STREAM lane only (stopStream), NOT the voices mixer: clearing voices here would wipe
    // any soundboard sounds playing on the same CABLE output. Self-guards to a no-op when the
    // bridge is off, so browser-only playback is unaffected. Fire-and-forget.
    try {
        if (window.EveAudioflixNative && typeof window.EveAudioflixNative.stopStream === 'function') {
            window.EveAudioflixNative.stopStream();
        }
    } catch (e) { /* native flush is best-effort */ }

    // Reset position tracking
    container.playbackStartPosition = 0;

    // Update UI elements
    const progressBar = container.progressBar || container.querySelector('.audio-progress-bar');
    if (progressBar) {
        progressBar.style.width = '0%';
    }

    const timeDisplay = container.timeDisplay || container.querySelector('.audio-time');
    if (timeDisplay && container.audioDuration) {
        // formatTime is expected to be globally available from timeFormatter.js
        timeDisplay.textContent = `${formatTime(container.audioDuration)} / ${formatTime(container.audioDuration)}`;
    } else if (timeDisplay) {
        timeDisplay.textContent = '00:00 / 00:00';
    }

    const playButton = container.playButton || container.querySelector('button');
    if (playButton && playButton.querySelector('i')) {
        playButton.querySelector('i').textContent = 'play_arrow';
    }

    // Settle the live waveform back to idle.
    if (typeof container._stopWaveform === 'function') {
        try { container._stopWaveform(); } catch (e) { /* visualizer optional */ }
    }

    // Reset all flags
    container.isPlaying = false;
    container.isStartingPlayback = false;
    container.needsToStop = false;
}

function stopAllAudioPlayback() {
    // Stop any audio player containers
    const containers = document.querySelectorAll('.audio-player-container');
    console.log(`[stopAllAudioPlayback] Found ${containers.length} containers`);
    containers.forEach(container => {
        if (container.isPlaying || container.isStartingPlayback) {
            console.log('[stopAllAudioPlayback] Stopping playing container');
            stopAudioPlayback(container);
        }
    });

    window.FallbackAudioCore?.stopHTML5Playback?.();

    // Stop the interim audio scheduler and active sources
    if (window.AudioIngestCore && window.AudioIngestCore.InterimIngestHandler) {
        window.AudioIngestCore.InterimIngestHandler.stopAll();
    }

    // Stop the worklet audio if it exists
    // audioInputContext and workletNode are expected to be global, managed by audioContextManager.js
    if (typeof audioInputContext !== 'undefined' && audioInputContext && typeof workletNode !== 'undefined' && workletNode) {
        try {
            workletNode.port.postMessage({ command: 'stop' });
        } catch (e) {
            console.error('Error stopping worklet:', e);
        }
    }

    // Stop any current source in fallback mode
    if (typeof audioInputContext !== 'undefined' && audioInputContext && audioInputContext.currentSource) {
        try {
            audioInputContext.currentSource.stop();
            audioInputContext.currentSource = null;
        } catch (e) {
            console.error('Error stopping current source:', e);
        }
    }

    // Clear the audio queue and reset queue state
    // audioQueue and isPlayingFromQueue are expected to be global, managed by audioQueueManager.js
    if (typeof audioQueue !== 'undefined') {
        audioQueue = [];
    }
    if (typeof isPlayingFromQueue !== 'undefined') {
        isPlayingFromQueue = false;
    }
}
