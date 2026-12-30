/**
 * Page Freeze Recovery - Operations Component
 * 
 * Handles general system operations for recovery (stopping scripts, clearing timers).
 * 
 * @version 1.0.0
 */

const PFROps = {
    /**
     * Stop potentially intensive JavaScript operations
     */
    stopIntensiveOperations() {
        // Only pause animations owned by the Search Monitor's CSE containers.
        // Other modules (including playback and persistence) retain their timers and media.
        for (const id of ['google-searchbox-container', 'google-results-container']) {
            const root = document.getElementById(id);
            root?.getAnimations?.({ subtree: true }).forEach(animation => animation.pause());
        }
    },

    /** Compatibility entry point: numeric IDs do not establish timer ownership. */
    clearTimersOverThreshold() {
        console.warn('PFROps: refusing to clear unowned timers');
        return 0;
    }
};

// Register with ModuleRegistry if available
if (window.ModuleRegistry && typeof ModuleRegistry.register === 'function') {
    ModuleRegistry.register('PFROps', PFROps);
}

window.PFROps = PFROps;
