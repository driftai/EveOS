"""Wave 46 HIGH-criticality behavioral contracts for DEX core report, evidence, and scoped review engines."""
from __future__ import annotations

import argparse
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
DEX_DIR = ROOT / "tools" / "dex"
if str(DEX_DIR) not in sys.path:
    sys.path.insert(0, str(DEX_DIR))

import browser_execution_evidence as browser_ev  # noqa: E402
import cell_report  # noqa: E402
import cell_review  # noqa: E402
import governed_subjects  # noqa: E402
import runtime_continue  # noqa: E402
import runtime_statement_evidence as rse  # noqa: E402
import scorecard_scoped  # noqa: E402


class CellReportEngineTests(unittest.TestCase):
    def test_cell_report_helpers_history_rollup_worst_and_cli_views(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            # catch_rates: empty vs populated probes.
            rate_empty, sample_empty = cell_report.catch_rates(base)
            self.assertIsNone(rate_empty)
            self.assertEqual(sample_empty["measured"], 0)
            probes_dir = base / cell_report.PROBES
            probes_dir.mkdir(parents=True)
            rows_p = [
                {"area": "server", "path": "server_modules/a.py", "ordinal": i, "verdict": "KILLED" if i < 12 else "SURVIVED"}
                for i in range(15)
            ]
            (probes_dir / "wave.jsonl").write_text("\n".join(json.dumps(r) for r in rows_p) + "\n", encoding="utf-8")
            rate_fn, sample = cell_report.catch_rates(base)
            self.assertIsNotNone(rate_fn)
            self.assertEqual((sample["measured"], sample["killed"]), (15, 12))
            self.assertGreater(rate_fn("server_modules/a.py"), 0.5)

            # cached_report valid vs corrupt vs mismatched fingerprint.
            csv_path = base / "cells.csv"
            csv_bytes = b"cell,fresh_pct\na.py,90\n"
            csv_path.write_bytes(csv_bytes)
            fp = cell_report.fingerprint(base, "abc123")
            meta = {"fingerprint": fp, "csvSha256": cell_review.sha(csv_bytes), "summary": {"commit": "abc123"}}
            csv_path.with_suffix(".json").write_text(json.dumps(meta), encoding="utf-8")
            c_meta, c_raw = cell_report.cached_report(csv_path, fp)
            self.assertEqual(c_raw, csv_bytes)
            self.assertEqual(cell_report.cached_report(csv_path, "wrong"), (None, None))
            csv_path.with_suffix(".json").write_text("{bad", encoding="utf-8")
            self.assertEqual(cell_report.cached_report(csv_path, fp), (None, None))

            # asset_estimate, observed_reads (repo walk ignored), observed_estimate.
            self.assertIn("percent", cell_report.asset_estimate({"path": "x.css", "evidence": {"referenceContext": {"referencingFiles": 2, "documentationFiles": 0}}}))
            self.assertEqual(cell_report.asset_estimate({"path": "x.json", "evidence": {}}), {})
            self.assertEqual(cell_report.observed_estimate()["priorBasis"], "observed-read")
            fp_path = base / cell_report.EVIDENCE[1]
            fp_path.parent.mkdir(parents=True, exist_ok=True)
            fp_path.write_text(json.dumps({"checks": {
                "focused": {"exit": 0, "files": {"a.js": 1, "b.js": 1}},
                "walk": {"exit": 0, "files": {f"f{i}.js": 1 for i in range(30)}},
                "failed": {"exit": 1, "files": {"bad.js": 1}},
            }}), encoding="utf-8")
            self.assertEqual(cell_report.observed_reads(base, 40), {"a.js", "b.js"})

            # probabilistic: deprecation, legacy, spread, unused_defs, test skip.
            p_dep = cell_report.probabilistic(
                {"path": "js/old.js", "evidence": {"topLevelDefinitions": 4, "unusedCandidateCount": 1}},
                "// @deprecated\nconst a = 1;\nconst b = 2;\n",
                {"duplicatedLines": 1, "peerCount": 2},
            )
            self.assertEqual(p_dep["outdated"], "deprecated:1")
            self.assertEqual(p_dep["spread"], "yes")
            p_leg = cell_report.probabilistic(
                {"path": "js/legacy/foo.js", "category": "test-candidate", "evidence": {}},
                "// @deprecated\nconst x = 1;\n",
                {},
            )
            self.assertEqual(p_leg["outdated"], "yes")
            doc_r = cell_report.documentation_reading({"a.md": {"refs": 3, "stale": ["x"]}}, 2)
            self.assertEqual((doc_r["checkableReferences"], doc_r["staleReferences"]), (3, 1))

            # area_rollup, worst_cells, history & trend_delta.
            sample_rows = [
                {"cell": "server_modules/a.py", "criticality": "HIGH", "fresh_pct": "80.0", "band": "MAINTAINABLE",
                 "sites": "10", "ran_pct": "80.0", "guarded_pct": "70.0", "lines": "20", "dup_lines": "", "outdated": "", "spread": "", "probabilistic_pct": "100.0"},
                {"cell": "server_modules/b.py", "criticality": "CRITICAL", "fresh_pct": "60.0", "band": "NEEDS_ACTION",
                 "sites": "10", "ran_pct": "20.0", "guarded_pct": "15.0", "lines": "20", "dup_lines": "4", "outdated": "yes", "spread": "yes", "probabilistic_pct": "80.0"},
            ]
            roll = cell_report.area_rollup(sample_rows)
            self.assertEqual(roll["server"]["needsAttention"], 1)
            worst = cell_report.worst_cells(sample_rows, 5, area_name="server")
            self.assertEqual(worst[0]["cell"], "server_modules/b.py")

            hist_out = base / "h" / "cells.csv"
            self.assertEqual(cell_report.load_history(hist_out), [])
            self.assertIsNone(cell_report.trend_delta([]))
            s1 = {"commit": "11111111aaaa", "cells": 2, "scored": 2, "bands": {"UNSCORED": 0}, "ran": 50.0,
                  "dexterity": 80.0, "docVitality": 100.0, "dupCells": 1, "outdatedCells": 0, "spreadCells": 0,
                  "probes": 10, "parts": {"life": 75.0, "meanLife": 75.0, "probabilistic": 95.0, "meanProbabilistic": 95.0, "testVitality": 70.0}}
            s2 = {**s1, "commit": "22222222bbbb", "dexterity": 81.5, "ran": 55.0, "parts": {**s1["parts"], "testVitality": 74.5}}
            e1 = cell_report.record_history(hist_out, "fp1", s1)
            e1_dup = cell_report.record_history(hist_out, "fp1", s1)
            self.assertEqual(len(e1), len(e1_dup))
            e2 = cell_report.record_history(hist_out, "fp2", s2)
            delta = cell_report.trend_delta(e2)
            self.assertEqual((delta["dexterity"], delta["ran"]), (1.5, 5.0))

            # CLI views using real cached repo report (no rebuild!).
            parser = argparse.ArgumentParser()
            cell_report.arguments(parser.add_subparsers())
            real_csv = ROOT / cell_report.OUT / "cells.csv"
            if real_csv.exists():
                base_ns = dict(repo=ROOT, ref="HEAD", flow_parser=None, out=real_csv, cell=None, area=None, worst=None, history=False, json=False)
                for extra in ({"history": True, "json": True}, {"history": True}, {"area": "server", "worst": 2}, {"area": "server", "worst": 2, "json": True}, {"json": True}):
                    ns = argparse.Namespace(**{**base_ns, **extra})
                    with redirect_stdout(io.StringIO()) as out:
                        cell_report.cli(ns)
                        self.assertTrue(out.getvalue().strip())
                with self.assertRaises(ValueError):
                    cell_report.cli(argparse.Namespace(repo=ROOT, ref="HEAD", flow_parser=None, out=real_csv, cell=None, area="no-such-area-xyz", worst=None, history=False, json=False))
                with self.assertRaises(ValueError):
                    cell_report.cell_profile(ROOT, "HEAD", [], "no/such/file.py")


class RuntimeEvidenceAndContinueTests(unittest.TestCase):
    def test_rse_ranges_callbacks_matching_and_receipts(self):
        self.assertIn("tools/smoke/workspace_metadata_settlement_smoke.cjs", rse.callback_sources("workspace-metadata-settlement"))
        self.assertEqual(rse.callback_sources("held-store-launch-refused"), set())
        entries = [SimpleNamespace(path="a.py", mode="100644", kind="blob", oid="1" * 40),
                   SimpleNamespace(path="sub", mode="040000", kind="tree", oid="2" * 40)]
        self.assertEqual(list(rse.regular(entries).keys()), ["a.py"])

        # convert_ranges: exact & CRLF->LF mapping (interior CR/LF boundary dropped).
        lf = "ab\ncd\n"
        crlf = "ab\r\ncd\r\n"
        self.assertEqual(rse.convert_ranges([("BLOCK", 0, 2)], lf, lf), [("BLOCK", 0, 2)])
        mapped_r = rse.convert_ranges([("BLOCK", 0, 6), ("POINT", 3, 4), ("POINT", 4, 5)], crlf, lf)
        self.assertIn(("BLOCK", 0, 5), mapped_r)
        self.assertIn(("POINT", 3, 4), mapped_r)
        with self.assertRaises(ValueError):
            rse.convert_ranges([], crlf, crlf + "diff")

        # callback_events, canonical_callbacks, require_callback_origins.
        cb_piece = "cd"
        cb_start = crlf.index(cb_piece)
        rec = [{"start": cb_start, "end": cb_start + 2, "sha256": cell_review.sha(cb_piece.encode()), "points": [0, 1]}]
        norm_cb = rse.canonical_callbacks(rec, crlf, lf)
        self.assertEqual(norm_cb[0]["start"], lf.index(cb_piece))
        cb_ev = rse.callback_events(norm_cb, lf)
        rse.require_callback_origins({"pageCallbacks": norm_cb, "nodeEvents": [["BLOCK", 0, 2]], "events": [["BLOCK", 0, 2], *cb_ev]}, lf)
        with self.assertRaises(ValueError):
            rse.callback_events([{**norm_cb[0], "points": [1, 0]}], lf)

        # match_javascript covers BLOCK, ENTRY, POINT, entryExpressions, immediateBranches + mapped unreachable guard.
        units = [
            {"ordinal": 1, "start": 0, "end": 5, "line": 1, "column": 0, "observation": "OK"},
            {"ordinal": 2, "start": 6, "end": 12, "entryFunction": [6, 12], "line": 2, "column": 0, "observation": "OK"},
            {"ordinal": 3, "start": 13, "end": 20, "line": 3, "column": 0, "observation": "OK"},
            {"ordinal": 4, "start": 21, "end": 30, "entryExpressions": [[24, 4, 3]], "line": 4, "column": 0, "observation": "OK"},
            {"ordinal": 5, "start": 31, "end": 45, "immediateBranches": [[35, 42]], "line": 5, "column": 0, "observation": "OK"},
        ]
        events = [["BLOCK", 0, 5], ["ENTRY", 6, 12], ["POINT", 13, 14], ["POINT", 24, 25], ["BLOCK", 35, 42]]
        m = rse.mapped({"language": "javascript", "units": units}, events)
        self.assertEqual(sorted(m.keys()), [f"statement-{i}" for i in range(1, 6)])
        self.assertEqual(len(rse.statement_locations(units)), 6)
        with self.assertRaises(ValueError):
            rse.mapped({"language": "javascript", "units": [{**units[0], "observation": "DIRECTLY_UNREACHABLE"}]}, [["BLOCK", 0, 5]])

        with tempfile.TemporaryDirectory() as tmp:
            p1 = Path(tmp) / "r1.json"
            p1.write_bytes(b'{"a":1}')
            dig = cell_review.sha(b'{"a":1}')
            recs = rse.read_receipts([p1], pins=[dig])
            self.assertEqual(recs[0][0], dig)
            with self.assertRaises(ValueError):
                rse.read_receipts([p1, p1])

        # runtime_continue pure recognizer, environment & measurement contracts.
        seq = [{"frame": 1, "iteration": 2 if i < 7 else 3, "offset": runtime_continue.OFFSETS[i],
                "instruction": runtime_continue.OPS[i], "args": runtime_continue.ARGUMENT} for i in range(8)]
        self.assertEqual(len(runtime_continue.transfer_matches(seq)), 1)
        with self.assertRaises(ValueError):
            runtime_continue.transfer_matches([{"bad": 1}])
        env_d = runtime_continue.capture_environment({
            "pattern": runtime_continue.PATTERN, "tests": 1,
            "successfulTests": [runtime_continue.IMPORT_NAME], "typedContinue": {"ok": True},
        })
        self.assertEqual(env_d["continueRoute"], runtime_continue.ROUTE)
        meas_units = [{"ordinal": i, "kind": "Pass", "line": 1, "column": 0, "endLine": 1, "endColumn": 4, "observation": "OK"} for i in range(257)]
        meas_units[156] = {"ordinal": 156, "kind": "Continue", "line": 213, "column": 20, "endLine": 213, "endColumn": 28, "observation": "OK"}
        self.assertEqual(runtime_continue.verify_measurement({"language": "python", "units": meas_units}, {}), "statement-156")
        with self.assertRaises(ValueError):
            runtime_continue.verify_measurement({"language": "python", "units": meas_units}, {"statement-156": [213]})


class BrowserEvidenceAndScopedAttestationTests(unittest.TestCase):
    def test_browser_evidence_helpers_and_scoped_attestation_preview(self):
        # browser_execution_evidence pure contracts.
        ident = browser_ev.fixture_intake_identity(ROOT, "HEAD")
        self.assertIn(ident["scope"], {"SNAPSHOT_EXACT_INTERPRETATION", "CROSS_REVISION_INTERPRETATION_ONLY"})

        raw_lf = b"const a = 1;\nconst b = 2;\n"
        raw_crlf = b"const a = 1;\r\nconst b = 2;\r\n"
        self.assertEqual(browser_ev.running_text(raw_lf, cell_review.sha(raw_lf)), (raw_lf.decode(), raw_lf.decode()))
        self.assertEqual(browser_ev.running_text(raw_lf, cell_review.sha(raw_crlf))[0], raw_crlf.decode())
        with self.assertRaises(ValueError):
            browser_ev.running_text(raw_lf, "0" * 64)

        bom_src = b"\xef\xbb\xbfconst x = 1;\nconst y = 2;"
        dec = bom_src[3:]
        obs = {
            "leadingUtf8Signature": True, "rawSha256": cell_review.sha(bom_src), "rawBytes": len(bom_src),
            "decodedSha256": cell_review.sha(dec),
            "independentSameUrlWire": {"status": 200, "media": "text/javascript; charset=utf-8", "size": len(bom_src), "sha256": cell_review.sha(bom_src)},
            "browserResponse": {"status": 200, "resourceType": "script", "sameMainFrame": True, "digest": cell_review.sha(dec), "bytes": len(dec)},
            "cdp": {"sha256": cell_review.sha(dec), "scriptId": "42", "executionContextId": 3, "mainDefaultContext": True,
                    "start": [0, 0], "end": [1, 12], "sourceMap": False, "utf16Length": len(dec.decode()), "parsedLength": len(dec.decode()),
                    "relation": "EXACT_SINGLE_LEADING_BOM_REMOVAL"},
        }
        pair = browser_ev.signature_source_pair(bom_src, obs)
        self.assertEqual(pair["relation"], "EXACT_SINGLE_LEADING_BOM_REMOVAL")

        report_json = json.dumps({
            "lane": "selection-native", "status": "QUALIFIED", "pageErrors": [],
            "rows": [{"name": "c1", "pass": True}],
            "reload": {"status": "QUALIFIED", "rows": [{"name": "c2", "pass": True}]},
            "hydration": {"secondTab": {"status": "QUALIFIED", "rows": [{"name": "h1", "pass": True}]}},
            "requestContainment": {"phases": []}, "initialScriptResponses": [],
        }).encode("utf-8")
        out = browser_ev.named_outcomes(report_json, "selection-native", ["c1", "c2"], 3,
                                        containment=lambda _r: {"ok": True}, initial_responses=lambda _r: {"ok": True})
        self.assertEqual(out["phases"]["reload"], ["c2"])
        self.assertEqual(browser_ev.native_initial_script_responses(ROOT, {"lane": "selection-native"}, {"lane": "selection-native"})["scope"],
                         "UNAVAILABLE_NO_INITIAL_SCRIPT_RESPONSES")
        self.assertEqual(browser_ev.historical_browser_fixtures(ROOT, SimpleNamespace(summary={}), SimpleNamespace())["state"],
                         "NO_HISTORICAL_BROWSER_FIXTURE")

        # scorecard_scoped._attestation_preview full valid tuple + actor/interval guards.
        commit, tree = "a" * 40, "b" * 40
        h1, h2, h3 = "1" * 64, "2" * 64, "3" * 64
        logs = {"healthy": b"ok1", "wrong-cell": b"fail1", "restored": b"ok2"}
        log_shas = {k: cell_review.sha(v) for k, v in logs.items()}
        scope = {"commit": commit, "tree": tree, "cell": scorecard_scoped.CELL, "entry": governed_subjects.TEST_PATH,
                 "testSourceGitBlob": "c" * 40, "ledgerSha256": h1, "scopedArtifactSha256": h2, "bindingSha256": h3}
        readback = {
            "schema": "eveos.dex.scoped-governed-intake.v2", "result": "UNKNOWN", "sensitivity": "NOT_SETTLED",
            "globalScorecard": False, "assessmentPerformed": False, "scope": scope, "scopeSha256": "4" * 64, "referenceSha256": "5" * 64,
            "namedCase": {"case": governed_subjects.CASE, "entry": governed_subjects.TEST_PATH,
                          "namedExecution": "CONFIRMED_RETAINED_DEX_NAMED_PASS",
                          "namedReceipt": {"reportSha256": "6" * 64, "artifactSha256": "7" * 64}},
            "recordedControl": {"recordedSensitivity": "DETECTED", "independentDecision": False,
                                "controlRunLogSha256": log_shas, "healthySourceSha256": "8" * 64, "controlSourceSha256": "9" * 64},
        }
        control_doc = {
            "candidate": commit, "tree": tree, "scopeSha256": "4" * 64, "maintainedCase": governed_subjects.CONTROL_NAME,
            "testSourceGitBlob": "c" * 40, "testSourceSha256": "d" * 64, "cell": scorecard_scoped.CELL, "independentDecision": False,
            "runs": {
                "healthy": {"ownerSha256": "8" * 64, "logSha256": log_shas["healthy"]},
                "wrong-cell": {"ownerSha256": "9" * 64, "logSha256": log_shas["wrong-cell"]},
                "restored": {"ownerSha256": "8" * 64, "logSha256": log_shas["restored"]},
            },
        }
        control_raw = cell_review.canonical(control_doc)
        stamps = [("2027-01-01T00:00:00+00:00", "2027-01-01T00:00:05+00:00"),
                  ("2027-01-01T00:00:06+00:00", "2027-01-01T00:00:10+00:00"),
                  ("2027-01-01T00:00:11+00:00", "2027-01-01T00:00:15+00:00")]
        records = {}
        for idx, lbl in enumerate(("healthy", "wrong-cell", "restored")):
            chg = lbl == "wrong-cell"
            records[lbl] = {
                "candidate": commit, "tree": tree, "exactScopeSha256": "4" * 64, "scopeArtifactSha256": h2,
                "ledgerSha256": h1, "caseSourceSha256": "d" * 64, "ownerSha256": "9" * 64 if chg else "8" * 64,
                "logSha256": log_shas[lbl], "exitCode": 1 if chg else 0,
                "logicalArgv": ["-B", "-m", "unittest", "-v", governed_subjects.CONTROL_NAME],
                "gitStatusSha256": cell_review.sha(b" M tools/dex/clause_evidence.py\0" if chg else b""),
                "started": stamps[idx][0], "finished": stamps[idx][1],
            }
        cmd_raw = cell_review.canonical({"candidate": commit, "tree": tree, "scopeSha256": "4" * 64, "exactReadback": True,
                                         "mutationRestored": True, "globalAssessment": False, "independentlyAccepted": False,
                                         "qualification": False, "records": records})
        cmd_pin = cell_review.sha(cmd_raw)
        evidence = {"commit": commit, "tree": tree, "cell": scorecard_scoped.CELL, "entry": governed_subjects.TEST_PATH,
                    "case": governed_subjects.CONTROL_NAME, "testSourceGitBlob": "c" * 40, "testSourceSha256": "d" * 64,
                    "ledgerSha256": h1, "scopeSha256": "4" * 64, "scopedArtifactSha256": h2, "bindingSha256": h3,
                    "reportSha256": "6" * 64, "sidecarSha256": "7" * 64, "referenceSha256": "5" * 64,
                    "controlSha256": cell_review.sha(control_raw), "commandObservationsSha256": cmd_pin, "logs": log_shas}
        dec_raw = cell_review.canonical({"schema": "eveos.dex.scoped-command-attestation-review-preview.v1",
                                         "decision": "ACCEPT_BOUNDED_COMMAND_ATTESTATION", "producer": "astro",
                                         "reviewer": "nova", "evidence": evidence, "issuedAt": "2027-01-01T00:00:20+00:00"})
        dec_pin = cell_review.sha(dec_raw)
        preview = scorecard_scoped._attestation_preview(readback, control_raw, logs, cmd_raw, cmd_pin, dec_raw, dec_pin,
                                                        {"producer": "astro", "reviewer": "nova"})
        self.assertEqual(preview["commandObservations"], "EXACT_RECORDED_TUPLE_VERIFIED")
        with self.assertRaises(ValueError):
            scorecard_scoped._attestation_preview(readback, control_raw, logs, cmd_raw, cmd_pin, dec_raw, dec_pin,
                                                  {"producer": "astro", "reviewer": "astro"})
        with self.assertRaises(ValueError):
            scorecard_scoped.construct(ROOT, "bad", "x", h1, tree, {}, {})


if __name__ == "__main__":
    unittest.main()
