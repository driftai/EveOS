# DEX-3C — Static asset discovery

This additive sensor addresses the measured DEX-3B discovery gap. Versioned
browser assets, bare manifest filenames, CSS imports/URLs, HTML asset tags and
static quoted asset paths are resolved against the exact tracked Git snapshot.
This complements the existing runtime asset audit, rather than executing its
application manifest code or replacing its mandatory checks. Package scripts
are not runtime membership evidence. Ambiguous matches remain unresolved.

The output preserves prior identities and edges. New edges use the existing
literal-reference-candidate type; the separate asset-evidence artifact records
sensor provenance. Recompute the many-to-many context view, preserve all prior
membership keys, and report coverage, unresolved flags and artifact hashes.
Never export source snippets or raw references. Respect the existing sensitive
name, category, mode, per-object and aggregate byte bounds. An excluded or
unresolved connection is unknown, not dead. Candidate membership is not
runtime execution proof. No health score, issuance or admission gate yet.

Initial discovery uses pinned Git objects only. Dynamic loaders, event/state
ownership, extension-generated assets, Python runtime resolution, packaging
and explicit nested context declarations remain further evidence lanes.

Run `python -B tools/dex/test_discovery.py` for the focused contract tests.

## Analyzer evidence (advisory)

`dex.py analyzer-evidence --repo <checkout> --ref <commit> --out <external-directory>`
writes `observations.jsonl` (one row per cell and analyzer) and `summary.json`.
Each row names its analyzer, the analyzer source digest, the measured commit
and tree, the blob revision and the cell's draft identity (an existing inline
`@dex-id` marker, otherwise the snapshot genesis proposal; `--ledger` uses an
exact draft ledger instead). Analyzers: `references` (tracked files naming the
cell by basename, stem or dotted component), `test-runner` (COVERED,
MANUAL_ONLY, NO_RUNNER or UNKNOWN from package scripts, workflows, hooks,
runner file lists, unittest discovery and Playwright `testDir`), `duplicates`
(12 normalized-line windows, peers sharing at least 8), `python-symbols`
(top-level definitions named nowhere else) and `statement-execution` (joins
`capture-statement-execution` receipts given with `--execution-receipt FILE
SHA256` on exact path and revision). Add `--analyzer-evidence` to
`advisory-cell` or `find-capability` to show the same results for the cells
returned. All of it is advisory: no scores, no gate, no retirement, and
UNKNOWN is a legitimate result. Not proven alive is not proven dead.
In the opt-in advisory lookup, `testVitalityEvidence` presents independent
registration, written reachability, bound statement observation, test invocation,
target coverage and fault-sensitivity dimensions. The raw analyzer state is
unchanged; COVERED means a written route candidate, not execution. A documented
MANUAL_ONLY row may also have native discovery evidence. The analyzer view
does not import unsealed local observer data; consult `freshness` separately.
Unknown dimensions are not failed checks or an aggregate Test Vitality score.
A generic reference from a covered file remains reference evidence; it does
not establish that a registered lane runs the referenced file. In particular,
written unittest discovery strings inside code are not registered execution.
Repository-qualified directory matches appear as separate
`writtenDiscoveryCandidates` with working-directory and execution unverified;
relative directory strings do not imply root-level test coverage.
The existing named `dex-contracts` command is recognized as a native
discovery candidate only when its committed selector, runner invocation,
root working directory and literal default-top-level unittest arguments resolve.
A `native-discover:dex-contracts:<directory>:<pattern>` hint does not imply
that changing a discovered module selects that gate. For a changed test file,
`impact` also displays this as a separate discovery-only test lead, never as
a native required gate. Unsupported dynamic
arguments or a changed command chain remain unknown.
Freshness exposes the same `evidence.testRunner` state for test cells. An
unverified or documented manual lane is labeled separately from a confirmed
missing recognized lane; the existing calibrated prior weights are unchanged.
A recognized registration is not evidence of execution or test effectiveness.
For compatibility, the static state remains `COVERED`; it means a written
route candidate, not a completed run. The estimate prior basis
`written-test-route-candidate` labels this distinction explicitly.

Retained duplicate decisions live in committed `duplicate_reviews.json`, not
analyzer code. Constellation's retained fallback appears on both raw peers. Bulk
Move's completed consolidation appears as separate `duplicate-remediation` evidence
on the callers and shared renderer, without reintroducing a duplicate or changing
raw counts. Both point to the reviewed revision and maintained browser tests.
An edit to a reviewed source, replacement, test, or explicitly named shared
implementation dependency reopens the decision, including a change then revert.
Missing inputs or non-continuous history leave it unresolved.
These notes bind only the named review inputs, not the full runtime dependency
closure. They are not fresh test results, whole-cell scores, or removal authority.
Unreviewed peers remain leads.
For comparable leads with the same review state and direct source-consumer reach,
the shortlist prefers an existing registered test candidate, then a registered
written reference, over overlap size alone. These are investigation routes, not
established behavioral coverage, defect severity, or a new cellular score.

### Statement observations from ordinary smokes

The registered Node cases in `qualification_observations.json` use the existing
V8 collector through `qualification_capture.py`. For example, from a checkout
with Node 24, CPython 3.12 and the existing Acorn 8.15.0 file, run the following
in PowerShell. Set `DEX_TEST_PARSER` to the pinned parser, or save its absolute
path once with `git config --local eveos.dexFlowParser <path>`. The read step
verifies the parser digest. The smoke needs no parser or capture flag.

```powershell
python -B tools/dex/qualification_capture.py audioflix-persistence tools/smoke/audioflix_persistence_scheduler_smoke.js
python -B tools/dex/dex.py advisory-cell --repo . --key js/modules/features/audioflix/audioflix.state.persistence.js --analyzer-evidence
python -B tools/dex/dex.py analyzer-evidence --repo . --out <fresh-external-directory>
```

The wrapper replaces one ignored `data/runtime/smoke-results/dex-statements/<fixture>.json`
after a successful fixture with unchanged committed inputs. Unrelated edits are allowed.
It retains the last observation, so a later failure does not certify or erase an earlier
run. Dirty inputs run normally without publishing new observations. The smoke exit
code remains authoritative. Explicit external `EVEOS_DEX_CAPTURE_DIR` runs still
follow the separate qualification workflow and do not populate the local cache.

