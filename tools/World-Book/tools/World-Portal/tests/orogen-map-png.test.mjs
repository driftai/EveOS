import assert from 'node:assert/strict';
import test from 'node:test';
import { downloadCanvasPng } from '../outer/orogen/js/map-png.js';

test('a missing PNG fails the export and releases single and reusable canvases', async () => {
    for (const reuseCanvas of [false, true]) {
        const canvas = {
            width: 64,
            height: 32,
            toBlob(callback, mime) {
                assert.equal(mime, 'image/png');
                queueMicrotask(() => callback(null));
            }
        };
        await assert.rejects(downloadCanvasPng(canvas, 'map.png', { reuseCanvas }), /did not produce a PNG/);
        assert.deepEqual([canvas.width, canvas.height], [0, 0]);
    }
});

test('successful encoding downloads the original blob and retains only the batch canvas', async t => {
    const blob = new Blob(['example'], { type: 'image/png' });
    const urls = [];
    t.mock.method(URL, 'createObjectURL', value => {
        assert.equal(value, blob);
        return 'blob:map';
    });
    t.mock.method(URL, 'revokeObjectURL', value => urls.push(value));
    t.mock.method(globalThis, 'setTimeout', (callback, delay) => {
        assert.equal(delay, 5000);
        callback();
    });
    const link = { click: t.mock.fn() };
    Object.defineProperty(globalThis, 'document', {
        configurable: true,
        value: { createElement: name => {
            assert.equal(name, 'a');
            return link;
        } }
    });
    t.after(() => { delete globalThis.document; });

    for (const reuseCanvas of [false, true]) {
        const canvas = { width: 64, height: 32, toBlob: callback => callback(blob) };
        await downloadCanvasPng(canvas, 'colormap.png', { reuseCanvas });
        assert.deepEqual([canvas.width, canvas.height], reuseCanvas ? [64, 32] : [0, 0]);
        assert.equal(link.href, 'blob:map');
        assert.equal(link.download, 'colormap.png');
    }
    assert.equal(link.click.mock.callCount(), 2);
    assert.deepEqual(urls, ['blob:map', 'blob:map']);
});
