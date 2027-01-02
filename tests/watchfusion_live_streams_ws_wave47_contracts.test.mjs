import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { WebSocket } from "ws";

import { attachLiveStreams, handleLiveRoute, ownsLinkedSource } from "../tools/WatchFusion/src/server/live-streams.js";
import { getMember, getRoom, joinMember } from "../tools/WatchFusion/src/server/room-store.js";

function httpPost(port, reqPath, body = {}, headers = {}) {
  return new Promise((resolve, reject) => {
    const payload = JSON.stringify(body);
    const req = http.request({
      hostname: "127.0.0.1",
      port,
      path: reqPath,
      method: "POST",
      agent: false,
      headers: {
        "Content-Type": "application/json",
        "Content-Length": Buffer.byteLength(payload),
        Host: `127.0.0.1:${port}`,
        Origin: `http://127.0.0.1:${port}`,
        Connection: "close",
        ...headers,
      },
    }, (res) => {
      let raw = "";
      res.on("data", (c) => { raw += c; });
      res.on("end", () => {
        try { resolve({ status: res.statusCode, json: JSON.parse(raw || "{}") }); }
        catch { resolve({ status: res.statusCode, json: {} }); }
      });
    });
    req.on("error", reject);
    req.end(payload);
  });
}

function nextMsg(ws, predicate, timeoutMs = 3000) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => { cleanup(); reject(new Error("ws timeout")); }, timeoutMs);
    const onMsg = (buf) => {
      const data = JSON.parse(String(buf));
      if (!predicate || predicate(data)) { cleanup(); resolve(data); }
    };
    const cleanup = () => { clearTimeout(timer); ws.off("message", onMsg); };
    ws.on("message", onMsg);
  });
}

