const fs = require('fs');
const path = require('path');
const vm = require('vm');

const repo = process.argv[2] || process.cwd();

function load(relPath) {
  const fullPath = path.join(repo, relPath);
  const source = fs.readFileSync(fullPath, 'utf8');
  vm.runInThisContext(source, { filename: fullPath });
}

function createElement(tagName) {
  const classSet = new Set();
  const node = {
    tagName,
    style: {},
    children: [],
    classList: {
      add(...values) { values.forEach((value) => classSet.add(String(value || ''))); },
      remove(...values) { values.forEach((value) => classSet.delete(String(value || ''))); },
      toggle(value, force) {
        const key = String(value || '');
        if (force === true) {
          classSet.add(key);
          return true;
        }
        if (force === false) {
          classSet.delete(key);
          return false;
        }
        if (classSet.has(key)) {
          classSet.delete(key);
          return false;
        }
        classSet.add(key);
        return true;
      },
      contains(value) { return classSet.has(String(value || '')); }
    },
    appendChild(child) { this.children.push(child); return child; },
    setAttribute() {},
    addEventListener() {},
    remove() {},
    removeEventListener() {},
    getBoundingClientRect() {
      return { left: 0, top: 0, width: 1440, height: 900 };
    },
    getContext() {
      const ctx = {
        clearRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}, arc() {}, fill() {}, fillText() {},
        save() {}, restore() {}, translate() {}, scale() {}, closePath() {}, fillRect() {}, strokeRect() {},
        setLineDash() {}, quadraticCurveTo() {}, roundRect() {},
        createLinearGradient() { return { addColorStop() {} }; },
        createRadialGradient() { return { addColorStop() {} }; },
        measureText(text) { return { width: String(text || '').length * 6 }; },
        shadowBlur: 0, shadowColor: '', fillStyle: '', font: '', strokeStyle: '', lineWidth: 0
      };
      return new Proxy(ctx, {
        get(target, prop) {
          if (!(prop in target)) {
            target[prop] = () => {};
          }
          return target[prop];
        },
        set(target, prop, value) {
          target[prop] = value;
          return true;
        }
      });
    }
  };
  const selectorMap = new Map();
  node.querySelector = (selector) => selectorMap.get(selector) || null;
  node.querySelectorAll = (selector) => selectorMap.has(selector) ? [selectorMap.get(selector)] : [];
  Object.defineProperty(node, 'innerHTML', {
    get() { return this._innerHTML || ''; },
    set(value) {
      this._innerHTML = value;
      this.children = [];
      selectorMap.clear();
      [
        ['[data-map-canvas]', 'canvas'],
        ['[data-map-title]', 'div'],
        ['[data-map-scope]', 'div'],
        ['[data-map-stats]', 'div'],
        ['[data-map-info]', 'div'],
        ['[data-map-find]', 'input']
      ].forEach(([selector, childTag]) => {
        if (!String(value || '').includes(selector.slice(1, -1))) return;
        const child = createElement(childTag);
        selectorMap.set(selector, child);
        this.children.push(child);
      });
    }
  });
  return node;
}

const body = { style: {}, children: [], appendChild(node) { this.children.push(node); return node; } };

const elementsById = new Map();

global.window = global;
global.innerWidth = 1440;
global.innerHeight = 900;
global.Path2D = class { moveTo(){} lineTo(){} arc(){} rect(){} closePath(){} };
global.location = { origin: 'https://eveos.local' };
global.addEventListener = () => {};
global.removeEventListener = () => {};
global.requestAnimationFrame = () => 1;
global.cancelAnimationFrame = () => {};
global.document = {
  body,
  querySelectorAll: () => [],
  addEventListener: () => {},
  removeEventListener: () => {},
  getElementById(id) { return elementsById.get(id) || null; },
  createElement(tagName) {
    const node = createElement(tagName);
    Object.defineProperty(node, 'id', {
      get() { return this._id || ''; },
      set(value) { this._id = value; elementsById.set(value, this); }
    });
    return node;
  }
};

