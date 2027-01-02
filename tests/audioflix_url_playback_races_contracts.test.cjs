const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const REPO = path.resolve(__dirname, '..');

// No provider network or media. The real controller owns transitions and timers.
function urlSession(protocol = 'https:', connectYouTubeBridge, setup = () => {}) {
  const filename = path.join(REPO, 'js/modules/features/audioflix/audioflix.audio.url.js');
  const players = [], events = [], timers = new Set(), progress = [];
  const view = { open: () => ({ replaceChildren() {}, appendChild() {} }), setVisualVisible() {}, connectYouTubeBridge };
  class Player {
    constructor(host, options) {
      this.options = options;
      this.starts = 0;
      players.push(this);
    }
    fire(name, data) { this.options.events[name]({target:this, data}); }
    setVolume(value) { this.volume = value; }
    playVideo() { this.starts++; }
    getDuration() { return 72; }
    getCurrentTime() { return 12; }
    destroy() { this.destroyed = true; }
  }
  const window = {
    YT: { Player, PlayerState: { PLAYING: 1, PAUSED: 2, ENDED: 0 } },
    EveAudioflixInternalPlayer: { createController: () => view },
    EveAudioflixUrlProviders: { providerFor: url => /^(vimeo|soundcloud):/.exec(url)?.[1] || 'youtube',
      youtubeId: url => url, shouldPreferBrowser: () => true },
    EveAudioflixUrlLoaders: { loadYouTubeApi: async () => {}, loadScript: async () => {} },
    EveAudioflixUrlDirect: { create: () => null }
  };
  setup(window, Player, view);
  const context = vm.createContext({
    window, location: {protocol, origin:'https://fixture.invalid'},
    document: {createElement: () => ({})}, setTimeout, clearTimeout,
    setInterval(fn) { timers.add(fn); return fn; }, clearInterval: fn => timers.delete(fn)
  });
  for (const source of [filename.replace('.url.js', '.url.widgets.js'), filename]) {
    vm.runInContext(fs.readFileSync(source, 'utf8'), context, {filename: source});
  }
  const controller = window.EveAudioflixUrlPlayback.createController({
    onPlayback: e => events.push(e), onProgress: e => progress.push(e)
  });
  return {controller, events, progress, players, timers, context};
}
const flushPlayer = () => new Promise(resolve => setImmediate(resolve));

function musicSession() {
  const {context, players} = urlSession();
  const plays = [];
  context.CustomEvent = class {};
  Object.assign(context.window, {
    dispatchEvent() {},
    EveAudioflixState: {recordPlay: item => plays.push(item.id)},
    EveAudioflixAudioNative: {createController: () => ({async stopNativePlayback() {}})},
    EveAudioflixAudioOutput: {createController: () => ({})},
    EveAudioflixAudioLayers: {createController: () => ({stopAll: () => []})}
  });
  const filename = path.join(REPO, 'js/modules/features/audioflix/audioflix.audio.js');
  vm.runInContext(fs.readFileSync(filename, 'utf8'), context, {filename});
  return {players, plays, window: context.window, audio: context.window.EveAudioflixAudio};
}

test('cancelled provider startup is not a play in the public player or its history', async () => {
  const {players, plays, audio} = musicSession();
  const first = audio.playItem({id:'a', url:'mock-a'});
  await flushPlayer();
  assert.equal(players.length, 1);
  await audio.stopAll();
  assert.equal(await first, false);
  assert.deepEqual(plays, []);
  const next = audio.playItem({id:'b', url:'mock-b'});
  await flushPlayer();
  players[1].fire('onReady');
  assert.equal(await next, true);
  assert.deepEqual(plays, ['b']);
});

test('stopping a resolving internal view prevents a late result from starting playback', async () => {
  const {players, plays, audio, window} = musicSession();
  let resolve;
  window.EveAudioflixAudioSource = {
    needsResolution: () => true,
    resolveItem: () => new Promise(done => { resolve = done; })
  };
  const open = audio.openInternalView({id:'a', url:'mock-a'});
  await flushPlayer();
  await audio.stopAll();
  resolve({id:'a', url:'resolved-a'});
  await flushPlayer();
  players[0]?.fire('onReady');
  assert.equal(await open, false);
  assert.equal(players.length, 0);
  assert.deepEqual(plays, []);
});

test('switching during startup retires the first request and only reuses a ready YouTube player', async () => {
  const {controller, players, timers} = urlSession('https:', null, (_, Player) => {
    Player.prototype.loadVideoById = function (id) { this.loaded = id; };
  });
  const first = controller.play({id:'a', url:'mock-a', volume:0.1});
  await flushPlayer();
  const second = controller.play({id:'b', url:'mock-b', volume:0.6});
  await flushPlayer();
  players[0].fire('onReady');
  players[1]?.fire('onReady');
  assert.deepEqual(await Promise.all([first, second]), [false, true]);
  assert.equal(players[0].destroyed, true);
  assert.equal(players[0].starts, 0);
  assert.equal(players[1].volume, 60);
  assert.equal(await controller.play({id:'c', url:'mock-c', volume:0.3}), true);
  assert.equal(players[1].loaded, 'mock-c');
  assert.equal(players[1].volume, 30);
  assert.equal(timers.size, 1);
});

