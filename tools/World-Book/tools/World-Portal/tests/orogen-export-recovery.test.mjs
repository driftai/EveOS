import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('../outer/orogen/js/build-controls.js', import.meta.url), 'utf8')
    .replace(/^import .+;\r?\n/gm, '')
    .replace(/^export function /gm, 'function ');

for (const button of ['exportGo', 'exportAllGo']) {
    test(button + ' releases progress after rejection and lets the user retry', async () => {
        const handlers = new Map();
        const classes = new Set(['hidden']);
        const overlay = {
            addEventListener() {},
            classList: { add: value => classes.add(value), remove: value => classes.delete(value) },
            querySelector: () => ({ before: element => assert.equal(element, error) })
        };
        const error = { setAttribute() {} };
        const diagnostic = [];
        let shown = 0, hidden = 0, attempts = 0;
        const exportMap = async () => {
            if (++attempts === 1) throw new Error('encoder failure');
        };
        const context = {
            state: { isTouchDevice: false, climateComputed: true },
            exportMap,
            exportMapBatch: exportMap,
            console: { error: (...args) => diagnostic.push(args) },
            document: {
                addEventListener() {},
                createElement: () => error,
                getElementById: id => id === 'exportOverlay' ? overlay : {
                    value: id === 'exportWidth' ? '4096' : 'color',
                    options: [],
                    addEventListener: (event, handler) => handlers.set(id + ':' + event, handler)
                }
            }
        };
        const wireExport = vm.runInNewContext(source + '\nwireExport', context);
        wireExport({ onProgress() {}, showBuildOverlay: () => shown++, hideBuildOverlay: () => hidden++ });

        await handlers.get(button + ':click')();
        assert.equal(hidden, shown);
        assert.equal(classes.has('hidden'), false);
        assert.equal(error.hidden, false);
        assert.match(error.textContent, /Export failed/);
        assert.match(diagnostic[0][1].message, /encoder failure/);

        await handlers.get(button + ':click')();
        assert.equal(attempts, 2);
        assert.equal(hidden, 2);
        assert.equal(classes.has('hidden'), true);
        assert.equal(error.hidden, true);
        assert.equal(error.textContent, '');
    });
}
