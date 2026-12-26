(() => {
  if (typeof window !== 'undefined' && globalThis.__browserAiBridgeClaudeAnswerLoaded) return;
  if (typeof window !== 'undefined') globalThis.__browserAiBridgeClaudeAnswerLoaded = true;

  const helpers = globalThis.BrowserAiBridgeProviderContentHelpers
    || (typeof module !== 'undefined' && module.exports ? require('./provider-content-helpers.js') : null);

  const ASSISTANT_SELECTOR = [
    '.font-claude-response',
    '.font-claude-response-body',
    '[data-testid="ai-message"]',
    '[data-testid="message-assistant"]',
    '[data-testid="assistant-message"]',
    '.font-claude-message',
    '[data-testid="chat-message-content"]'
  ].join(',');
  const RESPONSE_BLOCK_SELECTOR = '.standard-markdown, .progressive-markdown';

  const SKIP_SELECTOR = [
    'script',
    'style',
    'button',
    '[role="button"]',
    '[aria-hidden="true"]',
    '.sr-only',
    '[data-message-action-bar]',
    '[data-testid*="action-bar" i]',
    '[data-testid*="thinking" i]',
    '[class*="thinking" i]'
  ].join(',');

  function visible(element) {
    if (!element) return false;
    if (typeof getComputedStyle === 'undefined') return true;
    const style = getComputedStyle(element);
    const rect = element.getBoundingClientRect?.();
    return style.display !== 'none'
      && style.visibility !== 'hidden'
      && (!rect || (rect.width > 0 && rect.height > 0));
  }

  function attr(node, name) {
    return String(node?.getAttribute?.(name) || '').toLowerCase();
  }

  function classText(node) {
    return String(node?.className || '').toLowerCase();
  }

  function parentChain(node) {
    const chain = [];
    for (let current = node; current; current = current.parentElement) chain.push(current);
    return chain;
  }

  function isUserOwned(node) {
    return parentChain(node).some((current) => {
      const testId = attr(current, 'data-testid');
      const classes = classText(current);
      return testId === 'user-message'
        || testId === 'human-message'
        || testId === 'message-human'
        || classes.includes('font-user-message')
        || classes.includes('user-message');
    });
  }

  function hasAssistantMarker(node) {
    if (!node) return false;
    const testId = attr(node, 'data-testid');
    const classes = classText(node);
    return testId === 'ai-message'
      || testId === 'message-assistant'
      || testId === 'assistant-message'
      || testId === 'chat-message-content'
      || classes.includes('font-claude-response')
      || classes.includes('font-claude-message')
      || classes.includes('assistant-message');
  }

  function isAssistantOwned(node) {
    if (!node || isUserOwned(node)) return false;
    return parentChain(node).some(hasAssistantMarker);
  }

  function shouldSkip(node) {
    if (!node || node.nodeType !== 1) return false;
    const tag = String(node.tagName || '').toUpperCase();
    if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'BUTTON') return true;
    if (node.getAttribute?.('role') === 'button' || node.getAttribute?.('aria-hidden') === 'true') return true;
    try { return !!node.matches?.(SKIP_SELECTOR); } catch { return false; }
  }

  function renderedDisplay(node) { return helpers.renderedDisplay(node); }
  function emojiAlt(node) { return helpers.emojiAlt(node); }
  function normalizeText(value) { return helpers.normalizeAnswerText(value); }
  function structuralText(root) { return helpers.extractStructuralText(root, { shouldSkip, fencePre: false, normalize: normalizeText }); }
  function pruneNestedNodes(nodes) { return helpers.pruneNestedNodes(nodes); }

  function assistantNodes(root = document) {
    if (!root?.querySelectorAll) return [];

    const responseBlocks = [...root.querySelectorAll(RESPONSE_BLOCK_SELECTOR)]
      .filter((node) => !isUserOwned(node))
      .filter((node) => isAssistantOwned(node))
      .filter((node) => visible(node) || String(node.textContent || '').trim());

    const general = [...root.querySelectorAll(ASSISTANT_SELECTOR)]
      .filter((node) => !isUserOwned(node))
      .filter((node) => isAssistantOwned(node))
      .filter((node) => visible(node) || String(node.textContent || '').trim())
      .filter((node) => !responseBlocks.some((block) => node !== block && node.contains?.(block)));

    return pruneNestedNodes([...responseBlocks, ...general]);
  }

  function assistantText(node) {
    if (!node || isUserOwned(node) || !isAssistantOwned(node)) return '';
    return structuralText(node);
  }

  function getTurnAssistantText(nodes, baselineCount = 0) {
    if (!nodes || !nodes.length) return '';
    const target = baselineCount > 0 && nodes.length > baselineCount
      ? nodes.slice(baselineCount)
      : [nodes[nodes.length - 1]];
    return target
      .map(assistantText)
      .filter(Boolean)
      .join('\n\n')
      .replace(/\n{3,}/g, '\n\n')
      .trim();
  }

  function latestAssistantText() {
    return getTurnAssistantText(assistantNodes(), 0);
  }

  const api = {
    ASSISTANT_SELECTOR,
    RESPONSE_BLOCK_SELECTOR,
    isUserOwned,
    hasAssistantMarker,
    isAssistantOwned,
    emojiAlt,
    structuralText,
    pruneNestedNodes,
    assistantNodes,
    assistantText,
    getTurnAssistantText,
    latestAssistantText
  };

  if (typeof window !== 'undefined') globalThis.BrowserAiBridgeClaudeAnswer = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
