/**
 * Page Freeze Recovery Module (Facade)
 * 
 * Handles recovery logic for page freeze conditions.
 * Delegates to PFRCSE and PFROps.
 * 
 * @version 1.0.1 (Modularized)
 */

const PageFreezeRecovery = {
    version: '1.0.1',
    _initialized: false,

    /**
     * Initialize the module
     */
    init() {
        if (this._initialized) return this;

        // Ensure submodules are present (soft check)
        if (!window.PFRCSE) console.warn('PageFreezeRecovery: PFRCSE not found');
        if (!window.PFROps) console.warn('PageFreezeRecovery: PFROps not found');

        this._initialized = true;
        return this;
    },

    /**
     * Recover from a Google CSE related freeze
     * @param {Object} state - Reference to PageFreezeDetector state
     * @param {Function} showNotification - Function to show notifications
     */
    recoverFromGoogleCSEFreeze(state, showNotification) {
        if (window.PFRCSE) {
            try {
                PFRCSE.recoverFromGoogleCSEFreeze(state, showNotification);
            } catch (error) {
                // Return to general recovery if specialized recovery fails
                this.performGeneralRecovery(state, showNotification);
            }
        } else {
            console.error('PageFreezeRecovery: PFRCSE missing, falling back to general recovery');
            this.performGeneralRecovery(state, showNotification);
        }
    },

    /**
     * Perform general recovery from any freeze
     * @param {Object} state - Reference to PageFreezeDetector state
     * @param {Function} showNotification - Function to show notifications
     * @param {Function} showManualOptions - Function to show manual recovery options
     * @param {Object} config - Configuration object
     */
    performGeneralRecovery(state, showNotification, showManualOptions, config = {}) {
        console.log('PageFreezeRecovery: Performing general recovery');

        // Increment reset counter
        if (state) {
            state.resetCount = (state.resetCount || 0) + 1;
        }

        try {
            // Stop intensive JavaScript operations via delegate
            this.stopIntensiveOperations();


            // Show recovery notification with options
            const maxResets = config.maxConsecutiveResets || 3;
            if (!state || state.resetCount <= maxResets) {
                if (showNotification) {
                    showNotification('Search animations were paused. Page recovery is not confirmed; consider manual recovery.');
                }
            } else {
                // Show manual recovery options if we've exceeded automatic reset limit
                if (showManualOptions) {
                    showManualOptions();
                }
            }
        } catch (error) {
            console.error('PageFreezeRecovery: Error during general recovery:', error);

            // Last resort: show manual recovery button
            if (showManualOptions) {
                showManualOptions();
            }
        }
    },

    /**
     * Perform a deep recovery when user requests it
     * @param {Function} showNotification - Function to show notifications
     */
    performDeepRecovery(showNotification) {
        console.log('PageFreezeRecovery: Performing deep recovery');

        try {
            // Use the existing CSE owner rather than resetting unrelated modules,
            // clearing persistent data, or removing scripts outside its containers.
            if (typeof window.PFRCSE?.recoverFromGoogleCSEFreeze !== 'function') {
                throw new Error('CSE recovery owner unavailable');
            }
            window.PFRCSE.recoverFromGoogleCSEFreeze(null, showNotification);
        } catch (error) {
            console.error('PageFreezeRecovery: Error during deep recovery:', error);
            if (showNotification) {
                showNotification('Recovery failed. Please try reloading the page.');
            }
        }
    },

    /**
     * Stop potentially intensive JavaScript operations
     */
    stopIntensiveOperations() {
        if (window.PFROps) {
            PFROps.stopIntensiveOperations();
        } else {
            console.warn("PageFreezeRecovery: no owned animation recovery available");
        }
    },

    /**
     * Clear timers with IDs over a specified threshold
     * @param {number} threshold - Minimum timer ID to clear
     */
    clearTimersOverThreshold(threshold) {
        if (window.PFROps) {
            return PFROps.clearTimersOverThreshold(threshold);
        }
    }
};

// Auto-initialize
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => PageFreezeRecovery.init());
} else {
    PageFreezeRecovery.init();
}

// Register with ModuleRegistry if available
if (window.ModuleRegistry && typeof ModuleRegistry.register === 'function') {
    ModuleRegistry.register('PageFreezeRecovery', PageFreezeRecovery);
}

// Expose globally
window.PageFreezeRecovery = PageFreezeRecovery;
