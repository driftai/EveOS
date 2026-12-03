# DEX-terous Test Time — Genesis candidate (DEX-0/1)

Complexity through cooperation, not accumulation. EveOS is the organism; bounded files are cells. Existing tests, smokes and publication constraints remain its laws. No cell exists in isolation. Identity is permanent, implementation replaceable, classification adaptable, knowledge cumulative.

## Integrated workbench (DEX-4I)

Use one entry point to inspect the pinned baseline's existing evidence:

- `python -B tools/dex/dex.py status --repo . --diagnostics <diagnostics>` joins the verified ledger, graph, contexts, reviews, clause bounds and held renewal.
- `python -B tools/dex/dex.py cell --repo . --diagnostics <diagnostics> --key <id-or-exact-path>` returns the joined profile; `search --term <path-fragment>` locates identities.
- `python -B tools/dex/dex.py plan-index --repo . --diagnostics <diagnostics>` reads the actual staged diff against the pinned baseline; it proposes identity transitions and uses the existing invalidation engine. Untracked and unstaged changes do not enter this preview. It does not stage, edit, commit, issue IDs, assign health scores or grant publication clearance.

All five required evidence receipts are pinned by full SHA-256. This genesis workbench refuses a different HEAD rather than treating historical measurements as current. The staged preview uses a bounded static scan of changed blobs and historical candidate relationships; it cannot prove complete semantic impact. Any changed index needs fresh qualification. The existing qualification hooks remain unchanged. The new DEX files are themselves still untracked and not qualified; do not publish this candidate.

## Current capability

`python -B tools/dex/dex.py inventory --repo . --ref HEAD --out <new diagnostic directory>` inventories every entry of an immutable Git commit using object metadata. It never follows links, scans ignored runtime data or changes existing files. A provisional taxonomy and snapshot-local UUIDv5 proposals are stored in a SQLite registry; observed supported header markers are validated but not yet registered. Exact source-blob duplicate candidates are evidence for review, not redundancy judgments. Large/non-UTF-8 sources and unsupported paths are accounted for with explicit limits. No health percentages or qualification are claimed.

`python -B tools/dex/dex.py query --registry <registry.sqlite3> --term AudioFlix --limit 30` searches the disposable snapshot by path, subsystem or exact identifier. `python -B tools/dex/test_dex.py` runs the fixture contract.

## Binding lifecycle contract

See [the draft identity ledger](LEDGER.md) for the transition, reconciliation and lineage commands.

### Source-bound cohort review

Use `dex.py prepare-cohort --repo . --ref <commit> --ledger <ledger> --plan <plan.json> --flow-parser <pinned Acorn> --release <fresh receipt> --out <external directory>`. A plan with schema `eveos.dex.cohort-plan.v2` names its producer, cohort and 1–48 cells. Each cell supplies an exact path, criticality, role, and all ten clauses. Each clause supplies applicability, denominator rationale, counterevidence, and exact tracked evidence paths.

- Supported Python and JavaScript Dead Code populations enumerate statement sites from Git. A native unreachable control remains a finding. The other sites require evidence of reachability.
- `literal-relative-markdown-file-destination`, `storage-fixture-route-bindings`, `registered-storage-browser-cases`, and `first-party-physical-line-limit` construct bounded populations from their owning analyzers or registries. The packet records source hashes, observed units and remaining semantic questions. Registered tests alone provide no outcome evidence.
- `artifact-contract-subjects` takes concrete unit IDs mapped to a tracked `path` and a specific `contract`. A separate `observations` map can supply producer results for those units. Unknown units and an absent population remain held. A reviewer must substantiate whole-clause closure and resolve objections before any admission.

`inspect-cohort` takes the same repository, ref, ledger and parser plus `--packet <directory> --packet-sha256 <pin> --out <external JSON>`. It verifies the packet and shows each clause's exact proposed scope, evidence, and remaining decisions. A current v2 evaluator requires reassessment of v1 criterion-only cohorts before admission. Sealed historical packets can be checked with their corresponding committed evaluator.

The independent reviewer authors the existing scope, review, and observation artifacts. The distinct admission authority supplies the exact authorized review and release pins. Actor eligibility and digest provenance must be established outside the CLI. `admit-cohort` additionally takes `--review-evidence`, `--review-sha256`, `--authority`, and `--authority-sha256`. It publishes a complete receipt to a new external file on a filesystem that supports hard links. Exact retries preserve the existing receipt. `replay-admission-cohort` additionally takes `--receipt` and `--receipt-sha256` and recomputes the entire decision. The scorecard's repeatable `--admitted-cohort` option accepts the packet directory, review directory, authority file and receipt file as path-and-pin pairs. It counts only exact replayed admissions and refuses duplicate cells.

The identity proposal scanner considers the first 32 lines in committed and staged entry points. Python candidates must be standalone comment tokens. JavaScript, TypeScript, JSX, C-family, Go and Java candidates belong to the leading line or block comment header. CSS and HTML use their leading block-comment headers. Shell, PowerShell and batch use leading standalone line comments. A code token ends these header grammars. Supported block markers close on the same line. Other formats, including Rust, receive external draft proposals. Marker approval and identity issuance require contextual review.

### Runtime statement evidence

