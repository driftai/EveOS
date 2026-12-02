# DEX-2 — draft identity ledger

Additive candidate. Genesis IDs are preserved exactly, not yet issued. The portable ledger is a single canonical JSON evidence artifact, not an enormous tracked database. Profiles are JSONL evidence for future indexed import. The baseline inventory is the published Git tree, not the seven untracked DEX-1 files or these five new DEX-2 files; all must be captured in staged-snapshot admission before publication.

`python -B tools/dex/ledger_genesis.py --repo . --ref HEAD --registry <genesis registry.sqlite3> --out <new evidence dir>` checks snapshot metadata and recomputes every provisional ID. Taxonomy refinements are coarse; they are not health assessment or proof of semantic classification. Security-looking entries are metadata only. Exact duplicate shims are not deletion candidates without reachability evidence.

`python -B tools/dex/test_ledger.py` exercises the draft transition contract. Same-path same-mode revisions preserve identity, copies are births, moves and restorations require explicit mapping and identical content/mode. Explicit source ancestry can be recorded on a newly born cell with `derived_from` using active IDs from the prior ledger. Parent IDs survive later revisions, moves and restoration. Unknown parents, duplicate parents and cycles are rejected. Modified moves, mode changes, branch reconciliation, staged admission and durable authority remain open. The planner is pure and cannot issue or persist transitions. Before enabling transitions in real workflows, independently verify ancestry, mapping authorization, prior ledger integrity and concurrent updates. Retired IDs remain reserved; restoring exact contents with explicit approval can revive the same identity. An unrelated reappearance receives a new ID.

No hooks, runtime, application files, or existing DEX files changed. No commits or pushes until actual staged coverage and qualification integration. Follow the existing 440-line growth and 450-line hard cap. Do not delete on an analyzer score. Complexity through cooperation, not accumulation.


For branches sharing a verified draft, `dex.py reconcile-ledgers` checks the
exact three ledgers against Git, verifies the single merge base and both
parents of the candidate merge, and preserves recorded IDs for compatible
changes. A competing revision, colliding birth, missing reserved ID, changed
ancestry or novel object in the merger requires explicit review. The output
is external draft evidence. There is no automatic issuance.
