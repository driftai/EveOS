"""Held transaction service and conditional HTTP generation-token codec.

The production facade must select a canonical root before constructing this
service. All participating routes must share its operation boundary. No forced
save or implicit refresh of a stale precondition is provided here.
"""
import re
import threading
from contextlib import contextmanager
from pathlib import Path

from server_modules.eve_state_store_transaction import (
    Transaction, root_lock, StaleGeneration, UncertainTransaction, require,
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


class TransactionalStore:
    def __init__(self, root, read, status, write, validate, timeout=120):
        self.root = Path(root)
        self.txn = Transaction(self.root)
        self.read_raw = read
        self.status_raw = status
        self.write_raw = write
        self.validate = validate
        self.timeout = timeout
        self._local = threading.local()

    @contextmanager
    def operation(self):
        # Nested dependencies (load then status, or conditional save then status)
        # reuse this instance's outer lock. Different threads/processes exclude.
        if getattr(self._local, "active", False):
            yield
            return
        with root_lock(self.root, self.timeout):
            self.txn.recover()
            self._local.active = True
            try:
                yield
            finally:
                self._local.active = False

    def startup(self):
        with root_lock(self.root, self.timeout):
            return self.txn.recover()

    def status(self):
        with self.operation():
            generation = format_generation(self.txn.snapshot(self.root))
            return dict(self.status_raw(self.root), generation=generation)

    def read(self):
        with self.operation():
            # The actual reader normalizes some files. Verify paths before read;
            # the subsequent status dependency must compute its token afterwards.
            self.txn.snapshot(self.root)
            return self.read_raw(self.root)

    def save(self, payload, *, expected, progress_callback=None, checkpoint=lambda phase: None):
        expected_value = parse_generation(expected)
        with self.operation():
            if expected_value != self.txn.snapshot(self.root):
                raise StaleGeneration("Generation changed; reload and resolve conflict")
            try:
                result = self.txn.save(
                    lambda p: self.write_raw(p, payload, progress_callback),
                    lambda p: self.validate(p, payload), checkpoint,
                )
            except Exception:
                try:
                    self.txn.recover()
                except Exception as exc:
                    raise UncertainTransaction("Recovery held; preserve journal and generations") from exc
                raise
            return dict(result, status=self.status())
