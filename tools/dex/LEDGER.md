# DEX-2 â€” draft identity ledger

For current IDs, use the living identity derived from Git (`dex.py identity`, see DISCOVERY.md); this page covers draft transitions and branch reconciliation.

The draft ledger preserves existing identities and explicit lineage. Its canonical JSON binds the active inventory to a committed Git tree. Profiles are JSONL evidence for future indexed import. The original DEX-2 checkpoint was based on the then-published tree. Untracked files at that checkpoint required staged-snapshot admission. Current inventories use the explicit Git revision passed to the command.

`python -B tools/dex/ledger_genesis.py --repo . --ref HEAD --registry <genesis registry.sqlite3> --out <new external evidence dir>` checks snapshot metadata and the unique raw path inventory, then recomputes every provisional ID. It writes only a complete draft bundle outside the assessed checkout; no identity is issued. Taxonomy refinements are coarse; they are not health assessment or proof of semantic classification. Security-looking entries are metadata only. Exact duplicate shims are not deletion candidates without reachability evidence.

`python -B tools/dex/test_ledger.py` exercises the draft transition contract. Same-path same-mode revisions preserve identity, copies are births, moves and restorations require explicit mapping and identical content/mode. Explicit source ancestry can be recorded on a newly born cell with `derived_from` using active IDs from the prior ledger. Parent IDs survive later revisions, moves and restoration. Unknown parents, duplicate parents and cycles are rejected. Modified moves and mode changes require explicit review. Branch reconciliation uses the exact three-ledger contract below. The pure transition planner cannot issue identities or write transitions. The commands below can persist external draft evidence only; permanent issuance, admission and publication remain held. Before enabling transitions in real workflows, independently verify ancestry, mapping authorization, prior ledger integrity and concurrent updates. Retired IDs remain reserved; restoring exact contents with explicit approval can revive the same identity. An unrelated reappearance receives a new ID.

Use the staged DEX preview and normal repository guards for source changes. Analyzer candidates require evidence and review before retirement.


For branches sharing a verified draft, `dex.py reconcile-ledgers` checks the
exact three ledgers against Git, verifies the single merge base and both
parents of the candidate merge, and preserves recorded IDs for compatible
changes. A competing revision, colliding birth, missing reserved ID, changed
ancestry or novel object in the merger requires explicit review. An established
active identity continuing at the same path and mode must also have continuous
Git history; removing and recreating the path is not continuity, even with identical bytes.
Nested history can retain an established identity only when all touched states
preserve its path and mode. For one explicit same-mode move on a branch, use
`--branch-move SIDE ID COMMIT` and all three draft pins. Git must show the
destination absent and the source present before that exact edge, and the
same object moved with the source absent afterward. Both sides of the edge
must have continuous path histories. Mode changes, multiple moves and
histories that cannot demonstrate continuity remain held for explicit review.
A move witness is draft evidence, not independent identity authority. The output
is external draft evidence. The ledger, events and receipt publish as one
exact bundle; retries reuse an identical completed bundle and refuse a
partial or conflicting directory. The summary binds the resulting ledger and
merge event bytes by SHA-256. There is no automatic issuance. When independently evidenced sides converge
on the same record, a draft can report both branches; that does not decide
whether the convergent identity is eligible for permanent issuance. The lower-level
`ledger.reconcile()` compares structure only; `reconcile_branches()` is the
native draft-producing owner and verifies the applicable Git lineage first.

For retained or independently reviewed drafts, pass all three expected pins:
`--base-sha256 HASH --left-sha256 HASH --right-sha256 HASH`. This rejects
substituted bytes before merge validation. The receipt records each input
digest and whether its pin was checked. Omitting all three is supported for
legacy draft comparisons but marks the inputs unpinned. Both routes reject
ambiguous JSON before validating the ledger. Neither path grants
identity issuance or admission.

Declare every restoration on a merge side, even when its bytes are unchanged, with
`--restoration SIDE ID PATH DRAFT SHA256` (`left` or `right`). The draft check
requires the pinned intermediate draft to bind the same identity to the
restoration commit and tree, the common record to match its Git retirement, the
restoration to introduce the exact old object and mode, and the restored path
and mode to remain continuous along a linear branch to its verified tip.
An earlier introduction of the same object and mode at that destination on
this branch needs explicit lineage evidence; a pinned later draft cannot
establish that the earlier introduction belonged to a different identity.
A final match without this history, intervening removal, move or mode change,
and competing revisions remain held. Git verifies file history, not owner
approval or durable identity authority.

