(() => {
  'use strict';

  const STORAGE_KEY = 'browser-ai-bridge.external-tools.v1';
  const POLL_MS = 15000;
  const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]', '::1']);
  const FALLBACK_TOOLS = Object.freeze([
    Object.freeze({
      id: 'novawatch',
      eyebrow: 'EVEOS / EXTERNAL TOOLS',
      name: 'NovaWatch',
      description: 'Watch Nova’s visible activity through Nexus Browser. Send Now is manual. Recurring continuation is separately authorized and bounded.',
      url: 'http://127.0.0.1:9091/',
      healthPath: '/api/status',
      category: 'activity-monitor',
      builtIn: true,
      manageable: true
    })
  ]);

  function validateLoopbackUrl(raw) {
    if (typeof raw !== 'string' || !raw.trim() || raw.length > 512) {
      return { ok: false, error: 'Enter a local http://127.0.0.1:<port>/ URL.' };
    }
    let parsed;
    try { parsed = new URL(raw.trim()); } catch { return { ok: false, error: 'Invalid URL.' }; }
    if (parsed.protocol !== 'http:') return { ok: false, error: 'Only local http:// loopback URLs are allowed.' };
    if (parsed.username || parsed.password) return { ok: false, error: 'Credentials are not allowed in tool URLs.' };
    if (!LOOPBACK_HOSTS.has(parsed.hostname.toLowerCase())) {
      return { ok: false, error: 'Only 127.0.0.1 or localhost URLs are allowed.' };
    }
    return { ok: true, url: parsed.href, host: parsed.host };
  }

  function sanitizeCustomTools(list) {
    if (!Array.isArray(list)) return [];
    const seen = new Set();
    const out = [];
    for (const item of list) {
      if (!item || typeof item !== 'object') continue;
      const check = validateLoopbackUrl(item.url);
      if (!check.ok) continue;
      const id = String(item.id || '').trim() || `custom-${out.length + 1}`;
      if (id === 'novawatch' || seen.has(id)) continue;
      seen.add(id);
      out.push({
        id: id.slice(0, 48),
        eyebrow: String(item.eyebrow || 'EVEOS / EXTERNAL TOOLS').trim().slice(0, 64) || 'EVEOS / EXTERNAL TOOLS',
        name: String(item.name || check.host).trim().slice(0, 64) || check.host,
        description: String(item.description || '').trim().slice(0, 240),
        url: check.url,
        healthPath: typeof item.healthPath === 'string' && item.healthPath.startsWith('/') && !item.healthPath.startsWith('//')
          ? item.healthPath.slice(0, 120) : '/',
        builtIn: false
      });
    }
    return out;
  }

  function loadCustomTools(storage = globalThis.localStorage) {
    try {
      const raw = storage?.getItem?.(STORAGE_KEY);
      return raw ? sanitizeCustomTools(JSON.parse(raw)) : [];
    } catch { return []; }
  }

  function saveCustomTools(tools, storage = globalThis.localStorage) {
    try { storage?.setItem?.(STORAGE_KEY, JSON.stringify(sanitizeCustomTools(tools))); } catch {}
  }

  function el(doc, tag, className, text, props) {
    const node = doc.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    if (props) Object.assign(node, props);
    return node;
  }

  function field(doc, id, labelText, props) {
    const wrap = el(doc, 'div', 'ext-tools__field');
    const input = el(doc, 'input', '', undefined, { id, ...props });
    wrap.append(el(doc, 'label', '', labelText, { htmlFor: id }), input);
    return { wrap, input };
  }

  function createController({ doc = globalThis.document, fetchImpl = globalThis.fetch, storage = globalThis.localStorage } = {}) {
    const panel = doc?.getElementById?.('externalToolsPanel');
    if (!panel) return null;

    const state = {
      builtIn: FALLBACK_TOOLS.map((t) => ({ ...t, online: null, summary: 'Checking local service…' })),
      custom: loadCustomTools(storage).map((t) => ({ ...t, online: null, summary: 'Not checked yet' })),
      selectedId: 'novawatch', frameSrc: '', frameForced: false, tall: false, loading: false, powerBusy: false, pollTimer: null
    };

    const root = el(doc, 'div', 'ext-tools');
    const headerCard = el(doc, 'section', 'ext-tools__card');
    const head = el(doc, 'div', 'ext-tools__head');
    const headCopy = el(doc, 'div');
    headCopy.append(
      el(doc, 'p', 'ext-tools__eyebrow', 'EVEOS · NEXUS EXTERNAL TOOLS'),
      el(doc, 'h2', 'ext-tools__title', 'External Tools'),
      el(doc, 'p', 'ext-tools__subtitle', 'Host loopback-only companion tools inside Nexus Browser so you can interact with them directly inside EveOS without keeping extra browser tabs open.')
    );
    const headActions = el(doc, 'div', 'ext-tools__actions');
    const refreshAllBtn = el(doc, 'button', 'secondary', 'Refresh status', { type: 'button', id: 'externalToolsRefresh' });
    const addToggleBtn = el(doc, 'button', 'secondary', '+ Add local tool', { type: 'button', id: 'externalToolsAddToggle' });
    headActions.append(refreshAllBtn, addToggleBtn);
    head.append(headCopy, headActions);

    const strip = el(doc, 'div', 'ext-tools__strip', undefined, { id: 'externalToolsList' });
    strip.setAttribute('role', 'tablist');
    strip.setAttribute('aria-label', 'Registered external tools');

    const addForm = el(doc, 'form', 'ext-tools__add-form', undefined, { id: 'externalToolsAddForm', hidden: true });
    const nameF = field(doc, 'externalToolNameInput', 'Tool name', { type: 'text', maxLength: 64, placeholder: 'Local companion tool', required: true });
    const urlF = field(doc, 'externalToolUrlInput', 'Loopback URL', { type: 'url', placeholder: 'http://127.0.0.1:9092/', required: true });
    const descF = field(doc, 'externalToolDescInput', 'Description (optional)', { type: 'text', maxLength: 200, placeholder: 'Short note about what this local tool does' });
    const nameInput = nameF.input, urlInput = urlF.input, descInput = descF.input;
    const saveToolBtn = el(doc, 'button', '', 'Save local tool', { type: 'submit' });
    const formError = el(doc, 'p', 'ext-tools__form-msg', '');
    addForm.append(nameF.wrap, urlF.wrap, descF.wrap, saveToolBtn, formError);
    headerCard.append(head, strip, addForm);

    const workspace = el(doc, 'section', 'ext-tools__card ext-tools__workspace');
    const bar = el(doc, 'div', 'ext-tools__bar');
    const meta = el(doc, 'div', 'ext-tools__meta');
    const toolEyebrow = el(doc, 'p', 'ext-tools__eyebrow', '');
    const toolName = el(doc, 'h2', 'ext-tools__title', '', { id: 'externalToolActiveName' });
    const toolDesc = el(doc, 'p', 'ext-tools__subtitle', '');
    const toolUrlText = el(doc, 'p', 'ext-tools__meta-url', '');
    meta.append(toolEyebrow, toolName, toolDesc, toolUrlText);

    const barActions = el(doc, 'div', 'ext-tools__actions');
    const statusBadge = el(doc, 'span', 'ext-tools__badge', 'Checking…', { id: 'externalToolStatusBadge' });
    statusBadge.setAttribute('role', 'status');
    const powerBtn = el(doc, 'button', '', 'Start', { type: 'button', id: 'externalToolPower', hidden: true });
    const reloadBtn = el(doc, 'button', 'secondary', 'Reload view', { type: 'button', id: 'externalToolReload' });
    const tallBtn = el(doc, 'button', 'secondary', 'Tall view', { type: 'button', id: 'externalToolTallToggle' });
    const openLink = el(doc, 'a', 'ext-tools__link-btn', 'Open in tab', { id: 'externalToolOpenTab', target: '_blank', rel: 'noopener noreferrer' });
    const removeBtn = el(doc, 'button', 'secondary', 'Remove', { type: 'button', id: 'externalToolRemove', hidden: true });
    barActions.append(statusBadge, powerBtn, reloadBtn, tallBtn, openLink, removeBtn);
    bar.append(meta, barActions);

    const stage = el(doc, 'div', 'ext-tools__stage');
    const frame = el(doc, 'iframe', 'ext-tools__frame', undefined, { id: 'externalToolFrame', title: 'External Tool workspace', hidden: true });
    frame.setAttribute('allow', 'clipboard-read; clipboard-write');
    frame.setAttribute('referrerpolicy', 'no-referrer');

    const empty = el(doc, 'div', 'ext-tools__empty', undefined, { id: 'externalToolOfflineNotice' });
    const emptyTitle = el(doc, 'h3', '', '');
    const emptyBody = el(doc, 'p', '', '');
    const emptyActions = el(doc, 'div', 'ext-tools__empty-actions');
    const startOfflineBtn = el(doc, 'button', '', 'Start service', { type: 'button', id: 'externalToolStartOffline', hidden: true });
    const retryBtn = el(doc, 'button', 'secondary', 'Retry connection', { type: 'button' });
    const loadAnywayBtn = el(doc, 'button', 'secondary', 'Load frame anyway', { type: 'button' });
    emptyActions.append(startOfflineBtn, retryBtn, loadAnywayBtn);
    empty.append(emptyTitle, emptyBody, emptyActions);

    stage.append(frame, empty);
    workspace.append(bar, stage);
    root.append(headerCard, workspace);
    panel.replaceChildren(root);

    const allTools = () => [...state.builtIn, ...state.custom];
    const activeTool = () => allTools().find((t) => t.id === state.selectedId) || allTools()[0] || null;
    const isVisible = () => !panel.hidden && doc.body?.dataset?.bridgeMode === 'external';

    function mountFrame(tool, forceReload = false) {
      if (!tool?.url) return;
      if (forceReload || state.frameSrc !== tool.url) {
        state.frameSrc = tool.url;
        frame.title = `${tool.name} · External Tool`;
        frame.src = forceReload ? 'about:blank' : tool.url;
        if (forceReload) setTimeout(() => { if (activeTool()?.id === tool.id) frame.src = tool.url; }, 20);
      }
      frame.hidden = false;
      empty.hidden = true;
    }

    function render() {
      const tools = allTools();
      const current = activeTool();
      if (current && current.id !== state.selectedId) state.selectedId = current.id;

      strip.replaceChildren();
      for (const tool of tools) {
        const btn = el(doc, 'button', `ext-tools__pill${tool.id === current?.id ? ' active' : ''}`);
        btn.type = 'button';
        btn.dataset.externalToolId = tool.id;
        btn.setAttribute('role', 'tab');
        btn.setAttribute('aria-selected', String(tool.id === current?.id));
        const dot = el(doc, 'span', `ext-tools__dot${tool.online === true ? ' online' : tool.online === false ? ' offline' : ''}`);
        btn.append(dot, el(doc, 'span', '', tool.name));
        btn.addEventListener('click', () => {
          state.selectedId = tool.id;
          state.frameForced = false;
          render();
          if (isVisible()) void refreshStatuses();
        });
        strip.append(btn);
      }

      if (!current) return;
      toolEyebrow.textContent = current.eyebrow || 'EVEOS / EXTERNAL TOOLS';
      toolName.textContent = current.name;
      toolDesc.textContent = current.description || 'Local loopback external tool hosted inside Nexus Browser.';
      toolUrlText.textContent = current.url;
      openLink.href = current.url;
      removeBtn.hidden = current.builtIn === true;
      powerBtn.hidden = current.manageable !== true || current.online === null;
      powerBtn.disabled = state.powerBusy;
      powerBtn.className = current.online === true ? 'secondary' : '';
      powerBtn.textContent = state.powerBusy ? 'Working…' : (current.online === true ? 'Stop' : 'Start');
      startOfflineBtn.hidden = current.manageable !== true || current.online !== false;
      startOfflineBtn.disabled = state.powerBusy;
      startOfflineBtn.textContent = state.powerBusy ? `Starting ${current.name}…` : `Start ${current.name}`;
      stage.classList.toggle('is-tall', state.tall);
      tallBtn.textContent = state.tall ? 'Standard height' : 'Tall view';

      statusBadge.className = `ext-tools__badge${current.online === true ? ' online' : current.online === false ? ' offline' : ''}`;
      statusBadge.textContent = current.summary || (current.online === true ? 'Online' : current.online === false ? 'Offline' : 'Checking…');

      if (!isVisible()) return;
      if (current.online === true || state.frameForced || state.frameSrc === current.url) {
        mountFrame(current, false);
      } else if (current.online === false) {
        frame.hidden = true;
        empty.hidden = false;
        emptyTitle.textContent = `${current.name} is currently offline`;
        emptyBody.textContent = current.manageable
          ? `Click Start ${current.name} to launch its EveOS-managed loopback runtime at ${current.url} directly inside Nexus Browser.`
          : `Start the local ${current.name} service at ${current.url}, then click Retry connection to load it directly inside Nexus Browser.`;
      } else {
        frame.hidden = true;
        empty.hidden = false;
        emptyTitle.textContent = `Checking ${current.name}…`;
        emptyBody.textContent = `Probing local service at ${current.url}…`;
      }
    }

    async function refreshStatuses() {
      if (state.loading || typeof fetchImpl !== 'function') return;
      state.loading = true;
      try {
        const res = await fetchImpl('/external-tools/status', { cache: 'no-store' });
        if (res.ok) {
          const data = await res.json();
          if (Array.isArray(data?.tools) && data.tools.length) state.builtIn = data.tools;
        }
        for (const tool of state.custom) {
          try {
            const probeRes = await fetchImpl('/external-tools/probe', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ id: tool.id, name: tool.name, url: tool.url, healthPath: tool.healthPath })
            });
            if (probeRes.ok) {
              const probeData = await probeRes.json();
              if (probeData?.tool) {
                tool.online = probeData.tool.online;
                tool.summary = probeData.tool.summary;
              }
            }
          } catch {}
        }
      } catch {
        for (const tool of state.builtIn) {
          if (tool.online === null) { tool.online = false; tool.summary = 'Status check failed'; }
        }
      } finally {
        state.loading = false;
        render();
      }
    }

    function syncPolling() {
      if (isVisible()) {
        render();
        void refreshStatuses();
        if (!state.pollTimer) {
          state.pollTimer = setInterval(() => { if (isVisible() && !doc.hidden) void refreshStatuses(); }, POLL_MS);
          state.pollTimer?.unref?.();
        }
      } else if (state.pollTimer) {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
      }
    }

    async function runPowerAction(action) {
      const current = activeTool();
      if (!current || !current.manageable || state.powerBusy || typeof fetchImpl !== 'function') return;
      state.powerBusy = true;
      render();
      try {
        const res = await fetchImpl('/external-tools/control', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id: current.id, action })
        });
        const data = await res.json().catch(() => ({}));
        if (res.ok && data?.tool) {
          const idx = state.builtIn.findIndex((t) => t.id === current.id);
          if (idx >= 0) state.builtIn[idx] = data.tool;
          if (action === 'stop') {
            state.frameForced = false;
            if (state.frameSrc === current.url) { state.frameSrc = ''; frame.src = 'about:blank'; }
          } else if (action === 'start' && data.tool.online) {
            state.frameForced = true;
          }
        } else if (data?.error) {
          current.summary = data.error;
        }
      } catch {
        current.summary = `Failed to ${action} ${current.name}`;
      } finally {
        state.powerBusy = false;
        render();
      }
    }

    powerBtn.addEventListener('click', () => {
      const current = activeTool();
      if (current?.manageable) void runPowerAction(current.online === true ? 'stop' : 'start');
    });
    startOfflineBtn.addEventListener('click', () => { void runPowerAction('start'); });
    refreshAllBtn.addEventListener('click', () => { void refreshStatuses(); });
    retryBtn.addEventListener('click', () => { void refreshStatuses(); });
    loadAnywayBtn.addEventListener('click', () => { state.frameForced = true; render(); });
    reloadBtn.addEventListener('click', () => {
      const current = activeTool();
      if (!current) return;
      state.frameForced = true;
      mountFrame(current, true);
      void refreshStatuses();
    });
    tallBtn.addEventListener('click', () => { state.tall = !state.tall; render(); });
    addToggleBtn.addEventListener('click', () => {
      addForm.hidden = !addForm.hidden;
      formError.textContent = '';
      if (!addForm.hidden) nameInput.focus();
    });
    addForm.addEventListener('submit', (event) => {
      event.preventDefault();
      const check = validateLoopbackUrl(urlInput.value);
      if (!check.ok) { formError.textContent = check.error; return; }
      const name = nameInput.value.trim().slice(0, 64);
      if (!name) { formError.textContent = 'Enter a tool name.'; return; }
      const id = `local-${Date.now().toString(36)}`;
      const entry = {
        id,
        eyebrow: 'EVEOS / EXTERNAL TOOLS',
        name,
        description: descInput.value.trim().slice(0, 200),
        url: check.url,
        healthPath: '/',
        builtIn: false,
        online: null,
        summary: 'Checking…'
      };
      state.custom.push(entry);
      saveCustomTools(state.custom, storage);
      state.selectedId = id;
      state.frameForced = false;
      addForm.reset();
      addForm.hidden = true;
      formError.textContent = '';
      render();
      void refreshStatuses();
    });
    removeBtn.addEventListener('click', () => {
      const current = activeTool();
      if (!current || current.builtIn) return;
      state.custom = state.custom.filter((t) => t.id !== current.id);
      saveCustomTools(state.custom, storage);
      if (state.frameSrc === current.url) { state.frameSrc = ''; frame.src = 'about:blank'; }
      state.selectedId = state.builtIn[0]?.id || 'novawatch';
      state.frameForced = false;
      render();
    });

    globalThis.addEventListener?.('nexus:bridge-mode', syncPolling);
    render();
    if (isVisible()) syncPolling();
    return { state, render, refreshStatuses, syncPolling };
  }

  const api = { STORAGE_KEY, FALLBACK_TOOLS, validateLoopbackUrl, sanitizeCustomTools, createController };
  globalThis.BrowserAiBridgeExternalToolsUi = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof document !== 'undefined') createController({ doc: document });
})();
