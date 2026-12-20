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
Run `python -B tools/dex/test_analyzer_evidence.py` with `DEX_TEST_PARSER` set for
the fixture contracts.
