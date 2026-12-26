# DEX-3 Cellular Awareness (candidate)

Complexity through cooperation, not accumulation. A cell's usefulness depends on its relationships to the organism. This milestone attaches candidate evidence to all draft identities without issuing IDs or assigning health scores.

- `awareness.py` reads only a pinned Git snapshot, matches each object/path/mode to the draft ledger and profiles, and emits a bounded graph and summary. It does not read live user data or execute analyzed source. Excluded, sensitive-looking, nonregular, large and nontext entries retain identities but are metadata-only. No source snippets or unresolved literal values are exported. Output belongs in external diagnostics, not Git.
- `relationships.py` proposes typed references from Python AST imports, JavaScript lexical imports, literal paths and documentation links. The JS analyzer is deliberately incomplete; even parsed imports are not execution proof. Name hashes and exact blob groups propose overlap, not behavioral equivalence; singleton groups support future comparisons. Dynamic dependencies, build mappings, shared state ownership, runtime traces, and existing qualification sensors need later adapters. No edge or missing edge proves deadness.
- Derived ancestry is draft lineage, not an executable dependency. The graph pins each declared parent's exact ledger record, including retired parents. A changed parent record or declared set selects the child and visible lineage peers for candidate review only. Endpoints do not prove the full sequence of replay events; neither unchanged ancestry nor an unselected peer renews historical qualification.
- `invalidation.py --old GRAPH --new GRAPH` compares two independently built graphs. It selects changed identities, edges, groups, reverse reachable consumers, relevant test/doc evidence and overlap peers; reports affected subsystems for further discovery. It does not change scores, confer freshness or authorize publication. Conservative content changes trigger review even for formatting. Graph producer or identity-policy changes mark every graph cell for reassessment. Edits to the comparator alone are tracked as ordinary cell and dependency changes; neither path transfers qualification. Completeness remains unproven; no detected change is not a health pass.
- For intervening linear lifecycle changes, pass the exact external draft ledgers as `--old` and `--new`, with `--repo REPO --old-pin SHA256 --new-pin SHA256` and one ordered `--step DIRECTORY SUMMARY_SHA256` per native advance packet. The existing verifier recomputes every edge and refuses incomplete, substituted or merge routes. The result pins each verified step's event bytes and retains event identities in step order, even for cells absent at both endpoints. It flags affected visible descendants for reassessment when endpoint blobs match. This is advisory within the verified linear range, not proof about merge history or authority to carry prior qualification.
- Use `--allow-bounded-merge` and identify a merge step as `--step REPLAY_PLAN PLAN_SHA256` only for a merge already supported by the existing replay-plan owner. Both parent histories must verify within its existing bounds. Branch events are labeled with their enclosing merge and side tip. No result is returned for incomplete proof, and no qualification is carried.
- To reassess an existing top-level merge packet with bounded nested branch evidence, use `--repo REPO --old BASE --old-pin SHA256 --merge-packet DIRECTORY SUMMARY_SHA256 --left LEDGER SHA256 --right LEDGER SHA256` and the original ordered `--branch-step SIDE PACKET_OR_PLAN SHA256` arguments on both sides. This reuses the native merge owner and preserves outer/inner scopes and reconciliation attribution without permitting deeper proof shapes. For a packet using the existing legacy route on one side, `--allow-partial-history` reports that side as endpoint-only; it does not certify missing history.
- For a scorecard with `--prior-ledger`, repeat `--prior-replay-step DIRECTORY SUMMARY_SHA256` in native linear order to use verified lifecycle history for advisory candidate reasons. The scorecard reuses its own exact graphs and does not ingest external impact reports. Whole-clause results, independent review and admission remain separate.
- For an existing merge use `--prior-merge-packet DIRECTORY SUMMARY_SHA256`, `--prior-left LEDGER SHA256`, `--prior-right LEDGER SHA256` and repeat `--prior-branch-step SIDE PACKET_OR_PLAN SHA256` instead of linear steps. Its output must match the scorecard tip ledger exactly. `--prior-allow-partial-history` retains the explicit endpoint-only coverage label for a qualifying legacy side. Exact presence events from the verified side can recommend reassessment; the endpoint-only side and final merge marker supply no additional history or restoration authority.
- `test_awareness.py` uses synthetic Git fixtures and small graphs. Run via `python -B tools/dex/test_awareness.py` from repo root. No root smoke entry or hook changed until integration is explicitly qualified. Candidate source remains untracked pending publication work.

Next: improve graph precision with existing runtime asset graph, smoke registry and qualification manifest; build exact staged/committed snapshot transitions (including DEX's own cells), durable issuance, calibrated assessment-specific dependency fingerprints and conservative fallback; only then qualify mandatory admission. No cleanup or retirement authorized by these findings.


To audit an evolved committed tree, pass its existing draft lineage ledger to
`python -B tools/dex/awareness.py --repo . --ref <commit> --ledger <draft.json> --out <new-dir>`.
Omit `--profiles` to derive provisional classifications from the exact active
ledger entries. The scanner checks all path, mode and blob identities and
preserves the IDs it receives. Supply reviewed profiles explicitly when
available. Computed JavaScript module specifiers and Python import calls
are flagged as unresolved relationship candidates. Both sensors are
conservative and do not establish capability, reachability or removal authority.


Literal browser storage writers/readers and custom event emitters/listeners
now contribute typed candidate edges. The graph aggregates by hashed
literals and keeps computed keys and over-budget fanout explicit. These
edges expand candidate invalidation. They do not establish same-origin
execution, event delivery or shared state ownership on their own.

## Implementation References
- `tools/dex/awareness.py`
- `tools/dex/test_awareness.py`
- `tools/dex/cell_registry.py`
