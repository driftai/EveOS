'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const EventEmitter = require('node:events');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const activation = require(path.join(ROOT, 'tools/extensions/bridge-activation.cjs'));

function makeDiag(overrides = {}) {
  return {
    ok: true,
    serverSessionId: 'srv-1',
    extensionConnected: true,
    orchestration: { current: null, pendingRooms: [], recoveryRooms: [], queuedIncoming: [] },
    controlPlane: { providerControlPending: false, controlReceiptsPending: false, targetOperationsPending: false, agentExtensionReload: { active: false } },
    postIdle: { active: false, inFlight: false },
    extensionSessions: {
      connected: 2,
      primaryReady: true,
      pendingEmpty: false,
      primarySessionId: 'sess-1',
      primaryConnectionEpoch: 5,
      primaryTabs: 3,
      standby: [{ sessionId: 'sb-1', connectionEpoch: 2, tabs: 0, ready: true }],
      recentTransitions: [],
    },
    ...overrides,
  };
}

test('bridge-activation: evidence, idle, eligible, sameTarget, returned, witness, reload and attest', async () => {
  assert.throws(() => activation.evidence({ ok: false }), /NEXUS_DIAGNOSTICS_INCOMPLETE/);
  assert.throws(() => activation.idle({}), /IDLE_STATE_UNVERIFIED/);
  assert.throws(() => activation.idle({ ...makeDiag(), postIdle: { active: true, inFlight: false } }), /NEXUS_WORK_ACTIVE/);

  const good = makeDiag();
  const ev = activation.eligible(good);
  assert.equal(ev.primary, 'sess-1');
  assert.equal(activation.sameTarget(ev, activation.evidence(good)), true);

  // Ambiguous standby / populated / duplicate session rejections
  const badStandby = makeDiag();
  badStandby.extensionSessions.standby = [{ sessionId: 'sb-1', connectionEpoch: 2, tabs: 1, ready: true }];
  assert.throws(() => activation.eligible(badStandby), /AMBIGUOUS_STANDBY_AUTHORITY/);
  const noTabs = makeDiag();
  noTabs.extensionSessions.primaryTabs = 0;
  assert.throws(() => activation.eligible(noTabs), /NO_UNIQUE_POPULATED_PRIMARY/);
  const dupId = makeDiag();
  dupId.extensionSessions.standby = [{ sessionId: 'sess-1', connectionEpoch: 2, tabs: 0, ready: true }];
  assert.throws(() => activation.eligible(dupId), /SESSION_IDENTITY_AMBIGUOUS/);

  // returned() checks
  const now = Date.now();
  const after = activation.evidence(makeDiag({
    extensionSessions: {
      connected: 2, primaryReady: true, pendingEmpty: false,
      primarySessionId: 'sess-2', primaryConnectionEpoch: 6, primaryTabs: 3,
      standby: [{ sessionId: 'sb-1', connectionEpoch: 2, tabs: 0, ready: true }],
      recentTransitions: [
        { type: 'disconnected', sessionId: 'sess-1', connectionEpoch: 5, reason: 'reload', at: now + 5 },
        { type: 'connected', sessionId: 'sess-2', connectionEpoch: 6, reason: 'hello', at: now + 10 },
      ],
    },
  }));
  assert.equal(activation.returned(ev, after, false, now), false);
  assert.equal(activation.returned(ev, after, true, now), true);
  assert.throws(() => activation.returned(ev, { ...after, server: 'srv-2' }, true, now), /NEXUS_SERVER_CHANGED/);

  // expectedWitness + verifyWitness
  const keyBytes = Buffer.from('test-manifest-key-bytes');
  const plan = {
    manifest: { name: 'EveOS Bridge', version: '1.2.3', key: keyBytes.toString('base64') },
    files: new Map([
      ['modules/watchfusion/worker.js', Buffer.from('w')],
      ['modules/watchfusion/source-probe.js', Buffer.from('s')],
      ['modules/watchfusion/live-peer.js', Buffer.from('l')],
    ]),
  };
  assert.throws(() => activation.expectedWitness(ROOT, { manifest: { name: 'Other' }, files: new Map() }), /OFFICIAL_MANIFEST_UNVERIFIED/);
  const expected = activation.expectedWitness(ROOT, plan);
  const nonce = 'abcd1234';
  const instance = crypto.randomUUID();
  const validWitness = {
    schema: 1, nonce, loaded: true, linked: false, instance,
    extensionId: expected.extensionId, version: expected.version,
    build: expected.build, hashes: { ...expected.hashes },
  };
  assert.equal(activation.verifyWitness(validWitness, expected, nonce).instance, instance);
  assert.throws(() => activation.verifyWitness({ ...validWitness, nonce: 'bad' }, expected, nonce), /MODULE_WITNESS_INVALID/);
  assert.throws(() => activation.verifyWitness({ ...validWitness, version: '0.0.0' }, expected, nonce), /OFFICIAL_BRIDGE_IDENTITY_MISMATCH/);
  assert.throws(() => activation.verifyWitness({ ...validWitness, build: 'wrong' }, expected, nonce), /WATCHFUSION_RUNTIME_BUILD_MISMATCH/);
  assert.throws(() => activation.verifyWitness({ ...validWitness, hashes: { ...expected.hashes, 'worker.js': 'bad' } }, expected, nonce), /WATCHFUSION_RUNTIME_ASSET_MISMATCH:worker.js/);

  // Fake WebSocket for requestReload (success + refusal) and attest (success + refusal)
  let reloaded = false;
  let reloadAt = 0;
  let refuseReload = false;
  let refuseWitness = false;

  class FakeWS extends EventEmitter {
    constructor() {
      super();
      setImmediate(() => this.emit('open'));
    }
    send(raw) {
      const m = JSON.parse(raw);
      if (m.type === 'hello') {
        setImmediate(() => {
          this.emit('message', JSON.stringify({ type: 'server_session', id: 'srv-1' }));
          this.emit('message', JSON.stringify({ type: 'bridge_status', connected: true, authorityReady: true }));
        });
      } else if (m.type === 'reload_extension') {
        reloadAt = Date.now();
        setImmediate(() => {
          if (refuseReload) {
            this.emit('message', JSON.stringify({ type: 'error', requestId: m.requestId, code: 'BUSY_NOW' }));
          } else {
            this.emit('message', JSON.stringify({ type: 'reloading_extension', requestId: m.requestId }));
            reloaded = true;
          }
        });
      } else if (m.type === 'request_tabs') {
        setImmediate(() => {
          if (refuseWitness) {
            this.emit('message', JSON.stringify({ type: 'error', requestId: m.requestId }));
          } else {
            this.emit('message', JSON.stringify({
              type: 'bridge_activation_witness',
              requestId: m.requestId,
              witness: { ...validWitness, nonce: m.activationNonce },
            }));
          }
        });
      }
    }
    close() {}
  }

  const receipt = {};
  await activation.requestReload({
    WebSocket: FakeWS,
    url: 'ws://127.0.0.1:1/ws',
    health: async () => {},
    receipt,
    timeoutMs: 3000,
    diagnostics: async () => {
      if (!reloaded) return makeDiag();
      return makeDiag({
        extensionSessions: {
          connected: 2, primaryReady: true, pendingEmpty: false,
          primarySessionId: 'sess-2', primaryConnectionEpoch: 6, primaryTabs: 3,
          standby: [{ sessionId: 'sb-1', connectionEpoch: 2, tabs: 0, ready: true }],
          recentTransitions: [
            { type: 'disconnected', sessionId: 'sess-1', connectionEpoch: 5, reason: 'reload', at: reloadAt + 1 },
            { type: 'connected', sessionId: 'sess-2', connectionEpoch: 6, reason: 'hello', at: reloadAt + 2 },
          ],
        },
      });
    },
  });
  assert.equal(receipt.ack, true);
  assert.equal(receipt.dispatched, true);

  reloaded = false;
  refuseReload = true;
  await assert.rejects(
    () => activation.requestReload({ WebSocket: FakeWS, url: 'ws://127.0.0.1:1/ws', health: async () => {}, receipt: {}, timeoutMs: 2000, diagnostics: async () => makeDiag() }),
    /BUSY_NOW/,
  );
  refuseReload = false;

  const attested = await activation.attest({
    WebSocket: FakeWS,
    url: 'ws://127.0.0.1:1/ws',
    diagnostics: async () => makeDiag(),
    expected,
    timeoutMs: 2000,
  });
  assert.equal(attested.version, '1.2.3');

  refuseWitness = true;
  await assert.rejects(
    () => activation.attest({ WebSocket: FakeWS, url: 'ws://127.0.0.1:1/ws', diagnostics: async () => makeDiag(), expected, timeoutMs: 2000 }),
    /WITNESS_REQUEST_REFUSED/,
  );
});

