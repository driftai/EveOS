'use strict';
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');

let browser;
before(async () => { browser = await chromium.launch(); });
after(async () => browser?.close());

const root = 'js/modules/features/scraper/';
const discovery = ['utils/event-manager/em-input', 'utils/event-manager/em-discovery', 'search/discovery-broker/sdb-ui',
    ...['wd-core', 'wd-search', 'wd-mode-direct', 'wd-mode-server', 'wd-media', 'wd-enhancer', 'wikipedia-discovery']
        .map(file => 'discovery/wikipedia-internal/' + file)];
const status = ['status-data-components/sd-preferences', 'status-data-components/sd-formatting',
    'status-data-components/sd-collector', 'status-data', 'status-error-manager', 'status-templates',
    'status-html-generator', 'status-view', 'status-ui', 'ui-module-status'].map(file => 'ui/module-status/' + file);

async function fixture(t, scripts, markup) {
    const page = await browser.newPage();
    page.setDefaultTimeout(3500);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    t.after(async () => { await page.close(); assert.deepEqual(errors, []); });
    const files = new Map(scripts.map(name => ['/' + root + name + '.js', path.resolve(__dirname, '..', root, name + '.js')]));
    await page.route('**/*', route => {
        const url = new URL(route.request().url());
        if (url.origin !== 'http://127.0.0.1') return route.abort();
        if (url.pathname === '/') return route.fulfill({
            contentType: 'text/html',
            body: markup + [...files.keys()].map(src => '<script src="' + src + '"></script>').join(''),
        });
        if (!files.has(url.pathname)) return route.abort();
        return route.fulfill({ path: files.get(url.pathname), contentType: 'text/javascript' });
    });
    await page.goto('http://127.0.0.1/');
    return page;
}

async function panel(t) {
    const page = await fixture(t, [...status, 'utils/event-manager/em-input'],
        '<div class="module-menu"><button id="moduleStatusMenuItem">Status</button></div>' +
        '<button data-module-action="showStatus">Detailed status</button>');
    await page.evaluate(() => {
        window.moduleLoadingErrors = [{ module: 'Script-CORS', message: 'Script error.' }];
        window.ModuleRegistry = { getStatusReport: () => ({
            total: 2, initialized: 1, registered: 2, withErrors: 1,
            modules: [{ name: 'Loader', initialized: true, version: '1.2' },
                { name: 'Store', initialized: false, error: 'Unavailable' }],
        }) };
        window.alert = message => { window.notice = message; };
        Object.defineProperty(navigator, 'clipboard', { value: {
            writeText: async text => { window.copied = text; },
        } });
        UIModuleStatus.init();
        UIModuleStatus.init();
        EventManagerInput.setupModuleStatusEvents();
    });
    return page;
}

test('module status stays open while toggling CORS both ways and copies the current report', async t => {
    const page = await panel(t);
    await page.click('#moduleStatusMenuItem');
    const popup = page.locator('#moduleStatusPopup');
    assert.match(await popup.innerText(), /CORS Log/);
    await page.click('#hideCorsToggle');
    assert.equal(await popup.count(), 1);
    assert.equal(await page.isChecked('#hideCorsToggle'), true);
    assert.doesNotMatch(await popup.innerText(), /CORS Log/);
    assert.equal(await page.evaluate(() => localStorage.getItem('HIDE_CORS_ERRORS')), 'true');
    await page.click('#hideCorsToggle');
    assert.match(await popup.innerText(), /CORS Log/);
    await page.click('#copyModuleStatusBtn');
    const copy = await page.evaluate(() => window.copied);
    assert.match(copy, /Loader: Initialized\s+Version: 1\.2/);
    assert.match(copy, /Store: Error/);
    await page.click('#moduleStatusPopup .close-btn');
    assert.equal(await popup.count(), 0);
});

test('Alt+M and the legacy status API share one panel and a closed panel stays closed', async t => {
    const page = await panel(t);
    await page.keyboard.press('Alt+m');
    assert.equal(await page.locator('#moduleStatusPopup').count(), 1);
    await page.clock.install();
    await page.evaluate(() => {
        UI.showModuleStatus();
        UIModuleStatus.closeModuleStatusPopup();
    });
    await page.clock.runFor(200);
    assert.equal(await page.locator('#moduleStatusPopup').count(), 0);
    assert.equal(await page.evaluate(() => UIModuleStatus._isDisplaying), false);
});

