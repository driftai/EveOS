"""Wave 31 contracts for tools/dex/runtime_statement_evidence.py and tools/dex/cycle.py."""

from __future__ import annotations

import argparse
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
DEX_DIR = ROOT / "tools" / "dex"
if str(DEX_DIR) not in sys.path:
    sys.path.insert(0, str(DEX_DIR))

import cell_review
import cycle
import runtime_statement_evidence as rse


class RuntimeStatementEvidenceWave31Tests(unittest.TestCase):
    def test_convert_ranges_and_utf16_mapping(self):
        self.assertEqual(rse.utf16_size("ab\u2014c"), 4)
        lf = "const a = 1;\nconst b = 2;\n"
        crlf = lf.replace("\n", "\r\n")
        # Exact identity returns sorted unique tuples
        self.assertEqual(rse.convert_ranges([("BLOCK", 0, 12), ("BLOCK", 0, 12)], lf, lf), [("BLOCK", 0, 12)])
        # CRLF checkout offsets after line 1 shift back by 1 char per CRLF
        b_start_crlf = crlf.index("const b")
        b_end_crlf = b_start_crlf + len("const b = 2;")
        mapped = rse.convert_ranges([("BLOCK", b_start_crlf, b_end_crlf)], crlf, lf)
        b_start_lf = lf.index("const b")
        self.assertEqual(mapped, [("BLOCK", b_start_lf, b_start_lf + len("const b = 2;"))])
        # Mismatched source rejected
        with self.assertRaises(ValueError):
            rse.convert_ranges([("BLOCK", 0, 5)], "other", lf)

    def test_callback_events_origins_and_canonical_callbacks(self):
        source = "function a() {\n  return 1;\n}\nfunction b() { return 2; }\n"
        live = source.replace("\n", "\r\n")
        sub = "function a() {\n  return 1;\n}"
        sub_live = sub.replace("\n", "\r\n")
        start_lf = source.index(sub)
        rec_lf = [{
            "start": start_lf,
            "end": start_lf + len(sub),
            "sha256": cell_review.sha(sub.encode("utf-8")),
            "points": [0, 17],
        }]
        evs = rse.callback_events(rec_lf, source)
        self.assertEqual(evs, [["POINT", start_lf, start_lf + 1], ["POINT", start_lf + 17, start_lf + 18]])

        row = {
            "pageCallbacks": rec_lf,
            "nodeEvents": [["BLOCK", 0, 10]],
            "events": [["BLOCK", 0, 10], *evs],
        }
        rse.require_callback_origins(row, source)

        # Canonicalize CRLF callback back to LF coordinates
        start_live = live.index(sub_live)
        rec_live = [{
            "start": start_live,
            "end": start_live + len(sub_live),
            "sha256": cell_review.sha(sub_live.encode("utf-8")),
            "points": [0],
        }]
        norm = rse.canonical_callbacks(rec_live, live, source)
        self.assertEqual(norm[0]["start"], start_lf)
        self.assertEqual(norm[0]["end"], start_lf + len(sub))
        self.assertEqual(norm[0]["points"], [0])

        # Unordered points rejected
        bad = [{**rec_lf[0], "points": [17, 0]}]
        with self.assertRaises(ValueError):
            rse.callback_events(bad, source)

    def test_match_javascript_mapped_statement_locations_and_read_receipts(self):
        units = [
            {"ordinal": 1, "start": 0, "end": 10, "line": 1, "column": 0, "observation": "REACHABLE"},
            {"ordinal": 2, "start": 12, "end": 20, "line": 2, "column": 0, "entryFunction": [11, 22], "observation": "REACHABLE"},
            {"ordinal": 3, "start": 25, "end": 35, "line": 3, "column": 2, "observation": "REACHABLE"},
            {"ordinal": 4, "start": 40, "end": 55, "line": 4, "column": 2, "entryExpressions": [[42, 4, 4]], "observation": "REACHABLE"},
            {"ordinal": 5, "start": 60, "end": 80, "line": 5, "column": 0, "immediateBranches": [[65, 75]], "observation": "REACHABLE"},
        ]
        events = [
            ["BLOCK", 0, 10],
            ["ENTRY", 11, 22],
            ["POINT", 25, 26],
            ["POINT", 42, 43],
            ["BLOCK", 65, 75],
        ]
        matched = rse.match_javascript(units, events)
        self.assertEqual(set(matched.keys()), {1, 2, 3, 4, 5})
        mapped = rse.mapped({"language": "javascript", "units": units}, events)
        self.assertEqual(sorted(mapped.keys()), [f"statement-{i}" for i in range(1, 6)])

        # Direct unreachable contradiction raises ValueError
        bad_units = [{"ordinal": 1, "start": 0, "end": 10, "observation": "DIRECTLY_UNREACHABLE"}]
        with self.assertRaises(ValueError):
            rse.mapped({"language": "javascript", "units": bad_units}, [["BLOCK", 0, 10]])

        # statement_locations collects 0-indexed (line-1, col) + entryExpressions
        locs = rse.statement_locations(units)
        self.assertIn((0, 0), locs)
        self.assertIn((3, 4), locs)

        # callback_sources + regular + read_receipts pin checks
        self.assertIn("tools/smoke/workspace_metadata_settlement_smoke.cjs", rse.callback_sources("workspace-metadata-settlement"))
        self.assertEqual(rse.callback_sources("held-store-launch-refused"), set())
        with tempfile.TemporaryDirectory() as td:
            p1 = Path(td) / "a.json"
            p2 = Path(td) / "b.json"
            p1.write_bytes(b'{"a":1}')
            p2.write_bytes(b'{"b":2}')
            d1, d2 = cell_review.sha(b'{"a":1}'), cell_review.sha(b'{"b":2}')
            receipts = rse.read_receipts([p1, p2], pins=sorted([d1, d2]))
            self.assertEqual(len(receipts), 2)
            with self.assertRaises(ValueError):
                rse.read_receipts([p1, p2], pins=["0" * 64, "1" * 64])


