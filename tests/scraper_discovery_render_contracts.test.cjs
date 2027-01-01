'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { fixture } = require('./helpers/scraper_browser_fixture.cjs');

function pageFor(t) {
    const files = ['discovery-components/discovery-search-ui', 'discovery-components/discovery-logic',
        'discovery-ui-components/dui-utils', 'discovery-ui-components/dui-interface',
        'discovery-ui-components/dui-results', 'system/discovery-ui'];
    return fixture(t, files.map(file => 'discovery/' + file), '<body><div id="first"></div><div id="second"></div>');
}

test('search phrases and individual words are literal and never corrupt HTML entities', async t => {
    const page = await pageFor(t);
    const results = await page.evaluate(() => [
        ['C++ [draft] and c++', 'C++ [draft]'], ['A.B A0B', 'a.b'],
        ['AT&T & amp', 'amp'], ['<b>unsafe</b>', ''], ['One Two two', 'one two'],
    ].map(([text, query]) => {
        const el = document.createElement('div');
        el.innerHTML = DiscoveryUI.highlightSearchTerms(text, query);
        return [el.textContent, Array.from(el.querySelectorAll('b'), e => e.textContent)];
    }));
    assert.deepEqual(results, [
        ['C++ [draft] and c++', ['C++ [draft]', 'c++']], ['A.B A0B', ['A.B']],
        ['AT&T & amp', ['amp']], ['<b>unsafe</b>', []], ['One Two two', ['One Two', 'two']],
    ]);
});

test('result refresh stays inside its own panel and adds the selected community once', async t => {
    const page = await pageFor(t);
    const item = { name: 'Sample C++', domain: 'sample.fandom.com', description: 'C++ catalog' };
    await page.evaluate(item => {
        window.adds = [];
        window.WikiManager = { addFandomWiki: entry => window.adds.push(entry) };
        for (const panel of document.querySelectorAll('body > div')) DiscoveryUI.renderGoogleSearchInterface('Sample', panel);
        const second = document.getElementById('second');
        DiscoveryUI.renderGoogleSearchResults([{ domain: 'prior.fandom.com' }], second, 'prior');
        DiscoveryUI.renderGoogleSearchResults([item], second, 'Sample');
    }, item);
    assert.equal(await page.locator('#first .google-result').count(), 0);
    assert.equal(await page.locator('#second .google-result').count(), 1);
    const second = page.locator('#second');
    await second.locator('.google-tab').first().click();
    assert.equal(await second.locator('.fandom-results').isVisible(), false);
    await second.locator('.google-tab').last().click();
    assert.equal(await second.locator('.google-result-title b').textContent(), 'Sample');
    const add = second.locator('.google-result-add-btn');
    await add.click();
    assert.equal(await add.isDisabled(), true);
    assert.deepEqual(await page.evaluate(() => window.adds), [{ ...item, url: 'https://sample.fandom.com' }]);
    await page.evaluate(() => DiscoveryUI.renderGoogleSearchResults([], document.querySelector('#second'), 'Sample'));
    assert.equal(await second.locator('.google-result').count(), 0);
    assert.match(await second.locator('.fandom-results .google-search-stats').textContent(), /0 results/);
});

test('provider labels remain plain text with no highlighter and only community URLs become links', async t => {
    const page = await pageFor(t);
    const label = '<i>literal</i>';
    await page.evaluate(label => {
        delete window.DUIUtils;
        const panel = document.querySelector('#first');
        DiscoveryUI.renderGoogleSearchResults([
            { domain: 'safe.fandom.com', name: label, description: label },
            { domain: 'https://safe.fandom.com.invalid/' }, { domain: 'https://x@safe.fandom.com/' },
            { domain: 'bad host' }, { domain: 'www.fandom.com' }, {}, null,
        ], panel, '');
    }, label);
    const rows = page.locator('.google-result');
    assert.equal(await rows.count(), 1);
    assert.equal(await rows.locator('i').count(), 0);
    assert.equal(await rows.locator('.google-result-title').textContent(), label);
    assert.equal(await rows.locator('.google-result-description').textContent(), label);
    assert.equal(await rows.locator('.google-result-title').getAttribute('href'), 'https://safe.fandom.com');
});

test('loading and empty states preserve query text, result ranking favors the exact community', async t => {
    const page = await pageFor(t);
    const info = await page.evaluate(() => {
        const host = document.querySelector('#first');
        DiscoverySearchUI.showLoading(host, '<b>topic</b>');
        const loading = host.textContent;
        DiscoverySearchUI.clearLoading(host);
        DiscoverySearchUI.showNoResults(host, '<b>topic</b>');
        DiscoverySearchUI.showNoResults(host, 'second');
        const variants = DiscoveryLogic.getSpecialVariations('apotheosis');
        const ranked = DiscoveryLogic.sortWikiResults([...variants,
            { name: 'Apotheosis', domain: 'apotheosis.fandom.com', verified: true }], 'apotheosis');
        return [loading, host.textContent, host.children.length, host.querySelectorAll('b').length,
            ranked[0].domain, variants.length, DiscoveryLogic.cleanHtmlSnippet('<b>text</b>')];
    });
    assert.ok(info[0].includes('<b>topic</b>'));
    assert.ok(info[1].includes('<b>topic</b>'));
    assert.deepEqual(info.slice(2), [1, 0, 'apotheosis.fandom.com', 2, 'text']);
});
