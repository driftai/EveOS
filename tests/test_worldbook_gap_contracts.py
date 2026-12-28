"""Behavioural contracts for World Book lines the DEX usefulness sample showed
no existing check would notice if they were removed."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WB_ROOT = ROOT / "tools" / "World-Book"
if str(WB_ROOT) not in sys.path:
    sys.path.insert(0, str(WB_ROOT))

from worldbook_runtime.bootstrap import load_runtime  # noqa: E402


class WorldBookGapContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rt = load_runtime()

    def test_reader_library_access_wraps_and_returns_the_operation_result(self):
        rt = self.rt
        calls = []
        original = rt["reconcile_reader_restore"]
        rt["reconcile_reader_restore"] = lambda: calls.append("reconciled")
        try:
            @rt["reader_library_access"]
            def read_shelf(name, *, limit):
                return f"{name}:{limit}"
            self.assertEqual(read_shelf.__name__, "read_shelf")
            self.assertEqual(read_shelf("shelf", limit=3), "shelf:3")
            self.assertEqual(calls, ["reconciled"])
        finally:
            rt["reconcile_reader_restore"] = original

    def test_integration_state_is_created_when_missing_or_malformed(self):
        ensure = self.rt["ensure_integration_state"]
        for state in ({}, {"integrations": "broken"}):
            self.assertIs(ensure(state), True)
            self.assertIsInstance(state["integrations"], dict)
            self.assertEqual(state["integrations"]["applied"], [])

    def test_world_portal_status_reads_stopped_before_any_launch(self):
        rt = self.rt
        saved = {k: rt[k] for k in ("world_portal_health", "world_portal_port_open")}
        rt["world_portal_health"] = lambda: None
        rt["world_portal_port_open"] = lambda: False
        try:
            status = rt["world_portal_status"]()
        finally:
            rt.update(saved)
        self.assertEqual(status["state"], "stopped")
        self.assertIs(status["running"], False)
        self.assertEqual(status["message"], "World Portal is resting.")


if __name__ == "__main__":
    unittest.main()
