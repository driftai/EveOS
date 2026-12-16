# EveOS fixture catalog

Fixtures provision controlled synthetic environments. Tests assert contracts; smokes exercise subsystem behavior. The fixture catalog composes these, without replacing the smoke registry or creating a second runtime service. A fixture is versioned source, not a past PASS receipt.

## Terminal entrypoint

From a clean, explicit EveOS checkout (including a disposable held candidate):

```powershell
python -B tools/fixtures/run.py list
python -B tools/fixtures/run.py plan --capability snapshot
python -B tools/fixtures/run.py run --profile quick --out "$HOME\Downloads\EveOS-Diagnostics\Fixture-Quick-001"
python -B tools/fixtures/run.py run --profile browser --browser-repo "$PWD" --out "$HOME\Downloads\EveOS-Diagnostics\Fixture-Browser-001"
python -B tools/fixtures/run.py run --profile all --allow-heavy --browser-repo "$PWD" --out "$HOME\Downloads\EveOS-Diagnostics\Fixture-All-001"
```

The same entrypoints are registered as `npm run fixture:list`, `npm run fixture:plan -- ...`, `npm run fixture:run -- ...`, and `npm run test:fixture-catalog`. The lightweight catalog regression is part of the existing shared guardrail chain; expensive fixture runs remain explicit.

### Held native selection recovery

After core and knowledge are staged, `EveDataStore.Store.stageReviewedNativeAudio`
accepts `confirmed: true`, `decision: 'stage-native-audio'`, the selected
`id`, backend `generation`, and the schema-2 capsule's `recoveryDigest`.
It rechecks the exact backend root and reviewed bytes, stages a deterministic
local revision above the reviewed and source revisions, and compares both
source Blob bodies in the same IndexedDB transaction that writes the pair,
core config and adoption checkpoint. It resumes localStorage only from an
exact source-to-destination prefix. The packed structural data and hotkey
assignments preserve the reviewed destination, including empty catalogs and
explicit tombstones. An unacknowledged or partially completed stage can be
retried with the same decision and capsule digest.

`EveDataStore.Store.archiveReviewedNativeSelection` takes the same binding with
`decision: 'archive-native-selection'`. It requires completed exact AudioFlix
and knowledge evidence, permits absent or matching known core aliases, and
inserts immutable evidence under the existing eight-record archive limit.
Archive acknowledgment can also be retried. Both operations keep the pending
journal and report `settlementAuthorized: false`. Pending startup and ordinary
write and wipe admission remain fenced. Production activation and hydration
after the journal clears remain separate qualification obligations.

Use a fresh output path for every run. Select one or more `--fixture` IDs or `--capability` tags, or combine them with a profile. `plan` is nonexecuting. Execution selects lanes from the exact committed catalog bytes that the receipt names; the working catalog is not execution authority. The runner uses the checkout containing the runner; a separate clean candidate checkout can use `--browser-repo` solely for its existing Playwright installation. No package download, production server, real datapack, or chat history is needed. Transaction-v3 implementation and the declared existing smoke helpers must be present in that checkout; browser lanes require the existing pinned Playwright version (1.58.2) and Chromium. A missing dependency is a failure, never a skip or PASS.

## Profiles and outcomes

- `quick`: strict conditional selection, small comparable disk profile, literal consumer inventory, and reviewed target selection and commit against disposable roots. Use `python -B tools/fixtures/run.py plan --profile quick` to inspect current membership without running any fixture. The historical `storage.selection.characterize` lane is retained as an explicit historical oracle for the pre-repair backend; it must fail on repaired behavior rather than misrepresent old findings. Exit 3 indicates characterization, not a safety PASS.
- `browser`: registered loopback lanes, independent evidence; actual Store facade uses fixture globals, not full UI. Reload and second-tab checks reopen a document in the active disposable context so origin storage survives. The selection return starts in a separate context, selection-store runs additional clean-target controls in independent contexts, and selection-native reopens a persistent disposable profile after Chromium exits. The runner does not start EveOS production services. Use `python -B tools/fixtures/run.py plan --profile browser` for the current lane list and registered observation counts.
- `crash`: 14 abrupt-process snapshot cases against disposable synthetic datapacks using real storage code. This is not physical power-loss proof.
- `performance`: same 120/13200 bookmark fixture and operation order; 3 MiB synthetic knowledge. Heavy work requires `--allow-heavy`; timing lanes are sequential. Phase timings overlap. Compare matching fixture version, environment, file/operation counts and scan calls; do not infer causation from a single wall-time comparison.
- `all`: all strict current registered fixture capabilities, including conditional selection; excludes the deliberately historical characterization alternative. Any strict selection failure blocks full qualification. Other lanes still run. Additional families should be admitted through catalog, adapter and tests, not archive-local scripts.

