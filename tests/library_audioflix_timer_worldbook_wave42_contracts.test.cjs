'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function runVm(relPath, sandbox) {
  const full = path.join(ROOT, relPath);
  const code = fs.readFileSync(full, 'utf8');
  sandbox.globalThis = sandbox;
  sandbox.window = sandbox;
  sandbox.console = { log() {}, warn() {}, error() {} };
  vm.createContext(sandbox);
  vm.runInContext(code, sandbox, { filename: full });
  return sandbox;
}

function mkDomNode(tag = 'div', opts = {}) {
  const attrs = { ...(opts.attrs || {}) };
  const listeners = {};
  const classes = new Set((opts.className || '').split(/\s+/).filter(Boolean));
  const node = {
    tagName: tag.toUpperCase(), id: opts.id || '', value: opts.value ?? '', type: opts.type || '',
    checked: !!opts.checked, disabled: !!opts.disabled, hidden: !!opts.hidden,
    textContent: opts.textContent || '', innerText: opts.innerText || '', innerHTML: '',
    style: {}, dataset: { ...(opts.dataset || {}) }, children: [], parentNode: null,
    selectionStart: opts.selectionStart, selectionEnd: opts.selectionEnd,
    get className() { return [...classes].join(' '); },
    set className(v) { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); },
    classList: {
      add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c),
      toggle: (c, f) => (f === undefined ? (classes.has(c) ? classes.delete(c) : classes.add(c)) : (f ? classes.add(c) : classes.delete(c))),
    },
    getAttribute: (k) => (k in attrs ? attrs[k] : null),
    setAttribute: (k, v) => { attrs[k] = String(v); },
    addEventListener: (e, fn) => { (listeners[e] ||= []).push(fn); },
    dispatchEvent: (e) => { (listeners[e.type] || []).forEach((fn) => fn(e)); return true; },
    emit: (type, ev = {}) => { (listeners[type] || []).forEach((fn) => fn({ type, target: node, preventDefault() {}, stopPropagation() {}, ...ev })); },
    click: () => { node.onclick?.({ target: node, preventDefault() {}, stopPropagation() {} }); node.emit('click'); },
    focus: () => { node._focused = true; },
    blur: () => { node.onblur?.(); },
    select: () => { node._selected = true; },
    scrollIntoView: () => {},
    getBoundingClientRect: () => ({ left: 20, top: 10, bottom: 40, width: 150, height: 30 }),
    setRangeText: (rep, s, e) => { node.value = node.value.slice(0, s) + rep + node.value.slice(e); node.selectionStart = node.selectionEnd = s + rep.length; },
    append: (...items) => { items.forEach((c) => { if (c && typeof c === 'object') { c.parentNode = node; node.children.push(c); } }); },
    appendChild: (c) => { node.append(c); return c; },
    replaceChildren: (...items) => { node.children = []; node.append(...items); },
    remove: () => { node._removed = true; if (node.parentNode) node.parentNode.children = node.parentNode.children.filter((c) => c !== node); },
    matches: (sel) => String(sel).split(',').some((s) => {
      const t = s.trim();
      if (t.startsWith('.')) return classes.has(t.slice(1));
      if (t.startsWith('#')) return node.id === t.slice(1);
      if (t.startsWith('[')) { const m = t.match(/^\[([^=\]]+)(?:="([^"]*)")?\]$/); return m ? (m[2] === undefined ? (m[1] in attrs || m[1].replace(/^data-/, '').replace(/-([a-z])/g, (_, c) => c.toUpperCase()) in node.dataset) : attrs[m[1]] === m[2]) : false; }
      return t.toUpperCase() === node.tagName;
    }),
    closest: (sel) => { let cur = node; while (cur) { if (cur.matches?.(sel)) return cur; cur = cur.parentNode; } return null; },
    querySelectorAll: (sel) => { const out = []; const w = (n) => { for (const c of n.children) { if (c.matches(sel)) out.push(c); w(c); } }; w(node); return out; },
    querySelector: (sel) => node.querySelectorAll(sel)[0] || null,
  };
  return node;
}

