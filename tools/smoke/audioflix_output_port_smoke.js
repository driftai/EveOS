// Shared Audioflix output-port contract: one persisted master gain must sit after per-item volume
// and every EveOS-owned playback family must consume the resulting effective level.
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..', '..');
const AUDIOFLIX = path.join(ROOT, 'js', 'modules', 'features', 'audioflix');
const read = (name) => fs.readFileSync(path.join(AUDIOFLIX, name), 'utf8');
const readPath = (name) => path.join(AUDIOFLIX, name);
const assert = (condition, message) => { if (!condition) throw new Error(`ASSERT FAILED: ${message}`); };
const outputCss = read('audioflix.routing.status.css');
assert(outputCss.includes('linear-gradient(90deg, #ffd166 0 var(--vol)') && outputCss.includes('::-webkit-slider-thumb'), 'output slider must render exact fill endpoints with its own bounded track and thumb');

const updates = [];
const events = [];
const state = { outputVolume: 0.4 };
const context = vm.createContext({
    console,
    CustomEvent: class CustomEvent { constructor(type, init) { this.type = type; this.detail = init?.detail; } },
    window: {
        EveAudioflixState: {
            ensure: () => state,
            update: (patch, reason) => { Object.assign(state, patch); updates.push({ patch, reason }); }
        },
        dispatchEvent: (event) => events.push(event)
    }
});
context.window.window = context.window;
context.window.CustomEvent = context.CustomEvent;
vm.runInContext(read('audioflix.output.port.js'), context, { filename: readPath('audioflix.output.port.js') });

const port = context.window.EveAudioflixOutputPort;
assert(Math.abs(port.effective(0.5) - 0.2) < 1e-9, 'item gain is multiplied by output gain');
assert(port.effective(8) === 0.4, 'item gain is clamped before output multiplication');
assert(port.setVolume(0.3, { persist: false }) === 0.3, 'live output gain accepts drag updates');
assert(state.outputVolume === 0.4 && port.level() === 0.3, 'drag updates do not rerender through persisted state');
assert(port.setVolume(0.25) === 0.25, 'output gain setter returns the clamped level');
assert(state.outputVolume === 0.25, 'output gain is persisted in Audioflix state');
assert(updates.at(-1)?.reason === 'audioflix-output-volume', 'output gain uses a named persistence reason');
assert(events.at(-1)?.type === 'eve:audioflix-output-volume', 'live transports receive the output-gain event');
assert(port.render(state).includes('EveOS Song Output Port'), 'routing UI exposes the shared output port');
assert(!port.render(state).includes('tab-audio capture'), 'routing UI no longer advertises tab capture');

const sliderLabel = { textContent: '' };
const slider = {
    value: '0.35',
    matches: (selector) => selector === '.audioflix-output-port-volume',
    style: { setProperty() {} },
    parentElement: { querySelector: () => sliderLabel }
};
const eventCountBeforeGesture = events.length;
assert(port.handleInput(slider) === true, 'Song Output Port input is handled');
assert(events.length === eventCountBeforeGesture + 1
    && events.at(-1)?.type === 'eve:audioflix-output-volume',
    'effective gain is dispatched during live slider input');
assert(sliderLabel.textContent === '35%', 'master slider label follows the live value');

const stateSource = read('audioflix.state.js');
const audio = read('audioflix.audio.js');
const outputPortSource = read('audioflix.output.port.js');
const spotifyNative = read('audioflix.native.spotify.js');
const spotifyVolume = read('audioflix.spotify.volume.js');
const spotifyAdapter = read('audioflix.audio.url.spotify.js');
const url = read('audioflix.audio.url.js');
const layers = read('audioflix.audio.layers.js');
const native = read('audioflix.audio.native.js');
const routing = read('audioflix.routing.js');
const overlay = read('audioflix.ui.overlay.js');

assert(stateSource.includes('outputVolume: normalizeVolume(source.outputVolume, 1)'),
    'saved output gain is normalized with a backward-compatible 100% default');
assert(audio.includes('EveAudioflixOutputPort?.effective?.(safeItem.volume)'),
    'the shared media element starts at effective output volume');
assert(audio.includes("'eve:audioflix-output-volume'") && audio.includes('updateItemVolume(currentItem.id'),
    'changing master gain refreshes the active item immediately');
assert(url.includes('const audible = outputVolume(safe)')
    && url.includes('Math.round(audible * 100)')
    && url.includes("active.player.setVolume?.(audible)"),
    'provider APIs receive the effective output gain');
assert(url.includes('setItemVolume?.(playback.item.type') && url.includes('view?.setVolume?.(safe)'),
    'provider controls still persist and display per-item gain, not multiplied master gain');
assert(layers.includes("'eve:audioflix-output-volume'") && layers.includes('outputVolume(layer.volume)'),
    'active layered sounds are refreshed when master gain changes');
assert(native.includes('EveAudioflixOutputPort?.effective?.(item.volume)'),
    'native buffered streams start at effective output gain');
assert(routing.includes('EveAudioflixOutputPort?.render?.(snapshot)'),
    'the output port is mounted in the routing panel');
