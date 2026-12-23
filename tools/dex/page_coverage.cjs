// Preload: record Chromium page JS coverage from existing Playwright smokes. Writes to DEX_PAGE_COVERAGE.
const Module = require('module'); const fs = require('fs'); const path = require('path');
const OUT = process.env.DEX_PAGE_COVERAGE; const ROOT = process.env.DEX_PAGE_ROOT || process.cwd();
if (OUT) {
  const pages = new Set(); let n = 0;
  const start = (page) => { if (pages.has(page) || !page.coverage) return; pages.add(page);
    page.__cov = page.coverage.startJSCoverage({ resetOnNavigation: false, reportAnonymousScripts: false }).catch(() => {}); };
  const toFile = (url) => { try { const u = new URL(url);
      if (u.protocol === 'file:') return decodeURIComponent(u.pathname);
      if (/^https?:$/.test(u.protocol) && /^(127\.0\.0\.1|localhost)$/.test(u.hostname)) return path.join(ROOT, decodeURIComponent(u.pathname));
    } catch (_) {} return null; };
  const flush = async (page) => { if (!pages.has(page)) return; pages.delete(page);
    try { await page.__cov; const entries = await page.coverage.stopJSCoverage();
      const result = entries.map(e => ({ url: toFile(e.url), functions: e.functions })).filter(e => e.url);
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
    const close = b.close.bind(b); b.close = async (...a) => { await Promise.all([...pages].map(flush)); return close(...a); };
    return b; };
  const patch = (pw) => { const t = pw && pw.chromium; if (!t || t.__dexCov) return; t.__dexCov = 1;
    const l = t.launch.bind(t); t.launch = async (...a) => trackBrowser(await l(...a));
    const lp = t.launchPersistentContext.bind(t); t.launchPersistentContext = async (...a) => trackCtx(await lp(...a)); };
  const load = Module._load;
  Module._load = function (req, ...rest) { const m = load.call(this, req, ...rest);
    if (req === 'playwright' || req === 'playwright-core' || req === '@playwright/test') patch(m); return m; };
}
