# WatchFusion Project Rules

## Module-size guardrail

- Keep new JavaScript modules at or below 450 lines.
- Split by responsibility before crossing the limit; do not grow grandfathered legacy modules with unrelated work.

## Smoke-output guardrail

Run the npm test commands in this section from the `tools/WatchFusion` package directory, not the EveOS repository root.

- Treat smoke-output efficiency as an enforced project invariant, equal to the 450-line module rule.
- Run the smallest affected profile first with `npm run --silent test:smoke`, `test:deep`, `test:browser`, `test:integration`, or `test:security`.
- Run `npm run --silent test` once at the final integration gate. Do not rerun an unchanged passing suite without a new code, configuration, dependency, or environment reason.
- The fast profile may reuse a prior pass only when its source/test and Node-environment fingerprint is identical. Never reuse full, browser, integration, security, or final-release verification.
- Successful non-verbose verification must print one stable summary line. Passing assertions, DOM, responses, frames, JSON, and subprocess chatter stay suppressed.
- A failure must retain a nonzero exit code, identify stable failing IDs, and print no more than 40 relevant lines per failure.
- Store complete bounded diagnostics under ignored `test-results/`. Detailed passing output is allowed only through an explicit verbose command.
- Never reduce coverage, hide actionable warnings, or treat cached/old results as a final verification pass merely to save output.

## External Nuvio integration boundary

- Treat the installed Nuvio application under `tools/WatchFusion/nuvio` as external user-side software, not as first-party WatchFusion source.
- Integrate through wrapper-owned connectors: generated runtime environment, WatchFusion HTTP/proxy routes, same-origin iframe/runtime injection, and narrowly scoped response adaptation at the WatchFusion boundary.
- Do not add new persistent rewrites of upstream Nuvio core modules to fix WatchFusion behavior. Existing source-patch scripts are migration debt: when work touches them, prefer moving the behavior into wrapper-owned injection/connectors and reducing the patch surface rather than expanding it.
- Never commit, replace, reset, or clear the user's installed Nuvio source, build output, profile, storage, or authentication state as part of normal WatchFusion development.
- Preserve the canonical host-side Nuvio origin (`http://127.0.0.1:9087/...`) so login/storage identity is stable across EveOS, WatchFusion, and Nuvio.
- Keep host-capability bridges host-local. A Cloudflare/LAN transport is not authorization for local plugin networking, filesystem controls, diagnostics, or credentials.
- Use `https://github.com/driftai/Side-Builds/tree/main/Nuvio-Onion-Wrapper` as the architectural reference for the external-install/wrapper boundary when Nuvio integration behavior is ambiguous.
- Optimize Nuvio boot/reopen work at the wrapper lifecycle boundary first (iframe reuse, bounded readiness, caching, request fan-out) before changing upstream Nuvio internals.