When asked for analyzer evidence, the CLI checks the capture digest, commit, tree,
draft ID, source blob and executed bytes, then maps only exact V8 ranges. Missing
or stale evidence leaves the profile UNKNOWN. `observedStatements` counts distinct
sites across matched fixtures. Unobserved sites remain unresolved. `receiptSha256`
pins the source captures. Use repeatable `--execution-receipt FILE SHA256` with
the export or profile commands to select explicit inputs instead of local results.
A local capture is advisory and cannot substitute for a verified qualification report.
Selected cell lookups also report bounded measures for the native first-party line
policy and supported tracked Markdown links/fragments, where applicable. Each
measure has its own denominator and evidence bounds; whole clauses remain UNKNOWN.
Duplicate review coverage is a lower bound for visible reviewed candidate peers,
not a redundancy or health percentage. Missing measures are not passes.
Run `python -B tools/dex/test_analyzer_evidence.py` with `DEX_TEST_PARSER` set for
the fixture contracts.

## Dead Code freshness

Use CPython 3.12 with Node 24 and the pinned Acorn file described above.

```sh
python -B tools/dex/dex.py freshness js/modules/features/scraper/storage/storage-manager.js --json
python -B tools/dex/dex.py freshness --folder tools/dex --worst 10
python -B tools/dex/dex.py freshness --summary --json
```

The scope is DEX direct-suite statement sites in committed first-party files at HEAD
or `--ref`. Repeat `--file` for an exact cohort across folders; duplicate and
missing paths fail rather than shrinking or double-counting the denominator.
Cohort totals cover the measured statement population, not whole-cell health.
`--summary` shows the statement denominator, useful/dead/unknown counts and how many
files had enumerated sites (legacy JSON cellsWithBounds), versus files with at
least one verified useful or dead site (cellsWithVerdicts). Inventory states
separately identify unsupported or unparsed files; MEASURED here means only
statement enumeration. Estimates are not verified health. Rejected local receipts retain their
legacy digest list and safe reason codes (rejectedReceiptReasons).
HISTORY_UNVERIFIED means continuity could not be shown, not proven source
change; CHANGED_INPUTS means the registered inputs changed in verified history.
Other validation failures remain unresolved, and none earns measurement credit. Observed execution
is reported separately and can overlap
these categories. Zero dead witnesses does not establish a healthy file.

To inspect a single written Python function, reuse the same measured file evidence:

```
python -B tools/dex/dex.py freshness --file tools/dex/analyzer_lanes.py --function lane_coverage --json
```

The optional `functionReading` reports original statement ordinals within that
unique undecorated function (or `Class.method`) and the same useful/dead/unknown
bounds. This lexical span includes nested source suites and does not prove
invocation or function-wide necessity. File totals remain unchanged. Other
languages and ambiguous definitions are unsupported for this view.
Folder matching is recursive at path
boundaries. Generated, excluded and nonregular entries are counted separately.
Unsupported, sensitive, unparsable and empty files stay UNKNOWN. These readings
do not measure lines, excluded declarations, every expression, or whole-file health.

For N measured sites, U verified useful sites and D directly unreachable sites,
the bounds are 100 U/N through 100 (N-D)/N. Evidence coverage is 100 (U+D)/N.
The JSON `exact` value stays null until all sites are resolved. A direct exit
in the same statement list supplies a dead-site witness. A conflicting runtime
observation reopens the site. Execution alone, missing hits, references and
potentially unused Python symbols provide no positive or negative credit.

A useful site needs an exact runtime hit and a reviewed behavioral contrast
from that same fixture. The reviewed controls run a passing isolated copy,
including Python when the exact fixture path and failed assertion are known,
then change one effect at a time. Only the specified assertion failure counts.
The review pins include the source, smoke and selected dependencies. A changed
input invalidates the association. Recheck the specific behavior before updating
a control. Matrix resize and AudioFlix persistence can retain local statement
evidence across unrelated commits. Freshness reopens the original commit and
checks every edge (up to 64) and exact registered input, including the fixture,
collector and dependency locks. A changed-then-restored input still requires
recapture. The report keeps the original capture commit and never claims a new
execution, a qualification pass, or whole-cell continuity. Unproven edits to a
bound implementation or contract require a fresh capture. Current coordinates
for these two reviewed contrasts come from unique code and assertion anchors,
not manually maintained line numbers.
A shared observations bundle is a same-commit lead, not the original receipt:
its alleged hits and effects do not count as measured execution or usefulness.
Export does not relabel carried evidence as a current capture.

When fixtures overlap, JSON keeps their individual receipts in effectWitnesses. A
stronger necessity proof remains the primary effect when another fixture only
proves contribution. A directly unreachable site with a runtime hit is listed as a
conflict; its witnesses remain inspectable but neither the report nor an exported
summary counts it as a verified effect.
The effects report distinguishes a verified behavioral contribution from a
statement whose omission breaks the tested behavior. The latter is necessity
for that bounded contract, not proof that all callers need the implementation.
JSON and summary output partition every measured site into verified useful, directly
unreachable, observed but unverified, unobserved unknown, or conflicting evidence.
These disjoint counts sum to the measured denominator; observed is not freshness.
Cell role context is separate: an explicit fallback owner in a retained duplicate
review keeps its historical contract and continuity state (changed/missing history
requires reassessment). A standalone entry point, written documentation invocation,
manual, template or compatibility prior can indicate a potential on-demand/dormant
role, not proof of use or need. Raw documentation mentions remain maintenance context;
written command/runner candidates are labeled separately, not positive usefulness.
Neither role nor estimate authorizes retirement.

Directly unreachable sites are a separate negative witness. A working
replacement, missing hit, failed control, or unused-looking statement alone
does not support a retirement or an exact freshness percentage.

Exact bands are FULLY_FRESH at 100%, MAINTAINABLE from 55% to below 100%,
NEEDS_ACTION from 50% to below 55%, RISK above 20% to below 50%, and
PRACTICALLY_DEAD at or below 20%. `--worst N` sorts by lowest upper bound,
omitting inconclusive 0–100% intervals and empty populations. Counts cover the
whole selection before limiting output. Inspect `--json` for source revisions,
fixture pins, statement ordinals, witnesses and conflicts. All results are
advisory. No score, retirement decision or registry write is issued.

### Focused execution capture