For a complete linear side, supply `--branch-step SIDE PACKET SUMMARY_SHA256`
in parent-to-child order and all three input draft pins. Each external packet is
the existing output of `advance-ledger-draft`. Reconciliation replays its exact
single-parent snapshot, move and restoration declarations, compares the native
events and resulting ledger bytes, and binds the next edge to that digest. The
last ledger must match the pinned branch tip. This supports a restored identity
being revised, retired and restored again from its latest verified frozen object.
If the side ends retired, only a complete replay can carry its changed
retirement record into the draft merge; a later advance can restore that exact object.
Do not mix replay packets with individual witnesses on the same side. Gaps,
forged transition records and mismatched branch tips remain held.

A bounded merge step can use `--branch-step SIDE PLAN PLAN_SHA256` instead
of a linear packet. The JSON plan has schema `eveos.dex.merge-replay-plan.v1`,
relative `packet` directory, `summarySha256`, relative `left` and `right`
parent draft paths, and `steps` entries with `side`, relative `packet` and
`sha256`. All references stay in the plan directory. Both parents must replay
from the preceding pinned common draft. Recompute and match the native merge
summary, ledger and events; the pinned draft may feed the next linear advance.

Complete native replay now supports up to three merge levels by default
(including the outer merge), with exact pinned replay on both sides at every
level and exact Git parent order (left first, right second). Ordinary
`reconcile-ledgers` needs no feature flag for this capability. The same v1
plan schema is used: a child plan cannot select the mode or budget.
Nested plan references must remain under their plan directory; evidence paths
must be outside the checkout and cannot traverse, redirect through symlinks or
reparse points, or reuse a merge plan, its digest or its merge commit. Every
linear edge and nested merge consumes one unit from the same native 64-step
budget; each branch still permits at most 32 direct steps. Depth four, missing
or substituted evidence, and incomplete deep parent histories are refused.
The ordinary complete-history read-only `assess_merge_packet` and Scorecard
merge-impact routes use the same current verifier. The existing bounded-merge
linear lifecycle range also supports three merge levels within a merge step,
with one shared budget across the entire range. A pure linear range still
requires the linear contract; it does not silently accept merge steps.

`--legacy-two-level-replay` is an explicit historical compatibility mode for
reproducing superseded replay behavior, not the normal complete-history path.
Endpoint-only reconciliation and one-sided historical proofs remain distinct
limited-evidence operations; they do not acquire complete-replay authority.
Partial assessment requires explicit `allow_partial` and marks the other side
`LEGACY_ENDPOINT_ONLY`, with completeness `UNPROVEN`. A failed complete proof
is never retried as a legacy or partial proof. Neither replay mode grants
qualification carry, identity issuance or admission.

A retirement first claimed on one side must bind that branch's exact removal
commit, previous file mode and blob, and uninterrupted path history since the
common record or deterministic branch birth. A tombstone is absent from the
tip tree, so a matching tip inventory alone does not verify it. Complex
retirement histories after moves, type changes or split/merge births remain
held for explicit lineage evidence.

To declare ancestry at birth, repeat `advance-ledger-draft --derived-from BORN_PATH PARENT_ID`
for each parent of that destination. Each parent must be a distinct active
identity in the exact prior draft, and the destination must be a new birth,
not a move or restoration. The native birth event and resulting ledger both
bind the parent set. A complete branch replay (including within a bounded merge
plan) verifies the recorded declaration against the same transition and exact
packet; the standalone simple-birth verifier does not infer ancestry from Git.
Draft structural validity does not independently authorize the claimed ancestry.

A newly active branch identity must bind a deterministic ID to an exact Git
birth and an uninterrupted same-path, same-mode history to the verified tip.
Asserted ancestry or unsupported lineage requires explicit review, even with
pinned draft bytes. A verified simple birth remains draft-only.

To correlate a saved current `plan-index` preview with a later direct linear
commit, pass `--staged-preview <json> <sha256>` to the existing `compare-advisory`
command. It matches the pinned predecessor scorecard and ledger and compares
the provisional index delta against the actual committed Git delta. Candidate
overlap is routing information only; the committed comparison is recomputed and
no provisional identity, review, or qualification is carried. An empty index
or a non-direct successor is reported separately.

