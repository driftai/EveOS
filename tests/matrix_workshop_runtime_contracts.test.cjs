'use strict';
// Run the Workshop scripts together in a browser realm with a recording canvas.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const plain = (value) => JSON.parse(JSON.stringify(value));

function runFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

function workshop() {
    const copies = [], ink = [], gradients = [], handlers = {};
    function listen(type, fn) { (handlers[type] ||= []).push(fn); }
    function emit(type, event) { handlers[type]?.forEach(fn => fn(event)); }
    function canvas() {
        const stack = [];
        const pen = {
            beginPath() {}, rect() {}, clip() {}, fillRect() {}, clearRect() {},
            setTransform(...values) { this.transform = values; },
            save() { stack.push({ transform: this.transform, textAlign: this.textAlign, font: this.font }); },
            restore() { Object.assign(this, stack.pop()); },
            drawImage(source, ...rect) { copies.push({ source, rect, transform: this.transform }); },
            createLinearGradient(...axis) {
                gradients.push(axis);
                const stops = [];
                return { axis, stops, addColorStop: (at, color) => stops.push([at, color]) };
            },
            measureText: () => ({ actualBoundingBoxDescent: 3 }),
            fillText(char, x, y) { ink.push({ x, y, align: this.textAlign, font: this.font }); }
        };
        return { style: {}, getContext: () => pen };
    }
    const elements = {
        matrix: canvas(), gridCanvas: canvas(), interactiveParticleCanvas: canvas(),
        gradientPresetSelect: { value: 'cyber' }, minLineChange: { value: '3' },
        maxLineChange: { value: '10' }, lineChangeSlider: { value: '1', style: {} }
    };
    const script = name => 'tools/workshop/matrix-workshop.runtime.' + name + '.js';
    const ctx = vm.createContext({
        innerWidth: 80, innerHeight: 64, devicePixelRatio: 2,
        document: { readyState: 'loading', getElementById: id => elements[id],
            createElement: canvas, addEventListener: listen },
        addEventListener: listen, startAnimation() {}, buildDotGrid() {}
    });
    ctx.window = ctx;
    const load = name => runFile(ctx, script(name));
    ['core', 'appearance', 'resize', 'movement'].forEach(load);
    return { ctx, elements, copies, ink, gradients, load, emit, listen, canvas, evaluate: code => vm.runInContext(code, ctx) };
}

test('workshop spacing scales with density and low-intensity sway groups three columns', () => {
    const { ctx, evaluate } = workshop();
    evaluate('density = 10; columnPhases = [0, Math.PI / 2, Math.PI, 0]');
    assert.equal(ctx.adjustDensity(4, 'continuous'), 8);
    assert.equal(ctx.adjustDensity(4, 'dense'), 24);
    evaluate('density = 1');
    assert.equal(ctx.adjustDensity(1, 'dense'), 3);
    assert.equal(ctx.calculateColumnMovement(1, 0, 0), 0);
    assert.deepEqual([0, 1, 2, 3].map(i => ctx.calculateColumnMovement(i, 0, 5)), [0, 0, 0, 15]);
    assert.equal(ctx.calculateColumnMovement(1, 0, 10), 15);
});

