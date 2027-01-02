'use strict';
const { before, after } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');

let browser;
before(async () => { browser = await chromium.launch(); });
after(async () => browser?.close());

const root = 'js/modules/features/scraper/';
async function fixture(t, scripts, markup) {
    const page = await browser.newPage();
    page.setDefaultTimeout(10000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    t.after(async () => { await page.close(); assert.deepEqual(errors, []); });
    const files = new Map(scripts.map(name => ['/' + root + name + '.js', path.resolve(__dirname, '../..', root, name + '.js')]));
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


module.exports = { fixture };
