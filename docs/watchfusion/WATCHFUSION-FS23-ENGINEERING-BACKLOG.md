# FS23 — continuity UX, layout consistency and runtime reliability

Status: work begins after physically accepted FS22 same-build restart. Preserve FS22 baseline and receipts; no blanket smoke repeats for unchanged files. Qualify affected surfaces and changed behavior; no deployment of unqualified candidate.

## Local engineering status at 27ac6bd8

- Dashboard: long custom greetings wrap in the normal header flow (2867c1de). The served page passed dark and light checks at 1280 and 1001 px. The originally reported navigation overlap did not reproduce, so this is a clipping fix, not evidence of the earlier overlap's cause.
- Request pressure: local-control shares simultaneous reads only when URL and timeout match (e98beaf6); the first cold/manual WatchFusion readiness probe uses its existing longer timeout without a repeat request (254bac4d); passive room network-info backs off on failure and resumes ordinary polling on success (27ac6bd8). These were qualified locally. The WatchFusion service was off during the last landing; the installed bundle was verified without starting it. Real outage request counts and physical room recovery remain unmeasured.
- No change to maintenance, synchronization, or host authority. Keep physical whole-room restart acceptance and sync-acquisition work separate from the completed fixes.

## P0: permanent reconnect settings

- Add accessible gear next to the existing WatchParty Room tools. Show actual room status and recovery operation state. Distinguish "Reconnect this device" (existing bounded session resume, no global restart) from "Reconnect entire room" (explicit authorized host-local coordinator, one scoped maintenance operation, original room identity and member ACKs). No dummy clickable button. Report ready, unavailable, unknown and blocked distinctly, never derive Nexus readiness from a playing media flag.
- Linked playing-tab readiness: verified runtime/local control, Nexus running, extension connected, matching active source and publisher, roster stable. Normal rooms: Nexus/extension not required; separate independent unlinked lane and qualify empty room, direct media and ordinary YouTube support as applicable. Existing checkpoint schema is restricted to YouTube; unsupported types must fail closed until supported. Never allow a LAN viewer or arbitrary web origin to invoke machine lifecycle or read private diagnostics. Host role alone is not local authorization; use existing authenticated local control boundary and scoped nonce/identity. No automatic unrelated service start. Explicit confirmation of whole-room interruption, progress/timeout/reconcile state, no duplicate actions or unknown-dispatch replay. Reuse tested terminal coordinator rather than parallel implementation. Separate from Sync me.
- P0 interruption recovery: durable operation pointer and stage journal, stale lock reconciliation, claimed/expired generation handling with explicit operator decision; archive selector only when safe and retain checkpoint. Verify startup health through real listener and served build. Require normal and linked cases, missing prerequisites, negative authorization tests, repeated click, same vs changed build, source pairing, new member race, abandoned runner, recovery after stop, and actual TV/laptop acceptance.

## P1: room toolbar consistency

Use the existing Room tools disclosure in all room states, not just idle/no-media. One canonical action element per action (copy room, copy LAN, leave, delete), preserve native clipboard gestures and feedback, dynamic LAN visibility, host-only delete, Sync me and host unload remain immediately reachable. Keep room settings accessible. Preserve actual native fullscreen (no UI overlay over media), narrow TV, laptop, mobile, keyboard and screen reader. No duplicate toolbar. Browser tests must open disclosure in both idle/loaded states and verify actual clipboard contents, membership and delete role. First candidate stages this uniformity plus a local device reconnect gear; full-room coordinator and live prerequisite indicators remain pending.

## P1: console request pressure

Supplied 1444-line console: 976 resource failure lines: 858 refused, 93 blocked by client, 18 HTTP 503, 3 HTTP 409, 3 HTTP 404, 1 DNS failure. Refusals: loopback WatchFusion health 177 + 177, Web status ports 8765/3000 110 + 111, control plane status/health 108 + 106. 789/858 refusals concentrated in these endpoints. No timestamps on most console lines; cannot attribute every failure to the restart or compute requests/sec. Other errors: live and room WebSocket failures, room state/presentation/network-info failures around service unavailability, 503/409 maintenance rejections, one YouTube postMessage origin mismatch, sandbox/permissions warnings, third-party blocked telemetry/dead favicons, timing warnings. Don't hide console errors, bypass origin protections, disable extensions, or weaken sandboxing. First change: coalesce WatchFusion host health probes per origin; bounded exponential cooldown only on failed probes (2,4,8,16,30s capped); reset on verified successful identity. No success caching or fake readiness, no blanket fetch monkey patch. Test repeated calls, independent origins, genuine recovery, wrong app identity and stale origin. Next: shared control-plane discovery scheduler (dedupe across modules, prioritize known endpoint, no startup probe storm), then room-network-info / presentation / realtime backoff coordinated with held maintenance semantics, no blind command retries. Preserve responsive manual recovery and accurate degraded UI. Measure request counts during real outage and recovery, not just synthetic heartbeat loss.

## P1: EveOS main header geometry

Screenshot shows large greeting over two rows of top navigation; investigate actual greeting/toolbar CSS owners and computed geometry, including zoom and narrow viewport. Make greeting occupy its own flow region, avoid absolute overlap, maintain menu sizing/spacing and responsive wrapping. Use screenshots/computed rectangle intersection tests at multiple widths, dark/light and zoom; do not globally shrink UI or edit unrelated layout. See the local engineering status above. Reopen navigation overlap only with a reproducible viewport or a new report.

## P2: separate sync acquisition improvement

Post-restart trace ends aligned at 0 ms and -1 ms each, but first two tracks acquire slowly and there are unmeasured gaps. Keep current control algorithm untouched in UI/reconnect lane. Revisit evidence-qualified acquisition after continuity and UI acceptance.

## Release policy

Protect 397-file FS22 baseline and two exact postimages. Candidate-only qualification first; docs can be installed without runtime restart. Require actual targeted browser UI/clipboard, permissions, outage/recovery and relevant existing regressions for new source changes; no replay of old activation packages. Publish only scoped product/tests/docs after physical verification and preserve unrelated dirty work. Library baseline and backlog are durable pointers; old receipts remain historical evidence. Do not save raw private user logs in public repo.

## Verified Implementation Entry Points
- [watchfusion.runtime-sensing.js](../../js/modules/features/watchfusion/watchfusion.runtime-sensing.js) — WatchFusion runtime sensing
- [watchfusion.continuity.js](../../js/modules/features/watchfusion/watchfusion.continuity.js) — WatchFusion continuity controller
- [watchfusion.bootstrap.js](../../js/modules/features/watchfusion/watchfusion.bootstrap.js) — WatchFusion frontend bootstrap
