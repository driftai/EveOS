# DEX-4B: structural measurement

**Complexity through cooperation, not accumulation.**

This additive read-only engineering sensor gives each observed cell an explicit measurement or non-measurement state. It does not qualify or retire cells. It compares exact Git object identities for eligible nonempty regular code and test files, separately by source/test partition. It additionally measures cross-file exact Python AST overlap among top-level function/class definitions containing at least 30 AST nodes. A class is one unit; nested methods are not counted twice. Comments and layout are ignored by the parser; identifiers, literals and syntax remain in the fingerprint. It is not a renamed-clone or semantic-equivalence detector.

The structural overlap percentage is matched eligible definitions / eligible definitions in that file, multiplied by 100. A peer is required in a different cell in the same partition. Multiple matching peers do not inflate the numerator. A 100% result is a review signal, not evidence of dispensability; a 0% result says nothing about other clone types or freshness. Small definitions and top-level statements other than definitions are outside this metric. Zero eligible units, parse failure, exclusion and unsupported languages produce null percentages. JavaScript and other languages have exact-object evidence only. No negative result proves lack of redundancy.

Privacy: read only pinned regular Git blobs previously admitted by the awareness sensor and its sensitive-name, size and category policy. Never run target code, export source snippets, or read the worktree. Output contains identity/path/revision, ranges, hashes and counts; keep receipts private in diagnostics. Python interpreter identity and analyzer hashes bind evidence. Aggregate read and AST size budgets bound the sensor. AST fingerprints may differ between interpreter versions; do not reuse across versions.

Next: broader language coverage, candidate review with independently justified unit dispositions, calibrated life/duplication/supersession assessments, and affected-clause evidence invalidation. The original 50/55 percent constitutional thresholds apply to calibrated health/risk assessments, not raw structural overlap. No publication hooks changed.

## Implementation References
- `tools/dex/structural_measurement.py`
- `tools/dex/test_structural_measurement.py`
- `tools/dex/cell_clauses.py`
