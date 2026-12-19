"""Held transaction service and conditional HTTP generation-token codec.

The production facade must select a canonical root before constructing this
service. All participating routes must share its operation boundary. No forced
save or implicit refresh of a stale precondition is provided here.
"""
import hashlib
import json
import os
import re
import stat
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from server_modules.eve_state_store_transaction import (
    Transaction, root_lock, StaleGeneration, UncertainTransaction, require,
    ordinary, regular, stamp, exists, MAX_ENTRIES, MAX_BYTES,
)

GENERATION_HEADER = "X-Eve-Expected-Generation"


def format_generation(value):
    if value is None:
        return "absent"
    require(isinstance(value, dict) and set(value) == {"count", "sha256"}, "Invalid generation")
    require(type(value["count"]) is int and value["count"] >= 0, "Invalid count")
    require(isinstance(value["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", value["sha256"]), "Invalid digest")
    return f"{value['count']}:{value['sha256']}"


def parse_generation(token):
    if token == "absent":
        return None
    require(isinstance(token, str) and len(token) <= 90, "Invalid generation token")
    match = re.fullmatch(r"(0|[1-9][0-9]{0,17}):([0-9a-f]{64})", token)
    require(match is not None, "Invalid generation token")
    return {"count": int(match[1]), "sha256": match[2]}


# v2 is opt-in until the actual facade/client are migrated. The root binding
# distinguishes even empty stores, and a marker committed with the staged
# tree distinguishes successful saves of identical logical data.
REVISION_MARKER = ".eve-generation.json"


def has_transaction_ownership(root):
    """Retain a committed generation or an interrupted promotion for its owner."""
    root = Path(root).resolve()
    return exists(root / REVISION_MARKER) or (
        root.parent.is_dir() and root != root.parent and exists(Transaction(root).control)
    )


def root_binding(root):
    return hashlib.sha256(os.fsencode(os.path.normcase(str(root)))).hexdigest()


def selection_binding(root, selection, epoch):
    """Bind a resolved logical selection and a facade-issued selection epoch.

    Folder/bookmark scope is deliberately held until its resolver is qualified.
    This is a precondition namespace, not authorization or a scoped writer.
    """
    require(isinstance(selection, (tuple, list)) and len(selection) == 5,
            "Invalid selection identity")
    require(all(isinstance(v, str) and len(v) <= 4096 and v == v.strip() for v in selection),
            "Invalid selection identity fields")
    layer, workspace, category, folder, bookmark = selection
    require((layer == "store" and not any(selection[1:])) or
            (layer == "tab" and bool(workspace) and not any(selection[2:])) or
            (layer == "card" and bool(workspace) and bool(category) and not folder and not bookmark),
            "Unsupported or ambiguous selection")
    require(isinstance(epoch, str) and re.fullmatch(r"[0-9a-f]{32}", epoch),
            "Invalid selection epoch")
    identity = ["eve-selection-v3", root_binding(root), list(selection), epoch]
    return "v3:" + hashlib.sha256(json.dumps(identity, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def parse_wire_generation(token):
    if isinstance(token, str) and token.startswith("v3:"):
        match = re.fullmatch(r"v3:([0-9a-f]{64}):(.{1,90})", token)
        require(match is not None, "Invalid selection generation token")
        return "v3:" + match[1], parse_generation(match[2])
    if isinstance(token, str) and token.startswith("v2:"):
        match = re.fullmatch(r"v2:([0-9a-f]{64}):(.{1,90})", token)
        require(match is not None, "Invalid bound generation token")
        return match[1], parse_generation(match[2])
    return None, parse_generation(token)


def write_revision_marker(root):
    ordinary(root)
    with (root / REVISION_MARKER).open("x", encoding="utf-8") as fp:
        json.dump({"schema": 1, "revision": uuid4().hex}, fp, sort_keys=True)
        fp.flush()
        os.fsync(fp.fileno())


def metadata_hint(root):
    """Advisory inventory only; never use this as a save precondition."""
    if not exists(root):
        return None
    records = [("", stamp(ordinary(root)), "directory")]
    pending = [root]; total = 0
    while pending:
        directory = pending.pop(); ordinary(directory)
        with os.scandir(directory) as entries:
            for entry in entries:
                # Windows DirEntry.stat lacks link count and file identity.
                path = Path(entry.path)
                st = path.lstat()
                require(not stat.S_ISLNK(st.st_mode) and not getattr(st, "st_file_attributes", 0) & 0x400,
                        "Redirected observation entry")
                if stat.S_ISDIR(st.st_mode):
                    kind = "directory"; pending.append(path)
                else:
                    require(regular(st), "Nonordinary observation file")
                    kind = "file"; total += st.st_size
                records.append((path.relative_to(root).as_posix(), stamp(st), kind))
                require(len(records) <= MAX_ENTRIES + 1 and total <= MAX_BYTES, "Observation budget exceeded")
    return hashlib.sha256(json.dumps(sorted(records), separators=(",", ":")).encode()).hexdigest()


class TransactionalStore:
    def __init__(self, root, read, status, write, validate, timeout=120, *, bound_generation=False,
                 selection=None, selection_epoch=None):
        self.root = Path(root)
        self.txn = Transaction(self.root)
        self.read_raw = read
        self.status_raw = status
        self.write_raw = write
        self.validate = validate
        self.timeout = timeout
        self.bound_generation = bound_generation
        require((selection is None and selection_epoch is None) or
                (bound_generation and selection is not None and selection_epoch is not None),
                "Selection generation requires bound mode and epoch")
        self._binding = (root_binding(self.root) if selection is None else
                         selection_binding(self.root, selection, selection_epoch))
        self._local = threading.local()
        self._observation = None

    @contextmanager
    def operation(self):
        # Nested dependencies (load then status, or conditional save then status)
        # reuse this instance's outer lock. Different threads/processes exclude.
        if getattr(self._local, "active", False):
            yield
            return
        with root_lock(self.root, self.timeout):
            try:
                if self.txn.recover() != "NO_TRANSACTION":
                    self._observation = None
            except Exception:
                self._observation = None
                raise
            self._local.active = True
            try:
                yield
            finally:
                self._local.active = False

    def startup(self):
        with root_lock(self.root, self.timeout):
            self._observation = None
            return self.txn.recover()

    def poll_observation(self, *, force_audit=False):
        """Metadata hint + at most 60s-old content audit, never an authority token.

        Initial, changed and expired observations perform a full audit. No
        cached fingerprint is used by status(), read(), save() or recovery.
        A failed or unstable audit returns no result and discards the cache.
        """
        with self.operation():
            previous = self._observation
            self._observation = None
            hint = metadata_hint(self.root)
            now = time.monotonic()
            fresh = previous is not None and 0 <= now - previous[2] < 60
            audit = force_audit or not fresh or hint != previous[0]
            if audit:
                digest = self.txn.snapshot(self.root)
                require(metadata_hint(self.root) == hint, "Store changed during observation audit")
                observed_at = time.monotonic()
            else:
                _, digest, observed_at = previous
            self._observation = (hint, digest, observed_at)
            # Opaque, root-bound change hint, deliberately not parse_generation-compatible.
            identity = hashlib.sha256(json.dumps([str(self.root), self._binding, hint, digest], sort_keys=True).encode()).hexdigest()
            return {"changeHint": identity, "integrity": "AUDITED" if audit else "ADVISORY_CACHED",
                    "auditAgeSeconds": max(0, time.monotonic() - observed_at), "savePrecondition": False}

    def status(self):
        with self.operation():
            generation = format_generation(self.txn.snapshot(self.root))
            if self.bound_generation:
                prefix = self._binding if self._binding.startswith("v3:") else f"v2:{self._binding}"
                generation = f"{prefix}:{generation}"
            return dict(self.status_raw(self.root), generation=generation)

    def read(self):
        with self.operation():
            self._observation = None
            # The actual reader normalizes some files. Verify paths before read;
            # the subsequent status dependency must compute its token afterwards.
            self.txn.snapshot(self.root)
            return self.read_raw(self.root)

    def save(self, payload, *, expected, progress_callback=None, checkpoint=lambda phase: None):
        binding, expected_value = parse_wire_generation(expected)
        if binding != (self._binding if self.bound_generation else None):
            raise StaleGeneration("Generation is not bound to this storage mode and root")

        def write_stage(path):
            result = self.write_raw(path, payload, progress_callback)
            if self.bound_generation and result.get("ok") is True:
                write_revision_marker(path)
            return result
        with self.operation():
            self._observation = None
            try:
                result = self.txn.save(
                    write_stage,
                    lambda p: self.validate(p, payload), checkpoint, expected=expected_value,
                )
            except Exception:
                try:
                    self.txn.recover()
                except Exception as exc:
                    raise UncertainTransaction("Recovery held; preserve journal and generations") from exc
                raise
            return dict(result, status=self.status())
