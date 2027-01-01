import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { registerHooks } from 'node:module';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

test('constellation-map WebGL shaders & Three effects (Raymarching, FragmentShader, CosmicSun, Solaris, Tokamak)', async () => {
  const hooks = registerHooks({
    resolve(specifier, ctx, next) {
      if (specifier === 'three') return { url: 'w34-gl:three', shortCircuit: true };
      if (specifier.startsWith('three/addons/postprocessing/')) return { url: 'w34-gl:pp:' + specifier.split('/').pop(), shortCircuit: true };
      return next(specifier, ctx);
    },
    load(url, ctx, next) {
      if (url === 'w34-gl:three') {
        return {
          format: 'module', shortCircuit: true,
          source: `export const AdditiveBlending = 2;
export const DoubleSide = 2;
export const ACESFilmicToneMapping = 4;
export class Vector2 { constructor(x=0,y=0){this.x=x;this.y=y;} set(x,y){this.x=x;this.y=y;} }
export class Color { constructor(...a){this.a=a;} }
export class Clock { getElapsedTime(){ return 1.25; } }
export class WebGLRenderer { constructor(){ this.domElement = { style: {}, className: '', addEventListener(){}, removeEventListener(){} }; } setClearColor(){} setPixelRatio(){} setSize(){} render(){} dispose(){} }
export class Scene { constructor(){this.items=[];} add(x){this.items.push(x);} remove(x){} traverse(fn){ for (const i of this.items) fn(i); } }
export class Group { constructor(){this.rotation={x:0,y:0}; this.items=[];} add(x){this.items.push(x);} }
export class Camera {}
export class PerspectiveCamera { constructor(){ this.position={x:0,y:0,z:0,set(a,b,c){this.x=a;this.y=b;this.z=c;}}; } lookAt(){} updateProjectionMatrix(){} }
export class PlaneGeometry { dispose(){} }
export class IcosahedronGeometry { dispose(){} }
export class TorusGeometry { dispose(){} }
export class ShaderMaterial { constructor(o){ this.uniforms = o.uniforms; } dispose(){} }
export class Mesh { constructor(g,m){ this.geometry=g; this.material=m; this.rotation={x:0,y:0,z:0}; } }`
        };
      }
      if (url.startsWith('w34-gl:pp:')) {
        return {
          format: 'module', shortCircuit: true,
          source: `export class EffectComposer { constructor(){this.passes=[];} addPass(p){this.passes.push(p);} setSize(){} render(){} dispose(){} }
export class RenderPass {}
export class UnrealBloomPass { constructor(){ this.strength = 1; } }
export class AfterimagePass { constructor(){ this.uniforms = { damp: { value: 0.9 } }; } }`
        };
      }
      return next(url, ctx);
    }
  });

  const fakeGl = {
    VERTEX_SHADER: 1, FRAGMENT_SHADER: 2, COMPILE_STATUS: 3, LINK_STATUS: 4,
    ARRAY_BUFFER: 5, STATIC_DRAW: 6, FLOAT: 7, TRIANGLES: 8,
    viewport() {}, createShader: () => ({}), deleteShader() {}, shaderSource() {}, compileShader() {},
    getShaderParameter: () => true, createProgram: () => ({}), deleteProgram() {}, attachShader() {},
    linkProgram() {}, getProgramParameter: () => true, createBuffer: () => ({}), deleteBuffer() {},
    useProgram() {}, bindBuffer() {}, bufferData() {}, getAttribLocation: () => 0,
    enableVertexAttribArray() {}, vertexAttribPointer() {}, getUniformLocation: () => 1,
    uniform2f() {}, uniform1f() {}, drawArrays() {}
  };
  let rafCount = 0;
  const win = {
    innerWidth: 400, innerHeight: 300, devicePixelRatio: 1,
    addEventListener() {}, removeEventListener() {},
    EveConstellationMap: {
      _shared: { getFxTuningValue: () => 0.5, ensureFxControls: () => ({ parallaxEnabled: true }) }
    }
  };
  const prev = { window: globalThis.window, document: globalThis.document, requestAnimationFrame: globalThis.requestAnimationFrame, cancelAnimationFrame: globalThis.cancelAnimationFrame };
  globalThis.window = win;
  globalThis.document = {
    createElement: () => ({ style: {}, className: '', width: 0, height: 0, addEventListener() {}, removeEventListener() {}, getContext: () => fakeGl })
  };
  globalThis.requestAnimationFrame = (fn) => { if (++rafCount <= 3) fn(); return rafCount; };
  globalThis.cancelAnimationFrame = () => {};

  try {
    const basePath = path.join(ROOT, 'js/modules/features/constellation-map/constellation-map.fx.base.effect.js');
    const shPath = path.join(ROOT, 'js/modules/features/constellation-map/constellation-map.fx.effects.webgl.shaders.js');
    const thPath = path.join(ROOT, 'js/modules/features/constellation-map/constellation-map.fx.effects.webgl.three.js');
    const opts = (filename) => ({ filename, importModuleDynamically: vm.constants.USE_MAIN_CONTEXT_DEFAULT_LOADER });
    vm.runInThisContext(fs.readFileSync(basePath, 'utf8'), opts(basePath));
    win.EveConstellationMap._fxBase = win.EveConstellationMap._fxBaseEffect;
    vm.runInThisContext(fs.readFileSync(shPath, 'utf8'), opts(shPath));
    vm.runInThisContext(fs.readFileSync(thPath, 'utf8'), opts(thPath));

    const container = { prepend() {} };
    const { RaymarchingEffect, FragmentShaderEditorEffect, CosmicSunEffect } = win.EveConstellationMap._fxWebGlShaders;
    const { SolarisEffect, TokamakEffect } = win.EveConstellationMap._fxWebGlThree;

    for (const Ctor of [RaymarchingEffect, FragmentShaderEditorEffect, SolarisEffect, TokamakEffect]) {
      rafCount = 0;
      const fx = new Ctor();
      await fx.init(container);
      fx.resize?.();
      fx.updateFrame?.(1.5);
      fx.dispose();
      assert.equal(fx.running, false);
    }
    rafCount = 0;
    const sun = new CosmicSunEffect();
    sun.init(container);
    sun.dispose();
    assert.equal(sun.running, false);
  } finally {
    if (prev.window === undefined) delete globalThis.window; else globalThis.window = prev.window;
    if (prev.document === undefined) delete globalThis.document; else globalThis.document = prev.document;
    if (prev.requestAnimationFrame === undefined) delete globalThis.requestAnimationFrame; else globalThis.requestAnimationFrame = prev.requestAnimationFrame;
    if (prev.cancelAnimationFrame === undefined) delete globalThis.cancelAnimationFrame; else globalThis.cancelAnimationFrame = prev.cancelAnimationFrame;
    hooks.deregister();
  }
});

