/**
 * WikiManager Input Handler
 * Handles DOM event binding and input reading for the Wiki Manager.
 */
const WikiManagerInput = {};

WikiManagerInput.init = function () {
    console.log('WikiManagerInput initialized');
    if (window.ModuleRegistry) {
        window.ModuleRegistry.register('WikiManagerInput', WikiManagerInput);
    }
};

/**
 * Setup event handlers for buttons
 */
WikiManagerInput.setupButtonHandlers = function () {
    const setup = (id, fn, busy = false) => {
        const btn = document.getElementById(id);
        if (!btn || btn.__eveWikiInputBound) return;
        if (btn.__eveWikiFallbackHandler) {
            btn.removeEventListener('click', btn.__eveWikiFallbackHandler);
            delete btn.__eveWikiFallbackHandler;
        }
        btn.__eveWikiInputBound = true;
        // Add buttons may have a legacy direct-renderer onclick during recovery.
        // Capture the specific add action once; our submit path owns its emergency fallback.
        btn.addEventListener('click', async event => {
            if (busy) event?.stopImmediatePropagation?.();
            if (busy && btn.disabled) return;
            if (busy) btn.disabled = true;
            try { await fn(); }
            catch (error) { console.warn('Wiki input action failed:', id, error); }
            finally { if (busy) btn.disabled = false; }
        }, busy);
    };
    setup('addFandomBtn', () => this.handleAddFandomClick(), true);
    setup('addWikiBtn', () => this.handleAddWikiClick(), true);
    setup('addWikiCategoryBtn', () => this.handleAddCategoryClick(), true);
    setup('searchWikisBtn', () => window.WikiManager?.searchFandomWikis?.());
    setup('searchWikiArticlesBtn', () => window.WikiManager?.searchWikiArticles?.());
    setup('searchWikiCategoriesBtn', () => window.WikiManager?.searchWikiCategories?.());
};

/** The active form owns its input until the actual write is acknowledged. */
async function submitWikiInput(action, inputId, nameId, fallback) {
    const input = document.getElementById(inputId), nameInput = document.getElementById(nameId);
    const original = input?.value || '', originalName = nameInput?.value || '';
    const manager = window.WikiManager;
    if (typeof manager?.[action] !== 'function') {
        if (fallback && typeof window[fallback] === 'function') return window[fallback]();
        console.warn('WikiManager action unavailable:', action);
        return false;
    }
    const scope = window.WikiStore?.captureScope?.();
    const saved = await manager[action](original.trim(), originalName.trim());
    if (saved !== true || (scope && !scope.current())) return false;
    if (input && input.value === original) input.value = '';
    if (nameInput && nameInput.value === originalName) nameInput.value = '';
    return true;
}

WikiManagerInput.handleAddFandomClick = () => submitWikiInput('addFandomDomain', 'fandomDomainInput', 'fandomNameInput', 'directAddFandomDomain');
WikiManagerInput.handleAddWikiClick = () => submitWikiInput('addWikiEntry', 'wikiEntryInput', 'wikiNameInput', 'directAddWikiEntry');
WikiManagerInput.handleAddCategoryClick = () => submitWikiInput('addWikiCategory', 'wikiCategoryInput', 'wikiCategoryNameInput');
window.WikiManagerInput = WikiManagerInput;
