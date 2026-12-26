# DEX-4D — Clause evidence reconciliation

**Complexity through cooperation, not accumulation.**

This is a snapshot-scoped read-only evidence merger for DEX-4A, 4B, 4C. It independently reconstructs exact-object and AST clone groups, checks identities, revision/mode/category, evidence chains and the measured numerators/denominators. It keeps source and test populations separate. It exports only existing metadata, hashes, candidate groups and review queues, no source text.

The structural observation is a percentage of eligible definitions with cross-cell exact AST matches, not the percentage of a whole file that is redundant. Exact-object peers also merit review. More than 55% observed overlap enters priority review; lower positive overlap enters ordinary review. No match is not evidence of no redundancy. No eligible definitions is not a zero score. All actual clause scores remain null; there is no automatic retirement, qualification or authorization to edit. Review must establish responsibility, consumers, execution context, intentional independence, and validated replacement before calling code redundant or obsolete. The current evidence fingerprints are bound to the complete snapshot and analyzer; selective invalidation and confirmed unit-level adjudication remain future work.

Run `python -B tools/dex/test_clause_evidence.py` for deterministic fixture tests. Run `python -B tools/dex/clause_evidence.py --observations PATH --python-receipt PATH --js-receipt PATH --out NEW_EXTERNAL_DIRECTORY` to reconcile the three evidence bundles. The installer pins all three receipt hashes, exact baseline and previous DEX payload. This candidate is additive and not yet registered with the production qualification pipeline.

## Implementation References
- `tools/dex/clause_evidence.py`
- `tools/dex/clause_bounds.py`
- `tools/dex/test_clause_evidence.py`