assert(overlay.includes('EveAudioflixOutputPort?.handleInput?.(t)'),
    'the routing slider is connected to live input handling');
assert(overlay.includes('EveAudioflixOutputPort?.handleChange?.(t)'),
    'the routing slider persists once on its change event');

const spotifyPrepare = spotifyNative.slice(
    spotifyNative.indexOf('async function preparePlaybackSource'),
    spotifyNative.indexOf('function installPlaybackSourceDecorator')
);
assert(spotifyNative.includes("PLAYBACK_POLICY_REVISION = 'official-embed-v3'"),
    'Spotify normal playback policy is the official embed');
assert(spotifyPrepare.includes("['embed', 'electron'].includes(effectivePolicy.spotifyMethod)")
    && spotifyPrepare.includes("spotifyMethod === 'managed' ? 'managed-engine'")
    && !spotifyPrepare.includes('electron-direct-embed')
    && spotifyPrepare.includes('eveOwnedPlaybackSource: false')
    && spotifyPrepare.includes('preferEveDirectAudio: false'),
    'Spotify preparation migrates retired Electron policies to Official Embed');
assert(spotifyNative.includes("'spotifyPlaybackUrl'") && spotifyNative.includes("'rawAudioUrl'")
    && spotifyNative.includes("'youtubeUrl'") && spotifyNative.includes('delete clean[key]'),
    'Spotify preparation strips stale alternate-media resolver residue');
assert(!spotifyNative.includes('resolveSpotifyPlaybackSource')
    && !spotifyNative.includes("action: 'resolve-playback-source'"),
    'the frontend Spotify playback module cannot invoke alternate recording matching');
assert(!spotifyVolume.includes('getDisplayMedia')
    && !spotifyVolume.includes('window.open(')
    && !spotifyVolume.includes('createGain()')
    && !spotifyVolume.includes('createMediaStreamSource'),
    'Spotify volume coordination never captures or replays tab audio');
assert(!outputPortSource.includes('armSpotifyCaptureFromGesture')
    && !outputPortSource.includes('spotify.enable'),
    'Song Output Port slider never arms a capture permission flow');
assert(spotifyAdapter.includes("typeof controller.setVolume === 'function'")
    && spotifyAdapter.includes('direct ? controller.setVolume(safe) : undefined'),
    'Spotify only uses volume control when the official controller really exposes it');
assert(spotifyVolume.includes("status: state.status")
    && spotifyVolume.includes("'provider-owned'"),
    'Spotify reports provider-owned volume instead of pretending EveOS controls iframe audio');

async function assertRouteOwnership() {
    let finishDiscovery;
    let finishPlayer;
    let deviceList = new Promise(resolve => { finishDiscovery = resolve; });
    const changes = [];
    const messages = [];
    const runtime = {};
    const sandbox = vm.createContext({
        console,
        navigator: { mediaDevices: { enumerateDevices: () => deviceList } },
        window: { EveAudioflixPlaybackPolicy: { policyOf: item => item.policy } }
    });
    vm.runInContext(read('audioflix.audio.output.js'), sandbox, { filename: readPath('audioflix.audio.output.js') });
    const output = sandbox.window.EveAudioflixAudioOutput.createController({
        ensureAudio: () => ({ setSinkId(id) {
            changes.push('player:' + id);
            return id === 'waiting' ? new Promise(resolve => { finishPlayer = resolve; }) : Promise.resolve();
        } }),
        getAudioContext: () => ({ setSinkId: async id => { changes.push('context:' + id); } }),
        state: () => ({}), dispatch: (_event, payload) => messages.push(payload), runtime
    });
    const request = (outputKind, outputId, outputLabel) => ({
        policy: { outputMode: 'custom', outputKind, outputId, outputLabel }
    });

    let current = true;
    const waitingForDevices = output.routeBrowserStream(request('native', 'old', 'Old speakers'), () => current);
    current = false;
    assert(await output.routeBrowserStream(request('browser', 'new', 'New speakers')) === 'New speakers',
        'the new track routes to its explicit device');
    finishDiscovery([{ kind: 'audiooutput', deviceId: 'old', label: 'Old speakers' }]);
    assert(await waitingForDevices === '' && changes.join(',') === 'player:new,context:new',
        'a late device list must not route the replacement to the previous track output');

    current = true;
    const inFlight = output.routeBrowserStream(request('browser', 'waiting', 'Waiting'), () => current);
    await Promise.resolve();
    current = false;
    finishPlayer();
    assert(await inFlight === '' && !changes.includes('context:waiting'),
        'a superseded media-element switch cannot also write the Web Audio sink');

    current = true;
    deviceList = new Promise(resolve => { finishDiscovery = resolve; });
    const noMatch = output.routeBrowserStream(request('native', 'none', 'Missing speakers'), () => current);
    current = false;
    finishDiscovery([]);
    assert(await noMatch === '' && messages.length === 0 && !runtime.lastStatus,
        'a stopped request cannot publish an unmatched-device warning');
}

assertRouteOwnership().then(() => console.log('AUDIOFLIX_OUTPUT_PORT_SMOKE_OK')).catch(error => {
    console.error(error);
    process.exitCode = 1;
});