When a pinned scorecard includes verified producer cohorts, staged preview and
committed advisory comparison list unchanged cells whose declared assessment inputs or bundled runtime
receipt inputs changed. A historical row lacking projected provenance is
reported as unavailable; a hint is not a carried result or an admission.
On regeneration, supply the exact `--prior-ledger` and
`--prior-scorecard DIRECTORY SHA256` to retain these historical hints for
unchanged cells. This preserves known pending review paths without carrying
current results. Review the existing qualification `--plan` before augmenting
it with every graph candidate: an unverified evidence hint is not a confirmed
contract change. This does not replace any mandatory gate. If the predecessor
scorecard was not supplied, provenance
is reported as not supplied rather than presumed unchanged. Impact reports
mark the historical analyzer unverified when the prior graph is rebuilt;
a rebuilt graph cannot establish that the historical analyzer was unchanged. A verified
retirement or restoration of a bound input persists as a review reason
distinct from an endpoint object change. Narrower or unresolved successor
producer scopes do not discard outstanding historical scopes. Equivalent
input hints can be deduplicated, but a producer result does not close review.
A revised or relocated subject with the same known draft identity retains only
already-pending historical responsibilities, marked as requiring subject review.
A verified move is labeled only from native replay; retirement removes the active
row and reports pending historical scopes separately. None of these hints rebinds
old measurements to current source. Verified retirement can retain a reference
to an incomplete or pending historical producer scope. Children explicitly
born with the retired parent in that replay are navigation candidates, not
inheritors of its obligations, results, or authority. A subject changed in the same step as an
external dependency remains reviewable; an unrelated edit alone is not an owner change.

Use the scorecard relationship queue `independently-reviewed-incomplete-scopes`
for current partial observations and `historical-independent-reassessment` for
pending predecessor work. A cell can appear in both. The cell and comparison
candidate rows expose `independentReassessments` with separate clause, claim,
scope and review pins for each pending or resolved obligation on this edge.
Inspect the matching continuity observation for units and affected inputs.
A comparison without a pinned predecessor may lack an obligation digest.
An interpretation on a reader cell grants no runtime credit to the fixture.

When a prior scorecard is pinned, the native scorecard uses its verified
graph for impact comparison. A changed graph analyzer reopens every cell
with `graph-analyzer-changed`. This alone supplies no evidence that the
supporting tests changed. Without a prior scorecard, both ledger endpoints
are inspected by the installed analyzer and historical analyzer drift is unknown.

Staged candidates list `stagedReviewInputs` for each review touched by
the index, including the exact paths and available prior review pins.
`priorObligationSha256` refers only to the predecessor. Obtain the successor
digest from the committed comparison before requesting reassessment.
Unrelated pending history remains in the predecessor continuity report.

An independent review's complete current scoped observation may optionally
declare `reassesses` as an array of exact historical references
(`reviewSha256`, `scopeFingerprint`, `claimSha256`, `obligationSha256`,
and `rationale`). Use the current pinned proposal's obligation digest;
it changes when verified reasons or unavailable evidence change. Resolution
requires the same draft identity, clause and declared population, and a current
positive or absence pin for every impacted path. Matching names and units do
not prove unchanged meaning; the independent rationale must address it.
Missing/partial scope or an unrelated link cannot close it. An unresolved
independent review becomes dormant when its target retires. Pinned scorecard
successors retain the dormant record and its verified bound dependency changes
outside the active review queue. Mere target removal is not a dependency change.
Only a verified native restoration of that same ID reopens it; a replacement at the
same path receives nothing, and a same-ID endpoint without a replay witness
stays explicitly unverified. A resolved obligation does not reopen merely
because the target returns. Resolved history and its successor witness stay visible. A complete current finding
may still be adverse; resolution neither grants correction authority nor
carries qualification, whole-clause approval, or admission.

From the repository root, replay one committed parent edge into an external
draft (replace FILE, HASH, COMMIT and DIRECTORY with the exact inputs):

```powershell
python -B tools/dex/dex.py advance-ledger-draft --repo . --prior-ledger FILE --prior-sha256 HASH --ref COMMIT --out DIRECTORY
```

Explicit `--move FROM TO` and `--restore ID PATH` use the same
transition rules. An intervening commit or merge must not be collapsed into
an apparent edit. Pin each real parent edge or use the separate merge command;
the resulting receipt has no issuance or publication authority.

## Inspect parallel work before merging