class DexCycleWave31Tests(unittest.TestCase):
    def test_runnable_commands_tail_and_discover_changed(self):
        self.assertTrue(cycle.is_runnable_test("tests/foo.test.cjs"))
        self.assertTrue(cycle.is_runnable_test("tests/test_bar.py"))
        self.assertFalse(cycle.is_runnable_test("tests/helpers/foo.test.cjs"))
        self.assertFalse(cycle.is_runnable_test("tools/fixtures/test_bar.py"))

        self.assertIn("pytest", cycle.command_for_test("tools/Piano-Auto-Player/tests/test_x.py"))
        self.assertIn("unittest", cycle.command_for_test("tests/test_x.py"))
        self.assertEqual(cycle.command_for_test("tests/a.test.cjs")[:3], ["node", "--test", "--test-reporter=dot"])
        self.assertEqual(cycle._tail("a\n\nb\nc\n", max_lines=2), "b\nc")

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            (base / "tests" / "helpers").mkdir(parents=True)
            (base / "tests" / "helpers" / "shared_helper.cjs").write_text("// helper", encoding="utf-8")
            (base / "tests" / "consumer.test.cjs").write_text("require('./helpers/shared_helper.cjs')", encoding="utf-8")
            self.assertEqual(cycle._helper_consumers(base, ["tests/helpers/shared_helper.cjs"]), ["tests/consumer.test.cjs"])
            self.assertEqual(cycle.discover_changed_tests(base, explicit=["tests/consumer.test.cjs"]), ["tests/consumer.test.cjs"])

    def test_cli_orchestration_happy_path_and_skip_path(self):
        import brief
        import cell_report
        import check_reuse
        import observe_batch
        import usefulness_fast

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            (base / "tests").mkdir()
            (base / "tests" / "sample.test.cjs").write_text("// ok", encoding="utf-8")

            fake_run = {
                "code": 0, "seconds": 0.12, "output": "ok",
                "py": {}, "js": {"js/modules/core/x.js": {1}},
            }
            args = argparse.Namespace(
                repo=str(base), tests=["tests/sample.test.cjs"], since="", recheck=True,
                area=None, jobs=2, no_prune=False, no_cells=False, no_guards=True, verbose=True,
            )
            buf = io.StringIO()
            with mock.patch.object(cycle, "_resolve_flow_parser", return_value=""), \
                 mock.patch.object(check_reuse, "source_witness", return_value="wit-1"), \
                 mock.patch.object(observe_batch, "run_isolated", return_value=fake_run), \
                 mock.patch.object(observe_batch, "persist_batch", return_value={"files": 1, "newlyObserved": 4, "saved": True}), \
                 mock.patch.object(usefulness_fast, "prune_footprints", return_value={"before": 5, "removed": 1, "after": 4}), \
                 mock.patch.object(brief, "active_survivors", return_value=([], {})), \
                 mock.patch.object(cell_report, "cli", side_effect=lambda _a: print("DEX_DEXTERITY 89.0")), \
                 redirect_stdout(buf):
                cycle.cli(args)
            out = buf.getvalue()
            self.assertIn("DEX_CYCLE_TESTS ok=1/1", out)
            self.assertIn("DEX_CYCLE_OBSERVE ok=1/1 files=1 newlyObserved=4 saved=True", out)
            self.assertIn("DEX_CYCLE_PRUNE before=5 removed=1 after=4", out)
            self.assertIn("DEX_CYCLE_RECHECK skipped", out)
            self.assertIn("DEX_DEXTERITY 89.0", out)

            # No changed tests skips test/observe cleanly
            args_empty = argparse.Namespace(
                repo=str(base), tests=[], since="", recheck=False,
                area=None, jobs=1, no_prune=True, no_cells=True, no_guards=True, verbose=False,
            )
            buf2 = io.StringIO()
            with mock.patch.object(cycle, "discover_changed_tests", return_value=[]), \
                 mock.patch.object(cycle, "_resolve_flow_parser", return_value=""), \
                 redirect_stdout(buf2):
                cycle.cli(args_empty)
            self.assertIn("DEX_CYCLE_TESTS skipped", buf2.getvalue())


if __name__ == "__main__":
    unittest.main()