test('workshop preset gradients span CSS pixels and interval bounds update the live rate', () => {
    const { ctx, elements, evaluate } = workshop();
    const pen = elements.matrix.getContext('2d');
    ctx.toggleGradient(true);
    assert.deepEqual(pen.fillStyle.axis, [0, 0, 80, 64]);
    assert.deepEqual(pen.fillStyle.stops, [[0, '#ff00ff'], [0.5, '#00ffff'], [1, '#ff4500']]);
    ctx.updateGradientPreset('custom');
    assert.deepEqual(pen.fillStyle.stops, [[0, '#0f0'], [0.5, '#00ff88'], [1, '#0f0']]);
    ctx.toggleGradient(false);
    assert.deepEqual(ctx.createGradient(pen).stops, [[0, '#0f0'], [1, '#0f0']]);
    const slider = elements.lineChangeSlider;
    ctx.updateLineChangeRange();
    assert.deepEqual([slider.min, slider.max, slider.style.width, slider.value, evaluate('lineChangeRate')],
        [3, 10, '210px', 3, 3]);
    slider.value = '15';
    ctx.updateLineChangeRange();
    assert.deepEqual([slider.value, evaluate('lineChangeRate')], [10, 10]);
    // Number controls can be typed past their HTML constraints.
    const range = (min, max, rate) => {
        assert.deepEqual(plain(evaluate('[minLineChange, maxLineChange, lineChangeRate]')), [min, max, rate]);
        assert.deepEqual([Number(elements.minLineChange.value), Number(elements.maxLineChange.value),
            Number(slider.min), Number(slider.max), Number(slider.value)], [min, max, min, max, rate]);
    };
    elements.minLineChange.value = '12';
    elements.maxLineChange.value = '4';
    ctx.updateLineChangeRange();
    range(12, 12, 12);
    elements.minLineChange.value = '2';
    elements.maxLineChange.value = '5';
    ctx.updateLineChangeRange();
    range(2, 5, 5);
    elements.minLineChange.value = '';
    elements.maxLineChange.value = '-2';
    ctx.updateLineChangeRange();
    range(2, 2, 2);
    ctx.updateLineChangeRate('');
    range(2, 2, 2);
    elements.minLineChange.value = '0';
    elements.maxLineChange.value = '4';
    ctx.updateLineChangeRange();
    range(1, 4, 2);
    ctx.updateLineChangeRate('999');
    range(1, 4, 4);
});

test('appearance changes keep the actual picker, widgets and gradient in agreement', () => {
    const { ctx, elements, evaluate } = workshop();
    let datapackColor;
    Object.assign(elements, {
        colorPicker: { value: '' }, toggleToolbar: { style: {} }, bouncyPhoneFrame: { style: {} }
    });
    ctx.EveMatrixDatapackPhone = { syncColor: color => { datapackColor = color; } };
    ctx.document.querySelector = () => null;
    ctx.document.querySelectorAll = () => [];
    elements.gradientPresetSelect.value = 'custom';
    ctx.toggleGradient(true);
    const checkColor = (expected, contrast) => {
        assert.equal(evaluate('color'), expected);
        assert.equal(elements.colorPicker.value, expected);
        assert.equal(elements.toggleToolbar.style.backgroundColor, expected);
        assert.equal(elements.toggleToolbar.style.color, contrast);
        assert.equal(elements.bouncyPhoneFrame.style.borderColor, expected);
        assert.equal(datapackColor, expected);
        assert.deepEqual(plain(evaluate('gradientColors')), [expected, '#00ff88', expected]);
        assert.equal(elements.matrix.getContext('2d').fillStyle.stops[0][1], expected);
    };
    ctx.updateTheme('matrix');
    checkColor('#00ff00', 'black');
    evaluate('Math.random = () => 0');
    ctx.randomizeColor();
    checkColor('#000000', 'white');
    ctx.updateColor('#AbC');
    checkColor('#aabbcc', 'black');
    assert.equal(ctx.getContrastColor('#fff'), 'black');
    ctx.updateColor('invalid');
    checkColor('#aabbcc', 'black');
    elements.gradientPresetSelect.value = 'neon';
    ctx.updateGradientPreset('neon');
    const previous = plain(evaluate('gradientColors'));
    ctx.updateTheme('cyberpunk');
    assert.deepEqual(plain(evaluate('gradientColors')), previous, 'fixed preset remains independent');
    assert.equal(elements.colorPicker.value, '#ff00ff');
    assert.equal(elements.bouncyPhoneFrame.style.borderColor, '#ff00ff');
});

