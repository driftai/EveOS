// Preload: record Chromium page JS coverage from existing Playwright smokes. Writes to DEX_PAGE_COVERAGE.
const Module = require('module'); const fs = require('fs'); const path = require('path');
const OUT = process.env.DEX_PAGE_COVERAGE; const ROOT = process.env.DEX_PAGE_ROOT || process.cwd();
if (OUT) {
  const pages = new WeakMap(); let n = 0;
  const start = (page) => {
    if (pages.has(page) || !page.coverage) return;
    const ready = page.coverage.startJSCoverage({ resetOnNavigation: false, reportAnonymousScripts: false }).catch(() => {});
    const frames = new Map();
    const observe = frame => {
      if (!frame.parentFrame() || frames.has(frame) || !localURL(frame.url())) return;
      const forget = () => frames.delete(frame);
      frames.set(frame, attachFrame(page, frame, forget).catch(() => { forget(); return null; }));
    };
    page.on('framenavigated', observe);
    pages.set(page, { ready, frames, observe });
    const close = page.close.bind(page);
    page.close = async (...args) => { await flush(page); return close(...args); };
  };
  const localURL = url => {
    try {
      const u = new URL(url);
      return (u.protocol === 'file:' && !u.host) ||
        (/^https?:$/.test(u.protocol) && /^(127\.0\.0\.1|localhost)$/.test(u.hostname));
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
  const frameEntries = async pending => {
    const client = await pending;
    if (!client) return [];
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
    finally { await client.detach().catch(() => {}); }
  };
  // The Piano server mounts its web directory at /assets/ on a variable port.
  // Other loopback services share that URL space. Only credit a unique source match.
  const assetFile = (name, source) => {
    if (!source) return null;
    const matches = ['assets', 'tools/Piano-Auto-Player/web'].map(dir => path.join(ROOT, dir, name))
      .filter(file => {
        try { return fs.existsSync(file) && fs.readFileSync(file, 'utf8') === source; }
        catch (_) { return false; }
      });
    return matches.length === 1 ? matches[0] : null;
  };
  const toFile = ({ url, source }, verify) => {
    try {
      if (!localURL(url)) return null;
      const u = new URL(url);
      let file;
      if (u.protocol === 'file:') file = require('url').fileURLToPath(u);
      else {
        const pathname = decodeURIComponent(u.pathname);
        const asset = /^\/assets\/([\w.-]+\.m?js)$/i.exec(pathname);
        if (asset) return assetFile(asset[1], source);
        file = path.join(ROOT, pathname);
      }
      if (verify && (!path.resolve(file).startsWith(path.resolve(ROOT) + path.sep)
          || fs.readFileSync(file, 'utf8') !== source)) return null;
      return file;
    } catch (_) { return null; }
  };
  const flush = async (page) => {
    const state = pages.get(page);
    if (!state) return;
    pages.delete(page);
    page.off('framenavigated', state.observe);
    try {
      const parts = await Promise.all([state.ready.then(() => page.coverage.stopJSCoverage()).catch(() => []),
        ...Array.from(state.frames.values(), frameEntries)]);
      const result = parts.flatMap((entries, i) => entries.map(e => ({
        url: toFile(e, i > 0), functions: e.functions
      }))).filter(e => e.url);
      if (result.length) { fs.mkdirSync(OUT, { recursive: true });
        fs.writeFileSync(path.join(OUT, `page-${process.pid}-${Date.now()}-${n++}.json`), JSON.stringify({ result })); }
    } catch (_) {} };
  const trackCtx = (ctx) => { if (!ctx || ctx.__dexCov) return ctx; ctx.__dexCov = 1;
    ctx.pages().forEach(start); ctx.on('page', start);
    const close = ctx.close.bind(ctx); ctx.close = async (...a) => { await Promise.all(ctx.pages().map(flush)); return close(...a); };
    return ctx; };
  const trackBrowser = (b) => { if (!b || b.__dexCov) return b; b.__dexCov = 1;
    const nc = b.newContext.bind(b); b.newContext = async (...a) => trackCtx(await nc(...a));
    const np = b.newPage.bind(b); b.newPage = async (...a) => { const p = await np(...a); trackCtx(p.context()); start(p); return p; };
    b.contexts().forEach(trackCtx);
    const close = b.close.bind(b); b.close = async (...a) => { await Promise.all(b.contexts().flatMap(ctx => ctx.pages()).map(flush)); return close(...a); };
    return b; };
  const patch = (pw) => { const t = pw && pw.chromium; if (!t || t.__dexCov) return; t.__dexCov = 1;
    const l = t.launch.bind(t); t.launch = async (...a) => trackBrowser(await l(...a));
    const lp = t.launchPersistentContext.bind(t); t.launchPersistentContext = async (...a) => trackCtx(await lp(...a)); };
  const load = Module._load;
  Module._load = function (req, ...rest) { const m = load.call(this, req, ...rest);
    if (req === 'playwright' || req === 'playwright-core' || req === '@playwright/test') patch(m); return m; };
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