From the repository root, supply three independently retained draft files and their exact SHA-256 values.

    py -3.12 -B tools/dex/dex.py reconcile-ledgers --repo . --preview-conflicts --base-ledger BASE --base-sha256 BASE_SHA --left-ledger LEFT --left-sha256 LEFT_SHA --right-ledger RIGHT --right-sha256 RIGHT_SHA

The command checks each snapshot against Git and verifies the single common base.
It prints one JSON object and writes no packet. Exit zero means the comparison ran.
Inspect conflictCount even on success. DIVERGENT_IDENTITY shows incompatible changes
to one identity. COMPETING_ACTIVE_PATH shows distinct otherwise selected identities
claiming the same exact path. Unresolved choices do not participate in that path count.
Bad bindings, missing pins and incompatible options fail the command.

A clean preview cannot verify intermediate moves, retirements, restorations, the final
tree or review authority. Preserve both histories, settle competing revisions explicitly
and run normal reconciliation on the actual two-parent commit with the required witnesses.


### External permanent identity registration (custody held)

The isolated registration path uses a separate, already provisioned custody database.
It cannot create custody, reuse admission authority, apply an inline postimage, or
issue without the three distinct detached signatures. Do not provision real custody
or invoke registration against real identities until explicitly authorized.

If authorized, the operator independently pins the canonical database path,
the exact bytes of an issuance-custody anchor and its signer file, and the
expected custody head. The anchor schema is
`eveos.dex.issuance-custody-anchor.v1` and binds `registryPath`,
`allowedSignersSha256`, and three distinct `principals` (producer, reviewer,
custodian). These roles sign the identical exact plan in their separate
`eveos-dex-identity-issuance-<role>-v1` OpenSSH namespaces. The custody
database contract is a singleton `custody(singleton, anchor, head)`, beginning
at head `EMPTY` only for independently authorized new custody;
`issuance_receipts(digest PRIMARY KEY, body)`; and
`issued_identities(id PRIMARY KEY, path UNIQUE, oid, mode, receipt)`, with
`receipt` a foreign key to the receipt table. The runner assumes the operator
owns and protects the anchor and database; a digest supplied by the requester
alone does not establish custody.

Each row must explicitly sign its matching draft ancestry acknowledgment:
`RETAINED_DRAFT_SIDECAR` or `UNKNOWN`. The latter does not infer or repair
historical ancestry. The signed plan binds the sidecar digest, the exact
committed snapshot, the ledger digest, the custody anchor and predecessor, and
the bounded external placement reason and justification for every row.
The same transaction retains the exact plan, distinct detached signatures and
signer bytes in the receipt envelope (base64 is transport, not a new digest).
The receipt row key is the SHA-256 of the canonical envelope. Revalidation
can read the envelope, recover the exact signed bytes, verify them against the
operator anchor, and compare the identity rows. Exact head replay checks the
stored envelope and rows instead of issuing again; a stale head is refused.
The ordinary readiness preview still does not approve or apply a placement.

### Inline placement recovery (separate hold)

Inline registration requires an independently authorized anchor that also
specifies the canonical detached checkout as its `inlineCheckoutPath`. The
signed inline plan binds that checkout, exactly one tracked regular source,
its exact pre/postimage hashes, line cap and the standalone-placement review.
It cannot admit unknown ancestry, generated or hash/line-sensitive files,
or unsupported encodings. Route such files through an independently approved
external registration plan instead. Reviewed ASCII LF definition-only Python
and literal-assignment shell are the only implemented inline classes; parser
or grammar continuity does not prove that line or content hashes are unused.

In addition to the external tables, authorized inline custody must provide
`inline_intent(singleton INTEGER PRIMARY KEY, digest TEXT, body BLOB)`. The
runner durably records the signed intent before source replacement. An
outstanding intent blocks any different registration in the same custody.
A retry with the exact signed plan recognizes only the original preimage or
the exact postimage. It completes source replacement if needed and then
commits the receipt, identity and head together while clearing the intent. The inline identity row records the exact postimage Git object.
A foreign working image stops recovery without overwriting it. A process
crash can leave an owned .dex-inline- temporary file; that file grants no
authority and retry relies solely on the signed intent and actual source.

This is a recoverable source/registry protocol, not simultaneous filesystem
and database visibility. Keep the detached checkout exclusive and do not
promote or consume it while intent is pending. The source replacement is a
worktree change, not a Git commit or authority to land. Do not provision real
custody, invoke real registration, or activate enforcement under these
implementation notes.
