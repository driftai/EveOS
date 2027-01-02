# EveOS Qualification Engine v3

## Release authority

Qualification Engine v3 is the authoritative `npm run verify` implementation. It executes the
41 obligations in `tools/qualification/eveos_qualification_manifest.v3.json` once, freshly, as a
dependency graph. It does **not** run the optimized graph and then repeat the legacy verifier.

`npm run verify:legacy` preserves the former sequential command as a rollback/comparison oracle.
It is not part of a normal v3 release run. Manifest validation compares its ordered top-level
obligations to every manifest gate and fails before execution on additions, removals, reordering,
unknown scripts, missing dependencies, dependency cycles, or unproved duplicate removal.

## Scheduling model

The manifest records each gate's npm script, legacy obligation, category, prerequisites,
exclusive resources, contracts, and source areas. The scheduler starts only dependency-ready
gates and reserves all resources before assigning a worker, preventing lock-blocked work from
occupying the bounded worker pool.

The default pool is three workers. Build-output mutations remain serialized. Shared ports and
service lifecycle use `ports`/`services`; real browser owners use `playwright`; AudioFlix lanes
also use `audioflix-runtime`. Pure checks can overlap these lanes without sharing their state.
Increasing concurrency is opt-in with `--jobs` and is capped at four.

On failure, already-running owned gates finish and retain their logs; pending gates are cancelled
with an explicit reason. Ctrl+C terminates only child processes registered to that qualification.
Missing, skipped, interrupted, stale, or partial evidence cannot produce release eligibility.

## Commands and scopes

| Command | Scope | Release eligible |
| --- | --- | --- |
| `npm run verify` / `npm run verify:timed` | Fresh manifest-complete release graph | Yes, only when every manifest gate passes |
| `npm run verify:legacy` | Sequential rollback/parity oracle | Comparison only |
| `npm run --silent qualify:affected:timed` | Affected checks for local changes | No |
| `npm run --silent test:handoff` | Affected checks with a chat handoff receipt | No |
| `npm run --silent test:handoff -- --final` | Full release with a chat handoff receipt | Same requirements as `verify` |
| `npm run qualify:fast:timed` | Fast development feedback | No |
| `npm run qualify:integration:timed` | Deep integration | No |
| `npm run qualify:nexus:timed` | Nexus-focused guardrails and tests | No |
| `npm run smoke:timed-qualification-contract` | Hermetic scheduler/manifest negatives | No |

Nexus no longer appends a hidden full release to its focused profile. Run `npm run verify` when
release evidence is required.

## Scoped development

Preview the affected plan before launching checks.

For `server_modules/lightpanda_render_extract.js`, shared guardrails run the renderer
CLI and isolated Chromium contracts in `tests/scraper_monitor_search_contracts.test.cjs`.
The selector also runs `smoke:server-security` for bridge and cookie behavior.
Changes to the Python caller or other unclassified server code retain deep qualification.

Changes to native Store sources served by the selection fixture also report
`additionalFixtureEvidenceRequired`. The entry identifies the fixture and its
matched paths using the same inventory consumed by the server. Structural
dashboard manifest changes and these Store inputs retain the deep fallback.
The timed report records the fixture requirement even though the browser run
uses its separate explicit invocation and external evidence directory.

```text
python -B tools/fixtures/run.py run --fixture storage.browser.selection-store --browser-repo <isolated-checkout-with-pinned-playwright> --out <new-external-directory>
```

From the repository root:

```powershell
npm run --silent qualify:affected:timed -- --plan
npm run --silent qualify:affected:timed
npm run --silent qualify:affected:timed -- --base HEAD^ --plan
```

The default base is local `HEAD`. Staged, unstaged, and untracked changes count. An explicit base
also includes commits since its merge base with `HEAD`. Both paths of a move count, and an invalid
base stops selection. A docs-only change runs shared guardrails.

WatchFusion sync changes use the in-process room lab. Other WatchFusion changes select its
integration smoke. World Book client changes use the VM smoke. World Book runtime changes,
Bookmark Intelligence, and datapack changes select their respective subsystem suites. Audioflix
changes select their relevant playback, provider, Spotify, or mode checks. Shared runtime inputs
and unrecognized code paths fall back to a broader profile. The plan records those paths.

Console changes always run the control-plane suite, including the stop and panel tests.
`server_modules/eveos_console_control.py` also checks the capability inventory.
`server_modules/eveos_console_prefs.py` also checks Search Monitor startup, Local MoE,
Nexus Browser and WatchFusion. The two console smoke files select the control-plane suite
directly. Other server paths keep their own coverage or the shared-runtime fallback.
Use `npm run --silent qualify:affected:timed -- --plan` to check the combined selection.

Shared guardrails retain asset, coverage, and repository checks. Spotify handoff and Audioflix mode
checks run in their affected lanes and remain in full guardrails. A combined plan
reuses the broader profile's mandatory guardrails and omits a narrower npm gate when its command
already runs inside that plan.

