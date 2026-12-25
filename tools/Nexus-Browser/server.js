const http = require('http');
const path = require('path');
const { WebSocketServer, WebSocket } = require('ws');
const localTargets = require('./local-targets/manager'), appTargets = require('./app-targets/manager');
const { createDexServerRouting } = require('./dex/server-routing'), { createProviderControlRouting } = require('./dex/provider-control-routing'), { createProviderTargetSpawnRouting } = require('./dex/provider-target-spawn-routing');
const { createQualificationRestartHook } = require('./dex/qualification-restart'), { createQualificationRouting } = require('./dex/qualification-routing');
const { createDexStateStore } = require('./dex/state-store'), { createDexServerScheduler } = require('./dex/server-scheduler'), { createDoneWatchDelivery } = require('./dex/done-watch-delivery');
const { startPostIdleMaintenance } = require('./dex/server-post-idle'), { startTaskCompletion } = require('./dex/server-task-completion'), { createServerStreamNudgeAuth } = require('./dex/server-stream-nudge-auth');
const { createEnsureDexClient } = require('./dex/server-ensure-ui');
const finalState = require('./dex/server-scheduler-state');
const finalReceiptDisposition = require('./dex/final-receipt-disposition');
const { createServerDurability } = require('./dex/server-durability');
const { createExtensionSessionArbiter } = require('./dex/extension-session-arbiter');
const { assetRevision } = require('./server-asset-revision');
const { ADAPTER_REVISION: EXPECTED_ADAPTER_REVISION } = require('./extension/content/provider-adapter-revision');
const { createDiagnosticsSnapshot } = require('./server-diagnostics'), { createServerLocalRelay } = require('./dex/server-local-relay'), { createAppTargetServerController } = require('./app-targets/server-controller');
const { createServerLocalMessaging } = require('./server-local-messaging');
const { createMachineSpacesController } = require('./machine-spaces/server-controller'), { createEngineeringIncidentBridge } = require('./dex/engineering-incident'), { createEngineeringCycle } = require('./dex/engineering-cycle'), { createSupervisedJobCoordinator } = require('./machine-spaces/supervised-job'), { createSupervisedJobStore } = require('./machine-spaces/supervised-job-store');
const { createTerminalOperator } = require('./dex/terminal-operator'), { routeTerminalOperator } = require('./dex/server-terminal-operator-route'), { launchRoomTui } = require('./dex/room-tui-launch');
const { attachWebSocketHeartbeat } = require('./dex/ws-heartbeat'), { createDisposableRoomCleanup } = require('./dex/disposable-room-cleanup'), { createHumanInputLeaseAuthority } = require('./dex/human-input-leases'), { createHumanInputServerRoute } = require('./dex/server-human-input-route');
const runtimeConfig = require('./runtime-config');
const { createHttpHandler, websocketOriginAllowed } = require('./server-http');
const { createSafeSend, guardAsyncHandler, requestIdFromRaw } = require('./server-socket-safety');
const { attachSupervisorHealth } = require('./server-supervisor-health');
const { createServerDexViewerLease } = require('./dex/viewer-lease');
const { createTloProductionAssembly } = require('./dex/tlo-production-assembly'), { createSafeTloActivationRunnerGate, inspectPrivateStorage } = require('./dex/tlo-activation-runner-gate'), { readLocalAuth } = require('./dex/task-completion-local-auth'), { gitState } = require('./dex/post-idle-maintenance');
const HOST = process.env.HOST || '127.0.0.1', PORT = runtimeConfig.servicePort();
const RUNTIME_URLS = runtimeConfig.urls(PORT);
const PUBLIC_DIR = path.join(__dirname, 'public'), SERVER_SESSION_ID = `${process.pid}-${Date.now().toString(36)}`;
const ASSET_REVISION = assetRevision();
const { createServerNovaWatch } = require('./dex/server-novawatch');
const handleHttp = createHttpHandler({ host: HOST, port: PORT, publicDir: PUBLIC_DIR, diagnostics: diagnosticsSnapshot });
let novaWatch = null;
const server = http.createServer((req, res) => (novaWatch?.handleHttp(req, res) ? undefined : handleHttp(req, res)));
attachSupervisorHealth({ server, sessionId: SERVER_SESSION_ID });
const wss = new WebSocketServer({ noServer: true });
const heartbeat = attachWebSocketHeartbeat(wss);
let extensionSocket = null, doneWatchControlSocket = null;
const extensionSessions = createExtensionSessionArbiter({
  isOpen: (ws) => ws?.readyState === WebSocket.OPEN,
  onAuthoritySettled: (state) => {
    if (!state.ready) return;
    syncExtensionAuthority(state);
    broadcastUi({ type: 'tabs_update', providers: lastProviders, tabs: lastTabs, target: lastTarget });
    dexScheduler.resume();
  }
});
const uiSockets = new Set();
let lastTabs = [], lastProviders = [], lastTarget = null, lastLocalTargets = [];
let dexStateStore = createDexStateStore(), durability = createServerDurability();
let postIdleMaintenance = null, taskCompletion = null, engineeringIncidentBridge = null, engineeringCycle = null, humanInputRoute = null, viewerLease = null;
function configureDurability(o = {}) { const prev = { durability, dexStateStore }; if (o.durability) durability = o.durability; if (o.dexStateStore) dexStateStore = o.dexStateStore; return prev; }
const safeSend = createSafeSend({
  openState: WebSocket.OPEN,
  onError: (error, detail) => console.error(`[bridge] websocket send ${detail?.phase || 'error'}: ${error.message}`)
});
function broadcastUi(payload) { for (const ws of uiSockets) safeSend(ws, payload); }
function syncExtensionAuthority(state = extensionSessions.current()) {
  extensionSocket = state.socket;
  if (state.snapshot) { lastTabs = state.snapshot.tabs; lastProviders = state.snapshot.providers; lastTarget = state.snapshot.target; }
  return state;
}
function broadcastDexState(snapshot = dexStateStore.load()) { for (const ws of uiSockets) if (ws.clientKind === 'dex') safeSend(ws, { type: 'dex_state_snapshot', snapshot }); }
const humanInputLeases = createHumanInputLeaseAuthority({ serverEpoch: SERVER_SESSION_ID });
const dexRouting = createDexServerRouting({ uiSockets, safeSend,
  onPrimaryChanged: ({ generation }) => humanInputLeases.setControllerGeneration(generation) });