## Linked tab architecture (2026-09-30)
- A linked browser tab is a **state/control adapter**, not a video relay. Do not reintroduce tabCapture/canvas/WebRTC pixel streaming for ordinary attached sites.
- The companion publishes the current page URL plus playback state (play/pause, position, rate, volume, next/previous controls). WatchFusion resolves that URL through the existing Find Media provider registry and plays the resolved source locally/in the room.
- Miruro must reuse the canonical media resolver. The client remembers the selected Miruro server/audio preference and reuses it on later episodes/pages; first-use Miruro prefers a dub candidate when available.
- YouTube attachments use the WatchFusion YouTube iframe player and follow the attached page URL/state. Source-page pixel quality is not part of the transport.
- Linked YouTube snapshots are timestamped and drift-corrected. Do not hard-seek on ordinary sub-second sample age, reissue play on every snapshot, translate buffering into a source seek, or prepend synthetic seeks to play/pause commands; only explicit scrubs and meaningful drift may seek.
- Steady linked-tab samples must not republish equivalent room timeline anchors. Publish initial/discrete controls and meaningful accumulated drift, and serialize overlapping mirror requests so viewers converge once instead of repeatedly chasing fresh revisions.
- Manual Find/Load and Use Source are standalone-media mode boundaries: they must stop any existing linked-tab publisher before resolving or loading. Only the explicit Link a playing tab action may create or restore a source-tab connection.
- Attachment is passive by default: do not restyle/resize the source page, force quality, replace media, enter fullscreen, click controls automatically, or capture pixels. Sampling may read URL/media state; page writes are allowed only for an explicit WatchFusion transport command.
- The source tab may be muted at the browser-tab level while attached to prevent duplicate local audio, but its original mute state must be restored exactly. This browser-level mute must not change the page player's own volume/mute state.
- MAIN-world web-component listeners and isolated-world probes must both be disposed on unlink and before reinjection so extension reloads/upgrades cannot leave stale observers behind.
- Audioflix remains a real WebRTC audio stream. Auto audio sync uses measured playout timestamps when the browser exposes them; otherwise it uses the device's remembered calibration, with a physically-qualified 355 ms mobile seed and 0 ms desktop seed.
- Audioflix is audio-only in the WatchFusion media stage: keep its transport/queue controls visible, but do not reserve or render a black video canvas unless the received stream actually contains a live video track.
- Audioflix-specific player actions are source-defined metadata. Render `metadata.actions` generically and send their IDs through the existing live control channel; Audioflix owns Restart, repeat-one, and Track Details behavior. Do not fork those controls into WatchFusion-specific implementations.
- When Audioflix advertises queue reorder capability, WatchFusion may render generic up/down queue controls but must send the source index back through the live control channel. Audioflix remains the only queue-order owner; WatchFusion must not maintain or predict its own reordered queue.
- The Watch Party divider is adaptive: wide embedded/detached workspaces place WatchParty on the right with a vertical left/right splitter; narrower and phone workspaces place it below media with a horizontal up/down splitter. Preserve separate remembered side width and bottom height, keep the divider keyboard/touch usable, and never let the phone layout overflow the embedded viewport.
- Phone WatchParty is a deliberately compact layout, not a scaled desktop card: use one-row source tabs, a two-column room-action grid, horizontally scrollable member chips, compact message cards, and a bounded composer. Keep the chat as the primary use of the lower panel and avoid reintroducing explanatory copy or oversized controls that consume the phone viewport.

- LAN share UI must derive from the selected EveOS exposure context as a fallback when host-local network diagnostics are temporarily unavailable. "Copy LAN link" is room-only UI and must never remain visible in solo mode.
- Host-local diagnostics may accept the host machine's own physical IP/sslip hostname only when the request socket is also one of that same machine's interface addresses; remote LAN clients remain outside the host-local capability boundary.

- In embedded Audioflix rooms, the reserved media-workspace height should be useful: expand the Music Library queue through the audio-only control area instead of leaving a large dead gap. Preserve the existing Watch Party splitter behavior.
- The EveOS outer Refresh button is a user-requested UI reload as well as a lifecycle/status refresh. Background polling must remain status-only so it never reloads WatchFusion every poll interval.
- In an active room with no loaded media, collapse the media workspace to content height rather than reserving a blank 280px/1fr canvas. The full media allocation returns as soon as visual media loads; Audioflix keeps its separate queue-filling audio-only layout.
- YouTube room host playback is authoritative after initial player hydration. Never continuously apply inbound room snapshots back onto the active host player; that can create host-only seek/play stutter while viewers remain smooth. Viewers keep adaptive correction; host hydration is explicit and one-shot when a player/video is created or cued. When a room changes to a different YouTube video, a viewer that finishes cue/prime must do a one-shot forced catch-up to the current authoritative projected position (plus one bounded delayed retry) so load-time skew cannot survive until the host pauses/plays again. Guard that catch-up by the expected video ID so stale hydration from the previous source cannot overwrite a newer source.
- Chat/member-only room updates must stay off the active media control path. Do not re-run provider load, YouTube ensure/prime, media clear, seek, or adaptive playback sync merely because messages/members/revision changed. Reconcile media by stable source identity, sync only when authoritative playback/source fields change, and append new chat DOM incrementally so sending a message on a phone cannot interrupt video rendering.
- Chat history must not snap to the newest message while someone is reading older messages. Track whether the chat scroller is actually pinned near the bottom, preserve its scrollTop when it is not, and use preventScroll when returning focus to the composer after send. New-room entry may start pinned to the latest message.
- Long Audioflix Music Library queues are explicit scroll surfaces in embedded WatchFusion. Keep a stable/visible vertical scrollbar; do not let the queue expand until later items are clipped behind Find Media.
- YouTube host buffering is a transport event, not a reason to force quality. After a sustained BUFFERING state, hold the room timeline at the host position so viewers do not run ahead; if YouTube reports data already buffered ahead, a single play nudge may recover the host. Do not use setPlaybackQuality/getPlaybackQuality: modern YouTube embeds do not support quality forcing.
- YouTube URLs default to the native iframe so YouTube's controls, sharing, playlists, and CDN transport remain available. A buffering stall must not silently replace that iframe. Surface the explicit YouTube player / Direct video control instead; Direct video may resolve a short-lived same-origin HLS master through the existing VoxelVision yt-dlp path, with the source-max cache importer as its fallback. A hard 101/150 embed denial may enter Direct video automatically because the requested iframe cannot play. Preserve timestamp/play intent and publish only the local master/cache URL to room viewers; do not duplicate the importer or force YouTube iframe quality.
- Preserve the native YouTube iframe at a real 16:9 player viewport inside the available media stage instead of stretching the iframe to the workspace's arbitrary leftover aspect ratio. Center/fit it on resize so YouTube's own responsive chrome (including Watch later/share controls) has a standard player shape. Release that fit state when switching to Direct video, Nuvio, VoxelVision, or unloading media.

