const { withNexusHostedSeed } = require('./helpers/nexus-hosted-seed.cjs');

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

function buildSeedPayload() {
  const now = Date.now();
  return {
    links: [
      {
        id: 'sv-root-1',
        title: 'System Views Anchor',
        url: 'https://example.com/SystemViewsAnchor',
        workspace: 'main',
        category: 'Alpha',
        updatedAt: now
      },
      {
        id: 'sv-folder-1',
        title: 'Folder Scoped Anchor',
        url: 'https://example.com/FolderAnchor',
        workspace: 'main',
        category: 'Alpha',
        folderId: 'folder-a',
        updatedAt: now
      }
    ],
    bookmarkFolders: {
      'main::Alpha': {
        nodes: [
          { id: 'folder-a', parentId: null, name: 'Folder A', order: 0, createdAt: now, updatedAt: now },
          { id: 'folder-b', parentId: 'folder-a', name: 'Folder B', order: 1, createdAt: now, updatedAt: now }
        ],
        settings: { clickBehaviorMode: 'inherit' }
      }
    },
    config: {
      activeWorkspace: 'main',
      workspaces: [{ id: 'main', name: 'Main', icon: 'folder' }],
      cardFolderViewModes: { 'main::Alpha': true },
      activeManhwaFolders: {},
      activeManhwaScopeRoots: {}
    }
  };
}

async function main() {
  await withNexusHostedSeed('eve-system-views-store-', buildSeedPayload, async (page, seed) => {
    await page.waitForFunction(() => (
      !!window.EveBookmarkFolders?.buildFolderView
      && !!window.EveBookmarkFolders?._shared?.getScopedNodes
      && !!window.eveState?.config
    ), null, { timeout: 180000 });

    const result = await page.evaluate((seedPayload) => {
      window.eveState = window.eveState || {};
      window.eveState.config = Object.assign({}, seedPayload.config, window.eveState.config || {});
      window.eveState.links = seedPayload.links.slice();
      window.eveState.bookmarkFolders = JSON.parse(JSON.stringify(seedPayload.bookmarkFolders));
      window.links = window.eveState.links;
      window.bookmarkFolders = window.eveState.bookmarkFolders;
      try { bookmarkFolders = window.eveState.bookmarkFolders; } catch (error) {}

      const links = (window.eveState?.links || window.links || []).filter((link) => (
        String(link?.workspace || '') === 'main' && String(link?.category || '') === 'Alpha'
      ));
      const key = 'main::Alpha';
      window.eveState.config.activeManhwaFolders = window.eveState.config.activeManhwaFolders || {};
      window.eveState.config.activeManhwaScopeRoots = window.eveState.config.activeManhwaScopeRoots || {};

      function capture(activeFolderId, skipGhosts) {
        if (activeFolderId) {
          window.eveState.config.activeManhwaFolders[key] = activeFolderId;
          window.eveState.config.activeManhwaScopeRoots[key] = activeFolderId;
        } else {
          delete window.eveState.config.activeManhwaFolders[key];
          delete window.eveState.config.activeManhwaScopeRoots[key];
        }
        const view = window.EveBookmarkFolders.buildFolderView('main', 'Alpha', links, { skipGhosts });
        const master = view.nodeMap.get('__ghost_master__') || null;
        return {
          skipGhosts,
          activeFolderId: activeFolderId || '',
          hasMaster: !!master,
          masterParentId: master ? String(master.parentId || '') : '',
          isPlaceholder: !!master?.isGhostPlaceholder,
          rootIds: (view.topLevelFolders || []).map((node) => node.id),
          activeChildIds: ((view.childrenMap.get(activeFolderId || null) || [])).map((node) => node.id),
          masterLinkCount: Array.isArray(view.folderLinks.get('__ghost_master__'))
            ? view.folderLinks.get('__ghost_master__').length
            : -1
        };
      }

      return {
        rootSkipped: capture('', true),
        nestedSkipped: capture('folder-a', true),
        rootFull: capture('', false)
      };
    }, seed);

    assert(result.rootSkipped.hasMaster, `Skipped root view lost System Views: ${JSON.stringify(result.rootSkipped)}`);
    assert(result.rootSkipped.isPlaceholder, `Skipped root System Views should be lightweight placeholder: ${JSON.stringify(result.rootSkipped)}`);
    assert(result.rootSkipped.rootIds.includes('__ghost_master__'), `Skipped root System Views not top-level: ${JSON.stringify(result.rootSkipped)}`);
    assert(result.nestedSkipped.hasMaster, `Skipped active-folder view lost System Views: ${JSON.stringify(result.nestedSkipped)}`);
    assert(result.nestedSkipped.isPlaceholder, `Skipped nested System Views should be lightweight placeholder: ${JSON.stringify(result.nestedSkipped)}`);
    assert(result.nestedSkipped.masterParentId === 'folder-a', `Nested System Views should attach inside active folder: ${JSON.stringify(result.nestedSkipped)}`);
    assert(result.nestedSkipped.activeChildIds.includes('__ghost_master__'), `Nested System Views missing from active folder children: ${JSON.stringify(result.nestedSkipped)}`);
    assert(result.rootFull.hasMaster, `Full ghost build lost System Views: ${JSON.stringify(result.rootFull)}`);
    assert(!result.rootFull.isPlaceholder, `Full ghost build should hydrate real System Views: ${JSON.stringify(result.rootFull)}`);

    console.log(`SYSTEM_VIEWS_SKIP_GHOSTS_PLACEHOLDER_BROWSER_SMOKE_OK ${JSON.stringify(result)}`);
  });
}

main();