const supervisedJobs = createSupervisedJobCoordinator({ store: createSupervisedJobStore() }); const machineSpaces = createMachineSpacesController({ safeSend, uiSockets, supervisedJobs, humanInputAuthority: humanInputLeases, isPrimaryDex: (ws) => dexRouting.isPrimaryDex(ws), getState: () => dexStateStore.load(), saveState: (snapshot) => dexStateStore.save(snapshot), broadcastState: broadcastDexState, onSupervisedJobSettled: (job, plan) => engineeringCycle?.onJobSettled(job, plan) });
const ensureDexClient = createEnsureDexClient({
  dexRouting, sendToExtension: (payload) => safeSend(extensionSocket, payload)
});
const qualificationRestart = createQualificationRestartHook(), providerTargetSpawnRouting = createProviderTargetSpawnRouting({ safeSend, getExtensionSocket: () => extensionSocket });
const disposableRoomCleanup = createDisposableRoomCleanup({ load: () => dexStateStore.load(), save: (snapshot) => dexStateStore.save(snapshot), closeTarget: (input) => providerTargetSpawnRouting.close(input), broadcastState: broadcastDexState });
const providerControlRouting = createProviderControlRouting({
  uiSockets,
  safeSend,
  ensureDexClient,
  machineCommandRouter: machineSpaces.providerControl,
  getDexClient: () => dexRouting.dexClient(), getScheduler: () => dexScheduler, getState: () => dexStateStore.load(), saveState: (snapshot) => dexStateStore.save(snapshot), broadcastState: broadcastDexState,
  getRuntimeState: () => ({ tabs: lastTabs, localTargets: lastLocalTargets, providers: lastProviders }),
  getMaintenance: () => postIdleMaintenance, maintenanceBusy: () => !!postIdleMaintenance?.leaseActive(), getExtension: () => { const s = extensionSessions.current(); return { socket: extensionSocket, ready: s.ready, epoch: s.primaryConnectionEpoch, sessionCount: s.sessionCount, targets: lastTabs }; }, spawnTarget: (input) => providerTargetSpawnRouting.spawn(input), closeTarget: (input) => providerTargetSpawnRouting.close(input), recordIncident: (input) => { const event = durability.recordIncident(input); console.log(`[bridge] incident ${event.code} [${event.requestId || 'n/a'}] source=${event.source || 'unknown'}`); return event; },
  issueUiAuthorization: (input) => humanInputRoute?.issueProviderAuthorization(input) || null,
  revokeUiAuthorization: (input) => humanInputRoute?.revokeProviderAuthorization(input) || false,
  async validateSource(source, ws) {
    if (ws?.role === 'provider-control-extension') {
      return source?.targetClassId === 'online-origin'
        && Number.isInteger(Number(source?.targetId))
        && !!source?.providerId
        && !!source?.url;
    }
    if (source?.targetClassId !== 'local-origin') return false;
    const target = await localTargets.getLocalTarget(String(source?.targetId || ''));
    if (!target || target.providerId !== source?.providerId) return false;
    Object.assign(source, target, { targetId: target.id });
    return true;
  }
});
const streamNudgeAuth = createServerStreamNudgeAuth({ getState: () => dexStateStore.load(), getTabs: () => lastTabs,
  extensionReady: () => extensionSessions.current().ready && extensionSessions.current().sessionCount === 1,
  maintenanceBusy: () => !!postIdleMaintenance?.leaseActive(), reconcileFinal: (event) => dexScheduler.handleTransportEvent(event),
  expectedAdapterRevision: () => EXPECTED_ADAPTER_REVISION, reloadSafe: () => !!postIdleMaintenance?.readyRooms?.() && extensionSessions.current().ready && extensionSessions.current().sessionCount === 1 });
