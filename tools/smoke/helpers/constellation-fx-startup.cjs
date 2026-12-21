const assert = require('node:assert/strict');
const path = require('node:path');

const FILES = [
    'fx.base.manager', 'fx.base.effect', 'fx.base', 'fx.effects.webgl.three',
    'fx.effects.webgl.quantum', 'fx.effects.webgl.shaders', 'fx.effects.canvas.waveforms'
].map(name => 'constellation-map.' + name + '.js');
const MODULES = path.resolve(__dirname, '../../../js/modules/features/constellation-map');

async function assertFxStartupSwitching(browser) {
    const page = await browser.newPage();
    try {
        await page.route('**/*', route => {
            const { pathname } = new URL(route.request().url());
            if (pathname === '/') return route.fulfill({ contentType: 'text/html', body:
                '<!doctype html><script type="importmap">{"imports":{"three":"/three.js","three/addons/":"/addons/"}}</script>'
                + '<script>window.EveConstellationMap={_shared:{state:{}}}; window.allocations=0;'
                + 'window.fxImport = new Promise(resolve => window.finishFxImport=resolve);</script>'
                + FILES.map(name => '<script src="/' + name + '"></script>').join('')
                + '<main></main>' });
            if (pathname === '/three.js') return route.fulfill({ contentType: 'text/javascript', body:
                "await window.fxImport; export class WebGLRenderer { constructor() { window.allocations++; throw new Error('fixture: renderer unavailable'); } }" });
            if (pathname.startsWith('/addons/')) return route.fulfill({ contentType: 'text/javascript', body:
                'export class EffectComposer {} export class RenderPass {} export class UnrealBloomPass {} export class AfterimagePass {} export class OutputPass {}' });
            if (FILES.includes(pathname.slice(1))) return route.fulfill({ path: path.join(MODULES, pathname.slice(1)) });
            return route.abort();
        });
        await page.goto('http://127.0.0.1:49138/');
        const result = await page.evaluate(async () => {
            const ns = window.EveConstellationMap;
            const state = ns._shared.state;
            const manager = new ns._fxBase.FXManager();
            const host = document.querySelector('main');
            const starts = [];
            const errors = [];
            let sync = 0;
            function choose(name) {
                state.activeWebGlFx = name;
                try { manager.update(); } catch (error) { errors.push(error.message); }
            }
            manager.register('sync', class {
                init() {}
                dispose() {}
                syncSettings() { sync++; }
            });
            for (const Type of [
                ns._fxWebGlThree.SolarisEffect, ns._fxWebGlThree.TokamakEffect,
                ns._fxWebGlQuantum.QuantumNeuralEffect, ns._fxWebGlShaders.RaymarchingEffect,
                ns._fxWebGlShaders.FragmentShaderEditorEffect,
                ns._fxCanvasWaveforms.WavesEffect, ns._fxCanvasWaveforms.DotWaveEffect
            ]) manager.register(Type.name, class extends Type {
                init(container) {
                    const result = super.init(container);
                    starts.push(result.then(() => null, error => error.message));
                    return result;
                }
            });
            manager.init(host);
            for (const name of [...manager.engines.keys()].filter(name => name !== 'sync')) choose(name);
            choose('sync');
            window.finishFxImport();
            const cancelledResults = await Promise.all(starts);
            const staleAllocations = window.allocations;
            choose('WavesEffect');
            const failure = await starts.at(-1);
            await Promise.resolve();
            const failedStopped = manager.activeEngine?.instance.running === false;
            choose('sync');
            manager.dispose();
            return { errors, cancelledResults, staleAllocations, failure, failedStopped, activeAllocations: window.allocations, sync };
        });
        assert.deepEqual(result, {
            errors: [], cancelledResults: Array(7).fill(null), staleAllocations: 0,
            failure: 'fixture: renderer unavailable', failedStopped: true, activeAllocations: 1, sync: 2
        });
        console.log('CONSTELLATION_FX_STARTUP_SWITCHING_OK 7/7');
    } finally {
        await page.close();
    }
}

module.exports = { assertFxStartupSwitching };
