"""Wave 55B behavioral contracts for tools/dex/runtime_continue.py and runtime_statement_evidence.py."""
from __future__ import annotations

from contextlib import ExitStack
import io
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
DEX_DIR = str(ROOT / "tools" / "dex")
if DEX_DIR not in sys.path:
    sys.path.insert(0, DEX_DIR)

from cell_review import canonical, sha
import runtime_continue as rc
import runtime_launcher as rl
import runtime_statement_evidence as rse


def _build_valid_continue_rows(code, lookup):
    """Build a minimal deterministic orderedEvents list matching runtime_continue.verify_ordered."""
    # Start with offset 4, then 12 FOR_ITER iterations (10 fallthrough UNPACK_SEQUENCE at L214,
    # 1 matching OFFSETS sequence for ARGUMENT), ending with RETURN_CONST.
    unp_offset = next(
        off for off, ins in lookup.items()
        if ins.opname == "UNPACK_SEQUENCE" and ins.positions and ins.positions.lineno == 214
    )
    ret_offset = next(off for off, ins in lookup.items() if ins.opname == "RETURN_CONST")
    rows = [{"frame": 1, "iteration": 0, "offset": 4, "instruction": lookup[4].opname, "args": None}]
    # Iterations 1..10: FOR_ITER then fallthrough UNPACK_SEQUENCE
    for it in range(1, 11):
        rows.append({"frame": 1, "iteration": it, "offset": 158, "instruction": "FOR_ITER", "args": "x"})
        rows.append({"frame": 1, "iteration": it, "offset": unp_offset, "instruction": "UNPACK_SEQUENCE", "args": "x"})
    # Iteration 11: FOR_ITER + exact Continue OFFSETS[:-1], then iteration 12 FOR_ITER (OFFSETS[-1])
    rows.append({"frame": 1, "iteration": 11, "offset": 158, "instruction": "FOR_ITER", "args": rc.ARGUMENT})
    witness = []
    for off, op in zip(rc.OFFSETS[:-1], rc.OPS[:-1]):
        ev = {"frame": 1, "iteration": 11, "offset": off, "instruction": op, "args": rc.ARGUMENT}
        rows.append(ev)
        witness.append(ev)
    end_ev = {"frame": 1, "iteration": 12, "offset": 158, "instruction": "FOR_ITER", "args": rc.ARGUMENT}
    rows.append(end_ev)
    witness.append(end_ev)
    rows.append({"frame": 1, "iteration": 12, "offset": ret_offset, "instruction": "RETURN_CONST", "args": None})
    return rows, witness