- Direct YouTube playback must expose a real adaptive HLS ladder, not a single fixed rendition. Prefer <=1080p AVC/H.264 renditions when available, let hls.js start in auto mode, cap to the actual player size, react to FPS drops, and use conservative up-switch thresholds so throughput dips lower quality before they become visible stalls.

Run the `smoke:watchfusion-video-*` diagnostics below from the EveOS repository root, not the WatchFusion package directory.

- Use `npm run smoke:watchfusion-video-stream -- --url <video-url> --seconds 20` for physical streaming diagnosis. It records playback progress, waiting/stalled events, buffered-ahead seconds, ready/network state, rendered-frame cadence, dropped-frame ratio, hls.js levels/current level, and bandwidth estimate. Add `--strict` only when you intentionally want degraded streaming to fail the command. This smoke is network-sensitive and must stay out of broad deterministic verify gates.
- Clean streaming diagnostics can pass while visible EveOS playback still suffers compositor pressure. Keep the outer WatchFusion overlay and embedded topbar free of backdrop blur while live media is hosted; the shell is already opaque enough for separation. Use the video-stream smoke with `--embedded` to exercise EveOS-specific inner layout, and compare it with the standalone run before blaming transport.
- When standalone and ?eveos=1 streaming smokes are healthy but the visible EveOS window still looks choppy, move diagnosis outward instead of changing transport again. Use `npm run smoke:watchfusion-video-eveos -- --url <video-url> --seconds 20` to open WatchFusion through the actual EveOS overlay and compare outer requestAnimationFrame cadence, outer/inner long tasks, inner presented-video-frame cadence, stalls, dropped frames, HLS state, buffer depth, and outer/inner layout snapshots. For the closest Windows Edge reproduction use `--headed --channel msedge`; use `npm run smoke:watchfusion-video-eveos-both -- --channel msedge ...` to run headless and headed sequentially against the same target. With `--channel msedge`, both modes are Microsoft Edge; without a channel Playwright uses bundled Chromium. Native YouTube iframe playback must be diagnosed as an iframe mode rather than waiting for `#mediaVideo`: sample YouTube player time/state plus inner/outer RAF because cross-origin iframe video frames cannot expose `requestVideoFrameCallback`. The smoke prints stage/progress lines during long runs; `--progress-every <seconds>` adjusts the heartbeat. `--until-ended --max-seconds <n>` is available for end-of-media layout regressions. The smoke must close Playwright in a finally path so a readiness failure cannot leak a browser process. Keep this network/render diagnostic out of broad deterministic verify gates.


## WatchFusion continuity and lifecycle

Before changing restart, source linking, room creation, recovery, fullscreen, diagnostics or deployment behavior, read [WATCHFUSION-CONTINUITY.md](WATCHFUSION-CONTINUITY.md). Preserve its verified transaction ordering, stable client-content identity, exact member/publisher authority, private checkpoint boundary, no-replay safeguards and diagnostic ZIP contract. Do not describe the transitional private launcher as a portable repository command. Update the canonical continuity backlog when making changes in this scope.
