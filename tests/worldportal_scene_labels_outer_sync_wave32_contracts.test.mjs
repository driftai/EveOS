import test from 'node:test';
import assert from 'node:assert/strict';
import module from 'node:module';

// Register a synchronous in-memory ESM hook for bare "three" specifiers used by browser importmaps.
const THREE_STUB_SOURCE = `
export const SRGBColorSpace = 'srgb';
export const RepeatWrapping = 1000;
export const ClampToEdgeWrapping = 1001;
export const LinearMipmapLinearFilter = 1008;
export const LinearFilter = 1006;
export const ACESFilmicToneMapping = 4;
export const DoubleSide = 2;
export const FrontSide = 0;
export const BackSide = 1;
export const AdditiveBlending = 2;
export const MOUSE = { ROTATE: 0, DOLLY: 1, PAN: 2 };
export const TOUCH = { ROTATE: 0, PAN: 1, DOLLY_PAN: 2 };
export const MathUtils = {
  degToRad: (d) => (d * Math.PI) / 180,
  radToDeg: (r) => (r * 180) / Math.PI,
  clamp: (v, lo, hi) => Math.max(lo, Math.min(hi, v)),
  lerp: (a, b, t) => a + (b - a) * t,
  randFloat: (lo, hi) => (lo + hi) / 2,
  randFloatSpread: () => 0,
  smoothstep: (x, lo, hi) => {
    const t = Math.max(0, Math.min(1, (x - lo) / (hi - lo)));
    return t * t * (3 - 2 * t);
  }
};
export class Vector3 {
  constructor(x = 0, y = 0, z = 0) { this.x = x; this.y = y; this.z = z; }
  set(x, y, z) { this.x = x; this.y = y; this.z = z; return this; }
  copy(v) { this.x = v.x; this.y = v.y; this.z = v.z; return this; }
  clone() { return new Vector3(this.x, this.y, this.z); }
  add(v) { this.x += v.x; this.y += v.y; this.z += v.z; return this; }
  sub(v) { this.x -= v.x; this.y -= v.y; this.z -= v.z; return this; }
  subVectors(a, b) { this.x = a.x - b.x; this.y = a.y - b.y; this.z = a.z - b.z; return this; }
  multiplyScalar(s) { this.x *= s; this.y *= s; this.z *= s; return this; }
  lengthSq() { return this.x * this.x + this.y * this.y + this.z * this.z; }
  length() { return Math.sqrt(this.lengthSq()); }
  normalize() { const l = this.length() || 1; this.x /= l; this.y /= l; this.z /= l; return this; }
  dot(v) { return this.x * v.x + this.y * v.y + this.z * v.z; }
  distanceTo(v) { return Math.hypot(this.x - v.x, this.y - v.y, this.z - v.z); }
  applyQuaternion() { return this; }
  applyMatrix4() { return this; }
  applyMatrix3() { return this; }
  project() { this.x = 0.1; this.y = 0.1; this.z = 0.2; return this; }
  lerp(v, t) { this.x += (v.x - this.x) * t; this.y += (v.y - this.y) * t; this.z += (v.z - this.z) * t; return this; }
  toArray() { return [this.x, this.y, this.z]; }
}
export class Vector2 { constructor(x = 0, y = 0) { this.x = x; this.y = y; } set(x, y) { this.x = x; this.y = y; return this; } }
export class Quaternion { invert() { return this; } copy() { return this; } }
export class Matrix3 { getNormalMatrix() { return this; } }
export class Matrix4 { elements = new Array(16).fill(0); }
export class Color { constructor(c = 0) { this.c = c; this.r = 1; this.g = 1; this.b = 1; } clone() { return new Color(this.c); } copy(o) { this.c = o.c; return this; } set(c) { this.c = c; return this; } setHSL() { return this; } setRGB() { return this; } }
export class FogExp2 { constructor(c, d) { this.color = c; this.density = d; } }
class Obj3D {
  constructor() {
    this.position = new Vector3(); this.rotation = { x: 0, y: 0, z: 0 };
    this.scale = { x: 1, y: 1, z: 1, setScalar(s) { this.x = s; this.y = s; this.z = s; }, set(x, y, z) { this.x = x; this.y = y; this.z = z; } };
    this.visible = true; this.children = []; this.matrixWorld = new Matrix4();
  }
  add(...o) { this.children.push(...o); }
  remove(o) { this.children = this.children.filter((x) => x !== o); }
  clear() { this.children = []; }
  removeFromParent() {}
  getWorldQuaternion(q) { return q || new Quaternion(); }
  updateWorldMatrix() {}
  traverse(fn) { fn(this); for (const c of this.children) c.traverse?.(fn); }
}
export class Group extends Obj3D {}
export class Scene extends Obj3D {}
export class PerspectiveCamera extends Obj3D {
  constructor(fov, aspect, near, far) { super(); this.fov = fov; this.aspect = aspect; this.near = near; this.far = far; }
  updateProjectionMatrix() {}
  lookAt() {}
}
export class AmbientLight extends Obj3D { constructor(c, i) { super(); this.color = c; this.intensity = i; } }
export class HemisphereLight extends Obj3D { constructor(s, g, i) { super(); this.intensity = i; } }
export class DirectionalLight extends Obj3D { constructor(c, i) { super(); this.intensity = i; } }
export class BufferAttribute { constructor(a, s) { this.array = a; this.itemSize = s; this.count = a ? a.length / s : 0; } setXYZ() {} }
export class Float32BufferAttribute extends BufferAttribute {}
export class Uint16BufferAttribute extends BufferAttribute {}
export class Object3D extends Obj3D {}
export class BufferGeometry {
  attributes = {};
  setAttribute(k, v) { this.attributes[k] = v; return this; }
  setIndex(idx) { this.index = idx; return this; }
  computeVertexNormals() {}
  computeBoundingSphere() {}
  dispose() {}
}
export class PlaneGeometry extends BufferGeometry { constructor(w, h) { super(); this.w = w; this.h = h; } }
export class SphereGeometry extends BufferGeometry { constructor(r) { super(); this.r = r; } }
export class RingGeometry extends BufferGeometry {}
export class EdgesGeometry extends BufferGeometry {}
export class MeshBasicMaterial { constructor(o = {}) { Object.assign(this, o); } dispose() {} }
export class LineBasicMaterial { constructor(o = {}) { Object.assign(this, o); } dispose() {} }
export class ShaderMaterial { constructor(o = {}) { Object.assign(this, o); this.uniforms = o.uniforms || {}; } dispose() {} }
export class PointsMaterial { constructor(o = {}) { Object.assign(this, o); } dispose() {} }
export class MeshStandardMaterial { constructor(o = {}) { Object.assign(this, o); } dispose() {} }
export class Mesh extends Obj3D { constructor(g, m) { super(); this.geometry = g; this.material = m; } }
export class LineSegments extends Obj3D { constructor(g, m) { super(); this.geometry = g; this.material = m; } }
export class Points extends Obj3D { constructor(g, m) { super(); this.geometry = g; this.material = m; } }
export class CanvasTexture { constructor(c) { this.image = c; } dispose() {} }
export class TextureLoader {
  load(url, onLoad, onProgress) {
    onProgress?.({ loaded: 5, total: 10 });
    queueMicrotask(() => onLoad?.({ url, disposed: false, dispose() { this.disposed = true; } }));
  }
}
export class Clock { getDelta() { return 0.016; } }
export class WebGLRenderer {
  constructor() {
    this.domElement = { getBoundingClientRect: () => ({ left: 0, top: 0, right: 800, bottom: 600, width: 800, height: 600 }) };
    this._loop = null;
    this.renders = 0;
  }
  setPixelRatio(r) { this.pixelRatio = r; }
  setSize(w, h) { this.width = w; this.height = h; }
  setAnimationLoop(fn) { this._loop = fn; }
  render() { this.renders += 1; }
  dispose() { this.disposed = true; }
}
`;

