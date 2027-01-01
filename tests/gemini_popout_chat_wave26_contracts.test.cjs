const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const REPO = path.resolve(__dirname, "..");
const HANDLER_PATH = path.join(REPO, "js/modules/gemini/logs/msg_int/popout_chat_feature/popoutChatHandler.js");

function makeNode(tag, id = "", className = "") {
  const classes = new Set(className ? className.split(/\s+/).filter(Boolean) : []);
  const listeners = new Map();
  const node = {
    tagName: tag.toUpperCase(),
    id,
    className,
    dataset: {},
    style: {},
    children: [],
    parentNode: null,
    textContent: "",
    innerHTML: "",
    value: "",
    placeholder: "",
    scrollTop: 50,
    scrollHeight: 400,
    get firstChild() { return this.children[0] || null; },
    classList: {
      toggle(cls, force) {
        if (force === undefined) {
          if (classes.has(cls)) classes.delete(cls);
          else classes.add(cls);
        } else if (force) classes.add(cls);
        else classes.delete(cls);
        return classes.has(cls);
      },
      contains(cls) { return classes.has(cls); },
    },
    appendChild(child) {
      if (child.parentNode && child.parentNode !== this) {
        child.parentNode.children = child.parentNode.children.filter((c) => c !== child);
      }
      child.parentNode = this;
      if (!this.children.includes(child)) this.children.push(child);
      return child;
    },
    insertBefore(child, ref) {
      if (child.parentNode) child.parentNode.children = child.parentNode.children.filter((c) => c !== child);
      child.parentNode = this;
      const idx = ref ? this.children.indexOf(ref) : -1;
      if (idx >= 0) this.children.splice(idx, 0, child);
      else this.children.push(child);
      return child;
    },
    remove() {
      if (this.parentNode) {
        this.parentNode.children = this.parentNode.children.filter((c) => c !== this);
        this.parentNode = null;
      }
    },
    addEventListener(type, fn, capture = false) {
      const key = `${type}:${capture ? "cap" : "bub"}`;
      if (!listeners.has(key)) listeners.set(key, []);
      listeners.get(key).push(fn);
    },
    dispatch(type, event = {}, capture = false) {
      const ev = {
        type,
        target: event.target || this,
        key: event.key,
        defaultPrevented: false,
        stoppedImmediate: false,
        stoppedProp: false,
        preventDefault() { this.defaultPrevented = true; },
        stopImmediatePropagation() { this.stoppedImmediate = true; },
        stopPropagation() { this.stoppedProp = true; },
      };
      for (const fn of listeners.get(`${type}:${capture ? "cap" : "bub"}`) || []) {
        fn(ev);
      }
      return ev;
    },
    closest(sel) {
      if (sel.startsWith("#") && this.id === sel.slice(1)) return this;
      return this.parentNode && typeof this.parentNode.closest === "function" ? this.parentNode.closest(sel) : null;
    },
  };
  return node;
}

function buildSandbox({ includeElements = true } = {}) {
  const head = makeNode("head");
  const body = makeNode("body");
  const origChatParent = makeNode("div", "origChatParent");
  const origInputParent = makeNode("div", "origInputParent");
  const popoutButton = makeNode("button", "popoutButton");
  const chatContainer = makeNode("div", "chatContainer", "chat-container");
  const chatLog = makeNode("div", "chatLog");
  chatContainer.appendChild(chatLog);
  const textInputSection = makeNode("div", "textInputSection", "text-input-section");
  const textInput = makeNode("input", "textInput");
  const sendButton = makeNode("button", "sendButton");
  textInputSection.appendChild(textInput);
  textInputSection.appendChild(sendButton);

  if (includeElements) {
    origChatParent.appendChild(chatContainer);
    origInputParent.appendChild(textInputSection);
    body.appendChild(popoutButton);
    body.appendChild(origChatParent);
    body.appendChild(origInputParent);
  }

  function findById(root, id) {
    if (root.id === id) return root;
    for (const c of root.children) {
      const hit = findById(c, id);
      if (hit) return hit;
    }
    return null;
  }

  const document = {
    head,
    body,
    createElement: (tag) => makeNode(tag),
    getElementById: (id) => findById(head, id) || findById(body, id),
    querySelector: (sel) => {
      if (!includeElements) return null;
      if (sel === ".chat-container") return chatContainer;
      if (sel === ".text-input-section") return textInputSection;
      return null;
    },
  };

  const toasts = [];
  const win = {
    showToast: (msg, level) => toasts.push({ msg, level }),
  };
  const ctx = vm.createContext({
    window: win,
    document,
    console: { log() {}, error() {}, warn() {} },
    requestAnimationFrame: (cb) => cb(),
  });
  vm.runInContext(fs.readFileSync(HANDLER_PATH, "utf8"), ctx, { filename: HANDLER_PATH });
  return { ctx, win, document, toasts, popoutButton, origChatParent, origInputParent, chatContainer, chatLog, textInputSection, textInput, sendButton };
}