test('module diagnostics keep module names, versions and error messages as literal text', async t => {
    const page = await panel(t);
    const report = await page.evaluate(() => {
        window.moduleLoadingErrors = [{ module: '<b>Loader</b>', message: '<i>bad & missing</i>', line: 5 }];
        ModuleRegistry.getStatusReport = () => ({ total: 1, initialized: 1,
            modules: [{ name: '<em>Engine</em>', version: '<b>v1</b>', initialized: true }] });
        window.showModuleStatus();
        const body = document.querySelector('.popup-body');
        return [body.querySelectorAll('b,i,em').length, body.textContent];
    });
    assert.equal(report[0], 0);
    for (const field of ['<b>Loader</b>', '<i>bad & missing</i>', '<em>Engine</em>', '<b>v1</b>']) {
        assert.ok(report[1].includes(field), field);
    }
});

async function search(t) {
    const page = await fixture(t, discovery, `
        <input id="wikiDiscoveryInput"><button id="searchWikiArticlesBtn">Wikipedia</button>
        <div id="wikiDiscoveryResults"></div><div id="loading-indicator-wiki"></div>
        <input id="discoveryInput"><button id="searchWikisBtn">Fandom</button>
        <div id="discoveryResults"></div><div id="loading-indicator"></div>`);
    await page.evaluate(() => {
        const render = (items, term, node) => { node.textContent = term + ': ' + items.map(x => x.title).join(','); };
        window.UI = { displayWikiDiscoveryResults: render, displayDiscoveryResults: render };
        window.alert = message => { window.notice = message; };
        for (let i = 0; i < 2; i++) {
            EventManagerDiscovery.setupDiscoverySearch();
            EventManagerInput.setupInputEvents();
        }
    });
    return page;
}

test('Fandom ignores out-of-order successes and failures without clearing the active spinner', async t => {
    const page = await search(t);
    await page.evaluate(() => {
        window.requests = [];
        window.FandomSearch = { search: term => new Promise((resolve, reject) => requests.push({ term, resolve, reject })) };
    });
    for (const term of ['first', 'second', ' current ']) {
        await page.fill('#discoveryInput', term);
        await page.press('#discoveryInput', 'Enter');
    }
    assert.deepEqual(await page.evaluate(() => requests.map(r => r.term)), ['first', 'second', 'current']);
    await page.evaluate(() => requests[1].reject(Error('superseded')));
    assert.equal(await page.locator('#loading-indicator').evaluate(el => el.style.display), 'flex');
    await page.evaluate(() => requests[2].resolve([{ title: 'Latest' }]));
    await page.evaluate(() => requests[0].resolve([{ title: 'Old' }]));
    assert.equal(await page.textContent('#discoveryResults'), 'current: Latest');
    assert.equal(await page.locator('#loading-indicator').evaluate(el => el.style.display), 'none');
});

test('Wikipedia renders direct and server results, retires old callbacks and releases the fallback listener', async t => {
    const page = await search(t);
    await page.evaluate(() => {
        window.calls = [];
        window.fetch = async url => {
            calls.push(url);
            return { ok: true, json: async () => ['Blue', ['Blue Moon'], ['Description'], []] };
        };
    });
    await page.fill('#wikiDiscoveryInput', ' Blue & Gold ');
    await page.press('#wikiDiscoveryInput', 'Enter');
    assert.equal(await page.textContent('#wikiDiscoveryResults .wiki-title'), 'Blue Moon');
    assert.equal(await page.getAttribute('#wikiDiscoveryResults .wiki-url', 'href'), 'https://en.wikipedia.org/wiki/Blue%20Moon');
    const calls = await page.evaluate(() => window.calls);
    assert.equal(calls.length, 1);
    assert.equal(new URL(calls[0]).searchParams.get('search'), 'Blue & Gold');
    const result = await page.evaluate(async () => {
        let finish;
        window.fetch = () => new Promise(resolve => { finish = resolve; });
        const old = EventManagerDiscovery.performWikipediaSearch('old');
        WikipediaDiscovery.setSearchMode('server');
        window.fetch = async () => ({ ok: true, json: async () => ({ results: [{ title: 'Night Sky', image: 'sky.png' }] }) });
        const current = await EventManagerDiscovery.performWikipediaSearch('new');
        finish({ ok: true, json: async () => ['old', ['Old'], [''], []] });
        await old;
        return current;
    });
    assert.equal(result[0].thumbnail, 'sky.png');
    assert.equal(await page.textContent('#wikiDiscoveryResults .wiki-title'), 'Night Sky');
    assert.equal(await page.locator('#loading-indicator-wiki').evaluate(el => el.style.display), 'none');
    const owners = await page.evaluate(() => {
        const events = [];
        WikipediaDiscovery.discover = () => {};
        EventManagerDiscovery.performWikipediaSearch('pending');
        WikipediaDiscovery.discover = () => events.push('fallback');
        WikipediaDiscovery.handleSearch = () => events.push('owner');
        document.querySelector('#searchWikiArticlesBtn').addEventListener('click', WikipediaDiscovery.handleSearch);
        EventManagerDiscovery.setupDiscoverySearch();
        document.querySelector('#searchWikiArticlesBtn').click();
        return events;
    });
    assert.deepEqual(owners, ['owner']);
    assert.equal(await page.locator('#loading-indicator-wiki').evaluate(el => el.style.display), 'none');
});