const ORBIT_STUB_SOURCE = `
export class OrbitControls {
  constructor(camera, dom) {
    this.camera = camera; this.dom = dom;
    this.target = { x: 0, y: 0, z: 0, set(x, y, z) { this.x = x; this.y = y; this.z = z; }, copy(v) { this.x = v.x; this.y = v.y; this.z = v.z; }, clone() { return { ...this }; } };
    this.mouseButtons = {}; this.touches = {};
    this._listeners = new Map();
  }
  addEventListener(t, fn) { if (!this._listeners.has(t)) this._listeners.set(t, []); this._listeners.get(t).push(fn); }
  removeEventListener(t, fn) { if (this._listeners.has(t)) this._listeners.set(t, this._listeners.get(t).filter((f) => f !== fn)); }
  emit(t) { for (const fn of this._listeners.get(t) || []) fn(); }
  update() {}
  dispose() { this.disposed = true; }
}
`;

const hooks = module.registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === 'three') return { url: 'virtual:three', shortCircuit: true };
    if (specifier === 'three/addons/controls/OrbitControls.js') return { url: 'virtual:orbit-controls', shortCircuit: true };
    return nextResolve(specifier, context);
  },
  load(url, context, nextLoad) {
    if (url === 'virtual:three') return { format: 'module', source: THREE_STUB_SOURCE, shortCircuit: true };
    if (url === 'virtual:orbit-controls') return { format: 'module', source: ORBIT_STUB_SOURCE, shortCircuit: true };
    return nextLoad(url, context);
  }
});