const doneWatchDelivery = createDoneWatchDelivery({ load: () => dexStateStore.load(), save: (snapshot) => dexStateStore.save(snapshot), broadcastState: broadcastDexState, safeSend, getSocket: () => extensionSessions.current().ready && extensionSessions.current().sessionCount === 1 && doneWatchControlSocket?.doneWatchVersion === 1 ? doneWatchControlSocket : null, getTabs: () => lastTabs });
const qualificationRouting = createQualificationRouting({ safeSend, getExtensionSocket: () => extensionSocket, getDurability: () => durability, getStateStore: () => dexStateStore, restartHook: qualificationRestart, serverSessionId: SERVER_SESSION_ID });
const phase3dTlo = createTloProductionAssembly({ serverSessionId: SERVER_SESSION_ID, getDurability: () => durability, getStateStore: () => dexStateStore });
const phase3dActivationGate = createSafeTloActivationRunnerGate({ readSecret: () => readLocalAuth(), readInventory: () => { const snapshot = dexStateStore.load(), rooms = snapshot?.rooms || [], orchestration = dexScheduler?.diagnostics?.() || {}; return { serverSessionId: SERVER_SESSION_ID, serverPid: process.pid, gitHead: gitState().head, gitClean: !gitState().dirty, sourceFingerprint: phase3dTlo.source.fingerprint, dexRooms: rooms.length, privateStorage: inspectPrivateStorage(runtimeConfig.dataDir()), pending: { providerControls: providerControlRouting.pending?.size || 0, targetOperations: providerTargetSpawnRouting.pending?.size || 0, controlReceipts: rooms.filter((room) => !!room.pendingProviderControlReceipt).length, recoveryRooms: orchestration.recoveryRooms?.length || 0, pendingRooms: orchestration.pendingRooms?.length || 0, queuedIncoming: (orchestration.queuedIncoming || []).reduce((sum, item) => sum + Number(item.queued || 0), 0), activeTurn: orchestration.active ? 1 : 0 }, tlo: phase3dTlo.status() }; }, operations: { 'history-export': () => phase3dTlo.control.preflight(), handoff: () => phase3dTlo.control.handoff(), activation: () => phase3dTlo.control.activate(), rollback: () => phase3dTlo.control.rollback(), 'first-inference': (payload) => phase3dTlo.control.authorizeFirstInference(payload) } });
const serverDexSource = { clientKind: 'dex' };
const { selectedLocalTarget, sendLocalStatus, sendLocalEvent, broadcastLocalStatus, mirrorPromptToConsoles } = createServerLocalMessaging({
  safeSend, uiSockets, localTargets, dexRouting, getTargets: () => lastLocalTargets
});
const serverLocalRelay = createServerLocalRelay({ localTargets, mirrorPrompt: (targetId, msg, target) => mirrorPromptToConsoles(targetId, serverDexSource, msg, target), emitEvent: (targetId, payload) => sendLocalEvent(targetId, serverDexSource, payload), broadcastStatus: (targetId) => broadcastLocalStatus(targetId, serverDexSource), tloBackendOwnership: phase3dTlo.ownershipSeam }); const appTargetController = createAppTargetServerController({ appTargets, safeSend, uiSockets, getDurability: () => durability, maintenanceBusy: () => !!postIdleMaintenance?.leaseActive() });
const dexScheduler = createDexServerScheduler({ stateStore: { load: () => dexStateStore.load(), save: (snapshot) => dexStateStore.save(snapshot) }, durability: { beforeDispatch: (...args) => durability.beforeDispatch(...args), observe: (...args) => durability.observe(...args), markFailed: (...args) => durability.markFailed(...args), query: (...args) => durability.query(...args) }, getOnlineTargets: () => lastTabs, getProviders: () => lastProviders, getSelectedOnlineTarget: () => lastTarget, getLocalTargets: async (force = false) => { if (force) await refreshLocalTargets(null, { force: true }); return lastLocalTargets; }, getAppTargets: async (force = false) => appTargets.listAppTargets({ force }), isExtensionAvailable: () => !!extensionSocket && extensionSocket.readyState === WebSocket.OPEN && extensionSessions.current().ready, sendExtension: (payload) => safeSend(extensionSocket, payload), sendLocalPrompt: serverLocalRelay.sendLocalPrompt, sendAppPrompt: appTargets.sendAppPrompt, captureLocalLatest: localTargets.captureLocalLatest, captureAppLatest: appTargets.captureAppLatest, broadcastState: broadcastDexState, broadcastEvent: (payload) => safeSend(dexRouting.dexClient(), payload), maintenanceBusy: () => !!postIdleMaintenance?.leaseActive(),
  onTurnSettled: () => { doneWatchDelivery.flush(); taskCompletion?.flush(); engineeringCycle?.reconcile(); providerControlRouting.flushLocalIntents().catch((error) => console.log('[bridge] local provider-control delivery: ' + error.message)); postIdleMaintenance?.tick().catch((error) => console.log('[bridge] post-idle tick: ' + error.message)); }, recordIncident: (input) => durability.recordIncident(input) }); engineeringIncidentBridge = createEngineeringIncidentBridge({ load: () => dexStateStore.load(), save: (snapshot) => dexStateStore.save(snapshot), scheduler: dexScheduler, broadcastState: broadcastDexState }); engineeringCycle = createEngineeringCycle({ load: () => dexStateStore.load(), save: (snapshot) => dexStateStore.save(snapshot), broadcastState: broadcastDexState, machineSpaces, incidentBridge: engineeringIncidentBridge, repoRoot: runtimeConfig.EVEOS_ROOT }); for (const recovered of supervisedJobs.recovered()) engineeringCycle.onJobSettled(recovered);
