window.EveLibrary = window.EveLibrary || {};
window.EveLibrary.ConnectionsCoreModules = window.EveLibrary.ConnectionsCoreModules || {};

(function () {
    window.EveLibrary.ConnectionsCoreModules.createActionsPromote = function createActionsPromote(Core) {
        function getRatings() {
            return window.EveLibrary?.Ratings;
        }

        function promoteLink(linkId, options = {}) {
            return promoteLinkWithData(linkId, {}, options);
        }

        function promoteLinkWithData(linkId, entryData, options = {}) {
            const link = Core.findLinkById(linkId);
            if (!link) {
                showToast?.('Link not found', 'error');
                return null;
            }

            const existing = Core.findConnectionByLinkId(linkId);
            if (existing) {
                if (Object.keys(entryData || {}).length === 0) {
                    showToast?.('This bookmark is already linked to library', 'info');
                }
                return existing;
            }

            const categoryName = link.category || 'Unsorted';
            const workspaceId = Core.normalizeWorkspaceId(link.workspace);
            const state = window.EveLibrary.State;
            const storage = window.EveLibrary.Storage;
            if (!state || !storage) return null;
            const deferSave = !!options.deferSave;
            const silent = !!options.silent;

            const lib = state.getCategoryLibrary(categoryName, workspaceId);
            const Ratings = getRatings();
            const safeData = entryData || {};

            const newEntry = {
                id: `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`,
                title: safeData.title || link.title || 'Untitled',
                titleAltNames: Array.isArray(safeData.titleAltNames) ? safeData.titleAltNames.slice() : [],
                mediaTypes: safeData.mediaTypes || ['graphicNovels'],
                author: '',
                authorAltNames: [],
                artist: '',
                genre: '',
                status: safeData.status || Core.getDefaultStatus(categoryName, workspaceId),
                chapter: safeData.chapter || 0,
                season: safeData.season || (safeData.mediaTypes && safeData.mediaTypes.includes('films') ? 1 : 0),
                episode: safeData.episode || 0,
                sourceUrl: safeData.sourceUrl || link.url || '',
                summary: safeData.summary || '',
                rating: '',
                apiRatings: (Ratings?.createEmptyApiRatings
                    ? Ratings.createEmptyApiRatings()
                    : { anilist: null, myanimelist: null, mangadex: null,
                        kitsu: null, tvmaze: null, mangaupdates: null, comick: null,
                        openlibrary: null, wlnupdates: null, itunes: null }),
                sourceStatus: '',
                sourceSignals: Ratings?.createEmptySourceSignals
                    ? Ratings.createEmptySourceSignals()
                    : null,
                derivedRatings: null,
                language: '',
                tags: [],
                dateAdded: new Date().toISOString(),
                lastEdited: new Date().toISOString(),
                favorite: false,
                image: safeData.image || ''
            };
            if (Ratings?.applyDerivedRatings) {
                Ratings.applyDerivedRatings(newEntry);
            }

            lib.entries.push(newEntry);
            Core.invalidateEntryIndex?.();
            if (!deferSave) {
                storage.saveLibrary();
            }

            const connection = {
                id: Core.generateId(),
                linkId: String(link.id),
                libraryEntryId: newEntry.id,
                categoryName,
                workspace: workspaceId,
                createdAt: new Date().toISOString()
            };

            Core.connections.push(connection);
            Core.invalidateConnectionIndex?.();
            if (!deferSave) {
                Core.saveConnections();
            }

            if (!silent && Object.keys(safeData).length === 0) {
                showToast?.('Bookmark added to library', 'success');
            }
            return connection;
        }

        function unlinkLink(linkId, removeEntry) {
            const conn = Core.findConnectionByLinkId(linkId);
            if (!conn) return false;

            if (removeEntry) {
                const found = Core.findEntryByConnection(conn);
                if (found?.entry) {
                    const state = window.EveLibrary.State;
                    const lib = state.getCategoryLibrary(found.categoryName, found.workspaceId || conn.workspace);
                    lib.entries = (lib.entries || []).filter(item => item.id !== found.entry.id);
                    window.EveLibrary.Storage?.saveLibrary?.();
                }
            }

            Core.connections = Core.connections.filter(item => String(item.linkId) !== String(linkId));
            Core.saveConnections();
            return true;
        }

        function removeByLinkId(linkId, options = {}) {
            const before = Core.connections.length;
            Core.connections = Core.connections.filter(item => String(item.linkId) !== String(linkId));
            if (Core.connections.length !== before) {
                Core.saveConnections(options);
            }
        }

        function removeByLinkIds(linkIds, options = {}) {
            const validIds = new Set((Array.isArray(linkIds) ? linkIds : [linkIds])
                .map((value) => String(value || '').trim())
                .filter(Boolean));
            if (!validIds.size) return;
            const before = Core.connections.length;
            Core.connections = Core.connections.filter(item => !validIds.has(String(item.linkId || '').trim()));
            if (Core.connections.length !== before) {
                Core.saveConnections(options);
            }
        }

        function removeByLibraryEntries(categoryName, entryIds, workspaceId, options = {}) {
            const ids = new Set(entryIds.map(String));
            if (!ids.size) return;
            const before = Core.connections.length;
            const normalizedCategory = Core.normalizeCategoryName(categoryName);
            const normalizedWorkspace = String(workspaceId || '').trim();
            Core.connections = Core.connections.filter(item => {
                if (Core.normalizeCategoryName(item.categoryName) !== normalizedCategory) return true;
                if (!ids.has(String(item.libraryEntryId))) return true;
                if (!normalizedWorkspace) return false;
                return Core.normalizeWorkspaceId(item.workspace) !== Core.normalizeWorkspaceId(normalizedWorkspace);
            });
            if (Core.connections.length !== before) {
                Core.saveConnections(options);
            }
        }

        function removeByLibraryEntry(categoryName, entryId, workspaceId, options = {}) {
            return removeByLibraryEntries(categoryName, [entryId], workspaceId, options);
        }

        return {
            promoteLink,
            promoteLinkWithData,
            unlinkLink,
            removeByLinkId,
            removeByLinkIds,
            removeByLibraryEntry,
            removeByLibraryEntries
        };
    };
})();
