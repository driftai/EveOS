// A narrow held intent validator, not a scope projector or writer.
window.EveDataStore = window.EveDataStore || {};
(function (ns) {
    'use strict';
    const record = value => value !== null && typeof value === 'object' && !Array.isArray(value);
    const name = value => typeof value === 'string' && value !== '' && value === value.trim();
    const component = value => name(value) && !value.includes(':');
    const cardIntentShape = value => record(value) && Object.keys(value).sort().join(',') === 'categoryName,workspaceId'
        && component(value.workspaceId) && component(value.categoryName);
    const changedOwners = Object.freeze(['eveLibraryConnections','eveLibraryData','eveV22Data']);
    function verifyCardIntent(intent, before, after, changed, wire) {
        if (!cardIntentShape(intent) || wire(changed) !== wire(changedOwners)) return false;
        const {workspaceId,categoryName} = intent, card = workspaceId+'::'+categoryName;
        const uniqueRows = rows => Array.isArray(rows) && rows.every(row=>record(row) && name(row.id))
            && new Set(rows.map(row=>row.id)).size === rows.length;
        function partition(state) {
            const {bookmarks,library,...unchanged} = state;
            const {links,config,...otherBookmarks} = bookmarks, {categories,connections,...otherLibrary} = library;
            if (!Array.isArray(config.workspaces) || !uniqueRows(links) || !uniqueRows(connections) || !record(categories)) return null;
            const pending = [...config.workspaces], workspaces = new Set(), folded = new Set();
            while (pending.length) {
                const row = pending.pop(), key = row?.id;
                if (!component(key) || folded.has(key.toLowerCase()) || !Array.isArray(row.subTabs)) return null;
                workspaces.add(key); folded.add(key.toLowerCase()); pending.push(...row.subTabs);
            }
            if (!workspaces.has(workspaceId) || !Object.hasOwn(categories,card)) return null;
            const unambiguous = (workspace,category) => component(workspace) && component(category) && workspaces.has(workspace)
                && (workspace+'::'+category === card || (workspace+'::'+category).toLowerCase() !== card.toLowerCase());
            const inCard = (workspace,category) => workspace === workspaceId && category === categoryName;
            const bucket = categories[card];
            if (!record(bucket) || !uniqueRows(bucket.entries) || !Object.keys(categories).every(key => {
                const parts = key.split('::'); return parts.length === 2 && unambiguous(...parts);
            })) return null;
            if (links.some(row => !unambiguous(row.workspace,row.category)
                || (Object.hasOwn(row,'categoryName') && row.categoryName !== row.category))) return null;
            const selectedLinks = new Set(links.filter(row=>inCard(row.workspace,row.category)).map(row=>row.id));
            const entries = new Set(bucket.entries.map(row=>row.id));
            const attached = new Set();
            for (const row of connections) {
                if (!unambiguous(row.workspace,row.categoryName)
                    || (Object.hasOwn(row,'category') && row.category !== row.categoryName)) return null;
                const selected = inCard(row.workspace,row.categoryName);
                if (selected !== selectedLinks.has(row.linkId)) return null;
                if (selected && (!entries.has(row.libraryEntryId) || attached.has(row.linkId)
                    || (Object.hasOwn(row,'entryId') && row.entryId !== row.libraryEntryId))) return null;
                if (selected) attached.add(row.linkId);
            }
            if (!selectedLinks.size) return null;
            return {outside:{...unchanged,config,otherBookmarks,otherLibrary,
                links:links.filter(row=>!selectedLinks.has(row.id)),
                categories:Object.fromEntries(Object.entries(categories).filter(([key])=>key!==card)),
                connections:connections.filter(row=>!inCard(row.workspace,row.categoryName))},
            selected:[links.filter(row=>selectedLinks.has(row.id)),bucket,connections.filter(row=>inCard(row.workspace,row.categoryName))]};
        }
        try {
            const a=partition(before), b=partition(after);
            return !!a && !!b && wire(a.outside) === wire(b.outside)
                && a.selected.every((value,i)=>wire(value)!==wire(b.selected[i]));
        } catch { return false; }
    }
    function verifyPhysicalCardIntent(intent, before, after, changed, wire) {
        const view = state => ({
            bookmarks:{config:state.eveV22Config,links:state.eveV22Data},
            library:{categories:state.eveLibraryData,connections:state.eveLibraryConnections}
        });
        return verifyCardIntent(intent,view(before),view(after),changed,wire);
    }
    ns._detachedCardIntent = Object.freeze({cardIntentShape,verifyCardIntent,verifyPhysicalCardIntent});
})(window.EveDataStore);