global.config = { activeWorkspace: 'main', workspaces: [{ id: 'main', name: 'Main' }] };
const links = [];
for (let index = 0; index < 180; index += 1) {
  links.push({
    id: `link-${index}`,
    workspace: 'main',
    category: index < 90 ? 'Alpha' : 'Beta',
    folderId: index % 3 === 0 ? 'folder-a' : (index % 5 === 0 ? 'folder-b' : ''),
    title: `Bookmark ${index}`,
    done: index % 7 === 0,
    tags: [`group-${index % 12}`, `cluster-${index % 8}`]
  });
}

global.eveState = { config: global.config, links };
global.window.EveBookmarkFolders = {
  buildFolderView() {
    return {
      nodes: [
        { id: 'folder-a', name: 'Folder A', parentId: null },
        { id: 'folder-b', name: 'Folder B', parentId: 'folder-a' },
        { id: '__ghost_missing_covers__', name: '[ Missing Covers ]', parentId: null, isGhost: true },
        { id: '__ghost_duplicate_suspects__', name: '[ Duplicate Suspects ]', parentId: null, isGhost: true }
      ]
    };
  }
};

load('js/modules/features/constellation-map/constellation-map.shared.state.core.js');
load('js/modules/features/constellation-map/constellation-map.shared.state.config.js');
load('js/modules/features/constellation-map/constellation-map.shared.state.js');
load('js/modules/features/constellation-map/constellation-map.shared.helpers.core.js');
load('js/modules/features/constellation-map/constellation-map.shared.helpers.scope.js');
load('js/modules/features/constellation-map/constellation-map.shared.helpers.folders.js');
load('js/modules/features/constellation-map/constellation-map.shared.helpers.js');
load('js/modules/features/constellation-map/constellation-map.shared.controls.js');
load('js/modules/features/constellation-map/constellation-map.shared.blobs.js');
load('js/modules/features/constellation-map/constellation-map.shared.theme.js');
load('js/modules/features/constellation-map/constellation-map.shared.geometry.js');
load('js/modules/features/constellation-map/constellation-map.shared.js');
load('js/modules/features/constellation-map/constellation-map.fx.base.manager.js');
load('js/modules/features/constellation-map/constellation-map.fx.base.effect.js');
load('js/modules/features/constellation-map/constellation-map.fx.base.noise.js');
load('js/modules/features/constellation-map/constellation-map.fx.base.js');
load('js/modules/features/constellation-map/constellation-map.fx.effects.webgl.three.js');
load('js/modules/features/constellation-map/constellation-map.fx.effects.webgl.quantum.js');
load('js/modules/features/constellation-map/constellation-map.fx.effects.webgl.shaders.js');
load('js/modules/features/constellation-map/constellation-map.fx.effects.canvas.js');
load('js/modules/features/constellation-map/constellation-map.fx.effects.dom.js');
load('js/modules/features/constellation-map/constellation-map.fx.js');
load('js/modules/features/constellation-map/constellation-map.polarity.js');
load('js/modules/features/constellation-map/constellation-map.covers.links.js');
load('js/modules/features/constellation-map/constellation-map.covers.preview.js');
load('js/modules/features/constellation-map/constellation-map.covers.js');
load('js/modules/features/constellation-map/constellation-map.static.js');
load('js/modules/features/constellation-map/constellation-map.graph.builders.js');
load('js/modules/features/constellation-map/constellation-map.graph.detached.js');
load('js/modules/features/constellation-map/constellation-map.graph.world.js');
load('js/modules/features/constellation-map/constellation-map.graph.projection.js');
load('js/modules/features/constellation-map/constellation-map.graph.js');
load('js/modules/features/constellation-map/constellation-map.render.anchors.js');
load('js/modules/features/constellation-map/constellation-map.render.labels.js');
load('js/modules/features/constellation-map/constellation-map.render.auras.js');
load('js/modules/features/constellation-map/constellation-map.render.blobs.js');
load('js/modules/features/constellation-map/constellation-map.render.canvas.js');
load('js/modules/features/constellation-map/constellation-map.render.toolbar.helpers.js');
load('js/modules/features/constellation-map/constellation-map.render.toolbar.wheel.js');
load('js/modules/features/constellation-map/constellation-map.render.toolbar.blobs.js');
load('js/modules/features/constellation-map/constellation-map.render.toolbar.state.js');
load('js/modules/features/constellation-map/constellation-map.render.toolbar.js');
load('js/modules/features/constellation-map/constellation-map.render.inspector.core.js');
load('js/modules/features/constellation-map/constellation-map.render.inspector.runtime.markup.js');
load('js/modules/features/constellation-map/constellation-map.render.inspector.runtime.view.js');
load('js/modules/features/constellation-map/constellation-map.render.inspector.runtime.js');
load('js/modules/features/constellation-map/constellation-map.render.inspector.js');
load('js/modules/features/constellation-map/constellation-map.render.js');
load('js/modules/features/constellation-map/constellation-map.physics.aura.repulsion.js');
load('js/modules/features/constellation-map/constellation-map.physics.aura.recovery.js');
load('js/modules/features/constellation-map/constellation-map.physics.aura.js');
load('js/modules/features/constellation-map/constellation-map.physics.motion.profiles.base.js');
load('js/modules/features/constellation-map/constellation-map.physics.motion.profiles.influence.js');
load('js/modules/features/constellation-map/constellation-map.physics.motion.profiles.dynamics.js');
load('js/modules/features/constellation-map/constellation-map.physics.motion.profiles.js');
load('js/modules/features/constellation-map/constellation-map.physics.motion.anchors.stability.js');
load('js/modules/features/constellation-map/constellation-map.physics.motion.anchors.web.js');
load('js/modules/features/constellation-map/constellation-map.physics.motion.anchors.js');
load('js/modules/features/constellation-map/constellation-map.physics.motion.js');
load('js/modules/features/constellation-map/constellation-map.physics.polarity.js');
load('js/modules/features/constellation-map/constellation-map.physics.helpers.js');
load('js/modules/features/constellation-map/constellation-map.physics.pass.pairwise.js');
load('js/modules/features/constellation-map/constellation-map.physics.pass.edges.js');
load('js/modules/features/constellation-map/constellation-map.physics.pass.hierarchy.math.js');
load('js/modules/features/constellation-map/constellation-map.physics.pass.hierarchy.guides.js');
load('js/modules/features/constellation-map/constellation-map.physics.pass.hierarchy.orient.js');
load('js/modules/features/constellation-map/constellation-map.physics.pass.hierarchy.anchors.js');
load('js/modules/features/constellation-map/constellation-map.physics.pass.hierarchy.js');
load('js/modules/features/constellation-map/constellation-map.physics.pass.integrate.js');
load('js/modules/features/constellation-map/constellation-map.physics.tick.js');
load('js/modules/features/constellation-map/constellation-map.physics.js');
load('js/modules/features/constellation-map/constellation-map.view.js');
load('js/modules/features/constellation-map/constellation-map.events.state.js');
load('js/modules/features/constellation-map/constellation-map.events.canvas.js');
load('js/modules/features/constellation-map/constellation-map.events.inspector.js');
load('js/modules/features/constellation-map/constellation-map.events.window.js');
load('js/modules/features/constellation-map/constellation-map.events.js');
load('js/modules/features/constellation-map/constellation-map.toolbar.markup.builders.js');
load('js/modules/features/constellation-map/constellation-map.toolbar.markup.blobs.js');
load('js/modules/features/constellation-map/constellation-map.toolbar.markup.overlay.js');
load('js/modules/features/constellation-map/constellation-map.toolbar.markup.js');
load('js/modules/features/constellation-map/constellation-map.toolbar.handlers.js');
load('js/modules/features/constellation-map/constellation-map.toolbar.js');
load('js/modules/features/constellation-map/index.js');
load('js/modules/features/constellation-map/constellation-map.core.actions.helpers.js');
load('js/modules/features/constellation-map/constellation-map.core.actions.create.js');
load('js/modules/features/constellation-map/constellation-map.core.actions.wheel.js');
load('js/modules/features/constellation-map/constellation-map.core.actions.navigate.js');
load('js/modules/features/constellation-map/constellation-map.core.actions.dispatch.js');
load('js/modules/features/constellation-map/constellation-map.core.actions.js');
load('js/modules/features/constellation-map/constellation-map.core.debug.graph.helpers.js');
load('js/modules/features/constellation-map/constellation-map.core.debug.graph.js');
load('js/modules/features/constellation-map/constellation-map.core.debug.inspector.js');
load('js/modules/features/constellation-map/constellation-map.core.debug.js');
load('js/modules/features/constellation-map/constellation-map.core.js');
function assert(condition, message) {
  if (!condition) throw new Error(message);
}