humanInputRoute = createHumanInputServerRoute({ authority: humanInputLeases, dexRouting, stateStore: { load: () => dexStateStore.load(), save: (snapshot) => dexStateStore.save(snapshot) }, scheduler: dexScheduler, providerControlRouting, maintenanceBusy: () => !!postIdleMaintenance?.leaseActive(), broadcastState: broadcastDexState, safeSend });
const terminalOperator = createTerminalOperator({
  load: () => dexStateStore.load(), save: (snapshot) => dexStateStore.save(snapshot),
  scheduler: dexScheduler, broadcastState: broadcastDexState,
  maintenanceBusy: () => !!postIdleMaintenance?.leaseActive(),
  targetAvailable: (id) => !!machineSpaces.broker.target(id), machineBroker: machineSpaces.broker,
  viewerLease: viewerLease = createServerDexViewerLease({ uiSockets, safeSend, loadRooms: () => dexStateStore.load()?.rooms || [], scheduler: dexScheduler, maintenanceBusy: () => !!postIdleMaintenance?.leaseActive?.(), providerControlPending: () => !!providerControlRouting.pending?.size || !!providerTargetSpawnRouting.pending?.size }),
  repoRoot: runtimeConfig.EVEOS_ROOT
});
postIdleMaintenance = startPostIdleMaintenance({
  dexStateStore, providerControlRouting, providerTargetSpawnRouting, dexScheduler,
  localTargets, serverLocalRelay, serverSessionId: SERVER_SESSION_ID, broadcastState: broadcastDexState, machineTargetsBusy: () => machineSpaces.broker.listTargets().some(target => target.busy) || !!machineSpaces.supervisedJobs?.snapshot?.().jobs.some(job => ["queued", "running", "deferred"].includes(job.state))
});
taskCompletion = startTaskCompletion({ dexStateStore, localTargets, safeSend, getTabs: () => lastTabs,
  getSocket: () => extensionSessions.current().ready && extensionSessions.current().sessionCount === 1 && doneWatchControlSocket?.doneWatchVersion === 1 ? doneWatchControlSocket : null });
