const path = require('path');
const { chromium } = require('playwright');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const FILE_URL = 'file:///' + path.join(REPO_ROOT, 'EveOS.html').replace(/\\/g, '/');

function buildSeedPayload() {
  return {
    links: [
      { id: 'alpha-root', title: 'Alpha Root Bookmark', url: 'https://example.com/alpha-root', workspace: 'main', category: 'Alpha', done: false, tags: ['alpha', 'root'] },
      { id: 'alpha-folder', title: 'Alpha Folder Bookmark', url: 'https://example.com/alpha-folder', workspace: 'main', category: 'Alpha', folderId: 'alpha-folder', done: false, tags: ['alpha', 'folder'] },
      { id: 'alpha-subfolder', title: 'Alpha Nested Bookmark', url: 'https://example.com/alpha-sub', workspace: 'main', category: 'Alpha', folderId: 'alpha-sub', done: false, tags: ['alpha', 'nested'] },
      { id: 'beta-child', title: 'Beta Child Bookmark', url: 'https://example.com/beta-child', workspace: 'child', category: 'Beta', done: false, tags: ['beta', 'child'] }
    ],
    config: {
      activeWorkspace: 'main',
      viewMode: 'grid',
      showInactiveTabs: true,
      showHiddenSidebarGroups: true,
      workspaces: [
        {
          id: 'main',
          name: 'Main',
          icon: 'folder',
          subTabs: [
            { id: 'child', name: 'Child Tab', icon: 'folder', hiddenInParent: false, subTabs: [] }
          ]
        }
      ],
      categoryOrder: ['Alpha', 'Beta']
    },
    bookmarkFolders: {
      'main::Alpha': {
        nodes: [
          { id: 'alpha-folder', parentId: null, name: 'Research', order: 0 },
          { id: 'alpha-sub', parentId: 'alpha-folder', name: 'Deep Notes', order: 0 }
        ]
      }
    },
    libraries: {
      'main::Alpha': {
        dataType: 'graphicNovels',
        entries: [
          {
            id: 'lib-alpha-1',
            title: 'Alpha Library',
            summary: 'Alpha library summary',
            status: 'Reading',
            author: 'Nova',
            genre: 'Test'
          }
        ]
      }
    }
  };
}

async function waitForApp(page) {
  await page.waitForFunction(() => (
    typeof window.renderDashboard === 'function'
    && typeof window.renderSidebar === 'function'
    && !!window.EveOS?.SearchAdvanced?.Index
    && !!window.EveConstellationMap?.openAllMap
    && !!window.EveBookmarkFolders?.buildFolderView
  ), undefined, { timeout: 120000 });
}

async function seedState(page, seed) {
  await page.evaluate(async (payload) => {
    config = JSON.parse(JSON.stringify(payload.config));
    links = JSON.parse(JSON.stringify(payload.links));
    bookmarkFolders = JSON.parse(JSON.stringify(payload.bookmarkFolders || {}));
    window.config = config;
    window.links = links;
    window.bookmarkFolders = bookmarkFolders;
    if (window.eveState) {
      window.eveState.config = config;
      window.eveState.links = links;
      window.eveState.bookmarkFolders = bookmarkFolders;
    }

    try {
      localStorage.removeItem('eve.nexusIndex.v1');
      localStorage.removeItem('eve.nexusIndex.v2');
      localStorage.setItem('eveV22Data', JSON.stringify(links));
      localStorage.setItem('eveV22Config', JSON.stringify(config));
      localStorage.setItem('eveV22BookmarkFolders', JSON.stringify(bookmarkFolders));
    } catch (error) {
      // file:// can reject localStorage writes
    }

    if (window.EveLibrary?.State?.setAllLibraries) {
      window.EveLibrary.State.setAllLibraries(JSON.parse(JSON.stringify(payload.libraries || {})));
    }

    window.dispatchEvent(new CustomEvent('eve:state-mutated', { detail: { source: 'constellation-smoke-seed' } }));
    if (typeof window.renderSidebar === 'function') window.renderSidebar();
    if (typeof window.renderDashboard === 'function') window.renderDashboard();
    await window.EveOS.SearchAdvanced.Index.rebuild({ reason: 'constellation-smoke' });
  }, seed);
}