Use the exact names and entry paths from `qualification_observations.json`.
For a hot Node fixture, pass one registered source path after `--statement-points`
to restrict debugger pauses to that script. For example, use
`--statement-points js/modules/features/modular-state-sync/modular-state-sync.api.context.local.nexus.js`
for `gemini-deep-context`. Standard V8 range capture still covers all registered sources.
The collector verifies exact UTF-8 bytes, then translates a leading BOM to DEX offsets.

Keep `EVEOS_DEX_CAPTURE_DIR` unset for local observations. `--observe` uses
the registered collector, including CPython tracing or the fixture's Playwright
Chromium capture. Browser cases need the project's installed Playwright and
Chromium. `--statement-points` adds exact debugger positions for a Node case
using the pinned parser. This slower mode is for targeted follow-up when V8
ranges miss sites. It accepts only exact source bytes and locations.

```sh
python -B tools/dex/qualification_capture.py emergency-storage-fallback tools/smoke/emergency_storage_fallback_smoke.js --statement-points
python -B tools/dex/qualification_capture.py reader-recovery tools/smoke/world_book_reader_recovery_checks.py --observe
python -B tools/dex/qualification_capture.py dashboard-card-links tools/smoke/dashboard_datapack_card_link_resolver_smoke.js --observe
```

These modes require unchanged registered inputs. They replace only the named
fixture's local capture. The external qualification receipt path remains separate.
Use `freshness` or `advisory-cell --analyzer-evidence` against that checkout
and commit. Recollect after changing HEAD. A normal range-only run may observe
fewer sites than a focused point capture. Neither proves a negative.

## Freshness estimate and shared observations (advisory)
`dex.py freshness` keeps two readings per file. The proven reading (`exact`, `band`)
needs every statement site proven useful or dead and stays UNKNOWN otherwise. The
`estimate` is a probabilistic percentage labelled ESTIMATE: proven-useful sites weigh 1,
proven-dead 0, observed but unverified sites 0.9, and the rest take a file prior
(0.75 when tracked code or a registered test lane names the file, 0.2 when there
is no code/test-lane reference; mere documentation mentions provide context,
not an increase in the prior; an unreferenced copy-out template such as
`*.example.*` takes 0.6, and a runnable test no registered lane names takes 0.5, which flags
it as an investigation candidate rather than proving dead code; an unreferenced standalone
entry point or uniquely resolved written invocation under tools/ or scripts/, outside legacy/,
supports the existing manual-tool estimate of 0.55, as does any file in a
scripts/ folder and a test-folder runner such as run-all.mjs; a helper under helpers/, fixtures/ or
support/ is scored as code, not as a test; a file that only imports and re-exports (a
compatibility shim) is a compatibility alias at 0.6. Python classification uses the AST,
so multiline imports and literal export lists work without treating initialization calls
as aliases. This is a maintenance hint, not proof of side-effect-free imports; Python files lose part of it for top-level
definitions nothing names). `evidenceLevel` is STRONG, PARTIAL or THIN by the share
of sites resting on direct evidence. It is coverage, not a calibrated confidence. Weights live in `freshness_estimate.py` and are tuned against
proven readings: `calibration.meanAbsoluteError` reports the gap only when proven
file readings exist; `priorCalibration` separately compares the prior with resolved
sites. Both errors are null without their required evidence; neither automatically
changes the weights. `--lowest N` ranks the
lowest estimates. An estimate is a lead for review, never a retirement decision.

Smoke receipts stay in each checkout's ignored data folder. `--export-observations FILE`
writes a summary of current captures; `--observations FILE` displays it as
reported evidence on another machine at the same commit and blob revision.
Only the original capture can contribute measured hits or verified effects.

## Observed execution from ordinary checks
Wrap any existing check to keep what it ran as DEX evidence:

```bash
python -B tools/dex/dex.py observe -- npm run --silent smoke:audioflix-playback
python -B tools/dex/dex.py observe -- python -m unittest discover -s tools/dex -p "test_*.py"
```

It records Node (V8 coverage), Chromium pages opened through Playwright, and Python, maps what
ran onto statement sites, and merges it into `data/runtime/dex-observations/store.json`. The
check's own exit code is returned. Entries are keyed by blob, so they survive unrelated commits
and drop out when their file changes. An actual rerun may observe new sites in an unchanged
blob when another input changes; a carried pass does not collect new hits.
`freshness` reads them as **observed** only: execution is
never usefulness (that needs a verified effect) and never dead. Files with uncommitted edits are
not recorded. Identical bytes at multiple tracked paths are aggregate blob evidence,
not path-specific execution. Freshness reports unattributedBlobObservation without
adding those sites to an individual cell. Once known ambiguous, a blob stays
ambiguous even if one copy disappears; exact fixture receipts are unaffected.
The existing blob store remains readable; consumers of aggregate observations
must not promote ambiguous hits into path-specific usefulness.
V8 ranges are resolved within each independent script capture before their positive
intervals are unioned; an unexecuted branch in one run cannot mask that branch's actual
execution in another. CommonJS and ESM Playwright entry points share the same collector.
Node V8 coverage reports omit source text. The existing preload records exact
Inspector-bound script IDs per process and worker thread, so a VM filename alias
or a changed in-memory fixture cannot claim the tracked file's coverage. Captures
without that source witness remain unknown.
All browser targets, including the main page, must match the actual served bytes
against the exact tracked source path; a matching URL alone is insufficient.
Injected fixture scripts should use their exact source paths (not anonymous content or
basename aliases). Extension pages are attributable only to the explicitly loaded,
owned disposable qualification package, its matching worker identity, and byte-identical
registered source; mutated or unowned sources receive no credit. The same Chromium
target collector can observe dedicated workers and service workers belonging to an
owned disposable extension context. Worker scripts require exact served source
and positive measured ranges; short-lived or unattached targets remain unknown,
not inferred hits. Ordinary, batch and
imported observations share the existing store transaction lock so concurrent verified
writers cannot lose one another's evidence.

