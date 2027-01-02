"""Wave 56 behavioral contracts for tools/dex/scorecard_scoped.py and tools/dex/browser_execution_evidence.py."""
from __future__ import annotations

from contextlib import ExitStack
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

import browser_execution_evidence as bee
from cell_review import canonical, sha
import cohort_populations as cp
import governed_subjects as gs
import named_unittest_evidence as nue
import review_pack_measurement as rpm
import runtime_statement_evidence as rse
import scorecard
import scorecard_scoped as ss
import snapshot as snap_mod


class ScorecardScopedWave56Contracts(unittest.TestCase):
    def test_construct_verify_consume_and_attestation_preview_end_to_end(self):
        commit, tree = "a" * 40, "b" * 40
        ledger_pin = "c" * 64
        case_blob = "d" * 40
        target = {"id": ss.CELL, "path": gs.TEST_PATH, "revision": case_blob, "mode": "100644"}

        # Ensure every RUNNING module is loaded in sys.modules for construct()'s exact source check
        for name in ss.RUNNING:
            __import__(name)

        receipt_names = (
            "named_unittest_evidence", "qualification_evidence", "qualification_log_evidence",
            "role_obligations", "runtime_python_trace", "unittest_observations",
            "advisory_search", "advisory_source", "relationships",
        )
        all_paths = set(ss.PIN_PATHS) | {f"tools/dex/{n}.py" for n in receipt_names} | {gs.TEST_PATH}
        oid_by_path = {}
        blobs_by_oid = {}
        entries = []
        for idx, rel in enumerate(sorted(all_paths)):
            oid = case_blob if rel == gs.TEST_PATH else f"{idx + 1:040x}"
            oid_by_path[rel] = oid
            raw_bytes = (ROOT / rel).read_bytes() if (ROOT / rel).is_file() else b"x = 1\n"
            blobs_by_oid[oid] = raw_bytes
            entries.append(types.SimpleNamespace(path=rel, mode="100644", kind="blob", oid=oid))

        evaluator_pins = {p: {"mode": "100644", "oid": oid_by_path[p]} for p in ss.PIN_PATHS}
        ledger = {
            "commit": commit, "tree": tree,
            "records": [{"id": ss.CELL, "path": gs.TEST_PATH, "oid": case_blob, "mode": "100644", "state": "active"}],
        }
        effect = {"writtenBinding": "BOUND_EXACT_SUCCESSOR_WRITTEN_CASE", "bindingSha256": "1" * 64}

        def fake_git(_repo, *args):
            if args[0] == "cat-file":
                return blobs_by_oid[args[2]]
            if args[:2] == ("rev-parse", "--show-toplevel"):
                return str(ROOT).encode("utf-8")
            if args == ("rev-parse", "HEAD"):
                return commit.encode("utf-8")
            if args == ("rev-parse", "HEAD^{tree}"):
                return tree.encode("utf-8")
            if args[0] == "status":
                return b""
            raise AssertionError(f"unexpected git call: {args}")

        with tempfile.TemporaryDirectory(prefix="eveos-w56-scoped-") as tmp:
            ext = Path(tmp).resolve()
            ledger_file = ext / "ledger.json"
            ledger_file.write_text("{}", encoding="utf-8")

            with ExitStack() as stack:
                stack.enter_context(mock.patch.object(scorecard, "exact_ledger", return_value=(ledger, entries, ledger_pin)))
                stack.enter_context(mock.patch.object(ss, "git", side_effect=fake_git))
                stack.enter_context(mock.patch.object(ss, "effect_binding", return_value=effect))
                raw = ss.construct(ROOT, commit, ledger_file, ledger_pin, tree, target, evaluator_pins)
                art_pin = sha(raw)
                self.assertEqual(ss.verify(raw, art_pin, ROOT, commit, ledger_file, ledger_pin, tree, target, evaluator_pins), raw)

                # Build detached reference, qualification report, control & logs for consume() + consume_attestation_preview()
                report_rel = "data/runtime/w56-scoped-report.json"
                report_bytes = canonical({"profile": "affected", "status": "PASS", "releaseEligible": False})
                report_pin = sha(report_bytes)
                sidecar_pin = "2" * 64
                scope = {
                    "generation": gs.SUCCESSOR_CONTROL_SCHEMA, "commit": commit, "tree": tree,
                    "cell": ss.CELL, "entry": gs.TEST_PATH, "unit": gs.EFFECT_UNIT,
                    "bindingSha256": effect["bindingSha256"], "ledgerSha256": ledger_pin,
                    "scopedArtifactSha256": art_pin, "testSourceGitBlob": case_blob,
                }
                scope_sha = gs.digest(scope)
                healthy_log = b"healthy-ok\n"
                wrong_log = b"wrong-fail\n"
                restored_log = b"restored-ok\n"
                (ext / "healthy.log").write_bytes(healthy_log)
                (ext / "wrong.log").write_bytes(wrong_log)
                (ext / "restored.log").write_bytes(restored_log)

                ctrl_doc = {
                    "schema": gs.SUCCESSOR_RECORD_SCHEMA, "candidate": commit, "tree": tree,
                    "scopeSha256": scope_sha, "cell": ss.CELL, "maintainedCase": gs.CONTROL_NAME,
                    "testSourceGitBlob": case_blob, "testSourceSha256": "3" * 64,
                    "exactIntendedAssertionLine": 10, "faultNaturallyObserved": True,
                    "independentDecision": False, "wholeDenominatorEstablished": False,
                    "runs": {
                        "healthy": {"ownerSha256": "4" * 64, "logSha256": sha(healthy_log)},
                        "wrong-cell": {"ownerSha256": "5" * 64, "logSha256": sha(wrong_log)},
                        "restored": {"ownerSha256": "4" * 64, "logSha256": sha(restored_log)},
                    },
                }
                ctrl_bytes = canonical(ctrl_doc)
                (ext / "control.json").write_bytes(ctrl_bytes)

                ref_doc = {
                    "schema": gs.SUCCESSOR_CONTROL_SCHEMA, "scope": scope, "scopeSha256": scope_sha,
                    "qualificationRun": {"path": report_rel, "sha256": report_pin},
                    "artifacts": {
                        "control": {"path": "control.json", "sha256": sha(ctrl_bytes)},
                        "healthy": {"path": "healthy.log", "sha256": sha(healthy_log)},
                        "wrong-cell": {"path": "wrong.log", "sha256": sha(wrong_log)},
                        "restored": {"path": "restored.log", "sha256": sha(restored_log)},
                    },
                }
                ref_file = ext / "reference.json"
                ref_bytes = canonical(ref_doc)
                ref_file.write_bytes(ref_bytes)

                ctrl_result = {
                    "recordedSensitivity": "DETECTED", "independentDecision": False,
                    "healthySourceSha256": "4" * 64, "controlSourceSha256": "5" * 64,
                    "controlRunLogSha256": {"healthy": sha(healthy_log), "wrong-cell": sha(wrong_log), "restored": sha(restored_log)},
                }

                def fake_project(_coords, _entries, cases, retained=None):
                    cases[0]["namedExecution"] = "CONFIRMED_RETAINED_DEX_NAMED_PASS"
                    cases[0]["namedReceipt"] = {"reportSha256": report_pin, "artifactSha256": sidecar_pin}

                report_abs = ROOT / report_rel
                orig_read_bounded = ss.read_bounded if hasattr(ss, "read_bounded") else None
                import cell_review as cr_mod
                real_rb = cr_mod.read_bounded

                def fake_read_bounded(p):
                    if Path(p).resolve() == report_abs.resolve():
                        return report_bytes
                    return real_rb(p)

                stack.enter_context(mock.patch.object(cr_mod, "read_bounded", side_effect=fake_read_bounded))
                stack.enter_context(mock.patch.object(snap_mod, "snapshot", return_value=(commit, tree, entries)))
                stack.enter_context(mock.patch.object(nue, "verify_retained_named_run", return_value={"ok": True}))
                stack.enter_context(mock.patch.object(nue, "project_advisory_case_receipts", side_effect=fake_project))
                stack.enter_context(mock.patch.object(gs, "_verify_control_records", return_value=ctrl_result))

                readback = ss.consume(
                    raw, art_pin, ROOT, commit, ledger_file, ledger_pin, tree, target,
                    evaluator_pins, (ref_file, sha(ref_bytes)), (report_abs, report_pin, sidecar_pin),
                )
                self.assertEqual(readback["schema"], "eveos.dex.scoped-governed-intake.v2")
                self.assertEqual(readback["controlScopeAttestation"], "DECLARED_HASH_BOUND_NOT_NATIVE_COMMAND_ATTESTATION")

                # Now exercise consume_attestation_preview() end-to-end
                cmd_file = ext / "commands.json"
                dec_file = ext / "decision.json"
                stamps = {
                    "healthy": ("2027-01-01T00:00:00+00:00", "2027-01-01T00:00:01+00:00"),
                    "wrong-cell": ("2027-01-01T00:00:02+00:00", "2027-01-01T00:00:03+00:00"),
                    "restored": ("2027-01-01T00:00:04+00:00", "2027-01-01T00:00:05+00:00"),
                }
                cmd_records = {}
                for lbl in ("healthy", "wrong-cell", "restored"):
                    changed = lbl == "wrong-cell"
                    cmd_records[lbl] = {
                        "candidate": commit, "tree": tree, "exactScopeSha256": scope_sha,
                        "scopeArtifactSha256": art_pin, "ledgerSha256": ledger_pin,
                        "caseSourceSha256": "3" * 64,
                        "ownerSha256": "5" * 64 if changed else "4" * 64,
                        "logSha256": ctrl_doc["runs"][lbl]["logSha256"],
                        "exitCode": 1 if changed else 0,
                        "logicalArgv": ["-B", "-m", "unittest", "-v", gs.CONTROL_NAME],
                        "gitStatusSha256": sha(b" M tools/dex/clause_evidence.py\0" if changed else b""),
                        "started": stamps[lbl][0], "finished": stamps[lbl][1],
                    }
                cmd_bytes = canonical({
                    "candidate": commit, "tree": tree, "scopeSha256": scope_sha,
                    "exactReadback": True, "mutationRestored": True, "globalAssessment": False,
                    "independentlyAccepted": False, "qualification": False, "records": cmd_records,
                })
                cmd_file.write_bytes(cmd_bytes)
                cmd_pin = sha(cmd_bytes)

                evidence = {
                    "commit": commit, "tree": tree, "cell": ss.CELL, "entry": gs.TEST_PATH,
                    "case": gs.CONTROL_NAME, "testSourceGitBlob": case_blob, "testSourceSha256": "3" * 64,
                    "ledgerSha256": ledger_pin, "scopeSha256": scope_sha, "scopedArtifactSha256": art_pin,
                    "bindingSha256": effect["bindingSha256"], "reportSha256": report_pin,
                    "sidecarSha256": sidecar_pin, "referenceSha256": sha(ref_bytes),
                    "controlSha256": sha(ctrl_bytes), "commandObservationsSha256": cmd_pin,
                    "logs": ctrl_result["controlRunLogSha256"],
                }
                authority = {"producer": "astro", "reviewer": "iris"}
                dec_bytes = canonical({
                    "schema": "eveos.dex.scoped-command-attestation-review-preview.v1",
                    "decision": "ACCEPT_BOUNDED_COMMAND_ATTESTATION",
                    "producer": "astro", "reviewer": "iris", "evidence": evidence,
                    "issuedAt": "2027-01-01T00:00:06+00:00",
                })
                dec_file.write_bytes(dec_bytes)

                preview = ss.consume_attestation_preview(
                    raw, art_pin, ROOT, commit, ledger_file, ledger_pin, tree, target, evaluator_pins,
                    (ref_file, sha(ref_bytes)), (report_abs, report_pin, sidecar_pin),
                    (cmd_file, cmd_pin), (dec_file, sha(dec_bytes)), authority,
                )
                self.assertTrue(preview["previewOnly"])
                self.assertEqual(preview["commandObservations"], "EXACT_RECORDED_TUPLE_VERIFIED")
                del orig_read_bounded