test.after(() => hooks.deregister());

function installPortalDom() {
  const prev = { win: globalThis.window, doc: globalThis.document, raf: globalThis.requestAnimationFrame, caf: globalThis.cancelAnimationFrame };
  const winListeners = new Map();
  const rafQueue = [];
  const makeEl = (tag) => {
    const classes = new Set();
    const attrs = new Map();
    const listeners = new Map();
    const style = { setProperty(k, v) { this[k] = v; } };
    const el = {
      tagName: tag.toUpperCase(), className: '', textContent: '', innerHTML: '', title: '', type: '',
      style, children: [], parentNode: null,
      classList: {
        add: (...c) => c.forEach((x) => classes.add(x)),
        remove: (...c) => c.forEach((x) => classes.delete(x)),
        toggle: (x, f) => (f === undefined ? (classes.has(x) ? classes.delete(x) : classes.add(x)) : (f ? classes.add(x) : classes.delete(x))),
        contains: (x) => classes.has(x)
      },
      setAttribute: (k, v) => attrs.set(k, String(v)),
      getAttribute: (k) => attrs.get(k) ?? null,
      appendChild(ch) { ch.parentNode = el; el.children.push(ch); return ch; },
      remove() { if (el.parentNode) el.parentNode.children = el.parentNode.children.filter((c) => c !== el); },
      addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
      click() { for (const fn of listeners.get('click') || []) fn(); },
      querySelector: () => ({ textContent: '' }),
      getBoundingClientRect: () => ({ left: 10, top: 10, right: 60, bottom: 30, width: 50, height: 20 }),
      getContext: () => new Proxy({}, {
        get(_t, prop) {
          if (prop === 'createRadialGradient' || prop === 'createLinearGradient') return () => ({ addColorStop() {} });
          if (prop === 'getImageData') return (x, y, w, h) => ({ data: new Uint8ClampedArray((w || 4) * (h || 4) * 4), width: w || 4, height: h || 4 });
          return () => {};
        }
      })
    };
    return el;
  };
  const body = makeEl('body');
  globalThis.window = {
    innerWidth: 1024, innerHeight: 768, devicePixelRatio: 2,
    location: { search: '?embedded=world-book' },
    addEventListener: (t, fn) => { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
    removeEventListener: (t, fn) => { if (winListeners.has(t)) winListeners.set(t, winListeners.get(t).filter((f) => f !== fn)); },
    emit: (t) => { for (const fn of winListeners.get(t) || []) fn(); }
  };
  globalThis.document = { body, createElement: (t) => makeEl(t) };
  globalThis.requestAnimationFrame = (fn) => { rafQueue.push(fn); return rafQueue.length; };
  globalThis.cancelAnimationFrame = () => {};
  return {
    body, rafQueue,
    restore() {
      globalThis.window = prev.win; globalThis.document = prev.doc;
      globalThis.requestAnimationFrame = prev.raf; globalThis.cancelAnimationFrame = prev.caf;
    }
  };
}

test('world-portal create-scene + geography-labels: 3D scene lifecycle, projection blend, view state & label declutter', async () => {
  const dom = installPortalDom();
  try {
    const { createScene } = await import('../tools/World-Book/tools/World-Portal/assets/js/scene/create-scene.js');
    const { createGeographyLabels } = await import('../tools/World-Book/tools/World-Portal/assets/js/ui/geography-labels.js');

    const container = dom.document?.createElement?.('div') || globalThis.document.createElement('div');
    const state = {
      projectionBlend: 0, planetScale: 1, lightAzimuthDegrees: 45, lightElevationDegrees: 25,
      fullLight: false, pureFlat: false, satellitesVisible: true, spinSpeed: 0.2,
      cloudDriftSpeed: 0.02, continentNamesVisible: true
    };
    const progressMarks = [];
    const sceneApi = await createScene(container, state, (p) => progressMarks.push(p), null, []);
    assert.ok(progressMarks.includes(1));

    // Exercise projection blend (globe -> transitional -> flat + fullLight + pureFlat), view state & animation frame
    sceneApi.setProjectionBlend(0.5);
    state.fullLight = true; state.pureFlat = true;
    sceneApi.setProjectionBlend(1.0);
    assert.equal(sceneApi.mapFrame.group.visible, true);
    sceneApi.focusGlobe();
    assert.equal(state.projectionBlend, 0);
    sceneApi.focusFlatMap();
    assert.equal(state.projectionBlend, 1);

    const viewState = sceneApi.getPlanetViewState();
    assert.equal(viewState.centerDirection.length, 3);
    assert.equal(sceneApi.applyPlanetViewState(viewState), true);
    assert.equal(sceneApi.applyPlanetViewState({ centerDirection: [0, 0, 0] }), false);

    assert.equal(sceneApi.setSpinPauseReason('modal', true), true);
    assert.equal(sceneApi.setSpinPauseReason('modal', false), false);
    sceneApi.setPaused(false);
    sceneApi.controls.emit('start');
    assert.equal(sceneApi.getInteractionRevision(), 1);
    globalThis.window.emit('resize');
    // Drive embedded frame-throttled animation loop
    sceneApi.renderer._loop(0);
    sceneApi.renderer._loop(10);
    sceneApi.renderer._loop(100);
    assert.ok(sceneApi.renderer.renders >= 2);

    // Surface swap + validation error
    await assert.rejects(() => sceneApi.setWorldSurface({}), /no map image/);
    const nextTex = await sceneApi.setWorldSurface({ textureUrl: 'assets/map.png' });
    assert.equal(nextTex.url, 'assets/map.png');

    // Exercise geography-labels on the live sceneApi
    const picked = { continents: [], countries: [] };
    const labels = createGeographyLabels(sceneApi, state, {
      getContinents: () => [{ id: 'eu', name: 'Europe', shortName: 'EU', latitude: 48, longitude: 10 }],
      getCountries: (cid) => (cid === 'eu' ? [
        { code: 'FR', name: 'France', latitude: 46, longitude: 2, priority: 10 },
        { code: 'DE', name: 'Germany', latitude: 51, longitude: 10, priority: 8 }
      ] : [])
    }, {
      onContinentSelect: (c) => picked.continents.push(c.id),
      onCountrySelect: (c) => picked.countries.push(c.code)
    });
    labels.selectContinent('eu', true);
    labels.selectCountry('FR');
    // Run queued rAF update in both flat and globe modes
    dom.rafQueue.shift()();
    state.projectionBlend = 0;
    dom.rafQueue.shift()();
    labels.hideCountries();
    labels.showCountries('eu');
    labels.clearSelection();
    labels.destroy();
    sceneApi.dispose();
    assert.equal(sceneApi.renderer.disposed, true);
  } finally {
    dom.restore();
  }
});

test('world-portal outer-tool-sync: adoptTool, selectWorld, enable, disable & commit drift rejection', async () => {
  const { createOuterToolSync, syncStateMatchesHandoff } = await import(
    '../tools/World-Book/tools/World-Portal/assets/js/outer/outer-tool-sync.js'
  );
  const sha = 'a'.repeat(40);
  let nextResp = { ok: true, status: 200, body: {} };
  const calls = [];
  const sync = createOuterToolSync({
    fetchImpl: async (url, init = {}) => {
      calls.push({ url, method: init.method || 'GET', headers: init.headers || {} });
      return { ok: nextResp.ok, status: nextResp.status, json: async () => nextResp.body };
    },
    createToken: () => 'tok-fixed',
    now: () => 500
  });

  // Invalid commit disables sync support
  sync.adoptTool({ id: 'orogen', available: true, syncSupported: true, commit: 'short' });
  assert.equal(sync.isSupported(), false);

  // Valid commit enables sync support
  sync.adoptTool({ id: 'orogen', available: true, syncSupported: true, commit: sha, syncEndpoint: '/__outer/orogen/sync' });
  assert.equal(sync.isSupported(), true);

  // selectWorld adopts live synced payload
  nextResp = { ok: true, status: 200, body: { worldKey: 'w1', syncing: true, supported: true, toolId: 'orogen', sourceCommit: sha, revision: 12, syncToken: 't-old', handoffId: 'h-1' } };
  const sel = await sync.selectWorld({ id: 'w1', name: 'Gaia' });
  assert.equal(sel.syncing, true);
  assert.equal(sync.getFrameContext().revision, 12);

  // enable sync posts PNG blob and validates exact echo
  const blob = new Blob([new Uint8Array([1, 2])], { type: 'image/png' });
  nextResp = { ok: true, status: 200, body: { worldKey: 'w1', syncing: true, supported: true, toolId: 'orogen', sourceCommit: sha, revision: 500, syncToken: 'tok-fixed', handoffId: 'h-2' } };
  const enabled = await sync.enable(blob, { worldKey: 'w1', worldName: 'Gaia', handoffId: 'h-2' });
  assert.equal(syncStateMatchesHandoff(enabled, { worldKey: 'w1', handoffId: 'h-2', toolId: 'orogen', sourceCommit: sha }), true);

  // Reject wrong world & non-Blob
  assert.match((await sync.enable('not-a-blob')).reason, /No finalized heightmap/);
  assert.match((await sync.enable(blob, { worldKey: 'other' })).reason, /different world/);

  // disable resets sync state
  nextResp = { ok: true, status: 200, body: { ok: true } };
  const off = await sync.disable();
  assert.equal(off.syncing, false);
  assert.equal(sync.getFrameContext(), null);

  // Live checkout commit drift disables sync support
  nextResp = { ok: true, status: 200, body: { worldKey: 'w1', liveSourceCommit: 'b'.repeat(40), syncing: false } };
  const drifted = await sync.selectWorld({ id: 'w1', name: 'Gaia' });
  assert.equal(drifted.supported, false);
  assert.match(drifted.reason, /revision changed/);
});
