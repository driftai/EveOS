'use strict';

const DEFAULT_NOVAWATCH_PORT = 9091;
const DEFAULT_PROBE_TIMEOUT_MS = 1200;
const MAX_PROBE_BODY_BYTES = 4096;
const LOOPBACK_REMOTE = new Set(['127.0.0.1', '::1', '::ffff:127.0.0.1']);
const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]', '::1']);
const SAFE_STATE_TOKEN = /^[a-z0-9_-]{1,32}$/i;

function resolvePort(raw, fallback) {
  const value = Number(raw);
  return Number.isInteger(value) && value >= 1 && value <= 65535 ? value : fallback;
}

function validateLoopbackToolUrl(raw) {
  if (typeof raw !== 'string' || !raw.trim() || raw.length > 512) {
    return { ok: false, error: 'A loopback http:// URL is required.' };
  }
  let parsed;
  try {
    parsed = new URL(raw.trim());
  } catch {
    return { ok: false, error: 'Invalid tool URL.' };
  }
  if (parsed.protocol !== 'http:') {
    return { ok: false, error: 'External tools must use local http:// loopback URLs.' };
  }
  if (parsed.username || parsed.password) {
    return { ok: false, error: 'Credentials are not allowed in external tool URLs.' };
  }
  const hostname = parsed.hostname.toLowerCase();
  if (!LOOPBACK_HOSTS.has(hostname)) {
    return { ok: false, error: 'Only loopback hosts (127.0.0.1 or localhost) are allowed.' };
  }
  const port = Number(parsed.port || 80);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    return { ok: false, error: 'Invalid loopback port.' };
  }
  const normalizedHost = hostname === '::1' ? '[::1]' : hostname;
  return {
    ok: true,
    url: parsed.href,
    origin: `http://${normalizedHost}:${port}`,
    host: `${normalizedHost}:${port}`,
    port
  };
}

function defaultExternalTools(env = process.env) {
  const novaWatchPort = resolvePort(env?.NOVAWATCH_PORT, DEFAULT_NOVAWATCH_PORT);
  return Object.freeze([
    Object.freeze({
      id: 'novawatch',
      eyebrow: 'EVEOS / EXTERNAL TOOLS',
      name: 'NovaWatch',
      description: 'Watch Nova’s visible activity through Nexus Browser. Send Now is manual. Recurring continuation is separately authorized and bounded.',
      url: `http://127.0.0.1:${novaWatchPort}/`,
      healthPath: '/api/status',
      category: 'activity-monitor',
      builtIn: true
    })
  ]);
}

function summarizeToolStatus(payload) {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    return { monitoring: null, targetLocked: null, summary: 'Online' };
  }
  if (payload.monitoring === true) {
    const locked = payload.targetLocked === true;
    const state = typeof payload.state === 'string' && SAFE_STATE_TOKEN.test(payload.state)
      ? payload.state : 'monitoring';
    return {
      monitoring: true,
      targetLocked: locked,
      summary: `Online · Monitoring (${locked ? 'target locked' : 'unlocked'}, ${state})`
    };
  }
  if (payload.monitoring === false) {
    return { monitoring: false, targetLocked: false, summary: 'Online · Monitoring off' };
  }
  return { monitoring: null, targetLocked: null, summary: 'Online' };
}

function safeHealthPath(raw) {
  if (typeof raw !== 'string' || !raw.trim()) return '/';
  const value = raw.trim();
  if (!value.startsWith('/') || value.startsWith('//') || value.length > 200) return '/';
  return value;
}