test('geminiLiveLinkUILoader.js: context relay send, error/copy branches & card dialog wiring', async () => {
  const abs = path.join(ROOT, 'js/modules/gemini/html_loaders/agentic/gemini_link/geminiLiveLinkUILoader.js');
  const src = fs.readFileSync(abs, 'utf8');
  const byId = new Map();
  const mk = (tag, id = '') => {
    const evs = new Map();
    const n = {
      tagName: tag.toUpperCase(), id, dataset: {}, style: {}, value: 'summary', checked: false, hidden: false,
      children: [],
      setAttribute(k, v) { this[k] = v; },
      appendChild(c) { this.children.push(c); return c; },
      addEventListener(t, fn) { (evs.get(t) || evs.set(t, []).get(t)).push(fn); },
      dispatch(t, e = {}) { for (const fn of evs.get(t) || []) fn({ target: this, currentTarget: this, preventDefault() {}, ...e }); },
      click() { this.dispatch('click'); },
      showModal() { this.open = true; },
      close() { this.open = false; },
      querySelectorAll: (sel) => sel.includes('data-selective-kind') ? [...byId.values()].filter((x) => x.dataset.selectiveKind) : [],
      set innerHTML(_v) { this.firstElementChild = byId.get('geminiLiveLinkSettingsDialog'); }
    };
    if (id) byId.set(id, n);
    return n;
  };
  for (const id of [
    'gemini-live-link-card', 'geminiLiveLinkSettingsButton', 'geminiLiveLinkSettingsClose', 'geminiLiveLinkSettingsSave',
    'geminiLiveLinkStatus', 'geminiLiveLinkManifest', 'geminiLiveLinkSendButton', 'geminiLiveLinkMode',
    'geminiLiveLinkScopeMode', 'geminiLiveLinkCardScope', 'geminiLiveLinkCardScopeWrap', 'geminiLiveLinkScopeExplain',
    'geminiLiveLinkDataStreamToggle', 'geminiLiveLinkEnabledToggle'
  ]) mk('div', id);
  const selBtn = mk('button', 'geminiSelectiveTabsBtn');
  selBtn.dataset.selectiveKind = 'tabs';
  const dlg = mk('dialog', 'geminiLiveLinkSettingsDialog');
  byId.delete('geminiLiveLinkSettingsDialog'); // Not in DOM initially so loader constructs it
  const body = mk('body');
  const origAppend = body.appendChild.bind(body);
  body.appendChild = (c) => { byId.set('geminiLiveLinkSettingsDialog', dlg); return origAppend(c); };

  let enabled = true;
  let sendResult = { ok: true, sent: true, manifest: { items: 1 } };
  const statuses = [];
  const win = {
    addEventListener() {},
    GeminiLiveLinkAgentic: {
      uiState: {
        _getGeminiLiveLinkModeProfile: () => ({ limit: 5000 }),
        _getGeminiLiveLinkConfig: () => ({}),
        _getGeminiLiveLinkMode: () => 'summary',
        _getGeminiLiveLinkApi: () => ({
          sendContextToGemini: async () => sendResult,
          sendSelectiveContextToGemini: async () => ({ ok: true, sent: true, label: 'Tabs' }),
          getContextPreviewManifest: () => ({ items: 1 })
        }),
        _isGeminiLiveLinkEnabled: () => enabled,
        _getGeminiLiveLinkScopeMode: () => 'auto',
        _isGeminiLiveLinkDataStreamEnabled: () => false,
        _isGeminiLiveLinkSettingsOpen: () => false,
        _setGeminiLiveLinkSettingsOpen() {},
        _setGeminiLiveLinkMode: (m) => m,
        _setGeminiLiveLinkEnabled: (v) => { enabled = v; return v; },
        _setGeminiLiveLinkScopeMode: (v) => v,
        _setGeminiLiveLinkSelectedCard() {},
        _setGeminiLiveLinkDataStreamEnabled() {},
        _getGeminiLiveLinkSelectedScope: () => ({ scope: 'auto', label: 'Current' }),
        _formatGeminiLiveLinkNumber: String,
        _buildPendingGeminiLiveLinkManifest: () => ({ pending: true }),
        _formatGeminiLiveLinkModeLabel: (m) => m,
        _withGeminiLiveLinkTimeout: (p) => p
      },
      uiCard: {
        _refreshGeminiLiveLinkScopeOptions() {},
        _refreshGeminiLiveLinkScopeExplain() {},
        _refreshGeminiLiveLinkCardOptions() {},
        _renderGeminiLiveLinkManifest() {},
        _summarizeGeminiLiveLinkResult: () => '1 item',
        _setGeminiLiveLinkStatus: (m, err) => statuses.push([m, !!err]),
        _bindGeminiLiveLinkDataStream() {},
        _applyGeminiLiveLinkSettingsState() {},
        _applyGeminiLiveLinkEnabledState() {}
      }
    }
  };
  const ctx = vm.createContext({
    window: win,
    document: { getElementById: (id) => byId.get(id) || null, createElement: (t) => mk(t), body },
    console: { log() {}, warn() {}, error() {} },
    setTimeout, clearTimeout, Promise, Error, String, Object, Array
  });
  vm.runInContext(src, ctx, { filename: abs });
  await win.GeminiLiveLinkAgentic.initializeGeminiLiveLinkCard();
  assert.equal((await win.GeminiLiveLinkAgentic.sendContextToGemini()).sent, true);
  sendResult = { ok: true, copied: true, manifest: {} };
  assert.equal((await win.GeminiLiveLinkAgentic.sendContextToGemini()).copied, true);
  sendResult = { ok: false, error: 'fail' };
  assert.equal((await win.GeminiLiveLinkAgentic.sendContextToGemini()).ok, false);
  enabled = false;
  assert.equal((await win.GeminiLiveLinkAgentic.sendContextToGemini()).ok, false);
  enabled = true;
  byId.get('geminiLiveLinkSettingsClose').click();
  byId.get('geminiLiveLinkSettingsSave').click();
  selBtn.click();
  await new Promise((r) => setTimeout(r, 15));
  assert.ok(statuses.length >= 4);
});