Exit 0 = PASS, 1 = failed/blocked, 3 = characterized with unresolved findings. Independent per-lane evidence and a source commit/tree witness are retained in the requested external directory. Never treat a partial `RUNNING` summary as a completed qualification. Keep the existing release, size/growth, registry and publication safeguards. Do not publish the output folder, actual receipts, real context, local paths, or logs.

## Extending fixtures

Every existing smoke, test and qualification run should become an opportunity for DEX to learn about EveOS. Register reusable evidence through [the native DEX adapters](../dex/README.md#runtime-statement-evidence). Preserve the distinction between a pinned input, an entered statement and a passing fixture contract.

### Storage browser inventory

[store-scripts.json](storage/store-scripts.json) owns the script files and URL bindings for the registered Storage browser lanes. The [inventory reader](storage/eveos_storage_fixture_inputs.py) validates the declaration and supplies the same route map to the HTTP fixture and its Git input evidence recorder. The [case registry](storage/browser-contracts.json) declares primary case names. Reload, second-tab and hydration observations have separate ordered checks in the [fixture driver](storage/drive.py).

The inventory has four required fields.

| Field | Contract |
| --- | --- |
| storePaths | Ordered application files mounted as /store/0.js, /store/1.js and so on. Keep dependent files after their prerequisites. |
| browserRoutes | Six script maps named modules, idb, core, library, audio and settings. Registry order is part of initialization. Each declared source path and URL must be canonical and unique. |
| probes | One owned entry script per lane. Store and Store Apply intentionally share store-probe.js, which dispatches on the lane. Core persistence has its own probe and requires the durable loader and readback checks. |
| storeSeed | The owned Store fixture initialization script served at /store-seed.js. |

The generated /probe.js, /store-seed.js and /store/ routes are reserved. The idb group loads /idb-promotion.js followed by /idb.js. Module lanes load their declared implementation scripts in order, set the fixture engine-ready flag, then load /module/api.store.js. Core persistence loads the IndexedDB, core and Library groups before the probe. Selection Store loads the corresponding lane-specific groups, excluding /core/restore-coordinator.js, before the seed, AudioFlix scripts and ordered Store assets, then initializes its module lane. Store and Store Apply load their seed and assets before module initialization. Settings loads /module/core.js before the Settings scripts. The lane probe always runs last.

When changing a lane owner or mandatory script, update the reader, manifest and contract controls together. The catalog suite rejects unknown fields, missing or reordered IndexedDB entries, swapped lane probes and reserved collisions. The browser profile verifies initialization and observable outcomes against the exact checked-in scripts.

Maintain a stable capability ID, explicit version, adapter, cost, expected observations and prerequisite description. Prefer extending existing fixture helpers and smoke contracts over cloning an old runner. Preserve synthetic seeds and scenario meaning when making comparisons; if meaning changes, increment the family version and document the difference. Add negative/positive tests and independent evidence validators. No hidden execution on app startup, no live or personal data, no arbitrary command/URL catalog entries. All fixtures use external temporary data and loopback; use a clean candidate and preserve unrelated work. A held-source consumer must first use native continuity admission with the exact reconstructed source; the catalog cannot reconstruct a held tree or authorize publication. Publish only generic reviewed source and synthetic fixtures after existing qualification gates. Prior fixture evidence is reusable only when source, fixture and environment match; a new agent should discover the catalog directly from the repository.

## Continuous fixture evolution and workload comparability

Measure the same workload after future optimizations without rebuilding the testing apparatus; continuously improve that apparatus and its fixtures as development proceeds. Discover and reuse before creating. Extend the native family when new failure conditions or measurements are discovered, retain the old workload identity and comparison baseline, version changed scenario meaning, and qualify only the affected contracts plus necessary regression guards. Never silently redefine a benchmark or replace a failed assertion with characterization. Storage family v2 expands conditional-selection coverage from 19 to 27 observations and switches quick to strict selection; the disk workload and operation order are unchanged.


## Continuous context rediscovery and reintegration

Before introducing new capability, inspect the existing native registry, relevant owners and historical engineering context. The optional `context` profile enumerates tracked engineering assets and literal storage endpoint/public API symbol references at a clean exact commit. It executes no historical tasks and reads no private runtime data. Inventory PASS means discovery completed, not behavior or deployment qualified. Follow indirect callers to the actual owner before enabling UI mutations. Store family v3 expands consumer inventory without changing the disk workload or strict selection contract; engineering family v1 introduces generic tracked-asset discovery.

Carry relevant findings in the same task package and receipt. Reconcile old claims with newer source/evidence; classify active, completed, superseded, deferred or unverified, name the owner and next bounded proof. Preserve prior evidence and link to authoritative source rather than copying old implementation. Keep private context, receipts, paths, logs and authorization decisions out of published source. Never resurrect closed work, activate held code or expand authority based only on discovery. Upgrade the fixture catalog and canonical documentation as new reusable capabilities are found.

## Context awareness regression and smoke

`npm run test:context-awareness` runs planted omissions, changed/removed assets, cursor disagreement, owner evidence and privacy/retention contracts. `npm run smoke:context-awareness` compares the exact tracked HEAD inventory against its first parent (or reports no baseline for a root commit); it does not infer which assets an agent actually remembers. Both are lightweight shared guardrails. Run the deeper `context` fixture for full consumer/source inventory. These use the same inventory implementation, not a competing index or a second fixture family.

For real awareness comparisons, supply a bounded private JSON input outside the checkout and a fresh external report path:

```powershell
npm run smoke:context-awareness -- --awareness "$HOME\Downloads\EveOS-Diagnostics\ReviewedContext.json" --out "$HOME\Downloads\EveOS-Diagnostics\ContextAwareness-001.json"
```

Input schema 1: `reviewed` is a list of `{path, gitBlob}` from an explicitly reviewed engineering inventory; `authority` and `routing` are either null or `{commit, tree, receiptSha256}`; `claims` is a list of `{id, status, owner:{path,gitBlob}, evidenceSha256}`. Status is active/completed/superseded/deferred/unverified. Owner witnesses are limited to eligible tracked engineering assets. Normalize and verify receipt/checkpoint facts externally before supplying them; this smoke compares the supplied identities, not Library contents or receipt signatures. With no explicit input, cursor status is NOT_SUPPLIED. Findings are review candidates, never automatic reactivation or qualification. Cursor mismatch returns nonzero but writes the report first. No new/changed/removed asset alone fails the smoke. Never auto-mark findings reviewed or replace the prior reviewed inventory with an unreviewed scan. Preserve the input and full report alongside the current task receipt; do not commit private context or reports. The tests verify detection and reject a dropped finding or promoted historical status.

### Storage fixture v4: Settings consumers

`storage.browser.settings` exercises actual Settings scripts and the modular-sync
facade in a disposable browser DOM with synthetic state and real loopback HTTP.
It covers draft isolation, operation feedback, held selection and scoped calls,
explicit full-store snapshot, dirty/stale rejection and byte-level verification.
Run `npm run fixture:run -- --fixture storage.browser.settings --browser-repo <repo> --out <new-external-directory>`.
At v4, the browser profile registered 148 observations across six lanes. The shared
guardrail also runs `npm run smoke:modular-storage-settings-consumer` for offline
consumer contracts, including legacy and file-mode behavior. The existing disk
workloads are unchanged. Cross-root transaction selection, restore UI and
scoped mutations remain held until their separate integration is qualified.

### Reviewed selection and reporter contracts

Storage v5 adds `storage.selection.review`: conditionally review an existing external full-store target, compare its fingerprint and summary, and verify both roots and selection settings remain unchanged. The review is not a switch authorization or a browser apply. Explicit cross-root commit, return to the default root, and durable browser recovery remain separate acceptance boundaries. Lock sidecars and existing active-journal recovery are operational effects, not target datapack writes.

Use `npm run test:reporter-contract` and explicit `node --test --test-reporter=tap` when consuming test verdicts programmatically. Reuse `tools/qualification/reporter_contract.py` to reject missing/duplicated counts and nonpassing verdicts.

### Reviewed selection commit (storage v6)

`storage.selection.commit` exercises explicit target fingerprint and generation checks, default-root return, competing commits, exact data preservation and ambiguous settings persistence. The commit response requires a fresh authoritative load; it is not proof of browser application. Existing low-level conditional path selection remains compatible; the Settings browser cross-root operation remains held until a durable local reconciliation protocol is qualified. No implicit target recovery or root creation.

### Browser selection intent (storage v7)

`storage.browser.selection` qualifies source-wire preservation before a reviewed commit, held local state, authoritative readback, equality-only explicit reconciliation and lost-ACK reload/second-tab recovery. The journal is never auto-cleared or replayed. The internal commit/reconcile methods are not wired into Settings. Actual local target application and cross-tab application ownership remain held.

A source-unchanged readback does not authorize clearing a selection journal after an uncertain dispatch; a late server request could still commit. This state stays held.

### Storage v8 — explicit reviewed local application

The existing selection fixture now exercises separate confirmed local application, origin-wide exclusive Web Locks contention, preservation of post-review edits, partial-apply hold, no automatic retry and independent equality reconciliation. The original wire remains pending after application. Actual Store persistence, uncooperative tabs, insecure origins and uncertain-source settlement are not qualified by the synthetic Store fixture. Existing disk workloads are unchanged.

### Storage v9 — actual Store selection

`storage.browser.selection-store` reuses the existing real Store capture/apply script allowlist, seed, HTTP server and independent root fingerprint witness. It tests selection across a source-only bookmark and config change, full owned-state equality after explicit application, original wire retention and fresh-context no-replay. The new page intentionally seeds globals; this is not production boot persistence or Settings activation. Keep the journal pending; actual durable Store settlement and nonparticipating tabs remain separate. At v9, the browser profile registered 213 observations across eight lanes; disk workloads were unchanged.

### Storage v10 — acknowledged core persistence

The existing core persistence owner separates mutation history from acknowledged storage writes, serializes captures, waits for all section outcomes, and retries identical rejected captures without duplicate mutation history. `smoke:core-data-retry` tests rejection, partial writes, revert, ordering and debounce. `storage.browser.core-persist` uses the actual core storage runtime and IndexedDB, injects one rejected folder write, retries, and checks five raw durable keys on a reload and a second tab without reseeding them. This is core persistence, not full production boot, library persistence or selection settlement. Keep the selection journal until those boundaries are qualified. Disk workload is unchanged.

### Storage v11 — core loader and library owner hydration

Extend the core-persist fixture with the actual core startup loader, Library State/Storage and connection state owner. Verify a rejected library/connection write and explicit retry, replacement of the source bucket, raw IndexedDB contents and new-page hydration without reseeding. Knowledge checks only direct localStorage survival. Core config startup defaults are allowed; the persisted owned values must survive. This is an isolated owner-level qualification, not a full dashboard boot, actual Store-to-durable settlement or provider AudioFlix mirror qualification. Keep selection recovery pending.

### Storage v12 — owner durability witness

Exercise the shared storage queue completion identity and a read-only two-pass raw IndexedDB witness for seven complete core/Library owner keys. Reject incomplete, stale, degraded or fallback-backed snapshots, in-flight owner writes, intervening local enqueues and read failures. Verify fresh-page witness without reseeding. This witness does not certify deferred owner timers, AudioFlix mirrors, knowledge beyond the existing localStorage checks, cross-tab atomicity or full Store settlement. The core lane also checks an interrupted restore after its first core write, with AudioFlix absent: a fresh document reads the exact mixed IndexedDB state and refuses stale expectations, without replay or backend settlement. It must not clear a recovery journal.

### Storage v13 — acknowledged reviewed owner flush

Invoke existing core/config/Library/connection owners, flush deferred saves, reject missing, stale or changed live snapshots and unacknowledged writes, and verify all seven raw keys. The selection fixture exercises the guarded orchestration with an owner stub; the core-persist lane exercises actual owners. No automatic apply or archive, no Settings activation, no full Store or cross-tab atomic settlement claim.

Storage v14 expands the existing `storage.browser.selection-store` lane to 56 observations (353 browser profile total). Real core and Library owners are loaded in the same disposable Store fixture; explicit initial seed only, real owner hydration on fresh pages. Verify independent seven-key target projection, rejected Library acknowledgement and successful explicit retry, selected knowledge key, unchanged root fingerprints and original selection journal. This bounded case changes existing Library entries and removes a bookmark, not arbitrary source-only Library categories or config keys. AudioFlix mirror and production dashboard boot are not qualified; settlement remains held.

Storage v15 extends reviewed selection and integrated Store fixtures to 45 and 75 observations (373 browser total). The explicit `Store.applyReviewedState` path removes source-only config and Library categories before invoking existing full application, requires complete owned sections and actual owners, and never falls back to the legacy merge operation. Verify source-only config, Library and knowledge absence after application and fresh hydration, original wire and unrelated localStorage retention. Ordinary import/scoped apply behavior unchanged; mirror, complete boot and settlement held.

Storage v16 adds the AudioFlix IndexedDB mirror witness and fail-closed selection settlement fence to the existing integrated and synthetic selection lanes (98 and 47 observations; 398 browser total). The isolated mirror key exercises real full/structure writes, refusal, retry, raw/cache mismatch, pending writes, fresh contexts and read-only two-pass verification. A rejected structural write no longer promotes the full generation; a failed full write retains independent topology. Legacy precedence and additive topology remain explicit blockers, not normalized away. The direct journal archive primitive is used only by the isolated synthetic fixture to prepare its return-root lost-ACK scenario; the selection resolver cannot archive on equality or seven-key acknowledgement. No production AudioFlix activation, complete boot, or settlement.

Storage v17 extends the integrated lane to 117 observations (417 browser total). The raw legacy full and packed structural slots are read twice without quarantine or cache preference; mismatch, missing and corrupt bytes hold. Coexisting IndexedDB and legacy copies are independently checked, including fresh mirror restoration. A present AudioFlix runtime (even not ready) blocks reviewed commit and application before mutation; this is a fail-closed prerequisite, not full AudioFlix replacement or settlement. Fixture keys are isolated.

Storage v18 extends the integrated lane to 140 observations (440 browser total). A combined read-only witness brackets two independent IndexedDB verifications with raw legacy checks and local write-epoch checks. Explicit isolated owner writes exercise empty-target transition, split copies, stale topology, drift during verification, full-source backup and fresh recovery. Production AudioFlix selection and settlement remain fenced; this is not atomic cross-tab exclusion, a large-library quota migration or an authorized live replacement.


## Held Store ownership and recovery

### Held native reservation reconciliation

The Store facade loads its native reservation helper before the public Store.
The same script order is required by the standalone Store fixture. Existing
reservation inspection retains its core-only behavior. With
`includeOwners: true`, the inspector compares the original capsule against
two native snapshots of the journal, marker, seven core values and the
AudioFlix mirror pair. It also verifies exact source legacy strings, hotkey
journal and knowledge-plan bytes. The result is read-only evidence.

`Store.reconcileReviewedNativeCore` accepts an explicitly confirmed
`reconcile-native-core` decision with the pending selection ID, destination
generation and recovery digest. It uses the existing exclusive selection lock
while checking fresh root-bound backend authority between the two snapshots,
and refuses owner epoch or local witness drift. It reports source-prepared
or destination-core-staged only while the noncore owners still match source.
Browser storage and HTTP remain separate samples. Startup, adoption, replay,
owner hydration and settlement have their own admission boundaries.


### Selection fixture coverage

Storage v19 runs the pending selection fence and clean target hydration in
independent profiles. Reload and second-tab checks leave the journal and source
evidence intact. Clean target controls copy exact synthetic owner values into
empty profiles and provide a terminal fixture tombstone. The earlier hydration
assertions still run against real owner loaders. This covers the startup
boundary and does not prove that a production selection can reach settlement.
The selection-store lane now requires 155 observations. Legacy selection
refuses an AudioFlix owner both at entry and if it appears during the
async source baseline; the latter check preserves the source generation,
local state and empty selection journal. The separately guarded native
staging entrypoints require a real, unchanged AudioFlix owner and a reviewed
pending selection. The legacy refusal is not authorization to manufacture a
journal or hide the owner for native staging. In the held
legacy-reviewed path, a late Library owner request fails after a changed
bookmark write request succeeds. The transaction abort preserves all seven
durable owner values and the exact pending journal, creates no owner archive,
and makes no extra backend write. The separately reviewed retry succeeds.
This is atomic rollback of one IndexedDB batch, not rollback across phases.


The held native knowledge stage accepts an explicit stage-native-knowledge
decision after the seven-key core is staged. The existing selection lease
and backend authority bind it to the capsule. It inserts a durable checkpoint
against the exact journal, capsule, marker and core records before editing
owned localStorage keys. It applies raw target strings before deleting
source-only keys, preserving unrelated storage. An exact checkpoint permits
resumption across known partial writes. Foreign bytes, early deletions and
missing authority hold. This is a cooperating-owner protocol across separate
storage systems. AudioFlix adoption and terminal settlement remain separate.

The knowledge-plan unit test checks exact mixed-state classification, not
durable recovery. The selection-native browser lane creates the held capsule
through the real reviewed Store route and interrupts removal of a source-only
key after the first target write. It verifies the journal, capsule, marker and
completed write, then reopens the same disposable profile. The same decision
resumes under the same generation; a foreign copy instead holds without being
overwritten or deleted. This is not whole-Store rollback or production
admission.


Storage v20 verifies that the production archive helper declines a pending
selection. The lost-acknowledgement return operation runs from a second
disposable browser profile bound to the same synthetic backend. The original
profile retains the exact pending wire and receives no settlement operation.
The selection lane now requires 52 observations, including reload, second tab,
and pre-journal native refusal on a missing or unverified source witness or an
occupied selection lock. Those refusal controls do not attest real AudioFlix
readiness, successful native staging, or recovery after a process restart.

The isolated `storage.browser.selection-native` lane mounts the actual AudioFlix and
strict Core projection owners. It verifies zero-write refusal, retained journal
after post-commit drift, read-only preview, a genuine capsule and seven-key Core
stage, and five preserved AudioFlix records. A controlled Chromium process restart
checks the same disposable profile and exact durable records, including refusal
on hotkey-only drift. The explicit cold Knowledge route requires a quiet owner,
current lease, exact backend and capsule evidence; it resumes partial progress
after a second process restart and refuses foreign bytes or a changing owner.
The cold AudioFlix stage interrupts a real legacy write, resumes after process
restart, verifies both mirrors and all three legacy records, and refuses foreign
values and prior phases. The exact held archive is idempotent and refuses partial
AudioFlix staging, an incompatible Core alias, or a modeled foreign archive readback. An archive restart verifies ordinary writer exclusion and archive lease isolation without invoking terminal promotion.

### Browser evidence and reuse

Browser PASS receipts record the exact Git object and mode for every served script, plus the declared
runner, catalog, browser assertion and facade entry files. The direct-input digest covers the lane,
inventory and sorted object identities. It changes when any listed dependency changes. The receipt
also records the Python, Node, Playwright and Chromium versions. The ordinary runner seals the named browser
outcomes as `browserReportSha256`. It supplies `executionReportSha256` only for a statement-instrumented
run; the lightweight outcome report does not establish statement execution. Dynamic imports and backend
transitive dependencies still require semantic review, and this digest alone cannot authorize test
reuse or replace a required fresh gate.

## Separate Store and workspace qualification

The held and active Store generation smokes run together with
`npm run --silent smoke:held-store-generation`. The held smoke exercises
the source-backed IndexedDB and reservation owners. The active smoke runs a
disposable authority model with direct, conditional, paired and removal
operations, interrupted succession, delayed writers and a database version
boundary on both HTTP and file origins. The model proves storage separation
across distinct HTTP origins and separate browser contexts for the file entry.
The destination rejects an interrupted controlled copy, preserves the source,
and reopens a committed successor independently of later legacy writes.
The same smoke runs deterministic protocol controls for debugger relocation,
point budgets, invalid offsets, source mismatch and failed resume.
Its versionless access check retains the shared-storage older-client limitation.
Production Store activation requires its own verified authority and writer coverage.

The Workspace metadata settlement smoke runs in fresh file and loopback-origin browser profiles.
It injects a local mirror write refusal after the durable write, checks that offline capture
preserves the original mirror, and proves that only one cooperating context can reconcile
the exact acknowledged bytes. It also verifies that a version change after the
paired durable commit preserves those bytes and the local predecessor, while the
retired page refuses delayed writes and settlement. A reload of the incompatible
revision preserves the local predecessor and refuses new writes. The separate owned
IndexedDB context exercises readonly snapshots, guarded clear, conditional backups and
pair rollback. It also checks empty and malformed metadata, invalid trees and paired
record preservation through a refused write. Using the real metadata writer, the
fixture seeds a successor in a distinct HTTP origin or separate file browser context,
refuses an interrupted destination write, and reopens committed metadata after a later
write in the predecessor. These are owned browser boundaries exercised without a
listening server. Two paths on one origin also retain separate metadata scopes.
That path split shares the origin's browser storage. Production older-client
exclusion requires a distinct protected origin or a managed browser profile
boundary, protocol compatibility, source quiescence, and an authorized transfer.
The scope of these browser mechanisms is defined by the [same-origin policy](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Same-origin_policy).
The migration rehearsal reopens the predecessor and checks its exact snapshot and
receipt before accepting the successor. A second restart verifies the successor's
durable bytes, receipt, and recovered metadata through the ordinary owner.
A write from the old page distinguishes separate storage from sibling paths that
share the physical browser store. The predecessor retains the previous snapshot
after a later write.

For a production cutover, provision the same qualified EveOS build at a distinct
HTTP origin. Use a managed browser profile for the supported file entry. First
verify the complete writer population and watch for pending acknowledgments.
Quiesce the source, seal its data and receipt hashes, and import into the empty
isolated target through its qualified owners. Compare recovered payloads and
their new destination receipts before authorizing startup there. Preserve the
source as the rollback owner. If destination verification fails before it takes
writes, reopen that source at its sealed state. If the destination has accepted
writes, keep both copies held until the accepted changes are reconciled.
Dataset adoption and shrinkage
checks preserve the committed baseline. The application command `EveWorkspaceMetadataGuard.inspectSettlement()`
returns the predecessor, acknowledged payload and durable receipt fingerprints for a recoverable
transition. After reviewing that result, call `EveWorkspaceMetadataGuard.reconcileSettlement({...result, confirmed: true})`.
The retained legacy receipt control exercises both an interrupted write and a
refused reinspection before restoring the exact original acknowledgment.
Inspection checks the durable admission boundary. One readonly IndexedDB
transaction reads the committed metadata and receipt together. The fixture
also checks read-only legacy discovery, malformed legacy data, missing slots,
backup export bytes and denied access to the selection fence.
A later receipt for the same payload requires fresh inspection. A legacy receipt can still be
inspected and settled after reload. Recovery updates the local mirror only.

`npm run --silent smoke:modular-storage-facade` exercises the production HTTP facade on disposable
roots. Compatibility mode refuses access to a selected root with a transaction revision marker
or an interrupted promotion. Legacy backups refuse to write inside those roots. The fixture verifies
unchanged Store and selection bytes while ordinary legacy roots still accept legacy requests.
These checks cover the current server. Older server binaries and clients sharing browser storage
remain outside this boundary.