(async function run() {
  await window.EveConstellationMap.openMap();
  const stats = window.EveConstellationMap.__debugGetGraphStats();

  assert(stats.nodeCount > 0, 'constellation map should build nodes');
  assert(stats.outOfBounds <= Math.max(4, Math.ceil(stats.nodeCount * 0.06)), 'constellation nodes should stay mostly inside the initial viewport without large drift');
  assert(stats.edgeCount < 4000, 'constellation map should cap edge growth for large bookmark sets');
  assert(stats.worldBounds && stats.worldBounds.maxX > stats.worldBounds.minX, 'constellation map should expose stable world bounds');

  console.log('CONSTELLATION_MAP_STABILITY_OK', JSON.stringify(stats));
})().catch((error) => {
  console.error(error);
  process.exit(1);
});

// Render the action wheel with only Constellation loaded, not modal globals.
{
  const { _shared: { state }, _renderToolbarWheel } = window.EveConstellationMap;
  const previousNodes = state.nodes;
  const previousWheel = state.actionWheel;
  const wheel = createElement('div');
  try {
    state.nodes = [{ id: 'probe', label: 'Card <A> & B' }];
    state.actionWheel = {
      visible: true, nodeId: 'probe', clientX: 300, clientY: 300,
      items: [{ action: 'open-category', label: 'Open <A>' }]
    };
    _renderToolbarWheel.renderActionWheel(wheel);
    assert(wheel.classList.contains('is-visible'), 'Action wheel should render');
    assert(wheel.innerHTML.includes('Card &lt;A&gt; &amp; B'), 'Wheel must escape the node label');
    assert(wheel.innerHTML.includes('Open &lt;A&gt;'), 'Wheel must escape action labels');
    state.actionWheel.visible = false;
    _renderToolbarWheel.renderActionWheel(wheel);
    assert(!wheel.innerHTML && !wheel.classList.contains('is-visible'), 'Closed wheel should clear markup');
  } finally {
    state.nodes = previousNodes;
    state.actionWheel = previousWheel;
  }
}