## Carried passes: rerun only what changed
By default, the smoke profile runner uses `dex observe --reuse -- npm run --silent <script>`
when its observer and Python are available. Fresh qualification
(`EVEOS_REQUIRE_FRESH_SMOKES=1`) observes without reuse; `DEX_OBSERVE=0`,
an already-observed parent (`DEX_OBSERVE_ROOT`), or an unavailable observer/Python
uses the plain npm command instead. The footprint (repository files executed or
read, npm script bodies, Node, Python and lockfile) lives in
`data/runtime/dex-observations/footprints.json`. An unchanged eligible pass carries
(`DEX_REUSED`); otherwise the script runs again (`DEX_RERUN`), with eligible unchanged
cases in supported suites still able to carry (`DEX_CASES`). `DEX_RERUN` summarizes
unchanged footprint share and changed inputs.
Runtime context includes EVEOS_/DEX_ settings and explicit service-port overrides named by
the canonical port registry, not a separate maintained list.
Browser environment settings with the existing PW_/PLAYWRIGHT_ prefixes
are bound by value hashes (unset and explicitly empty are distinct), in the
same suite and case context; old receipts without this context refresh once.
Any external browser attachment override, including localhost CDP/WS,
prevents reuse even when the endpoint is unchanged. Ordinary local browser
settings may still carry after fresh qualification if unchanged.
Actual executions bind the existing native Git/index/visible-source witness before and after.
Changed or unavailable source witnesses keep the check’s real exit code but retain no
new reusable pass, individual case results or source observations. Relevant Git-ignored
dependencies already in a check's footprint are also hashed before and after actual runs.
Newly discovered, changed or unavailable ignored inputs retain only a nonreusable
candidate footprint, which can support the next actual witnessed run. Confirmed absence of
an attempted ignored file read is a dependency state distinct from unreadable input:
stable absence may carry, while creation, deletion and unavailable evidence cannot.
Old footprints lacking either stability witness refresh on next use. Carried checks need no new witness;
excluded runtime/cache outputs remain excluded. Matching endpoints do not prove that
a transient edit was never reverted during execution.
Failures never carry. Carried passes never expire by age. `DEX_FULL=1` forces a
fresh observed run; only eligible, stable execution can publish reusable footprints.
Empty footprints never carry; observed outside network access forces reruns.
On Windows, use Python 3.12+ and configure the verified flow parser via git config eveos.dexFlowParser PATH.
The observer handles npm.cmd, file URLs with spaces, and exact Git LF/Windows CRLF source mapping.
For raw VM file reads, pass the exact absolute source filename to V8, not
a relative or basename-only label. Never reuse an original filename for
transformed or generated source: coordinates would not describe that file.
Case carry retains shared folder scans, Git listings and outside network dependencies conservatively.
Python suite-level imports are shared across cases even when a function in the module
is called by only one case; constants and aliases can be read without a function-entry
event. Class fixtures remain class-scoped. Proven case-local imports remain eligible
for individual-case carry. Cached imports are attributed at the actual import call.
Failed module lookups, including missing from-import package attributes, record existing
repository-local search directories (or a Git
listing when no local lookup location is available); these conservative listings may
rerun on unrelated new names. Incomplete attribution withholds
reuse. Older Python, mixed and unresolved-language whole passes refresh before reuse,
as do legacy Python cases; direct Node-only evidence is not explicitly purged.
This tracks observed imports, not arbitrary shared state across test classes.
The same named-live and observed-network nonreuse decisions apply to
whole checks and individual cases; a live check cannot indirectly carry cases.
Footprint writes use the existing shared OS lock across read, merge or
invalidation, and atomic replacement. Writers initialize only a confirmed absent cache;
unreadable, malformed or incompatible existing snapshots refuse publication
rather than erasing authoritative state. Execution itself holds no write lock.
An input witness also records the starting suite generation; a delayed pass
cannot overwrite newer evidence, and stale individual case publication is
refused after the suite generation advances. Failed or unsealed runs
conservatively invalidate current evidence. If authoritative invalidation
cannot be saved, an exceptional empty command-hash marker blocks suite and
case carry until a locked writer commits the invalidation and consumes that
specific marker. Concurrent markers are never removed by earlier cleanup.
Unreadable marker state withholds reuse. If both authoritative write and
marker creation fail, this process withholds affected reuse and reports that
fresh qualification is required after storage recovery; durable restart
safety cannot then be established. Existing generation-less receipts
refresh once; a removed or invalidated suite retains its generation tombstone.
The starting input witness retains only matching case rows, bound to exact
argv, so selecting carried cases and attributing their dependencies use the
same receipts even if another writer publishes case rows later. The verify
cache adapter also uses one prior row for its decision and report.
Empty carried-case dependency sets return immediately without loading the cache. A capture
containing only suite/setup observations also avoids a no-op case-cache write.

## Per-cell report (`dex cells`)
`python -B tools/dex/dex.py cells` writes `data/runtime/dex-cells/cells.csv`: one advisory row per
cell with the freshness estimate and band (from `freshness`), the share of its sites recorded
checks ran, a rough guarded share (ran x the area's catch rate from `dex useful` probe files in
`data/runtime/dex-useful/`, shrunk toward the overall rate) and duplicated lines (analyzer
evidence). It runs nothing new, and it rebuilds only when the commit, the observation store,
footprints or probe files change, so asking again is free and the report follows new test runs.
It also prints `DEX_DEXTERITY`: the plain mean of Life (freshness, site-weighted; referenced CSS,
JSON and HTML use the referenced prior), Probabilistic (line-weighted share not in exact
duplicate blocks or unused top-level definition candidates; a proxy, not a semantic redundancy
measurement) and Test Vitality (guarded share), always printed with its three parts. Columns `outdated` (compat alias
or legacy path) and `spread` (one block copied into two or more peers) are flags, not scores.
Estimates are advisory; hand-label agreement is in CALIBRATION.md; unknown is never dead;
unreferenced data files and other file types stay `UNSCORED`.
The JSON overlapEvidence and concise DEX_OVERLAP summary reuse the already computed
duplicate rows and the exact retained-review states from dex leads. Visible normalized
pairs, reviewed distinct contracts, and historical consolidation reviews stay separate;
semantic redundancy burden remains unknown and the existing score formula is unchanged.
Probe evidence reports local historical sampled kills/survivors and the existing Wilson
sample interval, not independent calibration or an interval for the Dexterity Score.
Without local behavioral probe evidence, Test Vitality and Dexterity are unmeasured.

