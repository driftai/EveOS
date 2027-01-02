// Preload: record Chromium page JS coverage from existing Playwright smokes. Writes to DEX_PAGE_COVERAGE.
const Module = require('module'); const fs = require('fs'); const path = require('path');
const OUT = process.env.DEX_PAGE_COVERAGE; const ROOT = process.env.DEX_PAGE_ROOT || process.cwd();
if (OUT) {
  const {observeCallbacks, clipRanges} = require('./page_callbacks.cjs'), verified = new Map();
  const pages = new WeakMap(), extensionPackages = new WeakMap(), serviceContexts = new WeakSet(); let n = 0;
  const start = (page) => {
    if (pages.has(page) || !page.coverage) return pages.get(page)?.ready;
    const main = page.coverage.startJSCoverage({ resetOnNavigation: false, reportAnonymousScripts: true }).catch(() => {});
    const frames = new Map();
    const observe = frame => {
      if (!frame.parentFrame() || frames.has(frame) || !localURL(frame.url())) return;
      const forget = () => frames.delete(frame);
      frames.set(frame, attachFrame(page, frame, forget).catch(() => { forget(); return null; }));
    };
    const saved = [];
    const ready = Promise.all([main, installFrames(page, saved).catch(() => null)]).then(([, finish]) => {
      if (!finish) page.on('framenavigated', observe);
      return finish;
    });
    pages.set(page, { ready, frames, observe, saved, callbacks: observeCallbacks(page, verified, matchesSource) });
    const close = page.close.bind(page);
    page.close = async (...args) => { await flush(page); return close(...args); };
    return ready;
  };
  const localURL = url => {
    try {
      const u = new URL(url);
      return (u.protocol === 'file:' && !u.host) ||
        (/^https?:$/.test(u.protocol) && /^(127\.0\.0\.1|localhost)$/.test(u.hostname)) ||
        (u.protocol === 'chrome-extension:' && /^[a-p]{32}$/.test(u.hostname));
    } catch (_) { return false; }
  };
  // Chromium exposes out-of-process frames as separate targets. Same-process
  // frames have no independent session and stay covered by Playwright.
  const attachFrame = async (page, frame, forget) => {
    const client = await page.context().newCDPSession(frame);
    client.once?.('close', forget);
    try {
      await Promise.all([client.send('Profiler.enable'),
        client.send('Profiler.startPreciseCoverage', { callCount: true, detailed: true }),
        client.send('Debugger.enable')]);
      return client;
    } catch (error) { await client.detach(); throw error; }
  };
  const readScripts = async client => {
    try {
      const { result } = await client.send('Profiler.takePreciseCoverage');
      const scripts = await Promise.all(result.filter(s => localURL(s.url) && /\.[cm]?js$/i.test(new URL(s.url).pathname))
        .map(async script => {
          try {
            const { scriptSource } = await client.send('Debugger.getScriptSource', { scriptId: script.scriptId });
            return { url: script.url, source: scriptSource, functions: script.functions };
          } catch (_) { return null; }
        }));
      return scripts.filter(Boolean);
    } catch (_) { return []; }
  };
  const frameEntries = async pending => {
    const client = await pending;
    if (!client) return [];
    try { return await readScripts(client); }
    finally { await client.detach().catch(() => {}); }
  };
  // Wait for the child target before it runs its first script. A page CDP session
  // can address child sessions via Target messages without touching Playwright's
  // own debugger connection. Nested cross-site frames need their own auto-attach.
  const autoAttach = { autoAttach: true, waitForDebuggerOnStart: true, flatten: false, filter: [{ type: 'iframe' }, { type: 'worker' }] };
  const installFrames = async (page, saved) => {
    const root = await page.context().newCDPSession(page);
    if (!root.on) { await root.detach(); return null; }
    const active = new Set();
    const watch = parent => {
      const children = new Map();
      parent.on('Target.receivedMessageFromTarget', ({ sessionId, message }) => {
        children.get(sessionId)?.receive(JSON.parse(message));
      });
      parent.on('Target.detachedFromTarget', ({ sessionId }) => children.get(sessionId)?.close());
      parent.on('Target.attachedToTarget', ({ sessionId, waitingForDebugger, targetInfo }) => {
        const worker = targetInfo?.type === 'worker' || targetInfo?.type === 'service_worker';
        let seq = 0, closed = false;
        const pending = new Map(), listeners = new Map();
        const client = {
          on: (event, fn) => listeners.set(event, fn),
          send(method, params = {}) {
            if (closed) return Promise.reject(Error('Frame detached'));
            const id = ++seq;
            return new Promise((resolve, reject) => {
              pending.set(id, { resolve, reject });
              parent.send('Target.sendMessageToTarget', { sessionId, message: JSON.stringify({ id, method, params }) })
                .catch(error => { pending.delete(id); reject(error); });
            });
          },
          receive({ id, result, error, method, params }) {
            if (!id) return listeners.get(method)?.(params);
            const call = pending.get(id);
            pending.delete(id);
            if (error) call?.reject(Error(error.message)); else call?.resolve(result);
          },
          close() {
            closed = true;
            children.delete(sessionId);
            active.delete(client);
            for (const call of pending.values()) call.reject(Error('Frame detached'));
            pending.clear();
            listeners.get('close')?.();
          }
        };
        children.set(sessionId, client);
        active.add(client);
        const release = () => parent.send('Target.detachFromTarget', { sessionId }).catch(() => {});
        let latest = Promise.resolve();
        // Pagehide runs before Chromium destroys the target. Keep the isolated
        // world paused only until counters and exact sources have been copied.
        client.capture = () => latest = latest.then(async () => {
          if (worker) {
            saved.push(...await readScripts(client));
          } else {
            const { frameTree } = await client.send('Page.getFrameTree');
            if (localURL(frameTree.frame.url)) saved.push(...await readScripts(client));
          }
        }).catch(() => {});
        client.on('Debugger.paused', async ({ callFrames }) => {
          const timeout = setTimeout(release, 3000);
          try {
            if (callFrames[0]?.functionName === 'dexPageHide') await client.capture();
          } finally {
            clearTimeout(timeout);
            await client.send('Debugger.resume').catch(release);
          }
        });
        client.ready = (async () => {
          try {
            const coverage = [client.send('Profiler.enable'),
              client.send('Profiler.startPreciseCoverage', { callCount: true, detailed: true }),
              client.send('Debugger.enable')];
            if (!worker) coverage.push(watch(client), client.send('Page.enable'),
              client.send('Page.addScriptToEvaluateOnNewDocument', {
                runImmediately: true, worldName: 'dex-page-coverage',
                source: 'if ((' + localURL + ')(location.href)) addEventListener("pagehide", function dexPageHide(){ debugger; }, true);'
              }));
            await Promise.all(coverage);
          } finally {
            if (waitingForDebugger) await client.send('Runtime.runIfWaitingForDebugger');
          }
        })().catch(release);
      });
      const clear = () => { for (const child of children.values()) child.close(); };
      if (parent === root) root.once('close', clear); else parent.on('close', clear);
      return parent.send('Target.setAutoAttach', autoAttach);
    };
    try { await watch(root); }
    catch (_) { await root.detach().catch(() => {}); return null; }
    const ctx = page.context();
    const ownsServices = extensionPackages.has(ctx) && !serviceContexts.has(ctx);
    const attached = new Set();
    const attachServices = async () => {
      const hosts = new Set(ctx.serviceWorkers().map(w => new URL(w.url()).host));
      const { targetInfos } = await root.send('Target.getTargets');
      for (const target of targetInfos) {
        if (target.type !== 'service_worker' || !localURL(target.url) || attached.has(target.targetId)
            || new URL(target.url).protocol !== 'chrome-extension:' || !hosts.has(new URL(target.url).host)) continue;
        attached.add(target.targetId);
        try { await root.send('Target.attachToTarget', { targetId: target.targetId, flatten: false }); }
        catch (_) { attached.delete(target.targetId); }
      }
      await Promise.all([...active].map(c => c.ready));
    };
    const serviceReady = () => { void attachServices().catch(() => {}); };
    if (ownsServices) {
      serviceContexts.add(ctx);
      ctx.on('serviceworker', serviceReady);
      await attachServices().catch(() => {});
    }
    return async () => {
      if (ownsServices) ctx.off('serviceworker', serviceReady);
      try { await Promise.all([...active].map(async c => { await c.ready; await c.capture(); })); }
      finally {
        await root.detach().catch(() => {});
        if (ownsServices) serviceContexts.delete(ctx);
      }
    };
  };
  const sourceMode = (file, source) => {
    const prefix = path.resolve(ROOT) + path.sep;
    try {
      if (!source || !path.resolve(file).startsWith(prefix) || !fs.realpathSync(file).startsWith(prefix)) return null;
      const disk = fs.readFileSync(file, 'utf8');
      if (disk === source) return disk.startsWith('\ufeff') ? 'bom' : 'exact';
      return disk.startsWith('\ufeff') && disk.slice(1) === source ? 'stripped' : null;
    } catch (_) { return null; }
  };
  const matchesSource = (file, source) => sourceMode(file, source) !== null;
  const nodeOut = process.env.NODE_V8_COVERAGE; if (nodeOut) {
    const session = new (require('node:inspector').Session)(), exact = new Set(), bom = new Set();
    try {
      session.connect();
      session.on('Debugger.scriptParsed', ({params: {url, scriptId}}) => {
        try {
          exact.delete(String(scriptId)); bom.delete(String(scriptId)); if (!url || url.startsWith('node:')) return;
          const file = url.startsWith('file:') ? require('node:url').fileURLToPath(url) : path.resolve(ROOT, url);
          if (!file.startsWith(path.resolve(ROOT) + path.sep) || /[\\/]node_modules[\\/]/.test(file) || !/\.[cm]?js$/i.test(file)) return;
          session.post('Debugger.getScriptSource', {scriptId}, (error, result) => {
            const mode = !error && sourceMode(file, result?.scriptSource);
            if (!mode) return;
            exact.add(String(scriptId)); if (mode === 'bom') bom.add(String(scriptId));
            if (/^tools[\\/]/.test(path.relative(ROOT, file))) verified.set(file, result.scriptSource);
          });
        } catch (_) {}
      });
      session.post('Debugger.enable');
      process.on('exit', () => {
        try {
          const id = require('node:worker_threads').threadId, payload = bom.size ? { ids: [...exact], bom: [...bom] } : [...exact];
          fs.writeFileSync(path.join(nodeOut, 'sources-node-' + process.pid + '-' + id + '.json'), JSON.stringify(payload));
        } catch (_) {} finally { try { session.disconnect(); } catch (_) {} }
      });
    } catch (_) { try { session.disconnect(); } catch (_) {} }
  }
  // Loopback services share URL paths and use variable ports. Require one exact source.
  const uniqueMatch = (dirs, name, source) => {
    const matches = dirs.map(dir => path.join(ROOT, dir, name)).filter(file => matchesSource(file, source));
    return matches.length === 1 ? matches[0] : null;
  };
  const assetFile = (name, source) => uniqueMatch(name.startsWith('js/')
    ? ['assets', 'tools/World-Book/app/assets', 'tools/World-Book/tools/World-Portal/assets']
    : ['assets', 'tools/Piano-Auto-Player/web'], name, source);
  const publicFile = (name, source) => uniqueMatch(
    ['', 'tools/Nexus-Browser/public', 'tools/WatchFusion/public', 'tools/NovaWatch'], name, source);
  // Only the explicitly loaded disposable test package may bind an extension URL.
  const extensionPackage = options => {
    const args = options?.args || [];
    const loads = args.filter(a => a.startsWith('--load-extension='));
    if (loads.length !== 1) return null;
    const dir = path.resolve(loads[0].slice('--load-extension='.length));
    const fixture = path.resolve(ROOT, 'data/runtime/smoke-results/extension-browser') + path.sep;
    if (!dir.startsWith(fixture) || path.basename(dir) !== 'package'
        || !args.includes('--disable-extensions-except=' + dir)) return null;
    try { return fs.realpathSync(dir) === dir ? dir : null; } catch (_) { return null; }
  };
  const extensionFile = (ctx, u, source) => {
    const dir = extensionPackages.get(ctx), basis = ctx?.__dexExtensionSource;
    if (!dir || !basis || !ctx.serviceWorkers?.().some(w => new URL(w.url()).host === u.host)) return null;
    const name = decodeURIComponent(u.pathname).slice(1);
    if (!/^(?:[\w.-]+\/)*[\w.-]+\.[cm]?js$/i.test(name) || name.split('/').some(s => s === '..' || s === '.')) return null;
    const registry = JSON.parse(fs.readFileSync(path.join(ROOT, 'extension/modules.json'), 'utf8')).modules;
    let base = basis, rel = name;
    if (basis === 'extension' && name.startsWith('modules/')) {
      const [, id, ...parts] = name.split('/');
      base = registry.find(m => m.id === id)?.source;
      rel = parts.join('/');
    } else if (basis !== 'extension' && !registry.some(m => m.source === basis)) return null;
    if (!base) return null;
    const packaged = path.join(dir, name), original = path.join(ROOT, base, rel);
    return matchesSource(packaged, source) && matchesSource(original, source) ? original : null;
  };
  const toFile = ({ url, source }, ctx) => {
    try {
      // V8 can omit a Playwright path label containing spaces.
      if (!url || path.isAbsolute(url)) {
        const label = /\n\/\/# sourceURL=([^\r\n]+\.[cm]?js)$/i.exec(source);
        if (!label || (url && url !== label[1]) || !path.isAbsolute(label[1])) return null;
        return matchesSource(label[1], source.slice(0, label.index)) ? label[1] : null;
      }
      if (!localURL(url)) return null;
      const u = new URL(url);
      let file;
      if (u.protocol === 'chrome-extension:') return extensionFile(ctx, u, source);
      if (u.protocol === 'file:') file = require('url').fileURLToPath(u);
      else {
        const pathname = decodeURIComponent(u.pathname);
        const asset = /^\/assets\/((?:js\/(?:[\w-]+\/)*)?[\w.-]+\.[cm]?js)$/i.exec(pathname);
        if (asset) return assetFile(asset[1], source);
        const pub = /^\/((?:[\w-]+\/)*[\w.-]+\.[cm]?js)$/i.exec(pathname);
        if (pub) return publicFile(pub[1], source);
        file = path.join(ROOT, pathname);
      }
      if (!matchesSource(file, source)) return null;
      return file;
    } catch (_) { return null; }
  };
  const watchFusionEntries = ({ source, functions }) => {
    // Never execute the server to obtain a manifest. Accept only its literal
    // list, full byte-for-byte concatenation and matching runtime build stamp.
    try {
      const root = path.join(ROOT, 'tools/WatchFusion');
      const server = fs.readFileSync(path.join(root, 'src/server/static-files.js'), 'utf8');
      const list = /const clientFiles\s*=\s*\[([^\]]+)\];/.exec(server)?.[1];
      if (!list) return [];
      const names = list.split(',').map(s => /^\s*'((?:client\/)?[\w-]+\.js)'\s*$/.exec(s)?.[1]);
      if (names.includes(undefined) || new Set(names).size !== names.length) return [];
      const files = names.map(name => path.join(root, 'public', name));
      const parts = files.map(file => fs.readFileSync(file, 'utf8'));
      if (parts.some(p => !p)) return [];
      const body = parts.join('\n\n') + '\n';
      const id = require('node:crypto').createHash('sha256').update('\0' + body).digest('hex').slice(0, 40);
      const prefix = 'window.WatchFusionRoomBuild="wf-rc' + id + '";\n';
      if (source !== prefix + body) return [];
      let cursor = prefix.length;
      return files.map((url, i) => {
        const end = cursor + parts[i].length;
        const ranges = clipRanges(functions, cursor, end);
        cursor = end + 2;
        return { url, functions: [{ ranges }] };
      });
    } catch (_) { return []; }
  };
  const flush = async (page) => {
    const state = pages.get(page);
    if (!state) return;
    pages.delete(page);
    try {
      const finish = await state.ready;
      page.off('framenavigated', state.observe);
      if (finish) await finish();
      const parts = await Promise.all([page.coverage.stopJSCoverage().catch(() => []),
        state.saved, ...Array.from(state.frames.values(), frameEntries)]);
      const dropBom = fns => fns.map(fn => ({ ...fn, ranges: fn.ranges.filter(r => r.endOffset > 1)
        .map(r => ({ ...r, startOffset: Math.max(0, r.startOffset - 1), endOffset: r.endOffset - 1 })) }));
      const result = parts.flatMap(entries => entries.flatMap(e => {
        if (e.source?.startsWith('window.WatchFusionRoomBuild=') && localURL(e.url)
            && new URL(e.url).pathname === '/app.js') return watchFusionEntries(e);
        const url = toFile(e, page.context());
        return url ? [{ url, functions: e.source?.startsWith('\ufeff') ? dropBom(e.functions) : e.functions }] : [];
      }));
      try { result.push(...state.callbacks(parts[0])); } catch (_) {}
      if (result.length) { fs.mkdirSync(OUT, { recursive: true });
        fs.writeFileSync(path.join(OUT, `page-${process.pid}-${Date.now()}-${n++}.json`), JSON.stringify({ result })); }
    } catch (_) {} };
  const trackCtx = async (ctx) => { if (!ctx || ctx.__dexCov) return ctx; ctx.__dexCov = 1;
    ctx.on('page', start);
    if (ctx.newPage) {
      const open = ctx.newPage.bind(ctx);
      ctx.newPage = async (...args) => { const page = await open(...args); await start(page); return page; };
    }
    const close = ctx.close.bind(ctx); ctx.close = async (...a) => { await Promise.all(ctx.pages().map(flush)); return close(...a); };
    await Promise.all(ctx.pages().map(start));
    return ctx; };
  const trackBrowser = async (b) => { if (!b || b.__dexCov) return b; b.__dexCov = 1;
    const nc = b.newContext.bind(b); b.newContext = async (...a) => trackCtx(await nc(...a));
    const np = b.newPage.bind(b); b.newPage = async (...a) => { const p = await np(...a); await trackCtx(p.context()); await start(p); return p; };
    await Promise.all(b.contexts().map(trackCtx));
    const close = b.close.bind(b); b.close = async (...a) => { await Promise.all(b.contexts().flatMap(ctx => ctx.pages()).map(flush)); return close(...a); };
    return b; };
  const patch = (pw) => { const t = pw && pw.chromium; if (!t || t.__dexCov) return; t.__dexCov = 1;
    const l = t.launch.bind(t); t.launch = async (...a) => trackBrowser(await l(...a));
    const lp = t.launchPersistentContext.bind(t); t.launchPersistentContext = async (...a) => {
      const ctx = await lp(...a), owned = extensionPackage(a[1]);
      if (owned) extensionPackages.set(ctx, owned);
      return trackCtx(ctx);
    }; };
  const load = Module._load;
  Module._load = function (req, ...rest) { const m = load.call(this, req, ...rest);
    // Node's ESM wrapper imports the CommonJS entry by absolute filename.
    const pwEntry = path.isAbsolute(req) && /[\\/]node_modules[\\/](?:playwright(?:-core)?|@playwright[\\/]test)[\\/]index\.js$/i.test(req);
    if (pwEntry || req === 'playwright' || req === 'playwright-core' || req === '@playwright/test') patch(m); return m; };
}
// Files a check reads (fixtures, HTML, config) belong to its footprint as much as code it runs.
// Per-file carried passes under `node --test`: each test file runs in its own child process, which is
// one qualification unit (module-scope state is shared by its tests). A carried file exits passing
// before loading; a file that runs reports its outcome, and the observer maps its coverage by pid.
const CASES = process.env.DEX_CASE_STATE;
if (CASES && process.env.NODE_TEST_CONTEXT && process.argv[1]) {
  const rel = path.relative(ROOT, path.resolve(process.argv[1])).split(path.sep).join('/');
  if (!rel.startsWith('..') && !path.isAbsolute(rel)) {
    const unit = 'node:' + rel; let carry = [];
    try { carry = JSON.parse(fs.readFileSync(path.join(CASES, 'carry.json'), 'utf8')); } catch (_) {}
    const write = (row) => { try { fs.writeFileSync(path.join(CASES, `cases-node-${process.pid}.json`), JSON.stringify(row)); } catch (_) {} };
    if (carry.includes(unit)) { write({ cases: {}, carried: 1, ran: 0 }); process.exit(0); }
    process.on('exit', (code) => write({ cases: { [unit]: { files: [], reads: [], pid: process.pid,
      outcome: code === 0 ? 'pass' : 'fail' } }, carried: 0, ran: 1 }));
  }
}
const READS = process.env.DEX_OBSERVE_READS;
if (READS) {
  const seen = new Set(); const prefix = ROOT.endsWith(path.sep) ? ROOT : ROOT + path.sep;
  const rel = (file) => { try { if (typeof file !== 'string' && !(file instanceof URL)) return null;
    const full = path.resolve(file instanceof URL ? require('url').fileURLToPath(file) : file);
    return full.startsWith(prefix) ? full.slice(prefix.length).split(path.sep).join('/') : null; } catch (_) { return null; } };
  const note = (file) => { const r = rel(file); if (r) seen.add(r); };
  for (const name of ['readFileSync', 'readFile', 'createReadStream', 'openSync', 'open', 'copyFileSync', 'copyFile']) {
    const original = fs[name]; if (typeof original !== 'function') continue;
    fs[name] = function (file, ...rest) { note(file); return original.call(this, file, ...rest); };
  }
  for (const name of ['readFile', 'open', 'copyFile']) {
    const original = fs.promises[name];
    fs.promises[name] = function (file, ...rest) { note(file); return original.call(this, file, ...rest); };
  }
  // Listing a folder or asking Git for files makes a newly added file an input; an outside host makes
  // the check nondeterministic, so it never carries.
  const listed = (dir) => { const r = rel(dir); if (r) seen.add('dir:' + r); };
  for (const name of ['readdirSync', 'readdir', 'opendirSync', 'opendir']) {
    const original = fs[name]; if (typeof original !== 'function') continue;
    fs[name] = function (dir, ...rest) { listed(dir); return original.call(this, dir, ...rest); };
  }
  const readdir = fs.promises.readdir;
  fs.promises.readdir = function (dir, ...rest) { listed(dir); return readdir.call(this, dir, ...rest); };
  const cp = require('child_process');
  const rootNorm = path.resolve(ROOT);
  const normCase = (v) => (process.platform === 'win32' ? v.toLowerCase() : v);
  const rootKey = normCase(rootNorm);
  const inRoot = (p) => { try { if (!p) return false; const k = normCase(path.resolve(String(p)));
    return k === rootKey || k.startsWith(rootKey + path.sep); } catch (_) { return true; } };
  const gitHitsRoot = (command, rest) => { try {
    const opts = rest.find((a) => a && typeof a === 'object' && !Array.isArray(a)) || {};
    const toks = (Array.isArray(rest[0]) ? rest[0] : String(command || '').split(/\s+/).slice(1)).map(String);
    const sig = toks.join(' ');
    if (sig === '--version' || sig === 'var GIT_SHELL_PATH' || sig === 'rev-parse --local-env-vars') return false;
    const cwdRaw = opts.cwd instanceof URL ? require('url').fileURLToPath(opts.cwd) : opts.cwd;
    let cur = cwdRaw ? path.resolve(String(cwdRaw)) : process.cwd(), i = 0;
    while (i + 1 < toks.length && toks[i] === '-C') { cur = path.resolve(cur, toks[i + 1]); i += 2; }
    if (inRoot(cur)) return true;
    const env = opts.env || process.env;
    for (const k of ['GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE']) if (env[k] && inRoot(env[k])) return true;
    for (const t of toks.slice(i)) {
      const v = /^--(?:git-dir|work-tree)=/.test(t) ? t.slice(t.indexOf('=') + 1) : t;
      if (v && !v.startsWith('-') && (normCase(v.replace(/\//g, path.sep)).includes(rootKey) || inRoot(path.resolve(cur, v)))) return true; }
    return false;
  } catch (_) { return true; } };
  for (const name of ['spawn', 'spawnSync', 'exec', 'execSync', 'execFile', 'execFileSync']) {
    const original = cp[name];
    const wrapped = function (command, ...rest) {
      const words = [command, ...(Array.isArray(rest[0]) ? rest[0] : [])].join(' ');
      if (/(^|[\\/\s])git(\.exe)?(\s|$)/.test(words) && gitHitsRoot(command, rest)) seen.add('git:');
      return original.call(this, command, ...rest); };
    for (const key of Object.getOwnPropertySymbols(original)) wrapped[key] = original[key];  // promisify.custom
    cp[name] = wrapped;
  }
  const net = require('net'); const connect = net.Socket.prototype.connect;
  net.Socket.prototype.connect = function (...args) {
    const o = args[0] && typeof args[0] === 'object' ? args[0] : { host: typeof args[1] === 'string' ? args[1] : undefined };
    const host = o.host || 'localhost';
    if (!o.path && !/^(localhost|127\.|::1$|0\.0\.0\.0$|\[::1\]$)/.test(host)) seen.add('net:' + host);
    return connect.apply(this, args); };
  Module.syncBuiltinESMExports();  // ES module named imports (import { readFileSync } from 'fs') see the hooks.
  process.on('exit', () => { if (!seen.size) return; try { fs.mkdirSync(READS, { recursive: true });
    fs.writeFileSync(path.join(READS, `reads-node-${process.pid}.json`), JSON.stringify([...seen])); } catch (_) {} });
}
