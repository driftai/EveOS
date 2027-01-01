'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function makeFakeCanvasCtx() {
  const ops = [];
  return {
    ops,
    fillStyle: '',
    strokeStyle: '',
    lineWidth: 1,
    font: '',
    textBaseline: '',
    setTransform() {},
    clearRect(...a) { ops.push(['clear', a.length]); },
    fillRect(...a) { ops.push(['fillRect', a.length]); },
    beginPath() {},
    moveTo() {},
    lineTo() {},
    stroke() { ops.push(['stroke']); },
    fillText() { ops.push(['text']); },
    measureText: () => ({ width: 8, actualBoundingBoxAscent: 7, actualBoundingBoxDescent: 2 }),
    createRadialGradient: () => ({ addColorStop() {} }),
    createLinearGradient: () => ({ addColorStop() {} }),
  };
}

function makeFakeThree() {
  const disposed = [];
  class Vector3 {
    constructor(x = 0, y = 0, z = 0) { this.x = x; this.y = y; this.z = z; }
    set(x, y, z) { this.x = x; this.y = y; this.z = z; }
  }
  class WebGLRenderer {
    constructor() { this.domElement = { className: '', parentElement: null, addEventListener() {}, removeEventListener() {} }; }
    setPixelRatio() {}
    setSize() {}
    setClearColor() {}
    render() { this.rendered = (this.rendered || 0) + 1; }
    dispose() { disposed.push('renderer'); }
  }
  class Scene {
    constructor() { this.children = []; }
    add(n) { this.children.push(n); }
    remove(n) { this.children = this.children.filter((c) => c !== n); }
    traverse(fn) { for (const c of this.children) fn(c); }
  }
  class PerspectiveCamera {
    constructor() { this.position = new Vector3(); this.aspect = 1; }
    lookAt() {}
    updateProjectionMatrix() {}
  }
  class Clock { getElapsedTime() { return 1.25; } }
  class BufferAttribute { constructor(array, size) { this.array = array; this.itemSize = size; this.needsUpdate = false; } }
  class BufferGeometry {
    constructor() { this.attributes = {}; }
    setAttribute(k, v) { this.attributes[k] = v; }
    dispose() { disposed.push('geom'); }
  }
  class PlaneGeometry extends BufferGeometry {
    constructor() {
      super();
      this.attributes.position = new BufferAttribute(new Float32Array(30), 3);
    }
  }
  class MeshBasicMaterial { constructor(o) { Object.assign(this, o); } dispose() { disposed.push('mat'); } }
  class ShaderMaterial { constructor(o) { Object.assign(this, o); } dispose() { disposed.push('shaderMat'); } }
  class Color { constructor(v) { this.v = v; } }
  class Mesh {
    constructor(g, m) { this.geometry = g; this.material = m; this.rotation = { x: 0, y: 0, z: 0 }; this.position = new Vector3(); }
  }
  class Points { constructor(g, m) { this.geometry = g; this.material = m; } }
  return {
    disposed,
    WebGLRenderer, Scene, PerspectiveCamera, Clock, BufferAttribute, BufferGeometry,
    PlaneGeometry, MeshBasicMaterial, ShaderMaterial, Color, Mesh, Points, AdditiveBlending: 2,
  };
}

