const STYLE_ID = "sheetProgressStyles";
const EDITOR_CLASS = "sheet-progress-editor";
const INPUT_CLASS = "sheet-progress-input";
const PLAYABLE = /[A-Za-z0-9!@$%^*(]/;
const PROFILE_ORDER = ["expressive", "grid", "vpsheet", "roblox_grid", "letter_grid"];

function installStyles() {
  if (typeof document === "undefined" || document.getElementById(STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = `
    .${EDITOR_CLASS} {
      position:relative; width:100%; min-height:330px;
      overflow:hidden; overflow:clip; clip-path:inset(0 round 14px);
      border-radius:14px; contain:paint; isolation:isolate;
    }
    .${EDITOR_CLASS} .sheet-progress-layer {
      position:absolute; inset:1px; z-index:1; overflow:hidden; pointer-events:none;
      box-sizing:border-box; padding:17px 17px 24px; border-radius:14px; white-space:pre-wrap; overflow-wrap:break-word;
      color:#eaf1f7; line-height:1.65; font-family:"Cascadia Code","SFMono-Regular",Consolas,monospace;
      font-size:14px; letter-spacing:normal; tab-size:4;
      width:calc(100% - 2px); height:calc(100% - 2px); max-width:none; max-height:none;
    }
    .${EDITOR_CLASS} .sheet-progress-layer.empty { color:#65717e; }
    .${EDITOR_CLASS} textarea.${INPUT_CLASS} {
      position:relative; z-index:2; display:block; box-sizing:border-box; background:transparent;
      color:rgba(234,241,247,0.004); -webkit-text-fill-color:rgba(234,241,247,0.004);
      caret-color:#eaf1f7; width:100%; max-width:100%; height:100%; max-height:100%;
      margin:0; overflow:auto; resize:none;
    }
    .${EDITOR_CLASS} .sheet-progress-event { border-radius:3px; transition:background-color .06s linear, color .06s linear, box-shadow .06s linear; }
    .${EDITOR_CLASS} .sheet-progress-event.played { color:#dbe7ef; background:rgba(67,165,255,.065); box-shadow:inset 0 -1px 0 rgba(67,165,255,.14); }
    .${EDITOR_CLASS} .sheet-progress-event.current { color:#f4fbff; background:rgba(67,165,255,.46); box-shadow:inset 0 -1px 0 #43a5ff, 0 0 10px rgba(67,165,255,.20); }
  `;
  document.head.append(style);
}

function isPlayable(char) { return PLAYABLE.test(char); }
function appendEvent(events, kind, start, end) {
  if (end > start) events.push({ index:events.length + 1, kind, start, end });
}
function appendPause(events, value, start, end) {
  if (end <= start) return;
  const previous = events.at(-1);
  if (previous?.kind === "pause" && previous.value === value) { previous.end = end; return; }
  events.push({ index:events.length + 1, kind:"pause", value, start, end });
}
function consumeWhitespace(text, start) {
  let i = start, newlines = 0;
  while (i < text.length && " \t\r\n".includes(text[i])) { if (text[i] === "\n") newlines += 1; i += 1; }
  return { end:i, kind:newlines >= 2 ? "paragraph" : "space" };
}

function parseExpressiveRanges(text) {
  const events = [];
  let i = 0;
  while (i < text.length) {
    const ch = text[i];
    if (" \t\r\n".includes(ch)) {
      const ws = consumeWhitespace(text, i);
      appendPause(events, ws.kind, i, ws.end); i = ws.end; continue;
    }
    if (ch === "[") {
      const end = text.indexOf("]", i + 1);
      if (end !== -1) {
        const raw = text.slice(i + 1, end);
        const payload = [...raw].filter(isPlayable).join("");
        if (payload) {
          if (/\s/.test(raw)) {
            for (let p = i + 1; p < end; p += 1) if (isPlayable(text[p])) appendEvent(events, "fast", p, p + 1);
          } else appendEvent(events, "chord", i, end + 1);
        }
        i = end + 1; continue;
      }
    }
    if (ch === "{") {
      const end = text.indexOf("}", i + 1);
      if (end !== -1) {
        for (let p = i + 1; p < end; p += 1) if (isPlayable(text[p])) appendEvent(events, "fast", p, p + 1);
        i = end + 1; continue;
      }
    }
    if (ch === "-") {
      let end = i + 1; while (end < text.length && text[end] === "-") end += 1;
      appendPause(events, "-", i, end); i = end; continue;
    }
    if (ch === "|") {
      let end = i + 1; while (end < text.length && text[end] === "|") end += 1;
      appendPause(events, "|", i, end); i = end; continue;
    }
    if (isPlayable(ch)) appendEvent(events, "note", i, i + 1);
    i += 1;
  }
  while (events.length && events[0].kind === "pause" && ["space", "paragraph"].includes(events[0].value)) events.shift();
  while (events.length && events.at(-1).kind === "pause" && ["space", "paragraph"].includes(events.at(-1).value)) events.pop();
  events.forEach((event, index) => { event.index = index + 1; });
  return events;
}

function parseGridRanges(text) {
  const events = [];
  let i = 0;
  while (i < text.length) {
    const ch = text[i];
    if (/\s/.test(ch)) { i += 1; continue; }
    if (ch === "[") {
      const end = text.indexOf("]", i + 1);
      if (end !== -1) {
        if ([...text.slice(i + 1, end)].some(isPlayable)) appendEvent(events, "chord", i, end + 1);
        i = end + 1; continue;
      }
    }
    if (ch === "{") {
      const end = text.indexOf("}", i + 1);
      if (end !== -1) {
        for (let p = i + 1; p < end; p += 1) if (isPlayable(text[p])) appendEvent(events, "fast", p, p + 1);
        i = end + 1; continue;
      }
    }
    if ("-_|".includes(ch)) {
      let end = i + 1; while (end < text.length && text[end] === ch) end += 1;
      appendPause(events, ch, i, end); i = end; continue;
    }
    if (isPlayable(ch)) appendEvent(events, "note", i, i + 1);
    i += 1;
  }
  events.forEach((event, index) => { event.index = index + 1; });
  return events;
}

export function buildSheetEventRanges(text, profile = "expressive") {
  const value = String(text || "");
  const normalized = String(profile || "expressive").toLowerCase();
  return normalized === "letter_grid" || ["grid", "vpsheet", "roblox_grid"].includes(normalized)
    ? parseGridRanges(value)
    : parseExpressiveRanges(value);
}

let lastRuntimeMapping;
function buildRuntimeRanges(text, requestedProfile, runtimeTotal) {
  const key = lastRuntimeMapping;
  if (key?.text === text && key.profile === requestedProfile && key.total === runtimeTotal) return key.mapping;
  const mapping = computeRuntimeRanges(text, requestedProfile, runtimeTotal);
  lastRuntimeMapping = { text, profile: requestedProfile, total: runtimeTotal, mapping };
  return mapping;
}

function computeRuntimeRanges(text, requestedProfile, runtimeTotal) {
  const normalized = String(requestedProfile || "").toLowerCase();
  const ordered = [normalized, ...PROFILE_ORDER].filter((profile, index, list) => profile && list.indexOf(profile) === index);
  if (runtimeTotal > 0) {
    for (const profile of ordered) {
      const candidate = buildSheetEventRanges(text, profile);
      if (candidate.length === runtimeTotal) return { ranges:candidate, profile };
    }
  }
  const profile = normalized && PROFILE_ORDER.includes(normalized) ? normalized : "expressive";
  return { ranges:buildSheetEventRanges(text, profile), profile };
}

export function buildSheetProgressPreview(text, requestedProfile, currentIndex, runtimeTotal, limit = 600) {
  const value = String(text || "");
  const boundedLimit = Math.max(80, Math.min(1200, Number(limit) || 600));
  const { ranges, profile } = buildRuntimeRanges(value, requestedProfile, runtimeTotal);
  const index = Math.max(0, Math.min(ranges.length, Number(currentIndex) || 0));
  const current = index > 0 ? ranges[index - 1] : null;
  // Keep nearby playback positions on one page so the host can reuse the
  // interactive DOM. Bound the page in both characters and events (dense sheets).
  const stride = Math.max(1, Math.floor(boundedLimit / 4));
  const eventPage = current ? ranges[Math.floor((index - 1) / 64) * 64] : null;
  const charPage = current ? Math.floor(current.start / stride) * stride : 0;
  const start = value.length <= boundedLimit && ranges.length <= 160 ? 0 :
    Math.max(eventPage?.start || 0, Math.max(0, charPage - stride));
  const end = Math.min(value.length, start + boundedLimit);
  // These are the Backend parser's event indices, never an EveOS reparse.
  const mapped = Number(runtimeTotal) > 0 && ranges.length === Number(runtimeTotal);
  const events = [];
  if (mapped) {
    let first = 0, high = ranges.length;
    while (first < high) {
      const mid = Math.floor((first + high) / 2);
      if (ranges[mid].start < start) first = mid + 1;
      else high = mid;
    }
    for (let i = first; i < ranges.length && events.length < 160; i += 1) {
      const event = ranges[i];
      if (event.start >= end) break;
      if (event.kind !== "pause" && event.end <= end) {
        events.push({ index: event.index, start: event.start - start, end: event.end - start, kind: event.kind });
      }
    }
  }
  return {
    text: value.slice(start, end), events, mapped,
    currentStart: current && current.start < end ? Math.max(0, current.start - start) : -1,
    currentEnd: current && current.start < end ? Math.min(end - start, current.end - start) : -1,
    index,
    total: ranges.length,
    profile
  };
}

function currentIndexFromStatus(status, fallback = 0) {
  const current = Number(status?.current_index || 0);
  if (["playing", "countdown", "paused"].includes(status?.status) && current > 0) return current;
  if (status?.status === "complete") return 0;
  if (status?.status === "idle" && Number(status?.resume_index || 0) > 0) return Number(status.resume_index);
  if (["idle", "stopped", "error"].includes(status?.status)) return 0;
  return Math.max(0, Number(fallback || 0));
}

function createSpan(text, event, currentIndex) {
  const span = document.createElement("span");
  span.className = "sheet-progress-event";
  if (event.index > 0 && event.index < currentIndex) span.classList.add("played");
  if (event.index === currentIndex && currentIndex > 0) span.classList.add("current");
  span.dataset.eventIndex = String(event.index);
  span.textContent = text.slice(event.start, event.end);
  return span;
}

function renderLayer(layer, text, ranges, currentIndex, placeholder) {
  layer.replaceChildren(); layer.classList.toggle("empty", !text);
  const spans = [];
  if (!text) { layer.textContent = placeholder || ""; return spans; }
  let cursor = 0;
  for (const event of ranges) {
    if (event.start > cursor) layer.append(document.createTextNode(text.slice(cursor, event.start)));
    const span = createSpan(text, event, currentIndex);
    spans[event.index] = span; layer.append(span);
    cursor = event.end;
  }
  if (cursor < text.length) layer.append(document.createTextNode(text.slice(cursor)));
  return spans;
}

function updateHighlight(spans, previous, current) {
  if (previous === current) return;
  for (let index = Math.max(1, Math.min(previous, current)); index <= Math.min(spans.length - 1, Math.max(previous, current)); index += 1) {
    const span = spans[index]; if (!span) continue;
    span.classList.toggle("played", index < current);
    span.classList.toggle("current", index === current);
  }
}

function followCurrentEvent(layer, textarea, currentIndex, force = false) {
  if (!layer || !textarea || !currentIndex) return;
  const target = layer.querySelector(`[data-event-index="${currentIndex}"]`);
  if (!target) return;
  const layerRect = layer.getBoundingClientRect();
  const targetRect = target.getBoundingClientRect();
  const visibleTop = layerRect.top + layer.clientHeight * 0.24;
  const visibleBottom = layerRect.top + layer.clientHeight * 0.76;
  if (!force && targetRect.top >= visibleTop && targetRect.bottom <= visibleBottom) return;
  const delta = targetRect.top - layerRect.top;
  const targetScroll = Math.max(0, layer.scrollTop + delta - (layer.clientHeight - target.offsetHeight) * 0.50);
  layer.scrollTop = targetScroll;
  textarea.scrollTop = targetScroll;
  textarea.scrollLeft = layer.scrollLeft;
}

function setup(textarea) {
  if (typeof document === "undefined" || !textarea || textarea.dataset.sheetProgressReady === "1") return;
  installStyles();
  textarea.dataset.sheetProgressReady = "1";
  textarea.classList.add(INPUT_CLASS);

  const wrapper = document.createElement("div");
  wrapper.className = EDITOR_CLASS;
  textarea.parentNode.insertBefore(wrapper, textarea); wrapper.append(textarea);
  const syncHousingHeight = () => {
    const height = Math.max(330, textarea.getBoundingClientRect().height || textarea.offsetHeight || 330);
    wrapper.style.height = `${Math.ceil(height)}px`;
  };
  syncHousingHeight();
  if (typeof ResizeObserver !== "undefined") new ResizeObserver(syncHousingHeight).observe(textarea);

  const layer = document.createElement("div");
  layer.className = "sheet-progress-layer"; layer.setAttribute("aria-hidden", "true");
  wrapper.insertBefore(layer, textarea);

  let ranges = [];
  let requestedProfile = "", requestedTotal = -1;
  let drawnText, drawnRanges, drawnPlaceholder, drawnIndex = 0, spans = [];
  let runtimeTotal = 0;
  let currentIndex = 0;
  let lastIndex = 0;
  let forceFollow = false;
  let renderQueued = false;

  const readText = () => String(textarea.value || "");
  const rebuild = (profile = textarea.dataset.timingProfile || "expressive", total = runtimeTotal, force = false) => {
    const mapping = buildRuntimeRanges(readText(), profile, total);
    ranges = mapping.ranges;
    requestedProfile = profile; requestedTotal = total;
    queueRender(force);
  };
  const queueRender = (force = false) => {
    forceFollow = forceFollow || force;
    if (renderQueued) return;
    renderQueued = true;
    requestAnimationFrame(() => {
      renderQueued = false;
      const text = readText(), placeholder = textarea.getAttribute("placeholder");
      if (text !== drawnText || ranges !== drawnRanges || placeholder !== drawnPlaceholder) {
        spans = renderLayer(layer, text, ranges, currentIndex, placeholder);
        drawnText = text; drawnRanges = ranges; drawnPlaceholder = placeholder;
      } else updateHighlight(spans, drawnIndex, currentIndex);
      drawnIndex = currentIndex;
      if (forceFollow || currentIndex !== lastIndex) {
        followCurrentEvent(layer, textarea, currentIndex, forceFollow);
        lastIndex = currentIndex;
        forceFollow = false;
      }
    });
  };
  const applyStatus = status => {
    const statusProfile = status?.timing_profile || textarea.dataset.timingProfile || "expressive";
    const nextTotal = Number(status?.total_events || status?.sheet_total || 0);
    const profileChanged = statusProfile !== requestedProfile;
    const totalChanged = nextTotal !== requestedTotal;
    if (profileChanged || totalChanged) rebuild(statusProfile, nextTotal, true);
    runtimeTotal = nextTotal || runtimeTotal;
    currentIndex = currentIndexFromStatus(status, currentIndex || Number(textarea.dataset.seekFallback || 0));
    queueRender(currentIndex !== lastIndex && currentIndex > 0);
    if (status?.status === "complete") {
      requestAnimationFrame(() => {
        layer.scrollTop = Math.max(0, layer.scrollHeight - layer.clientHeight);
        textarea.scrollTop = layer.scrollTop;
      });
    }
  };

  textarea.addEventListener("input", () => { textarea.dataset.seekFallback = "0"; runtimeTotal = 0; rebuild(textarea.dataset.timingProfile || "expressive", 0, true); });
  textarea.addEventListener("scroll", () => { if (Math.abs(layer.scrollTop - textarea.scrollTop) > 1) layer.scrollTop = textarea.scrollTop; if (Math.abs(layer.scrollLeft - textarea.scrollLeft) > 1) layer.scrollLeft = textarea.scrollLeft; });
  layer.addEventListener("scroll", () => { if (Math.abs(textarea.scrollTop - layer.scrollTop) > 1) textarea.scrollTop = layer.scrollTop; if (Math.abs(textarea.scrollLeft - layer.scrollLeft) > 1) textarea.scrollLeft = layer.scrollLeft; });
  new MutationObserver(records => { if (records.some(record => record.type === "attributes" && record.attributeName === "data-timing-profile")) { runtimeTotal = 0; rebuild(textarea.dataset.timingProfile || "expressive", 0, true); } }).observe(textarea, { attributes:true });

  window.addEventListener("piano:sheet-progress-status", event => applyStatus(event.detail || {}));
  window.addEventListener("piano:sheet-progress-seek", event => { const index = Number(event.detail?.index || 0); if (index > 0) { currentIndex = index; queueRender(true); } });
  window.addEventListener("piano:sheet-rebuild", () => rebuild(textarea.dataset.timingProfile || "expressive", runtimeTotal, true));

  rebuild();
}

function boot() {
  if (typeof document === "undefined") return;
  const textarea = document.getElementById("sheetInput");
  if (textarea) setup(textarea);
}

if (typeof document !== "undefined") {
  window.PianoSheetProgressProjection = Object.freeze({ buildPreview:buildSheetProgressPreview });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot, { once:true });
  else boot();
}