class RuntimeContinueContracts(unittest.TestCase):
    def test_inventory_compiler_verify_ordered_env_measurement_and_route(self):
        entry = lambda p: types.SimpleNamespace(path=p, mode="100644", kind="blob", oid="a" * 40)
        exact = {
            rc.OWNER: entry(rc.OWNER),
            rl.OWNER: entry(rl.OWNER),
            rl.SOURCE: types.SimpleNamespace(path=rl.SOURCE, mode="100644", kind="blob", oid=rl.SOURCE_BLOB),
            "tools/dex/runtime_python_trace.py": entry("tools/dex/runtime_python_trace.py"),
            "tools/dex/runtime_statement_evidence.py": entry("tools/dex/runtime_statement_evidence.py"),
        }
        rc.validate_inventory(exact)
        with self.assertRaises(ValueError):
            rc.validate_inventory({k: v for k, v in exact.items() if k != rc.OWNER})

        raw = (ROOT / rc.SOURCE).read_bytes()
        code, lookup = rc.exact_compiler(raw, str(ROOT / rc.SOURCE))
        self.assertEqual(rc.compiler_digest(code), rc.CODE_SHA)

        rows, witness = _build_valid_continue_rows(code, lookup)
        self.assertEqual(len(rc.transfer_matches(rows)), 1)
        typed = {
            "schema": rc.SCHEMA,
            "compilerCodeDigest": rc.CODE_SHA,
            "span": rc.SPAN,
            "orderedEvents": rows,
            "witness": witness,
        }
        events = rc.verify_ordered(raw, typed)
        self.assertTrue(events)

        env = rc.capture_environment({
            "pattern": rc.PATTERN,
            "tests": 1,
            "successfulTests": [rc.IMPORT_NAME],
            "typedContinue": typed,
        })
        env["python"] = rc.PYTHON
        env["platform"] = "Windows-test"

        # verify_receipt_route with mocked git & require_evaluator
        import cohort_populations
        with (
            mock.patch.object(cohort_populations, "require_evaluator"),
            mock.patch("snapshot.git", return_value=raw),
        ):
            route_res = rc.verify_receipt_route(
                ROOT,
                exact,
                [{"path": rc.SOURCE, "revision": rl.SOURCE_BLOB, "events": events}],
                env,
            )
        self.assertEqual(route_res["kind"], "CONTINUE_CONTROL_TRANSFER")
        self.assertFalse(route_res["ordinaryPositionCredit"])

        # verify_measurement
        units = [{"ordinal": i, "kind": "Expr", "line": 1, "column": 0, "endLine": 1, "endColumn": 1, "observation": "UNOBSERVED"} for i in range(1, 258)]
        units[155] = {
            "ordinal": 156, "kind": "Continue",
            "line": rc.SPAN[0], "column": rc.SPAN[1], "endLine": rc.SPAN[2], "endColumn": rc.SPAN[3],
            "observation": "UNOBSERVED",
        }
        self.assertEqual(rc.verify_measurement({"language": "python", "units": units}, {}), "statement-156")

    def test_run_continue_drives_trace_callback_and_produces_typed_witness(self):
        local = ROOT / rc.SOURCE
        raw = local.read_bytes()
        code, lookup = rc.exact_compiler(raw, str(local))
        rows, _witness = _build_valid_continue_rows(code, lookup)
        captured_trace = []

        def fake_settrace(fn):
            if fn is not None:
                captured_trace.append(fn)

        def fake_runner_run(_suite):
            trace_fn = captured_trace[-1]
            # First test non-matching call returns None
            other_frame = types.SimpleNamespace(f_code=types.SimpleNamespace(co_qualname="other", co_filename="x.py"))
            self.assertIsNone(trace_fn(other_frame, "call", None))
            # Now feed matching call + every opcode from rows
            fake_frame = types.SimpleNamespace(
                f_code=code, f_trace_lines=True, f_trace_opcodes=False, f_lasti=0, f_locals={}
            )
            obs = trace_fn(fake_frame, "call", None)
            self.assertTrue(callable(obs))
            for r in rows:
                fake_frame.f_lasti = r["offset"]
                fake_frame.f_locals = {"args": r["args"]}
                obs(fake_frame, "opcode", None)
            return types.SimpleNamespace(wasSuccessful=lambda: True)

        import runtime_python_trace as rpt
        req = {
            "start": str(ROOT / "tools" / "dex"),
            "pattern": rc.PATTERN,
            "sources": [[rc.SOURCE, str(local), sha(raw)]],
        }
        fake_runner = mock.MagicMock()
        fake_runner.run.side_effect = fake_runner_run
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(rc.sys, "gettrace", return_value=None))
            stack.enter_context(mock.patch.object(rc.threading, "gettrace", return_value=None))
            stack.enter_context(mock.patch.object(rc.sys, "settrace", side_effect=fake_settrace))
            stack.enter_context(mock.patch.object(rc.unittest.defaultTestLoader, "loadTestsFromName", return_value=[]))
            stack.enter_context(mock.patch.object(rpt, "discovery_ids", return_value=[rc.IMPORT_NAME]))
            stack.enter_context(mock.patch.object(rpt, "completed_named_outcomes", return_value={rc.IMPORT_NAME: "PASS"}))
            stack.enter_context(mock.patch.object(rc.unittest, "TextTestRunner", return_value=fake_runner))
            out = rc.run_continue(req)
        self.assertEqual(out["pattern"], rc.PATTERN)
        self.assertEqual(out["tests"], 1)
        self.assertIn(rc.SOURCE, out["events"])


