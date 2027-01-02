'use strict';
// A Playwright callback runs in Chromium, so Node's own V8 trace ends at the call.
// Pair a direct, inline call in a verified Node source with its exact browser script.
// Never infer execution from text alone or award the wrapper's top-level hit.
const path = require('node:path');
const {fileURLToPath} = require('node:url');

function callerSpan(wrapper, method, fn, sources) {
  const stack = {};
  Error.captureStackTrace(stack, wrapper);
  const caller = stack.stack.split('\n')[1]?.trim();
  const match = caller?.match(/^at (?:.*? \()?((?:file:|[A-Za-z]:[\\/]|\/).+):(\d+):(\d+)\)?$/);
  if (!match) return;
  const file = path.resolve(match[1].startsWith('file:') ? fileURLToPath(match[1]) : match[1]);
  const text = sources.get(file);
  if (!text) return;
  const callback = Function.prototype.toString.call(fn);
  const start = text.indexOf(callback);
  if (start < 0 || text.indexOf(callback, start + 1) !== -1) return;
  const before = text.slice(0, start);
  const call = new RegExp('\\.' + method + '\\s*\\(\\s*$').exec(before);
  if (!call) return;
  const prefix = before.slice(0, call.index + 1).split(/\r\n|[\n\r\u2028\u2029]/);
  if (prefix.length !== +match[2] || prefix.at(-1).length + 1 !== +match[3]) return;
  return { file, text, start, callback };
}

function observeCallbacks(page, sources, matchesSource) {
  const bindings = new Map();
  function submitted(wrapper, method, fn) {
    if (typeof fn !== 'function') return;
    const text = Function.prototype.toString.call(fn);
    const span = callerSpan(wrapper, method, fn, sources);
    const prior = bindings.get(text);
    if (!span || (prior && (prior.file !== span.file || prior.start !== span.start))) {
      bindings.set(text, { ambiguous: true });
    } else if (prior) prior.calls++;
    else bindings.set(text, { ...span, calls: 1, scripts: [] });
  }
  if (typeof page.url !== 'function') return () => [];
  for (const method of ['evaluate', 'evaluateHandle', 'waitForFunction']) {
    const original = page[method];
    if (typeof original !== 'function') continue;
    page[method] = function watched(...args) {
      try { submitted(watched, method, args[0]); } catch (_) { bindings.clear(); }
      return Reflect.apply(original, this, args);
    };
  }
  return entries => {
    const result = [];
    for (const entry of entries) {
      if (entry.url || !entry.source) continue;
      const raw = entry.source;
      const wrapped = raw.startsWith('(') && raw.endsWith(')');
      const binding = bindings.get(raw) || (wrapped && bindings.get(raw.slice(1,-1)));
      if (!binding || binding.ambiguous) continue;
      binding.scripts.push(entry);
    }
    for (const binding of bindings.values()) {
      if (binding.ambiguous || binding.scripts.length !== binding.calls) continue;
      const {file, start, text, callback} = binding;
      if (!matchesSource(file, text)) continue;
      for (const {source, functions} of binding.scripts) {
        const base = source === callback ? 0 : 1;
        const end = base + callback.length;
        const bodies = functions.slice(1);
        if (!bodies.some(({ranges: [r]}) => r && r.startOffset === base &&
            r.endOffset === end && r.count > 0)) continue;
        const shift = text.startsWith('\ufeff') ? 1 : 0;
        const mapped = bodies.map(({ranges}) => ({ ranges: ranges
          .filter(r => r.startOffset >= base && r.endOffset <= end && r.endOffset > r.startOffset)
          .map(r => ({startOffset: start - shift + r.startOffset - base, endOffset: start - shift + r.endOffset - base, count: r.count})) }));
        result.push({url: file, functions: mapped});
      }
    }
    return result;
  };
}

// A bundle-level hit and a smaller uncalled function can clip to identical
// offsets. Keep the innermost range, as in execution_observations.executed.
const clipRanges = (functions, start, end) => {
  const clipped = new Map();
  for (const fn of functions) for (const r of fn.ranges) {
    const a = Math.max(start, r.startOffset), b = Math.min(end, r.endOffset);
    if (b <= a) continue;
    const key = a + ':' + b, size = r.endOffset - r.startOffset, old = clipped.get(key);
    if (!old || size < old.size || (size === old.size && r.count > old.count))
      clipped.set(key, { startOffset: a - start, endOffset: b - start, count: r.count, size });
  }
  return [...clipped.values()].map(({ size, ...range }) => range);
};
module.exports = { observeCallbacks, clipRanges };
