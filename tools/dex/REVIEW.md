# DEX-4E: Revision-bound clone review

**Complexity through cooperation, not accumulation.**

Reuses the DEX-4D clause reconciler rather than a second similarity engine. Reconstructs all exact-object and AST groups, attaches member paths, Git revisions, definition ordinals, line spans and existing per-cell evidence. Orders groups touching priority cells first, without counting duplicate memberships as new cells.

Review claims are bound to the entire packet and all member revisions. A claim is a human/agent triage assertion, not independent proof. Allowed dispositions are `EXTRACTION_CANDIDATE`, `CONTEXT_SENSITIVE`, and `NEEDS_CONSUMER_REVIEW`. Missing peers, stale packets, duplicate claims and proposed scores are rejected. Claims cannot authorize retirement, mark any clause passed or issue a health score. A changed packet requires re-review; this version does not provide cross-snapshot incremental reuse.

`reviewCoveragePercent` counts triaged candidate groups only, not semantic coverage, freshness or actual redundancy. No candidate groups means null, not 100% healthy. All records remain NOT_QUALIFIED. Source and test partitions remain separate. The initial snapshot-specific seed lives in the delivery/evidence bundle, not tracked code. Review artifacts contain paths, hashes, line ranges and short review rationales, not raw source bodies.

Run: `python -B tools/dex/review_workbench.py --prior <4D receipt> --python-receipt <4B receipt> --js-receipt <4C receipt> --reviews <optional JSON claims> --out <new external folder>`.

Next: establish verified consumer, runtime/boot-order, contract and regression evidence; qualify a minimal remediation pilot and implement clause-specific score bounds with explicit unknown units. Do not infer dead code from a missing graph edge. No application runtime or publication hooks are changed by this lane.

## Implementation References
- `tools/dex/review_pack.py`
- `tools/dex/review_workbench.py`
- `tools/dex/test_review_pack.py`