Usefulness probes must run in a clean separate Git worktree at the same commit and
tree. Exact Git LF/Windows CRLF mapping is checked before mutation; the original
working bytes are restored. The runner reuses attributable observation hits and
deduplicates logical npm/npm.cmd routes. An unmutated check is established once
per invocation before testing its mutations; unbound legacy baseline booleans
are not current evidence. Timeout, text-pinned, regenerated, and inconclusive
probes are excluded, never treated as behavioral kills or survivors.

New probe rows bind commit/tree, Git blob, source witness, hashed local
environment, and the check-set hash. They remain historical advisory samples,
not portable qualification receipts. Resume only the same exact bound output;
keep legacy or mismatched outputs for report-only use (no parser or worktree
needed), and use a new output for current probes. Do not promote a cross-machine
sample to current health or qualification solely because its file was copied.
Documentation Vitality measures only checkable written references, not documentation accuracy.
Its denominator is printed as measured Markdown documents and checkable references;
checkout-local ignored runtime/output paths are excluded using Git's byte-exact NUL protocol.
A failed ignore lookup is an error rather than evidence of stale links.

## Checks no lane runs (Test Vitality for tests)
```bash
python -B tools/dex/dex.py lanes                       # global counts, then non-LANED checks
python -B tools/dex/dex.py lanes --results status.tsv --state UNLANED_FAILING
```
Lanes are the qualification manifest's gates, the profile runner's profiles and the Git hooks;
npm chains are walked with the manifest's own walker. Native profile lists must be
read successfully, including quoted profile names; a failed native profile or verify
gate-plan listing is not an empty lane.
A check whose exact written command already appears in another lane is
`LANED_INDIRECT`. A file reached with different or unverified arguments is
`FILE_REACHED_COMMAND_UNVERIFIED`; for example, ordinary Piano integration
does not establish the separate native invocation.
For umbrella npm scripts, `leafCoverage` uses the same manifest walker to
count exact written commands already present in lanes and list unmatched
child scripts and files. Even when every leaf is reached, a distinct wrapper
sequence is `LEAF_COMMANDS_REACHED_SEQUENCE_UNVERIFIED`, not a passing run.
Literal references from a runner or acceptance list are instead
`RUNNER_REFERENCE_UNVERIFIED`: they do not establish invocation.
Unlaned means no recognized lane, not that execution is impossible.
The qualified standalone `smoke:gemini-mocked-contracts` lane remains a DEEP
registration candidate: changing the shared profile runner invalidates protected
Event Bus producer provenance. Keep the accepted runner unchanged until that
boundary is independently resolved; do not repin historical evidence.
`UNLANED_FAILING` and `UNLANED_PASSING` report supplied standalone outcomes;
`UNLANED_UNRUN` means no standalone result was supplied. `--state` filters the
listed rows (including explicitly requested LANED rows); counts and check totals
remain for the full population.
`--results` takes `script<TAB>exit code` rows from standalone runs. Leads, not verdicts: retiring
a check needs its own review and the owner's approval.

## Living identity
`python -B tools/dex/dex.py identity` derives every cell's ID from Git, so nothing is stored or
reserved: the ID is uuid5 of the birth commit and path, edits and exact renames keep it, and a
deleted cell leaves a tombstone for 90 days. Renames with edits are listed as suggestions; a
person confirms one by adding it to `lineage_decisions.json`, the only identity file kept in the
repository. `--out FILE` writes a draft ledger (never issued) that awareness and
interconnectivity read, so relationships keep their IDs when files move. Git keeps the history.
IDs follow the first-parent history: a file moved on a branch keeps its ID through the merge, and a
file born on a branch takes the merge commit as its birth.

## Change impact by draft cell ID

Run `python -B tools/dex/dex.py impact --paths js/example.js` before editing, or
`python -B tools/dex/dex.py impact --range HEAD~1..HEAD --json` to compare
committed endpoints. Paths are Git-root-relative. Use `--ref COMMIT --paths PATH`
to preview the snapshot selected by historical `leads` or `find`. Path previews default
to committed HEAD and ignore unstaged content. A range already selects both endpoints;
do not combine it with `--ref`. Range queries retain previous paths
and dependencies for deletions and moves. Renames follow the existing identity
rules, including reviewed continuity decisions.

The result separates changed cells, observed direct relationships, broader
reassessment candidates, and context review. The existing affected-test selector
uses changed paths for `directGates`, and changed paths plus candidate dependents for
the graph-expanded advisory `gates`. The expanded selection is not the native change plan.
The text preview shows the gate selections first and bounds review details; JSON retains
the full candidate set. Neither plan is a test run. Gate selection uses the running tool's qualification rules, not
historical executable code. Separately, `testDiscovery` suggests exact test paths for the requested
sources at the current endpoint. It distinguishes retained behavioral reviews (including their
input continuity), registered fixture scopes and static candidates. Impact
can also expose the historical test for a named review dependency. An explicit npm registration
makes a test runnable through that lane, not verified for the requested behavior.
When the requested path is a test itself, its direct npm registration is reported
as "WRITTEN_TEST_SUBJECT_REGISTRATION" even without a separate source-test edge.
This is a written lane hint and does not change native gate selection.
`registeredTestReferences` lists other registered tests that mention or import a test lead;
the reference neither registers that lead directly nor proves a runner invokes it.
Impact also lists `documentedTestReferences` for exact documentation links to those
tests, separately from registered lanes. They are navigation hints only, not execution proof.
The bounded text preview reports omitted references and additional registered lanes;
use `--json` for every individual written reference.
`testRunnerReferences` separately lists literal references from non-test files
to changed or impacted tests. These may be registration or selection records;
they are not transitive code dependencies or extra affected gate inputs.
Actual imports and explicitly changed runner paths remain eligible. The
source-only `advisory-cell` recheck uses the same transitive dependency
boundaries; direct source mentions and native evidence invalidation are unchanged.
Use `impact` to inspect the separate written runner references.
Source-only advisory-cell, find-capability and leads expose the same references
in candidateTests, prioritizing runnable or referenced leads over unregistered ones. Literal
capture-wrapper registrations use the existing fixture name and entry checks. A browser smoke
may load the entire application; tests are not linked just because they use the same page.
An exact browser factory call can point through one intermediate file registered by the
same script loader. JSON names that file in the via field; the link is only a static candidate.
A unique registered named global function exported by a matching declaration and alias can
also link to an exact test object-property reference, as a static candidate only.
With no specific relationship the result stays UNKNOWN. For removed source paths (including old
paths in a move), range queries also report `priorTestDiscovery` at the base revision. Its test
paths and npm registrations describe that snapshot only, not what can run at the head.
Neither set of test leads changes the selected gates.
Impact also reports a direct lexical facade-member call when one explicitly initialized namespace has a unique written member definition, a guarded `this.member()` call at the direct method-body indentation, and the two files are registered by the same page/manifest. Nested receivers, unrelated namespaces, competing definitions and unregistered callers do not establish that edge. This is a review lead, not a shared assessment, runtime observation or transitive invalidation.
Impact follows written script loads and candidate code references,
but not path mentions in documentation or DEX bookkeeping. Reaching a shared
page or manifest through one script does not make every page consumer affected.
Bounded Gemini-style script-list loaders also provide
`browser-script-list-candidate` edges: a literal directory and versioned
template entries must feed a written script element's src and attached
fragment. The configurable deployment root is a candidate convention, not
runtime initialization or behavioral proof. These declaration-only edges
do not add native qualification gates.
A literal Python os.path.join of an imported project-root helper and tracked
JavaScript path produces a direct python-rooted-script-path-candidate lead.
Path assembly does not prove execution, transitive dependency or new gates.
Initial literal service-worker importScripts calls, optionally inside the
recognized typeof importScripts guard, provide worker-import-script-candidate
edges to tracked sibling-relative scripts. Later dynamic calls and runtime
execution remain unproven; this does not expand mandatory gates.
The advisory relationship graph also exposes written HTML stylesheet links,
CSS asset/import paths (including `@import url(...)`), and recognized literal
stylesheet catalogs. Inert HTML links, unresolved base URLs and CSS comments
do not establish routes. These are declaration candidates, not runtime CSS
application, whole-file vitality or new native required gates.
Direct reads of a uniquely declared EveOS browser namespace on the same page
are candidate dependents of its edited owner, not transitive invalidations.
Graph coverage is unproven; absent links do not prove isolation.

