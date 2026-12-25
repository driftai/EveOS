# WatchFusion decoder recovery notes

## Historical rationale (v13.10.7–v13.10.8)

Drift's trace: the TV exhausted its 3-step stall ladder, then sat in BUFFERING for ~60 s and fell
86 s behind while laptop and phone stayed Locked. Only a manual page reload fixed it. The old rescue
never fired: it required PLAYING (not BUFFERING) and its dwell restarted every time the linked source
status blinked to "frozen" for one report.
Ladder, per video segment, only on this device, never moving the room or the other members:
1. one decoder reload at the live room position (loadVideoById)
2. if still wedged, one rebuild of the YouTube player (what the manual reload did)
Then it stops and says so. Never runs while the room reference itself is frozen or buffering.

## R14v budget rearm

R14v: decoder health is not proof of 0 ms room/speaker phase.  The TV in
the November 21 physical run advanced for >3 minutes with a stable ~170 ms
player-timeline offset. Give ONE additional decoder budget after a full
minute of actual, steady progress; never interpret this as audible lock.

## FS24 publication growth repair

The decoder file retains its executable code, including linked-host acquisition and transition qualification, unchanged. Core's playback authority key keeps the exact field order and expressions; related fields are grouped without altering the tokens. The 440-line growth and 450-line size guards remain unchanged.

The running WatchFusion server reads the existing client-file list on demand. Moving executable functions into a new file before a coordinated server restart would risk serving an incomplete bundle. This checkpoint therefore relocates historical prose and adjusts source layout only. A later responsibility split should qualify both the server bundle inventory and direct test consumers and activate via guarded maintenance.

Source bytes (and the content-derived client build ID) change, but the JavaScript tokens and parsed AST are unchanged. Do not interpret this as a new physical acceptance test. The FS22/FS23 continuity evidence and outstanding full-room reconnect work remain recorded in the continuity baseline and engineering backlog.

## Verified Implementation Entry Points
- [watchfusion.resilience.js](../../js/modules/features/watchfusion/watchfusion.resilience.js) — WatchFusion frontend resilience
- [run.js](../../tools/WatchFusion/tests/smoke/run.js) — WatchFusion smoke runner
- [watchfusion.js](../../js/modules/features/watchfusion/watchfusion.js) — WatchFusion frontend entry point
