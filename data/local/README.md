Local Lightpanda runtime overrides live outside the repo.

Runtime paths:
- `%LOCALAPPDATA%\\EveOS\\lightpanda-site-cookies.json`
- `%LOCALAPPDATA%\\EveOS\\lightpanda_local_extractors.py`

This folder only keeps safe examples for shape/reference. Lightpanda can set
its local root with `EVEOS_LIGHTPANDA_RUNTIME_ROOT` (without LOCALAPPDATA,
the default is `~/.eveos`). `EVEOS_LIGHTPANDA_COOKIE_CONFIG` and
`EVEOS_LIGHTPANDA_LOCAL_EXTRACTOR` override their respective file paths.

## Camofox bridge and AudioFlix session paths

The Camofox bridge checks `camofox-site-cookies.json`, then
`lightpanda-site-cookies.json` in its own state directory. The standard
Windows launcher selects `tools\camofox-runtime\state`; a direct launch
can set `EVEOS_CAMOFOX_LOCAL_RUNTIME_ROOT`. An explicit
`EVEOS_CAMOFOX_COOKIE_CONFIG` replaces the bridge's candidate list. A missing primary or valid JSON that is not an
object allows the standalone bridge to try its fallback. If an existing
primary cannot be read or parsed, the bridge reports the failure and does
not fall back. An empty JSON object is accepted as the primary.

The separate AudioFlix Instagram session owner defaults to
`%LOCALAPPDATA%\EveOS\camofox-site-cookies.json`, or
`~/.eveos/camofox-site-cookies.json` without `LOCALAPPDATA`.
It reads the same explicit configuration variable if set in its process.
The matching filename alone does not mean the two owners share a file.
Don't copy private files into this tracked directory.

## Windows AppData ownership and retention

The default local root is `%LOCALAPPDATA%\EveOS`. Inspect file sizes, owning source and process references when reviewing storage. Keep authenticated data and operational state under their existing owners. Use the owner's `%USERPROFILE%\Downloads\To-Keep\README.md` policy for visible development scratch and authorized artifact cleanup. See the [cleanup procedure](../../docs/agents/CLEANUP-RELIABILITY.md).

| Entry under the local root | Owner and retention |
| --- | --- |
| `spotify-browser-edge-beta-profile` | Audioflix managed Spotify browser and playlist sign-in helper. Keep the profile while either path is supported. |
| `SpotifyEmbedEdgeBetaProfile` | Audioflix's separate visible Edge Beta Spotify embed window. Keep its independent sign-in and settings. |
| Browser cache subdirectories inside either Spotify profile | Edge-generated HTTP, compiled-code, GPU and shader caches are reproducible. Limit cleanup to verified cache paths with the owning browser closed. Preserve cookies, login data, preferences, sessions, site storage and service-worker data. |
| `spotify-managed-browser.log` | Managed browser startup diagnostics. The launcher appends and reads from the current startup offset. No rotation is implemented in that writer. Retain only useful incident output and clear stale logs through an authorized idle cleanup. |
| `spotify-session.log`, `spotify-session-launch.json` | Playlist sign-in helper. The log is replaced per new launch. The launch receipt supports existing-window detection and is replaced as part of the helper lifecycle. |
| `camofox-site-cookies.json` | AudioFlix Instagram session configuration at its AppData default. The standalone Camofox bridge uses a separate state directory unless explicitly pointed at the same file. |
| `lightpanda-site-cookies.json` | Lightpanda site configuration at its AppData default. The Camofox bridge fallback looks for this filename in its own state directory, not in Lightpanda AppData. |
| `gemini-credentials.json` | Gemini credential configuration. Manage through the credential owner. Use metadata only for retention review. |
| `lightpanda_local_extractors.py` | Machine-local extractor override loaded by Lightpanda. The repository example defines the supported shape. Preserve local implementation differences until their owner reviews them. |
| `__pycache__` | Generated Python bytecode, including caches from local overrides. Remove when unused and authorized. |
| `AudioRouting` | Local SVCL audio-routing utility and inventory. Keep the tool and local setup until the audio workflow's dependencies and recovery source are confirmed. |
| `DexRoomArchives` | Local Dex state and supervised-job recovery exports. These can contain user history. Use owner review before deleting an archive. An automatic retention owner has not been confirmed. |
| `Private\ChatGPT-Continuity` | Nexus Browser continuity state scoped to the repository. The implementation bounds its history and state size. Keep the live scope and unresolved recovery state. |
| `Private\WatchFusion-Maintenance-v1` | WatchFusion's private maintenance authorization and state scoped to the instance. Use the supported lifecycle to reconcile stale state. |
| `Private\WatchFusion-Restart` | Local restart launcher releases, diagnostics and rollback copies. Keep the referenced version and required recovery chain. Retire individual old versions after checking launchers, transactions and recoverability. |
| `Private\WatchFusion-RoomContinuity-v1` | WatchFusion's durable room checkpoints. The disk owner limits retained generations and retires the selected checkpoint through its recovery lifecycle. |

Keep disposable development checkouts, extraction folders and shareable evidence in visible, task-owned locations. Cite a private path in durable documentation by its app-relative name and owner. Exclude credentials, cookies, session payloads and recovery contents from repository documentation and shared reports.

## Implementation References
- `server_modules/lightpanda.py`
- `server_modules/lightpanda_runtime.py`
- `server_modules/lightpanda_local_extractors.example.py`
