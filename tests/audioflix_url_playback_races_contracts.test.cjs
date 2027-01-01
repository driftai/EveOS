const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const REPO = path.resolve(__dirname, '..');

// No provider network or media. The real controller owns transitions and timers.
function urlSession(protocol = 'https:', connectYouTubeBridge) {
  const filename = path.join(REPO, 'js/modules/features/audioflix/audioflix.audio.url.js');
  const players = [], events = [], timers = new Set(), progress = [];
  const view = { open: () => ({ replaceChildren() {} }), setVisualVisible() {}, connectYouTubeBridge };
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
    EveAudioflixUrlProviders: { providerFor: () => 'youtube', youtubeId: url => url },
    EveAudioflixUrlLoaders: { loadYouTubeApi: async () => {} },
    EveAudioflixUrlDirect: { create: () => null },
    EveAudioflixUrlWidgets: { create: () => ({}) }
  };
  vm.runInNewContext(fs.readFileSync(filename, 'utf8'), {
    window, location: {protocol, origin:'https://fixture.invalid'},
    setInterval(fn) { timers.add(fn); return fn; }, clearInterval: fn => timers.delete(fn)
  }, {filename});
  const controller = window.EveAudioflixUrlPlayback.createController({
    onPlayback: e => events.push(e), onProgress: e => progress.push(e)
  });
  return {controller, events, progress, players, timers};
}
const flushPlayer = () => new Promise(resolve => setImmediate(resolve));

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
