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