test('eveos_workspace_restore_from_mirror: preview, guards, legacy source, and confirmed IDB restore', async () => {
  const code = fs.readFileSync(path.join(ROOT, 'tools/recovery/eveos_workspace_restore_from_mirror.js'), 'utf8');
  const store = new Map();
  const baseConfig = {
    workspaces: [{ id: 'main', name: 'Main', subTabs: [] }, { id: 'ws1', name: 'Recovered ws_1', subTabs: [] }],
    sidebarGroups: [],
    sidebarManualOrder: { parents: {} },
  };
  const mirrorSnapshot = {
    schema: 'eveos.workspace-metadata.snapshot.v1',
    scope: 'http://127.0.0.1:8765/EveOS.html',
    slotId: 'default',
    bookmarkCount: 2,
    workspaces: [
      { id: 'main', name: 'Main', subTabs: [] },
      { id: 'ws1', name: 'Research', groupId: 'g1', subTabs: [] },
    ],
    sidebarGroups: [{ id: 'g1', name: 'Work' }],
    sidebarManualOrder: { parents: { '': ['main', 'ws1'] } },
  };
  const links = [{ id: 'b1', workspace: 'main' }, { id: 'b2', workspace: 'ws1' }];
  const folders = { 'main::Cat': { nodes: [] } };
  store.set('core_eveV22Config', JSON.parse(JSON.stringify(baseConfig)));
  store.set('core_eveV22Data', links);
  store.set('core_eveV22BookmarkFolders', folders);
  store.set('core_eveWorkspaceMetadataGuardV1', { latest: mirrorSnapshot });

  let confirmAnswers = [true, true];
  let mutateDuringConfirm = false;
  let markCleanCalled = 0;

  const fakeDb = {
    objectStoreNames: { contains: (n) => n === 'keyval' },
    transaction(_storeName, mode) {
      let aborted = false;
      const tx = {
        onabort: null,
        onerror: null,
        oncomplete: null,
        abort() { aborted = true; setImmediate(() => tx.onabort?.()); },
        objectStore() {
          return {
            get(k) {
              const req = { result: undefined, onsuccess: null, onerror: null };
              setImmediate(() => {
                if (aborted) return;
                req.result = store.get(k);
                req.onsuccess?.();
              });
              return req;
            },
            put(v, k) {
              if (mode !== 'readwrite') throw new Error('readonly');
              store.set(k, v);
            },
          };
        },
      };
      setImmediate(() => setImmediate(() => { if (!aborted) tx.oncomplete?.(); }));
      return tx;
    },
  };

  const windowObj = {
    __eveCoreDataLoaded: true,
    __eveCoreDataLoading: false,
    EveCoreStorage: { getStatus: () => ({ backend: 'indexeddb' }) },
    IDBStore: { _db: fakeDb },
    eveState: { links, config: store.get('core_eveV22Config') },
    EveWorkspaceMetadataGuard: {
      revision: 'multi-datapack-2',
      status: () => ({ scope: mirrorSnapshot.scope, slotId: 'default' }),
      currentSnapshot: () => mirrorSnapshot,
      legacySnapshot: () => ({ ...mirrorSnapshot, scope: undefined, slotId: undefined }),
    },
  };

  const ctx = {
    window: windowObj,
    location: { protocol: 'http:', hostname: '127.0.0.1', pathname: '/EveOS.html' },
    document: {
      body: { appendChild() {} },
      createElement: () => ({ click() {}, remove() {} }),
    },
    Blob,
    URL: { createObjectURL: () => 'blob:x', revokeObjectURL() {} },
    confirm: () => {
      const ans = confirmAnswers.shift() ?? false;
      if (mutateDuringConfirm && confirmAnswers.length === 0) {
        store.set('core_eveV22Config', { ...baseConfig, extra: 1 });
      }
      return ans;
    },
    markConfigClean: () => { markCleanCalled += 1; },
    console: { log() {}, warn() {} },
    setTimeout: () => 0,
    Promise,
    Map,
    Set,
    Array,
    Object,
    String,
    Number,
    JSON,
    Date,
    Error,
  };
  vm.runInNewContext(code, ctx, { filename: 'eveos_workspace_restore_from_mirror.js' });
  // Idempotent reload branch
  vm.runInNewContext(code, ctx, { filename: 'eveos_workspace_restore_from_mirror.js' });

  const recovery = windowObj.EveWorkspaceMirrorRecovery;
  assert.equal(recovery.version, 1);

  const prev = await recovery.preview();
  assert.equal(prev.mode, 'READ_ONLY');
  assert.equal(prev.source, 'CURRENT_SCOPED');
  assert.equal(prev.wouldChange, 'CONFIG ONLY');

  const legacyPrev = await recovery.preview({ source: 'legacy' });
  assert.equal(legacyPrev.source, 'EXPLICIT_UNSCOPED_LEGACY');

  await assert.rejects(() => recovery.preview({ source: 'bogus' }), /Invalid metadata source/);

  // Cancel at first confirmation
  confirmAnswers = [false];
  assert.equal((await recovery.restore()).cancelled, true);

  // Detect mid-confirmation mutation & abort
  mutateDuringConfirm = true;
  confirmAnswers = [true, true];
  await assert.rejects(() => recovery.restore(), /Configuration changed during confirmation/);
  mutateDuringConfirm = false;
  store.set('core_eveV22Config', JSON.parse(JSON.stringify(baseConfig)));

  // Full confirmed restore commits config & marks clean
  confirmAnswers = [true, true];
  const res = await recovery.restore();
  assert.equal(res.restored, true);
  assert.equal(markCleanCalled, 1);
  assert.equal(store.get('core_eveV22Config').workspaces[1].name, 'Research');

  // Re-running restore reports alreadyCurrent
  assert.equal((await recovery.restore()).alreadyCurrent, true);
});
