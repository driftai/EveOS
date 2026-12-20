# DEX-4A — Cellular assessment observations

**Complexity through cooperation, not accumulation.**

Every cell has one global record, many functional context memberships, and independent clause assessments. This is the first observation layer, not a health verdict. It reconciles the exact DEX-3C graph, context reconstruction and asset evidence, counts distinct candidate consumers, test/documentation references, context memberships and exact/name overlap groups. Review queues overlap by design. No detected functional or test reference is not proof of deadness or absent tests; recovery, hooks, dynamic dispatch and external entrypoints require additional evidence. Exact content equality is not semantic redundancy. All four primary clause scores remain null and qualification remains NOT_QUALIFIED. No file is modified or retired based on these observations.

Each record binds the ID and Git object to a conservative full-evidence fingerprint (policy, graph, context, asset evidence and analyzer sources). A changed input makes this observation snapshot stale; selective clause-level reuse is not yet implemented. Counts and review queues are metadata, not calibrated probabilities. Do not gate commits on them. Global records count every cell once; contexts may overlap. No new runtime dependency, hook, or service. Fixture tests run explicitly in the installer; integration into the established qualification manifest remains a later scoped operation.


Use `dex.py review-cells --repo <checkout> --ref <commit> --ledger <ledger>
--evidence <directory> --review-sha256 <digest> --authority <authority.json>
--authority-sha256 <trusted-digest> --out <external-directory>` to check a reviewed scope.
The authority digest must come from the independent review channel. The
validator verifies the pins and distinct producer and reviewer identifiers.
The operator verifies who supplied the authority pin.

- `authority.json` uses schema `eveos.dex.review-authority.v1` and binds
  `commit`, `tree`, `ledgerSha256`, `producer`, `reviewer`,
  `reviewSha256` and `scopeSha256`.
- `scope.json` uses schema `eveos.dex.review-scope.v1`. It binds the
  snapshot and draft ledger. Each scope names the cell `id`, clause `kind`,
  `applicability`, eligible `units` and their `unit` label, the
  `analyzer` path and `dependencies` mapping of paths to exact modes and
  object IDs. The dependencies include the cell and analyzer.
- `review.json` uses schema `eveos.dex.independent-cell-review.v2` and
  binds the snapshot, ledger, producer, reviewer, scope hash and named witness
  hashes. Each cell declares its criticality and clause references
  `kind`, `witness` and `claimSha256`. Each witness uses schema
  `eveos.dex.review-observations.v1` and pins the scope. Each observation
  binds the cell and clause, the canonical scope row digest, exact unit
  results and any disqualifying findings tied to failed units.

Freshness uses passed eligible units. Complete scopes classify 100% as fully
fresh, 55% to below 100% as maintainable, 50% to below 55% as boundary,
above 20% to below 50% as at risk and 20% or less as near-dead. Duplication,
staleness, fragmentation and contract divergence use failed units as a
burden measure. Complete burden measurements of 55% or more are prioritized.
Missing scope, incomplete coverage, low freshness and bound disqualifying findings
hold eligibility. The reviewed dead-code exclusion applies to documentation
files with matching scope and observation reasons. Unreviewed and unscoped
cells contribute a 0–100 interval to full-population equal-cell and size-weighted
bounds. Unit-weighted comparisons cover the explicitly scoped population with
the same clause and unit. All results remain draft evidence under the existing
issuance and publication gate.

Historical v1 counts remain readable with the observed-unit aggregate labeled
and admission held. Run the policy checks with
`python -B -m unittest discover -s tools/dex -p "test_cell_review*.py" -q`.

Use `dex.py prepare-review-pack --repo <checkout> --ref <commit> --ledger
<ledger> --path <tracked-path> --out <external-directory>` to prepare a queue
for an independent reviewer. Repeat `--path` in review order and keep that
order for resuming with `--cursor <nextCursor>`. The cursor binds the exact
snapshot, ledger and ordered queue. The pack records committed byte hashes,
same-object matches, bounded Git literal reference candidates and their
exact revisions. Use those leads to define review scopes, check dynamic
consumers and corroborate tests with runtime receipts before assigning
observations or approving a denominator.

