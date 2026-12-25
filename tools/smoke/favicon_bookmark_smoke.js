const { launchChromiumOrConnect, waitForEveCoreHydrated } = require('./playwright-browser');
const path = require('path');

function assert(condition, message) {
  if (!condition) {
    throw new Error(message);
  }
}

(async () => {
  const { browser } = await launchChromiumOrConnect({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1680, height: 1200 } });
  const repoRoot = process.env.REPO_ROOT || path.resolve(__dirname, '..', '..');
  const url = 'file:///' + path.resolve(repoRoot, 'EveOS.html').replace(/\\/g, '/');

  await page.goto(url, { waitUntil: 'load' });
  await waitForEveCoreHydrated(page);
  await page.waitForTimeout(8000);

  const results = await page.evaluate(async () => {
    const faviconUtils = window.EveFaviconUtils || null;
    const cacheCore = window.EveFaviconCacheCore;
    const placeholderCases = [['', undefined], ['WWW.Example.com', 16], ['example.invalid', 64],
      ['-?42', 32], ['bookmark', 24], ['other.test', 0]];
    const mismatchedPlaceholders = placeholderCases.filter(([domain, size]) => {
      const startup = faviconUtils.getFallbackSrc(domain, size);
      return !startup.startsWith('data:image/svg+xml') || cacheCore?.getFallbackSrc(domain, size) !== startup
        || cacheCore?.getPlaceholderFavicon(domain, size) !== startup;
    });

    const domainCases = [
      ['', ''], ['https://WWW.Mixed.test:9443/path', 'mixed.test'],
      ['example.com/section', 'example.com'], ['bücher.example.com/section', 'xn--bcher-kva.example.com'],
      ['file:///example.html', ''], ['mailto:fixture@example.test', '']
    ];
    const hostPolicyMatches = domainCases.every(([url, expected]) =>
      faviconUtils.getDomainFromUrl(url) === expected && cacheCore.getDomainFromUrl(url) === expected)
      && ['example', 'x.example', 'x.test', 'x.invalid'].every((domain) =>
        faviconUtils.isReservedTestDomain(domain) && cacheCore.buildRemoteUrls(domain).length === 0)
      && cacheCore.buildRemoteUrls('example.com').length === 2
      && faviconUtils.isLocalContext() === true
      && cacheCore.isLocalContext() === true;

    const helperFactory = window.UnidexViewModules?.createCoreHelperFormat;
    const unidexHelpers = typeof helperFactory === 'function' ? helperFactory() : null;
    const focusedHelpers = window.DashboardCategoriesModules?.focusedLinkHelpers || null;

    const syntheticLink = {
      id: '__favicon_probe__',
      title: 'Favicon Probe',
      url: 'example.com/articles/test',
      icon: 'https://example.invalid/broken-icon.png',
      category: 'Start',
      workspace: 'main',
      done: false
    };

    const listHost = document.createElement('ul');
    listHost.innerHTML = window.DashboardCategories.buildLinkHtml(
      syntheticLink,
      '',
      'main',
      [{ id: 'main', name: 'Main' }],
      {}
    );
    document.body.appendChild(listHost);

    const listImg = listHost.querySelector('img');
    if (listImg) {
      listImg.dispatchEvent(new Event('error'));
    }

    await new Promise((resolve) => setTimeout(resolve, 100));

    // Probe behavior, not just the existence of fallback metadata. Use a
    // locally broken image so this also runs without an external icon host.
    const brokenIcon = 'data:image/png;base64,AAAA';
    const brokenLink = { ...syntheticLink, icon: brokenIcon };
    function exerciseIconFallback(helpers) {
      const host = document.createElement('div');
      host.innerHTML = helpers?.buildBookmarkIconHtml?.(brokenLink, 'Favicon Probe') || '';
      const image = host.querySelector('img');
      if (!image) return { imageFound: false };
      const before = image.getAttribute('src');
      const expected = faviconUtils.getFallbackSrc('example.com', 64);
      image.dispatchEvent(new Event('error'));
      return {
        imageFound: true,
        startedWithCustomIcon: before === brokenIcon,
        fallbackMatches: !!expected && image.dataset.fallbackSrc === expected
          && image.getAttribute('src') === expected,
        fallbackApplied: image.dataset.fallbackApplied === '1'
      };
    }
    const unidexFallback = exerciseIconFallback(unidexHelpers);
    const focusedFallback = exerciseIconFallback(focusedHelpers);

    function readBookmarkIconCases(helpers) {
      const parse = (icon, url = syntheticLink.url) => {
        const host = document.createElement('div');
        host.innerHTML = helpers.buildBookmarkIconHtml({ ...syntheticLink, icon, url }, 'Favicon Probe');
        return { html: host.innerHTML, text: host.textContent };
      };
      const local = parse('', 'file:///fake/local-bookmark.html');
      return {
        local: local.text,
        emoji: parse(String.fromCodePoint(0x2728)).text,
        remote: [parse(''), parse('https://example.invalid/icon.png'), parse(brokenIcon)].map((item) => item.html)
      };
    }
    const unidexIcons = readBookmarkIconCases(unidexHelpers);
    const focusedIcons = readBookmarkIconCases(focusedHelpers);

    const dataIconLink = {
      ...syntheticLink,
      id: '__favicon_probe_data__',
      icon: 'data:image/svg+xml;charset=UTF-8,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 width=%2216%22 height=%2216%22 viewBox=%220 0 16 16%22%3E%3Crect width=%2216%22 height=%2216%22 rx=%224%22 fill=%22%2300d4ff%22/%3E%3C/svg%3E'
    };
    const dataHost = document.createElement('ul');
    dataHost.innerHTML = window.DashboardCategories.buildLinkHtml(
      dataIconLink,
      '',
      'main',
      [{ id: 'main', name: 'Main' }],
      {}
    );
    document.body.appendChild(dataHost);
    const dataImg = dataHost.querySelector('img');

    const distinctPaletteCount = new Set(
      ['alpha.com', 'albatross.net', 'atlas.org', 'aurora.dev', 'apricot.io', 'amber.co']
        .map((domain) => faviconUtils.getFallbackSrc(domain, 32))
    ).size;
    let reservedHookCalls = 0;
    const origReserved = faviconUtils.isReservedIconUrl;
    faviconUtils.isReservedIconUrl = (url) => {
      reservedHookCalls += 1;
      return origReserved(url);
    };
    const reservedProbeHtml = unidexHelpers?.buildBookmarkIconHtml?.({
      id: '__reserved_probe__', title: 'Reserved', url: 'https://example.com',
      icon: 'https://sub.test/custom.png'
    }, 'Reserved') || '';
    faviconUtils.isReservedIconUrl = origReserved;
    const reservedHookDelegated = reservedHookCalls >= 1
      && !reservedProbeHtml.includes('sub.test')
      && faviconUtils.isReservedIconUrl('https://sub.test/custom.png') === true
      && faviconUtils.isReservedIconUrl('https://real.example.com/custom.png') === false;

    return {
      mismatchedPlaceholders,
      hostPolicyMatches,
      distinctPaletteCount,
      reservedHookDelegated,
      hasDomainHelper: !!(faviconUtils && typeof faviconUtils.getDomainFromUrl === 'function'),
      extractedDomain: faviconUtils?.getDomainFromUrl?.('example.com/articles/test') || '',
      fallbackSrcPrefix: String(faviconUtils?.getFallbackSrc?.('example.com', 32) || '').slice(0, 18),
      listIcon: listImg ? {
        srcAttr: listImg.getAttribute('src') || '',
        currentSrc: listImg.currentSrc || '',
        fallbackApplied: listImg.dataset.fallbackApplied || '',
        fallbackSrc: listImg.dataset.fallbackSrc || ''
      } : null,
      unidexFallback,
      focusedFallback,
      unidexIcons,
      focusedIcons,
      dataIconCurrentSrc: dataImg?.currentSrc || '',
      dataIconSrcAttr: dataImg?.getAttribute('src') || ''
    };
  });

  console.log(JSON.stringify(results, null, 2));

  assert(results.hostPolicyMatches, 'Favicon hostname or provider policy changed');
  assert(results.distinctPaletteCount >= 3,
    `Expected hashString to distribute same-initial domains across placeholder palettes, saw ${results.distinctPaletteCount}`);
  assert(results.reservedHookDelegated, 'Bookmark icon helper must delegate reserved icon URL checks to EveFaviconUtils');
  assert(!results.mismatchedPlaceholders.length,
    'Startup and cache placeholders diverged: ' + JSON.stringify(results.mismatchedPlaceholders));
  assert(results.hasDomainHelper, 'Missing favicon domain helper');
  assert(results.extractedDomain === 'example.com', `Unexpected extracted domain: ${results.extractedDomain}`);
  assert(results.fallbackSrcPrefix.startsWith('data:image/svg+xml'), 'Fallback src is not an inline SVG data URI');
  assert(results.listIcon, 'Synthetic dashboard bookmark icon did not render');
  assert(results.listIcon.fallbackApplied === '1', 'Dashboard bookmark icon did not apply fallback on error');
  assert(String(results.listIcon.currentSrc || '').startsWith('data:image/svg+xml'), 'Dashboard bookmark icon did not land on a placeholder/favicon data URI');
  for (const [surface, result] of [['Unidex', results.unidexFallback], ['Focused', results.focusedFallback]]) {
    assert(result.imageFound && result.startedWithCustomIcon, `${surface} did not render the custom icon before its error`);
    assert(result.fallbackApplied && result.fallbackMatches,
      `${surface} bookmark icon did not recover to the domain fallback on image error`);
  }
  assert(String(results.dataIconSrcAttr || '').startsWith('data:image/svg+xml'), 'Data URI bookmark icons did not route into an image element');

  assert(results.unidexIcons.local === String.fromCodePoint(0x1F517), 'Unidex lost its local link marker');
  assert(results.focusedIcons.local === String.fromCodePoint(0x1F310), 'Focused view lost its local globe marker');
  assert(results.unidexIcons.emoji === String.fromCodePoint(0x2728) && results.focusedIcons.emoji === results.unidexIcons.emoji, 'Custom bookmark emoji did not render');
  assert(JSON.stringify(results.unidexIcons.remote) === JSON.stringify(results.focusedIcons.remote),
    'Bookmark favicon markup diverged between views for no icon, a reserved host, or a custom image');

  await page.screenshot({ path: path.resolve(repoRoot, 'output/playwright/favicon_bookmark_smoke.png'), fullPage: false });
  await browser.close();
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
