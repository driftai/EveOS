/**
 * html5AudioFallback.js
 * Handles HTML5 Audio element fallback playback as a last resort.
 */

window.FallbackAudioCore = window.FallbackAudioCore || {};

(function (core) {
    // Streaming fallback may have no player element. Stop All must still reach it.
    const active = new Set();
    core.stopHTML5Playback = () => active.forEach(audio => audio.stop());

    core.playAudioWithHTML5Fallback = function (arrayBuffer, container = null) {
        const wav = core.createWAVFromPCM(arrayBuffer);
        const url = URL.createObjectURL(new Blob([wav], { type: 'audio/wav' }));
        let audio;
        function finish(completed) {
            if (audio && !active.delete(audio)) return;
            URL.revokeObjectURL(url);
            if (!container || !audio || container.audioSource !== audio) return;
            container.audioSource = null;
            container.isPlaying = false;
            container.isStartingPlayback = false;
            const icon = container.playButton?.querySelector('i');
            if (icon) icon.textContent = 'play_arrow';
            if (container.progressBar) container.progressBar.style.width = '0%';
            if (completed) container.onPlaybackComplete?.();
        }

        try {
            audio = new Audio(url);
            active.add(audio);
            audio.stop = () => {
                if (!active.has(audio)) return;
                try { audio.pause(); } finally { finish(false); }
            };
            audio.onended = () => finish(true);
            audio.onerror = () => finish(false);
            if (container) {
                const previous = container.audioSource;
                container.audioSource = audio;
                container.isStartingPlayback = true;
                container.isPlaying = false;
                try { previous?.stop(); } catch { /* already stopped */ }
            }
            audio.play().then(() => {
                if (container && container.audioSource === audio) {
                    container.isStartingPlayback = false;
                    container.isPlaying = true;
                }
            }).catch(error => {
                finish(false);
                console.error('Failed to start HTML5 Audio fallback:', error);
            });
            return audio;
        } catch (error) {
            finish(false);
            throw error;
        }
    };
})(window.FallbackAudioCore);