test('rain color cycling retains saturated hues and updates the actual appearance owner', () => {
    const { ctx, elements, load, evaluate } = workshop();
    Object.assign(elements, {
        colorPicker: { value: '' }, toggleToolbar: { style: {} },
        bouncyPhoneFrame: { style: {} }, colorCycleControls: { style: {} }
    });
    ctx.document.querySelector = () => null;
    ctx.document.querySelectorAll = () => [];
    ctx.animateBouncyDots = () => {};
    load('rain');
    elements.gradientPresetSelect.value = 'custom';
    ctx.toggleGradient(true);
    ctx.toggleColorCycle(true);
    const checkColor = expected => {
        assert.equal(evaluate('color'), expected);
        assert.equal(elements.colorPicker.value, expected);
        assert.equal(elements.bouncyPhoneFrame.style.borderColor, expected);
        assert.deepEqual(plain(evaluate('gradientColors')), [expected, '#00ff88', expected]);
    };
    evaluate('Math.random = () => 0; lastColorChange = 0');
    ctx.draw();
    checkColor('#ff0000');
    evaluate('Math.random = () => 0.5; lastColorChange = 0');
    ctx.draw();
    checkColor('#00ffff');
    assert.equal(elements.toggleToolbar.style.color, 'black');
    evaluate('Math.random = () => 0.75; lastColorChange = Date.now()');
    ctx.draw();
    checkColor('#00ffff'); // no change before the next interval
    ctx.toggleColorCycle(false);
    checkColor('#00ff00');
    assert.equal(elements.colorCycleControls.style.display, 'none');
});

test('workshop resize crops native pixels, preserves heads and seeds centered rain only below the old view', () => {
    const { ctx, elements, copies, ink, evaluate } = workshop();
    evaluate("rainOpeningWave = false; rainDrops[0] = 3; selectedChars.add('M'); columnSpeeds[0] = 2");
    Object.assign(ctx, { innerWidth: 49, innerHeight: 128, devicePixelRatio: 1.5 });
    ctx.resizeCanvases();
    for (const canvas of [elements.matrix, elements.gridCanvas, elements.interactiveParticleCanvas]) {
        assert.deepEqual([canvas.width, canvas.height, canvas.style.width, canvas.style.height], [74, 192, '49px', '128px']);
        assert.deepEqual(canvas.getContext('2d').transform, [1.5, 0, 0, 1.5, 0, 0]);
    }
    assert.equal(copies.length, 2);
    assert.equal(copies[0].source, elements.matrix);
    assert.deepEqual([copies[1].source.width, copies[1].source.height], [160, 128]);
    assert.deepEqual(copies[1].rect, [0, 0, 98, 128, 0, 0, 74, 96]);
    assert.deepEqual(copies[1].transform, [1, 0, 0, 1, 0, 0]);
    assert.deepEqual(plain(evaluate('[rainDrops[0], rainDrops.length, columnSpeeds[0], columnSpeeds.length]')), [3, 4, 2, 4]);
    assert.ok(ink.length && ink.every(glyph => glyph.align === 'center' && glyph.y > 64 && glyph.y < 128));
    assert.ok(ink.some(glyph => glyph.x === 8 && glyph.y === 124.75));
    ctx.resizeCanvases();
    assert.equal(copies.length, 2, 'an unchanged buffer needs no snapshot');
});

test('workshop allocates a trail gradient only when a resize adds rain columns', () => {
    const { ctx, gradients } = workshop();
    ctx.toggleGradient(true);
    gradients.length = 0;
    for (const width of [80, 63, 64]) {
        ctx.innerWidth = width;
        ctx.resizeCanvases();
        assert.deepEqual(gradients, [], 'unchanged or fewer columns need no new trail paint');
    }
    ctx.innerWidth = 65;
    ctx.resizeCanvases();
    assert.deepEqual(gradients, [[0, 0, 65, 64]]);
});