test('constellation fx base, ThreeSceneEffect, canvas ambient (Memento/Art/Ascii) and waveforms', () => {
  const baseCode = fs.readFileSync(path.join(ROOT, 'js/modules/features/constellation-map/constellation-map.fx.base.effect.js'), 'utf8');
  const ambientCode = fs.readFileSync(path.join(ROOT, 'js/modules/features/constellation-map/constellation-map.fx.effects.canvas.ambient.js'), 'utf8');
  const waveCode = fs.readFileSync(path.join(ROOT, 'js/modules/features/constellation-map/constellation-map.fx.effects.canvas.waveforms.js'), 'utf8');

  const winListeners = new Map();
  let rafCount = 0;
  let canceledRaf = 0;
  const ctx2d = makeFakeCanvasCtx();

  const makeContainer = () => {
    const kids = [];
    return {
      children: kids,
      prepend(el) { el.parentElement = this; kids.unshift(el); },
      removeChild(el) { const i = kids.indexOf(el); if (i >= 0) kids.splice(i, 1); el.parentElement = null; },
    };
  };

  const windowObj = {
    innerWidth: 640,
    innerHeight: 360,
    devicePixelRatio: 2,
    EveConstellationMap: {
      _shared: {
        getFxTuningValue: () => 0.8,
        ensureFxControls: () => ({ parallaxEnabled: true }),
      },
    },
    addEventListener(t, fn) { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
    removeEventListener(t, fn) {
      if (winListeners.has(t)) winListeners.set(t, winListeners.get(t).filter((x) => x !== fn));
    },
  };

  const ctx = {
    window: windowObj,
    document: {
      createElement(tag) {
        const el = { tagName: tag.toUpperCase(), className: '', style: {}, width: 0, height: 0, parentElement: null };
        if (tag === 'canvas') el.getContext = () => ctx2d;
        return el;
      },
    },
    performance: { now: () => 1500 },
    requestAnimationFrame: () => ++rafCount,
    cancelAnimationFrame: () => { canceledRaf += 1; },
    console: { warn() {} },
    Math, Number, Array, Object, Set, Float32Array, parseInt,
  };

  vm.runInNewContext(baseCode, ctx, { filename: 'constellation-map.fx.base.effect.js' });
  windowObj.EveConstellationMap._fxBase = windowObj.EveConstellationMap._fxBaseEffect;
  vm.runInNewContext(ambientCode, ctx, { filename: 'constellation-map.fx.effects.canvas.ambient.js' });
  vm.runInNewContext(waveCode, ctx, { filename: 'constellation-map.fx.effects.canvas.waveforms.js' });

  const { BaseEffect, ThreeSceneEffect } = windowObj.EveConstellationMap._fxBaseEffect;
  const { MementoEffect, ArtEffect, AsciiEffect } = windowObj.EveConstellationMap._fxCanvasAmbient;
  const { WavesEffect, DotWaveEffect } = windowObj.EveConstellationMap._fxCanvasWaveforms;

  // BaseEffect direct contracts (3-char & 6-char hex fallback, pointer, div, cleanup throw safety)
  const container = makeContainer();
  const base = new BaseEffect();
  base.init(container);
  assert.equal(base.getThemeRgba('x', 0.5, '#0f8'), 'rgba(0, 255, 136, 0.5)');
  assert.equal(base.getThemeRgba('x', 1.5, '#112233'), 'rgba(17, 34, 51, 1)');
  assert.equal(base.getFxFlag('parallaxEnabled'), true);
  base.createDivLayer(container, 'custom-fx');
  base.el = { parentElement: container };
  container.children.push(base.el);
  base.bindPointer(windowObj);
  for (const fn of winListeners.get('pointermove') || []) fn({ clientX: 320, clientY: 180 });
  assert.equal(base.pointer.active, true);
  for (const fn of winListeners.get('pointerleave') || []) fn();
  assert.equal(base.pointer.active, false);
  base.width = 640; base.height = 360;
  base.updatePointerIdle(2.0);
  base.addCleanup(() => { throw new Error('cleanup err'); });
  base.dispose();
  assert.equal(base.running, false);

  // ThreeSceneEffect lifecycle + dispose traversing scene/passes
  const THREE = makeFakeThree();
  class SubThree extends ThreeSceneEffect {
    updateFrame(t) { this.lastTime = t; }
  }
  const tEff = new SubThree();
  tEff.init(container);
  tEff.setupThreeRenderer(container, THREE, { toneMapping: 1, exposure: 1.2 });
  tEff.scene.add(new THREE.Mesh(new THREE.PlaneGeometry(), [new THREE.MeshBasicMaterial({})]));
  const passDisposed = [];
  tEff.composer = {
    passes: [{ dispose: () => passDisposed.push('pass') }],
    setSize() {},
    render() { this.rendered = true; },
    dispose: () => passDisposed.push('composer'),
  };
  tEff.bloomPass = { resolution: { set() {} } };
  tEff.startThreeLoop();
  assert.equal(tEff.lastTime, 1.25);
  assert.equal(tEff.composer.rendered, true);
  tEff.dispose();
  assert.ok(THREE.disposed.includes('geom') && THREE.disposed.includes('mat') && THREE.disposed.includes('renderer'));
  assert.deepEqual(passDisposed, ['pass', 'composer']);

  // Ambient canvas effects: Memento, Art, Ascii
  for (const EffectCtor of [MementoEffect, ArtEffect, AsciiEffect]) {
    const eff = new EffectCtor();
    eff.init(container);
    eff.resizeCanvas();
    eff.drawFrame(2.5);
    eff.dispose();
  }
  assert.ok(ctx2d.ops.some((o) => o[0] === 'stroke'));
  assert.ok(ctx2d.ops.some((o) => o[0] === 'text'));

  // WavesEffect & DotWaveEffect direct simulation (resize, buildGrid, drawFrame, dispose)
  const waves = new WavesEffect();
  BaseEffect.prototype.init.call(waves, container);
  waves.THREE = THREE;
  waves.renderer = new THREE.WebGLRenderer();
  waves.scene = new THREE.Scene();
  waves.camera = new THREE.PerspectiveCamera();
  waves.geometry = new THREE.PlaneGeometry();
  waves.material = new THREE.MeshBasicMaterial({ opacity: 0.2 });
  waves.plane = new THREE.Mesh(waves.geometry, waves.material);
  waves.resize();
  waves.drawFrame(1.0);
  assert.equal(waves.renderer.rendered, 1);
  waves.dispose();

  const dotWave = new DotWaveEffect();
  BaseEffect.prototype.init.call(dotWave, container);
  dotWave.THREE = THREE;
  dotWave.renderer = new THREE.WebGLRenderer();
  dotWave.scene = new THREE.Scene();
  dotWave.camera = new THREE.PerspectiveCamera();
  dotWave.syncSettings();
  dotWave.syncSettings(); // hits gridConfig cache early return
  dotWave.resize();
  dotWave.drawFrame(1.0);
  assert.equal(dotWave.renderer.rendered, 1);
  dotWave.dispose();
  assert.ok(canceledRaf > 0);
});