class BrowserExecutionEvidenceWave56Contracts(unittest.TestCase):
    def test_inventory_initial_route_projection_bind_and_build(self):
        commit, tree = "1" * 40, "2" * 40
        ledger_pin = "3" * 64
        js_path = "js/app.js"
        js_oid = "4" * 40
        js_src_bom = b"\xef\xbb\xbfconst x = 1;\n"
        js_decoded = js_src_bom[3:]
        js_plain = b"const x = 1;\n"
        route = "/js/app.js"

        entries = [
            types.SimpleNamespace(path=p, mode="100644", kind="blob", oid=js_oid if p == js_path else "5" * 40)
            for p in (bee.POLICY, cp.POLICY, bee.CATALOG, rse.COLLECTOR, js_path)
        ]
        binding = {"lane": "selection-native", "sha256": "6" * 64, "entries": [{"path": js_path, "mode": "100644", "oid": js_oid}]}
        fake_fixture = types.SimpleNamespace(
            LANES=("selection-native",),
            browser_scripts=lambda _d, _l: {route: js_path},
            browser_script_phases=lambda _d, _l: [[route]],
            bind_browser_inputs=lambda _r, _c, _l, _g: binding,
            check_browser_initialization=lambda _d, _l, _i: None,
        )

        # 1) inventory() + check()
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(snap_mod, "snapshot", return_value=(commit, tree, entries)))
            stack.enter_context(mock.patch.object(cp, "require_evaluator"))
            stack.enter_context(mock.patch.object(cp, "storage_inventory", return_value=(fake_fixture, {})))
            scripts, bindings, paths, check = bee.inventory(ROOT, commit, ["selection-native"])
            self.assertEqual(scripts["selection-native"][route], js_path)
            self.assertEqual(bindings["selection-native"]["sha256"], "6" * 64)
            self.assertIn(js_path, paths)
            check("selection-native", {"scriptOrder": [route]})

        # 2) initial_route_projection() + bind_initial_route()
        ledger = {"commit": commit, "tree": tree, "records": [{"id": "c1", "path": js_path, "oid": js_oid, "state": "active"}]}
        diag_js = "console.log('diag');"
        decoded_text = js_decoded.decode("utf-8")
        utf16_len = len(decoded_text.encode("utf-16-le")) // 2
        receipt_doc = {
            "commit": commit, "tree": tree, "fixture": "selection-native",
            "probeInvoked": False, "production": False, "historicalRepair": False, "independentDecision": False,
            "exactFixtureInputs": binding, "path": js_path, "gitObject": js_oid,
            "diagnosticJavascript": diag_js, "diagnosticJavascriptSha256": sha(diag_js.encode()),
            "observation": {
                "origin": "owned-loopback-http", "phase": "initial-load-only", "blockedRequestMethods": [],
                "route": route, "leadingUtf8Signature": True,
                "rawSha256": sha(js_src_bom), "rawBytes": len(js_src_bom), "decodedSha256": sha(js_decoded),
                "independentSameUrlWire": {"status": 200, "media": "text/javascript; charset=utf-8", "size": len(js_src_bom), "sha256": sha(js_src_bom)},
                "browserResponse": {"status": 200, "resourceType": "script", "sameMainFrame": True, "digest": sha(js_decoded), "bytes": len(js_decoded)},
                "cdp": {
                    "sha256": sha(js_decoded), "scriptId": "42", "executionContextId": 1,
                    "mainDefaultContext": True, "start": [0, 0], "end": [1, 0],
                    "sourceMap": False, "utf16Length": utf16_len, "parsedLength": utf16_len,
                    "relation": "EXACT_SINGLE_LEADING_BOM_REMOVAL",
                },
                "readiness": {"orderedScripts": [route]},
                "environment": {"playwright": "1.58.2", "protocol": "1.3", "node": "v24.13.0", "chromium": "HeadlessChrome/130"},
                "execution": {
                    "scope": "same-script-id-initial-coverage-offsets-only", "statementCredit": False,
                    "maintainedRangeFilter": [], "credit": True,
                    "topLevel": {"startOffset": 0, "endOffset": utf16_len, "count": 1},
                },
            },
        }
        with tempfile.TemporaryDirectory(prefix="eveos-w56-bee-") as tmp:
            ext = Path(tmp).resolve()
            rec_path = ext / "initial.json"
            rec_bytes = canonical(receipt_doc)
            rec_path.write_bytes(rec_bytes)
            out_path = ext / "bound.json"
            with ExitStack() as stack:
                stack.enter_context(mock.patch.object(scorecard, "exact_ledger", return_value=(ledger, entries, ledger_pin)))
                stack.enter_context(mock.patch.object(cp, "storage_inventory", return_value=(fake_fixture, {})))
                stack.enter_context(mock.patch.object(bee, "git", return_value=js_src_bom))
                stack.enter_context(mock.patch.object(bee, "fixture_intake_identity", return_value={"scope": "SNAPSHOT_EXACT_INTERPRETATION"}))
                bee.bind_initial_route(ROOT, ext / "ledger.json", rec_path, sha(rec_bytes), out_path)
            bound = bee.read(out_path)
            self.assertEqual(bound["topLevel"]["state"], "REPORTED_SAME_SCRIPT_TOP_LEVEL")

            # 3) build() end-to-end writing execution receipt outside repo
            diag_dir = ext / "diag"
            (diag_dir / "fix-1").mkdir(parents=True)
            catalog_bytes = canonical({"fixtures": [{"id": "fix-1", "adapter": "browser", "lane": "selection-native", "expected": 1}]})
            exec_report_bytes = canonical({
                "lane": "selection-native", "status": "QUALIFIED", "pageErrors": [],
                "initialization": {"scriptOrder": [route]},
                "statementExecution": {
                    "origin": "owned-loopback-http", "schema": 1,
                    "phases": [{"label": "main", "rows": [{"route": route, "path": js_path, "sha256": sha(js_plain), "ranges": [["BLOCK", 0, 12]]}]}],
                },
            })
            (diag_dir / "fix-1" / "selection-native-browser.json").write_bytes(exec_report_bytes)
            summary_bytes = canonical({
                "status": "PASS", "sourceUnchanged": True, "source": {"commit": commit, "tree": tree},
                "catalogSha256": sha(catalog_bytes),
                "results": {
                    "fix-1": {
                        "status": "PASS", "observations": 1, "directInputs": binding,
                        "executionReportSha256": sha(exec_report_bytes), "environment": {"node": "v24"},
                    }
                },
            })
            (diag_dir / "summary.json").write_bytes(summary_bytes)
            measured = {"c1": {"measurement": {"language": "javascript", "state": "MEASURED", "units": [{"ordinal": 1, "start": 0, "end": 12, "observation": "UNOBSERVED"}]}}}
            built_out = ext / "built-browser.json"
            with ExitStack() as stack:
                stack.enter_context(mock.patch.object(scorecard, "exact_ledger", return_value=(ledger, entries, ledger_pin)))
                stack.enter_context(mock.patch.object(bee, "git", side_effect=lambda _r, *a: catalog_bytes if a[0] == "show" else js_plain))
                stack.enter_context(mock.patch.object(bee, "inventory", return_value=(
                    {"selection-native": {route: js_path}}, {"selection-native": binding}, {js_path}, lambda _l, _i: None
                )))
                stack.enter_context(mock.patch.object(rpm, "measure_review_scopes", return_value=measured))
                stack.enter_context(mock.patch.object(rse, "verify_receipts", return_value={}))
                bee.build(ROOT, ext / "ledger.json", ext / "acorn.js", diag_dir, [js_path], built_out)
            built_doc = bee.read(built_out)
            self.assertEqual(built_doc["fixture"], bee.FIXTURE)
            self.assertEqual(built_doc["cells"][0]["observed"], {"statement-1": ["BLOCK", 0, 12]})


if __name__ == "__main__":
    unittest.main()
