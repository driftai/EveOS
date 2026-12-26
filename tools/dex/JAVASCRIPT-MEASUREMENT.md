# DEX-4C — JavaScript structural candidates

Complexity through cooperation, not accumulation.

This offline sensor extends 4B, not replaces it. It reads only eligible regular
Git blobs from the pinned snapshot; source and test groups remain separate.
Acorn 8.15.0 is an external, hash-pinned parser asset supplied with the candidate
(and MIT license). It is not installed into the EveOS runtime or added to npm.
The parser and its license should be retained with the qualification candidate
for reproduction; pass the extracted `parser/acorn.js` explicitly to the CLI.
No source is executed. Only metadata, hashes, counts and positions are exported.

The AST sensor includes named function declarations, assigned functions and
arrows, object methods and class methods, with a 30-node minimum. It descends
through wrapper closures and stops at a measured definition to avoid nested
counting. Literal spelling and bindings are retained; source locations and
ordinary comments are excluded. Context, external bindings, dynamic dispatch,
side effects and equivalence are not proven by an equal AST fingerprint.
Anonymous unbound callbacks, standalone expression fragments, JSX, TypeScript
and unsupported syntax are not claimed as measured definitions. A parse failure,
empty file or absent eligible definitions yields a null percentage, not zero.

Inputs are bounded by existing awareness privacy and byte budgets, plus a
100,000 AST node limit per cell. Result fingerprints include the precise parser
bytes, Node version, analyzer source, snapshot and prior evidence. No health
scores or permanent identities are issued. Do not change hooks, publish or
retire files based on this sensor. The analyzer is additive and read-only.

Usage: `python -B tools/dex/js_measurement.py --repo . --measurements <4B measurements.jsonl> --summary <4B summary.json> --parser <candidate parser/acorn.js> --out <new external directory>`.

## Implementation References
- `tools/dex/js_measurement.py`
- `tools/dex/js_ast_sensor.cjs`
- `tools/dex/test_js_measurement.py`