Add `--flow-parser <pinned-acorn.js>` to enumerate direct-suite statement
units for selected Python and JavaScript cells. The cursor then also binds
the parser, analyzer files and runtime versions. Each row records the
positions and ordinals of eligible sites, with an exact statement witness
where the sensor finds a preceding unconditional terminator in the same
suite. Python columns count UTF-8 bytes, and JavaScript offsets count UTF-16
code units in source decoded with `utf-8-sig`. Review the recorded source
revision. Eligible sites without a witness remain unresolved, and unsupported,
excluded, oversized or unparseable source keeps its explicit measurement
state. These units cover only the direct-suite statement scope. Whole-clause
eligibility and scores still require independent semantic review.

Run `dex.py scorecard --repo <checkout> --ledger <exact-ledger> --out <external-directory>`
to regenerate the population and subsystem views from committed source.
Add `--prior-ledger <ancestor-ledger>` for revision and impact comparisons.
Historical snapshot evidence is stale on a different tree. Use
`--scope-proposals <proposal.json> --flow-parser <acorn.js>` to recompute
proposed statement denominators. Use `--review-evidence`, `--review-sha256`,
`--authority`, and `--authority-sha256` together when an independent review is available.

The scorecard measures the existing first-party line-limit rule by querying
the owning size guard and reading committed Git blobs. A measured result
applies to that rule. Tool-limited or nontext inputs remain unresolved.
Each output cell keeps its source revision, lineage, candidate context
memberships and clause evidence. Independent scope counts and comparable
unit bounds come from the native review gate. Whole-clause and lifecycle
admission stay held until their own denominators and gates are established.

For structural hygiene, a role plan can use
`first-party-size-and-structure-contracts` with tracked, named responsibility
subjects. The owning size guard supplies the separate `first-party-size` unit;
producer evidence cannot override it or reuse its name. Layout, cohesion and
coupling still require independently reviewed evidence, even if the file fits
within the limit.

An independent v2 scope can use `unit: "direct-suite-statement-sites"` for
`dead-code` and a `basis` object with `kind: "direct-suite-statement-sites"`,
`analyzerSha256` over the canonical `summary.statementAnalyzer` object, and
`measurementSha256` over the row's canonical `statementUnits` object. List
all unit IDs in source order as `statement-1`, `statement-2`, and so on. Use
the existing canonical JSON encoding and pinned scope, review, witness and
authority files. Invoke `review-cells` with the same `--flow-parser`. The
gate rebuilds the inventory from the committed source and checks the
analyzer against the reviewed tree using LF-normalized analyzer text.
It rejects omitted units and PASS
claims that conflict with a direct unreachable witness. This certifies the
declared statement inventory only. Whole-clause applicability stays held. An exact independent review can expose named adverse subjects and witness pins in the scorecard work queue. Advisory comparison keeps prior independent reviews historical, whether favorable or adverse. Changes to an exact bound input or the appearance of a pinned absent path identify the reviewed clause in staged and committed reassessment. Missing review-input metadata stays unavailable; the separate adverse work queue is not expanded to favorable findings. No view renews qualification or grants correction authority.

Scorecards retain the exact candidate graph, contexts, role registrations and review queues as
hashed artifacts. A literal npm entry point provides evidence of a declared role for the exact
target revision. It neither proves execution nor resolves an otherwise missing graph connection. Named nested npm fixture routes are
reported with their exact command trail only when the current traversal owner
matches its committed source. Unrecognized or stale traversal remains unbound.
Source-derived statement scopes report directly witnessed unreachability and unresolved sites
without treating other statements as proven reachable.