test('Library panels.backups and lba-utils.sources behavioral contracts', async () => {
  const body = mkDomNode('body');
  const toasts = [];
  let reloaded = 0, confirmVal = true, restoreOk = true;
  const bSb = {
    Date,
    location: { reload: () => { reloaded += 1; } },
    document: { body, createElement: (t) => mkDomNode(t) },
    showToast: (m, t) => toasts.push(`${t}:${m}`),
    showConfirm: async () => confirmVal,
  };
  runVm('js/modules/features/library/library-ui.panels.backups.js', bSb);
  let backups = [];
  const helpers = bSb.EveLibrary.UIModules.createPanelBackupHelpers({
    Storage: { getBackups: () => backups, restoreBackup: () => restoreOk },
  });
  helpers.openLightbox('');
  assert.equal(body.children.length, 0);
  helpers.openLightbox('https://cdn.example/c.png');
  assert.equal(body.children.length, 1);
  body.children[0].click();
  assert.equal(body.children.length, 0);

  helpers.showBackups();
  assert.match(toasts.at(-1), /warning:No local backups/);
  backups = [{ timestamp: 1700000000000 }, { timestamp: 1700000050000 }];
  helpers.showBackups();
  const overlay = body.children[0];
  assert.ok(overlay);
  const buttons = overlay.querySelectorAll('button');
  assert.equal(buttons.length, 3);
  confirmVal = false;
  assert.equal(await helpers.restoreBackup(0), false);
  confirmVal = true; restoreOk = false;
  assert.equal(await helpers.restoreBackup(0), false);
  assert.match(toasts.at(-1), /error:Failed/);
  restoreOk = true;
  assert.equal(await helpers.restoreBackup(1), true);
  assert.equal(reloaded, 1);
  buttons.at(-1).click();
  assert.equal(body.children.length, 0);

  // lba-utils.sources.js
  const sSb = {
    normalizeUrl: (u) => (u ? `https://${u.replace(/^https?:\/\//, '')}` : ''),
    EveLibrary: {
      Ratings: {
        createEmptySourceSignals: () => ({ anilist: { status: '' } }),
        normalizeSourceStatus: (s) => (s === 'RELEASING' ? 'ongoing' : ''),
        sourceNameToProvider: (n) => (n === 'AniList' ? 'anilist' : ''),
        normalizeProviderScore: (_p, sc) => (typeof sc === 'number' ? sc : null),
        extractSourceSignalsFromSources: () => ({ anilist: { status: 'completed' } }),
        mergeSourceSignals: (_a, b) => b,
      },
    },
  };
  runVm('js/modules/features/library/library-bulk-auto-components/lba-utils.sources.js', sSb);
  const srcApi = sSb.EveLibrary.BulkAutoModules.createSourceUtils({
    uniqStrings: (arr) => [...new Set((arr || []).filter(Boolean))],
    splitPeopleNames: (s) => String(s || '').split(',').map((x) => x.trim()).filter(Boolean),
    normalizeLanguageFromCountryCode: (c) => (c === 'JP' ? 'Japanese' : ''),
    isPlaceholderImageUrl: (u) => u.includes('placeholder'),
    emptyApiRatings: () => ({}),
  });
  assert.equal(srcApi.mapSourceStatusToLibraryStatus('completed', []), 'Completed');
  assert.equal(srcApi.mapSourceStatusToLibraryStatus('cancelled', []), 'Dropped');
  assert.equal(srcApi.mapSourceStatusToLibraryStatus('ongoing', ['films']), 'Watching');
  assert.equal(srcApi.mapSourceStatusToLibraryStatus('ongoing', ['novels']), 'Reading');
  assert.equal(srcApi.mapSourceStatusToLibraryStatus('upcoming', ['films']), 'Plan to Watch');
  assert.equal(srcApi.mapSourceStatusToLibraryStatus('upcoming', []), 'Plan to Read');
  assert.equal(srcApi.mapSourceStatusToLibraryStatus('hiatus', []), 'Hiatus');
  assert.equal(srcApi.mapSourceStatusToLibraryStatus('', []), '');
  assert.deepEqual([...srcApi.inferMediaTypes([{ mediaType: 'anime' }, { mediaType: 'light novel' }, { mediaType: 'manhwa' }], [])].sort(), ['films', 'graphicNovels', 'novels']);
  assert.deepEqual([...srcApi.inferMediaTypes([], [])], ['graphicNovels']);

  const merged = srcApi.mergeSourceMetadata([
    { title: 'Solo', author: 'A, AltA', artist: 'Art1', genres: ['Action'], tags: ['OP'], synonyms: ['Solo', 'SL'], countryOfOrigin: 'JP', url: 'example.com/1', coverUrl: 'example.com/placeholder.png', status: 'RELEASING', description: 'Desc', source: 'AniList', score: 8.5 },
    { coverUrl: 'example.com/real.jpg', source: 'Unknown', score: 7 },
  ]);
  assert.equal(merged.author, 'A');
  assert.deepEqual([...merged.authorAltNames], ['AltA']);
  assert.deepEqual([...merged.titleAltNames], ['SL']);
  assert.equal(merged.imageUrl, 'https://example.com/real.jpg');
  assert.equal(merged.apiRatings.anilist, 8.5);
  assert.equal(merged.sourceStatus, 'ongoing');
});

