# WatchFusion FS22 — accepted restart continuity baseline

Recorded 2026-11-29 (Eastern time). Supersedes the pending physical restart state in FS22 receipts and the earlier room-continuity design for this specific operation. Do not confuse this acceptance with an automatic client-document reload or an OS/browser F11 guarantee.

## Evidence and recovery anchors

- Repo `driftai/EveOS`, branch `eve/nexus-machine-spaces`, base `357053984df09f1c1886c75cd28fb15a3c22c3ca`; FS21/FS22 local changes remain uncommitted. Do not replace unrelated WIP or publish without scoped verification.
- FS22 R2 integration receipt `WF-FS22-Integration-Receipt-20261129-190753875-428dcdb0.zip`, SHA256 `4e52cdd5ba128f934116475daa4ca4e4a2e65a49baab6fe43ae67f630a5fe14b`: 397 source fingerprints, 395 isolated files, adapter 15/15, inventory 6/6, legacy fullscreen 28/28, canonical room 38/38, fast 447/447, host 145/145, full 108 pass/2 established skips; Playwright 110 pass/3 established skips. File and HTTP production host fixtures both retained actual native owner through runtime document replacement, correct geometry, single acknowledgment and exit restoration. Synthetic heartbeat outage only, not network backoff proof.
- Successful physical restart receipt `WF-FS22-Restart-Receipt-20261129-194619115-43942395.zip`, SHA256 `3580ee2132f7a50cd93ce8651b9476691cd4b84370a2a6e328f358efc0402bab`, 12 manifest entries. Runner `EveOS-WatchFusion-FS22-Restart-Only-Test-R1-OnePass.zip`, SHA256 `e51e76c27753db01abf2e3c0f138abc1726606bb2378667307fe2edf56aa14b9`. Historical evidence only: don't replay old admission or generation.
- Same build `wf-rcac3bf9cea962fad53c6d23582d69a2110a75ff3a`, bundle SHA256 `859d54fdcbf6249abc5877f63641055e270e956fc197dfab413d52d7764c0f68`; two original members acknowledged, one linked publisher ready, playback committed and checkpoint retired, exactly one stop/start/resume/finish/retire. Zero product writes and zero repeated smoke suites. User explicitly observed TV fullscreen held seamlessly. Laptop was windowed in the subsequent trace, not claimed fullscreen. Actual physical changed-build runtime replacement still pending.
- Installed postimages: `js/modules/features/watchfusion/watchfusion.frame-capabilities.js` SHA256 `d4e561cb14dd2e5b60f01258c7f4b52ae277c6a2bf294bece3e17a6263b2a218`; `tools/WatchFusion/public/client/youtube-layout.js` SHA256 `bf160cc2774a997e1a7912fc5ef5f167bdb8360417e905d7824bd0164a2e6379`. Preserve inherited FS21 canonical room shell and exact source/parent origin checks (file origin `null` or `file://` only from expected WindowProxy plus token; HTTP exact origin). No extra nesting in EveOS, no fake fullscreen, no weakened browser security. A complete parent-document refresh cannot preserve its native fullscreen top layer.

## Operation contract

Distinguish automatic connection repair, current-device reconnect, full scoped room continuity maintenance, and source-changing client reload. Same-build maintenance intentionally does not reload clients. Keep source tab open and do not interrupt the transaction or refresh the parent during maintenance. One operation at a time; capture encrypted private checkpoint, verify exact process/listener ownership, exclusive stop/start, restore original roster, await original member ACKs and publisher readiness, commit playback, finish and retire checkpoint. Reconcile unknown dispatches from durable evidence, never blindly replay. Keep source audio muted, WatchFusion audible, pause/volume propagation, native fullscreen owner, copy controls and manual Sync me.

Linked-playing-tab room: registered local control, WatchFusion runtime, Nexus Browser online and owned, extension connected and matching original source/tab pairing, original room/host/members, appropriate publisher readiness. Missing Nexus: start only with `node tools/runtime/nexus-browser-runtime.mjs start`; verify `RUNNING true` and `EXTENSION connected`. Do not auto-start unrelated services. Normal room: must not require Nexus or source extension; qualify unlinked and empty/direct-media room scope independently, because the currently qualified checkpoint source schema only admits YouTube. Do not claim support for all media types before qualification. Normal current-device reconnect uses existing join/session recovery without restarting service.

## Interruption lesson (mandatory regression)

FS22 first activation installed both files and restored the captured room, then interrupted waiting for 2/2 ACKs. A later stop left a claimed/restored selector; next startup correctly rejected duplicate claim. Fresh recovery quarantined only the selector and preserved encrypted checkpoint, then a new room was created with explicit operator authorization. This is not successful original-room continuity. Future coordinator must persist operation pointer before capture; reconcile alive vs stopped process and journal, distinguish stale lock and expired/claimed record, no automatic replay/delete of private checkpoint. Sustained actual health is required for startup success, not launcher `[READY]`. Use read-only diagnostics if state unknown. Do not expose private checkpoint, keys, tokens, raw source identity, member secrets or local lifecycle mutation to LAN viewers.

## Trace and acceptance boundaries

User's post-restart trace (2026-11-30 00:47:39Z) ended at 0 ms room spread, host and viewer -1 ms source error, source tab muted, host audible, 2/2 reporting. TV mode `wf-viewport`, one transition; host windowed. 90/115 comparable samples <=50 ms, 22 >100 ms; 142 unmeasured of 257. First qualified locks 116.258, 101.494, 30.800, 28.698 seconds from first observed song sample. Player timeline is not measured speaker phase. Keep target <=50 ms, monitor 50–100, act >100 only under qualified correction policy. Do not change sync algorithm in UI/noise lane. Acquisition remains a separate improvement.

See `WATCHFUSION-FS23-ENGINEERING-BACKLOG.md` for next work and gates.

## Verified Implementation Entry Points
- [watchfusion.continuity.js](../../js/modules/features/watchfusion/watchfusion.continuity.js) — WatchFusion room continuity baseline
- [watchfusion.mode-select.js](../../js/modules/features/watchfusion/watchfusion.mode-select.js) — WatchFusion exposure mode selector
- [run.js](../../tools/WatchFusion/tests/smoke/run.js) — WatchFusion smoke suite