const readDiagnostics = createDiagnosticsSnapshot(() => ({ dexStateStore, durability, localTargets, appTargetController, extensionSocket, extensionSessions, uiSockets, lastTabs, lastLocalTargets, dexScheduler, providerControlRouting, providerTargetSpawnRouting, postIdleMaintenance, taskCompletion, streamNudgeAuth, viewerLease, phase3dTlo: phase3dTlo.status(), SERVER_SESSION_ID, ASSET_REVISION, WebSocket }));
function diagnosticsSnapshot() { return readDiagnostics(); }
function extensionStatus() {
  return { type: 'bridge_status', connected: !!extensionSocket && extensionSocket.readyState === WebSocket.OPEN, authorityReady: extensionSessions.current().ready,novawatchReceiptV2:extensionSocket?.novawatchReceiptV2===true };
}
function classSnapshot() {
  return { type: 'target_classes_update', classes: [...localTargets.publicTargetClasses(), ...appTargets.publicTargetClasses(), ...machineSpaces.publicTargetClasses()], localTargetTypes: localTargets.publicLocalTargetTypes(), appTargetTypes: appTargets.publicAppTargetTypes(), terminalTargetTypes: machineSpaces.publicTargetTypes() };
}
async function refreshLocalTargets(destination = null, { force = false } = {}) {
  lastLocalTargets = await localTargets.listLocalTargets({ force });
  const destinations = destination ? [destination] : [...uiSockets];
  for (const ws of destinations) {
    if (ws.localTargetId && !lastLocalTargets.some((target) => target.id === ws.localTargetId)) ws.localTargetId = null;
    safeSend(ws, { type: 'local_targets_update', targets: lastLocalTargets, target: selectedLocalTarget(ws) });
    if (ws.localTargetId) sendLocalStatus(ws);
  }
  return lastLocalTargets;
}
function forwardToExtension(payload, source) {
  if (!safeSend(extensionSocket, payload)) {
    safeSend(source, { type: 'error', requestId: payload.requestId || null, code: 'EXTENSION_OFFLINE', message: 'The browser extension bridge is not connected.' });
  }
}
novaWatch = createServerNovaWatch({
  SERVER_SESSION_ID, safeSend, forwardToExtension, WebSocket,
  getExtensionSocket: () => extensionSocket, getExtensionSession: () => extensionSessions.current(),
  getLastTarget: () => lastTarget, getLastTabs: () => lastTabs,
  getDurability: () => durability, isMaintenanceBusy: () => !!postIdleMaintenance?.leaseActive()
});
async function handleLocalUiCommand(ws, msg) {
  if (msg.type === 'request_local_targets') { await refreshLocalTargets(ws, { force: !!msg.force }); return true; }
  if (msg.type === 'request_local_status') {
    if (!sendLocalStatus(ws, String(msg.targetId || ws.localTargetId || ''))) {
      safeSend(ws, { type: 'error', code: 'LOCAL_TARGET_NOT_SELECTED', message: 'No Local-Origin target is selected.' });
    }
    return true;
  }
  if (msg.type === 'select_local_target') {
    const target = await localTargets.getLocalTarget(String(msg.targetId || ''));
    if (!target) {
      safeSend(ws, { type: 'error', code: 'LOCAL_TARGET_NOT_FOUND', message: 'That Local-Origin target is not available.' });
      return true;
    }
    ws.localTargetId = target.id;
    safeSend(ws, { type: 'local_target_selected', target, status: localTargets.getLocalTargetStatus(target.id) });
    console.log(`[bridge] local target_selected: ${target.id} (${target.title}) [${ws.clientKind}]`);
    return true;
  }
  if (msg.type === 'capture_latest' && msg.targetClassId === 'local-origin') {
    const targetId = String(msg.targetId || ws.localTargetId || '');
    try {
      const result = await localTargets.captureLocalLatest({ targetId });
      safeSend(ws, {
        type: 'capture_result', requestId: msg.requestId || null, text: result.text || '',
        targetClassId: 'local-origin', targetId, providerId: result.target?.providerId,
        providerName: result.target?.providerName, attachedPid: result.attachedPid || null
      });
    } catch (error) {
      safeSend(ws, {
        type: 'error', requestId: msg.requestId || null, code: error.code || 'LOCAL_CAPTURE_FAILED',
        message: error.message, targetClassId: 'local-origin', targetId
      });
    }
    return true;
  }
  if (msg.type === 'send_prompt' && msg.targetClassId === 'local-origin') {
    const targetId = String(msg.targetId || ws.localTargetId || '');
    const target = await localTargets.getLocalTarget(targetId);
    if (!target) {
      safeSend(ws, { type: 'error', requestId: msg.requestId || null, code: 'LOCAL_TARGET_NOT_FOUND', message: 'That Local-Origin target is not available.' });
      return true;
    }
    const gate = await durability.beforeDispatch(msg, {
      targetClassId: 'local-origin', targetId, providerId: target.providerId
    });
    if (!gate.ok) {
      safeSend(ws, { type: 'error', requestId: msg.requestId || null, code: 'DUPLICATE_DISPATCH_BLOCKED', message: 'Durable turn ledger blocked a duplicate local dispatch.' });
      return true;
    }
    console.log(`[bridge] local send_prompt [${msg.requestId}] -> ${targetId}: ${String(msg.text || '').slice(0, 80)}`);
    mirrorPromptToConsoles(targetId, ws, msg, target);
    try {
      const turn = localTargets.sendLocalPrompt({
        targetId, requestId: msg.requestId, text: msg.text,
        emit: (payload) => {
          durability.observe(payload, { targetClassId: 'local-origin', targetId, providerId: target.providerId }).catch(() => {});
          sendLocalEvent(targetId, ws, payload);
        }
      });
      broadcastLocalStatus(targetId, ws);
      await turn;
      broadcastLocalStatus(targetId, ws);
    } catch (error) {
      sendLocalEvent(targetId, ws, {
        type: 'error', requestId: msg.requestId || null, code: error.code || 'LOCAL_TARGET_ERROR',
        message: error.message, targetClassId: 'local-origin'
      });
      broadcastLocalStatus(targetId, ws);
    }
    return true;
  }
  return false;
}
wss.on('connection', (ws, req) => {
  ws.role = null; ws.remoteAddress = req?.socket?.remoteAddress || '';
  ws.clientKind = 'browser'; ws.terminalOperatorOrigin = req?.headers?.origin || null;
  ws.localTargetId = null; ws.appTargetId = null;
  ws.on('message', guardAsyncHandler(async (raw) => {
    let msg;
    try { msg = JSON.parse(String(raw)); }
    catch { safeSend(ws, { type: 'error', code: 'BAD_JSON', message: 'Bridge received invalid JSON.' }); return; }
    if (msg.type === 'hello') {
      if (msg.role === 'qualification') { qualificationRouting.accept(ws); return; }
      if (msg.role === 'tlo-activation-runner') { if (!['127.0.0.1','::1','::ffff:127.0.0.1'].includes(ws.remoteAddress)) { safeSend(ws, { type: 'error', code: 'TLO_ACTIVATION_LOCAL_ONLY', message: 'Runner requires a local socket.' }); return; } ws.role = msg.role; safeSend(ws, { type: 'tlo_activation_hello', serverSessionId: SERVER_SESSION_ID, serverPid: process.pid, sourceFingerprint: phase3dTlo.source.fingerprint }); return; }
      if (msg.role === 'extension') {
        ws.novawatchReceiptV2=msg.novawatchReceiptV2===true;
        ws.role = 'extension';
        const state = syncExtensionAuthority(extensionSessions.register(ws));
        console.log(`[bridge] extension connected [${state.socket === ws ? 'primary' : 'standby'}] session=${state.primarySessionId || 'pending'} epoch=${state.primaryConnectionEpoch || 0} sessions=${state.sessionCount}`);
        broadcastUi(extensionStatus());
        safeSend(ws, { type: 'request_tabs' });
        return;
      }
      if (msg.role === 'provider-control-extension') {
        ws.role = 'provider-control-extension'; ws.doneWatchVersion = msg.doneWatchVersion === 1 ? 1 : 0; providerControlRouting.providerControlConnected(ws); doneWatchControlSocket = ws; doneWatchDelivery.flush(); taskCompletion.flush();
        console.log('[bridge] provider-control extension connected');
        return;
      }
      if (msg.role === 'ui') {
        ws.role = 'ui';
        ws.uiHolderId = /^nexus-viewer-[A-Za-z0-9-]{8,160}$/.test(String(msg.uiHolderId || ''))
          ? String(msg.uiHolderId) : null;
        ws.clientKind = msg.clientKind === 'console' ? 'console'
          : msg.clientKind === 'dex' ? 'dex'
            : msg.clientKind === 'provider-control' ? 'provider-control'
              : msg.clientKind === 'maintenance' ? 'maintenance' : msg.clientKind === 'machine-chat-approval' ? 'machine-chat-approval'
                  : msg.clientKind === 'terminal-operator' ? 'terminal-operator' : msg.clientKind === 'tui-launch' ? 'tui-launch' : 'browser';
        uiSockets.add(ws);
        console.log(`[bridge] ui connected [${ws.clientKind}]`);
        if (ws.clientKind === 'dex') {
          humanInputLeases.registerSocket(ws);
          const primary = dexRouting.registerDex(ws);
          safeSend(ws, { type: 'dex_runtime_role', role: primary ? 'primary' : 'standby' });
        }
        safeSend(ws, { type: 'server_session', id: SERVER_SESSION_ID, assetRevision: ASSET_REVISION, novawatchExactInspect: true, novawatchManualQualification: true, novawatchAutomaticQualification: true, novawatchRecurring: true });
        if (ws.clientKind === 'dex') safeSend(ws, { type: 'dex_state_snapshot', snapshot: dexStateStore.load() });
        safeSend(ws, extensionStatus()); safeSend(ws, classSnapshot());
        safeSend(ws, { type: 'local_targets_update', targets: lastLocalTargets, target: selectedLocalTarget(ws), refreshing: true });
        appTargetController.announce(ws, { refreshing: true });
        if (extensionSessions.current().ready) safeSend(ws, { type: 'tabs_update', providers: lastProviders, tabs: lastTabs, target: lastTarget });
        appTargetController.refresh(ws).catch((error) => console.log('[bridge] App-Origin discovery: ' + error.message));
        refreshLocalTargets(ws).catch((error) => console.log('[bridge] Local-Origin discovery: ' + error.message));
        return;
      }
      safeSend(ws, { type: 'error', code: 'BAD_ROLE', message: 'Unsupported hello.role.' });
      return;
    }
    if (msg.type === 'ping') { safeSend(ws, { type: 'pong', at: Date.now() }); return; }
    if (ws.role === 'qualification') { await qualificationRouting.handle(ws, msg); return; }
    if (ws.role === 'tlo-activation-runner') { safeSend(ws, await phase3dActivationGate.handle(msg)); return; }
    if (ws.role === 'provider-control-extension') {
      if ((ws === doneWatchControlSocket && await streamNudgeAuth.handle(ws, msg, safeSend)) || doneWatchDelivery.handleAck(ws, msg) || taskCompletion.handleAck(ws, msg) || await providerControlRouting.handle(ws, msg)) return;
      safeSend(ws, { type: 'error', requestId: msg.requestId || null, code: 'BAD_PROVIDER_CONTROL_COMMAND', message: `Unsupported provider-control command: ${msg.type}` });
      return;
    }
    if (ws.role === 'ui') {
      if (humanInputRoute.handle(ws, msg)) return;
      if (ws.clientKind === 'tui-launch') { safeSend(ws, await launchRoomTui({ ws, msg, snapshot: dexStateStore.load(), port: PORT })); return; }
      if (ws.clientKind === 'terminal-operator') {
        safeSend(ws, routeTerminalOperator(ws, msg, terminalOperator));
        return;
      }
      if (ws.clientKind === 'maintenance' && await taskCompletion.handleCommand(ws, msg)) return;
      if (ws.clientKind === 'maintenance' && ['cleanup_disposable_rooms', 'resolve_passive_recovery'].includes(msg.type)) { if (postIdleMaintenance.leaseActive()) { safeSend(ws, { type: 'error', code: 'POST_IDLE_LEASE_BUSY', message: 'Another maintenance operation owns the exclusive lease.' }); return; } const result = msg.type === 'cleanup_disposable_rooms' ? await disposableRoomCleanup.run(msg.requestId) : dexScheduler.resolvePassiveRecovery({ roomId: msg.roomId, requestId: msg.recoveryRequestId, reason: msg.reason }); if (msg.type === 'resolve_passive_recovery' && result.ok) broadcastDexState(dexStateStore.load()); safeSend(ws, msg.type === 'cleanup_disposable_rooms' ? result : { type: 'resolve_passive_recovery_result', requestId: msg.requestId || null, ...result }); return; }
      if (await machineSpaces.handle(ws, msg) || await providerControlRouting.handle(ws, msg) || await appTargetController.handle(ws, msg)) return;
      if (ws.clientKind === 'dex' && ['select_target', 'ensure_target', 'send_prompt', 'capture_latest'].includes(msg.type)) {
        safeSend(ws, { type: 'error', requestId: msg.requestId || null, code: 'DEX_SERVER_SCHEDULER_OWNS_TRANSPORT', message: 'Localhost scheduler owns Dex provider transport.' }); return;
      }
      if (await novaWatch.handleUiMessage(ws, msg)) return;
      const allowed = new Set([
        'request_tabs', 'select_target', 'ensure_target', 'send_prompt', 'capture_latest',
        'request_search_results', 'request_local_targets', 'select_local_target', 'request_local_status',
        'ensure_app_mirror', 'sync_app_mirror', 'request_app_mirror_status',
        'reload_extension', 'reload_tab'
      ]);
      if (ws.clientKind === 'dex' && !dexRouting.isPrimaryDex(ws)
          && !['request_tabs', 'request_local_targets', 'request_local_status', 'request_app_mirror_status'].includes(msg.type)) {
        safeSend(ws, { type: 'error', requestId: msg.requestId || null, code: 'DEX_RUNTIME_STANDBY', message: 'Standby Dex tab cannot dispatch or mutate runtime state.' });
        return;
      }
      if (!allowed.has(msg.type)) {
        safeSend(ws, { type: 'error', requestId: msg.requestId || null, code: 'BAD_UI_COMMAND', message: `Unsupported UI command: ${msg.type}` });
        return;
      }
      if (postIdleMaintenance.leaseActive() && ['send_prompt','reload_extension','reload_tab','select_target','ensure_target','ensure_app_mirror','sync_app_mirror'].includes(msg.type)) {
        safeSend(ws, { type: 'error', code: 'POST_IDLE_LEASE_BUSY', message: 'Post-idle maintenance holds the exclusive dispatch lease.' }); return;
      }
      dexRouting.noteUiCommand(ws, msg);
      if (await handleLocalUiCommand(ws, msg)) return;
      if (msg.type === 'send_prompt') {
        if (novaWatch.isAutoSendPending()) {
          safeSend(ws, { type: 'error', requestId: msg.requestId, code: 'NOVAWATCH_EXACT_SEND_PENDING' }); return;
        }
        if (!extensionSocket || extensionSocket.readyState !== WebSocket.OPEN) {
          safeSend(ws, { type: 'error', requestId: msg.requestId || null, code: 'EXTENSION_OFFLINE', message: 'The browser extension bridge is not connected.' });
          return;
        }
        if (!extensionSessions.current().ready) {
          safeSend(ws, { type: 'error', requestId: msg.requestId || null, code: 'EXTENSION_SYNC_PENDING', message: 'Waiting for an authoritative extension tab snapshot; no prompt was dispatched.' });
          return;
        }
        const gate = await durability.beforeDispatch(msg, {
          targetClassId: 'online-origin', targetId: lastTarget?.id || null, providerId: lastTarget?.providerId || null
        });
        if (!gate.ok) {
          safeSend(ws, { type: 'error', requestId: msg.requestId || null, code: 'DUPLICATE_DISPATCH_BLOCKED', message: 'Durable turn ledger blocked a duplicate online dispatch.' });
          return;
        }
        console.log(`[bridge] ui send_prompt [${msg.requestId}]: ${msg.text.slice(0, 80)}`);
      }
      else if (msg.type === 'select_target') console.log(`[bridge] ui select_target: tab ${msg.tabId}`);
      else if (msg.type === 'ensure_app_mirror') console.log('[bridge] ui ensure_app_mirror');
      else if (msg.type === 'sync_app_mirror') console.log(`[bridge] ui sync_app_mirror hard=${msg.hard !== false}`);
      else if (msg.type === 'reload_extension') console.log('[bridge] ui reload_extension');
      else if (msg.type === 'reload_tab') console.log(`[bridge] ui reload_tab: tab ${msg.tabId}`);
      else if (msg.type === 'request_search_results') console.log(`[bridge] ui request_search_results [${msg.requestId}] stage ${msg.searchIndex ?? 0}`);
      forwardToExtension(msg, ws);
      return;
    }
    if (ws.role === 'extension') {
      if (msg.type === 'tabs_update') {
        const state = syncExtensionAuthority(extensionSessions.update(ws, msg));
        console.log(`[bridge] extension tabs_update: ${Array.isArray(msg.tabs) ? msg.tabs.length : 0} tab(s) [${state.socket === ws ? 'primary' : `standby; authoritative=${lastTabs.length}`} primary=${state.primarySessionId || 'none'} epoch=${state.primaryConnectionEpoch || 0} sessions=${state.sessionCount}]`);
        if (state.socket !== ws || !state.ready) return;
        dexScheduler.resume(); doneWatchDelivery.flush(); taskCompletion.flush();
      } else if (extensionSocket !== ws) return;
      if (await novaWatch.handleExtensionMessage(ws, msg)) return;
      await durability.observe(msg, {
        targetClassId: 'online-origin', targetId: msg.tabId || lastTarget?.id || null,
        providerId: msg.providerId || lastTarget?.providerId || null
      }).catch(() => {});
      if (providerControlRouting.observeExtension(msg, ws) || providerTargetSpawnRouting.observe(msg)) return;
      if (qualificationRouting.observeExtension(msg)) return;
      if (msg.type === 'target_selected') { lastTarget = msg.target || null; console.log(`[bridge] extension target_selected: tab ${lastTarget?.id} (${lastTarget?.title})`); }
      else if (msg.type === 'target_lost') { lastTarget = null; console.log(`[bridge] extension target_lost: ${msg.message}`); }
      else if (msg.type === 'prompt_accepted') console.log(`[bridge] extension prompt_accepted [${msg.requestId}] on tab ${msg.tabId}`);
      else if (msg.type === 'response_final') console.log(`[bridge] extension response_final [${msg.requestId}]: ${(msg.text || '').slice(0, 100)}... (${(msg.text || '').length} chars)`);
      else if (msg.type === 'search_results_result') console.log(`[bridge] extension search_results_result [${msg.requestId}] stage ${msg.searchIndex ?? 0}: ${(msg.results || []).length} page(s)`);
      else if (msg.type === 'error') console.log(`[bridge] extension error [${msg.requestId || 'n/a'}]: ${msg.code} - ${msg.message}`);
      await dexScheduler.handleTransportEvent(msg);
      if (msg.type === 'response_final' && msg.requestId) {
        const receipt = finalReceiptDisposition.finalDisposition(dexStateStore.load(), msg.requestId, {
          currentRequestId: dexScheduler.diagnostics?.()?.current?.requestId || null, findFinalReceipt: finalState.findFinalReceipt
        });
        if (receipt) safeSend(ws, receipt);
      }
      dexRouting.broadcastExtensionEvent(msg);
      return;
    }
    safeSend(ws, { type: 'error', code: 'HELLO_REQUIRED', message: 'Send hello before other bridge messages.' });
  }, { onError: (error, raw) => {
    const requestId = requestIdFromRaw(raw);
    console.error(`[bridge] websocket command failed [${ws.clientKind || ws.role || 'unknown'}] ${requestId || 'n/a'}: ${error.stack || error.message}`);
    try { durability.recordIncident({ code: 'SERVER_COMMAND_FAILED', requestId, source: 'websocket-command', message: error.message }); } catch {}
    safeSend(ws, { type: 'error', requestId, code: 'SERVER_COMMAND_FAILED', message: 'Nexus recovered from a transient command failure; the bridge remains online.' });
  } }));
  ws.on('close', guardAsyncHandler(async (code, reason) => {
    providerControlRouting.dropSocket(ws); qualificationRouting.dropSocket(ws);
    if (doneWatchControlSocket === ws) doneWatchControlSocket = null;
    if (ws.role === 'extension') {
      const state = syncExtensionAuthority(extensionSessions.drop(ws, { closeCode: Number(code) || null, closeReason: String(reason || '') }));
      if (state.wasPrimary) {
        providerTargetSpawnRouting.failAll();
        console.log(`[bridge] extension primary disconnected; ${state.socket ? `promoted standby with ${lastTabs.length} tab(s)` : 'no standby available'}`);
        broadcastUi(extensionStatus());
        if (state.socket && state.ready) { broadcastUi({ type: 'tabs_update', providers: lastProviders, tabs: lastTabs, target: lastTarget }); dexScheduler.resume(); }
        else if (!state.socket) { lastTarget = null; broadcastUi({ type: 'target_lost', message: 'Extension bridge disconnected.' }); dexScheduler.transportLost(); }
      }
    }
    if (ws.role === 'ui') console.log(`[bridge] ui disconnected [${ws.clientKind}]`);
    uiSockets.delete(ws);
    if (ws.clientKind === 'dex') { humanInputLeases.revokeSocket(ws); dexRouting.unregisterDex(ws); }
  }, { onError: (error) => console.error(`[bridge] websocket close cleanup failed: ${error.stack || error.message}`) }));
  ws.on('error', (err) => console.error('[bridge] websocket error:', err.message));
});
server.on('upgrade', (req, socket, head) => {
  const url = new URL(req.url, `http://${HOST}:${PORT}`);
  if (url.pathname !== '/ws' || !websocketOriginAllowed(req.headers.origin, PORT)) {
    socket.write('HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n'); socket.destroy(); return;
  }
  wss.handleUpgrade(req, socket, head, (ws) => wss.emit('connection', ws, req));
});
wss.on('error', (error) => console.error('[bridge] websocket server error:', error.message));
server.on('close', () => { heartbeat.stop(); localTargets.stopLocalTargets(); appTargetController.stop(); machineSpaces.stop(); phase3dTlo.close(); });
if (require.main === module) {
  server.listen(PORT, HOST, () => {
    console.log(`[Nexus Browser] UI: http://${HOST}:${PORT}\n[Nexus Browser] WS: ws://${HOST}:${PORT}/ws`);
    dexScheduler.resume(); providerControlRouting.flushLocalIntents().catch((error) => console.log('[bridge] local provider-control startup delivery: ' + error.message));
  });
}
module.exports = { server, wss, HOST, PORT, RUNTIME_URLS, SERVER_SESSION_ID, refreshLocalTargets, configureDurability, websocketOriginAllowed, phase3dTlo };