test("popoutChatHandler guards missing elements and duplicate init", () => {
  const missing = buildSandbox({ includeElements: false });
  missing.win.LogInterfaceDisplay.MessagingInterface.PopoutChatFeature.initializePopoutChatFeature();
  assert.equal(missing.win.EvePopoutChat, undefined);
  assert.ok(missing.document.getElementById("chatPopupModeStyle"));

  const env = buildSandbox();
  const init = env.win.LogInterfaceDisplay.MessagingInterface.PopoutChatFeature.initializePopoutChatFeature;
  init();
  assert.equal(env.popoutButton.dataset.popoutInitialized, "true");
  const apiRef = env.win.EvePopoutChat;
  init(); // second call must be a no-op
  assert.strictEqual(env.win.EvePopoutChat, apiRef);
});

test("popoutChatHandler manages live/agent-space modes, DOM restoration, and send interception", () => {
  const env = buildSandbox();
  env.win.LogInterfaceDisplay.MessagingInterface.PopoutChatFeature.initializePopoutChatFeature();

  // Open via button click in default live mode
  env.popoutButton.dispatch("click");
  assert.equal(env.win.EvePopoutChat.isOpen(), true);
  assert.equal(env.win.EvePopoutChat.getMode(), "live");
  assert.equal(env.chatLog.scrollTop, 400);
  assert.equal(env.chatContainer.scrollTop, 0);
  assert.equal(env.textInput.placeholder, "Type your message...");
  assert.equal(env.document.getElementById("chatPopupModeHeader"), null);

  // Live mode ignores agent-space interception
  const popup = env.document.getElementById("chatPopup");
  env.textInput.value = "hello";
  const liveEv = popup.dispatch("click", { target: env.sendButton }, true);
  assert.equal(liveEv.defaultPrevented, false);

  // Switch open live popup to agent-space via toggleAgentSpace
  assert.equal(env.win.EvePopoutChat.toggleAgentSpace(), "switched");
  assert.equal(env.win.EvePopoutChat.getMode(), "agent-space");
  assert.ok(popup.classList.contains("agent-space-mode"));
  assert.ok(env.document.getElementById("chatPopupModeHeader"));
  assert.match(env.textInput.placeholder, /datapack/);

  // Intercept with missing askBar -> warning toast
  const missingAskEv = popup.dispatch("click", { target: env.sendButton }, true);
  assert.equal(missingAskEv.defaultPrevented, true);
  assert.equal(missingAskEv.stoppedImmediate, true);
  assert.match(env.toasts.at(-1).msg, /not ready yet/);

  // Intercept with disconnected askBar -> warning toast, preserves input
  const sent = [];
  env.win.EveGeminiAskBar = {
    sendQuestion: (msg) => { sent.push(msg); return { sent: false }; },
  };
  popup.dispatch("keydown", { target: env.textInput, key: "Enter" }, true);
  assert.equal(sent.at(-1), "hello");
  assert.equal(env.textInput.value, "hello");
  assert.match(env.toasts.at(-1).msg, /not connected/);

  // Intercept with connected askBar -> clears input
  env.win.EveGeminiAskBar = {
    sendQuestion: (msg) => { sent.push(msg); return { sent: true }; },
  };
  popup.dispatch("keydown", { target: env.textInput, key: "Enter" }, true);
  assert.equal(env.textInput.value, "");

  // Empty message is ignored without calling sendQuestion
  const beforeCount = sent.length;
  popup.dispatch("click", { target: env.sendButton }, true);
  assert.equal(sent.length, beforeCount);

  // toggleAgentSpace closes when already in agent-space, restoring parents & placeholder
  assert.equal(env.win.EvePopoutChat.toggleAgentSpace(), "closed");
  assert.equal(env.win.EvePopoutChat.isOpen(), false);
  assert.strictEqual(env.chatContainer.parentNode, env.origChatParent);
  assert.strictEqual(env.textInputSection.parentNode, env.origInputParent);
  assert.equal(env.textInput.placeholder, "Type your message...");

  // Reopen via toggleAgentSpace, close via overlay click
  assert.equal(env.win.EvePopoutChat.toggleAgentSpace(), "opened");
  env.document.getElementById("chatPopupOverlay").dispatch("click");
  assert.equal(env.win.EvePopoutChat.isOpen(), false);

  // Reopen via one-shot __evePopoutOpenMode & close via close button
  env.win.__evePopoutOpenMode = "agent-space";
  env.popoutButton.dispatch("click");
  assert.equal(env.win.EvePopoutChat.getMode(), "agent-space");
  assert.equal(env.win.__evePopoutOpenMode, null);
  env.document.getElementById("popoutCloseButton").dispatch("click");
  assert.equal(env.win.EvePopoutChat.isOpen(), false);

  // Open API works both when closed and when already open
  env.win.EvePopoutChat.open("live");
  env.win.EvePopoutChat.open("agent-space");
  assert.equal(env.win.EvePopoutChat.getMode(), "agent-space");
  env.win.EvePopoutChat.close();
  assert.equal(env.win.EvePopoutChat.isOpen(), false);
});