test('failed discovery releases the spinner and displays literal error text even for synchronous providers', async t => {
    const page = await search(t);
    const results = await page.evaluate(async () => {
        const fail = () => { throw Error('<mark>offline</mark>'); };
        WikipediaDiscovery.discover = fail;
        window.FandomSearch = { search: fail };
        await EventManagerDiscovery.performWikipediaSearch('test');
        await EventManagerDiscovery.performFandomSearch('test');
        return ['#wikiDiscoveryResults', '#discoveryResults'].map(selector => {
            const node = document.querySelector(selector);
            return [node.textContent, node.querySelector('mark'), node.nextElementSibling.style.display];
        });
    });
    assert.deepEqual(results, Array(2).fill(['Error: <mark>offline</mark>', null, 'none']));
});

const community = ['ui/templates/scraper-panel-template', ...[
    'fandom-cs-core', ...['elements', 'pagination', 'renderer', 'events'].map(f => 'fandom-cs-ui-components/ui-' + f),
    'fandom-cs-ui', 'fandom-cs-api-components/fcsa-fetch', 'fandom-cs-api-components/fcsa-process', 'fandom-cs-api',
    ...['domain', 'yahoo', 'brave'].map(f => 'fandom-cs-scraper-components/scraper-' + f),
    'fandom-cs-scraper', 'fandom-community-search',
].map(f => 'search/fandom-community/' + f)];

async function findWikis(t) {
    const page = await fixture(t, community, '<body>');
    await page.evaluate(() => {
        const template = document.createElement('template');
        template.innerHTML = ScraperPanelTemplate;
        document.body.append(template.content.querySelector('#fandom-search-container'));
        window.calls = [];
        window.open = (...args) => calls.push(['tab', ...args]);
        window.PopupManager = { openPopup: (...args) => calls.push(['popup', ...args]) };
        window.WikiManager = { addFandomDomainFromDiscovery: (...args) => calls.push(['add', ...args]) };
        FandomCommunitySearch.init();
        FandomCommunitySearch.init();
    });
    return page;
}