## Find an existing capability

From a Git checkout with Python 3.12, run `python -B tools/dex/dex.py find "WatchFusion runtime URL" --json`.
Use `--ref COMMIT` to follow a historical `leads` result without switching branches or reading uncommitted source.
The same snapshot feeds text, parsed operation and `--like` searches; `--record` is for current work.
Check the commit, file roles and declaration lines before reusing code. The direct name lookup
reads the same commit as the graph, searches up to 16 matching lines per file and returns
declarations without their bodies. Tests, documentation and incidental context are supporting
leads for implementation queries. Explicit test or smoke queries prioritize tests.
Reusable fixture helpers are implementation candidates in the underlying capability
search based on the existing helper path/name heuristic or multiple distinct
written test-module imports. The find summary labels their existing test category
as test-support-candidate: related for product-capability queries, reusable for
explicit test intent when the match supports it. This is not a change to
provisional classification, proof of execution, or exclusion from independent testing. Explicit subsystem hints break ties among
equally complete candidates; stronger matches in other contexts remain visible.
A reuse suggestion still needs a contract check. Filename, protocol-tag or
other lexical-only matches remain visible as related candidates rather than
reuse recommendations when no written implementation, callable, command or
operation supports the match.
Record the decision with `find "WatchFusion runtime URL" --record extend --path FILE`.

### Compare written operations

Set `eveos.dexFlowParser` in local Git config or pass `--flow-parser PATH` for these modes.
They require Node and the same verified Acorn 8.15.0 as the JS sensor. Tests use `DEX_TEST_PARSER`.
Run from the repository root with Python 3.12.

~~~sh
python -B tools/dex/dex.py find "AudioFlix read JSON localStorage" --semantic --json
python -B tools/dex/dex.py find --like js/modules/features/audioflix/audioflix.audio.url.js --limit 5
~~~

The first query adds parsed operations to normal capability ranking. The second compares a
committed file to other files in its population, isolating test candidates. Look at both
source positions and revisions. Each pair shows one representative per operation, preferring
matching literal key hashes. `--limit` bounds files and the examples per file. A missing peer
yields UNKNOWN unless a separate written overlap lead is found. For source and test cells
with no operation or ownership leads, the existing duplicate analyzer and retained reviews
provide a bounded "writtenOverlap" fallback. These are exact normalized windows, not semantic
equivalence; retained distinct contracts stay separate, and --unlinked filters direct dependency
links. Operation peer counts remain unchanged. Discovery uses the existing source budget and at most 128 sites per parsed
script. `operationCoverage` distinguishes parsed inputs, unavailable parses and omitted sites.

- Single-expression returns preserve parameter positions, member names, operand order, literals
  and free names. The comparison accepts 1–8 simple parameters and expressions of 6–96 nodes.
- Nested Math.min and Math.max calls with ordered constant bounds show common numeric ranges.
  At `762b06cc`, AudioFlix `audioflix.audio.js` line 401 and `audioflix.audio.url.js` line 326
  both clamp volume to [0, 1]. The input `"bad"` gives zero in the former and NaN in the latter.
- Direct browser storage calls distinguish local and session scope, JSON reads and JSON writes.
  A shared operation can serve entirely different state. Dynamic keys cannot prove common state.

These are static candidates. Receivers may be shadowed, fallback and side effects may differ,
and the search cannot verify behavioral equivalence, ownership, extraction safety or freshness.
For focused checks use `python -B -m unittest discover -s tools/dex -p test_find*.py -q`.

### Check for replacement and competing writers

The same `find --like PATH` report includes two review lists.

- supersessionScope identifies recognized annotated guarded routes only.
  Zero matches means the supported recognition pattern did not match; it does
  not establish absence of deprecated, superseded or compatible wrappers.
- `supersession` requires a parsed, target-specific deprecation marker followed by a
  guarded call forwarding the parameters to one matching top-level definition in the scanned
  production sources. Review fallback behavior and callers before changing either file.
  For example, inspect `js/modules/features/scraper/discovery/system/discovery.js`.
- `sharedWriters` groups browser storage setters and removers by storage family and literal
  key digest, including different operations on the same key. Each group shows the origin
  plus up to `--limit` other writers. Tests, readers and unresolved keys do not establish
  competing writers. Inspect `js/modules/core/search-monitor-boot.js` as an example.