test('Timer module and World Book notes editor-tools contracts', () => {
  const area = mkDomNode('div', { id: 'timer-area' });
  const btn = mkDomNode('button', { id: 'timer-toggle-btn' });
  const display = mkDomNode('span', { id: 'timer-display' });
  const input = mkDomNode('input', { id: 'timer-input', value: '5' });
  let tick = null, saved = 0;
  const toasts = [];
  const tSb = {
    Math, Number, parseInt, isNaN,
    config: { timerEnabled: true, timerDurationSeconds: 120 },
    timerInterval: null, timerSeconds: 120, timerRunning: false,
    saveConfig: () => { saved += 1; },
    showToast: (m) => toasts.push(m),
    setInterval: (fn) => { tick = fn; return 7; },
    clearInterval: () => {},
    document: { getElementById: (id) => ({ 'timer-area': area, 'timer-toggle-btn': btn, 'timer-display': display, 'timer-input': input }[id] || null) },
  };
  runVm('js/modules/features/timer.js', tSb);
  tSb.initTimer();
  assert.equal(area.style.display, 'flex');
  assert.equal(display.innerText, '02:00');
  tSb.toggleTimer();
  assert.equal(tSb.timerRunning, true);
  tick();
  assert.equal(tSb.timerSeconds, 119);
  tSb.timerSeconds = 0;
  tick();
  assert.equal(tSb.timerRunning, false);
  assert.match(toasts.at(-1), /Time's Up/);
  tSb.editTimer();
  input.value = '10';
  input.onkeydown({ key: 'Enter' });
  assert.equal(saved, 1);
  assert.equal(tSb.config.timerDurationSeconds, 600);
  tSb.resetTimer();
  tSb.config.timerEnabled = false;
  tSb.toggleTimer();
  tSb.initTimer();
  assert.equal(area.style.display, 'none');
  assert.equal(tSb.timerRunning, false);

  // world-book.notes.editor-tools.js
  const overlay = mkDomNode('div', { dataset: { eveNotesMode: 'notes' } });
  const editor = mkDomNode('textarea', { attrs: { 'data-eve-notes-editor': '' }, value: '# Heading\n```js\ncode\n```\nBody', selectionStart: 4, selectionEnd: 4 });
  const scratch = mkDomNode('textarea', { attrs: { 'data-world-book-notes': '' }, value: 'Hi', selectionStart: 2, selectionEnd: 2 });
  const previewOut = mkDomNode('div', { attrs: { 'data-eve-notes-markdown-preview': '' }, hidden: true });
  const previewBtn = mkDomNode('button', { attrs: { 'data-eve-notes-preview': '' }, textContent: 'Preview' });
  const dictBtn = mkDomNode('button', { attrs: { 'data-eve-notes-dictate': '' }, textContent: 'Dictate' });
  overlay.append(editor, scratch, previewOut, previewBtn, dictBtn);
  let supported = false, subCb = null, unsubCount = 0;
  const wbSb = {
    Event: class { constructor(type) { this.type = type; } },
    document: { createElement: (t) => mkDomNode(t) },
    AudioProcessingControlsAgentic: {
      SpeechRecognitionHandler: {
        isSupported: () => supported,
        initialize: () => {},
        subscribe: (cb) => { subCb = cb; return () => { unsubCount += 1; }; },
        start: () => {}, stop: () => {},
      },
    },
  };
  runVm('js/modules/features/world-book/world-book.notes.editor-tools.js', wbSb);
  wbSb.EveWorldBook.notesEditorTools.bind(overlay);
  wbSb.EveWorldBook.notesEditorTools.bind(overlay); // idempotent
  overlay.emit('click', { target: previewBtn });
  assert.equal(editor.hidden, true);
  assert.equal(previewBtn.textContent, 'Edit');
  assert.equal(previewOut.children[0].tagName, 'H1');
  assert.equal(previewOut.children[1].tagName, 'PRE');
  editor.emit('input');
  overlay.emit('click', { target: previewBtn });
  assert.equal(editor.hidden, false);

  overlay.emit('click', { target: dictBtn });
  assert.equal(dictBtn.textContent, 'Mic unavailable');
  supported = true;
  overlay.dataset.eveNotesMode = 'scratchpad';
  overlay.emit('click', { target: dictBtn });
  assert.equal(dictBtn.getAttribute('aria-pressed'), 'true');
  subCb('there');
  assert.equal(scratch.value, 'Hi there');
  overlay.emit('click', { target: dictBtn });
  assert.equal(unsubCount, 1);
  assert.equal(dictBtn.getAttribute('aria-pressed'), 'false');
});

test('AudioFlix piano suggestions, ui.forms, and soundlab advanced events contracts', async () => {
  // 1) audioflix.piano.frontend.suggestions.js
  const pBody = mkDomNode('body');
  const pDocListeners = {}, pWinListeners = {};
  const pInput = mkDomNode('input', { attrs: { 'data-piano-suggest': 'tags' }, dataset: { pianoSuggest: 'tags', pianoSuggestMulti: 'true' }, value: 'calm, pi' });
  const pSb = {
    Event: class { constructor(t) { this.type = t; } },
    setTimeout: (fn) => fn(),
    document: {
      body: pBody, activeElement: null,
      createElement: (t) => mkDomNode(t),
      addEventListener: (e, fn) => { (pDocListeners[e] ||= []).push(fn); },
    },
    addEventListener: (e, fn) => { (pWinListeners[e] ||= []).push(fn); },
    EveAudioflixPianoTaxonomy: {
      folders: (s) => [s.folder], assignedGroups: (s) => s.groups || [],
      list: (v) => (Array.isArray(v) ? v : v ? [v] : []), unique: (a) => [...new Set(a)],
    },
    EveAudioflixPianoFrontend: {
      getSongs: () => [{ title: 'Nocturne', folder: 'Classics', groups: ['Night'], artist: 'Chopin', identifiers: { genre: 'Classical', tags: ['piano', 'peaceful'] }, automatic_identifiers: { tags: ['solo'] } }],
    },
  };
  runVm('js/modules/features/audioflix/audioflix.piano.frontend.suggestions.js', pSb);
  const ps = pSb.EveAudioflixPianoSuggestions;
  assert.deepEqual([...ps.catalog('folder')], ['Classics']);
  assert.deepEqual([...ps.catalog('group')], ['Night']);
  assert.deepEqual([...ps.catalog('genre')], ['Classical']);
  assert.deepEqual([...ps.catalog('title')], ['Nocturne']);
  assert.deepEqual([...ps.catalog('artist')], ['Chopin']);
  pDocListeners.focusin[0]({ target: pInput });
  assert.equal(pBody.children.length, 1);
  pDocListeners.keydown[0]({ target: pInput, key: 'ArrowDown', preventDefault() {} });
  pDocListeners.keydown[0]({ target: pInput, key: 'ArrowUp', preventDefault() {} });
  pDocListeners.keydown[0]({ target: pInput, key: 'Enter', preventDefault() {} });
  assert.equal(pInput.value, 'calm, piano');
  pInput.dataset.pianoSuggestMulti = 'false'; pInput.value = '';
  pDocListeners.input[0]({ target: pInput });
  pBody.children[0].children[0].emit('pointerdown');
  assert.equal(pInput.value, 'peaceful');
  pDocListeners.focusin[0]({ target: pInput });
  pDocListeners.keydown[0]({ target: pInput, key: 'Escape', preventDefault() {} });
  assert.equal(pBody.children.length, 0);

  // 2) audioflix.ui.forms.js
  const fCalls = [];
  const fSb = {
    Promise,
    FormData: class {
      constructor(form) { this.m = form._fields; }
      get(k) { const v = this.m[k]; return Array.isArray(v) ? v[0] : (v ?? null); }
      getAll(k) { const v = this.m[k]; return Array.isArray(v) ? v : (v !== undefined ? [v] : []); }
    },
    EveAudioflixState: {
      addPort: (p) => fCalls.push('port:' + p.nickname),
      addMusicGroup: (n) => fCalls.push('mg:' + n),
      addSoundboardGroup: (n) => fCalls.push('sg:' + n),
      toggleMusicGroup: (_i, g) => fCalls.push('tmg:' + g),
      toggleSoundGroup: (_i, g) => fCalls.push('tsg:' + g),
      updateItem: (_t, id, patch) => fCalls.push(`upd:${id}:${patch.title}`),
      addItem: (t, item) => fCalls.push(`add:${t}:${item.title}`),
      flush: (r) => fCalls.push('flush:' + r),
    },
    EveAudioflix: { queueConnection: { syncGroupMembership: () => fCalls.push('syncMem') } },
    EveAudioflixPlaylists: {
      importWplPlaylist: async () => ({ ok: true, group: 'WPL', added: 2, folder: 'Music' }),
      importPlaylist: async (u) => (u.includes('bad') ? { ok: false, reason: 'bad' } : { ok: true, added: 1, connection: { title: 'PL', folder: 'F' }, media: { text: 'ok' } }),
      getPlaylistForGroup: () => ({ folder: 'Music' }),
      syncPlaylistByGroup: async () => ({ ok: true, added: 1, restored: 0, missing: 0 }),
      setPlaylistLink: (_g, lines) => ({ ok: lines.includes('\n') }),
    },
    EveAudioflixLocalize: {
      localizeScope: async (sc, _k, d, cb) => { cb({ index: 1, total: 1, title: 'T' }); return { ok: true, done: 1, total: 1, targetDir: d, shortcut: 1, scope: sc }; },
      importMusicPort: async () => ({ ok: true, added: 3, folder: 'Ported' }),
    },
    EveAudioflixClassifiers: {
      addManual: (n) => ({ ok: true, name: n }),
      toggleOnTrack: () => ({ ok: true }),
    },
  };
  runVm('js/modules/features/audioflix/audioflix.ui.forms.js', fSb);
  const ctx = {
    playbackStatus: '', importFormOpen: true, importFormValues: { wplFileContent: '<smil/>', wplContentFor: 'a.wpl' },
    activeInfoItem: { id: 'tr1', title: 'Old' },
    loadPortedSounds: async () => fCalls.push('loadPorted'),
    rerender: () => {}, pushHotkeysToBridge: () => {},
  };
  const submit = fSb.EveAudioflixUiForms.create(ctx);
  const mkForm = (dataset, fields) => ({ dataset, _fields: fields, reset() {} });
  submit(mkForm({ afForm: 'add-port' }, { nickname: 'N', path: '/p' }));
  submit(mkForm({ afForm: 'add-group', afType: 'music' }, { name: 'G1', parent: '' }));
  submit(mkForm({ afForm: 'add-group', afType: 'sound' }, { name: 'S1', parent: '' }));
  submit(mkForm({ afForm: 'assign-new-group', afType: 'music', afId: 'tr1' }, { name: 'G2' }));
  submit(mkForm({ afForm: 'assign-new-group', afType: 'sound', afId: 's1' }, { name: 'S2' }));
  submit(mkForm({ afForm: 'import-playlist', afMode: 'wpl' }, { url: 'C:/a.wpl', folder: 'F' }));
  submit(mkForm({ afForm: 'import-playlist', afMode: 'spotify' }, { url: 'https://open.spotify.com/playlist/1', folder: 'F', group: 'G' }));
  submit(mkForm({ afForm: 'import-playlist', afMode: 'instagram' }, { url: 'https://instagram.com/bad', folder: 'F' }));
  submit(mkForm({ afForm: 'sync-playlist-form', afGroup: 'G' }, { folder: 'Dest' }));
  submit(mkForm({ afForm: 'playlist-link-form', afGroup: 'G' }, { link: ['https://r1', 'https://r2'] }));
  submit(mkForm({ afForm: 'localize-form', afScope: 'group', afKey: 'G' }, { targetDir: 'D:/m', force: '1', mode: 'smart', mediaFormat: 'video' }));
  submit(mkForm({ afForm: 'localize-form', afScope: 'library' }, { targetDir: 'D:/m' }));
  submit(mkForm({ afForm: 'music-port-form' }, { path: 'D:/m', folder: 'Ported' }));
  submit(mkForm({ afForm: 'add-classifier' }, { name: 'Mood' }));
  submit(mkForm({ afForm: 'attach-classifier', afId: 'tr1' }, { name: 'Mood' }));
  submit(mkForm({ afForm: 'edit-track', afId: 'tr1' }, { title: 'NewTitle', url: 'u', artist: 'a', folder: 'f', localPath: ' /x ' }));
  submit(mkForm({ afForm: 'music' }, { title: 'M1', url: 'u' }));
  await new Promise((r) => setTimeout(r, 15));
  assert.equal(ctx.activeInfoItem.title, 'NewTitle');
  assert.ok(fCalls.includes('flush:audioflix-localize-complete') && fCalls.includes('flush:audioflix-music-port-complete'));

  // 3) audioflix.soundlab.ui.advanced.events.js
  const slUpdates = [], slActions = [];
  const slSb = {
    EveAudioflixSoundLabState: {
      ensure: () => ({ effects: { filter: { frequency: 440 } }, drift: {}, modulation: {}, continuity: {}, diagnostics: {}, render: { name: 'take1' }, sceneMorphSeconds: 2 }),
      update: (p, reason) => slUpdates.push(reason),
      captureSceneSlot: (s) => slActions.push('cap:' + s),
      applySceneSlot: (s) => { slActions.push('app:' + s); return { slot: s }; },
    },
    EveAudioflixSoundLabEngine: { applyEffects: () => slActions.push('fx'), syncDrift: () => slActions.push('drift'), applyScene: () => slActions.push('scene') },
    EveAudioflixSoundLabScenes: { morph: () => slActions.push('morph'), cancel: () => slActions.push('cancel') },
    EveAudioflixSoundLabRendered: { generate: async () => slActions.push('gen'), download: () => slActions.push('dl'), addToLibrary: async () => slActions.push('lib') },
  };
  runVm('js/modules/features/audioflix/audioflix.soundlab.ui.advanced.events.js', slSb);
  const sl = slSb.EveAudioflixSoundLabUiAdvancedEvents;
  const wrapLbl = (el) => { const lbl = mkDomNode('label'); const out = mkDomNode('output'); lbl.append(el, out); return { el, out }; };
  const rFreq = wrapLbl(mkDomNode('input', { type: 'range', value: '880', dataset: { sfField: 'effect', sfEffect: 'filter', sfEffectKey: 'frequency' } }));
  assert.equal(sl.handleInput(rFreq.el), true);
  assert.equal(rFreq.out.textContent, '880 Hz');
  assert.equal(sl.handleInput(mkDomNode('input', { type: 'range', value: '2', dataset: { sfField: 'effect', sfEffect: 'reverb', sfEffectKey: 'decay' } })), true);
  assert.equal(sl.handleInput(mkDomNode('input', { value: '3', dataset: { sfField: 'scene-morph-seconds' } })), true);
  assert.equal(sl.handleInput(mkDomNode('input', { dataset: { sfField: 'other' } })), false);

  assert.equal(sl.handleChange(mkDomNode('input', { type: 'checkbox', checked: true, dataset: { sfField: 'effect', sfEffect: 'filter', sfEffectKey: 'enabled' } })), true);
  assert.deepEqual({ ...sl.handleChange(mkDomNode('input', { type: 'checkbox', checked: true, dataset: { sfField: 'drift-enabled', sfDrift: 'params' } })) }, { rerender: true });
  assert.equal(sl.handleChange(mkDomNode('input', { dataset: { sfField: 'drift-rate', sfDrift: 'bad' } })), null);
  assert.equal(sl.handleChange(mkDomNode('input', { type: 'checkbox', checked: true, dataset: { sfField: 'modulation-enabled' } })), true);
  assert.equal(sl.handleChange(mkDomNode('input', { type: 'checkbox', checked: true, dataset: { sfField: 'modulation-map', sfModulation: 'lfo' } })), true);
  assert.equal(sl.handleChange(mkDomNode('input', { value: '0.5', dataset: { sfField: 'modulation-smoothing' } })), true);
  assert.equal(sl.handleChange(mkDomNode('input', { value: '4', dataset: { sfField: 'scene-morph-seconds' } })), true);
  assert.equal(sl.handleChange(mkDomNode('input', { type: 'checkbox', checked: true, dataset: { sfField: 'continuity-auto' } })), true);
  assert.equal(sl.handleChange(mkDomNode('input', { type: 'checkbox', checked: true, dataset: { sfField: 'diagnostic', sfDiagnostic: 'trace' } })), true);
  assert.equal(sl.handleChange(mkDomNode('input', { value: 'p', dataset: { sfField: 'render-prompt' } })), true);
  assert.equal(sl.handleChange(mkDomNode('input', { dataset: { sfField: 'unknown' } })), false);

  for (const act of ['soundlab-capture-scene', 'soundlab-apply-scene', 'soundlab-morph-scene', 'soundlab-cancel-morph', 'soundlab-render', 'soundlab-render-download', 'soundlab-render-library', 'other']) {
    await sl.handleAction(mkDomNode('button', { dataset: { afAction: act, sfSlot: 'A', sfFrom: 'A', sfTo: 'B' } }));
  }
  assert.ok(slActions.includes('gen') && slActions.includes('dl') && slActions.includes('lib') && slUpdates.length >= 8);
});