The affected profile can reuse passing WatchFusion room-lab and World Book client results. The
cache matches the command, input contents, Node executable, and environment, and requires the
original execution log. If that log is missing or changed before retention, the result is held
and cannot seed reuse. Misses, failures, and changed inputs lead to real execution. Use `--fresh` to force a
rerun, or `--verbose` for per-gate progress. Receipts record executed, reused, and unselected checks.
Timing estimates use the last successful run with the same profile, selected gate set and
worker limit, or report UNKNOWN when none exists. Estimates do not imply reusable evidence.
For timed `--profile fast`, add `--fresh` to bypass the smoke wrapper's matching-pass cache.
Owned child timings list only npm commands the wrapper attempted, not individual fixture
observations or release evidence.
Every existing smoke, test and qualification run should become an opportunity for DEX to learn about EveOS. See the [native DEX capture contract](../tools/dex/README.md#runtime-statement-evidence) for supported evidence and exact replay.

The selective reload gate launches a private browser process and intercepts the
EveOS fixture origin. It retains the production icon-font geometry check and
owns a distinct diagnostics directory. Its lock protects those artifacts.
The asset-build dependency still orders the gate after generated inputs settle.

Use an existing passing receipt when it already covers the task. Run a broader suite when its
coverage is required and run release or publication gates through their normal entry points.

## Commit, push, and chat handoffs

For a local edit, use affected qualification before committing. The pre-commit hook checks the
staged files. On the approved publication branch, pre-push compares the fetched origin tip with
the clean candidate commit. It always runs fresh shared repository guardrails, adds the applicable
Audioflix structural checks, and falls back to full guardrails for a broad or unclassified range.
It writes its logs under `data/runtime/smoke-results/publication/`. Set
`EVEOS_PUSH_FULL_GUARDRAILS=1` for a push that requires all structural guardrails.

On Windows, run `npm run publish:lane` from a visible terminal. The publication
runner enables live fixture output when a console is available and makes
Playwright's default Windows browser path explicit before checking DEX receipts.
Explicit console settings and custom browser paths, including npm overrides,
take precedence. A different execution environment still requires a new pass.
The publication log directory contains `reuse.json` with the number of checks
carried and scheduled, plus counts by reason. Context differences are reported
by field name only. No environment values are stored in that summary.

The timed, scoped fast profile runs its mandatory guardrails through
`npm run --silent dex:guardrails -- --full` when the standard runner is available.
This expands the checks for parallel execution without carrying passes. All
guardrails must pass before the next smoke starts. Explicit serial runs retain
the original npm chain.

For a clean candidate and a handoff receipt, preview with `npm run --silent test:handoff -- --plan`
and run `npm run --silent test:handoff`. The affected default supports `main` and the active
publication branch. Its origin tip must be an ancestor of the candidate after fetching. An explicit
`--base HEAD~1` reviews the last commit after it has already been published. The standalone affected
command is the development path for a dirty tree.

Use `npm run verify` for a full release qualification or `npm run --silent test:handoff -- --final`
for the release gate with a handoff receipt. When a final handoff has no explicit profile or
script, it runs only `verify`.

## Coverage and deduplication

The optimized graph preserves every legacy top-level obligation (the count lives in `requiredObligations` in the safeguards registry). Recursive npm-script
inventory found one exact duplicate: `smoke:coverage-map` ran in both `test:guardrails` and
`smoke:capability-surfaces`. The release-only capability script removes precisely that one
invocation; standalone `smoke:capability-surfaces` remains unchanged. Manifest validation proves
the legacy graph contains it twice, the optimized graph contains it once, and the replacement is
an exact one-command subtraction. Any new optimized transitive duplicate fails parity.

The affected pass cache covers only the two in-process checks. Browser, provider, security,
service, and full-release checks require fresh execution when selected by timed qualification.
Only a scheduler-retained local result with a stable source witness can update the cache. A
completed eligible check can be retained if a different check times out; a worker result that
misses the deadline or is interrupted cannot become a reused pass.

## Evidence

Every run writes ignored evidence beneath
`data/runtime/smoke-results/timed-qualification/<profile>-<timestamp>/`:

- one complete log per gate and a bounded console failure tail;
- executed, reused, and skipped gates with reasons and original logs;
- manifest, transitive coverage graph, and source fingerprints;
- dependency and resource wait, per-gate wall/child CPU time, worker utilization and contention;
- observed and dependency critical paths, historical comparison and slowest nested children;
- duplicate inventory and the approved deduplication record; and
- an explicit `releaseEligible` boolean.

The input fingerprint includes the Git HEAD, working-tree status, manifest identity, and complete
reachable npm coverage graph. Generated evidence is not committed.

## Acceptance and rollback

The hermetic contract covers manifest parity, missing dependencies, cycles, independent
concurrency, resource serialization, nonzero propagation, dependent cancellation, and partial
rejection. Guardrails validate command wiring and the exact duplicate subtraction.

If v3 scheduling itself is suspected, use `npm run verify:legacy` once as the comparison oracle.
Do not make both paths mandatory; doing so restores the old runtime and adds no release coverage.

## Performance history

The v2 full-release baseline is 581.67 seconds (9m42s), down from 1008 seconds (16m48s). The v3
manifest-complete Windows pass finished 41/41 gates in 458.41 seconds (7m38s), with three bounded
workers, zero optimized duplicate executions, and `releaseEligible=true`. That is 123.26 seconds
(21.2%) faster than v2 and 549.59 seconds (54.5%) faster than the original qualification. The
first v3 evidence is
`data/runtime/smoke-results/timed-qualification/verify-20261018T202100953886Z/report.json`.

The remaining critical tail is deliberately serialized by `playwright` and `audioflix-runtime`:
Spotify 177.77s, AudioFlix playback 64.48s, Bookmark Intelligence 46.30s, Local Control 41.78s,
and World Book 35.31s. Further parallelism requires narrower proven runtime ownership; v3 does
not trade lifecycle isolation for a lower number.


### Pass evidence and timing

Affected qualification reports executed and reused passes separately. The two
allowlisted in-process checks include runner and policy bytes, the complete
declared inputs, file modes, Node executable and an environment digest in
their key. A missing or corrupt receipt or log forces execution. Reuse
requires the same key before and after receipt verification. Drift during a
keyed execution holds the result. Local integrity hashes protect against
accidental corruption and do not grant release or publication authority.
The affected deep gate always starts with fresh guardrails. For ordinary CLI runs
it expands the scoped profile through the publication runner, deduplicates exact
commands, runs independent leaves with up to four workers, then runs shared-resource
leaves serially. Only reviewed offline Node VM commands in `DEEP_VM` can carry a
matching DEX pass. Browser, service, security, integration and unknown commands run
fresh. The deep gate itself executes every time. Its owned child report records
each command's disposition and timing. Use `npm run qualify:affected:timed -- --fresh`
to request the original fresh profile. Capture runs, combined profiles, explicit
serial mode, verify and release retain their own paths.

The timed runner measures process launch and execution, qualification setup
and report construction, queue waits, summed gate time and dependency critical
path. Affected runs continue independent gates after a failure and hold all
dependents. Full verification retains its release-stop policy. A slow warning
is advisory. Child CPU figures are unavailable when per-child accounting is
unreliable.


Affected qualification recognizes version-only changes in the dashboard and
script manifests when normalized literals match the base, HEAD, index and
working copy. Structural guardrails still check the actual version values.
Changes to paths, order, code, mode or unsupported literals retain fallback.
Known isolated DEX analyzer and ledger changes select fresh DEX contracts
using the pinned Acorn parser through DEX_TEST_PARSER. The affected DEX gate
verifies that supplied file before native discovery; missing or mismatched
bytes hold that gate without launching fixtures. Any path to the exact
parser is valid; the verified absolute path is sent only to the gate child.
No parser is fetched or written to the owner's settings.
Unknown files retain the existing conservative fallback. Browser, integration and release gates
keep their existing freshness requirements.

On Windows, `npm run --silent qualify:affected:timed -- --base <prior-commit>`
uses a single fresh DEX discovery when selected. With CPython 3.12 and the
configured parser, up to three spawned workers run reviewed private Git
fixture modules while the original process runs the remaining suite. Each
module keeps its class and module fixtures together. Custom or ambiguous
suites stay serial. A worker failure fails the gate. Optional case evidence
requires exact coverage of the discovered identities with verified outcomes
in every partition. The gate log records `DEX_ISOLATED` wall time and the
sum of worker durations. The sum can exceed elapsed time.

Windows environment mocks can drop empty native Git configuration values.
Prefer mocking a private mapping. Between cases the named runner restores
only inherited empty Git values still present as empty in Python and missing
from the native environment. It never copies configuration values to reports.

To include DEX graph evidence, supply `--dex-impact <receipt>` and its
`--dex-impact-sha256 <digest>` with the affected profile. Both Git trees,
changed-path selection and the tracked candidate paths are verified. Graph
candidates can add obligations. They do not remove existing obligations
or replace fresh guards. Dirty workspaces require a new immutable snapshot
before reusing a graph plan.

For an affected handoff with two retained advisory scorecards, supply the
already selected, exact-bound inputs instead of a pre-generated receipt:

    npm run test:handoff -- --plan --base <prior-commit> --dex-impact-scorecards <prior-dir> <prior-summary-sha256> <current-dir> <current-summary-sha256>

The handoff generates an endpoint-only draft impact receipt and passes its
exact digest to the normal affected planner. It requires a clean candidate,
an exact ancestor base, and compatible pinned scorecard snapshots. It never
discovers a scorecard automatically, runs a new assessment, or renews old
evidence. Omit this option to keep the ordinary plan. It is mutually exclusive
with explicit impact receipt inputs and unavailable for release or other
profiles. Plan mode uses a temporary receipt; the affected run retains its
generated input with the local smoke artifacts. A generated input is not a
qualification result. The handoff reports INCOMPLETE when it cannot verify
unchanged clean source before and after the checks, even if its child exited zero. `LAST-CHAT-HANDOFF.txt` points to the latest
started attempt's exact JSON. Missing or invalid JSON means no final result was published.
The JSON appears only after its log is written, and its `handoffStatus` is authoritative.
If the pointer cannot be updated, the handoff refuses to start qualification; the
old pointer may be stale. Plan mode does not write the pointer.
