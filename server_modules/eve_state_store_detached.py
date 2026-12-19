"""Full Store detached Constellation representation, never a native adoption permit."""
import json

from server_modules.eve_state_store_transaction import exists, ordinary, read_stable_file, require, stamp

FIELD = "constellationDetachedChains"
FILENAME = "constellation-detached.json"
SCHEMA = "eveos.constellation-detached.v1"
LEGACY_VERSION = 1
DETACHED_VERSION = 2
MAX_REPRESENTATION_BYTES = 64 * 1024 * 1024


def exact_wire(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate Store representation key")
        result[key] = value
    return result


def _nonfinite(_):
    raise ValueError("Nonfinite detached Constellation value")


def _decode(raw, *, detached=False):
    def checked(pairs):
        require(all(key not in ("__proto__", "prototype", "constructor") for key, _ in pairs),
                "Unrepresentable detached Constellation key")
        return _unique(pairs)
    return json.loads(raw, object_pairs_hook=checked if detached else _unique, parse_constant=_nonfinite)


def _read_json(path, *, detached=False):
    before = stamp(ordinary(path, False))
    require(before[2] <= MAX_REPRESENTATION_BYTES, "Store representation exceeds read budget")
    with read_stable_file(path, before, "Store representation replaced", "Store representation changed") as handle:
        data = handle.read(before[2] + 1)
        require(len(data) == before[2], "Store representation changed")
    return _decode(data.decode("utf-8"), detached=detached)


def read_store_metadata(meta_dir):
    path = meta_dir / "store.json"
    return _read_json(path) if exists(path) else {}


def representation_version(metadata):
    require(isinstance(metadata, dict), "Invalid Store metadata")
    version = metadata.get("version", LEGACY_VERSION)
    require(type(version) is int and version in (LEGACY_VERSION, DETACHED_VERSION),
            "Unsupported Store representation version")
    return version


def validate_detached(state):
    version = representation_version(state.get("metadata", {}))
    require((FIELD in state) == (version == DETACHED_VERSION), "Detached Constellation field/version mismatch")
    if version == DETACHED_VERSION:
        require(isinstance(state[FIELD], dict), "Detached Constellation must be an object")
        _decode(exact_wire(state[FIELD]), detached=True)
    return version


def read_detached(meta_dir, store_meta, *, version_aware):
    version = representation_version(store_meta)
    path = meta_dir / FILENAME
    require(exists(path) == (version == DETACHED_VERSION), "Detached Constellation disk/version mismatch")
    if version == LEGACY_VERSION:
        return {}
    require(version_aware, "Detached Constellation requires a version-aware Store")
    payload = _read_json(path, detached=True)
    require(isinstance(payload, dict) and set(payload) == {"schema", "state"}
            and payload["schema"] == SCHEMA and isinstance(payload["state"], dict),
            "Invalid detached Constellation envelope")
    # Re-encode to reject overflow decoded from an otherwise ordinary JSON number.
    exact_wire(payload["state"])
    return {FIELD: payload["state"]}


def write_detached(meta_dir, state):
    if FIELD in state:
        (meta_dir / FILENAME).write_text(exact_wire({"schema": SCHEMA, "state": state[FIELD]}), encoding="utf-8")


def protect_detached_rewrite(root, stage, *, full):
    old_meta = root / "_meta"
    old = read_detached(old_meta, read_store_metadata(old_meta), version_aware=True)
    if FIELD not in old:
        return
    new_meta = stage / "_meta"
    new = read_detached(new_meta, read_store_metadata(new_meta), version_aware=True)
    require(FIELD in new, "Older writer cannot downgrade detached Constellation representation")
    if not full:
        require(exact_wire(old[FIELD]) == exact_wire(new[FIELD]), "Scoped detached Constellation change held")
