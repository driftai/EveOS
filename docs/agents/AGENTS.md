# EveOS Agent Rules

These are shared, public, repository-wide development and verification rules for every visiting contributor agent. See [the documentation index](../README.md) for roles and the public/private boundary. Only TLO has an intentionally tracked EveOS-native agent seed; no agent's live memory, private prompts or sessions are repository content.

## Architecture

- Keep first-party source modules at or below 450 physical lines. Split by responsibility instead of hiding logic in generated blobs.
- Preserve domain boundaries. EveOS may own lifecycle, status, state, theme, and shared contracts while specialized tools keep their own runtimes when that isolation is useful.
- Never kill a local process merely because it owns an expected port. Verify the service identity first.
- After a server-side change, restart the verified EveOS-owned process before claiming a live browser test covers the new code; record its new start time/health. Refreshing Matrix or EveOS cannot reload an already-running Python control plane. Use its managed lifecycle when available and inspect launchers for unrelated state changes.
- Treat `main` as the canonical development line unless the user explicitly asks for a branch.
- `config/eveos-ports.json` is the single source of truth for EveOS-owned service ports. New services must register an environment key, label, and unique port there instead of introducing a new literal port in a launcher or lifecycle controller.
- Environment port overrides are allowed for qualification/debugging, but the control-plane entry point must reject effective collisions before starting.

## Structural Maintenance Debt (SMD)

Reduce structural maintenance debt during ordinary engineering. When a routine change forces synchronized edits in several places, fix the underlying friction where practical instead of updating scattered copies again.

- Keep one authoritative source for each engineering fact. Prefer derived values, shared definitions, and existing implementations over duplicate counts, configuration, pins, or logic.
- Remove unnecessary coupling and compatibility or dependency chains only after verifying actual consumers, distinct behavior, and recovery needs. Use Git for historical preservation instead of keeping obsolete behavior active.
- Preserve meaningful independent integrity checks, regression coverage, and protected safety boundaries. For example, a deliberate integrity check can catch an accidentally dropped gate; copying the same count into several files adds maintenance, not assurance.
- Treat DEX findings as leads, not verdicts. Verify them and fix confirmed issues incrementally within authorized work, without a separate campaign, a new framework, or extra mandatory push checks.

## Existing Capability First (ECF)

- Treat existing tools, infrastructure, measurements and retained evidence as investments: compose and reuse them to solve complex tasks before pursuing new routes.
- Prefer the simplest adequate solution. Justify expensive new measurement or implementation by a concrete unmet requirement and practical benefit relative to machine time, model usage and maintenance cost. Avoid speculative tangents, redundant infrastructure and exhaustive campaigns when existing capabilities suffice.
- Preserve correctness, meaningful verification and protected boundaries; label estimates as estimates. Stop when the intended result is satisfied. This is an engineering principle, not a new framework, gate or approval process.
- For example, combine existing DEX freshness, coverage and duplication outputs for advisory cellular reporting rather than defaulting to exhaustive statement-removal probes.

## Branch hygiene and exact-state qualification

