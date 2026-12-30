'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require.resolve('../js/modules/ui/dashboard/unidex-view.core.helpers.index.js'), 'utf8');

function fixture(count = 3) {
    let renders = 0, builds = 0, complete;
    const state = {}, build = { dirty: true, builtAt: 1 };
    const api = {
        getBuildState: () => ({ ...build }),
        getStructureSummary: () => ({ builtAt: build.builtAt }),
        ensureFresh(options) {
            builds++;
            if (options.allowStale) return Promise.resolve({ builtAt: 1 });
            return new Promise((resolve, reject) => { complete = { resolve, reject }; });
        }
    };
    const window = {
        EveOS: { DatapackIndex: api }, eveState: { config: { viewMode: 'unidex' } },
        getLiveLinks: () => Array(count), renderDashboard: () => renders++
    };
    window.window = window;
    vm.runInNewContext(source, window);
    const helper = window.UnidexViewModules.createCoreIndexHelpers(state);
    return { window, build, start: helper.getDatapackStructureSummary, done: () => state.datapackIndexWarmPromise,
        finish: () => complete.resolve(), fail: () => complete.reject(Error('offline')), calls: () => [builds, renders] };
}

test('Unidex keeps the fallback while one real refresh is pending and paints the fresh snapshot once', async () => {
    const f = fixture();
    assert.equal(f.start().builtAt, 1);
    await new Promise(resolve => setImmediate(resolve));
    f.start();
    assert.deepEqual(f.calls(), [1, 0]);
    Object.assign(f.build, { dirty: false, builtAt: 2 });
    f.finish();
    await f.done();
    assert.equal(f.start().builtAt, 2);
    assert.deepEqual(f.calls(), [1, 1]);
});

test('an unreadable result, rejection, replaced owner or exit cannot feed another dashboard frame', async () => {
    for (const mode of ['stale', 'failed', 'replaced', 'exit']) {
        const f = fixture();
        f.start();
        if (mode === 'exit') f.window.eveState.config.viewMode = 'grid';
        if (mode === 'replaced') f.window.EveOS.DatapackIndex = {};
        if (mode !== 'stale') f.build.dirty = false;
        if (mode === 'failed') f.fail(); else f.finish();
        await f.done();
        assert.deepEqual(f.calls(), [1, 0], mode);
    }
    const large = fixture(3501);
    large.start();
    assert.deepEqual(large.calls(), [0, 0]);
});
