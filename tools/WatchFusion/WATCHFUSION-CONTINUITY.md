# WatchFusion continuity and lifecycle contract

## Accepted runtime behavior

The WatchFusion server supports verified planned room capture and restoration through its terminal-only maintenance surface. Same-version restarts retain an identical client-content identity, allowing the existing browser document and native fullscreen to survive. Changed client content requires one coordinated reload; viewport fallback is not native fullscreen. Native fullscreen after document reload requires a supported user gesture. Do not confuse transport rejoin, player reporting, member acknowledgement, publisher readiness, playback commit, checkpoint retirement or physical synchronization.

The accepted LAN linked-YouTube case has one occupied room and two original members. The original publisher was verified ready, both original members acknowledged, playback committed, the checkpoint retired, and the operator confirmed proper TV fullscreen remained. This does not prove other room topologies, physical speaker phase, every TV browser or all crash/update paths. Target steady player spread <=50 ms; monitor 50–100 ms, correct meaningful verified >100 ms; preserve source-tab mute and audible room-player routing. Do not chase unqualified measurements.

## Architecture and invariants

- `src/server/room-continuity.js`, `room-checkpoint-disk.js`, `room-maintenance-capture.js`, `room-maintenance-playback.js`, `room-source-handoff.js`, `room-update-coordinator.js`, `maintenance-surface.js`, `maintenance-unlink.js` and the server entry point own the server continuity boundary.
- `src/server/static-files.js` owns the client bundle identity. Recovery generation and content identity are separate; identical content must not cause a document reload. Never acknowledge a changed build from stale code.
- `public/client/room-connection.js`, `room-update-reload.js`, `room-link-restore.js`, `linked-tab.js`, `youtube-layout.js`, and `fullscreen-observation.js` own client reconnection, source reclaim and fullscreen observation. Keep existing player/DOM where valid; fresh host ownership and publisher evidence are required before resume.
- Capture requires verified pause, durable encrypted checkpoint and nonterminal socket closure. Stop only the proven owned process. Select only the exact authorized checkpoint after stop proof; start once. Rejoin exact original identities and publisher; verify resume, commit, retire in order. On lost mutation acknowledgement, reconcile rather than replay. Expired authorization must not be extended or silently replayed.
- Maintain private machine-scoped checkpoints, tokens, receipts, browser tab/source preferences and backup state outside Git. Public room participants never receive terminal or publisher credentials. Source reconnection requires the authorized local Bridge; never create a duplicate browser tab or grant arbitrary remote control as a fallback.
- The local qualification launchers are transitional adapters, not portable repository-owned commands. Their exact source and Git baseline checks must be requalified when publishing. Do not make a pinned private launcher silently accept arbitrary HEADs.

## Remaining work (ordered)

1. Rebind the qualified local launcher to the exact new commit before pushing; integrate portable room preparation, restart, update and diagnostics into the repository-owned lifecycle controller with shared ownership lock and durable transaction supervision.
2. Server-side late acknowledgement and explicit cancellation/abandonment, including expiry without an indefinitely paused room. No replay or unsafe expiry extension.
3. Reduce expensive Windows process probes using guarded transactions; record actual timings and preserve process/port ownership checks. Under-ten-second ordinary restart is a target, not a demonstrated result.
4. Remember and reconnect the exact authorized existing source through the local Bridge; verify tab identity, playlist/navigation and fresh pairing; TV requests must stay scoped and authenticated. Current preparation requires local pairing.
5. Shared verified UI feedback (including copy pairing link): actual result before success color, failure/fallback, accessibility, bounded reset and browser regression coverage.
6. Qualify multi-room, new device and additional media paths; integrate unexpected crash recovery only after authority/retention/durability review.
7. Complete independent continuity artifact recovery and final publication/qualification closure.

## Diagnostic return contract

Every relevant lifecycle/qualification/deployment operation must create one sanitized timestamped diagnostic ZIP in the configured project diagnostics directory on handled success or failure, including preflight blocks. Print path and SHA256; verify membership and hashes. Allowlist sanitized stage receipt, bounded journal, stage duration, source/bundle hashes, aggregate counters and test outcomes. Never include tokens, private checkpoints, browser history, media URLs, local credentials, backups or unrelated workspace state. Preserve originals privately; on archive failure print the sanitized staging location. No mutation replay to collect evidence. Hard termination requires later reconciliation.

## Verification

Run targeted continuity and fullscreen regression tests, the registered affected gate and the required uncached WatchFusion final gate before publication. Compare the served content identity and test physically on an existing native-fullscreen TV. Treat unmeasured intervals as unknown, not passing. Preserve unrelated edits and publish only the exact reviewed scope; never force push.