test('workshop density resets spacing and a wider viewport seeds only new trails', () => {
    const { ctx, elements, evaluate, ink } = workshop();
    const controls = { style: {}, setAttribute(key, value) { this[key] = value; } };
    Object.assign(elements, {
        customCharSetControls: { style: {} }, customCharInput: { value: 'M' }, densityValue: {},
        characterGrid: { appendChild() {} }, characterChangeIntervalControls: controls
    });
    ctx.updateCharacterSet('custom');
    assert.equal(controls['aria-disabled'], 'true');
    assert.ok(elements.lineChangeSlider.disabled);
    assert.deepEqual(plain(evaluate('rainDropsChars')), Array(5).fill('M'));
    ctx.updateDensity('1');
    assert.deepEqual(plain(evaluate('columnGaps')), Array(5).fill(17));
    ctx.updateCharacterSet('binary');
    assert.equal(controls['aria-disabled'], 'false');
    assert.equal(elements.lineChangeSlider.disabled, false);
    assert.equal(elements.customCharSetControls.style.display, 'none');
    evaluate('Math.random = () => 42.5 / 64');
    ctx.innerWidth = 119;
    ctx.resizeCanvases();
    assert.deepEqual(plain(evaluate('rainDrops.slice(0, 5)')), [1, 1, 1, 1, 1]);
    assert.deepEqual(ink.map(({ x, y }) => [x, y]), [[93.5, 17], [93.5, 0], [110.5, 17], [110.5, 0]]);
});

test('character controls retain one selection and expose their actual disabled state', () => {
    const { ctx, elements, evaluate } = workshop();
    const grid = {
        children: [],
        set innerHTML(value) { this.children = []; },
        appendChild(box) { this.children.push(box); }
    };
    const controls = { style: {}, setAttribute(key, value) { this[key] = value; } };
    Object.assign(elements, {
        characterGrid: grid, characterChangeIntervalControls: controls,
        customCharSetControls: { style: {} }, customCharInput: { value: 'XY' }
    });
    const click = { preventDefault() {}, stopPropagation() {} };
    ctx.updateCharacterSet('custom');
    assert.equal(grid.children.length, 2);
    grid.children[0].onclick(click);
    assert.deepEqual(plain(evaluate('Array.from(selectedChars)')), ['Y']);
    assert.equal(controls['aria-disabled'], 'true');
    assert.ok(elements.lineChangeSlider.disabled);
    assert.ok(elements.minLineChange.disabled);
    assert.ok(elements.maxLineChange.disabled);
    grid.children[1].onclick(click);
    assert.deepEqual(plain(evaluate('Array.from(selectedChars)')), ['Y']);
    ctx.selectAllCharacters();
    assert.deepEqual(plain(evaluate('Array.from(selectedChars)')), ['X', 'Y']);
    assert.equal(controls['aria-disabled'], 'false');
    assert.equal(elements.lineChangeSlider.disabled, false);
    ctx.deselectAllCharacters();
    assert.deepEqual(plain(evaluate('Array.from(selectedChars)')), ['X']);
    ctx.updateCustomCharSet('Z');
    assert.equal(ctx.getRandomSelectedChar(), 'Z');
    assert.equal(controls['aria-disabled'], 'true');
    ctx.updateCustomCharSet('');
    assert.equal(evaluate('alphabet'), 'Z');
});

test('density changes rebuild the right number of columns at a partial-cell boundary', () => {
    const { ctx, elements, evaluate } = workshop();
    elements.densityValue = {};
    ctx.innerWidth = 81;
    ctx.resizeCanvases();
    assert.equal(evaluate('rainDrops.length'), 6);
    ctx.updateDensity('1');
    assert.equal(evaluate('rainDrops.length'), 5);
    assert.equal(evaluate('columnGaps.length'), 5);
});