// Switching away must retire owned resources, with or without postprocessing.
{
  const { _shared: { state }, _fxBase: { FXManager },
    _fxWebGlThree: { SolarisEffect, TokamakEffect }, _fxWebGlQuantum: { QuantumNeuralEffect },
    _fxWebGlShaders: { RaymarchingEffect, FragmentShaderEditorEffect } } =
    window.EveConstellationMap;
  const previousFx = state.activeWebGlFx;
  try {
    const withComposer = [SolarisEffect, TokamakEffect, QuantumNeuralEffect];
    const engines = [...withComposer, RaymarchingEffect, FragmentShaderEditorEffect];
    for (const Engine of engines) {
      const manager = new FXManager();
      const engine = new Engine();
      const host = createElement('div');
      const calls = [];
      const resource = name => ({ dispose: () => calls.push(name) });
      const geometry = resource('geometry');
      const material = resource('material');
      const secondMaterial = resource('second material');
      engine.canvas = createElement('canvas');
      host.appendChild(engine.canvas);
      engine.scene = { traverse(visit) {
        visit({ geometry, material });
        visit({ geometry, material: [material, secondMaterial] });
      } };
      if (withComposer.includes(Engine)) engine.composer = { ...resource('composer'), passes: [resource('pass')] };
      engine.renderer = resource('renderer');
      engine.addCleanup(() => calls.push('listener'));
      engine.running = true;
      manager.initialized = true;
      manager.activeEngine = { name: 'probe', instance: engine };
      state.activeWebGlFx = 'none';
      manager.update();
      engine.dispose(); // Repeated close must not re-dispose owned resources.
      assert(!engine.running && !engine.canvas.parentElement && !manager.activeEngine,
        Engine.name + ' did not stop and remove its canvas');
      const postprocessing = withComposer.includes(Engine) ? 'pass,composer,' : '';
      assert(calls.join(',') === 'listener,geometry,material,second material,' + postprocessing + 'renderer',
        Engine.name + ' did not release each resource once before the renderer: ' + calls.join(','));
    }
    console.log('CONSTELLATION_THREE_TEARDOWN_OK', engines.length + '/' + engines.length);
  } finally {
    state.activeWebGlFx = previousFx;
  }
}
