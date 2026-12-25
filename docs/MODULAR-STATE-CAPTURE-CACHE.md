# Mutation-aware modular capture

Modular synchronization can reuse serialized sections after a proven AudioFlix-only
config mutation. It does not reuse live config, library objects, or shallow-frozen
snapshots.

## Trust and freshness

- Core storage offers its already-created durable config JSON signature together
  with the complete config delta. Only a nonempty delta containing exclusively
  `audioflix` can create an opaque, single-use receipt.
- The actual mutation event carries that receipt. Unknown scopes, copied/foreign
  receipts, replay, incomplete baselines, remote apply and failed decoding require
  the ordinary complete store capture. A source/reason string alone is not trusted.
- A valid receipt replaces `audioflix` and `audioflixStructure` from the same
  detached serialized AudioFlix value. Other sections remain exact serialized
  fragments from the last trustworthy capture.
- The 60,000 ms full-audit deadline is independent of incremental capture time.
  Incremental mutations cannot postpone it. `forceFresh` bypasses section reuse.
- No debounce, persistence delay, queue authority, timer or visual budget changes
  are part of this cache.

## Payload and identity

The payload is assembled from immutable JSON fragments. Its hash uses those exact
fragments, never another read of live state. Fresh remote states use the same codec.
Root section order is normalized for identity; arrays retain order and nested
`date`, `generatedAt` and `lastUpdated` properties remain volatile.

The identity prefix is `sections-v1:`. This is a sync-content identity, not an
authentication or cryptographic integrity token. An older in-memory hash can cause
an additional synchronization after upgrade; saved backup/state data is unchanged
and needs no migration. The existing accepted-payload-only baseline advancement,
awaited-status identity refresh, rejected-remote guards and failed-save retry rules
remain authoritative.

The fast codec validates JSON without a whole-state replacer walk. Deep but
native-valid snapshots use a native-validated/iterative compatibility path rather
than silently becoming uncapturable.

## Isolated Store representation for detached Constellation

Existing capture and sync stay on v1. The explicit read-only
`captureStateSections({ includeDetachedConstellation: true })` path delegates
to the detached Constellation owner's non-repairing preview. This path produces
Store metadata version 2 and a top-level `constellationDetachedChains` object;
it does not establish native owner readiness or authorize selection.

Legacy v1 omits this field. In v2 an explicit empty object remains represented,
and neither an absent or malformed v2 field nor an unknown version is accepted.
The version-aware transactional codec stores the section in
`_meta/constellation-detached.json` alongside the existing Store version
metadata. The staged file participates in exact readback, generation fencing
and the existing rollback. Older writes cannot downgrade a represented root.
Scoped writes carry the authoritative predecessor forward without exposing or
accepting the field in scoped payloads. A full v2 HTTP load requires an explicit
`X-Eve-Store-Representation: 2` request so an older client cannot partially apply
content it cannot represent. Exact snapshot replacement remains v1-only for
both source and destination. Native selection, adoption and terminal settlement
remain held. Do not open a v2 root to an older server with independent filesystem
write authority.

### Quick Pins representation

An explicit empty pins file keeps pins empty; legacy bookmark flags supply
pins only when the owner file is absent. Valid bookmark, card and folder pin
records round-trip through the Store without qualifying native adoption.
Scoped writes refuse to create a newly missing or ambiguous folder-pin target,
but can remove the folder and its pin together. An unchanged historical orphan
can be retained without repairing it or silently retargeting it.

The read-only native Connections preview requires an exact string entry ID in
the selected bucket. Numeric or padded aliases do not establish a reference;
mixed or ambiguous IDs are held for owner-reviewed migration. The preview
does not rewrite legacy records.

Detached bookmark evidence uses the existing raw owner layout and an exact
fingerprint of a verified disposable Store copy. It neither normalizes legacy
records nor resolves live pins. Bookmark target IDs are global: separate valid
card, folder or workspace locations do not disambiguate a duplicate. A competing
record with contradictory ancestry remains unresolved and is not discarded.
An unsupported legacy layout withholds affirmative identity. A pin ID cannot
supply a bookmark ID. This is an isolated observation, not authority to select,
adopt, repair or settle a Store.
Card and folder observations expose physical workspace, category and folder
components separately, including supported empty cards and bookmark-free folders.
A name containing the legacy delimiter can still describe a physical owner; this
view does not decide whether the current Quick Pins key represents it.

## Verification and rollback

`npm run --silent smoke:modular-state-sync` covers the existing bootstrap,
awaited-mutation, rejected-remote and retry cases plus section trust/TTL/identity
regressions. Asset versions and source attestation include both cache modules and
the mutation-event adapter. Live qualification remains explicit and isolated.

Rollback is a source-code revert to the prior candidate, not a datapack restore.
Never replace user data to roll back this performance optimization.

Serialization and alias-safety references:
[JSON.stringify](https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/JSON/stringify),
[Object.freeze is shallow](https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Object/freeze).

## Verified Implementation Entry Points

- Capture codec, cache, and worker: [modular-state-sync.capture.codec.js](../js/modules/features/modular-state-sync/modular-state-sync.capture.codec.js), [modular-state-sync.capture.cache.js](../js/modules/features/modular-state-sync/modular-state-sync.capture.cache.js), [modular-state-sync.capture.worker.js](../js/modules/features/modular-state-sync/modular-state-sync.capture.worker.js)
- Worker & context contract tests: [modular_state_sync_worker_smoke.mjs](../tools/smoke/modular_state_sync_worker_smoke.mjs), [modular_state_sync_api_context.test.cjs](../tests/modular_state_sync_api_context.test.cjs)
