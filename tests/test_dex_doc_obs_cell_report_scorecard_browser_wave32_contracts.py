"""Wave 32 contracts: documentation_observations, cell_report, browser_execution_evidence & scorecard_scoped."""

from __future__ import annotations

import argparse
import hashlib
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

import browser_execution_evidence as bee
import cell_report
import cell_review
import documentation_observations as doc_obs
import scorecard_scoped as ss


class DocumentationObservationsWave32Tests(unittest.TestCase):
    def test_cli_option_extractors_and_command_references(self):
        self.assertEqual(doc_obs.selector_chain("cells --area js"), ("cells",))
        self.assertEqual(doc_obs.selector_chain("alpha beta --flag"), ("alpha", "beta"))
        self.assertEqual(doc_obs.documented_long_options("--repo foo --json -- --ignored"), {"--repo", "--json"})
        self.assertIsNone(doc_obs.documented_long_options("--bad $VAR"))

        # Guarded module options with literal loop
        guarded_src = (
            "import argparse\n"
            "if __name__ == '__main__':\n"
            "    p = argparse.ArgumentParser()\n"
            "    p.add_argument('--verbose')\n"
            "    for k in ('repo', 'out'):\n"
            "        p.add_argument('--' + k)\n"
            "    a = p.parse_args()\n"
        )
        flags, exhaustive, abbrev = doc_obs.literal_cli_options(guarded_src)
        self.assertEqual(flags, {"--verbose", "--repo", "--out"})
        self.assertFalse(exhaustive)
        self.assertTrue(abbrev)

        # Subparser literal CLI options + choices + forwarding
        sub_src = (
            "import argparse\n"
            "p = argparse.ArgumentParser(allow_abbrev=False)\n"
            "sub = p.add_subparsers(dest='cmd', required=True)\n"
            "c1 = sub.add_parser('run', help='Run it')\n"
            "c1.add_argument('--mode', choices=['fast', 'full'], type=str)\n"
            "c1.add_argument('--limit', type=int)\n"
            "p.parse_args()\n"
        )
        flags2, exh2, abbrev2 = doc_obs.literal_cli_options(sub_src, ("run",))
        self.assertEqual(flags2, {"--help", "--mode", "--limit"})
        self.assertTrue(exh2)
        self.assertTrue(abbrev2)

        # Main CLI prefix extraction
        main_src = (
            "import argparse\nfrom pathlib import Path\n"
            "def main():\n"
            "    p = argparse.ArgumentParser()\n"
            "    p.add_argument('--dir', type=Path)\n"
            "    p.parse_args()\n"
            "if __name__ == '__main__':\n"
            "    main()\n"
        )
        flags3, _, _ = doc_obs.literal_cli_options(main_src)
        self.assertIn("--dir", flags3)

        # command_references with > COMMAND_LIMIT triggers deferred owner entries
        exact = {f"tools/s{i}.py": {"mode": "100644"} for i in range(15)}
        lines = [f"`python -B tools/s{i}.py --verbose`" for i in range(14)]
        refs = doc_obs.command_references(lines, exact, lambda _p: guarded_src, document="docs/guide.md")
        self.assertTrue(any(r.get("observed") == ["--verbose"] for r in refs))
        self.assertTrue(any(r.get("subject") == "cli-documentation-population" for r in refs))

        # resolve_destination handles root-relative, relative & URL-encoded spaces
        self.assertEqual(doc_obs.resolve_destination("docs/a.md", "/tools/dex/dex.py#top"), ("tools/dex/dex.py", "top"))
        self.assertEqual(doc_obs.resolve_destination("docs/sub/a.md", "../b%20c.md"), ("docs/b c.md", ""))


