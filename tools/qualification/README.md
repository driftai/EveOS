# EveOS qualification entrypoints

This directory contains **durable, tracked acceptance drivers**. Generated evidence belongs under ignored runtime storage (`data/runtime/smoke-results/`) and must never be copied back into Git.

## Bounded timed qualification

The existing timed runner accepts an optional `--wall-limit SECONDS`. That
budget requests cancellation of only the runner's owned children and preserves
completed results in its ordinary `report.json`. In-flight work without an
outcome and work not scheduled are listed separately. The interrupted report
is not release evidence; cleanup can finish after the budget. Omit the option
to retain the default without a wall limit. `--slow-warning` only warns.
Prior timing is optional and is read once per run. Invalid history is ignored;
the same prior timing snapshot supplies progress estimates and the final report.
It does not grant qualification or reuse credit.

## Proportional affected qualification

The native affected selector recognizes the exact, reviewed advisory search and
report owners (and their named tests): a change confined to those files and
documentation requires shared guardrails and full DEX contract discovery, not
generic product FAST. The report is advisory metadata, never a publication or
Genesis health verdict. Unknown paths, changes mixed with runtime, observation,
admission, qualification or product inputs, and unresolved ownership retain the
existing stronger affected route. Existing owner classifications and publication
checks are unchanged; do not treat all DEX files as advisory.

Changes to the affected selector itself or the current asset-owner evidence reader
require fresh FAST and full DEX contracts. Qualification producers (this
directory, package.json and the profile runner) are verified against Git at the
audited head rather than pinned by blob (owner-retired 2026-12-24), so their
edits need no successor generation. Owned fresh FAST runs skip DEX observation
automatically, since they forbid preloads and never carry. The existing repinner reports the
complete current asset-owner tuple's stale bindings on related modifications,
including pins that were already stale before the diff. It prepares diagnostics
only; independently review an exact successor, preserve prior tuples and require
fresh owned FAST audit evidence before advancing that generation.

## Deterministic repository gates

Run these on every development installation before live provider qualification:

```powershell
node tools/setup/eveos_doctor.mjs
node tools/setup/eveos_verify.mjs
```

`eveos_verify` composes repository hygiene, GitHub Actions security, Queue View pointer stability, recovered structural regression contracts, and the canonical deterministic guardrail suite. Live provider acceptance remains opt-in and separate.

## Codex exec bootstrap

The tracked bootstrap keeps the approval policy global, requires the exact branch and
HEAD, uses only `workspace-write`, and never retries an unknown execution outcome.
Its deterministic contract is part of `test:guardrails`.

From the repository root:

```powershell
npm run --silent smoke:codex-exec-bootstrap-contract
```

The installed Windows CLI can be checked without model inference or mission dispatch.

From the repository root:

```powershell
npm run --silent qualify:codex-exec-bootstrap-native
```

An actual mission launch remains explicit. Pass `--expected-head`, keep the mission and
result directory under ignored runtime evidence, and inspect the JSON receipt before any
manual retry. The bootstrap never publishes or grants TLO execution authority.

If an older workstation still contains Lane 3 `.mjs`/`.cjs` drivers under `data/runtime/smoke-results/`, audit them with:

```powershell
node tools/setup/eveos_local_hygiene.mjs
```