test('the bridge glyph fits between the previous glyph and the measured terminal edge', () => {
    const { ctx, elements, ink } = workshop();
    const pen = elements.matrix.getContext('2d');
    pen.font = '16px monospace';
    pen.measureText = () => {
        const scale = parseFloat(pen.font) / 16;
        return { actualBoundingBoxAscent: 11 * scale, actualBoundingBoxDescent: 3 * scale };
    };
    ctx.drawRainTerminalTransition('M', 8, 59, 16);
    assert.equal(ink.length, 2);
    const [bridge, terminal] = ink;
    const scale = parseFloat(bridge.font) / 16;
    // Leave at least half a pixel of clearance above and below the smaller glyph.
    assert.ok(bridge.y - 11 * scale >= 59 - 16 + 3 + 0.5);
    assert.ok(bridge.y + 3 * scale <= terminal.y - 11 - 0.5);
    assert.equal(terminal.y, 60.75);
    assert.equal(terminal.font, '16px monospace');
});

test('opening rain waits for the last column to land and keeps the advanced heads', () => {
    const { ctx, load, evaluate } = workshop();
    ctx.animateBouncyDots = () => {};
    load('rain');
    evaluate('rainDrops = [4, 3]; rainDropsChars = ["M", "M"]');
    ctx.draw();
    assert.equal(evaluate('rainOpeningWave'), true);
    ctx.draw();
    assert.equal(evaluate('rainOpeningWave'), false);
    assert.deepEqual(plain(evaluate('rainDrops')), [6, 5]);
});

test('dot grid rebuilds in CSS pixels and phone dragging is bounded and stops on release', () => {
    const { ctx, elements, load, listen, canvas, emit, evaluate } = workshop();
    const phone = { style: {}, offsetLeft: 4, offsetTop: 6, offsetWidth: 30, offsetHeight: 20 };
    Object.assign(elements, {
        bouncyDotsCanvas: canvas(), bouncyPhoneWidget: phone,
        'bouncy-screen': { addEventListener() {} }, phoneDragBar: { addEventListener: listen }
    });
    load('bouncy');
    assert.equal(evaluate('dotGrid.length'), 4);
    ctx.innerWidth = 40;
    ctx.resizeCanvases();
    assert.deepEqual(plain(evaluate('dotGrid.map(dot => [dot.homeX, dot.homeY])')), [[20, 12], [20, 52]]);
    const move = (clientX, clientY) => emit('mousemove', { clientX, clientY, preventDefault() {} });
    move(12, 12);
    assert.equal(phone.style.left, undefined);
    emit('mousedown', { clientX: 6, clientY: 8 });
    move(50, -2);
    assert.deepEqual([phone.style.left, phone.style.top], ['10px', '0px']);
    emit('mouseup');
    move(0, 50);
    assert.deepEqual([phone.style.left, phone.style.top], ['10px', '0px']);
});

test('settings open the first section on load and collapse it when another opens', () => {
    const { ctx, elements, load, emit } = workshop();
    function section() {
        const classes = new Set();
        const content = { classList: {
            add: key => classes.add(key), remove: key => classes.delete(key), contains: key => classes.has(key),
            toggle: key => classes.has(key) ? classes.delete(key) : classes.add(key)
        } };
        const arrow = {};
        content.parentElement = {
            content, arrow, querySelector: selector => selector === '.section-content' ? content : arrow
        };
        return content.parentElement;
    }
    const first = section(), second = section();
    Object.assign(elements, {
        other: second, toggleToolbar: { style: {} }, customCharSetControls: { style: {} },
        characterGrid: { appendChild() {} }, characterChangeIntervalControls: { style: {}, setAttribute() {} }
    });
    ctx.document.querySelector = () => first;
    ctx.document.querySelectorAll = selector => selector === '.section-content' ? [first.content, second.content] : [second];
    load('controls');
    emit('DOMContentLoaded');
    assert.ok(first.content.classList.contains('visible'));
    assert.equal(second.arrow.textContent, '▶');
    ctx.toggleSection('other');
    assert.ok(!first.content.classList.contains('visible'));
    assert.ok(second.content.classList.contains('visible'));
    assert.deepEqual([first.arrow.textContent, second.arrow.textContent], ['▶', '▼']);
});