The counts cover the scanned inputs only. Omitted sites or symbols can hide alternatives.
These lists do not authorize removal or establish exclusive responsibility.

For `freshness --json` the estimate excludes conflicting execution hits from direct credit.
`estimate.priorCalibration` reports the mean absolute error in percentage points between the
reference-based prior and resolved statement labels, weighted by site. The value is null
without resolved sites. These sites can be highly selective. The older `calibration` field
checks agreement after incorporating those labels and cannot measure predictive accuracy.

Shared observation files are advisory inputs from trusted runs. The importer checks that
statement ordinals are distinct positive integers and every imported effect has a matching
hit in that same file's bundle entry. Invalid evidence fails before merging into local results.
A matching revision does not authenticate the producer.

### Review a guarded adapter or shared writer

In the same `--like` report, each route separates written calls and references from tests,
dynamic member access and exported namespaces. The consumer count is a count of sites.
The scan retains up to 2,048 member references per script. Check `operationCoverage`
for unavailable parses and omissions. Aliases, computed keys, inline HTML and external
callers can escape the scan. A guard or a missing direct call cannot justify retirement.
Declared data moves are a separate Outdated Code candidate list: a parsed
inline moved-to annotation on a written empty member collection. Existing
namespace references provide bounded target contexts, not a verified target
declaration. Missing or multiple contexts remain unresolved. Callable
supersession counts, freshness and retirement eligibility are unchanged.

For `discovery/system/discovery.js` the public Discovery methods remain compatibility
candidates. The rendering wrappers warn when DiscoveryUI is unavailable. Highlighting
returns its first argument or an empty string. With DiscoveryUI present, the facade
still delegates to separate DUI components.

For `js/modules/core/search-monitor-boot.js`, width controls use a guarded call to the
other writer's exported binder followed by a return before installing local click handlers.
The details handler stops propagation before writing. Isolated Chromium checks at
`adacb298` exercised each controller alone and both loading orders. With both present,
one click produced one write, from boot for width and from the loading indicator for details.
These observations are scoped to those controller combinations. The parser reports guards
and different flag encodings as review leads. Event registration order and authority
require runtime evidence.

### Overlap outside a dependency chain

~~~sh
python -B tools/dex/dex.py find --like server_modules/audioflix_spotify_browser_utils.py --unlinked --limit 100 --json
~~~

The filter applies to operation peers before ranking limits. It checks direct candidate
edges in both directions, including DEX impact's written HTML and manifest loads.
Ownership review remains separate. Entry contexts follow the existing interconnectivity
graph. A missing edge does not establish isolation. Computed loads, unsupported paths
and external callers can be invisible, and shared entry points do not prove co-execution.

The existing Python AST and JavaScript parser recognize ordered, finite numeric clamp bounds.
Zero-based parameter slots include direct operands and possible preceding simple Python
conversions. They are lexical leads, not full control-flow analysis. The effect field
describes the immediate use of the result. For example, Spotify's helper at line 18 returns
a value while the Instagram adapter at line 185 writes to a media property. For the input
`"bad"` their expressions yield a fallback of one and NaN respectively, before the setter.

### Assess a capture cohort

1. Use the committed snapshot and run impact on the processor. Check the declared
   HTML and manifest loads separately from code that actually reads the source.
   For AudioFlix, both EveOS and the standalone Spotify engine load the processor;
   the latter uses a relative path. A shared entry page does not prove co-execution.
2. Compare the candidate list with exact source references. Keep a positive control
   (the relative Spotify load) and negative controls (notes, inert tags, and paths
   outside the checkout). Fix a missed relationship in the existing analyzer,
   rather than manually registering a path.
3. Run the smallest applicable existing behavior check. The provider capture
   resilience smoke checks isolated capture-control behavior; it does not prove
   audio-thread PCM correctness. The browser worklet smoke owns the protocol and
   emitted-block checks. Keep source references, runtime observations, and
   assertion-proven effects separate. Missing observations are unknown.

### Find the next investigation

Run `python -B tools/dex/dex.py leads` for a short list drawn from the existing duplicate, test-runner and Python-symbol analyzers. Narrow it with `--prefix <path>` or `--kind duplicate-overlap|test-lane-gap|python-symbol`. A `--kind` filter skips unrelated analyzers without narrowing the relevant cross-file evidence. Use `--json` for candidate consumers, test references, bound review context and omitted counts. This reads the exact committed snapshot (use `--ref` to change it), never uncommitted files. A supplied prefix must identify a tracked file or directory in that snapshot; a missing path is not an empty assessment.

Changed review inputs come first, then unverified review continuity, overlap candidates, and unresolved test-lane and symbol leads. Unverified continuity does not establish that a review input changed. Retained duplicate reviews check up to 512 uninterrupted, single-parent commits for changes to bound paths; endpoint equality alone is insufficient. A merge, missing history, or an exceeded limit leaves continuity unknown. The native qualification reuse window is unchanged. Within each group the number of distinct direct source consumer candidates is an impact hint, not a severity or confidence score. A compatible, previously reviewed fallback appears separately, not as work to redo. Overlap is not equivalence; a missing recognized lane does not prove a test is unused; missing symbol references do not rule out dynamic or external use. A Python symbol lead may name a declared local delegate and existing owner. This is a source relationship, not proof of equivalent behavior or safe retirement. A short wrapper can also report a written call to a definition in its own file; that does not mean it returns the same result. An explicit compatibility declaration in a Python symbol's docstring is shown as a separate hint, not proof that any caller still uses it. The shortlist lists fixtures from the prior review before other test leads. The remaining test preview interleaves each source’s registered-first candidates without duplicating shared tests. In JSON, `testEvidence` distinguishes prior reviews, static references and candidate test files. In cell lookup, bounded test lists keep a directly registered candidate first and reserve one written registered-runner reference when otherwise hidden by the preview. All candidates remain in the count; a runner reference is not proof of invocation. Script registration does not prove coverage or execution. If no direct test lead appears, use [change impact](#change-impact-by-draft-cell-id) on the candidate paths to find affected lanes, then inspect the tests for the contract you want to check. The shortlist does not run tests, assign health scores, or change source. The overlap summary also lists pending historical consolidation reviews separately from current overlap leads, with their prior fixture paths, contracts and known changed or missing bound paths. Its preview obeys `--limit`; unavailable continuity calls for checking history, not automatically rerunning tests.
`overlapSummary` separates current visible same-category first-party overlap pairs by
review state from historical consolidation contexts, scoped by the same prefix.
A historical consolidation may have no remaining candidate pair; changed or
unavailable review inputs remain unresolved. Neither count is a redundancy score.

