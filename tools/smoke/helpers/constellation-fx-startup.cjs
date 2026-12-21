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
        const cosmic = await page.evaluate(() => {
            if (!document.createElement('canvas').getContext('webgl')) return null;
            const Type = window.EveConstellationMap._fxWebGlShaders.CosmicSunEffect;
            const host = document.querySelector('main');
            const live = new Type();
            live.init(host);
            const { gl, program, buffer } = live;
            const shaders = gl.getAttachedShaders(program);
            const didDraw = live.animationFrame !== null && gl.getError() === gl.NO_ERROR;
            live.dispose();
            live.dispose();
            const teardown = {
                stopped: !live.running && !live.canvas.isConnected,
                programDeleted: !gl.isProgram(program),
                bufferDeleted: !gl.isBuffer(buffer),
                shadersDeleted: shaders.length === 2 && shaders.every(shader => !gl.isShader(shader))
            };

            const prototype = WebGLRenderingContext.prototype;
            const originalShaderSource = prototype.shaderSource;
            const deleted = [];
            const originalDelete = prototype.deleteShader;
            prototype.shaderSource = function (shader, source) {
                return originalShaderSource.call(this, shader,
                    this.getShaderParameter(shader, this.SHADER_TYPE) === this.FRAGMENT_SHADER ? '#' : source);
            };
            prototype.deleteShader = function (shader) {
                deleted.push(shader);
                return originalDelete.call(this, shader);
            };
            try {
                const failed = new Type();
                failed.init(host);
                return { didDraw, ...teardown, failureStopped: !failed.running && !failed.canvas.isConnected,
                    noFailedFrame: failed.animationFrame === null, failedShadersDeleted: deleted.length === 2 };
            } finally {
                prototype.shaderSource = originalShaderSource;
                prototype.deleteShader = originalDelete;
            }
        });
        if (cosmic === null) {
            console.log('CONSTELLATION_COSMIC_WEBGL_SKIP no WebGL context');
        } else {
            assert.deepEqual(cosmic, {
                didDraw: true, stopped: true, programDeleted: true, bufferDeleted: true,
                shadersDeleted: true, failureStopped: true, noFailedFrame: true, failedShadersDeleted: true
            });
            console.log('CONSTELLATION_COSMIC_WEBGL_OK draw, disposal, compile failure');
        }
    } finally {
        await page.close();
    }
}

module.exports = { assertFxStartupSwitching };