Add `--statement-execution` to the existing `tools/fixtures/run.py run --profile browser` command. Run `dex.py bind-browser-execution --repo . --ledger <ledger> --flow-parser <Acorn> --fixtures <fixture results> --out <external JSON>` to bind the browser reports, served bytes, route declarations and Chromium phases to the ledger. Then pass the JSON as a runtime receipt when preparing cohorts. Use repeatable `--path` options when the profile contains more than 48 distinct scripts. Unattributed inline or generated code, source-map aliases and other origins remain outside this evidence.

Run `dex.py capture-statement-execution --repo . --ledger <ledger> --flow-parser <pinned Acorn> --fixture <registered fixture> --path <tracked module> --out <fresh external directory>`. Repeat `--path` for more cells. The command records the exact tree, ledger, fixture inputs, source revisions, instrumentation and environment. `dex-native` and `fixture-catalog` use CPython 3.11 or later. Python compares code and position tables to the committed source before collecting opcodes. Node uses Inspector block counters and named function entry for eligible first statements. Generated sources, source-map aliases, broad positive ranges and ambiguous statement mappings provide no witness.

Pass each resulting `execution.json` to `prepare-cohort --runtime-receipt`. The command bundles it for verification and replay. Observed entry is evidence of reachability within that fixture. Unobserved sites remain unresolved. Independent reviewers supply supporting exact `closureEvidence` paths for whole-clause closure of a bounded population.

### Authenticated local admission registry

Supply `--registry-anchor` and `--registry-anchor-sha256` for an operator-held JSON anchor with schema `eveos.dex.registry-anchor.v1`, `registryId`, canonical absolute `registryPath` and `allowedSignersSha256`. Initialize with `--expected-registry-head EMPTY` only during authorized onboarding. On later registrations, pass the last externally retained receipt digest. Keep that digest separately from the database. A retry after database commit can recover the same receipt using its predecessor. Registration stores the exact signed messages, detached signatures and trusted signer bytes atomically. Preserve the original anchor when checking rollback or replacement. Legacy import and signer-policy rotation require an explicit operator migration.

`register-admission-cohort` uses the same inputs as `admit-cohort` and adds `--registry`, `--allowed-signers`, `--allowed-signers-sha256`, and the detached `--producer-signature`, `--reviewer-signature`, and `--admitter-signature`. The signatures cover the exact packet, review and authority files in the `eveos-dex-packet-v1`, `eveos-dex-review-v1`, and `eveos-dex-admission-v1` namespaces. The externally curated OpenSSH allowed-signers file establishes actor eligibility and scope. DEX verifies distinct direct Ed25519 keys. Keep the SQLite registry in its owner-managed external location. Registration is transactional, retries are idempotent and conflicting receipts for the same cell and snapshot are rejected. Protect the trust source, signer scope and evidence from substitution. A registry record does not activate Genesis or Store.

- Codebase Life Clause: Dead File, Dead Code, documentation vitality, structural hygiene and test vitality. Freshness 100% means verified useful within scope; 55–<100% maintainable, 50–<55% deeper review, <50% priority, <=20% near-dead. Unknown is not dead; dormant recovery, migration and safety functions are protected.
- Probabilistic Test Clause: Dup Code, Outdated Code, categorization, fragmentation and contract divergence. Redundancy/obsolescence above 55% triggers investigation; separate estimated extent from evidence confidence. Supersession is not age. Criticality sets priority, not the score.
- Eventually every tracked cell must have a unique durable identity, valid classification and current required assessment before commit/push. Every file type must be represented; unsupported/comment-unsafe/generated/external files need explicit external registration. A missing score or disqualifying finding is not a pass. Advisory genesis is a bootstrap, not a permanent bypass.
- Stable identity is independent of path and revision. Copies receive new identities, moves preserve identity, split/merge preserve lineage, retirements reserve IDs. Immutable evidence binds to source, typed relationships, relevant environment, policy and analyzer revision. New cells may invalidate existing assessments through capability overlap even without direct imports. Avoid unnecessary cascades; preserve valid evidence. Never delete on a score alone.
- Aggregate both clause families with coverage and confidence; expose critical findings separately. Prevent score gaming and verify DEX itself. Reuse existing reachability, smoke registry, qualification manifest and file-size guards. No routine full-repo rescan per commit. Optimize qualification time without weakening coverage.

## Next gates

1. Review actual inventory and unknown classes, existing reachability adapters and exact-blob candidates. Confirm identity placement constraints (hash-bound browser assets, generated copies, syntax, signatures, encodings, line cap).
2. Design durable identity/lineage ledger and independently reconstructable index; distinguish provisional proposals from issued IDs. Add staged-snapshot admission checks with branch/worktree reconciliation, concurrent births, retired ID checks and self-qualification. Test before rollout.
3. Add typed relationship/capability graph and adaptive invalidation; then calibrated assessment adapters, criticality, score bounds, evidence expiry and coverage checks. Validate false positives and preserve behavior.
4. Perform genesis review/repair in bounded scopes, then activate mandatory commit/push qualification with existing guards intact. Periodic reconciliation catches missed edges. Do not require runtime network calls for core admission.

This candidate does not change hooks, package scripts, existing source, generated assets, runtime services, or Git state. Its fixture test is directly invoked by the installer; formal registration in existing qualification infrastructure is a subsequent reviewed integration change. Do not commit it until that integration and the relevant existing guards have been assessed. No claim of repository-wide health or permanent identity issuance is made.
