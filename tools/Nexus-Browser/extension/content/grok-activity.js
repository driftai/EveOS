(() => {
  if (typeof window !== 'undefined' && globalThis.__browserAiBridgeGrokActivityLoaded) return;
  if (typeof window !== 'undefined') globalThis.__browserAiBridgeGrokActivityLoaded = true;

  const helpers = globalThis.BrowserAiBridgeProviderContentHelpers
    || (typeof module !== 'undefined' && module.exports ? require('./provider-content-helpers.js') : null);

  function visible(element) {
    const shared = globalThis.BrowserAiBridgeGrokInput?.visible;
    if (shared) return shared(element);
    if (!element) return false;
    if (typeof getComputedStyle === 'undefined') return true;
    const style = getComputedStyle(element);
    const rect = element.getBoundingClientRect?.();
    return style.display !== 'none'
      && style.visibility !== 'hidden'
      && (!rect || (rect.width > 0 && rect.height > 0));
  }

  function compactText(value) {
    return String(value || '').replace(/\s+/g, ' ').trim();
  }

  function assistantTurns(root = document) {
    if (!root?.querySelectorAll) return [];
    return [...root.querySelectorAll('[data-testid="assistant-message"]')].filter(visible);
  }

  function thoughtEventForTurn(turn) {
    if (!turn) return null;
    const container = turn.querySelector?.('.thinking-container');
    if (!container || !visible(container)) return null;

    const raw = String(container.innerText || container.textContent || '')
      .split(/\n+/)
      .map((line) => compactText(line))
      .filter(Boolean);
    if (!raw.length) return null;

    const labelIndex = raw.findIndex((line) => /^(?:Worked for|Thought for|Thinking\b)/i.test(line));
    const label = labelIndex >= 0 ? raw[labelIndex] : 'Visible reasoning';
    const detailLines = raw.filter((line, index) => {
      if (index === labelIndex) return false;
      if (/^(?:copy|share|like|dislike|regenerate)$/i.test(line)) return false;
      return true;
    });

    return {
      type: 'thought',
      label,
      duration: label.match(/(?:Worked|Thought) for\s+(.+)$/i)?.[1] || null,
      text: detailLines.join('\n\n')
    };
  }

  function snapshot(baselineTurns) {
    const turns = assistantTurns().filter((turn) => !baselineTurns.has(turn));
    const events = [];
    for (const turn of turns) {
      const thought = thoughtEventForTurn(turn);
      if (thought) events.push(thought);
    }
    return { events };
  }

  helpers.attachActivitySessionRuntime({
    assistantTurns,
    snapshot,
    pingType: 'grok_activity_ping',
    adapterName: 'grok-visible-activity',
    attributeFilter: ['aria-expanded']
  });

  const api = { assistantTurns, thoughtEventForTurn, snapshot };
  if (typeof window !== 'undefined') globalThis.BrowserAiBridgeGrokActivity = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
