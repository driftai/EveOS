# DEX-4F — Direct control-flow evidence

**Complexity through cooperation, not accumulation.**

This sensor reuses the immutable Git snapshot, metadata privacy guard and prior clause/review evidence. It reads only eligible first-party Python and JavaScript-family blobs. Python is parsed and compiled without execution; JavaScript uses the pinned Acorn parser without executing source. No new runtime dependency.

## Measurement contract

The denominator is eligible direct statement sites in AST suites (Python statement lists; JavaScript program/block/static-block/switch-case lists). Declaration-only constructs, JavaScript variable/class/function declarations, import/export statements, empty statements, Python definition/class/pass/global/nonlocal and standalone string expressions are excluded. Nested suites have their own distinct statement sites; sites are not LOC or AST node counts. This intentionally does not measure every executable expression or statement form.

A witness is a later eligible statement in the same suite after a direct return/raise/throw/break/continue. It is a conservative proof of no direct execution at that site, not a proof of removable code. Hoisting, compile-time bindings, other static effects, and intentional unreachable sentinels need review. Nested statements are not automatically marked unreachable just because their parent is. No inference across conditional branches, exception handlers, separate switch cases, or callers. No witness means no proof, not health.

Each cell records the eligible site count, witnessed unreachable count, unknown count, minimum unreachable percentage and possible reachability interval. The latter is [0, 100 - minimum unreachable percentage], with outward rounding. The lower bound stays zero because this sensor does not prove execution of the remaining sites. Unsupported/unavailable/empty denominators are null. Exact counts take precedence over rounding. These are scoped execution measurements only, not Dead Code Clause freshness, not redundancy, not obsolescence, and not a retirement authorization. All health/dead-code scores remain null and all cells remain NOT_QUALIFIED. Source and test populations stay separate. Review flags do not imply removal; all existing DEX-4E triage claims remain unchanged.

Every record binds to its cell ID, object, tree, prior cell evidence and analyzer fingerprint (including versions and source hashes). Output includes only paths, hashes, locations, kinds, counts and limitations, never source or parser error messages. The new evidence is snapshot scoped, not a cross-snapshot cache. The 4E and 4D evidence chains are checked against each other and against the actual Git tree.

Run `python -B tools/dex/flow_evidence.py --repo <repo> --prior <4E receipt> --clause <4D receipt> --parser <hash-pinned Acorn file> --out <new external folder>`. The installer supplies the same parser/license already qualified by 4C. No hooks, runtime services, staged index or pre-existing files are modified.

Next: review actual witnesses for binding/contract implications and qualify focused remediation separately; add positive liveness evidence and clause-specific proof adjudication. Do not promote direct-flow percentages to whole-cell freshness scores.

## Implementation References
- `tools/dex/flow_evidence.py`
- `tools/dex/flow_sensor.cjs`
- `tools/dex/test_flow_evidence.py`