For known legacy drivers, follow the [shared retirement procedure](../../docs/REPOSITORY-LAYOUT.md#retiring-known-promoted-drivers). The read-only audit above does not authorize removal.

## Audioflix Lane 3 live acceptance

These tests are opt-in because they use the local managed Spotify helper and require its browser session to already be signed in. Credentials, cookies, profiles, and approval tokens are **never** repository fixtures.

### Recovery / helper restart

```powershell
node tools/qualification/audioflix_lane3_recovery_acceptance.mjs --take-over
```

Covers bounded degraded observation, helper restart with no autoplay, stale playback retirement, manual replay, and backend-state isolation.

### Canonical `file://` entrypoint

```powershell
node tools/qualification/audioflix_lane3_file_acceptance.mjs
```

Covers the canonical file entrypoint, its own visible pairing flow, backend write isolation, pointer Play Group, exact real-helper track identity, first/next-track volume, seek-assisted next-track handoff, real Stop Group resource settlement, explicit pointer replay, and reload/reset sustained idle.

### Full runtime/native matrix

```powershell
node tools/qualification/audioflix_lane3_runtime_acceptance.mjs --native --take-over --input-focus
```

Useful scoped modes are also preserved:

```powershell
node tools/qualification/audioflix_lane3_runtime_acceptance.mjs --native --take-over --http-only --input-focus
node tools/qualification/audioflix_lane3_runtime_acceptance.mjs --native --take-over --recovery-only --input-focus
node tools/qualification/audioflix_lane3_runtime_acceptance.mjs --native --take-over --repeat-probe --input-focus
node tools/qualification/audioflix_lane3_runtime_acceptance.mjs --native --take-over --volume-transition --input-focus
```

The full matrix covers real status/command/volume paths, foreground and genuinely hidden natural completion, repeat on/off, shuffle/current preservation, relay disconnect/reconnect without autoplay, helper restart recovery, HTTP reload/reset, and the file entrypoint.

## Lane 4 scoped reload acceptance

```powershell
node tools/qualification/eveos_lane4_reload_acceptance.mjs --restart
```

Run on Windows with branded Local Control and EveOS web already running in their headed default, other services idle, and the managed Spotify helper stopped. `--restart` explicitly authorizes two web replacements (HTTP and canonical file entrypoints) followed by one scoped Local Control replacement. The driver starts a fresh headed Chromium browser; `--edge` selects Edge and `--headless` is an explicit browser override.

Uses real EveOS markup/CSS, pointer Check updates, 340px toolbar bounds/hit testing, file-origin web-port discovery, fresh process/source identity, replacement ACK/readiness timing, and unchanged preferences/unrelated listener checks. Browser writes are denied except update checks and a single scoped restart request per case. It never starts/stops a child, takes over Spotify, changes browser profiles, or tears down services after a failure. Keep the managed helper stopped throughout the run; an active helper blocks preflight because web restart can restore that dependency.

Full JSON, screenshots and browser diagnostics are saved under ignored `data/runtime/smoke-results/lane4-reload-*/`. This focused gate does not certify Spotify restart, page-reload durability, other child restarts, endurance, or the complete Lane 4 matrix. `--check` validates the write policy without touching endpoints or launching a browser; the gate remains opt-in and outside deterministic `verify`.

Run this gate exclusively, after deterministic tests have finished. Its preference hashes and process identities deliberately reject concurrent lifecycle changes rather than reporting a misleading pass. A failed invariant leaves diagnostics and healthy services available for inspection; do not reset saved state to make the test pass.

Local Control's CLI `--probe` is a read-only, deadline-bounded health check. It must not import service controllers or capture source fingerprints. Full startup and explicit Check updates fingerprint tracked and non-ignored untracked runtime source, including CSS; ignored browser downloads and machine-local configuration are not update candidates. When Git is unavailable, the filesystem fallback conservatively excludes literal root-ignore paths and known cache/runtime directories. It is not a full Git wildmatch/nested-ignore interpreter; use the normal Git checkout for complete ignore semantics and explicitly tracked overrides.

Use the scoped service controls for updates, not a launcher that clears saved child preferences. A scoped Local Control replacement must preserve stopped children. Global Stop smoke fixtures must stub every production stop target before exercising that path; the ephemeral startup smokes must suppress restoration of workstation services.

## Safety and ownership

- Do not run live qualification against an active playback session you do not intend to take over.
- `--take-over` is explicit; omit it when takeover is not intended.
- Qualification creates disposable in-page library fixtures and verifies canonical backend Audioflix state is unchanged.
- Native qualification uses a temporary browser profile. It does not copy or commit the signed-in managed helper profile.
- Ports come from `config/eveos-ports.json`; do not hard-code workstation paths or PIDs.
- Keep reusable qualification code here or in `tools/smoke/` / `tests/`. Keep only generated evidence in `data/runtime/`.

Normal updates should arrive through Git:

```powershell
git pull --ff-only
```

Do not maintain separate downloadable replacement copies of these drivers.

## Mandatory local publication checks (V0.7.5)

Enable the tracked Git hooks once per checkout with `npm run hooks:install`. The
pre-commit hook rejects files over 450 lines and growth beyond the 440-line
headroom gate, alongside existing credential, runtime-asset and extension checks.
The pre-push hook permits only one clean fast-forward update of
`eve/nexus-machine-spaces` to a matching fetched origin SHA, then runs fresh shared
guardrails plus the applicable Spotify handoff and Audioflix mode checks for
the exact push range. Broad or unclassified changes use full repository
guardrails. Neither path replaces affected or full release qualification.
A failing check or changing source blocks publication. Use `git fetch origin`
and inspect remote drift rather than bypassing the hook. `main` remains protected.

Use [affected qualification](../../docs/EVEOS-QUALIFICATION-ENGINE-V3.md#commit-push-and-chat-handoffs)
before committing. Full release qualification is available through `npm run verify`.

Git hooks are local and can be bypassed by `--no-verify`, a different Git
installation/configuration, or direct GitHub API writes. They do **not** replace
server-side branch rules and required CI checks. A future remote enforcement
step must be explicitly configured before claims of unbypassable publication.