test("WatchFusion live-streams.js: HTTP lifecycle, linked-tab ownership, WS pub/viewer signals, deliverySeq, navigation, and audio-sync", async () => {
  const server = http.createServer(async (req, res) => {
    const parts = new URL(req.url, "http://127.0.0.1").pathname.split("/").filter(Boolean);
    const handled = await handleLiveRoute(req, res, parts);
    if (!handled) { res.statusCode = 404; res.end(); }
  });
  attachLiveStreams(server, null);
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const { port } = server.address();

  const sockets = [];
  const openWs = async () => {
    const ws = new WebSocket(`ws://127.0.0.1:${port}/live-ws`);
    sockets.push(ws);
    await new Promise((r, rej) => { ws.once("open", r); ws.once("error", rej); });
    return ws;
  };

  try {
    // Cross-site blocked + create live stream + unauthorized rejected.
    const cross = await httpPost(port, "/api/live", {}, { "sec-fetch-site": "cross-site" });
    assert.equal(cross.status, 403);
    const created = await httpPost(port, "/api/live", {});
    assert.equal(created.status, 201);
    const { id, publisherToken, viewerToken } = created.json;

    const badTok = await httpPost(port, `/api/live/${id}/stop`, { publisherToken: "wrong" });
    assert.equal(badTok.status, 403);

    // Attach to a real WatchFusion room in linked-tab mode + verify ownsLinkedSource + reclaim.
    const room = getRoom("WAVE47ROOM");
    const { session } = joinMember(room, { name: "HostUser" });
    const roomId = room.id;
    const hostId = session.memberId;
    const hostMember = getMember(room, hostId);
    const linked = await httpPost(port, `/api/live/${id}/room`, { publisherToken, roomId, mode: "linked-tab" }, { "x-member-id": hostId });
    assert.equal(linked.status, 200);
    assert.equal(ownsLinkedSource(room, hostMember, { id, token: publisherToken }), true);
    const reclaimed = await httpPost(port, `/api/live/${id}/reclaim`, { publisherToken, roomId }, { "x-member-id": hostId });
    assert.equal(reclaimed.status, 200);
    const conflict = await httpPost(port, `/api/live/${id}/room`, { publisherToken, roomId, mode: "tab" }, { "x-member-id": hostId });
    assert.equal(conflict.status, 409);

    // Connect publisher + 2 viewers over /live-ws.
    const pub = await openWs();
    const pubReadyP = nextMsg(pub, (m) => m.type === "ready");
    pub.send(JSON.stringify({ type: "join", id, role: "publisher", token: publisherToken }));
    assert.equal((await pubReadyP).type, "ready");

    const v1 = await openWs();
    const v1ReadyP = nextMsg(v1, (m) => m.type === "ready");
    const pubPeer1P = nextMsg(pub, (m) => m.type === "viewer");
    v1.send(JSON.stringify({ type: "join", id, role: "viewer", roomId, memberId: hostId }));
    const v1Ready = await v1ReadyP;
    const pubPeer1 = await pubPeer1P;
    assert.equal(v1Ready.peer, pubPeer1.peer);

    const v2 = await openWs();
    const v2ReadyP = nextMsg(v2, (m) => m.type === "ready");
    v2.send(JSON.stringify({ type: "join", id, role: "viewer", token: viewerToken }));
    await v2ReadyP;

    // WebRTC signal relay viewer -> publisher -> viewer.
    const sigAtPubP = nextMsg(pub, (m) => m.type === "signal");
    v1.send(JSON.stringify({ type: "signal", signal: { description: { type: "offer", sdp: "v=0" } } }));
    assert.equal((await sigAtPubP).signal.description.type, "offer");

    const sigAtV1P = nextMsg(v1, (m) => m.type === "signal");
    pub.send(JSON.stringify({ type: "signal", peer: v1Ready.peer, signal: { candidate: { candidate: "c1" } } }));
    assert.equal((await sigAtV1P).signal.candidate.candidate, "c1");

    // Negotiated deliverySeq metadata -> wf-source-receipt accepted + viewer broadcast + out-of-order rejected.
    const now = Date.now();
    const receiptP = nextMsg(pub, (m) => m.type === "status" && m.status.startsWith("wf-source-receipt|1|"));
    const metaAtV1P = nextMsg(v1, (m) => m.type === "metadata" && m.metadata.deliverySeq === 1);
    pub.send(JSON.stringify({
      type: "metadata",
      metadata: {
        deliverySeq: 1, sampledAt: now - 40, publisherSentAt: now - 20, serverSampledAt: now - 35,
        uncertaintyMs: 15, pageUrl: "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        title: "Track", paused: false, ended: false, buffering: false, currentTime: 12, rate: 1,
      },
    }));
    assert.match((await receiptP).status, /\|accepted$/);
    assert.equal((await metaAtV1P).metadata.title, "Track");

    const rejP = nextMsg(pub, (m) => m.type === "status" && m.status.startsWith("wf-source-receipt|1|rejected"));
    pub.send(JSON.stringify({ type: "metadata", metadata: { deliverySeq: 1, sampledAt: now - 40, publisherSentAt: now - 20 } }));
    await rejP;

    // Host navigation control -> publisher control -> navigation-result -> wf-navigation-result to viewer.
    const ctrlAtPubP = nextMsg(pub, (m) => m.type === "control" && m.action === "next");
    v1.send(JSON.stringify({ type: "control", action: "next", value: 7 }));
    assert.equal((await ctrlAtPubP).value, 7);

    const navAtV1P = nextMsg(v1, (m) => m.type === "status" && m.status.startsWith("wf-navigation-result|7|"));
    pub.send(JSON.stringify({
      type: "navigation-result", value: 7, action: "next", outcome: "accepted",
      reason: "playlist-row", target: "dQw4w9WgXcQ", index: 2,
    }));
    assert.match((await navAtV1P).status, /\|accepted\|playlist-row\|dQw4w9WgXcQ\|2$/);

    // Two viewer sync-samples trigger broadcastAudioSync available=true + ping/pong.
    const syncP = nextMsg(v1, (m) => m.type === "audio-sync" && m.available === true);
    v1.send(JSON.stringify({ type: "sync-sample", sample: { estimatedPlayoutTimestamp: now, nativeOutputLatencyMs: 30, appliedDelayMs: 0, auto: true } }));
    v2.send(JSON.stringify({ type: "sync-sample", sample: { estimatedPlayoutTimestamp: now + 50, nativeOutputLatencyMs: 20, appliedDelayMs: 0, auto: true } }));
    assert.equal((await syncP).peers, 2);

    const pongP = nextMsg(v1, (m) => m.type === "pong");
    v1.send(JSON.stringify({ type: "ping", sentAt: now }));
    assert.equal((await pongP).sentAt, now);

    // Stop live stream cleanly via HTTP.
    const stopped = await httpPost(port, `/api/live/${id}/stop`, { publisherToken });
    assert.equal(stopped.status, 200);
    assert.equal(ownsLinkedSource(room, hostMember, { id, token: publisherToken }), false);
  } finally {
    for (const ws of sockets) { try { ws.terminate(); } catch {} }
    server.closeAllConnections?.();
    await new Promise((r) => server.close(r));
  }
});
