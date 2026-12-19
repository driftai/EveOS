const test = require('node:test');
const assert = require('node:assert/strict');
const { createAdapter } = require('../app-targets/chatgpt-windows');

test('Dots read-only probe makes one same-window deeper read before legacy search', async () => {
  const w = { hwnd: 501, pid: 9001, title: 'ChatGPT', x: 0, y: 0, width: 1200, height: 900 };
  const controls = [
    { selector: 'dots-edit', type: 'Edit', name: 'Message', x: 320, y: 790, width: 800, height: 64, isKeyboardFocusable: true },
    { selector: 'dots-send', type: 'Button', name: 'Send', x: 1060, y: 800, width: 42, height: 42 }
  ];
  for (const [preFound, drift, omitted] of [
    [false, false, null], [true, false, null], [false, true, null],
    [false, false, 'pid'], [false, false, 'hwnd']
  ]) {
    const reads = [];
    const runner = { async runJson(args) {
      if(args[1]==='search') return {ok:false,json:{matches:[]}};
      assert.equal(args[1], 'inspect');
      const depth = +args[args.indexOf('--depth')+1]; reads.push(depth);
      assert.ok(args.includes('--hide-offscreen'));
      const observed = {...w, pid: depth === 20 && drift ? 9002 : 9001,
        elements: preFound || depth === 20 ? controls : []};
      if (depth === 20 && omitted) delete observed[omitted];
      return {ok:true,json:{windows:[observed]}};
    } };
    const read = await createAdapter({runner,platform:'win32'}).probeControls(w);
    assert.deepEqual(reads,preFound?[12]:[12,20]);
    assert.equal(read.composerSelector, drift || omitted ? '' : 'dots-edit');
    assert.equal(read.sendSelector, drift || omitted ? '' : 'dots-send');
    assert.equal(read.recoveredComposer, !drift && !omitted && !preFound);
  }
});
