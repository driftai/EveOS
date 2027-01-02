'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

test('matrix-workshop.runtime.movement exercises sequence, color cycle, density, horizontal sway/drift, and waterfall modes', () => {
  const absPath = path.join(ROOT, 'tools/workshop/matrix-workshop.runtime.movement.js');
  const code = fs.readFileSync(absPath, 'utf8');

  const elements = {};
  const getEl = (id) => {
    if (!elements[id]) {
      elements[id] = { id, style: { display: '' }, value: 'sequential', textContent: '' };
    }
    return elements[id];
  };
  let colorUpdates = [];
  let initCols = 0;

  const sandbox = {
    document: { getElementById: getEl },
    Array,
    Math,
    Date,
    parseInt,
    parseFloat,
    sequenceEnabled: false,
    sequenceMode: 'random',
    customSequence: 'EVEOS',
    currentSequenceIndex: 0,
    selectedChars: new Set(['0', '1', 'A']),
    trailLength: 2,
    waterfallEnabled: false,
    waterfallIntensity: 0,
    rainDrops: [1, 1, 1, 1, 1, 1],
    rainDropsChars: ['0', '1', 'A', '0', '1', 'A'],
    rainOpeningWave: false,
    lastSpawnTimes: [0, 0, 0, 0, 0, 0],
    currentColumn: 0,
    columns: 6,
    viewWidth: 160,
    fontSize: 16,
    colorCycleSpeed: 1,
    colorCycleEnabled: false,
    horizontalMovement: 0,
    precipitationMode: 'continuous',
    spawnDelay: 1000,
    lineSpacing: 1,
    movementEnabled: false,
    density: 5,
    movementRange: 15,
    densePack: 1,
    trailChars: 4,
    lineVariation: 0,
    columnPhases: [0.1, 0.2, 0.3, 0.4, 0.5, 0.6],
    columnSpeeds: [1, 1, 1, 1, 1, 1],
    updateColor: (c) => colorUpdates.push(c),
    initializeColumns: () => { initCols += 1; },
  };
  const ctx = vm.createContext(sandbox);
  vm.runInContext(code, ctx, { filename: absPath });

  // Sequence toggle & all 3 sequence modes (sequential, orderly, random) + disable
  ctx.toggleSequence(true);
  assert.equal(elements.sequenceControls.style.display, 'block');
  assert.equal(elements.sequentialControls.style.display, 'block');
  assert.equal(sandbox.rainDropsChars[0], 'E');
  assert.equal(sandbox.rainDropsChars[2], 'V');

  ctx.updateCustomSequence('XYZ');
  assert.equal(sandbox.rainDropsChars[0], 'X');

  ctx.updateSequenceMode('orderly');
  assert.equal(elements.sequentialControls.style.display, 'none');
  assert.equal(sandbox.rainDropsChars[0], '0');

  ctx.updateSequenceMode('random');
  ctx.updateTrailLength('3');
  assert.equal(elements.trailLengthValue.textContent, '3');

  ctx.toggleSequence(false);
  assert.equal(elements.sequenceControls.style.display, 'none');
  ctx.updateSequenceCharacters(); // early return when disabled

  // Color cycle & movement & precipitation & density
  ctx.updateColorSpeed('2.5');
  assert.equal(elements.colorSpeedValue.textContent, '2.5');
  ctx.toggleColorCycle(true);
  assert.equal(elements.colorCycleControls.style.display, 'block');
  ctx.toggleColorCycle(false);
  assert.equal(colorUpdates.at(-1), '#00ff00');

  ctx.updateHorizontalMovement('4');
  assert.equal(sandbox.horizontalMovement, 4);
  ctx.updatePrecipitationMode('dense');
  assert.equal(elements.precipitationControls.style.display, 'block');
  assert.equal(elements.denseControls.style.display, 'block');
  ctx.updateSpawnDelay('1500');
  assert.equal(elements.spawnDelayValue.textContent, '1.5s');
  ctx.updateLineSpacing('3');
  ctx.toggleMovement(true);
  assert.equal(elements.movementControls.style.display, 'block');
  ctx.toggleMovement(false);
  assert.equal(sandbox.precipitationMode, 'continuous');
  assert.equal(sandbox.horizontalMovement, 0);

  ctx.updateDensity('8');
  assert.equal(elements.densityValue.textContent, '8');
  assert.ok(ctx.adjustDensity(1, 'dense') >= 3);
  assert.ok(ctx.adjustDensity(10, 'normal') > 0);

  // calculateColumnMovement: 0, coordinated sway (<=5), chaotic drift (>5)
  assert.equal(ctx.calculateColumnMovement(0, 1.0, 0), 0);
  assert.notEqual(ctx.calculateColumnMovement(1, 1.0, 3), 0);
  assert.notEqual(ctx.calculateColumnMovement(2, 1.0, 8), 0);

  // Range, densePack, trailChars, lineVariation
  ctx.updateMovementRange('bad');
  assert.equal(sandbox.movementRange, 15);
  ctx.updateMovementRange('25');
  assert.equal(sandbox.movementRange, 25);
  ctx.updateDensePack('4');
  ctx.updateTrailChars('7');
  ctx.updateLineVariation('30');
  assert.equal(elements.lineVariationValue.textContent, '30%');
  assert.ok(initCols >= 4);

  // Waterfall toggle & intensity=50 reset across non-sequence and all 3 sequence modes
  ctx.toggleWaterfall(true);
  assert.equal(elements.waterfallControls.style.display, 'block');
  assert.equal(sandbox.rainDrops[0], 0);
  ctx.updateWaterfallIntensity('50');
  assert.equal(elements.waterfallIntensityValue.textContent, '50');

  for (const mode of ['random', 'orderly', 'sequential']) {
    sandbox.sequenceEnabled = true;
    sandbox.sequenceMode = mode;
    ctx.toggleWaterfall(true);
    ctx.updateWaterfallIntensity('50');
  }
  ctx.toggleWaterfall(false);
  assert.equal(elements.waterfallControls.style.display, 'none');
});
