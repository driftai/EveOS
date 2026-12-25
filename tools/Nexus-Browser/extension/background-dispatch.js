(() => {
  const SETTLE_MS = 120;

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  async function activeTabInWindow(tabsApi, windowId) {
    try {
      const tabs = await tabsApi.query({ active: true, windowId });
      return tabs?.[0] || null;
    } catch { return null; }
  }

  async function prepare(tabId, chromeApi, { sleepImpl = sleep } = {}) {
    const tab = await chromeApi.tabs.get(tabId);
    if (!tab?.id || tab.windowId == null) throw new Error('Background dispatch target has no browser window.');
    const win = await chromeApi.windows.get(tab.windowId);
    const previous = await activeTabInWindow(chromeApi.tabs, tab.windowId);
    const restoreState = win?.state === 'minimized' ? 'minimized' : null;
    const restoreTabId = previous?.id != null && Number(previous.id) !== Number(tab.id) ? Number(previous.id) : null;

    if (restoreState) await chromeApi.windows.update(tab.windowId, { state: 'normal' });
    if (tab.active !== true) await chromeApi.tabs.update(tab.id, { active: true, autoDiscardable: false });
    else if (tab.autoDiscardable !== false) await chromeApi.tabs.update(tab.id, { autoDiscardable: false });
    if (restoreState || tab.active !== true) await sleepImpl(SETTLE_MS);

    return {
      tabId: Number(tab.id), windowId: Number(tab.windowId), restoreState, restoreTabId,
      activated: tab.active !== true, restoredFromMinimized: !!restoreState
    };
  }

  async function restore(session, chromeApi) {
    if (!session) return;
    try {
      if (session.restoreTabId != null) await chromeApi.tabs.update(session.restoreTabId, { active: true });
    } catch {}
    try {
      if (session.restoreState) await chromeApi.windows.update(session.windowId, { state: session.restoreState });
    } catch {}
  }

  async function sendMessage(tabId, message, chromeApi = globalThis.chrome, options = {}) {
    let session = null;
    try {
      session = await prepare(tabId, chromeApi, options);
      return await chromeApi.tabs.sendMessage(tabId, message);
    } finally {
      await restore(session, chromeApi);
    }
  }

  const exactDotsUrl = /^https:\/\/chatgpt\.com\/dots\/[A-Za-z0-9_-]+~[A-Za-z0-9_-]+$/;

  const exactReadUrl = /^https:\/\/chatgpt\.com\/c\/[A-Za-z0-9-]{6,100}$/;
  function bindExactDocument(tabId,url,chromeApi=globalThis.chrome){
    return bindDocument(tabId,url,chromeApi,exactDotsUrl);
  }
  async function bindDocument(tabId, url, chromeApi, allow) {
    if (!Number.isSafeInteger(tabId) || tabId < 0 || typeof url !== 'string' || !allow.test(url))
      throw new Error('EXACT_CONVERSATION_REQUIRED');
    const tab = await chromeApi.tabs.get(tabId);
    if (tab?.id !== tabId || tab.url !== url || tab.pendingUrl || tab.discarded)
      throw new Error('EXACT_CONVERSATION_CHANGED');
    // Existing scripting permission gives us the browser-owned main document ID, no navigation permission needed.
    const rows = await chromeApi.scripting.executeScript({
      target: { tabId, frameIds: [0] }, func: () => location.href
    });
    const row = rows?.[0];
    if (rows?.length !== 1 || row.frameId !== 0 || row.result !== url || !row.documentId)
      throw new Error('EXACT_DOCUMENT_UNAVAILABLE');
    return Object.freeze({ tabId, url, documentId: row.documentId });
  }

  async function sendExactMessage(pin, message, chromeApi = globalThis.chrome) {
    // This is an internal transport operation. The receiver must recheck URL and operator state.
    if (!pin || !Number.isSafeInteger(pin.tabId) || !exactDotsUrl.test(pin.url)
        || typeof pin.documentId !== 'string' || !pin.documentId || !message || typeof message.type !== 'string')
      throw new Error('EXACT_DOCUMENT_REQUIRED');
    const current = await bindExactDocument(pin.tabId, pin.url, chromeApi);
    if (pin.documentId !== current.documentId) throw new Error('EXACT_DOCUMENT_CHANGED');
    return chromeApi.tabs.sendMessage(pin.tabId, { ...message, exactConversationUrl: pin.url },
      { documentId: pin.documentId });
  }
  // Separate read-only path; the existing send route stays Dots-only.
  async function inspectExactFinal(pin,baselineMessageId,chromeApi=globalThis.chrome){
    if(!pin||typeof pin.documentId!=='string'||!pin.documentId||
      !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(baselineMessageId||''))
      throw Error('EXACT_FINAL_ANCHOR_REQUIRED');
    const allow=exactDotsUrl.test(pin.url)?exactDotsUrl:exactReadUrl;
    const before=await bindDocument(pin.tabId,pin.url,chromeApi,allow);
    if(before.documentId!==pin.documentId)throw Error('EXACT_DOCUMENT_CHANGED');
    const reply=await chromeApi.tabs.sendMessage(pin.tabId,{
      type:'novawatch_read_final_assistant',exactConversationUrl:pin.url,baselineMessageId
    },{documentId:pin.documentId});
    const after=await bindDocument(pin.tabId,pin.url,chromeApi,allow);
    if(after.documentId!==pin.documentId)throw Error('EXACT_DOCUMENT_CHANGED');
    return reply;
  }
  // Dedicated browser-to-server receipt. It invokes no send, tab selection
  // or DEX relay. Stable final content is scoped to the exact control marker.
  async function readNovaWatchControl(msg,chromeApi=globalThis.chrome,pause=ms=>new Promise(resolve=>setTimeout(resolve,ms))){
    const {id,source,baselineMessageId}=msg||{};
    if(!/^[0-9a-f-]{36}$/i.test(id||'')||source?.providerId!=='chatgpt'||source.targetClassId!=='online-origin'||
      !source.sessionId||!source.documentId)return null;
    const pin={tabId:source.targetId,url:source.url,documentId:source.documentId};
    try{
      const allow=exactDotsUrl.test(pin.url)?exactDotsUrl:exactReadUrl;
      const current=await bindDocument(pin.tabId,pin.url,chromeApi,allow);
      if(current.documentId!==pin.documentId)return null;
      const loaded=await chromeApi.scripting.executeScript({
        target:{tabId:pin.tabId,documentIds:[pin.documentId]},files:['content/novawatch-final-sampler.js']
      });
      if(loaded?.length!==1||loaded[0].frameId!==0||loaded[0].documentId!==pin.documentId)return null;
      await inspectExactFinal(pin,baselineMessageId,chromeApi);
      await pause(500);
      const r=await inspectExactFinal(pin,baselineMessageId,chromeApi);
      if(!r||r.authorRole!=='assistant'||r.providerFinal!==true||r.final!==true||!Number.isFinite(r.stableMs)||r.stableMs<450||
        typeof r.text!=='string'||r.text.length>2000||!/^NovaWatch-Control-v1 \{[^\r\n]+\}$/.test(r.text))return null;
      return {id,source:{...source},authorRole:r.authorRole,providerFinal:true,final:true,stableMs:r.stableMs,messageId:r.messageId,text:r.text};
    }catch{return null;}
  }
  const api = { SETTLE_MS, activeTabInWindow, prepare, restore, sendMessage, bindExactDocument, sendExactMessage, inspectExactFinal, readNovaWatchControl };
  if (typeof globalThis !== 'undefined') globalThis.BrowserAiBridgeBackgroundDispatch = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();

