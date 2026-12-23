// Shared fixture inputs only; each browser smoke owns its readiness and assertions.
function buildSeedPayload(extended = false) {
  const now = Date.now();
  const h18Links = Array.from({ length: 16 }, (_, index) => ({
    id: `h18-${index}`,
    title: `Dense H18 ${index}`,
    url: `https://dense.example.com/h18/${index}`,
    workspace: 'main',
    category: 'Reading',
    folderId: 'folder-h18',
    tags: ['Overflow', index % 2 === 0 ? 'Dense' : 'Clustered'],
    rating: 6.8 + ((index % 4) * 0.5),
    lastVisited: now - ((index + 1) * 24 * 60 * 60 * 1000),
    updatedAt: now - ((index + 1) * 24 * 60 * 60 * 1000),
    createdAt: now - ((200 + index) * 24 * 60 * 60 * 1000)
  }));

  return {
    links: [
      { id: 'action-alpha', title: 'Action Alpha', url: 'https://alpha.example.com/series/1', workspace: 'main', category: 'Reading', tags: ['Action', 'Adventure'], lastVisited: now - (2 * 24 * 60 * 60 * 1000), updatedAt: now - (1 * 24 * 60 * 60 * 1000), createdAt: now - (400 * 24 * 60 * 60 * 1000) },
      { id: 'action-beta', title: 'Action Beta', url: 'https://alpha.example.com/series/2', workspace: 'main', category: 'Reading', tags: ['Action', 'Drama'], lastVisited: now - (20 * 24 * 60 * 60 * 1000), updatedAt: now - (18 * 24 * 60 * 60 * 1000), createdAt: now - (900 * 24 * 60 * 60 * 1000) },
      { id: 'action-gamma', title: 'Action Gamma', url: 'https://alpha.example.com/series/3', workspace: 'main', category: 'Reading', tags: ['Action'], lastVisited: now - (200 * 24 * 60 * 60 * 1000), updatedAt: now - (190 * 24 * 60 * 60 * 1000), createdAt: now - (1500 * 24 * 60 * 60 * 1000) },
      { id: 'romance-delta', title: 'Romance Delta', url: 'https://romance.example.com/series/9', workspace: 'main', category: 'Reading', tags: ['Romance'], lastVisited: now - (4 * 24 * 60 * 60 * 1000), updatedAt: now - (2 * 24 * 60 * 60 * 1000), createdAt: now - (300 * 24 * 60 * 60 * 1000) },
      ...(extended ? [
        { id: 'notes-tagged', title: 'Notes Tagged', url: 'https://notes.example.com/series/11', workspace: 'main', category: 'Reading', lastVisited: now - (8 * 24 * 60 * 60 * 1000), updatedAt: now - (6 * 24 * 60 * 60 * 1000), createdAt: now - (180 * 24 * 60 * 60 * 1000) },
        { id: 'manual-root', title: 'Manual Root', url: 'https://misc.example.com/root', workspace: 'main', category: 'Reading', lastVisited: now - (5 * 24 * 60 * 60 * 1000), updatedAt: now - (5 * 24 * 60 * 60 * 1000), createdAt: now - (120 * 24 * 60 * 60 * 1000) },
      ] : [])
    ].concat(h18Links),
    bookmarkFolders: {
      'main::Reading': {
        nodes: [
          {
            id: 'folder-h18',
            parentId: null,
            name: 'H18',
            order: 0,
            createdAt: now - 1000,
            updatedAt: now - 1000,
            clickBehaviorMode: 'inherit',
            taskMode: 'inherit'
          }
        ],
        settings: { clickBehaviorMode: 'inherit' }
      }
    },
    config: {
      activeWorkspace: 'main',
      workspaces: [{ id: 'main', name: 'Main', icon: 'folder' }],
      cardFolderViewModes: { 'main::Reading': true }
    },
    libraries: {
      'main::OtherCategory': {
        dataType: 'graphicNovels',
        entries: [
          { id: 'entry-alpha', title: 'Entry Alpha', ...(extended ? { author: 'Writer One', authorAltNames: ['W. One'] } : {}), genre: 'Action, Adventure', language: 'English', libraryStatus: { id: 'reading', label: 'Reading' }, rating: 4.5, apiRatings: { anilist: 8.6, ...(extended ? { myanimelist: 8.4, mangadex: 8.8 } : {}) }, chapter: 48, ...(extended ? { demographic: 'Seinen' } : {}), publicationYear: 2022 },
          { id: 'entry-beta', title: 'Entry Beta', ...(extended ? { author: 'Writer Two' } : {}), genre: 'Action, Drama', language: 'ja', libraryStatus: { id: 'completed', label: 'Completed' }, rating: 3.5, apiRatings: { anilist: 7.1, ...(extended ? { myanimelist: 7.4, mangadex: 7.0 } : {}) }, chapter: 128, ...(extended ? { demographic: 'Shonen' } : {}), publicationYear: 2018 },
          { id: 'entry-gamma', title: 'Entry Gamma', ...(extended ? { author: 'Writer One' } : {}), genre: 'Action', language: 'Korean', libraryStatus: { id: 'plan_to_read', label: 'Plan to Read' }, rating: 4.75, apiRatings: { anilist: 9.1, ...(extended ? { myanimelist: 9.3, mangadex: 9.0 } : {}) }, chapter: 512, ...(extended ? { demographic: 'Seinen' } : {}), publicationYear: 2009 },
          { id: 'entry-delta', title: 'Entry Delta', ...(extended ? { author: 'Writer Three' } : {}), genre: 'Romance', language: 'English', libraryStatus: { id: 'on_hold', label: 'On Hold' }, rating: 3.25, apiRatings: { anilist: 6.8, ...(extended ? { myanimelist: 6.9, mangadex: 6.7 } : {}) }, chapter: 12, ...(extended ? { demographic: 'Josei' } : {}), publicationYear: 2024 },
          ...(extended ? [{ id: 'entry-notes-tagged', title: 'Notes Tagged Entry', author: 'Writer Four', tags: ['Male Protagonist', 'Fantasy'], language: 'English', libraryStatus: { id: 'reading', label: 'Reading' }, rating: 4.1, apiRatings: { anilist: 8.0, myanimelist: 7.9, mangadex: 8.2 }, chapter: 34, publicationYear: 2021 }] : [])
        ]
      }
    },
    connections: [
      { id: 'conn-alpha', linkId: 'action-alpha', workspace: 'main', categoryName: 'OtherCategory', libraryEntryId: 'entry-alpha' },
      { id: 'conn-beta', linkId: 'action-beta', workspace: 'main', categoryName: 'OtherCategory', libraryEntryId: 'entry-beta' },
      { id: 'conn-gamma', linkId: 'action-gamma', workspace: 'main', categoryName: 'OtherCategory', libraryEntryId: 'entry-gamma' },
      { id: 'conn-delta', linkId: 'romance-delta', workspace: 'main', categoryName: 'OtherCategory', libraryEntryId: 'entry-delta' },
      ...(extended ? [{ id: 'conn-notes-tagged', linkId: 'notes-tagged', workspace: 'main', categoryName: 'OtherCategory', libraryEntryId: 'entry-notes-tagged' }] : [])
    ]
  };
}

async function seedSmartViewsStorage(page, seed) {
  await page.addInitScript((payload) => {
    localStorage.setItem('eveV22Data', JSON.stringify(payload.links));
    localStorage.setItem('eveV22Config', JSON.stringify(payload.config));
    localStorage.setItem('eveV22BookmarkFolders', JSON.stringify(payload.bookmarkFolders));
    localStorage.setItem('eveLibraryData', JSON.stringify(payload.libraries));
    localStorage.setItem('eveLibraryConnections', JSON.stringify(payload.connections));
  }, seed);
}

module.exports = { buildSeedPayload, seedSmartViewsStorage };