class CellReportWave32Tests(unittest.TestCase):
    def test_probabilistic_rollup_worst_history_and_cli_views(self):
        prob = cell_report.probabilistic(
            {"path": "js/legacy/foo.js", "category": "source-candidate", "evidence": {"topLevelDefinitions": 10, "unusedCandidateCount": 2}},
            "const a = 1;\n// @deprecated old\nconst b = 2;\n",
            {"duplicatedLines": 1, "peerCount": 2},
        )
        self.assertEqual(prob["spread"], "yes")
        self.assertTrue(prob["outdated"])
        self.assertLess(prob["probabilistic_pct"], 100.0)

        rows = [
            {"cell": "js/modules/core/a.js", "criticality": "CRITICAL", "state": "active", "fresh_pct": "60.0", "band": "MAINTAINABLE", "evidence": "DIRECT", "basis": "observed", "sites": "100", "ran_pct": "50.0", "guarded_pct": "45.0", "lines": "80", "dup_lines": "5", "unused_defs": "", "outdated": "", "spread": "", "probabilistic_pct": "93.8", "dup_peers": "", "doc_stale": ""},
            {"cell": "js/modules/core/b.js", "criticality": "HIGH", "state": "active", "fresh_pct": "95.0", "band": "FULLY_FRESH", "evidence": "DIRECT", "basis": "observed", "sites": "100", "ran_pct": "90.0", "guarded_pct": "88.0", "lines": "50", "dup_lines": "", "unused_defs": "", "outdated": "", "spread": "", "probabilistic_pct": "100.0", "dup_peers": "", "doc_stale": ""},
        ]
        rollup = cell_report.area_rollup(rows)
        self.assertIn("js/modules", rollup)
        self.assertEqual(rollup["js/modules"]["dupCells"], 1)
        worst = cell_report.worst_cells(rows, 1, area_name="js/modules")
        self.assertEqual(worst[0]["cell"], "js/modules/core/a.js")

        with tempfile.TemporaryDirectory() as td:
            out_csv = Path(td) / "cells.csv"
            summary1 = {
                "commit": "1" * 40, "cells": 2, "scored": 2, "bands": {"MAINTAINABLE": 1, "FULLY_FRESH": 1},
                "parts": {"life": 77.5, "meanLife": 77.5, "probabilistic": 96.0, "meanProbabilistic": 96.0, "testVitality": 66.5},
                "ran": 70.0, "dexterity": 80.0, "docVitality": 100.0, "dupCells": 1, "outdatedCells": 0, "spreadCells": 0, "probes": 15,
                "areas": rollup, "docEvidence": {"measuredDocuments": 1, "markdownFiles": 1, "checkableReferences": 2, "staleReferences": 0},
                "probeEvidence": {"measured": 15, "killed": 14, "sampleInterval": (0.7, 0.99)},
                "overlapEvidence": {"currentVisiblePairs": 0, "currentStates": {}, "historicalConsolidationContexts": 0},
            }
            h1 = cell_report.record_history(out_csv, "fp1", summary1)
            self.assertEqual(len(h1), 1)
            # Idempotent same fingerprint/commit
            self.assertEqual(len(cell_report.record_history(out_csv, "fp1", summary1)), 1)
            summary2 = dict(summary1, commit="2" * 40, dexterity=82.5, ran=75.0, parts={**summary1["parts"], "testVitality": 72.0})
            h2 = cell_report.record_history(out_csv, "fp2", summary2)
            delta = cell_report.trend_delta(h2)
            self.assertEqual(delta["dexterity"], 2.5)
            self.assertEqual(delta["ran"], 5.0)

            # Write matching cached CSV/JSON pair and exercise cli --history, --area, --json
            csv_bytes = (",".join(cell_report.COLUMNS) + "\n" + "\n".join(
                ",".join(str(r[c]) for c in cell_report.COLUMNS) for r in rows
            ) + "\n").encode("utf-8")
            out_csv.write_bytes(csv_bytes)
            out_csv.with_suffix(".json").write_text(json.dumps({
                "fingerprint": "fp2", "csvSha256": hashlib.sha256(csv_bytes).hexdigest(), "summary": summary2
            }), encoding="utf-8")
            meta, raw = cell_report.cached_report(out_csv, "fp2")
            self.assertEqual(raw, csv_bytes)
            self.assertIsNone(cell_report.cached_report(out_csv, "wrong-fp")[0])

            fake_proc = mock.Mock(stdout="2" * 40 + "\n")
            with mock.patch("subprocess.run", return_value=fake_proc), \
                 mock.patch.object(cell_report, "fingerprint", return_value="fp2"), \
                 mock.patch("capability_continuity.refresh_live"):
                for extra in ({"history": True}, {"area": "js/modules", "worst": 1}, {"json": True}):
                    buf = io.StringIO()
                    ns = argparse.Namespace(repo=Path(td), ref="HEAD", flow_parser=None, out=out_csv,
                                            cell=None, area=None, worst=None, history=False, json=False)
                    for k, v in extra.items():
                        setattr(ns, k, v)
                    with redirect_stdout(buf):
                        cell_report.cli(ns)
                    self.assertTrue(buf.getvalue().strip())