async function runSmoke(page) {
  const folderSearch = await page.evaluate(async () => {
    const result = await window.EveOS.SearchAdvanced.Index.search('Research', { workspaceId: 'main' }, {
      activeVectors: { bookmarks: true, knowledge: false, cachedResults: false }
    });
    return {
      total: result.records.length,
      folderHit: result.records.some((record) => record.type === 'folder' && String(record.title || '').includes('Research'))
    };
  });

  if (!folderSearch.folderHit) {
    throw new Error('Folder records were not indexed for Nexus search: ' + JSON.stringify(folderSearch));
  }

  await page.evaluate(async () => {
    await window.EveConstellationMap.openAllMap();
  });

  await page.waitForFunction(() => {
    const state = window.EveConstellationMap?._shared?.state;
    return !!state
      && state.container?.style?.display === 'block'
      && Array.isArray(state.nodes)
      && state.nodes.length > 0;
  }, undefined, { timeout: 15000 });

  const result = await page.evaluate(async () => {
    const state = window.EveConstellationMap._shared.state;
    const graphStats = window.EveConstellationMap._coreDebugGraph.__debugGetGraphStats();
    const projectionStats = await window.EveConstellationMap._coreDebugGraph.__debugGetNexusProjectionStats({ scope: 'all' });
    const nestedFolderNode = state.nodes.find((node) => node.kind === 'folder' && String(node.data?.folderId || '') === 'alpha-sub');
    const mainWorkspace = state.nodes.find((node) => node.kind === 'workspace' && node.data?.workspaceId === 'main');
    const mainChildren = mainWorkspace ? state.nodes.filter((node) => node.data?.anchorNodeId === mainWorkspace.id) : [];
    const childTabIndex = mainChildren.findIndex((node) => node.kind === 'workspace' && node.data?.workspaceId === 'child');
    const alphaCardIndex = mainChildren.findIndex((node) => node.kind === 'category' && node.data?.categoryName === 'Alpha');

    return {
      graphStats,
      projectionStats,
      hasNexusMappedNodes: state.nodes.some((node) => !!node.data?.nexusId),
      hasProjectedFolderNode: state.nodes.some((node) => node.kind === 'folder' && !!node.data?.nexusId),
      hasProjectedWorkspaceNode: state.nodes.some((node) => node.kind === 'workspace' && !!node.data?.nexusId),
      hasProjectedCategoryNode: state.nodes.some((node) => node.kind === 'category' && !!node.data?.nexusId),
      childTabIndex,
      alphaCardIndex,
      nestedFolderAnchor: nestedFolderNode?.data?.anchorNodeId || '',
      nestedFolderSourceType: nestedFolderNode?.data?.sourceType || ''
    };
  });

  if (!result.hasNexusMappedNodes) {
    throw new Error('Constellation map did not consume Nexus projection nodes');
  }
  if (!result.hasProjectedWorkspaceNode || !result.hasProjectedCategoryNode || !result.hasProjectedFolderNode) {
    throw new Error('Expected projected workspace/category/folder nodes are missing: ' + JSON.stringify(result));
  }
  if (result.childTabIndex < 0 || result.alphaCardIndex < 0 || result.childTabIndex >= result.alphaCardIndex) {
    throw new Error('Mixed workspace children must place tabs before cards: ' + JSON.stringify({
      childTabIndex: result.childTabIndex,
      alphaCardIndex: result.alphaCardIndex
    }));
  }
  if (String(result.nestedFolderAnchor || '') !== 'folder_main_Alpha_alpha-folder') {
    throw new Error('Nested folder did not attach to its parent folder: ' + JSON.stringify(result));
  }
  if (String(result.nestedFolderSourceType || '') !== 'folder') {
    throw new Error('Nested folder should retain folder source type metadata: ' + JSON.stringify(result));
  }
  if ((result.projectionStats?.projection?.nodeCount || 0) <= 0) {
    throw new Error('Projection stats did not report Nexus graph nodes: ' + JSON.stringify(result));
  }

  await page.evaluate(async () => {
    await window.EveConstellationMap.openFolderMap('main', 'Alpha', 'alpha-folder', 'Research');
  });
  await page.waitForFunction(() => {
    const state = window.EveConstellationMap?._shared?.state;
    return !!state
      && state.scope?.scope === 'folder'
      && state.nodes.some((node) => node.kind === 'folder' && String(node.data?.folderId || '') === 'alpha-folder');
  }, undefined, { timeout: 15000 });

  const folderScope = await page.evaluate(async () => {
    const state = window.EveConstellationMap._shared.state;
    const projectionStats = await window.EveConstellationMap._coreDebugGraph.__debugGetNexusProjectionStats({
      scope: 'folder',
      workspaceId: 'main',
      categoryName: 'Alpha',
      folderId: 'alpha-folder',
      folderLabel: 'Research'
    });
    const kinds = state.nodes.reduce((acc, node) => {
      acc[node.kind] = (acc[node.kind] || 0) + 1;
      return acc;
    }, {});
    return {
      kinds,
      labels: state.nodes.map((node) => String(node.label || '')),
      hasAlphaRootBookmark: state.nodes.some((node) => String(node.label || '') === 'Alpha Root Bookmark'),
      hasNestedBookmark: state.nodes.some((node) => String(node.label || '') === 'Alpha Nested Bookmark'),
      hasFolderRoot: state.nodes.some((node) => node.kind === 'folder' && String(node.data?.folderId || '') === 'alpha-folder'),
      tagEdges: state.edges.filter((edge) => edge.type === 'tag').length,
      projectionStats
    };
  });

  if (folderScope.hasAlphaRootBookmark) {
    throw new Error('Folder scope should not include bookmarks outside the selected subtree: ' + JSON.stringify(folderScope));
  }
  if (folderScope.tagEdges !== 1) {
    throw new Error('Folder scope projection should link the two shared-tag bookmarks once: ' + JSON.stringify(folderScope));
  }
  if (!folderScope.hasNestedBookmark || !folderScope.hasFolderRoot) {
    throw new Error('Folder scope projection did not keep the folder subtree intact: ' + JSON.stringify(folderScope));
  }
  if ((folderScope.projectionStats?.projection?.kinds?.folder || 0) < 1) {
    throw new Error('Folder scope projection stats did not include folder nodes: ' + JSON.stringify(folderScope));
  }

  await page.evaluate(async () => {
    await window.EveConstellationMap.openDerivedMap({
      workspaceId: 'main',
      categoryName: 'Alpha',
      linkIds: ['alpha-folder', 'alpha-subfolder'],
      scopeLabel: 'Alpha Branch Slice'
    });
  });
  await page.waitForFunction(() => {
    const state = window.EveConstellationMap?._shared?.state;
    return !!state
      && state.scope?.scope === 'derived'
      && state.nodes.some((node) => node.kind === 'category' && String(node.data?.categoryName || '') === 'Alpha');
  }, undefined, { timeout: 15000 });

  const derivedScope = await page.evaluate(async () => {
    const state = window.EveConstellationMap._shared.state;
    const projectionStats = await window.EveConstellationMap._coreDebugGraph.__debugGetNexusProjectionStats({
      scope: 'derived',
      workspaceId: 'main',
      categoryName: 'Alpha',
      linkIds: ['alpha-folder', 'alpha-subfolder'],
      scopeLabel: 'Alpha Branch Slice'
    });
    return {
      labels: state.nodes.map((node) => String(node.label || '')),
      hasCategoryRoot: state.nodes.some((node) => node.kind === 'category' && String(node.data?.categoryName || '') === 'Alpha'),
      hasAlphaRootBookmark: state.nodes.some((node) => String(node.label || '') === 'Alpha Root Bookmark'),
      hasAlphaFolderBookmark: state.nodes.some((node) => String(node.label || '') === 'Alpha Folder Bookmark'),
      hasNestedBookmark: state.nodes.some((node) => String(node.label || '') === 'Alpha Nested Bookmark'),
      hasAncestorFolder: state.nodes.some((node) => node.kind === 'folder' && String(node.data?.folderId || '') === 'alpha-folder'),
      projectionStats
    };
  });

  if (derivedScope.hasAlphaRootBookmark) {
    throw new Error('Derived scope should not include unselected root bookmarks: ' + JSON.stringify(derivedScope));
  }
  if (!derivedScope.hasCategoryRoot || !derivedScope.hasAlphaFolderBookmark || !derivedScope.hasNestedBookmark || !derivedScope.hasAncestorFolder) {
    throw new Error('Derived scope projection did not preserve card/folder/bookmark context: ' + JSON.stringify(derivedScope));
  }
  if ((derivedScope.projectionStats?.projection?.kinds?.bookmark || 0) !== 2) {
    throw new Error('Derived scope projection should only include the selected bookmark set: ' + JSON.stringify(derivedScope));
  }

  async function checkRawFallback(kind) {
    const fallback = await page.evaluate(async (kind) => {
      const map = window.EveConstellationMap;
      const original = map.getNexusGraphProjection;
      const folder = { scope: 'folder', workspaceId: 'main', categoryName: 'Alpha', folderId: 'alpha-folder', folderLabel: 'Research' };
      let requests = 0;
      let renderFailures = 0;
      const projection = kind === 'sync-render-failure' ? { ...await original(folder) } : null;
      if (projection) {
        const rootId = projection.preferredRootIds?.[0];
        const root = projection.nodes.find((node) => node.id === rootId);
        if (!root) throw new Error('Missing fixture projection root');
        const edges = projection.edges;
        const childId = edges.find((edge) => edge.source === rootId)?.target;
        if (!childId) throw new Error('Missing fixture projection child');
        projection.nodes = projection.nodes.map((node) => node.id === childId
          ? { ...node, get library() {
              if (!map._shared.state.nodes.some((entry) => entry.data?.nexusId === rootId)) {
                throw new Error('Fixture did not reach a partially rendered projection');
              }
              renderFailures += 1;
              throw new Error('Intentional synchronous projection rendering failure');
            } }
          : node);
      }
      map.getNexusGraphProjection = () => {
        requests += 1;
        return projection || Promise.reject(new Error('Intentional projection outage for fallback contract'));
      };
      try {
        await map.openMap(folder);
        const { nodes, scope } = map._shared.state;
        return {
          requests, renderFailures, scope: scope?.scope,
          projectedNodes: nodes.filter((node) => node.data?.nexusId).length,
          hasSelectedFolder: nodes.some((node) => node.kind === 'folder' && node.data?.folderId === 'alpha-folder'),
          hasNestedBookmark: nodes.some((node) => node.label === 'Alpha Nested Bookmark'),
          hasOutsideBookmark: nodes.some((node) => node.label === 'Alpha Root Bookmark'),
          tagEdges: map._shared.state.edges.filter((edge) => edge.type === 'tag').length
        };
      } finally {
        map.getNexusGraphProjection = original;
      }
    }, kind);
    if (fallback.requests !== 1 || fallback.renderFailures !== Number(kind === 'sync-render-failure')
        || fallback.scope !== 'folder' || fallback.projectedNodes || !fallback.hasSelectedFolder
        || !fallback.hasNestedBookmark || fallback.hasOutsideBookmark || fallback.tagEdges !== 1) {
      throw new Error('Raw graph did not preserve the selected folder after ' + kind + ': ' + JSON.stringify(fallback));
    }
    return fallback;
  }
  const fallback = {
    rejectedLoad: await checkRawFallback('rejected-load'),
    syncRenderFailure: await checkRawFallback('sync-render-failure')
  };

  return {
    allScope: result,
    folderScope,
    derivedScope,
    rawFallback: fallback
  };
}

async function main() {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
  const consoleErrors = [];
  const pageErrors = [];

  page.on('console', (message) => {
    if (message.type() === 'error') consoleErrors.push(message.text());
  });
  page.on('pageerror', (error) => {
    pageErrors.push(String(error && error.message ? error.message : error));
  });

  try {
    await page.goto(FILE_URL, { waitUntil: 'domcontentloaded', timeout: 120000 });
    await waitForApp(page);
    await seedState(page, buildSeedPayload());
    const smoke = await runSmoke(page);
    const output = process.env.EVE_SMOKE_VERBOSE === '1'
      ? { ok: true, smoke, consoleErrors, pageErrors }
      : {
          ok: true,
          allProjection: smoke.allScope?.projectionStats?.projection,
          folderProjection: smoke.folderScope?.projectionStats?.projection,
          derivedProjection: smoke.derivedScope?.projectionStats?.projection,
          rawFallback: smoke.rawFallback,
          consoleErrorCount: consoleErrors.length,
          pageErrorCount: pageErrors.length
        };
    console.log(`CONSTELLATION_NEXUS_PROJECTION_SMOKE_OK ${JSON.stringify(output)}`);
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