test('Find Wikis serves the final ten entries, navigates back, opens, adds once and resets', async t => {
    const page = await findWikis(t);
    await page.evaluate(() => {
        window.fetch = async url => {
            const params = new URL(url).searchParams;
            const start = Number(params.get('start')), num = Number(params.get('num'));
            calls.push([start, num]);
            const items = Array.from({ length: num }, (_, i) => ({ link: 'https://book' + (start + i) + '.fandom.com' }));
            return Response.json({ items, searchInformation: { totalResults: '500' } });
        };
    });
    await page.fill('#fandom-search-input', '  book  ');
    await page.press('#fandom-search-input', 'Enter');
    await page.waitForFunction(() => !FandomCommunitySearch.isLoading);
    assert.equal(await page.innerText('#fandom-pageInfo'), 'Page 1 of 7');
    for (let i = 1; i < 7; i++) {
        await page.click('#fandom-nextBtn');
        await page.waitForFunction(() => !FandomCommunitySearch.isLoading);
    }
    assert.equal(await page.innerText('#fandom-pageInfo'), 'Page 7 of 7');
    assert.equal(await page.isDisabled('#fandom-nextBtn'), true);
    assert.equal(await page.locator('.fandom-result').count(), 10);
    assert.equal(await page.locator('.fandom-result-url').last().textContent(), 'https://book100.fandom.com');
    await page.click('#fandom-prevBtn');
    await page.waitForFunction(() => !FandomCommunitySearch.isLoading);
    assert.equal(await page.innerText('#fandom-pageInfo'), 'Page 6 of 7');
    assert.equal(await page.locator('.fandom-result').count(), 15);
    assert.deepEqual(await page.evaluate(() => calls.splice(0)), [
        [1, 10], [11, 5], [16, 10], [26, 5], [31, 10], [41, 5], [46, 10], [56, 5],
        [61, 10], [71, 5], [76, 10], [86, 5], [91, 10], [76, 10], [86, 5],
    ]);
    await page.locator('.fandom-result-title').first().click();
    await page.check('[name="fandomOpenMode"][value="newtab"]');
    await page.locator('.fandom-result-url').first().click();
    const add = page.locator('.add-wiki-btn').first();
    await add.click();
    assert.ok(await add.isDisabled());
    const domain = 'https://book76.fandom.com';
    assert.deepEqual(await page.evaluate(() => calls), [
        ['popup', domain + '/', 'Book76 Wiki'], ['tab', domain + '/', '_blank'], ['add', domain, 'Book76 Wiki', ''],
    ]);
    await page.click('#fandom-reset-btn');
    assert.deepEqual(await page.evaluate(() => [FandomCommunitySearch.currentPage, FandomCSCore.state.lastSearchTerm,
        document.activeElement.value, document.activeElement.id]), [1, '', '', 'fandom-search-input']);
    assert.equal(await page.locator('.fandom-result').count(), 0);
    assert.equal(await page.isVisible('#fandom-nextBtn'), false);
});

test('Find Wikis treats provider errors and result text as data and drops invalid community links', async t => {
    const page = await findWikis(t);
    await page.evaluate(() => {
        window.fetch = async () => Response.json({ items: [
            { link: 'https://winter.fandom.com', snippet: '<i>literal</i>', htmlSnippet: '<i>formatted</i>' },
            { link: 'https://other.example.org' }, { link: 'missing' }, { link: 'https://www.fandom.com' },
        ] });
    });
    await page.fill('#fandom-search-input', 'winter');
    await page.click('#fandom-search-btn');
    await page.waitForFunction(() => !FandomCommunitySearch.isLoading);
    assert.deepEqual(await page.locator('.fandom-result-url').allTextContents(), ['https://winter.fandom.com']);
    assert.equal(await page.innerText('.fandom-result-snippet'), '<i>literal</i>');
    assert.equal(await page.locator('#fandom-results i').count(), 0);
    await page.evaluate(() => {
        window.fetch = async () => Response.json({ error: { code: 400, message: '<em>missing</em>' } });
    });
    await page.click('#fandom-search-btn');
    await page.waitForFunction(() => !FandomCommunitySearch.isLoading);
    assert.equal(await page.innerText('#fandom-results .error'), 'Search Error: <em>missing</em>');
    assert.ok(await page.isEnabled('#fandom-search-btn'));
});

test('quota fallback, Brave and domain guesses accept only community hosts and recover after outages', async t => {
    const page = await findWikis(t);
    await page.evaluate(() => {
        window.fetch = async url => {
            if (url.startsWith('https://www.googleapis.com/')) return Response.json({ error: { code: 429 } });
            calls.push(decodeURIComponent(url));
            return new Response(['www.fandom.com', 'otherfandom.com', 'star.fandom.com', 'star.fandom.com']
                .map(host => '<a href="https://' + host + '/wiki/Home">wiki</a>').join(''));
        };
    });
    const engine = page.locator('#fandom-search-engine');
    await page.fill('#fandom-search-input', 'The Star');
    for (const source of ['google', 'brave']) {
        await engine.selectOption(source);
        await page.click('#fandom-search-btn');
        await page.waitForFunction(() => !FandomCommunitySearch.isLoading);
        assert.equal(await engine.inputValue(), source === 'google' ? 'yahoo' : source);
        assert.deepEqual(await page.locator('.fandom-result-url').allTextContents(), ['https://star.fandom.com']);
        assert.equal(await page.evaluate(() => FandomCommunitySearch.isLoading), false);
    }
    const urls = await page.evaluate(() => calls.splice(0));
    assert.match(urls[0], /search.yahoo.com/);
    assert.match(urls[1], /search.brave.com/);
    await page.evaluate(() => { window.fetch = async () => new Response('', { status: 503 }); });
    await page.click('#fandom-search-btn');
    await page.waitForFunction(() => !FandomCommunitySearch.isLoading);
    assert.equal(await page.getAttribute('#fandom-results a', 'href'), 'https://www.fandom.com/?s=The%20Star');
    await engine.selectOption('domain-guess');
    await page.evaluate(() => {
        window.Image = class {
            set src(url) {
                const host = new URL(url).hostname;
                calls.push(host);
                if (host === 'star.fandom.com') this.onload();
                this.onerror();
            }
        };
    });
    await page.click('#fandom-search-btn');
    await page.waitForFunction(() => !FandomCommunitySearch.isLoading);
    assert.deepEqual(await page.locator('.fandom-result-url').allTextContents(), ['https://star.fandom.com']);
    const guesses = await page.evaluate(() => calls);
    assert.ok(guesses.includes('the-star.fandom.com'));
    assert.equal(new Set(guesses).size, guesses.length);
    assert.ok(await page.isEnabled('#fandom-reset-btn'));
});