test('settings restore the saved custom color, selected characters and coherent live controls', () => {
    const { ctx, elements, load, evaluate } = workshop();
    const alerts = [];
    function element() {
        return { value: '', style: {}, children: [],
            classList: { add() {}, remove() {} },
            setAttribute(key, value) { this[key] = value; },
            appendChild(child) { this.children.push(child); }
        };
    }
    ctx.document.getElementById = id => elements[id] ||= element();
    ctx.document.querySelector = () => null; ctx.document.querySelectorAll = () => [];
    ctx.document.createElement = element;
    ctx.bouncyDotsEnabled = false; ctx.bouncyDotsMode = 'bounce';
    ctx.bouncyDotsCanvas = element(); ctx.bouncyPhoneWidget = element();
    ctx.alert = message => alerts.push(message);
    ctx.console = { log() {}, error() {} };
    load('settings');
    ctx.applySettings({
        color: '#123456', themeType: 'matrix', alphabet: 'ABC',
        charSetType: 'custom', customCharacters: 'ABC', selectedChars: ['B'],
        gradientMode: true, gradientPreset: 'custom',
        gradientColors: ['#123456', '#00ff88', '#123456'], speed: 50,
        fontSize: 16, lineChangeRate: 2, minLineChange: 1, maxLineChange: 4
    });
    assert.deepEqual(alerts, [], 'settings must finish without an error dialog');
    assert.equal(evaluate('color'), '#123456', 'saved color must win over the preset label');
    assert.deepEqual([elements.colorPicker.value, elements.toggleToolbar.style.backgroundColor], ['#123456', '#123456']);
    assert.deepEqual(plain(evaluate('gradientColors')), ['#123456', '#00ff88', '#123456']);
    assert.equal(evaluate('alphabet'), 'ABC');
    assert.deepEqual(plain(evaluate('Array.from(selectedChars)')), ['B']);
    assert.ok(plain(evaluate('rainDropsChars')).every(char => char === 'B'));
    assert.deepEqual([elements.characterChangeIntervalControls['aria-disabled'], elements.lineChangeSlider.disabled], ['true', true]);
    let exported;
    ctx.Blob = function(parts) { exported = JSON.parse(parts[0]); };
    ctx.URL = { createObjectURL: () => 'blob:test', revokeObjectURL() {} };
    ctx.document.body = { appendChild() {}, removeChild() {} };
    ctx.document.createElement = () => ({ ...element(), click() {} });
    ctx.saveSettings();
    assert.deepEqual(alerts, [], 'export must complete without errors');
    assert.deepEqual([exported.color, exported.selectedChars], ['#123456', ['B']]);
    assert.deepEqual(exported.gradientColors, ['#123456', '#00ff88', '#123456']);
    // Older files saved HSL directly; valid subset survives, stale characters are discarded.
    ctx.applySettings({
        color: 'hsl(180, 100%, 50%)', themeType: 'matrix', alphabet: 'PQ',
        charSetType: 'custom', selectedChars: ['Q', '!'], gradientMode: true,
        gradientPreset: 'custom'
    });
    assert.deepEqual(alerts, []);
    assert.deepEqual([evaluate('color'), elements.colorPicker.value], ['#00ffff', '#00ffff']);
    assert.deepEqual(plain(evaluate('[alphabet, Array.from(selectedChars)]')), ['PQ', ['Q']]);
    assert.deepEqual(plain(evaluate('gradientColors')), ['#00ffff', '#00ff88', '#00ffff']);
    // A legacy file with no saved color uses its preset, but cannot restore an empty selection.
    ctx.applySettings({ themeType: 'monochrome', charSetType: 'binary', selectedChars: ['!'] });
    assert.deepEqual(alerts, []);
    assert.deepEqual(plain(evaluate('[color, Array.from(selectedChars)]')), ['#ffffff', ['0', '1']]);
    assert.equal(elements.lineChangeSlider.disabled, false);
});
