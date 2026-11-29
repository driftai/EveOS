// Read-only presentation during an authenticated maintenance hold. No room data,
// private capability, playback control, or release authority is exposed here.
import crypto from 'node:crypto';
const script = `(() => {
  let delay = 2000, ready = 0, reloading = false;
  async function poll() {
    if (reloading) return;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 3000);
    try {
      const response = await fetch('/api/maintenance-status', {cache:'no-store', redirect:'error', signal:controller.signal});
      const status = response.ok ? await response.json() : null;
      if (status?.app === 'WatchFusion' && status.held === false) {
        if (++ready >= 2) { reloading = true; location.reload(); return; }
        delay = 2000;
      } else { ready = 0; delay = Math.min(15000, delay * 2); }
    } catch { ready = 0; delay = Math.min(15000, delay * 2); }
    finally { clearTimeout(timeout); }
    if (!reloading) setTimeout(poll, delay);
  }
  setTimeout(poll, delay);
})();`;
const style = `:root{color-scheme:dark}body{margin:0;background:#11151a;color:#e6edf3;font:16px system-ui,sans-serif;display:grid;min-height:100vh;place-items:center}main{max-width:30rem;padding:24px;text-align:center}h1{font-size:1.35rem;color:#67e8f9}p{line-height:1.55;color:#b9c4cf}`;
const hash = value => `'sha256-${crypto.createHash('sha256').update(value).digest('base64')}'`;
const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>WatchFusion maintenance</title><style>${style}</style></head><body><main role="status"><h1>WatchFusion maintenance</h1><p>The service is temporarily paused for maintenance. This page checks for availability automatically.</p><p>Keep this window open. Playback and room restoration depend on the recovery checks.</p></main><script>${script}</script></body></html>`;
export function handleMaintenanceSurface(req, res, target, held) {
  const read = req.method === 'GET' || req.method === 'HEAD';
  const end = (status, type, body, extra = {}) => {
    res.writeHead(status, {'Content-Type':type,'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Content-Length':Buffer.byteLength(body), ...extra});
    res.end(req.method === 'HEAD' ? undefined : body);
    return true;
  };
  if (target === '/api/maintenance-status' && read) return end(200,'application/json; charset=utf-8',JSON.stringify({app:'WatchFusion',held:held === true}));
  if (!held || target === '/api/health' || target === '/api/live/maintenance-unlink') return false;
  if (read && (target === '/' || target === '/index.html')) return end(503,'text/html; charset=utf-8',html,{'Retry-After':'5','Referrer-Policy':'no-referrer','Content-Security-Policy':`default-src 'none'; script-src ${hash(script)}; style-src ${hash(style)}; connect-src 'self'; base-uri 'none'; form-action 'none'`});
  return end(503,'application/json; charset=utf-8',JSON.stringify({error:'WatchFusion maintenance in progress.'}),{'Retry-After':'5'});
}