class BrowserEvidenceAndScorecardScopedWave32Tests(unittest.TestCase):
    def test_signature_source_pair_and_named_outcomes(self):
        decoded = "const x = 1;\nconst y = 2;"
        source = b"\xef\xbb\xbf" + decoded.encode("utf-8")
        raw_sha, dec_sha = cell_review.sha(source), cell_review.sha(source[3:])
        utf16_len = len(decoded.encode("utf-16-le")) // 2
        obs = {
            "leadingUtf8Signature": True, "rawSha256": raw_sha, "rawBytes": len(source), "decodedSha256": dec_sha,
            "independentSameUrlWire": {"status": 200, "media": "text/javascript; charset=utf-8", "size": len(source), "sha256": raw_sha},
            "browserResponse": {"status": 200, "resourceType": "script", "sameMainFrame": True, "digest": dec_sha, "bytes": len(source) - 3},
            "cdp": {
                "sha256": dec_sha, "scriptId": "42", "executionContextId": 1, "mainDefaultContext": True,
                "start": [0, 0], "end": [1, len("const y = 2;")], "sourceMap": False,
                "utf16Length": utf16_len, "parsedLength": utf16_len, "relation": "EXACT_SINGLE_LEADING_BOM_REMOVAL",
            },
        }
        pair = bee.signature_source_pair(source, obs)
        self.assertEqual(pair["cdpUtf16Length"], utf16_len)
        with self.assertRaises(ValueError):
            bee.signature_source_pair(b"no-bom", obs)

        report_json = json.dumps({
            "lane": "selection-native", "pageErrors": [], "status": "QUALIFIED",
            "rows": [{"name": "case-a", "pass": True}],
            "reload": {"status": "QUALIFIED", "rows": [{"name": "case-b", "pass": True}]},
            "hydration": {"secondTab": {"status": "QUALIFIED", "rows": [{"name": "case-c", "pass": True}]}},
            "requestContainment": {"phases": []},
        }).encode("utf-8")
        outcomes = bee.named_outcomes(
            report_json, "selection-native", ["case-a", "case-b"], 3,
            containment=lambda _r: {"ok": True},
        )
        self.assertEqual(outcomes["phases"]["main"], ["case-a"])
        self.assertEqual(outcomes["requestContainment"], {"ok": True})

        # fixture_intake_identity runs read-only against HEAD
        ident = bee.fixture_intake_identity(ROOT, "HEAD")
        self.assertIn("evaluators", ident)

    def test_scorecard_scoped_guards_and_attestation_preview(self):
        # construct / verify reject malformed hashes/targets cleanly
        with self.assertRaisesRegex(ValueError, "Exact scoped commit"):
            ss.construct(ROOT, "short", "ledger.json", "0" * 64, "a" * 40, {}, {})
        with self.assertRaisesRegex(ValueError, "Scoped artifact pin differs"):
            ss.verify(b"{}", "0" * 64, ROOT, "a" * 40, "ledger.json", "0" * 64, "b" * 40, {}, {})

        # _attestation_preview validates complete synthetic tuple end-to-end
        from governed_subjects import CASE, CONTROL_NAME
        logs = {"healthy": b"ok1", "wrong-cell": b"fail1", "restored": b"ok2"}
        log_shas = {k: cell_review.sha(v) for k, v in logs.items()}
        h_src, w_src, t_src = "1" * 64, "2" * 64, "3" * 64
        commit, tree, blob = "a" * 40, "b" * 40, "c" * 40
        scope_sha = "d" * 64
        scope = {
            "commit": commit, "tree": tree, "cell": ss.CELL, "entry": ss.TEST_PATH,
            "testSourceGitBlob": blob, "scopedArtifactSha256": "e" * 64,
            "ledgerSha256": "f" * 64, "bindingSha256": "4" * 64,
        }
        readback = {
            "schema": "eveos.dex.scoped-governed-intake.v2", "result": "UNKNOWN",
            "sensitivity": "NOT_SETTLED", "globalScorecard": False, "assessmentPerformed": False,
            "scope": scope, "scopeSha256": scope_sha, "referenceSha256": "5" * 64,
            "namedCase": {"case": CASE, "entry": ss.TEST_PATH, "namedExecution": "CONFIRMED_RETAINED_DEX_NAMED_PASS",
                          "namedReceipt": {"reportSha256": "6" * 64, "artifactSha256": "7" * 64}},
            "recordedControl": {
                "recordedSensitivity": "DETECTED", "independentDecision": False,
                "controlRunLogSha256": log_shas, "healthySourceSha256": h_src, "controlSourceSha256": w_src,
            },
        }
        control_doc = {
            "candidate": commit, "tree": tree, "scopeSha256": scope_sha,
            "maintainedCase": CONTROL_NAME, "testSourceGitBlob": blob, "testSourceSha256": t_src,
            "cell": ss.CELL, "independentDecision": False,
            "runs": {
                k: {"ownerSha256": w_src if k == "wrong-cell" else h_src, "logSha256": log_shas[k]}
                for k in ("healthy", "wrong-cell", "restored")
            },
        }
        control_raw = cell_review.canonical(control_doc)
        stamps = [("2026-01-01T00:00:00+00:00", "2026-01-01T00:00:01+00:00"),
                  ("2026-01-01T00:00:02+00:00", "2026-01-01T00:00:03+00:00"),
                  ("2026-01-01T00:00:04+00:00", "2026-01-01T00:00:05+00:00")]
        cmd_doc = {
            "candidate": commit, "tree": tree, "scopeSha256": scope_sha,
            "exactReadback": True, "mutationRestored": True, "globalAssessment": False,
            "independentlyAccepted": False, "qualification": False,
            "records": {
                label: {
                    "candidate": commit, "tree": tree, "exactScopeSha256": scope_sha,
                    "scopeArtifactSha256": scope["scopedArtifactSha256"], "ledgerSha256": scope["ledgerSha256"],
                    "caseSourceSha256": t_src, "ownerSha256": w_src if label == "wrong-cell" else h_src,
                    "logSha256": log_shas[label], "exitCode": 1 if label == "wrong-cell" else 0,
                    "logicalArgv": ["-B", "-m", "unittest", "-v", CONTROL_NAME],
                    "gitStatusSha256": cell_review.sha(b" M tools/dex/clause_evidence.py\0" if label == "wrong-cell" else b""),
                    "started": s, "finished": e,
                }
                for label, (s, e) in zip(("healthy", "wrong-cell", "restored"), stamps)
            },
        }
        cmd_raw = cell_review.canonical(cmd_doc)
        cmd_pin = cell_review.sha(cmd_raw)
        evidence = {
            "commit": commit, "tree": tree, "cell": ss.CELL, "entry": ss.TEST_PATH, "case": CONTROL_NAME,
            "testSourceGitBlob": blob, "testSourceSha256": t_src, "ledgerSha256": scope["ledgerSha256"],
            "scopeSha256": scope_sha, "scopedArtifactSha256": scope["scopedArtifactSha256"],
            "bindingSha256": scope["bindingSha256"], "reportSha256": "6" * 64, "sidecarSha256": "7" * 64,
            "referenceSha256": "5" * 64, "controlSha256": cell_review.sha(control_raw),
            "commandObservationsSha256": cmd_pin, "logs": log_shas,
        }
        dec_doc = {
            "schema": "eveos.dex.scoped-command-attestation-review-preview.v1",
            "decision": "ACCEPT_BOUNDED_COMMAND_ATTESTATION",
            "producer": "nova", "reviewer": "astro", "evidence": evidence,
            "issuedAt": "2026-01-01T00:00:06+00:00",
        }
        dec_raw = cell_review.canonical(dec_doc)
        preview = ss._attestation_preview(
            readback, control_raw, logs, cmd_raw, cmd_pin, dec_raw, cell_review.sha(dec_raw),
            {"producer": "nova", "reviewer": "astro"},
        )
        self.assertEqual(preview["commandObservations"], "EXACT_RECORDED_TUPLE_VERIFIED")
        self.assertFalse(preview["landingAuthorized"])


if __name__ == "__main__":
    unittest.main()
