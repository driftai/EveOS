"""Behavioral contracts for DEX runtime_statement_evidence, runtime_continue, scorecard_scoped, and workbench."""
from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DEX_DIR = ROOT / "tools" / "dex"
for p in (str(ROOT), str(DEX_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class DexEvidenceContinueScopedWorkbenchContracts(unittest.TestCase):
    def test_runtime_statement_evidence_helpers_and_matchers(self):
        import runtime_statement_evidence as rse

        self.assertIn("tools/smoke/workspace_metadata_settlement_smoke.cjs", rse.callback_sources("workspace-metadata-settlement"))
        self.assertEqual(rse.callback_sources("held-store-launch-refused"), set())

        entries = [
            SimpleNamespace(path="tools/dex/a.py", mode="100644", kind="blob", oid="1" * 40),
            SimpleNamespace(path="tools/dex/sub", mode="040000", kind="tree", oid="2" * 40),
            SimpleNamespace(path="tools/smoke/held_store_generation_smoke.cjs", mode="100644", kind="blob", oid="3" * 40),
        ]
        reg = rse.regular(entries)
        self.assertEqual(set(reg), {"tools/dex/a.py", "tools/smoke/held_store_generation_smoke.cjs"})
        py_files = rse.fixture_files("dex-native", reg)
        self.assertIn(rse.COLLECTOR, py_files)
        self.assertIn("tools/dex/a.py", py_files)
        node_files = rse.fixture_files("held-store-launch-refused", reg)
        self.assertIn(rse.NODE, node_files)
        self.assertIn("tools/smoke/held_store_generation_smoke.cjs", node_files)
        with self.assertRaises(ValueError):
            rse.fixture_files("nonexistent-fixture", reg)

        # utf16_size & convert_ranges LF + CRLF
        self.assertEqual(rse.utf16_size("ab\U0001F600"), 4)
        lf = "const a = 1;\nconst b = 2;\n"
        crlf = "const a = 1;\r\nconst b = 2;\r\n"
        self.assertEqual(rse.convert_ranges([["BLOCK", 0, 12]], lf, lf), [("BLOCK", 0, 12)])
        converted = rse.convert_ranges([("BLOCK", 14, 26), ("POINT", 14, 15)], crlf, lf)
        self.assertEqual(converted, [("BLOCK", 13, 25), ("POINT", 13, 14)])
        with self.assertRaises(ValueError):
            rse.convert_ranges([("BLOCK", 0, 5)], "changed", lf)

        # callback_events, require_callback_origins, canonical_callbacks
        cb_piece = "const b = 2;"
        cb_start = lf.index(cb_piece)
        cb_end = cb_start + len(cb_piece)
        rec = [{"start": cb_start, "end": cb_end, "sha256": _sha(cb_piece.encode("utf-8")), "points": [0, 6]}]
        ev = rse.callback_events(rec, lf)
        self.assertEqual(ev, [["POINT", cb_start, cb_start + 1], ["POINT", cb_start + 6, cb_start + 7]])
        rse.require_callback_origins({
            "pageCallbacks": rec,
            "nodeEvents": [["BLOCK", 0, 12]],
            "events": [["BLOCK", 0, 12], *ev],
        }, lf)
        crlf_start = crlf.index(cb_piece)
        crlf_rec = [{"start": crlf_start, "end": crlf_start + len(cb_piece), "sha256": _sha(cb_piece.encode("utf-8")), "points": [0]}]
        canon_cb = rse.canonical_callbacks(crlf_rec, crlf, lf)
        self.assertEqual(canon_cb[0]["start"], cb_start)
        self.assertEqual(canon_cb[0]["points"], [0])

        # match_javascript (BLOCK, ENTRY, POINT, entryExpressions, immediateBranches) & mapped
        units = [
            {"ordinal": 1, "start": 0, "end": 10, "observation": "OBSERVABLE"},
            {"ordinal": 2, "start": 11, "end": 20, "entryFunction": [11, 20], "observation": "OBSERVABLE"},
            {"ordinal": 3, "start": 21, "end": 30, "observation": "OBSERVABLE"},
            {"ordinal": 4, "start": 31, "end": 40, "entryExpressions": [[35, 38, "x"]], "observation": "OBSERVABLE"},
            {"ordinal": 5, "start": 41, "end": 55, "immediateBranches": [[45, 52]], "observation": "OBSERVABLE"},
            {"ordinal": 6, "start": 60, "end": 70, "observation": "DIRECTLY_UNREACHABLE"},
        ]
        js_events = [
            ["BLOCK", 0, 10],
            ["ENTRY", 11, 20],
            ["POINT", 21, 22],
            ["POINT", 35, 36],
            ["BLOCK", 45, 52],
        ]
        obs = rse.match_javascript(units, js_events)
        self.assertEqual(set(obs), {1, 2, 3, 4, 5})
        mapped = rse.mapped({"language": "javascript", "units": units}, js_events)
        self.assertEqual(set(mapped), {f"statement-{i}" for i in range(1, 6)})
        with self.assertRaises(ValueError):
            rse.mapped({"language": "javascript", "units": units}, [*js_events, ["BLOCK", 60, 70]])

        # read_receipts
        with tempfile.TemporaryDirectory(prefix="w34-rse-") as tmp:
            p = Path(tmp) / "receipt.json"
            body = b'{"ok":true}\n'
            p.write_bytes(body)
            pin = _sha(body)
            out = rse.read_receipts([p], [pin])
            self.assertEqual(out, [(pin, body)])
            with self.assertRaises(ValueError):
                rse.read_receipts([p], ["0" * 64])

    def test_runtime_continue_pure_recognizers_and_verifiers(self):
        import runtime_continue as rc

        self.assertEqual(len(rc.compiler_digest(compile("x = 1", "<t>", "exec"))), 64)
        # Valid transfer_matches sequence
        rows = []
        for idx, (off, op) in enumerate(zip(rc.OFFSETS, rc.OPS)):
            rows.append({
                "frame": 1,
                "iteration": 2 if idx == len(rc.OFFSETS) - 1 else 1,
                "offset": off,
                "instruction": op,
                "args": rc.ARGUMENT,
            })
        matched = rc.transfer_matches(rows)
        self.assertEqual(len(matched), 1)
        self.assertEqual(matched[0], rows)
        with self.assertRaises(ValueError):
            rc.transfer_matches([{"frame": -1, "iteration": 0, "offset": 0, "instruction": "NOP", "args": None}])

        env = rc.capture_environment({
            "pattern": rc.PATTERN,
            "tests": 1,
            "successfulTests": [rc.IMPORT_NAME],
            "typedContinue": {"schema": rc.SCHEMA},
        })
        self.assertEqual(env["continueRoute"], rc.ROUTE)
        rc.verify_environment(env)
        with self.assertRaises(ValueError):
            rc.verify_environment({**env, "launcherRoute": "bad"})

        # verify_measurement
        units = [{"kind": "Pass", "ordinal": i, "line": i, "column": 0, "endLine": i, "endColumn": 4, "observation": "OBSERVABLE"} for i in range(1, 258)]
        units[155] = {
            "kind": "Continue", "ordinal": 156,
            "line": rc.SPAN[0], "column": rc.SPAN[1], "endLine": rc.SPAN[2], "endColumn": rc.SPAN[3],
            "observation": "ABSTAINED",
        }
        self.assertEqual(rc.verify_measurement({"language": "python", "units": units}, {}), "statement-156")
        with self.assertRaises(ValueError):
            rc.verify_measurement({"language": "python", "units": units}, {"statement-156": ["LINE", 213]})

    def test_scorecard_scoped_attestation_preview_and_construct_guards(self):
        import scorecard_scoped as ss
        from cell_review import canonical, sha
        from governed_subjects import CASE, CONTROL_NAME

        commit = "a" * 40
        tree = "b" * 40
        ledger_pin = "c" * 64
        scoped_pin = "d" * 64
        ref_pin = "e" * 64
        report_pin = "1" * 64
        sidecar_pin = "2" * 64
        binding_pin = "3" * 64
        test_blob = "4" * 40
        test_sha = "5" * 64
        healthy_sha = "6" * 64
        wrong_sha = "7" * 64

        logs = {"healthy": b"ok\n", "wrong-cell": b"FAIL\n", "restored": b"ok2\n"}
        log_hashes = {k: sha(v) for k, v in logs.items()}
        scope = {
            "commit": commit, "tree": tree, "cell": ss.CELL, "entry": ss.TEST_PATH,
            "scopedArtifactSha256": scoped_pin, "ledgerSha256": ledger_pin,
            "bindingSha256": binding_pin, "testSourceGitBlob": test_blob,
        }
        scope_sha = sha(canonical(scope))
        readback = {
            "schema": "eveos.dex.scoped-governed-intake.v2",
            "scope": scope, "scopeSha256": scope_sha, "referenceSha256": ref_pin,
            "result": "UNKNOWN", "sensitivity": "NOT_SETTLED",
            "globalScorecard": False, "assessmentPerformed": False,
            "namedCase": {
                "case": CASE, "entry": ss.TEST_PATH,
                "namedExecution": "CONFIRMED_RETAINED_DEX_NAMED_PASS",
                "namedReceipt": {"reportSha256": report_pin, "artifactSha256": sidecar_pin},
            },
            "recordedControl": {
                "recordedSensitivity": "DETECTED", "independentDecision": False,
                "controlRunLogSha256": log_hashes,
                "healthySourceSha256": healthy_sha, "controlSourceSha256": wrong_sha,
            },
        }
        control_doc = {
            "candidate": commit, "tree": tree, "scopeSha256": scope_sha,
            "maintainedCase": CONTROL_NAME, "testSourceGitBlob": test_blob,
            "testSourceSha256": test_sha, "cell": ss.CELL, "independentDecision": False,
            "runs": {
                "healthy": {"ownerSha256": healthy_sha, "logSha256": log_hashes["healthy"]},
                "wrong-cell": {"ownerSha256": wrong_sha, "logSha256": log_hashes["wrong-cell"]},
                "restored": {"ownerSha256": healthy_sha, "logSha256": log_hashes["restored"]},
            },
        }
        control_raw = canonical(control_doc)
        stamps = {
            "healthy": ("2027-01-01T10:00:00+00:00", "2027-01-01T10:00:05+00:00"),
            "wrong-cell": ("2027-01-01T10:00:06+00:00", "2027-01-01T10:00:10+00:00"),
            "restored": ("2027-01-01T10:00:11+00:00", "2027-01-01T10:00:15+00:00"),
        }
        records = {}
        for label in ("healthy", "wrong-cell", "restored"):
            changed = label == "wrong-cell"
            records[label] = {
                "candidate": commit, "tree": tree, "exactScopeSha256": scope_sha,
                "scopeArtifactSha256": scoped_pin, "ledgerSha256": ledger_pin,
                "caseSourceSha256": test_sha,
                "ownerSha256": wrong_sha if changed else healthy_sha,
                "logSha256": log_hashes[label],
                "exitCode": 1 if changed else 0,
                "logicalArgv": ["-B", "-m", "unittest", "-v", CONTROL_NAME],
                "gitStatusSha256": sha(b" M tools/dex/clause_evidence.py\0" if changed else b""),
                "started": stamps[label][0], "finished": stamps[label][1],
            }
        command_raw = canonical({
            "candidate": commit, "tree": tree, "scopeSha256": scope_sha,
            "exactReadback": True, "mutationRestored": True, "globalAssessment": False,
            "independentlyAccepted": False, "qualification": False, "records": records,
        })
        command_pin = sha(command_raw)
        evidence = {
            "commit": commit, "tree": tree, "cell": ss.CELL, "entry": ss.TEST_PATH,
            "case": CONTROL_NAME, "testSourceGitBlob": test_blob, "testSourceSha256": test_sha,
            "ledgerSha256": ledger_pin, "scopeSha256": scope_sha,
            "scopedArtifactSha256": scoped_pin, "bindingSha256": binding_pin,
            "reportSha256": report_pin, "sidecarSha256": sidecar_pin,
            "referenceSha256": ref_pin, "controlSha256": sha(control_raw),
            "commandObservationsSha256": command_pin, "logs": log_hashes,
        }
        authority = {"producer": "nova", "reviewer": "eve"}
        decision_raw = canonical({
            "schema": "eveos.dex.scoped-command-attestation-review-preview.v1",
            "decision": "ACCEPT_BOUNDED_COMMAND_ATTESTATION",
            "producer": "nova", "reviewer": "eve", "evidence": evidence,
            "issuedAt": "2027-01-01T10:01:00+00:00",
        })
        decision_pin = sha(decision_raw)
        preview = ss._attestation_preview(
            readback, control_raw, logs, command_raw, command_pin, decision_raw, decision_pin, authority,
        )
        self.assertEqual(preview["commandObservations"], "EXACT_RECORDED_TUPLE_VERIFIED")
        self.assertEqual(preview["decisionBinding"], "EXACT_PIN_AND_DECLARED_ACTORS_VERIFIED")
        with self.assertRaises(ValueError):
            ss._attestation_preview(
                readback, control_raw, logs, command_raw, command_pin,
                decision_raw, decision_pin, {"producer": "same", "reviewer": "same"},
            )
        with self.assertRaises(ValueError):
            ss.verify(b"bad", "0" * 64, ROOT, "bad", ROOT, ledger_pin, tree, {}, {})

    def test_workbench_bundle_status_cell_search_and_verify(self):
        import workbench as wb

        self.assertEqual(wb.indexed([{"id": "x"}], "id")["x"]["id"], "x")
        with self.assertRaises(ValueError):
            wb.indexed([{"id": "x"}, {"id": "x"}], "id")

        def make_zip(prefix: str, summary: dict, artifacts: dict[str, bytes]) -> bytes:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr(f"{prefix}/summary.json", wb.canonical(summary))
                z.writestr("receipt.json", wb.canonical({"summary": summary}))
                for name, raw in artifacts.items():
                    z.writestr(f"{prefix}/{name}", raw)
            return buf.getvalue()

        cid = "cell-1"
        oid = "a" * 40
        rec = {"id": cid, "path": "js/app.js", "oid": oid, "mode": "100644", "state": "active"}
        bound_core = {
            "id": cid, "path": "js/app.js", "revision": oid, "mode": "100644",
            "qualification": "NOT_QUALIFIED", "healthScore": None,
        }
        bound = {**bound_core, "evidenceFingerprint": wb.sha(wb.canonical(bound_core))}

        ledger_bytes = wb.canonical({"records": [rec]})
        graph_bytes = wb.canonical({"nodes": [rec], "edges": [{"source": cid, "target": cid, "kind": "self"}]})
        ctx_bytes = wb.canonical({"contexts": [{"id": "ctx1", "label": "Core"}], "memberships": [{"cell": cid, "context": "ctx1", "kind": "member"}]})
        packets = [{"groupId": "g1", "packetFingerprint": "pf1", "members": [{"id": cid}]}]
        claims = [{"groupId": "g1", "packetFingerprint": "pf1", "verdict": "kept"}]
        packets_bytes, claims_bytes = wb.canonical(packets), wb.canonical(claims)
        bounds_bytes = wb.canonical(bound)
        queues_bytes = wb.canonical({"q1": [cid]})

        with tempfile.TemporaryDirectory(prefix="w34-wb-") as tmp:
            diag = Path(tmp)
            zips = {
                "ledger": ("l.zip", make_zip("ledger", {"commit": wb.BASE, "tree": wb.TREE, "inventoryCount": 1, "ledgerSha256": wb.sha(ledger_bytes)}, {"identity-ledger-draft.json": ledger_bytes})),
                "discovery": ("d.zip", make_zip("discovery", {"commit": wb.BASE, "tree": wb.TREE, "artifactHashes": {"graph.json": wb.sha(graph_bytes), "contexts.json": wb.sha(ctx_bytes)}}, {"graph.json": graph_bytes, "contexts.json": ctx_bytes})),
                "review": ("r.zip", make_zip("assessment", {"commit": wb.BASE, "tree": wb.TREE, "triagedGroups": 1, "evidenceFingerprint": "rev-fp", "artifactHashes": {"review-packets.json": wb.sha(packets_bytes), "review-claims.json": wb.sha(claims_bytes)}}, {"review-packets.json": packets_bytes, "review-claims.json": claims_bytes})),
                "bounds": ("b.zip", make_zip("assessment", {"commit": wb.BASE, "tree": wb.TREE, "priorEvidenceFingerprints": ["rev-fp"], "evidenceFingerprint": "bnd-fp", "artifactHashes": {"clause-bounds.jsonl": wb.sha(bounds_bytes), "review-queues.json": wb.sha(queues_bytes)}}, {"clause-bounds.jsonl": bounds_bytes, "review-queues.json": queues_bytes})),
                "renewal": ("h.zip", make_zip("renewal", {"commit": wb.BASE, "tree": wb.TREE, "priorEvidenceFingerprint": "bnd-fp", "discoveryGraphSha256": wb.sha(graph_bytes), "cellId": cid, "originalRevision": oid, "artifactHashes": {}}, {})),
            }
            fake_receipts = {}
            for key, (fname, blob) in zips.items():
                (diag / fname).write_bytes(blob)
                fake_receipts[key] = (fname, wb.sha(blob))

            # Patch RECEIPTS + validate + bypass hardcoded 5241 check only for synthetic 1-cell check by patching len via subclass?
            # Actually Workbench checks ls['inventoryCount'] == 5241 directly; test bundle() directly + Workbench methods on an initialized instance!
            with patch.dict(wb.RECEIPTS, fake_receipts, clear=True):
                s, a = wb.bundle(diag, "ledger", "ledger")
                self.assertEqual(s["inventoryCount"], 1)
                self.assertEqual(a["identity-ledger-draft.json"], ledger_bytes)
                inst = object.__new__(wb.Workbench)
                inst.nodes = {cid: rec}
                inst.by_path = {"js/app.js": rec}
                inst.graph = json.loads(graph_bytes)
                inst.contexts = json.loads(ctx_bytes)
                inst.bounds = {cid: bound}
                inst.edges = {cid: inst.graph["edges"]}
                inst.memberships = {cid: [{"context": "Core", "kind": "member"}]}
                inst.packets = packets
                inst.claims = {"g1": claims[0]}
                inst.review = {cid: ["g1"]}
                inst.queues = {"q1": [cid]}
                inst.renewal = {"cellId": cid, "originalRevision": oid}
                inst.summaries = (s, {}, {"triagedGroups": 1}, {}, {})
                st = inst.status()
                self.assertEqual(st["records"], 1)
                self.assertEqual(st["triagedGroups"], 1)
                cell = inst.cell("js/app.js")
                self.assertEqual(cell["heldRenewal"]["cellId"], cid)
                self.assertEqual(len(inst.search("app.js")), 1)
                with patch.object(wb, "snapshot", return_value=(wb.BASE, wb.TREE, [SimpleNamespace(path="js/app.js", oid=oid, mode="100644")])):
                    inst.verify_repo(ROOT)


if __name__ == "__main__":
    unittest.main()