Documentation file-link evidence measures unambiguous literal relative destinations in readable
Markdown files. It validates regular tracked targets at the exact snapshot. The measurement
includes angle-delimited literal destinations, simple one-line titles, unambiguous named and
collapsed references, and the file portion of a simple fragment link. Reference definitions
must follow a supported block boundary, such as a blank line or an ATX heading. Apparent
definitions interrupting a paragraph receive no witness. Literal HTML blocks beginning with
`pre`, `script`, `style` or `textarea` are skipped through their closing line.
Matched same-line inline code spans permit surrounding links and code-styled link
labels. A paragraph with unsupported delimiters stays outside the measurement.
The code-span boundary follows the [GitHub Flavored Markdown specification](https://github.github.com/gfm/#code-spans).
Set `EVEOS_DEX_MARKDOWN_REFERENCE_PWSH` to the approved PowerShell 7 executable
when running the ordinary advisory scorecard to acquire renderer evidence. An
explicit `--markdown-reference-pwsh` supplies the executable for a single run.
Renderer evidence resolves references and fragments within its measured surface.
Documented behavior and maintenance instructions still need their own evidence.
Producer assessments also bind recognized inline Python CLI option declarations
to their tracked source. This supplies evidence about option spelling.
A uniquely bound, guarded main with a straight-line argparse prefix supplies positive option declarations only; missing or unsupported flags there remain unconfirmed. Command execution, dynamic registration and instruction accuracy retain separate scope.

A verified statement witness can also establish an active file use for Dead File.
Pass repeatable `--independent-review DIRECTORY REVIEW_SHA256 AUTHORITY AUTHORITY_SHA256`
to the same scorecard to show separately verified exact reviews together.
Overlapping scopes or conflicting criticality are refused; no combined authority
or signed admission is created.
For an exact independently reviewed named-subject scope, the cell view shows the
subject outcomes, bound witness and reviewer note separately from the whole clause.
The view limits the named preview and reports omissions. A note about historical
execution does not qualify current execution or grant retirement authority.
The advisory cell and retirement queries also show exact tracked qualification
declarations separately from existing use witnesses. A fixture entry, listed
source or dependency can warrant preservation even without a measured statement
hit. A literal gate invocation is written wiring, not execution; a registration
without recognized wiring does not establish a functioning fixture. The query
does not infer file use from a capture prefix, a similar basename, or a general
script reference. Missing evidence, including for external operators or
historical consumers, remains unknown and cannot authorize retirement.
An exact tracked file link near a direct PowerShell recipe can establish a
documented operator invocation. It does not verify parameters, execution, or
operator authority. For a successful historical cohort replay, the comparison
report separately identifies the invoked historical entrypoint and the named
support blob whose archive bytes were verified. Neither witness implies that
other archived files executed or that the current revision is required.
This affirmative observation is tied to the registered fixture and exact file
revision. Unobserved execution alone leaves file usage unresolved.

A fresh shared asset audit may seal an ordered list of exact manifest bytes
successfully evaluated in its Node VM. The engineering reader checks that
list against Git object identities and reports the browser page's written
order independently. Earlier logs without the list retain their original
strength. VM execution does not trace individual statements or operands,
launch the browser, or execute the assets listed in a declaration. The
existing per-cell advisory profile exposes this phase-specific evidence only
for the exact file revision, separately from fixture contracts, statement
reachability and whole-clause decisions.

Executable Dead Code applicability is separate from documentation vitality.
A documentation exclusion preserves the applicable assessment obligations for
links, commands, currency and maintained responsibility.
The native fragment census has a separate denominator from file existence.
Add `--markdown-reference-pwsh <path-to-pwsh>` to `scorecard` to compare captured
fragments with Markdig's GitHub identifier profile from a local PowerShell 7
installation. The report records the renderer assembly hash, version, and
exact adapter and policy Git blobs. Reference results are reported separately
from the native fragment census. The reference also enumerates anchors emitted
by the renderer, including supported reference links and authored HTML.
Rendered observations have an ordinal, exact destination object where available,
and a separate fragment result. DEX never follows these URLs. It measures
tracked file destinations within the snapshot and retains unsupported or
over-budget documents outside the measured population. Documentation accuracy,
other renderer profiles and independent clause closure require separate evidence.

## Readiness for repository-wide assessment

Qualify new methods on representative, revision-pinned cells from multiple
artifact families before using them to resolve the full registry backlog.
Include known positive and negative cases, dormant recovery paths, ambiguous
relationships and incomplete evidence. Count newly substantiated decisions
per execution second separately from producer record throughput. Record the
denominator, unresolved evidence, invalidation footprint and resume results.
The current checkpoint preserves the full backlog while this gate is open.

Use repeatable `produce-cell-assessments --cell <path-or-id>` options for a
fixed calibration cohort. The run pins the selected identities and exact Git
inputs. It reports readiness throughput for new assessments and counts
missing obligations both inside the cohort and across the registry. A scoped
manifest can be imported with the existing registry command. The same run
groups unresolved prerequisites by the evidence requirement and artifact
category, with affected clauses, observed criticality and examples. A group
can overlap another group when an obligation needs more than one witness.

For bounded written Python consumer proposals, share eight site slots across
up to twelve exact candidate files: give each qualifying consumer a first slot
before adding more sites from one file. Omissions are not negative call evidence.
Keep original prediction-withheld results separate from post-correction replay,
and do not pool unlike evidence populations or assign unverified blind eligibility.

Add repeatable `--runtime-receipt <execution.json>` and
`--flow-parser <pinned-acorn>` to reuse registered execution evidence in a
producer run. The runner routes each receipt to the batches containing its
observed cells and reconstructs their statement denominators. It replays the
exact source, fixture inputs, release binding and point measurements before
using those observations. Statements outside the supplied evidence stay open.
Producer calibration preserves unreviewed criticality as shown by the scorecard.
An accepted cohort still requires an independently justified criticality in its
exact review packet.
The registered `*-launch-refused` fixtures exercise the three Store smokes
with an owned empty browser-install directory. DEX requires the original
nonzero exit, the missing-browser error and the exact smoke entry. These
receipts can supply failure-path statement observations.

The registered literal asset declaration population follows the tracked boot
page to a verified script or stylesheet manifest owner. It binds the exact
declaration, ordered tracked targets, and assembly sources. A comment-only
owner revision revalidates automatically. Dynamic expressions, ambiguous
registration, unsupported loading attributes and missing targets stay held.

Review bounded evidence one clause at a time. Producer-selected subjects
require independent closure evidence. A physical line limit supplies one
Structural Hygiene observation and leaves ownership, coupling and functional
responsibility for review. Preserve scope decisions and their exact hashes
when another clause remains held. Use SHA-256 pins and separate authorization
for exact technical qualification. Signed registry registration and Genesis
have their own gates.

To link browser fixture results to Test Vitality, supply the fixture runner's final summary with
`--fixture-receipt` and `--fixture-receipt-sha256`. The scorecard checks the Git commit, tree,
catalog, fixture counts and exact direct input objects. With sealed detail,
the summary lists reported case names by phase, verifies the registered names,
and keeps the same case in reload and second-tab evidence separate. Legacy
count-only receipts or missing detail do not gain names. These are producer
observations, not proof of execution for every input, complete dependency or
supported-environment coverage, a semantic denominator, or independent qualification.
The summary compares the named intake, population, route and report evaluators by normalized SHA-256
against the assessed Git objects. A cross-revision interpretation does not renew historical qualification.
Optional native-selection detail is rechecked against its exact owners: containment is intercepted browser HTTP only,
and initial script responses bind historical route digests in DOM order, not response timing, CDP execution or cold bodies.
Missing optional detail supplies no claim, and unavailable exact owners leave that observation unverified.

## Cohort review and admission

Use `prepare-cohort` with a tracked snapshot, its exact ledger, a producer
plan and a new external directory. Start with the current role plan
(`eveos.dex.cohort-plan.v2`); v1 remains supported for older plans. Every
cell still needs a role, criticality and all ten clauses. Each clause binds
its denominator rationale, counterevidence and exact tracked source objects.

For a written-only packet, omit `--release`. Clauses that require missing
release gates remain unresolved. An affected qualification receipt is not a
release receipt and does not satisfy those gates. The separate
[native batch workflow](README.md#native-producer-assessment-batches)
requires the exact ledger, a pinned draft registry and scorecard, and a
verified full-release receipt. Neither workflow admits cells or publishes a release.

A bounded Test Vitality sensitivity observation requires a healthy reference,
an independently established effect on the named contract, and attribution to
the selected test assertion. An import, setup, or unattributed failure provides
no witness. A passing test on violated behavior does not detect that change;
equivalent and unrelated controls do not qualify a test or close the clause.
If an independently checked unrelated effect still triggers an assertion, retain
that failing assertion as an observation, but do not count it as sensitivity to
the named contract. A diagnostic string can change without changing refusal.

Use verify-cohort with the independently obtained packet SHA-256. The validator
rebuilds the packet and scope from the exact committed source and included plan
and release materials. The scorecard takes repeated pairs of cohort directory and
packet SHA-256 through the cohort option. Producer assessment is tracked separately
from whole-clause admission.

An authorized reviewer prepares the existing v2 review, scope and witness files.
For a partial technical review, `review-cells` verifies the selected witness
claims with the original scope and the separately authorized review digest.
Retain the report and the input digests while other clauses remain held.

Documented CLI-option evidence can also bind a short literal subcommand chain
starting at the first argument to its own statically declared argparse options.
It does not infer accepted execution, reuse sibling or root options after the
selector, or resolve dynamic, ambiguous, or forwarded argument shapes.

Run `inspect-cohort --worksheet` with the same exact packet, ledger, revision and
parser arguments to generate a Markdown worksheet. Repeat `--clause` to narrow
the worksheet. Copy exact subject IDs from its plain-text block into the review
request; a paraphrase cannot be recorded. Each scope retains its individual
observations, scope fingerprint, counterevidence, source anchors and verification
command. Partial decisions retain their exact scope fingerprint and witness
digest. Reuse them only against that scope after validating their authority.
The scope must match the producer packet. The review adds one denominatorApprovals
row per clause with id, kind, scopeFingerprint, closureRationale, disposition
WHOLE_CLAUSE_DENOMINATOR and an empty openObjections list. If a producer recorded
a finding, also provide findingDisposition RESOLVED_ACCEPTABLE and findingResolution
after evaluating the underlying observations. The reviewer can return objections
instead. The operator obtains the review and authority pins through separate trusted
channels and verifies the actors. Distinct strings alone confer no authority.

A distinct admission authority extends the existing authority record with
cohortAuthoritySchema eveos.dex.cohort-admission-authority.v1, admitter, packetSha256,
releaseSha256 and decision ADMIT_EXACT_COHORT_ONLY. The admit-cohort command checks
all pins, denominators, exact outcomes, actor separation and fresh release gates.
Admission qualifies only those cells at that exact tree. Identity issuance, Genesis
and publication require their own decisions.

Compare-cohort traces the listed exact Git dependencies against a subsequent commit.
Unchanged object observations can be reused within those explicit inputs. Whole
semantic assessments become stale until dependency closure is independently established.
For runtime statement observations it also checks each referenced receipt's
direct and indirect Git inputs, independently of the declared review paths.
An unchanged alternative receipt can preserve exact input evidence; a changed
or unavailable receipt requires targeted rechecking. No runtime environment
or whole-clause authority is carried by this comparison.

For a registered-file-use witness, compare-cohort preserves the original
scope fingerprint and distinguishes stale bound objects from a verified
retire/restore interruption. Optional `--target-ledger PATH SHA256` with
ordered `--replay-step PACKET SUMMARY_SHA256` binds the exact linear history.
Same-object restoration requests a current applicability check, not a
reversal or a carry-forward of the historical point-in-time observation.
Runtime statement receipts apply this check per exact input set; a
separate unchanged receipt remains a bounded historical witness.
If the archived evaluator's source differs, verify the historical packet
using its exact Git evaluator and pinned parser in isolation. A successful
historical verification is not a current applicability or admission decision.
On `compare-cohort`, opt in with `--historical-evaluator` and use the full
packet commit as `--ref`. The separate native evaluator must reproduce the
original packet hash before the current comparator reads its pinned scope and
receipts. Failed verification produces no comparison.

For Markdown Dead Code exclusions, compare-cohort also checks the original
scope fingerprint, exact source object, Markdown role, and any changed
tracked literal consumers. Use this evidence to keep an existing technical
decision when its applicability premises still hold. New or changed
consumers, executable markup, and changed source need review. Computed
references, generated inputs and external consumers can require separate proof.

The producer worksheet can record incoming documentation links, statically
declared options in Markdown shell examples, registered test outcomes, parsed
duplicate definitions, and current consumers relevant to supersession. Treat
these as bounded observations when assessing the complete clause.

An artifact-contract Dup Code subject can opt into a closed Boolean comparison
with `closedBooleanPair: [dispatcher, firstHelper, secondHelper]` on a tracked
Python file. The native evaluator reads the exact object without executing it.
It requires two private helpers inside one dispatcher with Boolean-only guards
and compares both inputs for both implementations. For an otherwise identical
dispatcher without the input guard, a supported counterexample can disprove
equivalence, but sample agreement cannot confirm it. Extra owners, unsupported
expressions, and calls are held. A finding is never a whole-clause or removal decision.

For one exact-input forwarding comparison, a Dup Code artifact subject may set
`boundBooleanForwarders: {"peer":"peer.py","owners":["pure_owner","state_owner"]}`.
This native model checks exact committed Boolean-guarded wrappers and declared
root-level helper bindings, without importing or executing them. It supports a
shared pure helper and a narrowly recognized module-owned list append witness.
Identical return values with a different append effect are distinguishable within
the model. Missing ownership or unsupported behavior remains unknown. Even
bounded equivalence remains unresolved for duplication: distinct consumers,
runtime rebinding, environment, consolidation and retirement are not established.
The evaluator, peer and supplied owners are exact scope inputs; changed owners
require rechecking without carrying whole-clause authority.

For complete semantic producer evidence, pass `--semantic-packet DIR SHA256`
to `produce-cell-assessments`. The runner verifies the original packet
against the current ledger, Git objects and pinned release. It can reuse
complete eligible scopes for Documentation Vitality, Test Vitality,
Dup Code and Outdated Code. The result retains the original producer,
packet, assessment and scope identities. Conflicting scopes or a different
release require reconciliation. Independent review and admission still use
their existing authority checks.

### Python advisory parse cost

Advisory inspection shares one per-source Python AST for its symbol,
statement and definition observations. The AST is discarded after that
source; there is no persistent parse cache. The original syntax compile
check, node budgets, source binding and observation formats still apply.
Standalone sensors continue to parse independently supplied text.

### Written delegation in a Fragmentation investigation

A pinned `delegatedDecision` in `review-advisory` compares an exact Python
consumer and shared owner from the same directory. The observation requires
a unique top-level owner function and a literal import with a direct written
call in the named consumer function or class method. Missing evidence remains
unknown, not bypass. When the caller and owner definitions are unique,
`directCallAbsence` can additionally bound the absence of literal references
to the named function or its imported aliases in that caller. A possible
reference outside the supported positive syntax keeps this evidence absent.
Indirect calls, dynamic dispatch and runtime identity remain unresolved.
The result does not prove runtime routing, exhaustive
delegation, redundant responsibilities or whole-clause closure. The optional
decoder-policy comparison describes the written presence of a named
pairs hook at a single literal JSON decoder call in each named function.
It does not interpret the hook, prove the Python binding, prove branch
equivalence, or replace validation of the actual input contract.

### Bounded JSON representation evidence

A Contract Divergence item can name a pinned `representationContract` proof
in `review-advisory`. It binds two exact Python function objects and a named
consumer. DEX recognizes compact sorted Python JSON plus LF and UTF-8, without
executing the source. It models the ASCII-escape difference on the declared JSON
domain and emits exact conflicting bytes and SHA-256 when the named contract
requires byte equality. The domain is JSON objects with unique string keys,
Unicode scalars, ASCII, or printable ASCII, and ordinary finite JSON values.
Printable ASCII means U+0020 through U+007E within every string. Full ASCII
includes DEL (U+007F), which these serializers escape differently. Other source
forms and unknown domains or relationships are unresolved.

A separate-protocol premise is not a conflict. This model assumes ordinary
standard-library operation; it neither proves runtime invocation nor validates
caller-supplied scope or relationship premises. Actual consumer and decoding
behavior must be independently checked. The result never closes the clause.

### Bounded supersession evidence

Advisory and bulk discovery surface an exact named JavaScript delegation lead
when a distinct predecessor checks a named owner and forwards the same method's
arguments to a uniquely observed declaration. Only the predecessor receives an
Outdated Code candidate. The lead records a separate fallback path when written;
it establishes neither runtime routing nor authority, equivalence or obsolescence.
Shared shape or a matching name without the written guard and call is not a lead. Staging a successor revision requests reassessment of the unchanged predecessor from the pinned baseline only; it does not carry a prior conclusion or flag the successor as outdated.

An Outdated Code item in `review-advisory` can name a `supersessionContract`
among its pinned proof files. The premise binds the exact snapshot and review
cells, names predecessor and successor, and lists the obligations and affected
consumers in a stated scope. Establish contract coverage and actual routing
separately. An equivalent replacement not reached by the current consumer
cannot displace its predecessor. A live compatibility or historical obligation
supports retention even if other obligations have moved. Unknown routing,
coverage or consumer closure prevents a positive comparison. No imports found
is not evidence that a consumer inventory is closed.

The comparison evaluates the supplied premises; it does not certify their
accuracy or infer them from hashes. Even complete coverage of a bounded scope
leaves the advisory investigation unresolved, grants no retirement authority
and does not close the constitutional clause. A same-file extraction needs a
`history` binding: the full predecessor commit and blob plus the unique old and
new top-level Python function names. DEX verifies ancestry, both source blobs
and the two declared anchors without executing the historical source. That
verifies identity, not behavioral equivalence.

For a guarded JavaScript compatibility route, a supersession premise can name
one pinned `retainedRouteEvidence` receipt. Supply the pinned `--flow-parser` to
`review-advisory`. The narrow method requires exact predecessor, successor and
consumer source objects and the delegated, successor-unavailable, and
predecessor-unavailable contrasts. It rechecks the written named route and
distinct fallback syntax without executing application source. Missing,
inapplicable or unsupported evidence leaves the comparison UNKNOWN. A
corroborated route supports only a retained written obligation, not runtime
activation, an authenticated execution receipt, consumer closure or retirement.
Other comparisons remain explicitly stated-premise evaluations.

### Functional categorization inputs

The producer can record exact declared browser probe and mounted-dependency
roles separately, with the existing fixture catalog, route inventory and
resolver pinned. A cell can carry both roles. A changed input withholds
the declaration observation. A fixture mount does not decide the artifact's
physical class, prove execution, or establish production ownership. Source
responsibility proposals and candidate contexts still require review.
For same-directory Python consumer candidates, a literal import and direct
written call can also be recorded as a bounded use observation, including a
conditional arm with a same-arm import, or a loop using a uniquely bound module import. Observations are
per caller, imported name and written line, not per expression. Shadowed
bindings, unused imports and indirect calls do not establish this subject.
This does not infer effective runtime binding, execution, production context
or whole-cell responsibility. Explicit unittest subclasses with written
assertions provide a separate bounded test-source observation without
assuming discovery, execution, outcomes, or the complete purpose of the tests.

Closed shell-fence npm examples provide a separate Documentation Vitality
observation when the guide explicitly establishes repository-root context.
Compare the literal alias against the tracked root or explicit prefix package
manifest, not an installed dependency. An unsupported shell or directory
change withholds manifest attribution for the remainder of the fence. A declaration is no
proof of shell resolution, recipe execution, a release or test outcome.
Missing and malformed registrations remain unresolved.

### Responsibility evidence across revisions

`compare-advisory` reconciles previously validated source-backed responsibility
proposals by stable cell and context. Exact unchanged evidence can remain visible
as prior evidence without asserting a successor proposal. For revised cells
without a new proposal, exact historical excerpts can be found as review clues,
but are not rebound automatically. A changed positive declaration, changed
negative exclusion, or possible owner transfer feeds the existing selective
advisory impact plan. A missing claim is not removal, and neither the comparison
nor its consumer candidates carry context authority or whole-clause decisions.
