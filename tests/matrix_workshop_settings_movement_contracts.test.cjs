const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const WS = 'tools/workshop';

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

function makeFakeElement(id = '') {
    const classes = new Set();
    const listeners = {};
    const el = {
        id,
        value: '',
        checked: false,
        textContent: '',
        innerHTML: '',
        href: '',
        download: '',
        type: '',
        accept: '',
        src: '',
        style: { display: '', left: '20px', top: '20px', backgroundImage: '' },
        children: [],
        parentElement: null,
        classList: {
            add: (c) => classes.add(c),
            remove: (c) => classes.delete(c),
            contains: (c) => classes.has(c),
            toggle: (c, force) => {
                const next = force === undefined ? !classes.has(c) : !!force;
                if (next) classes.add(c); else classes.delete(c);
                return next;
            },
        },
        addEventListener: (t, fn) => { (listeners[t] = listeners[t] || []).push(fn); },
        listeners,
        appendChild(child) { child.parentElement = this; this.children.push(child); return child; },
        removeChild(child) { this.children = this.children.filter((c) => c !== child); return child; },
        querySelector: (sel) => {
            if (sel === '.section-content') return el._content || null;
            if (sel === '.section-arrow') return el._arrow || null;
            return null;
        },
        click() { this._clicked = (this._clicked || 0) + 1; },
    };
    return el;
}

