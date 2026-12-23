'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const { pathToFileURL } = require('node:url');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..', '..');
const enginePath = path.join(ROOT, 'js/modules/features/audioflix/audioflix.spotify.engine.js');
const engineHtmlPath = path.join(ROOT, 'tools/audioflix/spotify-engine.html');
const surfacePath = path.join(ROOT, 'js/modules/features/audioflix/audioflix.spotify.engine-surface.js');
const presentationPath = path.join(ROOT, 'server_modules/audioflix_spotify_presentation.py');
const launcherPath = path.join(ROOT, 'tools/audioflix/spotify-managed-browser.ps1');
const fixture = path.join(os.tmpdir(), `eveos-spotify-engine-${process.pid}.html`);
const revision = process.argv.find((arg) => arg.startsWith('--revision='))?.slice('--revision='.length);
if (revision && !/^[0-9a-f]{7,40}$/i.test(revision)) throw new Error('--revision requires a commit SHA');
const engineSource = revision
    ? execFileSync('git', ['show', `${revision}:js/modules/features/audioflix/audioflix.spotify.engine.js`], { cwd: ROOT, encoding: 'utf8' })
    : fs.readFileSync(enginePath, 'utf8');
const artifact = path.join(ROOT, 'data/runtime/smoke-results/audioflix-spotify-engine-smoke.json');
const diagnostics = { revision: revision || 'worktree', startedAt: Date.now(), phase: 'fixture', pageErrors: [] };
function saveDiagnostics(ok, error) {
    fs.mkdirSync(path.dirname(artifact), { recursive: true });
    fs.writeFileSync(artifact, JSON.stringify({ ...diagnostics, ok, finishedAt: Date.now(),
        error: error ? { message: error.message, stack: error.stack, actual: error.actual, expected: error.expected } : null }, null, 2));
}
const mediaSource = fs.readFileSync(path.join(ROOT, 'js/modules/features/audioflix/audioflix.spotify.media.js'), 'utf8');
fs.writeFileSync(fixture, `<!doctype html><html><body><div id="spotify-engine-player"></div><script>${mediaSource}</script><script>${engineSource.replace(/<\/script/gi, '<\\/script')}</script></body></html>`);