test('a SoundCloud widget cannot finish the next track or apply a delayed duration to it', async () => {
  const handlers = {};
  const {controller, events, players} = urlSession('https:', null, w => {
    const widget = {bind: (name, fn) => {handlers[name] = fn;}, setVolume() {}, play() {}, pause() {},
      getDuration: fn => {handlers.duration = fn;}};
    w.SC = {Widget: Object.assign(() => widget, {Events: {
      READY:'ready', PLAY:'play', PAUSE:'pause', FINISH:'finish', PLAY_PROGRESS:'progress'
    }})};
  });
  const first = controller.play({id:'a', url:'soundcloud:a'});
  await flushPlayer();
  handlers.ready();
  assert.equal(await first, true);
  const next = controller.play({id:'b', url:'mock-b'});
  await flushPlayer();
  players[0].fire('onReady');
  assert.equal(await next, true);
  handlers.duration(59000);
  handlers.progress({currentPosition:4000});
  handlers.finish();
  assert.equal(controller.getPlaybackState().duration, 72);
  assert.equal(controller.getPlaybackState().currentTime, 0);
  assert.deepEqual(events, []);
});

test('Stop retires widgets waiting on their SDK without creating an autoplaying iframe', async () => {
  for (const provider of ['soundcloud', 'vimeo']) {
    let loaded, created = 0;
    const {controller} = urlSession('https:', null, w => {
      w.EveAudioflixUrlLoaders.loadScript = () => new Promise(resolve => { loaded = resolve; });
      w.SC = {Widget() { created++; }};
      w.Vimeo = {Player: class { constructor() { created++; } }};
    });
    const play = controller.play({id:'a', url:provider + ':a'});
    await flushPlayer();
    await controller.stop();
    loaded();
    assert.equal(await play, false);
    assert.equal(created, 0);
    assert.equal(controller.isActive(), false);
  }
});

test('Vimeo stopped before readiness settles immediately and never starts after a late ready', async () => {
  let ready, starts = 0;
  const {controller} = urlSession('https:', null, w => {
    w.Vimeo = {Player: class {
      on() {} destroy() {} setVolume() {}
      ready() { return new Promise(resolve => { ready = resolve; }); }
      play() { starts++; }
    }};
  });
  const play = controller.play({id:'a', url:'vimeo:a'});
  await flushPlayer();
  await controller.stop();
  assert.equal(await play, false);
  ready();
  await flushPlayer();
  assert.equal(starts, 0);
});

test('Vimeo teardown and queued callbacks cannot hide, pause or finish a replacement', async () => {
  const handlers = {};
  let release, hides = 0;
  const {controller, players, events} = urlSession('https:', null, (w, _, view) => {
    view.hide = () => { hides++; };
    w.Vimeo = {Player: class {
      on(name, fn) { handlers[name] = fn; }
      async ready() {} async setVolume() {} async play() {}
      destroy() { return new Promise(resolve => { release = resolve; }); }
    }};
  });
  assert.equal(await controller.play({id:'a', url:'vimeo:a'}), true);
  const stopping = controller.stop({closeView:true});
  const next = controller.openInternalView({id:'b', url:'mock-b'});
  await flushPlayer();
  players[0].fire('onReady');
  assert.equal(await next, true);
  players[0].fire('onStateChange', 1);
  const before = hides;
  release();
  await stopping;
  assert.equal(hides, before);
  assert.equal(controller.getPlaybackState().paused, false);
  handlers.timeupdate({seconds:9, duration:110});
  handlers.ended();
  assert.equal(controller.getPlaybackState().duration, 72);
  assert.equal(controller.getPlaybackState().paused, false);
  assert.equal(events.length, 1);
});

test('Stop during player startup retires the pending play and ignores late ready, end and error', async () => {
  const {controller, events, players, timers} = urlSession();
  const play = controller.play({ id:'a', url:'mock-a', volume:0.4 });
  await flushPlayer();
  const [old] = players;
  await controller.stop();
  old.fire('onReady');
  old.fire('onStateChange', 0);
  old.fire('onError', 153);
  assert.equal(await play, false);
  assert.equal(old.starts, 0);
  assert.equal(old.destroyed, true);
  assert.equal(controller.isActive(), false);
  assert.equal(timers.size, 0);
  assert.equal(events.length, 0);
});

test('an abandoned provider cannot pause or advance the current queue item', async () => {
  const {controller, events, players, timers} = urlSession();
  for (const id of ['a', 'b']) {
    const play = controller.play({id, url:'mock-' + id, volume:0.4});
    await flushPlayer();
    const current = players.at(-1);
    current.fire('onReady');
    assert.equal(await play, true);
    assert.equal(current.volume, 40);
    current.fire('onStateChange', 1);
  }
  players[0].fire('onStateChange', 0);
  players[0].fire('onError', 101);
  assert.equal(controller.getPlaybackState().paused, false);
  assert.equal(events.some(e => e.status === 'Ended' || e.error), false);
  assert.equal(timers.size, 1);
  for (const tick of timers) tick();
  assert.equal(controller.getPlaybackState().currentTime, 12);
  players[1].fire('onError', 101);
  assert.equal(events.at(-1).terminal, true);
  assert.equal(events.at(-1).item.id, 'b');
  assert.equal(timers.size, 0);
});

test('a file bridge arriving after Stop is released without replaying its callbacks', async () => {
  let finish, callbacks, released = 0;
  const {controller, events} = urlSession('file:', (item, id, handlers) => {
    callbacks = handlers;
    return new Promise(resolve => { finish = resolve; });
  });
  const play = controller.play({id:'c', url:'mock-c'});
  await flushPlayer();
  await controller.stop();
  callbacks.onProgress({currentTime: 36, duration:90});
  callbacks.onError(new Error('late'));
  finish({destroy() { released++; }});
  assert.equal(await play, false);
  assert.equal(released, 1);
  assert.equal(controller.isActive(), false);
  assert.equal(controller.getPlaybackState().currentTime, 0);
  assert.deepEqual(events, []);
});