- Default to `main` plus **one** active development/qualification branch. An additional temporary branch must have a named purpose and a cleanup checkpoint; do not accumulate abandoned qualification branches.
- Keep the current, locally qualified rollback branch until the replacement has completed the **exact-head** local Nexus suite, root structural/AI gates, supervised deployment and doctor checks. A newer unqualified feature branch is not a substitute for that rollback.
- Before removing an old local or remote branch: fetch and record its exact head; prove `git merge-base --is-ancestor <old-SHA> <current-SHA>`; check no unmerged commits, open PRs, local worktrees or live deployment depend on it; preserve its rollback SHA in the handoff. Confirm the selected branch is not checked out and that the current branch/working tree are clean. If the deletion capability is unavailable, provide the exact manual command and mark cleanup **pending**, not completed.
- Never force-push or delete `main`, a currently deployed revision, a diverged branch, or another agent's unexplained work. Do not rewrite production deployment history to create the appearance of a two-branch repository.
- Cross-agent handoffs record exact source branch/SHA, completed work, protected live sessions and user data, do-not-redo scope, required tests, authorized local steps, deployment restrictions and the next safe cleanup step. A submitted receipt is not proof another agent consumed it.
- Public source of truth: [docs index](../README.md), [repository layout](../REPOSITORY-LAYOUT.md), and the current branch's tests. Private ChatGPT Library or local agent instructions are supplementary and never copied into this public repository.
- Before substantial implementation, consult the [native DEX advisory workflow](../../tools/dex/README.md#advisory-discovery-before-and-after-development) for the exact source snapshot. Review existing capabilities, consumers, tests, shared state and competing owners before editing. After changes, compare exact advisory snapshots when available and refresh affected evidence. Candidate relationships and hypothetical impacts require source review before consequential changes.

## Smoke-test output and quota policy

EveOS inherits WatchFusion's output-efficient verification discipline.

Every existing smoke, test and qualification run should become an opportunity for DEX to learn about EveOS. Extend the [existing DEX evidence adapters](../../tools/dex/README.md#runtime-statement-evidence) when the test has a reproducible source and observation boundary.

- Use [affected qualification](../EVEOS-QUALIFICATION-ENGINE-V3.md#scoped-development) for routine code changes. Preview it with `npm run --silent qualify:affected:timed -- --plan`. The default base is `HEAD` for local edits. Supply the pre-change commit via `--base` to include already committed work.
- Scoped qualification starts with shared structural guardrails. They check asset hashes, smoke registration, coverage, and file-size limits. The full `test:guardrails` command retains Audioflix-specific checks, and pre-push selects those checks when the exact push range calls for them.
- The smoke registry is a zero-backlog invariant. `tools/audit/smoke-registry-baseline.json` must remain empty; credential-dependent or hardware/live probes still need explicit opt-in npm registration rather than baseline exemptions.
- Changed first-party files may not grow past the 440-line headroom guard even though the repository hard cap is 450 lines. Existing near-cap files may remain untouched, but changed responsibilities must split before they hit the hard wall.
- Broader smoke profiles and the focused `test:handoff -- --script ... --profile none` path still start with full guardrails. Use affected qualification to select the smallest registered check for each changed area.
- Final `verify` runs structural guardrails before any asset synchronization/build writer. A stale generated asset reference is a source-state failure to commit explicitly, not something final verification should silently repair.
- Use the smallest affected verification profile first after an ordinary edit:
  - `npm run --silent test:smoke` — deterministic fast profile; fingerprint-matched prior passes may be reused.
  - `npm run --silent test:deep` — broader subsystem checks when shared runtime/state/control code changed.
  - `npm run --silent test:security` — security-sensitive changes.
  - `npm run --silent test:ai-control` — Search Monitor, Agent Nexus, TLO/Local MoE, and Nexus Browser changes, including the focused browser lane.
- `npm run verify` remains the uncached release gate. Run it once when release evidence is required. Ordinary subsystem changes use affected qualification and the branch's publication checks.
- Carry forward existing passing evidence when the required scope, relevant inputs, and environment still match. Give each changed area a focused check. Broaden the plan for shared dependencies, unclear ownership, or a gate that requires fresh evidence.
- Affected qualification can reuse exact-input passes from its deterministic allowlist. Record the scope and receipt for each reused check. `--fresh` forces execution. The legacy fast profile keeps its own fingerprint rules.
- Never reuse a cached result for deep, security, browser, integration, hardware, or final verification.
- For multi-edit bug fixes, establish the failure with a focused diagnostic or red regression and batch the correction before running affected checks. Repeat a passing check when a relevant input changes or an uncached gate requires it.
- During active human-reviewed visual tuning, batch the related screenshot-driven corrections and defer smoke suites when the user asks to hold them. Continue with bounded inspection, asset synchronization, and proven patch mechanics; after the user clears the settled behavior, run the smallest affected smoke once and the required final gate once. This schedules verification rather than weakening or skipping it.
- Successful profile output should stay compact: one stable summary line is enough.
- On failure, print only bounded relevant context (fewer than 40 direct lines) and save full captured stdout/stderr under ignored `data/runtime/smoke-results/` diagnostics.
- Use verbose output only when explicitly diagnosing a failure.
- For chat-driven qualification before a push, `npm run --silent test:handoff -- --plan` previews the affected default. The handoff uses the current approved branch's origin tip as its default base. Supply `--base <sha>` to examine an already published change. Use the explicit `ai-control` profile when that coverage is required, or `--final` to request the full release gate alone.
- The handoff runner is the normal human-operator evidence path: it records exact HEAD/origin alignment, worktree state, changed files, Node/Python/Playwright identity, registered-port listeners, per-command duration, bounded failure context, and ignored full JSON/log artifacts under `data/runtime/smoke-results/`.
- Do not require an external local agent merely to collect evidence the existing handoff runner can produce; reserve it for real browser/computer/hardware diagnosis.
- When browser-visible behavior is in scope and Playwright can exercise it deterministically, prefer a Playwright-backed smoke over static DOM/string assertions alone. Use real clicks/pointer actions, focus, scroll, geometry, layering, async state transitions, and page/console errors as appropriate; keep the smoke compact and add or improve it when a browser bug demonstrates a missing assertion. This is the default bridge for online/chat agents to obtain local-style browser evidence without spending a local-agent turn, but it does not replace human visual judgment, compositor/GPU checks, native-app behavior, hardware checks, or provider/live-service qualification that Playwright cannot faithfully reproduce.
- The handoff runner refuses a dirty worktree by default. Use `--allow-dirty` only when the dirty state is deliberate and report it explicitly.
- Search Monitor live runtime qualification is explicit only: use `npm run runtime:search-monitor:qualify` when real localhost/process/model/browser state must be proven. Never add the live gate to normal `verify` or deterministic smoke profiles.
- Search Monitor status surfaces must converge after transient failures: Local MoE, TLO, and Nexus Browser should re-check from the existing control-plane heartbeat while Workspace is active, and live browser qualification must cover both localhost and the normal file:// EveOS entrypoint.
- Lifecycle-backed EveOS tools/plugins must keep a passive, side-effect-free status contract and remain covered by `smoke:capability-surfaces`. That lane also runs the synthetic capability transition matrix so stopped/starting/blocked-or-conflict/running/setup-degraded states stay representable without launching real services. New lifecycle services must expose coherent state/readiness/ownership/setup signals and canonical registry-backed ports; new embedded server capabilities must add route/module coverage instead of existing only as unreachable smoke files.
- Treat `LAST-EVEOS-CAPABILITY-STATE.json`, `LAST-EVEOS-CAPABILITY-MATRIX.json`, and `LAST-EVEOS-SMOKE-COVERAGE.json` as the system-level smoke sensors. The first reports current passive state, the second proves alternate lifecycle states, and the third exposes registered-versus-backlog coverage by subsystem; new tools/plugins should extend these sensors instead of adding isolated unobserved tests.
- Live Search Monitor smoke failures must be self-contained in the invoking terminal: capture bounded relevant log tails and a runtime snapshot first, then stop only the attributable session-owned component when that attribution is clear. Generation failures stop the managed model child while leaving the Harness up; browser/UI failures preserve healthy servers rather than guessing.
- Managed EveOS service consoles and managed child runtimes are headed by default. Hidden/headless execution is an explicit override only; runtime qualification must actively restore the default and each participating service to headed before launch. Local Control itself must open in a normal visible terminal, not minimized. Local MoE's Windows model runtime must expose a dedicated headed FreeToken/Prism log console by default while the engine keeps the proven direct diagnostic-log capture path.
- Live runtime qualification must leave its headed service terminals running after success or failure so chat/manual diagnosis can inspect the exact runtime state. Teardown is a separate explicit `runtime:search-monitor:stop` or `runtime:search-monitor:restart` action.
- Normal Search Monitor runtime stop may stop only services recorded as started by that runtime session. `--all` is the explicit override; underlying controllers still verify branded identity/ownership and must never kill by port alone.
- Preserve `LAST-SEARCH-MONITOR-RUNTIME.json` and browser/runtime diagnostics on live failures; do not clean them up before evidence is collected unless continued execution is unsafe or resource pressure requires it.
- Never reduce coverage, skip a required test, suppress a meaningful warning, or weaken an assertion merely to save output/tokens.

## Agent execution efficiency

- **Efficient-by-default paths (no flags required):** `.npmrc` silences npm lifecycle banners by default (`--loglevel=notice` to show); `tools/Piano-Auto-Player/pytest.ini` defaults to `-q -p no:cacheprovider --tb=short` (`-v` for verbose); `dex observe`, `dex brief`, `dex useful`, and `dex cycle` default to compact output and automatic footprint pruning (`--verbose` to expand).
- **Zero-boilerplate DEX shortcuts:** Use `npm run dex:brief` (or `dex:brief:unrun`) for ROI, survivor snippets, and auto-extracted exports; use `tests/helpers/browser_vm_harness.cjs` for JS VM tests; name new domain suites `tests/*_contracts.test.{cjs,mjs}`, `tests/test_*_contracts.py`, or `tools/dex/test_*_contracts.py` to auto-wire with zero `package.json` edits; finish with `npm run dex:cycle` (or `dex:cycle:recheck`).
- Before substantial new code, run `python -B tools/dex/dex.py find "<what you need>"` to see what already exists, then record what you did with `--record reuse|extend|create`. It is advisory, never a gate; skip it for trivial fixes and documentation edits.
- Discover the owning capability, registered tests, and reusable evidence before creating tooling. For repeated findings, establish the shared cause, qualify a common resolution, and keep the population and exceptions auditable. Preserve useful evidence in its existing owner so subsequent work can reuse it.

- Distinguish requests to inspect or explain, requests to plan, and requests to execute. When the user authorizes a sufficiently specified action, carry it through and verify the outcome. Reuse the supplied plan and current evidence unless a new finding changes the work.
- Apply destructive-action and publication safeguards to the exact operation. Reuse authorization that already covers it. When permanent cleanup is authorized, quarantine is an intermediate safeguard. Verify redundancy before purging, preserve unresolved unique data, and continue with independent targets that pass verification.
- Define completion in terms of the user's intended result. Report what was actually changed, tested, quarantined, deleted, committed, or pushed, and identify any remaining work or blockers. A plan or diagnostic is a completed deliverable only when the user requested one.
- Apply this discipline automatically regardless of selected model or reasoning effort. Preserve the user's selection; propose a change only when a concrete task warrants it.
- Prefer deterministic scripts for tests, parsing, inventories, and repeated mechanics. Background processes and subagents do not make model work quota-free. Machine time is cheap and model context is not: by default, run tests, suites and DEX checks with output sent to a log file, read only the summary (for example `Ran N`, `OK`/`FAILED`, `# pass`/`# fail`, the `FAIL:`/`ERROR:` lines), and open the log only for a failure.
- Batch independent reads; request only relevant file ranges and bounded output. Reuse established evidence and handoffs instead of repeating exploration.
- Let long commands run to completion; use completion-aware waits (normally 30–60 seconds), not repeated tiny polls. Do useful independent work while they run. Report meaningful progress rather than unchanged polls.
- Default to a single agent. When delegation is authorized and beneficial, assign one bounded independent responsibility with minimal context, explicit file ownership, stop conditions, and a concise evidence report. Do not delegate merely to wait on a command, recursively fan out, or duplicate the worker's review.
- Keep a compact test ledger: command, affected scope, result, relevant revision/environment, and ignored artifact location. Run the smallest affected gate, then required uncached final gates; do not reduce coverage to save tokens.
- Improve opportunistically during authorized work: record a demonstrated failure mode and a verified small technique in the existing relevant note. Consolidate rather than append repetitive history. Do not create periodic research/self-improvement jobs.
- Propose impactful workflow, architecture, model/cost, dependency, or permission changes with evidence, benefit, risk, and rollback/validation before adopting them. Routine authorized fixes continue normally.
- Commit coherent validated changes and push through the established workflow; report exact SHA and remaining uncertainty. Never commit secrets, machine-local memory, or validation-only artifacts.
- Source rationale: [official subagent guidance](https://learn.chatgpt.com/docs/agent-configuration/subagents) and [usage guidance](https://learn.chatgpt.com/docs/pricing), checked 2026-09-12. These are execution practices, not a guarantee of quota savings or autonomous model learning.

## Development artifact lifecycle

- Before substantial testing, installation, or release work, record the artifact owner and purpose, exact destination, estimated file count and bytes, whether the files are reproducible or unique, dependent sessions/processes, retention trigger, and deletion authorization. Reuse the task's existing evidence or handoff record.
- Keep tracked source and fixtures in Git, disposable scratch in the tool's ignored output or temporary directory, and necessary application-managed runtime state in its working location. Use Downloads for deliverables and `Downloads/EveOS-Diagnostics` for durable, redacted evidence. Keep full runner logs in the existing ignored output while investigating. Retain the authoritative release receipt, supporting evidence needed to verify it, and at most one hash-verified recovery copy for each set of unique unpublished work.
- Before closing the task, inventory its outputs, confirm ownership and dependencies, and remove authorized disposable profiles, installers, scripts, extracted folders, and duplicate backups. Preserve unresolved evidence and unique work. For major cleanup, report files and bytes created, deleted, and retained, what remains in use, process health where relevant, and final Git state. Verify path absence before counting a deletion. Report quarantine as a move.
- Use the least powerful command that meets the authorized scope. If it fails, record the exact target, operation, redacted error and first failing boundary. Continue independent authorized work. See the [cleanup verification guide](CLEANUP-RELIABILITY.md), the [Windows failure diagnosis](CLEANUP-RELIABILITY.md#windows-execution-harness-diagnosis), and [browser qualification](EVEOS-PLAYWRIGHT-QUALIFICATION.md#browser-profiles-and-evidence).

## WatchFusion integration

- EveOS owns the integrated WatchFusion lifecycle/status/theme shell and exposes it as a first-class workspace beside Audioflix.
- WatchFusion's Node/WebSocket media runtime remains a separate registry-managed service (`WATCHFUSION_PORT`, currently 9087); do not hard-code its port in clients or new launchers.
- Nuvio remains an external source install; do not silently vendor or rewrite Nuvio as part of unrelated EveOS work.
- VoxelVision remains a WatchFusion capability and should not prevent the base WatchFusion service from being managed safely.
- The authoritative upstream snapshot for the initial merge is documented in `docs/WATCHFUSION-INTEGRATION.md`.
- Machine-local dependencies, sessions, downloaded media, caches, generated test results, and `node_modules` must not be committed.
- Opening WatchFusion while its runtime/control plane is stopped must remain a valid degraded mode: the workspace stays navigable and explains inactive live features instead of surfacing raw network errors.
- Audioflix owns its Internal Player controls. Queue-specific source actions (for example restart, repeat-one, or Track Details) must be published through Audioflix queue metadata and rendered generically by WatchFusion; do not duplicate their behavior in WatchFusion. Repeat-one consumes the current track's Ended transition and must never also advance the queue or start a second track.
- Audioflix Nexus Fast Track search is scope-aware: Backend searches the whole rendered library; Frontend searches only tracks in the current folder/group/artist/classifier scope. Soundboard Fast Track must include both stored and ported sounds and index sound-specific title/creator metadata; both Soundboard and Music main Nexus results must support Jump to card. Main Nexus Jump to card is navigation, not a close action: keep the main Nexus panel open and preserve its active query while scrolling/highlighting the destination card. Fast Track may play, jump to the existing card, promote a music track to the next active queue slot, or transfer its query into the full Nexus Audio Link panel. Queue ordering and live group-membership updates have one owner (`EveAudioflix.queueConnection`); removing a track from the queue's source group removes it from that queue, adding an eligible track adds it, and Internal Player/WatchFusion must reflect that owner rather than maintaining parallel order state.
- Audioflix durability is topology-first: full state may contain track metadata but never audio bytes, while the independent structural journal preserves folders, groups, classifiers, port/browser-folder provenance, playlist/source connections, localization paths, and minimal stable track identity without playable URLs. A stale/partial core-config snapshot must not outrank a newer/richer Audioflix mirror, and structural recovery must never manufacture song copies. Playback telemetry is not evidence that library structure is healthy. High-rate Play/Layer Play input must stay bounded: coalesce same-item async starts, cap simultaneous layered voices, and bound local blob-URL caches.

## Browser Qualification & Verification

- Playwright is the primary authoritative automated baseline for browser qualification, UI geometry, pointer verification, and browser-interaction smoke tests. Existing focused smokes should be strengthened with Playwright when a real browser can close a meaningful coverage gap instead of creating a parallel one-off test.
- High-value AI-control browser smokes should write ignored failure evidence under `data/runtime/smoke-results/` (screenshot, DOM snapshot, trace, and console/page/request diagnostics) so a human terminal operator can hand sufficient evidence back to chat without a local diagnostic agent.
- Camoufox is available as a secondary environment for real-world anti-bot, media, and provider behavior without committing it as a required runtime dependency.
- Test real pointer interactions (`mouse.move`, `mouse.down`, `mouse.up`, `mouse.click`) and DOM geometry rects (`getBoundingClientRect()`) rather than merely asserting DOM presence.

## Visiting agent privacy and coordination

- Eve is a model-independent coordinating agent; ChatGPT is her current brain, not a permanent identity dependency. Nova uses Codex, Iris uses Claude Code, Astro uses Gemini CLI. These are *visiting engineering agents*, not resident EveOS account profiles. Their working memory, provider configurations, overrides, transcripts, budgets, tokens and session state remain in their own private harness storage.
- TLO (The Little One) is the **resident EveOS agent**. Only TLO's curated public identity, operating guidance, schemas and reproducible starter configuration may be tracked under `config/agents/tlo/`. Its real conversation history, editable user scopes, runtime state, grants and inference memory stay in the ignored local Agent Management/runtime stores.
- `AGENTS.md`, `CLAUDE.md` and `GEMINI.md` in the repository are portable public discovery pointers, not copies of the visiting agents' personal system prompts or internal memory. Never add personal usernames, host paths, room IDs, actual agent transcripts, browser profiles or auth material to public docs.
- For all agents, read the [documentation index](../README.md); verify the active ref and live dependencies rather than treating a dated historical note as an instruction. Run the required qualification before publication. Do not merge/rebase/force-push without explicit authorization. Verify the current branch and exact SHA, preserve unrelated working state and live sessions, and report actual outcomes. Do not infer permissions or runtime health from a document.


## Public/private publication boundary

**EveOS should publish the reusable tool and its architecture, not personal operating state.** The public layer must be usable by another developer or agent without access to a particular operator's private environment.

- Publish portable source, generic configuration schemas and defaults, public interfaces, synthetic fixtures, regression tests, and architecture and agent instructions. Use neutral fixture identities and configurable locations; do not encode an operator's machine or history into the reusable tool.
- Keep personal preferences and source history, actual room and device identities, credentials, pairing proofs, browser/session data, recovery checkpoints and keys, private agent memory, deployment receipts, machine-local paths and private logs outside Git. Use private machine-scoped storage and ignored runtime directories with appropriate access controls.
- Review the exact staged diff and candidate tree before publication; verify the approved path allowlist, secret/privacy scan results, portable defaults, and excluded private state. A heuristic scan is not a substitute for reviewing staged content. Do not publish private data merely because a repository is currently private.
- Keep functional qualification, privacy admission and publication verification independent. Do not bypass a failed gate. Verify the remote commit, and preserve unrelated work and private recovery evidence.
- Diagnostic tooling is publishable; actual diagnostic data is private. For operations requiring evidence, produce a bounded, sanitized, timestamped ZIP on success or handled failure in the configured diagnostics directory. Include the specific failing gate and actionable redacted error, not just an exit code. Keep raw logs locally; exclude credentials, personal source data and checkpoints. Report archive path and SHA256. Review shareable excerpts before sending them outside the machine.
- Qualification output must survive Windows and other console encodings. Use explicit UTF-8 subprocess/log encoding and test error reporting with Unicode and redirected output. Report the original failure even if formatting fails; never turn an output error into a passing test.