(async () => {
    const browser = await chromium.launch({ headless: true });
    const page = await browser.newPage();
    page.on('pageerror', (error) => diagnostics.pageErrors.push(error.stack || error.message));
    await page.route('https://open.spotify.com/embed/iframe-api/v1', (route) => route.fulfill({
        contentType: 'application/javascript',
        body: `
            window.onSpotifyIframeApiReady({
                createController: function (_mount, options, ready) {
                    var listeners = {};
                    var calls = window.__engineCalls = { uri: options.uri, play: 0, resume: 0, restart: 0, pause: 0, seek: [], load: [] };
                    var controller = window.__engineController = {
                        addListener: function (name, listener) { listeners[name] = listener; },
                        play: function () { calls.play += 1; },
                        resume: function () { calls.resume += 1; },
                        restart: function () { calls.restart += 1; },
                        pause: function () {
                            calls.pause += 1;
                            if (window.__engineLateEndDuringReset) controller.emit('playback_update', {
                                playingURI: calls.uri, position: 180000, duration: 180000, isPaused: true
                            });
                        },
                        seek: function (seconds) {
                            calls.seek.push(seconds);
                            if (!window.__engineCompleteDuringSeek) return;
                            return new Promise(function (resolve) {
                                controller.emit('playback_update', {
                                    playingURI: calls.uri, position: seconds * 1000, duration: 180000, isPaused: false
                                });
                                window.__engineCompletionDuringSeek = window.EveAudioflixSpotifyEngine.snapshot();
                                resolve();
                            });
                        },
                        loadUri: function (uri) { calls.load.push(uri); },
                        destroy: function () {},
                        emit: function (name, data) { if (listeners[name]) listeners[name]({ data: data }); }
                    };
                    ready(controller);
                    setTimeout(function () { controller.emit('ready', {}); }, 0);
                }
            });`
    }));

    try {
        await page.goto(pathToFileURL(fixture).href, { waitUntil: 'load' });
        await page.waitForFunction(() => window.EveAudioflixSpotifyEngine?.ready === true);
        const result = await page.evaluate(async () => {
            const engine = window.EveAudioflixSpotifyEngine;
            await engine.command('load', {
                spotifyId: '4cOdK2wGLETKBW3PvgPWqT', title: 'Engine smoke', duration: 180, generation: 7
            });
            const afterLoad = engine.snapshot();
            const firstLoadCalls = window.__engineCalls.load.length;
            await engine.command('play');
            window.__engineController.emit('playback_started', {});
            window.__engineController.emit('playback_update', {
                playingURI: 'spotify:track:4cOdK2wGLETKBW3PvgPWqT', position: 45000, duration: 180000, isPaused: false
            });
            const resumeBeforeProviderPause = window.__engineCalls.resume;
            window.__engineController.emit('playback_update', {
                playingURI: 'spotify:track:4cOdK2wGLETKBW3PvgPWqT', position: 46000, duration: 180000, isPaused: true
            });
            const providerPaused = engine.snapshot();
            const noAutoResume = window.__engineCalls.resume === resumeBeforeProviderPause;
            await engine.command('pause');
            const explicitPaused = engine.snapshot();
            window.__engineController.emit('playback_update', {
                position: 500, duration: 180000, isPaused: true
            });
            const latePauseAcknowledged = engine.snapshot();
            await engine.command('play');
            const deliberateResume = window.__engineCalls.resume === resumeBeforeProviderPause + 1;
            window.__engineController.emit('playback_update', {
                playingURI: 'spotify:track:4cOdK2wGLETKBW3PvgPWqT', position: 179200, duration: 180000, isPaused: false
            });
            window.__engineController.emit('playback_update', {
                playingURI: 'spotify:track:4cOdK2wGLETKBW3PvgPWqT', position: 0, duration: 180000, isPaused: true
            });
            const endedOnce = engine.snapshot();
            window.__engineController.emit('playback_update', {
                playingURI: 'spotify:track:4cOdK2wGLETKBW3PvgPWqT', position: 0, duration: 180000, isPaused: true
            });
            const endedTwice = engine.snapshot();
            await engine.command('play');
            window.__engineController.emit('playback_started', {});
            window.__engineController.emit('playback_update', {
                playingURI: 'spotify:track:4cOdK2wGLETKBW3PvgPWqT', position: 1000, duration: 180000, isPaused: false
            });
            const afterTerminalPlay = engine.snapshot();
            await engine.command('restart', { generation: 8 });
            const afterRestart = engine.snapshot();
            // Live Spotify embeds report the last frame as position === duration while still
            // isPaused:false and then go silent; that alone must complete the track.
            const update = (position, isPaused = false) => window.__engineController.emit('playback_update', {
                playingURI: 'spotify:track:4cOdK2wGLETKBW3PvgPWqT', position, duration: 180000, isPaused
            });
            // Restart keeps the URI, so provider tail/reset callbacks have no generation token.
            // Even playback_started is insufficient: only fresh nonpaused near-start progress arms it.
            update(180000);
            const restartUnpausedTail = engine.snapshot();
            window.__engineController.emit('playback_started', {});
            update(180000, true);
            const restartPausedTail = engine.snapshot();
            window.__engineController.emit('playback_started', {});
            update(180000);
            const restartTailAfterStarted = engine.snapshot();
            window.__engineController.emit('playback_started', {});
            update(0, true);
            const restartPausedReset = engine.snapshot();
            window.__engineController.emit('playback_started', {});
            update(1000);
            const restartFreshProgress = engine.snapshot();
            update(120000);
            update(180000);
            const unpausedEnd = engine.snapshot();
            update(180000);
            const unpausedEndRepeat = engine.snapshot();
            // A final frame and provider reset can both arrive before the next relay status poll.
            update(0, true);
            const resetAfterUnpausedEnd = engine.snapshot();
            await engine.command('restart', { generation: 9 });
            window.__engineController.emit('playback_started', {});
            update(1000);
            update(179000);
            const nearEnd = engine.snapshot();
            await new Promise((resolve) => setTimeout(resolve, 2800));
            const stalledEnd = engine.snapshot();
            await engine.command('seek', { seconds: 33 });
            const afterSeek = engine.snapshot();
            await engine.command('restart', { generation: 10 });
            window.__engineController.emit('playback_started', {});
            update(1000);
            update(90000);
            const beforeSeekCompletion = engine.snapshot();
            window.__engineCompleteDuringSeek = true;
            const completedSeek = await engine.command('seek', { seconds: 180 });
            window.__engineCompleteDuringSeek = false;
            const completionDuringSeek = window.__engineCompletionDuringSeek;
            update(0, true);
            const resetAfterCompletedSeek = engine.snapshot();
            const loadsBeforeReplay = window.__engineCalls.load.length;
            window.__engineLateEndDuringReset = true;
            await engine.command('load', {
                spotifyId: '4cOdK2wGLETKBW3PvgPWqT', generation: 11, duration: 180
            });
            const repeatedLoad = engine.snapshot();
            window.__engineLateEndDuringReset = false;
            let pendingReplaySeekDenied = false;
            try { engine.acknowledgeMediaSeek({ generation: 11,
                spotifyId: '4cOdK2wGLETKBW3PvgPWqT', currentTime: 0, duration: 180 }); }
            catch { pendingReplaySeekDenied = true; }
            update(0, false); // Native reset can look like playback while the old provider still plays.
            update(180000, true);
            const resetBeforePlay = engine.snapshot();
            update(180000, true);
            await engine.command('play');
            window.__engineController.emit('playback_started', {});
            update(180000);
            const replayBeforeFreshProgress = engine.snapshot();
            const replayRestarts = window.__engineCalls.restart;
            update(1000);
            const replayAfterFreshProgress = engine.snapshot();
            const sdkSeeksBeforeAck = window.__engineCalls.seek.length;
            const mediaSeekAcknowledged = engine.acknowledgeMediaSeek({
                spotifyId: '4cOdK2wGLETKBW3PvgPWqT', generation: 11, currentTime: 179, duration: 180
            });
            const sdkSeeksAfterAck = window.__engineCalls.seek.length;
            let supersededSeekDenied = false;
            try { engine.acknowledgeMediaSeek({ generation: 10, spotifyId: '4cOdK2wGLETKBW3PvgPWqT', currentTime: 0 }); }
            catch { supersededSeekDenied = true; }
            update(180000);
            const replayCompleted = engine.snapshot();
            const repeatedNavigations = window.__engineCalls.load.length - loadsBeforeReplay;
            await engine.command('load', { spotifyId: '1WZGaNYzreZrvteuUEfp8X', generation: 12 });
            const changedLoad = engine.snapshot();
            return {
                afterLoad, providerPaused, noAutoResume, explicitPaused, latePauseAcknowledged, deliberateResume,
                endedOnce, endedTwice, afterTerminalPlay, afterRestart, unpausedEnd, unpausedEndRepeat,
                restartUnpausedTail, restartPausedTail, restartTailAfterStarted, restartPausedReset, restartFreshProgress,
                resetAfterUnpausedEnd, nearEnd, stalledEnd, afterSeek,
                beforeSeekCompletion, completionDuringSeek, completedSeek, resetAfterCompletedSeek,
                firstLoadCalls, repeatedLoad, repeatedNavigations, changedLoad,
                replayBeforeFreshProgress, replayAfterFreshProgress, replayCompleted, replayRestarts,
                mediaSeekAcknowledged, sdkSeeksBeforeAck, sdkSeeksAfterAck, supersededSeekDenied,
                pendingReplaySeekDenied,
                resetBeforePlay,
                calls: { ...window.__engineCalls }
            };
        });
        diagnostics.engine = result;
        diagnostics.phase = 'existing-engine-contracts';

        assert.equal(result.afterLoad.generation, 7);
        assert.equal(result.afterLoad.spotifyId, '4cOdK2wGLETKBW3PvgPWqT');
        assert.equal(result.firstLoadCalls, 0, 'createController already loads the first URI; do not navigate twice');
        assert.equal(result.repeatedNavigations, 0, 'same Spotify URI in another queue slot resets without iframe reload');
        assert.equal(result.repeatedLoad.generation, 11, 'same-URI replay still owns a fresh playback generation');
        assert.equal(result.repeatedLoad.currentTime, 0);
        assert.equal(result.repeatedLoad.ended, false);
        assert.equal(result.repeatedLoad.completionId, '', 'late previous-play tail during reset cannot complete the next slot');
        assert.equal(result.pendingReplaySeekDenied, true, 'seek cannot unlock replay startup before fresh progress');
        assert.equal(result.resetBeforePlay.ended, false, 'a zero reset before Play cannot make the previous tail end the next slot');
        assert.equal(result.resetBeforePlay.replayPending, true, 'only requested new playback can anchor a replay');
        assert.equal(result.replayBeforeFreshProgress.ended, false, 'late tail after reset/playback_started cannot skip the replay');
        assert.equal(result.replayRestarts, 1, 'same-URI slot uses the documented restart instead of merely resuming an ended song');
        assert.equal(result.replayAfterFreshProgress.status, 'playing', 'fresh near-start progress unlocks repeated playback');
        assert.equal(result.mediaSeekAcknowledged.currentTime, 179);
        assert.equal(result.sdkSeeksAfterAck, result.sdkSeeksBeforeAck, 'native song seek does not issue a second provider SDK seek');
        assert.equal(result.supersededSeekDenied, true, 'old-generation acknowledgement cannot alter the next song');
        assert.equal(result.replayCompleted.ended, true, 'repeated playback still completes after its own start');
        assert.ok(result.replayCompleted.completionId.startsWith('11:'));
        assert.equal(result.changedLoad.spotifyId, '1WZGaNYzreZrvteuUEfp8X');
        assert.ok(result.calls.load.includes('spotify:track:1WZGaNYzreZrvteuUEfp8X'), 'different tracks still use provider loadUri');
        assert.equal(result.providerPaused.status, 'provider-paused');
        assert.equal(result.providerPaused.ended, false, 'an ordinary mid-track provider pause is not completion');
        assert.equal(result.providerPaused.completionId, '', 'an ordinary pause creates no completion identity');
        assert.equal(result.noAutoResume, true, 'engine never steals an ambiguous provider-origin pause');
        assert.equal(result.explicitPaused.status, 'paused', 'explicit mid-track pause remains paused');
        assert.equal(result.latePauseAcknowledged.playRequested, false,
            'provider acknowledgement preserves explicit Pause intent for startup recovery');
        assert.equal(result.explicitPaused.ended, false, 'explicit mid-track pause never completes the track');
        assert.equal(result.explicitPaused.completionId, '', 'explicit pause creates no completion identity');
        assert.equal(result.deliberateResume, true, 'explicit engine play resumes paused playback');
        assert.equal(result.endedOnce.status, 'ended');
        assert.ok(result.endedOnce.completionId, 'real provider end evidence receives a completion identity');
        assert.equal(result.endedTwice.completionId, result.endedOnce.completionId,
            'duplicate provider end evidence is deduplicated for the same generation');
        assert.equal(result.endedTwice.status, 'ended', 'repeated paused-zero resets retain pollable terminal status');
        assert.equal(result.endedTwice.currentTime, result.endedOnce.duration,
            'repeated paused-zero resets retain terminal progress instead of returning to zero');
        assert.equal(result.endedTwice.generation, 7, 'provider resets do not change playback generation');
        assert.equal(result.afterTerminalPlay.status, 'playing', 'explicit play can reopen a completed track');
        assert.equal(result.afterTerminalPlay.ended, false, 'explicit playback clears the terminal latch');
        assert.equal(result.afterTerminalPlay.currentTime, 1, 'explicit replay accepts fresh provider progress');
        assert.equal(result.afterRestart.generation, 8, 'restart starts a fresh playback generation');
        assert.equal(result.afterRestart.completionId, '', 'restart clears the prior generation completion identity');
        assert.equal(result.afterRestart.ended, false, 'restart clears the terminal latch');
        diagnostics.phase = 'restart-stale-tail';
        for (const [id, state] of Object.entries({
            unpaused: result.restartUnpausedTail, paused: result.restartPausedTail,
            afterStarted: result.restartTailAfterStarted, pausedReset: result.restartPausedReset
        })) {
            assert.equal(state.generation, 8, `restart-stale-tail:${id}: restart owns the new generation`);
            assert.equal(state.ended, false, `restart-stale-tail:${id}: old provider frames cannot complete the new generation`);
            assert.equal(state.completionId, '', `restart-stale-tail:${id}: no false completion identity before fresh progress`);
            assert.equal(state.replayPending, true, `restart-stale-tail:${id}: playback_started does not bypass the fresh-progress fence`);
        }
        assert.equal(result.restartFreshProgress.status, 'playing', 'fresh nonpaused near-start progress arms restarted playback');
        assert.equal(result.restartFreshProgress.replayPending, false);
        assert.equal(result.restartFreshProgress.completionId, '', 'fresh start has no completion from the previous play');
        diagnostics.phase = 'natural-completion-contracts';
        assert.equal(result.unpausedEnd.status, 'ended', 'an unpaused final frame at position === duration completes the track');
        assert.ok(result.unpausedEnd.completionId.startsWith('8:'), 'unpaused completion belongs to the current generation');
        assert.equal(result.unpausedEndRepeat.status, 'ended', 'a duplicate final frame does not reopen the ended track');
        assert.equal(result.unpausedEndRepeat.completionId, result.unpausedEnd.completionId, 'duplicate final frames keep one completion');
        assert.equal(result.resetAfterUnpausedEnd.status, 'ended', 'a reset before the next poll retains final-frame completion');
        assert.equal(result.resetAfterUnpausedEnd.currentTime, result.unpausedEnd.duration,
            'a reset before the next poll preserves completed progress');
        assert.equal(result.resetAfterUnpausedEnd.completionId, result.unpausedEnd.completionId,
            'a reset before the next poll preserves the same completion identity');
        assert.equal(result.nearEnd.status, 'playing', 'a frame inside the tolerance window does not end early');
        assert.equal(result.stalledEnd.status, 'ended', 'a provider that goes silent at the end still completes the track');
        assert.ok(result.stalledEnd.completionId.startsWith('9:'), 'stalled completion belongs to the restarted generation');
        assert.equal(result.afterSeek.currentTime, 33);
        assert.equal(result.beforeSeekCompletion.completionId, '', 'seek-to-end starts without an older completion');
        assert.equal(result.completionDuringSeek.ended, true, 'full-duration provider update completes playback before seek resolves');
        assert.ok(result.completionDuringSeek.completionId.startsWith('10:'), 'completion during seek belongs to the fresh playback generation');
        assert.equal(result.completedSeek.status, 'ended', 'seek preserves a new natural completion raised before its provider promise resolves');
        assert.equal(result.completedSeek.paused, true);
        assert.equal(result.completedSeek.ended, true, 'seek preserves completion raised while awaiting the provider');
        assert.equal(result.completedSeek.currentTime, 180, 'seek completion reports the full track duration');
        assert.equal(result.completedSeek.completionId, result.completionDuringSeek.completionId,
            'seek preserves the fresh completion identity');
        assert.equal(result.resetAfterCompletedSeek.ended, true, 'later provider reset preserves seek-triggered completion');
        assert.equal(result.resetAfterCompletedSeek.currentTime, 180, 'later reset does not zero completed seek progress');
        assert.equal(result.resetAfterCompletedSeek.completionId, result.completedSeek.completionId,
            'later provider reset cannot duplicate seek-triggered completion');
        assert.equal(result.calls.uri, 'spotify:track:4cOdK2wGLETKBW3PvgPWqT',
            'the initial URI is supplied through createController rather than a duplicate loadUri');

        const mirrorPage = await browser.newPage();
        mirrorPage.on('pageerror', (error) => diagnostics.pageErrors.push(error.stack || error.message));
        diagnostics.phase = 'mirror-and-presentation';
        const mirrorUrl = new URL('?surface=mirror', pathToFileURL(engineHtmlPath)).href;
        await mirrorPage.goto(mirrorUrl, { waitUntil: 'load' });
        await mirrorPage.waitForFunction(() => document.documentElement.dataset.spotifyEngineSurface === 'mirror');
        assert.equal(await mirrorPage.evaluate(() => Boolean(window.EveAudioflixSpotifyEngine)), false,
            'embedded engine mirror never creates a second Spotify playback engine');
        await mirrorPage.evaluate(() => window.postMessage({
            type: 'eveos:spotify-engine-mirror-state', version: 1,
            state: { title: 'Mirror smoke', status: 'playing', currentTime: 30, duration: 120, paused: false }
        }, '*'));
        await mirrorPage.waitForFunction(() => document.querySelector('[data-engine-mirror-title]')?.textContent === 'Mirror smoke');
        assert.equal(await mirrorPage.locator('[data-engine-mirror-status]').textContent(), 'playing');
        assert.equal(await mirrorPage.locator('[data-engine-mirror-time]').textContent(), '0:30 / 2:00');
        await mirrorPage.close();

        const surface = fs.readFileSync(surfacePath, 'utf8');
        assert(surface.includes('/tools/audioflix/spotify-engine.html?surface=mirror')
            && surface.includes('originalOpenInternalView')
            && surface.includes('managedActive()'),
        'ordinary EveOS Internal View mirrors the managed engine only when managed playback owns Spotify');
        assert(surface.includes('EveAudioflixSpotifyManagement?.setPresentation')
            && surface.includes('EveAudioflixSpotifyManagement?.stopEngine')
            && surface.includes('Hidden (default)')
            && surface.includes('Window')
            && surface.includes('True headless (silent)'),
        'Internal Player delegates presentation and subsystem lifecycle controls to the shared management owner');
        const presentation = fs.readFileSync(presentationPath, 'utf8');
        assert(presentation.includes('_managed_profile_process')
            && presentation.includes('GetWindowThreadProcessId')
            && presentation.includes('--user-data-dir')
            && presentation.includes('profilePath'),
        'server presentation only accepts engine-title windows owned by the dedicated managed profile');
        const launcher = fs.readFileSync(launcherPath, 'utf8');
        assert(launcher.includes("[ValidateSet('background','hidden','window','headless')]")
            && launcher.includes("[string]$Presentation = 'hidden'")
            && launcher.includes('ShowWindowAsync')
            && launcher.includes("'hidden' { 0 }")
            && launcher.includes('spotify-engine-window-handle.txt')
            && launcher.includes('GetWindowThreadProcessId')
            && launcher.includes('Test-SpotifyEngineProcess')
            && launcher.includes('$Result.profilePath')
            && launcher.includes("/api/audioflix/spotify-browser/presentation"),
        'managed Spotify launcher scopes HWND fallback to the dedicated profile and stays synchronized through EveOS');

        assert.deepEqual(diagnostics.pageErrors, [], 'synthetic engine and mirror pages have no page errors');
        diagnostics.phase = 'complete';
        saveDiagnostics(true);
        console.log('AUDIOFLIX_SPOTIFY_ENGINE_SMOKE_OK');
    } finally {
        await browser.close();
        fs.rmSync(fixture, { force: true });
    }
})().catch((error) => {
    saveDiagnostics(false, error);
    console.error(`AUDIOFLIX_SPOTIFY_ENGINE_SMOKE_FAIL ${diagnostics.phase}`);
    console.error(String(error.stack || error).split('\n').slice(0, 38).join('\n'));
    process.exitCode = 1;
});
