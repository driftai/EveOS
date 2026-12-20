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
Run `python -B tools/dex/test_analyzer_evidence.py` for the fixture contracts.
