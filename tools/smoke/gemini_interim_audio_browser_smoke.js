'use strict';

const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');
const {attach} = require('../fixtures/storage/statement_coverage.cjs');

const root = path.resolve(__dirname, '../..');
const {fixtures} = require('../dex/qualification_observations.json');
const name = 'gemini-interim-audio';
const [toggle, settings] = fixtures[name].sources;
const template = 'js/modules/gemini/html_loaders/agentic/audio_proc/audioSettingsDialogUILoader.js';
const controls = 'js/modules/gemini/html_loaders/agentic/audio_proc/audioProcessingControlsUILoader.js';
const ordered = [settings, toggle, controls, template];
const origin = 'http://127.0.0.1:65436';
const sha = source => crypto.createHash('sha256').update(source).digest('hex');
const html = '<!doctype html><meta charset="utf-8"><title>Gemini interim audio fixture</title><div id="audio-processing-controls-card-placeholder"></div><div id="audio-settings-dialog-placeholder"></div>';

async function exercise(browser, kind, folder) {
    const context = await browser.newContext();
    context.setDefaultTimeout(5000);
    try {
        const page = await context.newPage();
        const failures = [];
        page.on('pageerror', error => failures.push(error.message));
        let collect;
        if (kind === 'http') {
            const scripts = ordered.map((file, index) => ({path:file, route:`/asset-${index}.js`, bytes:fs.readFileSync(path.join(root,file))}));
            await context.route('**/*', route => {
                const url = new URL(route.request().url());
                if (url.origin!==origin) return route.abort();
                if (url.pathname==='/') return route.fulfill({contentType:'text/html',body:html+scripts.map(item=>`<script src="${item.route}"></script>`).join('')});
                const match = scripts.find(item=>item.route===url.pathname);
                return match ? route.fulfill({contentType:'application/javascript; charset=utf-8',body:match.bytes}) : route.abort();
            });
            if (process.env.EVEOS_DEX_CAPTURE_DIR) {
                const bindings=Object.fromEntries(scripts.filter(item=>fixtures[name].sources.includes(item.path)).map(item=>[
                    item.route,{path:item.path,sha256:sha(item.bytes)}]));
                collect=await attach(context,page,origin,bindings);
            }
            await page.goto(origin);
        } else {
            const target=path.join(folder,'fixture.html');
            fs.writeFileSync(target,html);
            await page.goto(pathToFileURL(target).href);
            for (const file of ordered) await page.addScriptTag({path:path.join(root,file)});
        }
        await page.evaluate(async () => {
            localStorage.setItem('playInterimAudio','true');
            await loadAudioProcessingControlsCard();
            await loadAudioSettingsDialog();
            await new Promise(resolve=>setTimeout(resolve,125));
        });
        const state=()=>page.evaluate(()=>({value:AudioProcessingControlsAgentic.getInterimAudioState(),
            persisted:localStorage.getItem('playInterimAudio'),checked:document.getElementById('playInterimAudioToggle').checked}));
        const button=page.locator('#audioSettingsButton');
        const checkbox=page.locator('#playInterimAudioToggle');
        await button.click();
        await page.evaluate(()=>AudioProcessingControlsAgentic.setInterimAudioState(false,false));
        assert.deepEqual(await state(),{value:false,persisted:'false',checked:true});
        await page.locator('#audioSettingsSave').click();
        assert.deepEqual(await state(),{value:false,persisted:'false',checked:true});
        await button.click();
        assert.equal(await checkbox.isChecked(),false);
        await checkbox.check();
        await page.locator('#audioSettingsCancel').click();
        assert.deepEqual(await state(),{value:true,persisted:'true',checked:true});
        assert.deepEqual(failures,[]);
        return collect ? await collect('http-stale-save-and-cancel') : null;
    } finally { await context.close(); }
}

async function main() {
    const folder=fs.mkdtempSync(path.join(os.tmpdir(),'eveos-gemini-interim-'));
    let browser;
    try {
        browser=await chromium.launch({headless:true});
        const observed=await exercise(browser,'http',folder);
        await exercise(browser,'file',folder);
        if (observed) {
            const cells=observed.rows.map(row=>({path:row.path,sha256:row.sha256,events:row.ranges}));
            assert.deepEqual(cells.map(row=>row.path).sort(),[settings,toggle].sort());
            const bytes=JSON.stringify({schema:'eveos.dex.qualification-capture.v1',fixture:name,collector:'browser',
                environment:{chromium:browser.version(),origins:['http','file'],instrumentedOrigin:'http'},cells});
            fs.writeFileSync(path.join(process.env.EVEOS_DEX_CAPTURE_DIR,`${name}.json`),bytes,{flag:'wx'});
            console.log('DEX_QUALIFICATION_CAPTURE',name,sha(bytes));
        }
        console.log('GEMINI_INTERIM_AUDIO_BROWSER_PASS origins=2 stale_save=2 immediate_cancel=2');
    } finally {
        if (browser) await browser.close();
        fs.rmSync(folder,{recursive:true});
    }
}

main().catch(error=>{console.error('GEMINI_INTERIM_AUDIO_BROWSER_FAIL '+error.message);process.exitCode=1;});