For Python duplicate pairs, `writtenPythonFunctions` compares uniquely named
top-level definitions using their parsed ASTs, including line locations.
Identical written ASTs can still bind different globals; different ASTs can
still fulfill one contract. Identical short wrappers also flag uniquely named,
unshadowed same-file callees with different written definitions where recognized. Both are investigation hints, never equivalence,
redundancy or safe-removal verdicts.

### Follow a historical lead end to end

The two Bulk Move destination renderers were still separate at `25706aac`.
Use that same committed snapshot for each read-only step:

~~~sh
python -B tools/dex/dex.py leads --ref 25706aac --kind duplicate-overlap --prefix js/modules/ui/bulk-toolbar.modals.category.js
python -B tools/dex/dex.py find --ref 25706aac --no-log "bulk move destination"
python -B tools/dex/dex.py impact --ref 25706aac --paths js/modules/ui/bulk-toolbar.modals.category.js js/modules/ui/bulk-toolbar.modals.workspace.js
~~~

The historical lead and search identify both renderers; the impact preview traces
their consumers at that commit. It uses current gate rules without running them.
To look up the retained consolidation test, run the same path preview at HEAD
without `--ref` and inspect `testDiscovery`. The older snapshot does not have the later
review. Keep the written overlap, historical behavior review and fresh test
execution separate.

### Verify a duplicate candidate against its consumers

An exact normalized-window match is a review lead, not evidence that a cell is
redundant. Compare the matching helper separately from each caller's contract.
For folder hatches, the [existing browser smoke](../smoke/nested_folder_hatch_browser_smoke.js)
checks the same bookmark preview at the root and after entering a folder, including
a valid cover, a rejected cover with a favicon fallback, and literal title text.
That supports sharing the visual helper, not merging navigation.

A failure-path consumer can make similar implementations legitimately distinct.
The [Constellation projection smoke](../smoke/constellation_nexus_projection_smoke.js)
forces the projection loader to reject. The raw graph must still render the selected
folder and its nested bookmark without admitting the outside root bookmark.
Retain the fallback for that verified contract; do not count the remaining duplicate
candidate as confirmed dead, or this targeted test as a whole-cell score.

For a contrasting retirement, the old Piano focus-pulse route was removed in
`11af334e`. Its [archived rationale](https://github.com/driftai/EveOS/commit/11af334e4ce75b3fa944f83e11e59fc12365f670)
points to the playback router's foreground and virtual-target implementations.
The test named `test_virtual_target_replaces_focus_pulse_option` checks the
replacement option, not the old keyboard implementation. `impact --ref 0627ba5b
--paths tools/Piano-Auto-Player/app/focus_pulse.py` leaves test discovery unknown:
the name alone is not a link. Use `identity --path` to find the draft tombstone
and its last blob; the tombstone establishes removal, not why it was safe.
Keep that decision in Git history instead of re-creating an active registry.

### Check that a smoke detects its intended failure

In the [bookmark icon smoke](../smoke/favicon_bookmark_smoke.js), fallback metadata
survived removal of the error handler, so checking markup alone missed a broken
Unidex icon. Render a locally broken custom image, dispatch its error, and check
the transition to the exact domain favicon. The strengthened smoke detects an
independently disabled handler in either Unidex or Focused view. This establishes
sensitivity to those failures, not general favicon coverage.

### Reuse bounded browser observations

The normal fixtures can use the existing local observation receipt path without
adding a required gate. Run from a clean committed snapshot:

~~~sh
python -B tools/dex/qualification_capture.py matrix-workshop-canvas tools/smoke/matrix_workshop_launcher_browser_smoke.js --observe
python -B tools/dex/dex.py freshness --file tools/workshop/matrix-workshop.runtime.resize.js --json
~~~

Matrix records which registered scripts executed during standalone canvas setup
and resize at 1.5x. The resize fixture checks backing scale, a known pixel in
the overlapping rain buffer, and the first three existing rain heads and their
characters. Exact statement points supplement coarse function and branch hits.
DEX only credits the restore call when that call executes and removing its
drawing effect fails the exact pixel assertion in a separate browser run. A passing fixture establishes these bounded contracts, not a
whole-cell freshness score. The existing browser collector sees no statement ranges
inside AudioFlix's embedded worklet, so that fixture stays a real downmix
assertion, not a statement receipt. Assertion sensitivity, observed statement
execution, and evidence of necessity are separate. Do not count execution
hits as useful or untested statements as dead. Receipts stay outside commits.

### Calibrate recovery statements

~~~sh
python -B tools/dex/qualification_capture.py audioflix-state-recovery tools/smoke/audioflix_state_recovery_smoke.js --statement-points
python -B tools/dex/dex.py freshness --file js/modules/features/audioflix/audioflix.state.recovery.js --json
~~~

Use the verified parser and an unchanged checkout. The maintained recovery smoke exercises
an in-memory store. Six separate changes in isolated copies target quarantine, damaged reads,
explicit clears and write failures. Credit requires both an observed statement and a failure
at the reviewed assertion. Changed inputs invalidate the control. The number of resolved
sites measures coverage. The estimated percentage is a heuristic, and neither field supplies
a calibrated probability. Runtime logs remain private to the checkout.

The persistence scheduler uses the same pattern: disabling cancellation of the
old core timer breaks the idle-deadline assertion. Capture the existing smoke
with `--statement-points` and read freshness for `audioflix.state.persistence.js`.
Neither this test nor the Matrix test gives credit to neighboring statements.

### Diagnose a Node smoke before registering observation

The AudioFlix group-terminal smoke at `903e200d` already fails if a retired
restart seeks newer playback. Its direct Node entry uses top-level `await`,
which the current recorder's CommonJS loader cannot start. A disposable
async import let the smoke finish, but the VM's basename-only script name
produced no mapped sites. Using the repository-relative VM name in the
diagnostic mapped 46 of 71 sites, including the new guard. Removing the guard
failed the expected assertion under observation and produced no observation
file. These are diagnostic results, not a registered receipt, a freshness
score, or a reason to invalidate unrelated receipts.