async function probeExternalTool(tool, { fetchImpl = globalThis.fetch, timeoutMs = DEFAULT_PROBE_TIMEOUT_MS } = {}) {
  const validated = validateLoopbackToolUrl(tool?.url);
  const descriptor = {
    id: String(tool?.id || 'external-tool'),
    eyebrow: String(tool?.eyebrow || 'EVEOS / EXTERNAL TOOLS'),
    name: String(tool?.name || 'External Tool'),
    description: String(tool?.description || ''),
    url: validated.ok ? validated.url : '',
    host: validated.ok ? validated.host : '',
    port: validated.ok ? validated.port : null,
    healthPath: safeHealthPath(tool?.healthPath),
    category: String(tool?.category || 'external-tool'),
    builtIn: tool?.builtIn === true
  };
  if (!validated.ok) {
    return { ...descriptor, online: false, statusCode: null, monitoring: null, targetLocked: null, summary: validated.error };
  }
  if (typeof fetchImpl !== 'function') {
    return { ...descriptor, online: false, statusCode: null, monitoring: null, targetLocked: null, summary: 'Probe unavailable' };
  }
  const probeUrl = new URL(descriptor.healthPath, validated.origin);
  if (probeUrl.origin !== validated.origin) {
    return { ...descriptor, online: false, statusCode: null, monitoring: null, targetLocked: null, summary: 'Invalid health path' };
  }
  try {
    const response = await fetchImpl(probeUrl.href, {
      method: 'GET',
      redirect: 'error',
      signal: typeof AbortSignal?.timeout === 'function' ? AbortSignal.timeout(timeoutMs) : undefined,
      headers: { Accept: 'application/json, text/html;q=0.8' }
    });
    let summary = { monitoring: null, targetLocked: null, summary: response.ok ? 'Online' : `HTTP ${response.status}` };
    const contentType = String(response.headers?.get?.('content-type') || '');
    if (response.ok && contentType.includes('application/json')) {
      try {
        summary = summarizeToolStatus(await response.json());
      } catch {}
    }
    return { ...descriptor, online: response.ok, statusCode: response.status, ...summary };
  } catch {
    return {
      ...descriptor,
      online: false,
      statusCode: null,
      monitoring: null,
      targetLocked: null,
      summary: `Offline · ${validated.host} not responding`
    };
  }
}

function sendJson(res, statusCode, payload) {
  if (res.writableEnded) return;
  res.writeHead(statusCode, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
  res.end(JSON.stringify(payload));
}

function isLoopbackRequest(req) {
  const remote = String(req.socket?.remoteAddress || '');
  return !remote || LOOPBACK_REMOTE.has(remote);
}

function readJsonBody(req) {
  return new Promise((resolve, reject) => {
    let raw = '';
    req.on('data', (chunk) => {
      raw += chunk;
      if (raw.length > MAX_PROBE_BODY_BYTES) reject(new Error('Request body too large'));
    });
    req.on('end', () => {
      try {
        const parsed = raw ? JSON.parse(raw) : {};
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) reject(new Error('JSON object required'));
        else resolve(parsed);
      } catch {
        reject(new Error('Invalid JSON body'));
      }
    });
    req.on('error', reject);
  });
}

function createExternalToolsHandler({ tools, env = process.env, probe = probeExternalTool } = {}) {
  const registered = () => (Array.isArray(tools) ? tools : defaultExternalTools(env));

  return function handleExternalToolsHttp(req, res, url) {
    if (url.pathname === '/external-tools/status' && req.method === 'GET') {
      if (!isLoopbackRequest(req)) { sendJson(res, 403, { ok: false, error: 'Loopback only' }); return true; }
      Promise.all(registered().map((tool) => probe(tool))).then((results) => {
        sendJson(res, 200, { ok: true, checkedAt: new Date().toISOString(), tools: results });
      }, () => {
        sendJson(res, 503, { ok: false, error: 'External tool status unavailable' });
      });
      return true;
    }
    if (url.pathname === '/external-tools/probe' && req.method === 'POST') {
      if (!isLoopbackRequest(req)) { sendJson(res, 403, { ok: false, error: 'Loopback only' }); return true; }
      readJsonBody(req).then(async (body) => {
        const check = validateLoopbackToolUrl(body.url);
        if (!check.ok) { sendJson(res, 400, { ok: false, error: check.error }); return; }
        const result = await probe({
          id: String(body.id || 'custom'),
          name: String(body.name || 'External Tool'),
          url: check.url,
          healthPath: safeHealthPath(body.healthPath)
        });
        sendJson(res, 200, { ok: true, tool: result });
      }, (error) => {
        sendJson(res, 400, { ok: false, error: error.message || 'Invalid request' });
      });
      return true;
    }
    return false;
  };
}

module.exports = {
  DEFAULT_NOVAWATCH_PORT,
  resolvePort,
  validateLoopbackToolUrl,
  defaultExternalTools,
  summarizeToolStatus,
  probeExternalTool,
  createExternalToolsHandler
};
