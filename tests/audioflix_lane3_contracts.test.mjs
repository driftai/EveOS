import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { registerHooks } from 'node:module';
import { isolatedAcceptanceResults } from './helpers/isolated_acceptance_results.mjs';
import { confirmedIdle } from '../tools/smoke/audioflix_spotify_live_isolation.shared.js';

// Exercise the actual acceptance runners up to a failed controller launch.
// Neither the native controller nor the signed-in helper is loaded in these tests.
async function failedController(t, entry, { owned = true, status, pageCreated = false }) {
  const output = isolatedAcceptanceResults(t);
  const calls = [];
  const mock = {
    confirmedIdle,
    sampler: { start: async () => {}, stop: async () => calls.push('sample-end') },
    browser: {
      newBrowserCDPSession: async () => ({
        send: async () => ({processInfo: [{type: 'browser', id: 9}]}), detach: async () => {}
      }),
      newContext: async () => ({
        newPage: async () => {
          if (!pageCreated) throw Error('controller unavailable');
          return {
            on() {}, exposeFunction() {},
            goto: async () => { throw Error('fixture navigation failed'); },
            evaluate: async fn => {
              if (String(fn).includes('stopAll')) calls.push('stop-page');
              return { managed: { isOwner: false }, itemId: 'unrelated' };
            },
            screenshot: async () => {}
          };
        },
        close: async () => calls.push('context-end')
      }),
      close: async () => calls.push('browser-end')
    },
    harness: {
      validateUrls() {},
      ensureManagedEngine: async () => ({ startedBySmoke: owned, status: {authState: 'signed-in'} }),
      disposeControllerProbe: async () => calls.push('dispose'),
      jsonRequest: async (url, verb) => {
        if (url.endsWith('/status')) return status;
        assert.ok(url.endsWith('/stop'));
        assert.equal(verb, 'POST');
        calls.push('stop-helper');
        return {ok: true};
      }
    },
    read: async () => { calls.push('snapshot'); return {digest: 'unchanged'}; },
    verify: (before, after) => { assert.deepEqual(after, before); calls.push('verify'); }
  };
  const sources = {
    'node:module': `export function createRequire() { return name => {
      if (name === './lane3-runtime-metrics.cjs') return {createRuntimeSampler: () => fixture.sampler};
      if (name === './lane3-native-controller.cjs') return {launch: async () => fixture.browser};
      throw Error('Unexpected module: ' + name);
    }}`,
    playwright: 'export const chromium = {launch: async () => fixture.browser};',
    '../smoke/audioflix_spotify_long_queue_live_support.mjs': `
      export const createLongQueueHarness = () => fixture.harness;
      export const normalizeSpotify = x => x, spotifyTrackId = x => x;`,
    '../smoke/audioflix_spotify_live_isolation.shared.js': `
      export const confirmedIdle = fixture.confirmedIdle;
      export const installBackendWriteBarrier = async () => ({summary: () => ({})});
      export const readBackendAudioflixSnapshot = fixture.read;
      export const assertBackendAudioflixUnchanged = fixture.verify;`
  };
  const filename = 'audioflix_lane3_' + entry + '_acceptance.mjs';
  const token = path.basename(output.dir);
  const hooks = registerHooks({
    resolve(specifier, ctx, next) {
      if (ctx.parentURL?.includes('/' + filename)) {
        if (specifier === 'node:path') return output.pathModule;
        if (Object.hasOwn(sources, specifier)) {
          const src = 'const fixture = globalThis.__laneFixture;\n' + sources[specifier];
          return {url: 'data:text/javascript,' + encodeURIComponent(src) + '#' + token, shortCircuit: true};
        }
        if (!specifier.startsWith('node:')) throw Error('Unexpected import ' + specifier);
      }
      return next(specifier, ctx);
    }
  });
  const old = { fetch: globalThis.fetch, log: console.log, error: console.error, exit: process.exitCode };
  let checks = 0, timer, finish;
  const done = new Promise(resolve => { finish = resolve; });
  try {
    globalThis.__laneFixture = mock;
    globalThis.fetch = async url => {
      assert.ok(String(url).endsWith('/api/audioflix/spotify-browser/status'));
      return {ok: true, json: async () => ++checks === 1 ? {ok: true, playingCount: 0} : status};
    };
    console.log = console.error = line => {
      if (/LANE3_(RUNTIME_ACCEPTANCE_INCOMPLETE|FILE_ACCEPTANCE_FAIL)/.test(line)) finish();
    };
    await import('../tools/qualification/' + filename + '?' + token);
    await Promise.race([done, new Promise((_, reject) => {
      timer = setTimeout(() => reject(Error('Runner did not finish')), 6000);
    })]);
    assert.equal(process.exitCode, 1);
    const report = JSON.parse(fs.readFileSync(path.join(output.dir, 'LAST-LANE3-' + entry.toUpperCase() + '-ACCEPTANCE.json')));
    assert.equal(report.ok, false);
    assert.match(report.failure.message, pageCreated ? /fixture navigation failed/ : /controller unavailable/);
    return { calls, report };
  } finally {
    clearTimeout(timer);
    hooks.deregister();
    process.exitCode = old.exit;
    console.log = old.log;
    console.error = old.error;
    globalThis.fetch = old.fetch;
    delete globalThis.__laneFixture;
  }
}

for (const entry of ['runtime', 'file']) {
  test(entry + ' releases a fixture-owned idle engine even when page creation fails', async t => {
    const { calls, report } = await failedController(t, entry, {status: {ok:true, playingCount:0, trackIds:[]}});
    assert.equal(report.cleanupError, undefined);
    for (const key of ['context-end', 'browser-end', 'stop-helper', 'verify']) {
      assert.equal(calls.filter(x => x === key).length, 1, key);
    }
  });

  test(entry + ' never stops a borrowed helper or unrelated playback on navigation failure', async t => {
    const { calls } = await failedController(t, entry, {owned:false, pageCreated:true, status:{playingCount:1}});
    assert.equal(calls.includes('stop-helper'), false);
    assert.equal(calls.includes('stop-page'), false);
    assert.ok(calls.includes('dispose') && calls.includes('verify'));
  });

  test(entry + ' leaves active or unconfirmed helper alone and reports the cleanup hold', async t => {
    const idle = {ok:true, playingCount:0, trackIds:[]};
    for (const status of [{...idle, playingCount:1}, {ok:true}, {...idle, trackIds:['other']},
                          {...idle, mediaUris:['episode']}, {...idle, state:'Starting'}]) {
      const { calls, report } = await failedController(t, entry, {status});
      assert.equal(calls.includes('stop-helper'), false);
      assert.match(report.cleanupError, /playback|idle/);
      assert.ok(calls.includes('context-end') && calls.includes('browser-end') && calls.includes('verify'));
    }
  });
}