async function fullDiscovery(t) {
    const files = ['discovery-components/discovery-search-ui', 'discovery-components/discovery-search-orchestrator',
        'system/discovery', ...['api', 'ui', 'logic/score', 'logic/match', 'logic/workflow', 'logic/strategy', 'logic']
            .map(f => 'fandom-search-components/' + f), 'fandom-search/fandom-search'];
    return fixture(t, [...files.map(f => 'discovery/' + f), 'features/search-ui-renderer-components/sur-fandom',
        'features/search-ui-renderer', 'utils/event-manager/em-discovery'],
    '<div id="discoveryResults"></div><div id="loading-indicator"></div>');
}

test('a superseded Fandom workflow cannot alter the loading state or redraw after the next search', async t => {
    const page = await fullDiscovery(t);
    await page.evaluate(() => {
        window.jobs = [];
        window.fetch = url => new Promise(resolve => jobs.push(rows =>
            resolve(Response.json({ status: 'success', results: rows }))));
        window.UI = { updateLoadingIndicator(active, id) {
            document.getElementById(id).style.display = active ? 'flex' : 'none';
        } };
        window.a = EventManagerDiscovery.performFandomSearch('first');
        window.b = EventManagerDiscovery.performFandomSearch('second');
        window.c = EventManagerDiscovery.performFandomSearch('third');
    });
    const step = (index, name, rows) => page.evaluate(async ([i, key, results]) => {
        jobs[i](results);
        await window[key];
        return [document.querySelector('#loading-indicator').style.display,
            document.querySelector('#discoveryResults').innerText];
    }, [index, name, rows]);
    const current = [{ title: 'Third', url: 'https://third.fandom.com' }];
    assert.deepEqual(await step(0, 'a', current), ['flex', '']);
    const done = await step(2, 'c', current);
    assert.equal(done[0], 'none');
    assert.match(done[1], /Third/);
    assert.deepEqual(await step(1, 'b', []), done);
});

test('Fandom fallback ranks popular matches, preserves exact Add data and shows literal queries', async t => {
    const page = await fullDiscovery(t);
    const rows = await page.evaluate(async () => {
        window.fetch = async () => new Response('', { status: 503 });
        window.UI = {};
        window.WikiManager = { fandomDomains: [], addFandomDomainFromDiscovery: (...args) => { window.added = args; } };
        window.popularWikis = [
            { url: 'https://other.fandom.com', description: 'star' },
            { url: 'https://star.fandom.com', domain: 'star.fandom.com', name: 'Star "A" & <i>B</i>', verified: true },
            { url: 'https://moon.fandom.com', name: 'Moon' },
        ];
        return EventManagerDiscovery.performFandomSearch(' Star ');
    });
    assert.deepEqual(rows.map(row => row.matches), [4, 2]);
    const title = 'Star "A" & <i>B</i>';
    assert.equal(await page.locator('.wiki-title').first().textContent(), title);
    assert.equal(await page.locator('#discoveryResults i').count(), 0);
    await page.locator('.add-wiki-btn').first().click();
    assert.deepEqual(await page.evaluate(() => added), ['https://star.fandom.com', title]);
    const literal = await page.evaluate(async () => {
        const target = document.getElementById('discoveryResults');
        const pending = Discovery.searchForRealFandomWikis('<em>none</em>');
        const loading = target.textContent;
        await pending;
        return [loading, target.textContent, target.querySelectorAll('em').length];
    });
    assert.match(literal[0], /<em>none<\/em>/);
    assert.match(literal[1], /<em>none<\/em>/);
    assert.equal(literal[2], 0);
});