class RuntimeStatementEvidenceWave55Contracts(unittest.TestCase):
    def test_fixture_files_working_source_and_node_fixture_modes(self):
        mk = lambda p, oid="b" * 40: types.SimpleNamespace(path=p, mode="100644", kind="blob", oid=oid)
        qp_path = rse.NODE_FIXTURES[rse.QUICK_PINS]
        exact = {
            qp_path: mk(qp_path, "38096f1ee5176f3b0cccfc4529043465e79f52b6"),
            rse.COLLECTOR: mk(rse.COLLECTOR),
            rse.NODE: mk(rse.NODE),
            rc.OWNER: mk(rc.OWNER),
            rl.OWNER: mk(rl.OWNER),
            rl.SOURCE: mk(rl.SOURCE, rl.SOURCE_BLOB),
            "tools/dex/a.py": mk("tools/dex/a.py"),
        }
        self.assertIn(qp_path, rse.fixture_files(rse.QUICK_PINS, exact))
        self.assertIn(rse.PYTHON, rse.fixture_files("dex-renderer-continue-transfer", exact))
        self.assertIn(rse.PYTHON, rse.fixture_files("dex-renderer-direct-launcher", exact))

        # working_source matches LF/CRLF and rejects mismatch
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            (repo / "sample.py").write_bytes(b"a = 1\r\n")
            ent = mk("sample.py")
            with mock.patch.object(rse, "git", return_value=b"a = 1\n"):
                local, live, committed = rse.working_source(repo, ent)
            self.assertEqual(local, repo / "sample.py")
            self.assertEqual(committed, b"a = 1\n")
            with mock.patch.object(rse, "git", return_value=b"a = 2\n"):
                with self.assertRaises(ValueError):
                    rse.working_source(repo, ent)

        # node_fixture covering QUICK_PINS VM, workspace-metadata-settlement with pageCallbacks, and NODE_LAUNCH_FAILURES
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            src_text = "function hi() {\n  return 1;\n}\n"
            src_bytes = src_text.encode("utf-8")
            cb_text = "return 1;"
            cb_start = src_text.index(cb_text)
            cb_end = cb_start + len(cb_text)
            measured_units = {"units": [{"line": 1, "column": 0, "entryExpressions": []}]}

            # 1) workspace-metadata-settlement with pageCallbacks
            wms_path = rse.NODE_FIXTURES["workspace-metadata-settlement"]
            def fake_node_wms(argv, **_kw):
                spec = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
                out_data = {
                    "node": "v24.13.0", "v8": "12.0", "statementPoints": True,
                    "rows": [{"path": wms_path, "ranges": [["BLOCK", 0, len(src_text)]]}],
                    "pageCallbacksByPath": {wms_path: [{"start": cb_start, "end": cb_end, "sha256": sha(cb_text.encode()), "points": [0]}]},
                }
                Path(spec["out"]).write_text(json.dumps(out_data), encoding="utf-8")
                return types.SimpleNamespace(returncode=0, stdout=b"ok")

            with mock.patch.object(rse.subprocess, "run", side_effect=fake_node_wms):
                ranges, rt, cbs, node_ev = rse.node_fixture(
                    repo, "workspace-metadata-settlement",
                    {wms_path: (repo / wms_path, src_bytes, src_bytes)},
                    {wms_path: measured_units}, io.StringIO(),
                )
            self.assertEqual(rt["pageCallbacks"], "chromium-default-world")
            self.assertIn(wms_path, cbs)
            self.assertIn(["POINT", cb_start, cb_start + 1], ranges[wms_path])
            self.assertTrue(node_ev[wms_path])

            # 2) NODE_LAUNCH_FAILURES
            fail_path = rse.NODE_FIXTURES["held-store-launch-refused"]
            def fake_node_fail(argv, **_kw):
                spec = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
                out_data = {"node": "v24.13.0", "v8": "12.0", "statementPoints": True, "rows": [{"path": fail_path, "ranges": []}]}
                Path(spec["out"]).write_text(json.dumps(out_data), encoding="utf-8")
                return types.SimpleNamespace(returncode=1, stdout=b"HELD_STORE_GENERATION_FAIL Executable doesn't exist")

            with mock.patch.object(rse.subprocess, "run", side_effect=fake_node_fail):
                _r2, rt2, _c2, _n2 = rse.node_fixture(
                    repo, "held-store-launch-refused",
                    {fail_path: (repo / fail_path, src_bytes, src_bytes)},
                    {fail_path: measured_units}, io.StringIO(),
                )
            self.assertEqual(rt2["fixtureFault"], "missing-owned-browser-install")

    def test_verify_receipts_across_fixtures_and_acquire_end_to_end(self):
        commit, tree = "c" * 40, "d" * 40
        ledger_hash = "e" * 64
        cid = "cell-1"
        src_path = "tools/dex/sample.py"
        src_bytes = b"x = 1\n"
        oid = "1" * 40
        entry = lambda p, o=oid: types.SimpleNamespace(path=p, mode="100644", kind="blob", oid=o)
        entries = [entry(src_path), entry(rse.COLLECTOR), entry(rse.PYTHON)]
        ledger = {"commit": commit, "tree": tree, "records": [{"id": cid, "path": src_path, "oid": oid, "state": "active"}]}
        measurement = {"language": "python", "state": "MEASURED", "units": [
            {"ordinal": 1, "line": 1, "column": 0, "endLine": 1, "endColumn": 5, "observation": "UNOBSERVED"}
        ]}
        measured = {cid: {"measurement": measurement}}
        events = [[1, 0, 1, 5]]
        observed = {"statement-1": [1, 0, 1, 5]}
        deps = {e.path: e.oid for e in entries}

        # 1) Python fixture receipt verified end-to-end
        py_doc = {
            "schema": rse.SCHEMA, "status": "PASS", "commit": commit, "tree": tree, "ledgerSha256": ledger_hash,
            "fixture": "dex-native", "environment": {"python": "3.12.3", "tests": 1},
            "dependencies": deps,
            "cells": [{
                "id": cid, "path": src_path, "revision": oid, "sourceSha256": sha(src_bytes),
                "events": events, "measurementSha256": sha(canonical(measurement)), "observed": observed,
            }],
        }
        py_raw = canonical(py_doc)
        import cohort_populations
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(rse, "verify_capture_environment"))
            stack.enter_context(mock.patch.object(rse, "git", return_value=src_bytes))
            stack.enter_context(mock.patch.object(rse, "match_python", return_value={1: [1, 0, 1, 5]}))
            stack.enter_context(mock.patch.object(cohort_populations, "require_evaluator"))
            witnesses = rse.verify_receipts(ROOT, entries, ledger, ledger_hash, measured, [(sha(py_raw), py_raw)])
        self.assertEqual(witnesses[cid]["statement-1"][0]["fixture"], "dex-native")

        # 2) qualification:* + storage-browser receipt routes
        import browser_execution_evidence as bee
        import qualification_evidence as qe
        qual_doc = {
            "schema": rse.SCHEMA, "status": "PASS", "commit": commit, "tree": tree, "ledgerSha256": ledger_hash,
            "fixture": "qualification:demo", "environment": {"collector": "python"},
            "qualificationCaptureSha256": "a" * 64, "qualificationReportSha256": "b" * 64,
            "qualificationCaptureUtf8": "{}", "dependencies": deps,
            "cells": py_doc["cells"],
        }
        qual_raw = canonical(qual_doc)
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(qe, "catalog", return_value={"demo": {"sources": [src_path], "collector": "python"}}))
            stack.enter_context(mock.patch.object(qe, "capture_rows", return_value=({"collector": "python"}, {src_path: []})))
            stack.enter_context(mock.patch.object(qe, "registered_dependencies", return_value={rse.PYTHON}))
            stack.enter_context(mock.patch.object(qe, "replay_events", return_value=events))
            stack.enter_context(mock.patch.object(rse, "git", return_value=src_bytes))
            stack.enter_context(mock.patch.object(rse, "match_python", return_value={1: [1, 0, 1, 5]}))
            stack.enter_context(mock.patch.object(cohort_populations, "require_evaluator"))
            w_qual = rse.verify_receipts(ROOT, entries, ledger, ledger_hash, measured, [(sha(qual_raw), qual_raw)])
        self.assertEqual(w_qual[cid]["statement-1"][0]["fixture"], "qualification:demo")

        js_path = "js/app.js"
        js_bytes = b"const a = 1;\n"
        js_entries = [entry(js_path), entry(rse.COLLECTOR)]
        js_ledger = {"commit": commit, "tree": tree, "records": [{"id": cid, "path": js_path, "oid": oid, "state": "active"}]}
        js_meas = {"language": "javascript", "state": "MEASURED", "units": [{"ordinal": 1, "start": 0, "end": 12, "observation": "UNOBSERVED"}]}
        sb_doc = {
            "schema": rse.SCHEMA, "status": "PASS", "commit": commit, "tree": tree, "ledgerSha256": ledger_hash,
            "fixture": "storage-browser", "browserLanes": ["lane1"],
            "environment": {"lane1": {"directInputsSha256": "f" * 64, "initialization": {"ok": True}}},
            "dependencies": {e.path: e.oid for e in js_entries},
            "cells": [{
                "id": cid, "path": js_path, "revision": oid, "sourceSha256": sha(js_bytes),
                "events": [["BLOCK", 0, 12]], "measurementSha256": sha(canonical(js_meas)),
                "observed": {"statement-1": ["BLOCK", 0, 12]},
            }],
        }
        sb_raw = canonical(sb_doc)
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(bee, "inventory", return_value=(
                {"lane1": {"app": js_path}}, {"lane1": {"sha256": "f" * 64}}, {js_path}, lambda _l, _i: None
            )))
            stack.enter_context(mock.patch.object(rse, "git", return_value=js_bytes))
            w_sb = rse.verify_receipts(ROOT, js_entries, js_ledger, ledger_hash, {cid: {"measurement": js_meas}}, [(sha(sb_raw), sb_raw)])
        self.assertEqual(w_sb[cid]["statement-1"][0]["fixture"], "storage-browser")

        # 3) acquire() end-to-end writing execution.json outside repo
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            repo = base / "repo"
            out_dir = base / "out"
            (repo / "tools" / "dex").mkdir(parents=True)
            for p in (src_path, rse.COLLECTOR, rse.PYTHON):
                (repo / p).write_bytes(src_bytes)
            import review_pack_measurement as rpm
            import scorecard
            with ExitStack() as stack:
                stack.enter_context(mock.patch.object(scorecard, "exact_ledger", return_value=(ledger, entries, ledger_hash)))
                stack.enter_context(mock.patch.object(rse, "git", side_effect=lambda _r, *a: b"" if a[0] == "status" else (commit.encode() if a[0] == "rev-parse" else src_bytes)))
                stack.enter_context(mock.patch.object(rpm, "measure_review_scopes", return_value=measured))
                stack.enter_context(mock.patch.object(rse, "python_fixture", return_value=({src_path: events}, {"tests": 1})))
                stack.enter_context(mock.patch.object(rse, "match_python", return_value={1: [1, 0, 1, 5]}))
                stack.enter_context(mock.patch.object(rse, "verify_receipts", return_value={}))
                rse.acquire(repo, base / "ledger.json", base / "acorn.js", "dex-native", [src_path], out_dir)
            self.assertTrue((out_dir / "execution.json").is_file())


if __name__ == "__main__":
    unittest.main()