test('Matrix Workshop settings, controls, movement, and slideshow runtime modules manage state cleanly', () => {
    const elements = new Map();
    const getEl = (id) => {
        if (!elements.has(id)) elements.set(id, makeFakeElement(id));
        return elements.get(id);
    };
    const sec1 = makeFakeElement('sec1');
    sec1._content = makeFakeElement('sec1-content');
    sec1._content.parentElement = sec1;
    sec1._arrow = makeFakeElement('sec1-arrow');
    const sec2 = makeFakeElement('sec2');
    sec2._content = makeFakeElement('sec2-content');
    sec2._content.parentElement = sec2;
    sec2._arrow = makeFakeElement('sec2-arrow');
    elements.set('sec1', sec1);
    elements.set('sec2', sec2);

    const createdAnchors = [];
    const alerts = [];
    const intervals = [];
    let columnsInitialized = 0;
    let datapackApplied = null;
    let bgLock = false;
    let revokedUrl = '';
    const windowListeners = {};

    const ctx = vm.createContext({
        window: {
            EveMatrixDatapackPhone: {
                exportSettings: () => ({ open: true }),
                applySettings: (s) => { datapackApplied = s; },
                toggle: () => {},
            },
            EveMatrixWindowMode: {
                getBackgroundLockPreference: () => bgLock,
                setBackgroundLock: (v) => { bgLock = v; },
            },
            addEventListener: (t, fn) => { (windowListeners[t] = windowListeners[t] || []).push(fn); },
        },
        document: {
            body: makeFakeElement('body'),
            addEventListener: () => {},
            getElementById: getEl,
            createElement: (tag) => {
                const node = makeFakeElement(tag);
                if (tag === 'a') createdAnchors.push(node);
                return node;
            },
            querySelector: (sel) => (sel === '.section' ? sec1 : null),
            querySelectorAll: (sel) => {
                if (sel === '.section') return [sec1, sec2];
                if (sel === '.section-content') return [sec1._content, sec2._content];
                if (sel === '.sl-thumb') return getEl('slThumbs').children;
                return [];
            },
        },
        Blob: function FakeBlob(parts) { this.parts = parts; },
        URL: {
            createObjectURL: (b) => `blob:${b.parts[0].length}`,
            revokeObjectURL: (u) => { revokedUrl = u; },
        },
        alert: (m) => alerts.push(m),
        console: { log() {}, warn() {}, error() {} },
        Date,
        Set,
        setInterval: (fn) => { intervals.push(fn); return intervals.length; },
        clearInterval: () => {},
        // Shared workshop runtime globals expected across split runtime scripts
        katakana: 'アイウ',
        latin: 'ABC',
        nums: '012',
        color: '#0f0',
        speed: 50,
        fontSize: 16,
        fadeSpeed: 0.05,
        lineChangeRate: 1,
        minLineChange: 1,
        maxLineChange: 4,
        alphabet: 'ABC012',
        selectedChars: new Set(['A', 'B', 'C']),
        gradientMode: false,
        glowEnabled: false,
        gridEnabled: false,
        particlesEnabled: false,
        lightingEnabled: false,
        interactiveParticlesEnabled: false,
        bouncyDotsEnabled: false,
        bouncyDotsMode: 'bounce',
        bouncyPhoneWidget: makeFakeElement('bouncyPhoneWidget'),
        interactiveParticleCanvas: makeFakeElement('interactiveParticleCanvas'),
        gridCanvas: makeFakeElement('gridCanvas'),
        bouncyDotsCanvas: makeFakeElement('bouncyDotsCanvas'),
        gradientColors: null,
        gridColor: '#00ff00',
        gridOpacity: 0.15,
        particleColor: '#00ff00',
        lightingColor: '#00ff00',
        sequenceEnabled: false,
        sequenceMode: 'random',
        customSequence: '',
        trailLength: 3,
        colorCycleSpeed: 2,
        colorCycleEnabled: false,
        currentSequenceIndex: 0,
        movementEnabled: false,
        horizontalMovement: 0,
        precipitationMode: 'continuous',
        spawnDelay: 500,
        lineSpacing: 4,
        density: 5,
        movementRange: 15,
        densePack: 3,
        trailChars: 3,
        lineVariation: 30,
        waterfallEnabled: false,
        viewWidth: 640,
        rainBufferHeight: 480,
        columns: 40,
        baseVerticalSpeed: 1,
        rainDrops: [1, 1, 1, 1],
        rainDropsChars: ['A', 'B', 'C', 'A'],
        rainOpeningWave: false,
        lastSpawnTimes: [0, 0, 0, 0],
        currentColumn: 0,
        columnVelocities: [1, 1, 1, 1],
        columnGaps: [16, 16, 16, 16],
        ctx: { clearRect() {} },
        getRandomSelectedChar: () => 'A',
        updateColor(value) { ctx.color = value; getEl('colorPicker').value = value; return true; },
        updateSpeed() {},
        updateFontSize() {},
        updateFadeSpeed() {},
        updateLineChangeRate() {},
        updateLineChangeRange() {},
        updateCharacterSelector() {},
        closeCharacterSelector() {},
        updateCharacterChangeIntervalState() {},
        updateCharacterSet() {},
        updateMenuButtonColor() {},
        updateTheme() {},
        updateGradientPreset() {},
        toggleGradient() {},
        toggleGlow() {},
        toggleGrid() {},
        toggleParticles() {},
        toggleLighting() {},
        toggleInteractiveParticles() {},
        toggleBouncyDots() {},
        updateBouncyDotsMode() {},
        initializeColumns: () => { columnsInitialized += 1; },
    });

    loadFile(ctx, `${WS}/matrix-workshop.runtime.movement.js`);
    loadFile(ctx, `${WS}/matrix-workshop.runtime.controls.js`);
    loadFile(ctx, `${WS}/matrix-workshop.runtime.settings.js`);
    loadFile(ctx, `${WS}/matrix-workshop.runtime.slideshow.js`);

    // Settings save & apply
    ctx.saveSettings();
    assert.equal(createdAnchors.length, 1);
    assert.equal(createdAnchors[0].download, 'matrix-settings.json');
    assert.match(revokedUrl, /^blob:/);

    ctx.applySettings({
        color: '#00ffff',
        speed: 75,
        fontSize: 20,
        selectedChars: ['X', 'Y'],
        gradientMode: true,
        bouncyDotsPhonePosition: { x: '40px', y: '60px' },
        datapackPhone: { open: false },
        backgroundLockEnabled: true,
    });
    assert.deepEqual(alerts, [], 'settings must complete without silently catching an error');
    assert.equal(ctx.color, '#00ffff');
    assert.equal(ctx.speed, 75);
    assert.equal(ctx.gradientMode, true);
    assert.equal(ctx.bouncyPhoneWidget.style.left, '40px');
    assert.deepEqual(datapackApplied, { open: false });
    assert.equal(bgLock, true);

    // Controls: resetToDefaults + toggleSection accordion exclusivity
    ctx.resetToDefaults();
    assert.equal(ctx.color, '#0f0');
    assert.equal(ctx.gradientMode, false);
    assert.equal(bgLock, false);
    assert.ok(columnsInitialized >= 1);
    assert.deepEqual(alerts, [], 'settings and reset must finish without errors');

    // applySettings leaves sec1 open; toggling sec2 closes sec1 and opens sec2; toggling sec1 re-opens sec1
    assert.equal(sec1._content.classList.contains('visible'), true);
    ctx.toggleSection('sec2');
    assert.equal(sec1._content.classList.contains('visible'), false);
    assert.equal(sec1._arrow.textContent, '▶');
    assert.equal(sec2._content.classList.contains('visible'), true);
    assert.equal(sec2._arrow.textContent, '▼');
    ctx.toggleSection('sec1');
    assert.equal(sec1._content.classList.contains('visible'), true);
    assert.equal(sec2._content.classList.contains('visible'), false);

    // Movement & sequence modes
    getEl('sequenceModeSelect').value = 'orderly';
    ctx.toggleSequence(true);
    assert.equal(ctx.sequenceEnabled, true);
    ctx.updateSequenceMode('sequential');
    ctx.updateCustomSequence('EVE');
    assert.equal(ctx.rainDropsChars[0], 'E');
    ctx.updateTrailLength(2);
    ctx.toggleColorCycle(true);
    ctx.toggleColorCycle(false);
    assert.equal(ctx.color, '#00ff00');
    assert.equal(getEl('colorPicker').value, '#00ff00');
    ctx.toggleMovement(true);
    ctx.updateHorizontalMovement(8);
    ctx.updatePrecipitationMode('dense');
    assert.equal(getEl('denseControls').style.display, 'block');
    ctx.updateSpawnDelay(800);
    assert.equal(getEl('spawnDelayValue').textContent, '0.8s');
    ctx.updateLineSpacing(6);
    ctx.updateDensity(8);
    ctx.toggleMovement(false);
    assert.equal(ctx.precipitationMode, 'continuous');

    // Slideshow counter, thumbnails, wrap-around, start/stop
    vm.runInContext(`
        slideshowEnabled = true;
        slideshowImages = ['data:1', 'data:2'];
        slideshowThumbnails = ['thumb:1', 'thumb:2'];
    `, ctx);
    ctx.buildSlideshowThumbs();
    ctx.showSlide(0);
    assert.equal(getEl('slCounter').textContent, '1/2');
    ctx.showSlide(-1);
    assert.equal(getEl('slCounter').textContent, '2/2');
    ctx.startSlideshow();
    assert.equal(getEl('slPlayPause').textContent, '⏸');
    intervals.at(-1)();
    assert.equal(getEl('slCounter').textContent, '1/2');
    ctx.stopSlideshow();
    assert.equal(getEl('slPlayPause').textContent, '▶');
});
