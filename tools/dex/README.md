# DEX-terous Test Time — Genesis candidate (DEX-0/1)

Complexity through cooperation, not accumulation. EveOS is the organism; bounded files are cells. Existing tests, smokes and publication constraints remain its laws. No cell exists in isolation. Identity is permanent, implementation replaceable, classification adaptable, knowledge cumulative.

For maintenance findings such as duplicated engineering facts and needless synchronization, follow the repository-wide [Structural Maintenance Debt rule](../../docs/agents/AGENTS.md#structural-maintenance-debt-smd). DEX findings are leads for source review, not retirement or activation decisions.

## Integrated workbench (DEX-4I)

Use one entry point to inspect the pinned baseline's existing evidence:

- `python -B tools/dex/dex.py status --repo . --diagnostics <diagnostics>` joins the verified ledger, graph, contexts, reviews, clause bounds and held renewal.
- `python -B tools/dex/dex.py cell --repo . --diagnostics <diagnostics> --key <id-or-exact-path>` returns the joined profile; `search --term <path-fragment>` locates identities.
- `python -B tools/dex/dex.py plan-index --repo . --diagnostics <diagnostics>` reads the actual staged diff against the pinned baseline; it proposes identity transitions and uses the existing invalidation engine. Untracked and unstaged changes do not enter this preview. It does not stage, edit, commit, issue IDs, assign health scores or grant publication clearance.

All five required evidence receipts are pinned by full SHA-256. This genesis workbench refuses a different HEAD rather than treating historical measurements as current. The staged preview uses a bounded static scan of changed blobs and historical candidate relationships; it cannot prove complete semantic impact. Any changed index needs fresh qualification. The existing qualification hooks remain unchanged. Formal publication requires exact admission and a current authorized release. Repository diagnostics stay external.

For a current checkout, run `python -B tools/dex/dex.py plan-index --repo . --scorecard <directory> --scorecard-sha256 <pin> --ledger <draft-ledger>`. The pinned advisory graph and scorecard rows must agree with the exact HEAD ledger for cell identity, path, revision and mode. The preview reads the staged objects, preserves known IDs and reserves retired IDs. Duplicate scorecard identities and ambiguous JSON fields are refused before correspondence is checked. The historical diagnostics route does not accept current scorecard pins or ledgers. It proposes affected work and reports unproven dependency coverage.

## Current capability

`python -B tools/dex/dex.py inventory --repo . --ref HEAD --out <new diagnostic directory>` inventories every entry of an immutable Git commit using object metadata. It never follows links, scans ignored runtime data or changes existing files. A provisional taxonomy and snapshot-local UUIDv5 proposals are stored in a SQLite registry; observed supported header markers are validated but not yet registered. Exact source-blob duplicate candidates are evidence for review, not redundancy judgments. Large/non-UTF-8 sources and unsupported paths are accounted for with explicit limits. No health percentages or qualification are claimed.

`python -B tools/dex/dex.py query --registry <registry.sqlite3> --term AudioFlix --limit 30` searches the disposable snapshot by path, subsystem or exact identifier. `python -B tools/dex/test_dex.py` runs the fixture contract.

## Binding lifecycle contract

See [the draft identity ledger](LEDGER.md) for the transition, reconciliation and lineage commands.

### Source-bound cohort review

Use `dex.py prepare-cohort --repo . --ref <commit> --ledger <ledger> --plan <plan.json> --flow-parser <pinned Acorn> --release <fresh receipt> --out <external directory>`. A plan with schema `eveos.dex.cohort-plan.v2` names its producer, cohort and 1–48 cells. Each cell supplies an exact path, criticality, role, and all ten clauses. Each clause supplies applicability, denominator rationale, counterevidence, and exact tracked evidence paths.

For each new artifact-contract subject family, run the native preparation entry
point against its exact candidate and draft before requesting review. Unique
subject keys and passing focused assertions do not establish distinct native
subjects: within each clause, the `(path, contract)` anchors must also differ.
When several subjects share one owner, describe the particular profile, field,
or relationship in each contract rather than inventing separate source paths.
A prepared scope binds the proposed observations; it does not grant independent
approval or release authority. For written-only preparation, omit `--release`
rather than supplying unrelated qualification evidence.

- Supported Python and JavaScript Dead Code populations enumerate statement sites from Git. A native unreachable control remains a finding. The other sites require evidence of reachability. A current native Markdown exclusion additionally requires the pinned plain-document check and no detected tracked literal consumer; a suffix alone is not evidence.
- `literal-relative-markdown-file-destination`, `storage-fixture-route-bindings`, `registered-storage-browser-cases`, and `first-party-physical-line-limit` construct bounded populations from their owning analyzers or registries. The packet records source hashes, observed units and remaining semantic questions. Registered tests alone provide no outcome evidence.
- `artifact-contract-subjects` takes concrete unit IDs mapped to a tracked `path` and a specific `contract`. A separate `observations` map can supply producer results for those units. Unknown units and an absent population remain held. A reviewer must substantiate whole-clause closure and resolve objections before any admission.
- `registered-file-execution-witness` treats an exact registered statement witness as bounded active file use; without it the unit remains unknown. `registered-literal-asset-declaration` binds a written boot registration and owning reader where applicable; it does not establish executable statement sites or runtime load success.
- `first-party-size-and-structure-contracts` adds named structural responsibilities to the native size check. The [assessment contract](ASSESSMENT.md) defines the required separation. Supported executable-scope exclusions concern verified plain Markdown and the exact registered route-data declaration; a filename or unregistered plan cannot establish an exclusion.
- `unestablished-population` is an explicit hold and cannot carry invented units or outcomes. The bounded dispatch regression in `test_cell_review.py` checks that the registered plan methods and hold/exclusion paths remain reachable and rejects an unregistered method. It is not a measure of analyzer accuracy, actual fixture execution, independent authority, or cell admission.

`inspect-cohort` takes the same repository, ref, ledger and parser plus `--packet <directory> --packet-sha256 <pin> --out <external JSON>`. It verifies the packet and shows each clause's exact proposed scope, evidence, and remaining decisions. A current v2 evaluator requires reassessment of v1 criterion-only cohorts before admission. Sealed historical packets can be checked with their corresponding committed evaluator.

The independent reviewer authors the existing scope, review, and observation artifacts. The distinct admission authority supplies the exact authorized review and release pins. `admit-cohort` checks the proposed decision and publishes its candidate receipt to a fresh external file. `replay-admission-cohort` recomputes that candidate from the exact packet and review. Exact retries preserve the earlier receipt. The scorecard counts signed registrations only. Give `--admitted-cohort` the packet directory, review directory, authority file and registered export as path-and-pin pairs. Also pass `--admission-trust <registry> <anchor> <anchor-pin> <allowed-signers> <signers-pin> <expected-head>` using independently obtained trust inputs. The scorecard verifies the retained signatures and registry record, recomputes the qualification decision, and refuses duplicate cells.

A bound independent whole-clause denominator declaration can appear in the ordinary scorecard without signed admission. It says the reviewed population is complete, not that all outcomes passed or that any identity was issued. Admission still requires the distinct exact authority, release, and signed registration.

For a bounded independent readback, add `review-cells --reviewed-only`. The command still verifies the exact authority and assesses the full draft ledger. It writes only declared review-cell rows to `reviewed-scoped-cells.jsonl`, with explicit emitted and omitted row counts in the full summary. Default output is unchanged. A compact output is not a complete cell inventory or a signed admission.

Every cell with ten determinate producer assessments counts as producer-complete. Review readiness requires all ten assessments to be finding-free. Each finding needs a documented disposition before admission.

Use `scorecard --require-complete-admission` to write the exact report and fail when cells lack current signed whole-cell admissions or classification. The report's `signedAdmissionCoverage` gives the missing cells and clause obligations. Genesis and lifecycle activation require their own owner-authorized decisions and gates.

The identity proposal scanner considers the first 32 lines in committed and staged entry points. Python candidates must be standalone comment tokens. JavaScript, TypeScript, JSX, C-family, Go and Java candidates belong to the leading line or block comment header. CSS and HTML use their leading block-comment headers. Shell, PowerShell and batch use leading standalone line comments. For the leading-header languages, a code token ends the recognized header. Supported block markers close on the same line. Other formats, including Rust, receive external draft proposals. Marker approval and identity issuance require contextual review.

### Runtime statement evidence

Every existing smoke, test and qualification run should become an opportunity for DEX to learn about EveOS. Use the owning runner and retain revision-bound measurements as a by-product of ordinary qualification.

Add `--statement-execution` to the existing `tools/fixtures/run.py run --profile browser` command. Run `dex.py bind-browser-execution --repo . --ledger <ledger> --flow-parser <Acorn> --fixtures <fixture results> --out <external JSON>` to bind the browser reports, served bytes, route declarations and Chromium phases to the ledger. Then pass the JSON as a runtime receipt when preparing cohorts. Use repeatable `--path` options when the profile contains more than 48 distinct scripts. Both binding and replay require the exact lane initialization order and the registered dependency booleans. Runtime receipts record this compact initialization witness alongside the report digest; this does not expand the observed statement population or independently authenticate external report bytes. Unattributed inline or generated code, source-map aliases and other origins remain outside this evidence.

A Markdown scorecard row records `literalDestinationScan` for the bounded
literal file-link analyzer. EMPTY means zero eligible links in the supported
syntax. BYTE_LIMIT, SIZE_UNAVAILABLE and UNSUPPORTED_TEXT leave the count
unknown. Historical rows without this field establish no empty population.
Bulk guidance keeps the reason alongside any stronger review action.
With the optional reference renderer, renderedFileLinks stays separate
from literal populations. A rendered link inside a blockquote may coexist
with an EMPTY literal scan. Bulk rejects inconsistent literal counts.
Analyzer errors abort scorecard generation. These states confer no admission.

Python opcode evidence ends when the owning `Trace.run` closes, including on
fixture failure. A worker created inside a nested acquisition may still serve
the outer one. Surviving callbacks become inert for the closed acquisition.
Reusing a collector does not attach a new session to a pre-existing thread.
Only same-thread nesting can own the shared future-thread hook. Concurrent
owners are refused before starting the competing fixture. Retry after return.
Join workers before fixture return for full intended evidence. A missing site
does not establish non-execution. Run the CPython 3.12 regression from
`tools/dex` with `python -B -m unittest -q test_flow_evidence.Tests.test_worker_outliving_trace_cannot_mutate_closed_or_reused_collector`.

Run `dex.py capture-statement-execution --repo . --ledger <ledger> --flow-parser <pinned Acorn> --fixture <registered fixture> --path <tracked module> --out <fresh external directory>`. Repeat `--path` for more cells. The command records the exact tree, ledger, fixture inputs, source revisions, instrumentation and environment. `dex-native` and `fixture-catalog` use CPython 3.11 or later. The isolated Python fixture process starts tracing before test discovery. Python compares code and position tables to the committed source before collecting opcodes. An exact opcode at the beginning of a parsed control header or return expression can establish statement entry. Unentered bodies and ambiguous compiler positions remain unresolved. Node uses Inspector block counters and named function entry for eligible first statements. Generated sources, source-map aliases, broad positive ranges and ambiguous statement mappings provide no witness.

`quick-pins-live-first-context` reuses the maintained Quick Pins Node VM smoke. Only its eight exact tracked script inputs are eligible. The fixed smoke revision and relative source names are checked, with exact source bytes verified by the Inspector. This yields bounded entry or block observations without Chrome, breakpoint-point evidence, production state, or a new smoke.

For the bounded bulk-counting Test Vitality unit, set the plan's `testSensitivityReportSha256` and pass the original report to `prepare-cohort --test-sensitivity-report <report.json>`. Ordinary verification checks the bundled proof. Prose-only PASS remains UNKNOWN, while a pinned bundle with missing or altered bytes is invalid. This is recorded sensitivity, not fresh execution or qualification.

When comparing across revisions, identical endpoint objects alone do not establish continuity. Supply the verified target ledger and ordered replay steps to distinguish unchanged bound premises from a gap in history or interrupted dependency identities. Even unchanged premises do not transfer whole-clause or admission authority.

Producer units for a named current fixture need a structured fixture claim and the bundled exact release report with its fresh registered marker. A summary or an unattached run does not count as a producer PASS; whole-clause review is still separate.

Pass each resulting `execution.json` to `prepare-cohort --runtime-receipt`. The command bundles it for verification and replay. Observed entry is evidence of reachability within that fixture. Unobserved sites remain unresolved. Independent reviewers supply supporting exact `closureEvidence` paths for whole-clause closure of a bounded population.

### Searchable draft cell registry

Build the SQLite registry from an exact ledger and independently supplied packet pins.

```powershell
python -B tools/dex/dex.py build-cell-registry --repo . --ledger <ledger> --ledger-sha256 <pin> --flow-parser <pinned-acorn> --cohort <packet-directory> <pin> --out <new-external-file.sqlite3>
```

Repeat `--cohort` for disjoint producer packets. The builder replays each packet and checks database integrity and foreign keys before publishing a fresh file. Use `query --registry <file> --term <path-or-id>` for the active inventory. The SQLite `assessment_queue` view links producer clauses to cell revisions and exact packet pins. The lineage tables retain reserved identities and parent relationships. Admission still uses the operator-anchored registry below.

### Native producer assessment batches

Use the sealed draft registry, exact advisory scorecard and verified release for
one commit and ledger. The optional queue is a SHA-256-pinned ZIP of cell IDs,
paths, revisions and clause obligations. An ancestor queue supplies work order.
The current ledger, draft registry and advisory snapshot supply the assessment
inputs. Changed and retired queue identities appear in the run report.

```powershell
python -B tools/dex/dex.py produce-cell-assessments --repo . --ref <commit> --ledger <ledger> --registry <draft.sqlite3> --registry-sha256 <pin> --scorecard <advisory-directory> --scorecard-sha256 <pin> --release <release.json> --release-sha256 <pin> --queue <queue.zip> --queue-sha256 <pin> --out <external-run-directory> --jobs 4
```

Use `--max-batches` for an interrupted or representative run. The next identical
command replays completed packets and fills the missing shards. Each shard
contains at most 48 disjoint cells and is published atomically. The report
includes actual producer dispositions by clause, remaining missing records and
processing time. Unsupported Git object types remain visible. Structural and
categorization rules use exact size observations and reviewed artifact shapes
and consumer revisions. Other scopes retain their specific evidence gaps.

If the final report was interrupted, rerun with the same pinned inputs and
output directory to recover the manifest digest without regenerating existing
packets. The consumer binds recorded evaluator objects to that exact snapshot;
legacy manifests retain only their original publisher-specific object inventory.

After complete execution, pass `--producer-run <directory> <manifest-sha256>`
to `build-cell-registry` alongside the earlier preserved `--cohort` inputs.
The native builder verifies each packet and checks that the completed manifest
contains its full pinned ordered identity population. An interrupted or
truncated manifest cannot claim completion; a completed sample still leaves
out-of-scope obligations unassessed. Duplicate cells also fail closed. Keep the
original pre-run registry and the verified run manifest for reproducibility.
After a code or evidence change, use a fresh exact scorecard, draft registry and
output. To reconsider an earlier unresolved automated packet, use its original
pre-run registry and retain the earlier manifest for comparison. Findings,
unresolved assessments, review readiness and signed admission remain distinct.

### Resumable bulk assessment

Use the exact draft registry and its native advisory scorecard. On the first
run, DEX creates a working copy outside the checkout. Reuse the same command
and output to resume.

```powershell
python -B tools/dex/dex.py assess-cell-registry --repo . --ref <commit> --registry <sealed-registry.sqlite3> --registry-sha256 <pin> --scorecard <advisory-directory> --scorecard-sha256 <summary-pin> --out <working-registry.sqlite3> --batch-size 256
```

Use `--max-batches` to stop after a known number of atomic batches. The report
includes per-clause counts, method-specific measured units, witness bytes and
invocation throughput. Method coverage separates deduplicated obligation
counts from candidate sightings and reports the exact input receipt counts.
Dead File review imports exact qualification declarations
and linked, standalone PowerShell operator recipes as candidates. Neither adds
measured units, claims execution, or authorizes retirement. Historical-only
reproducibility observations stay with their verified comparison rather than
inheriting current applicability. Bulk documentation evidence includes verified tracked
Markdown backlinks. Each distinct source document counts once per target and
the witness retains both exact revisions and one source line. File destinations
include GitHub-style root-relative paths. This measurement covers file references.
The scanner skips GFM block-tag content through the next blank line and keeps
preformatted HTML open until its matching end tag. Fragment evidence is tracked
separately for supported plain headings and explicit named anchors. Unsupported
renderer syntax leaves unresolved fragments. Documentation accuracy and
coverage still require their own evidence. The `assessment_obligations` view enumerates every
active ID and clause with its original producer disposition, current bulk
status, revision, next evidence and optional witness digest. An unresolved
producer packet remains visible without hiding separately measured bulk evidence.
An open bulk obligation may retain a digest reference to a bounded independent
scope from the exact ordinary scorecard. The reference exposes scope coverage
and the adverse-subject count without adding measured units, changing producer
precedence or carrying a whole-clause decision. Historical comparisons remain
separate; a stale reference cannot be presented as an exact-snapshot review.
When the existing scorecard identifies a pending changed-input review, the bulk
view points to its exact obligation and prior inputs rather than proposing a
generic rerun. Otherwise, an exact direct fixture receipt suggests mapping its
assertions before acquiring more. These are evidence priorities, not fresh
measurements, authorization, or implied gaps in unsupported cases.
The `bulk_witnesses` table deduplicates bounded observations under the exact
scorecard pin. Bounded findings and lexical candidates require their own
adjudication. The existing producer-assessment and signed-admission contracts
control review readiness. Resuming with changed input or evaluator pins
requires a fresh working copy.

For the maintained bulk-counting Test Vitality control, `compare-cohort
--sensitivity-report <report.json> <sha256>` verifies the recorded original
source, dependency inventory and exact assertion failure. Missing reports
remain unresolved; changed inputs stay historical. This check neither
reexecutes the test nor carries current qualification.

### Authenticated local admission registry

Run [Prepare-AdmissionTrust.ps1](Prepare-AdmissionTrust.ps1) with independently
obtained OpenSSH Ed25519 public keys. Each holder generates and retains their
private key using their own key directory. The operator verifies public-key
fingerprints through each holder and retains the trust pins separately from the
admission registry. The helper prepares public inputs for operator review.

```powershell
./tools/dex/Prepare-AdmissionTrust.ps1 -ProducerPrincipal <exact-producer> -ProducerPublicKey <producer.pub> -ReviewerPrincipal <reviewer> -ReviewerPublicKey <reviewer.pub> -AdmitterPrincipal <admitter> -AdmitterPublicKey <admitter.pub> -RegistryId <id> -RegistryPath <external-absolute-future-registry.sqlite3> -OutputDirectory <fresh-external-authority-directory>
```

Use the exact producer name in each packet. The helper accepts multiple names
for the same producer when the operator has verified that relationship. Keep
the three signing keys separately controlled. Review the generated
`operator-review.json`, `allowed_signers` and `registry-anchor.json` before
using their pins. Restore the original separately retained anchor and registry
head during recovery and replay the retained receipt. A key change requires
an explicit operator migration. Preserve the prior signed history and pins
through that process.


Supply `--registry-anchor` and `--registry-anchor-sha256` for an operator-held JSON anchor with schema `eveos.dex.registry-anchor.v1`, `registryId`, canonical absolute `registryPath` and `allowedSignersSha256`. Initialize with `--expected-registry-head EMPTY` only during authorized onboarding. On later registrations, pass the last externally retained receipt digest. Keep that digest separately from the database. A retry after database commit can recover the same receipt using its predecessor. Registration stores the exact signed messages, detached signatures and trusted signer bytes atomically. Preserve the original anchor when checking rollback or replacement. Legacy import and signer-policy rotation require an explicit operator migration.

`register-admission-cohort` uses the same inputs as `admit-cohort` and adds `--registry`, `--allowed-signers`, `--allowed-signers-sha256`, and the detached `--producer-signature`, `--reviewer-signature`, and `--admitter-signature`. The signatures cover the exact packet, review and authority files in the `eveos-dex-packet-v1`, `eveos-dex-review-v1`, and `eveos-dex-admission-v1` namespaces. The externally curated OpenSSH allowed-signers file establishes actor eligibility and scope. DEX verifies distinct direct Ed25519 keys. Keep the SQLite registry in its owner-managed external location. Registration is transactional, retries are idempotent and conflicting receipts for the same cell and snapshot are rejected. Protect the trust source, signer scope and evidence from substitution. A registry record does not activate Genesis or Store.

- Codebase Life Clause: Dead File, Dead Code, documentation vitality, structural hygiene and test vitality. Freshness 100% means verified useful within scope; 55–<100% maintainable, 50–<55% deeper review, <50% priority, <=20% near-dead. Unknown is not dead; dormant recovery, migration and safety functions are protected.
- Probabilistic Test Clause: Dup Code, Outdated Code, categorization, fragmentation and contract divergence. Redundancy/obsolescence above 55% triggers investigation; separate estimated extent from evidence confidence. Supersession is not age. Criticality sets priority, not the score.
- Eventually every tracked cell must have a unique durable identity, valid classification and current required assessment before commit/push. Every file type must be represented; unsupported/comment-unsafe/generated/external files need explicit external registration. A missing score or disqualifying finding is not a pass. Advisory genesis is a bootstrap, not a permanent bypass.
- Stable identity is independent of path and revision. Copies receive new identities, moves preserve identity, split/merge preserve lineage, retirements reserve IDs. Immutable evidence binds to source, typed relationships, relevant environment, policy and analyzer revision. New cells may invalidate existing assessments through capability overlap even without direct imports. Avoid unnecessary cascades; preserve valid evidence. Never delete on a score alone.
- Aggregate both clause families with coverage and confidence; expose critical findings separately. Prevent score gaming and verify DEX itself. Reuse existing reachability, smoke registry, qualification manifest and file-size guards. No routine full-repo rescan per commit. Optimize qualification time without weakening coverage.

## Advisory discovery before and after development

See the [DEX Discovery guide](DISCOVERY.md) for everyday commands and examples, including `leads`, `find`, `impact`, and `freshness`.

Start with the committed source when no scorecard is available. From the repository root, use Git and Python 3.12. The commands read Git objects and print JSON. They need no server, parser installation, ledger file or registry.

~~~sh
python -B tools/dex/dex.py find-capability --repo . --term "AudioFlix state recovery" --limit 3
python -B tools/dex/dex.py advisory-cell --repo . --key js/modules/features/audioflix/audioflix.state.recovery.js --limit 8
~~~

1. Check `commit`, `tree` and `checkout` first. The default is HEAD. Use `--ref` to inspect another commit. Local edits are excluded, including staged changes. If `uncommittedChanges` is true, inspect the local diff separately. An unstable reference fails the lookup.
2. Start with the strongest matched terms and inspect `candidateTests`, `registeredScripts`, direct links and `redundancyCandidates` before writing another implementation. Use `--prefix` to narrow search by directory. Search previews show at most five entries per relationship list. Use an exact tracked path with `advisory-cell` for a larger view. The cell's `recheck` follows the existing responsibility invalidation rule to surface indirect tests. Compare the totals with the displayed lists.
3. Treat `COMMITTED_SOURCE_CANDIDATES` as discovery only. Python definitions, lexical JavaScript declarations, path terms, headings and literal routes are hints. Comments can match. Exact blobs or overlapping names do not establish equivalent responsibilities. Dynamic links and unsupported npm commands can be missed. The bounded native graph reports files skipped by category, size or sensitivity. Empty results establish no absence. Run the normal affected plan for qualification.

For committed-source search, `sourceMentions` shows normalized query words found in eligible source or test text. A mention can come from a comment or string. It requires at least two matching terms and contributes no direct symbol or ownership evidence. Rare words in compact files get more weight. Use `python -B tools/dex/dex.py benchmark-advisory --repo . --queries tools/dex/advisory_relevance.json --limit 5` to measure this mode against the maintained judgments in one scan. Results apply only to the specified questions, paths and revision. Missing judged paths fail the benchmark.

For an exact npm script, try `python -B tools/dex/dex.py find-capability --repo . --term smoke:core-storage --limit 20`. An unfiltered exact query adds `scriptTargets` separately from lexical hits. `registeredScripts` lists direct registrations. `enclosingScripts` follows literal `npm run` links, including --silent and simple && chains. Changes to enclosing membership reopen the affected targets. This does not detect call reordering, duplication or alternate routes when the enclosing set is unchanged. Cycles terminate. Dynamic commands, lifecycle hooks, argument forwarding and complex shell expressions are outside this observation. Inspect the manifest before running any command.

After a commit, run `python -B tools/dex/dex.py compare-advisory --repo . --prior-ref HEAD~1 --limit 12` with a distinct ancestor. `sourceChanges` compares path, revision and mode. `registrationChanges` checks individual explicit npm bindings, including argument edits. `affectedTests` lists tests with changed inputs or a direct reference to one at either endpoint. `reviewOnlyTests` keeps broader propagation and overlap leads separate. `recheck` prioritizes changed inputs and direct consumers. Inspect `formerTests` for lost coverage. Selected loader rows may include an asset-version-token-only hint when the committed bytes differ solely in recognized version literals. The hint does not verify a generated stamp or narrow affected tests, qualification, or evidence renewal. WatchFusion bundle advice separately lists recognized ordered client declarations. If the owner changed, the comparison shows the full current declaration, not a list of edited inputs. Otherwise it shows only changed current input paths. Comparison rows distinguish path changes from current membership; the changed-path count covers the entire matched declaration, even when output is truncated. This does not establish changes in historical membership or order, runtime execution, browser coverage, or qualification evidence. Each list includes an omitted count. A registered script name is a lead for inspection, never an instruction to execute it.

This comparison joins paths at the two endpoints. Moves appear as removal and addition. An intervening change that was reverted can disappear from this view. Use two verified scorecards and the ledger lifecycle workflow for continuity. No outcomes or identities transfer through this lookup.

A supplied scorecard always uses the existing verifier. A stale snapshot, missing explicit directory or mismatched digest fails without switching sources. For durable identities, scoped reviews, parser evidence or outcome claims, supply the reviewed artifacts below. Checkout discovery never issues IDs, carries outcomes or changes the qualification plan.

Build the advisory view with `python -B tools/dex/dex.py scorecard --repo . --ledger <exact ledger> --flow-parser <pinned Acorn> --advisory --out <fresh external directory>`. Retain `summary.json` and its SHA-256 with the native artifacts. Add repeatable `--runtime-receipt` inputs to verify exact statement entry receipts. With a pinned `--fixture-receipt` and `--fixture-receipt-sha256`, the scorecard also associates passing fixture results with each exact direct source input. Receipt verification uses the supplied Git tree, ledger, instrument and evidence identities. If an input changes, regenerate affected evidence before reusing it.

For a sealed, retained isolated first-load CDP route observation, use the existing browser owner: `python -B tools/dex/dex.py bind-browser-execution --repo . --ledger <observation ledger> --initial-route-observation <receipt> <SHA-256> --out <external JSON>`. This optional readback checks the exact fixture route and separate raw-wire and decoded CDP identities for one leading UTF-8 signature. A same-script top-level count is reported at its captured scope, not replayed. The supplied pin verifies bytes, not independent authority; the embedded program is not executed. No independent review, statement witnesses, fixture qualification, historical repair, or admission are conferred. The ordinary `--fixtures` and `--flow-parser` statement mode is unchanged.

- Before implementing, run `find-capability --repo . --scorecard <directory> --term "restore playback queue"`. `--prefix` or `--context` can narrow the results. Each match reports which words matched parsed symbols, commands, route literals, headings, logical contexts or paths. Read the underlying source and contracts for consequential decisions. The match order expresses lexical relevance. Names of bounded parsed protocol tags and rare tags shared with a direct match can surface candidate counterpart cells. Verified fixture names can surface relevant source files with terse or generic filenames. Search results show the bounded contract and owning gate for those matches. A shared tag alone cannot establish ownership or an integration contract. When the exact snapshot has independently reviewed Categorization subjects, search shows them separately from its lexical responsibility label. These observations do not change ranking, establish functional membership or qualify the whole clause.
- Run `advisory-cell --repo . --scorecard <directory> --key <path-or-id>` for source evidence, candidate consumers and dependencies, tests and docs, related candidate implementations, uncertainty and per-population bounds. `advisory-context` accepts an exact context ID or unambiguous label and preserves each member's existing cellular identity. Named state and global-owner relationships may appear as shared writer groups and native graph edges.
- For a Markdown cell, optionally add `--flow-parser <pinned-Acorn-file>` to show exact parser-confirmed JavaScript comment positions beside the preserved literal candidates. Reads and unsupported occurrences remain unclassified, and source or evaluator changes require fresh evidence. This advisory view does not authorize executable-scope exclusion.
- Run `advisory-impact --repo . --scorecard <directory> --key <path-or-id>` to rehearse the dependency and evidence questions a hypothetical retirement raises. Review dynamic and generated references separately. After development, run `compare-advisory --repo . --scorecard <new directory> --prior-scorecard <earlier directory> --prior-ref <earlier commit>` to enumerate reassessment candidates, including shape peers introduced without an import. For handoffs, set `--scorecard-sha256` and `--prior-sha256` to the separately retained summary digests. All views check snapshot and artifact digests. Comparison reports native fixture continuity separately, including freshly observed identical or changed inputs, historical-only evidence and retired cells. Each observation remains bound to its own snapshot. When a prior fixture has no fresh receipt, comparison separately checks its registered Git inputs against the prior digest and successor tree. Unchanged inputs can prioritize review; they do not establish a fresh run, complete dependency closure, or renewed qualification. The comparison does not certify execution-environment or workload comparability. Stable candidate groups are also reopened for bounded review when a member object changes, even if the measured definition shape and group ID stay the same. This does not renew semantic authority or establish that omitted cells are unaffected.

Read `measurementCoverageContinuity` before interpreting a higher advisory bound. It reports both recorded populations and exact cell-level coverage losses, even if gains elsewhere offset them. A lower adverse count with lost coverage does not establish a repair; equal counts also do not establish equal populations or improved whole-project health.

For a retained browser fixture, pass `--prior-fixture-receipt <saved summary.json> <SHA-256>` to the same `compare-advisory` command. The previous scorecard and original receipt must agree. This compares the old and current fixture registrations and exact direct Git inputs, and preserves known input interruptions from verified lifecycle evidence. Matching endpoints are still historical: no new execution, reviewer authority, uninterrupted identity, environment equivalence, or transitive closure is established.

Physical context reports use the exact directory membership shown in the query. Functional reports use effective participation including declared or discovered nesting. Overlaps count once per context and once in the repository census. Capability searches show direct content matches, subsystem hints and evidence for candidate owner, implementation, forwarding, consumer, test or documentation roles. Run `benchmark-advisory --repo . --scorecard <directory> --queries tools/dex/advisory_relevance.json --limit 5` to check precision and bounded recall against exact titled questions and judged relevant paths.

The scorecard lists an advisory method and coverage boundary for each clause. Registered functional use tracks command roles, pinned fixture inputs and exact statement entry for the scanned first-party source population. Other cells in that population remain unknown. Source deprecation annotations flag possible supersession. A whole decision still needs a replacement contract, remaining consumers and retirement evidence. Exact definition peer counts reuse the pinned JavaScript and bounded Python structural sensors, with source and test populations kept separate. Only the JavaScript renamed-candidate method strips the outer binding name; it retains parameters, operations, dependencies and literals. A missing peer, unsupported parse or out-of-budget definition is not evidence of semantic uniqueness. Compare actual behavior, ownership and recovery obligations before consolidation.

Use `review-advisory --repo . --scorecard <directory> --plan <plan.json> --evidence-root <external evidence directory>` to reproduce a producer investigation. The plan binds the exact snapshot and scorecard digest. Each item has a stable key and clause, bound cells, bounded population, disposition, criticality and confidence, explanations of responsibilities, contracts, side effects, platform limits, uncertainty and next action, plus hashed evidence and tracked tests. An optional candidate group binds its complete native member set. A remediation binds the ancestor revision and separate before and after receipts. Preserve each sealed report to compare revisions and reopen evidence when a bound object changes.

Each supported bounded population has its own denominator and evidence coverage. Verified beneficial units determine the lower bound. The upper bound allows all eligible units without established adverse evidence to be beneficial. Dormant and complementary units keep explicit dispositions, and only justified exclusions leave the denominator. Thresholds apply to the bounded document-link and first-party line policy populations. The statement population exposes entered sites, directly unreachable sites and unresolved sites. The fixture population reports observed passing input and fixture pairs. The report withholds whole-cell health, behavioral redundancy and obsolescence percentages until their denominators and evidence are established.

## Next gates

For the registered held, active and metadata Store smokes, use
`capture-statement-execution --repo . --ledger <ledger> --flow-parser <pinned Acorn> --fixture <registered name> --path <exact smoke path> --out <new external directory>`.
The direct runner captures Node entries and Chromium default-world entries from unique
literal `page.evaluate` callbacks. The workspace metadata fixture also registers
its exact IndexedDB contract helper as a callback source. Callback bytes, source spans and offsets remain in
the receipt. Aliases, duplicate callback text, relocated points, unsupported dynamic
code and unobserved branches receive no callback witness. An exact callee or member position
inside an evaluated expression can witness entry into its owning statement.
Nested callable bodies and untaken branches require their own observations.
The normal smoke still uses
the same interaction path without the Inspector adapter. A condition's exact entry
point establishes evaluation of the statement. Branch evidence remains separate.


Set `EVEOS_DEX_CAPTURE_DIR` to an existing, empty directory outside the repository before running the normal fresh qualification plan. Use a fresh affected run when its selected gates cover the registered fixture you need; do not start a release solely to acquire a scoped observation. The runner creates a separate capture subdirectory for each selected gate with a registered collector. A plan or an unselected gate produces no capture. Set `EVEOS_DEX_CAPTURE_PYTHON` to a CPython 3.11 or newer executable for the Python opcode adapter. The [registered observation catalog](qualification_observations.json) identifies supported fixtures, explicit source bindings, dependency-only inputs and their collector. It includes Reader, World Book and Portal, WatchFusion, AudioFlix, Gemini, storage, Dashboard and Nexus. Unsupported gates appear in the acquisition report. Dynamic code aliases, unregistered child processes and live or hardware probes require a separately proven adapter. No collector credits a file solely because a fixture loaded it. Python Reader attribution checks generated layer code against the exact layer object and compilation flags. The Node adapter accepts registered VM labels only with exact source bytes. Chromium qualifies interaction over HTTP and file origins, with exact HTTP script responses bound to source bytes for statement evidence.

Bind captures with `bind-qualification-execution --repo . --ledger <ledger> --flow-parser <pinned Acorn> --report <exact completed qualification report> --report-sha256 <pin> --capture-dir <directory> --out <fresh external directory>`. Supply the resulting receipts to `scorecard` via repeatable `--runtime-receipt` flags. Add `--qualification-receipt <report>` and `--qualification-receipt-sha256 <pin>` to replay the same report's named contract observations. Retain the exact report and gate logs in their native run directory, and retain the external capture directory separately. Bind only captures from individually passing, freshly executed registered gates; the report must match the clean source snapshot and the named fixture marker and capture digest must agree. This does not supply release or admission credit. Verified statement entry, validated fixture contracts, registered uses and pinned indirect inputs retain separate evidence. For affected reports, DEX keeps unsealed, unavailable or contradicted gate-log claims in reported fixture evidence rather than giving them contract or functional-use credit. A known gate-log contradiction also blocks capture-origin binding; a matched log is not itself proof of capture bytes, statement coverage or a whole-clause finding. Historical release projections are unchanged. Repeated binding of an observed site does not increase its denominator or witness count. The scorecard ranks native gates using distinct and exclusive statement sites, distinct fixture/source contract pairs, functional-use cells by criticality, and recorded gate time. Exclusive sites are observed by only one native gate in the selected reports. Gate time includes the full command and is not collector overhead. These measures have separate denominators.

Use repeatable `--qualification-run <report> <sha256>` arguments to combine complete releases and fresh registered gates from completed affected runs on the same clean tree. A partial report can contribute an individually passing, freshly executed gate with the registered npm command and fixture marker. Admission still requires a complete fresh release. Every qualification runtime receipt carries the exact raw capture bytes, so replay reconstructs coordinates from the capture and verifies its gate receipt. Captures remain scoped by gate in the external capture directory. File-origin adapters accept versioned file URLs only when an actual script response, full source digest and executable statement position agree.

1. Review actual inventory and unknown classes, existing reachability adapters and exact-blob candidates. Confirm identity placement constraints (hash-bound browser assets, generated copies, syntax, signatures, encodings, line cap).
2. Design durable identity/lineage ledger and independently reconstructable index; distinguish provisional proposals from issued IDs. Add staged-snapshot admission checks with branch/worktree reconciliation, concurrent births, retired ID checks and self-qualification. Test before rollout.
3. Add typed relationship/capability graph and adaptive invalidation; then calibrated assessment adapters, criticality, score bounds, evidence expiry and coverage checks. Validate false positives and preserve behavior.
4. Perform genesis review/repair in bounded scopes, then activate mandatory commit/push qualification with existing guards intact. Periodic reconciliation catches missed edges. Do not require runtime network calls for core admission.

The registered DEX and fixture tests run through existing repository guardrails. On a bound completed DEX-only affected report, advisory evidence can show the recorded gate outcome separately from registered release gates and statement coverage. It does not renew evidence on another snapshot. Run the DEX contracts gate with the qualified CPython 3.12 interpreter (on Windows, use `py -3.12` if `python` selects an older installation). Set `DEX_TEST_PARSER` to the existing Acorn 8.15.0 file with the SHA-256 pinned in `js_measurement.py`. A successful `--plan` lists selected gates; it does not check execution prerequisites or qualify the gates. Repository-wide health and permanent admission require independently established scope and evidence.

For a single Test Vitality inquiry with a retained exact affected report, pass
`--qualification-run REPORT SHA256` to `advisory-cell`. This reopens the report,
selected command, log and sealed named outcomes from the clean checkout that
ran them; it does not rerun a gate or authenticate a successor snapshot.
For a historical checkout, this explicit readback uses the installed planner only
when its code and routing inputs match the original Git objects. It can enrich an
existing advisory scorecard with named outcomes, but building a population
scorecard still requires the evaluators committed in that scorecard's tree.
A confirmed passing name can guide independent sensitivity review. It does
not establish executed source lines, defect detection, or whole-clause closure.
Without the report, matches projected from the scorecard remain reported only.
For a discovered DEX test file, the separate named-entry result can show which
written test methods match sealed outcomes from that entry. It does not attest
which code the tests covered or whether their assertions catch defects.

For a verified merge in that lifecycle path, give
`compare-cohort --allow-bounded-merge-replay` an exact target ledger and
ordered `--replay-step PACKET_OR_PLAN SHA256` arguments. A merge step must
pin the native merge packet and both complete parent replays. Refusal of a
missing or mismatched parent is intentional. Verified branch events can reopen
specific evidence without carrying an assessment approval.

Use the existing `capture-statement-execution` command with `--fixture dex-cohort-review` for the registered `test_cell_review.py` discovery scope. Choose only the exact source paths needed for the question and use the current draft ledger and pinned flow parser. The receipt names that discovery pattern and cannot stand in for `dex-native`, a full affected qualification, per-test attribution, or independent authority. Unobserved statement sites remain unknown. The parallel `--fixture dex-independent-review` scope runs only `test_cell_review_policy.py`; module initialization in either capture is not evidence that independent-review functions or validation decisions were exercised. The existing collector also accepts exact named bulk and clause review discovery scopes (`dex-bulk-review` and `dex-clause-review`) for `test_bulk_assessment.py` and `test_clause_evidence.py`. The renderer and statement-flow owners also expose `dex-documentation-renderer-review` (only `test_documentation_renderer_scope.py`) and `dex-flow-review` (only `test_flow_evidence.py`). These are bounded statement evidence, not full `dex-native` or affected qualification. Current Python captures record the ordered discovered test identities only when the same identities start and finish successfully in that order. Skips, expected failures and substitutions are refused. This binds the observed discovery population, not proof that discovery includes every intended obligation or that individual statement entries belong to a particular case.

### Engineering evidence and written command checks

When a test manually borrows a fixture, register the borrowed fixture's cleanup before calling its setup. Do this at each level of a nested borrow. If an existing finally block owns cleanup, put setup inside that protected block. In a failure-injection check, raise after acquiring a resource and verify that its cleanup runs once; a passing normal setup cannot demonstrate this failure path.

On the clean isolated checkout with Python 3.12 and repository Node dependencies,
use an already required DEX-only affected run from
`py -3.12 -B tools/qualification/eveos_timed_qualification.py --profile affected --base <comparison-commit> --fresh`.
Supply the original report to the advisory scorecard with
`--advisory --qualification-run <report.json> <sha256>`. Keep guardrails.log alongside
it in the original run directory. At matching HEAD the reader checks affected selection,
raw log digest, unique version marker and pinned graph owners before projecting
`nativeQualification.affectedEngineeringGates[].assetVersionAudit`. The graph query
reconstructs checked declarations without repeating the audit. One shared execution
can cover many ordered references. It proves no browser use, release gate, whole
clause or admission. Unsealed history gets no native attribution.

The same sealed guardrails receipt can expose passing fixture-catalog test names
under `fixtureCatalogCases`. The case reader keeps run input Git objects and
evaluator files' newline-normalized on-disk source digests separate. These digests
are not independent proof of the already-loaded Python code. A missing or unsupported optional case block
leaves the engineering receipt usable without named case evidence. Comparison
separates changed or unverified direct inputs, changed interpreters, present named
observations and historical-only names. A same-source match can join a written
test predicate to a reported passing execution; neither proves its sensitivity,
the underlying fixture outcome or whole-clause coverage.
The advisory-cell query shows the smallest next proof for these bounded cases.
It keeps missing exact named receipts separate from unestablished named routes,
and a matched case does not hide unmatched neighbors. This is a read-only
recommendation, not permission to run a gate or a new assessment decision.
With an already verified Python capture the same query shows bounded suite
CALL observations separately; it does not infer per-invocation causality.
A Markdown presence check is shown as written path evidence. On the same
exact affected report, a sealed repository-index audit can show its reported
pass separately. That does not establish the setup doctor's execution, test
the document content, or qualify a whole clause.
For boot declarations, an exact shared asset audit binds versioned references,
not the runtime boot sequence. A report covering several declarations is
still one execution, and boot behavior protection remains unproved.

Written CLI observations include literal command loops, selected equality branches,
direct exclusion groups and guarded module declarations. Delegated producer options
require both reviewed sources and bind the helper as a policy input. Recheck both
owners before renewing their pins. These partial observations cannot establish
absence, successful execution or semantic accuracy.

Python Test Vitality can follow one unconditional, unaliased sibling re-export
when an existing written assertion names the public import. The producer records
the forwarding line, definition line and additional source dependency. It inspects
at most eight regular sibling sources up to 256 KiB each. Ambiguous paths,
shadowing, decorated definitions and further hops stay unresolved. This checks
source relationships only. To exercise the controls with DEX_TEST_PARSER set,
run `py -3.12 -B -m unittest discover -s tools/dex -p test_flow_evidence.py -q`.

### Written loader order

On the reviewed page and loader revisions, `scorecard --advisory` exposes
`writtenLoaderRoute` in the existing advisory cell profile. Use
`advisory-cell --repo . --scorecard <directory> --key <asset-path>`.
The route follows the page's chunk order, independently of the audit VM's
filename ordering. Manifest ordinals include external literals. Local bucket
ordinals count only tracked local targets in that localhost bucket. An earlier
direct ordinal is a separate script tag, not proof of repeated initialization.
The assembly digest binds the page, ordered declarations, assemblers and
loaders. Target revision remains part of the cell identity. Opaque assembly,
conflicting targets and unreviewed reader revisions withhold the projection.
Missing routes establish no absence. The projection cannot establish actual
insertion, startup admission, completed loading or application execution.

The same advisory cell profile exposes `writtenDocumentChecks` on matching
Markdown revisions. The hygiene guard checks existing working files and staged
ACMR entries for personal paths. The context inventory classifies path names
without reading document contents. These separately pinned roles establish
neither execution nor meaningful readership, accuracy or whole-clause status.
Changing either reader withholds its own projection.

## Genesis, issuance and admission (activated by owner authorization, 2026-12-24)

- `dex genesis --seal --authorization "<who, when>"` records the living identities at a commit in `tools/dex/genesis.json` (commit, cell count, digest of every id/path/birth row, and that commit's `dex cells` summary). Committing it activates Genesis: every cell active at that commit is issued (generation 0). A cell born later is issued by the commit that adds it, which passed admission.
- `dex genesis` shows the issued view; `dex genesis --verify` fails when the sealed digest no longer reproduces (rewritten history) or an issued identity changes birth. The pre-push hook first refuses any outgoing commit that changes the already published seal (including removal then restoration), then runs verification on the candidate.
- `dex admit` is mandatory in pre-commit over the staged index: a sealed `genesis.json` cannot be edited or removed, lineage decisions must be well formed and name real commits, a deleted check needs an owner-approved entry in `tools/dex/retirements.json`, and a new check must be reached by a lane. Lost assertions are reported, not blocked. An unavailable Python interpreter blocks admission rather than skipping it.
- The draft ledger format and its `DRAFT_NOT_ISSUED` status are unchanged so existing readers keep working; issuance is the Genesis view over it.
- Score integrity: the Dexterity inputs are committed history plus locally recorded check runs, never self-reported numbers. Admission refuses the common ways to game Test Vitality (deleting a check without an owner-approved retirement, or adding an unlaned check that inflates the count), and a check that loses assertions is reported on commit. Unknown cells stay UNSCORED rather than counting as fresh.

## Targeted Gap Intelligence, Per-File Publication Reuse & Capability Continuity

- `dex gaps` (`npm run dex:gaps`, owned by `tools/dex/gap_inspector.py` via `tools/dex/cli_extensions.py`) reads cached `data/runtime/dex-cells/cells.csv` in `<0.15s`, excludes test/smoke/fixture files by default (`--include-tests` opt-in), and ranks actionable production cells by criticality-weighted unrun sites alongside top `0%-ran` cells (`--criticality`, `--area`, `--zero-only`, `--limit`, `--json`). Passing file paths (`dex gaps --file <path>` or positional paths) reads `store.json` + exact statement sites and reports exact unrun functions/methods and line ranges.
- `dex observe --batch-file` (`tools/dex/observe_batch.py`) accepts both line-delimited command files and JSON arrays of argv lists or command strings, runs isolated checks concurrently, and automatically invokes `usefulness_fast.prune_footprints()` (`extra_dead_footprint_keys`) to drop dead/failed/missing-script/absolute-interpreter rows without weakening valid reuse.
- `tools/qualification/eveos_publication_scope.py` delegates to `tools/qualification/eveos_scope_expand.py` to expand flat `unittest discover`, multi-file `node --test` globs, and multi-class timed-qualification unittest scripts (`expand_unittest_script`) into independent per-file/per-class direct leaves with `carry_cases` reuse so untouched contract suites and test methods carry automatically on incremental pushes.
- `tools/dex/case_reuse.py` verifies strictly external (`site-packages`/stdlib) failed or lazy-`__getattr__` import lookups outside the repository (still failing closed on empty/unknown locations or symlinks redirecting into the repo), preventing unrelated file additions from falsely invalidating Python test suites via `'git:'`.
- `tools/dex/capability_continuity.py` continuously audits both clone-local operational capabilities (hooks, `EveOS Internal` authoring, pinned flow parser) and tracked registries — including DEX CLI extension wiring (`dex:cli-extensions-wiring`), per-file/per-class leaf expansion (`qualification:per-file-leaf-expansion`), external-import reuse precision (`dex:case-reuse-external-import-precision`), and footprint auto-pruning (`dex:footprint-hygiene-and-batch`) — surfacing any regression in `dex cells` (`DEX_CAPABILITIES`) and `dex leads`.
