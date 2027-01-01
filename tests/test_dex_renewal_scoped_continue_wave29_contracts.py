"""Behavioral contracts for DEX renewal, runtime_continue, checkout_discovery, and scorecard_scoped."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
DEX_DIR = ROOT / "tools" / "dex"
if str(DEX_DIR) not in sys.path:
    sys.path.insert(0, str(DEX_DIR))

import checkout_discovery as cd
import renewal
import runtime_continue as rc
import scorecard_scoped as sc


def _make_two_commit_repo(base: Path) -> tuple[Path, str, str]:
    repo = base / "repo"
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    for k, v in (("user.name", "Test"), ("user.email", "t@example.invalid")):
        subprocess.run(["git", "-C", str(repo), "config", k, v], check=True)
    (repo / "js").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)
    (repo / "package.json").write_text(json.dumps({
        "name": "mini-eveos",
        "scripts": {
            "test:unit": "node tests/alpha.test.js",
            "test:all": "npm run test:unit",
        },
    }), encoding="utf-8")
    (repo / "EveOS.html").write_text('<script src="js/alpha.js?v=0123456789ab"></script>\n', encoding="utf-8")
    (repo / "js/alpha.js").write_text(
        "export function computeSignal(x) { return x + 1; }\n"
        "window.AlphaApp = () => computeSignal(2);\n",
        encoding="utf-8",
    )
    (repo / "tests/alpha.test.js").write_text(
        "const a = require('../js/alpha.js');\nconsole.log(a);\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "c1"], check=True, stdout=subprocess.PIPE)
    c1 = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()

    (repo / "EveOS.html").write_text('<script src="js/alpha.js?v=fedcba987654"></script>\n', encoding="utf-8")
    (repo / "js/alpha.js").write_text(
        "export function computeSignal(x) { return x + 2; }\n"
        "window.AlphaApp = () => computeSignal(3);\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "c2"], check=True, stdout=subprocess.PIPE)
    c2 = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    return repo, c1, c2


class RenewalContracts(unittest.TestCase):
    def test_helpers_read_bundle_candidate_and_build(self):
        self.assertEqual(renewal.sha(b"abc"), hashlib.sha256(b"abc").hexdigest())
        self.assertEqual(renewal.canonical({"b": 1, "a": 2}), b'{"a":2,"b":1}\n')
        with self.assertRaises(ValueError):
            renewal.require(False, "nope")

        # read_bundle roundtrip + error checks
        with tempfile.TemporaryDirectory(prefix="dex-ren-") as tmp:
            zpath = Path(tmp) / "bundle.zip"
            payload = b'{"ok":true}'
            summary = {
                "commit": renewal.BASE,
                "tree": renewal.TREE,
                "artifactHashes": {"data.json": renewal.sha(payload)},
            }
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("assessment/summary.json", json.dumps(summary))
                zf.writestr("receipt.json", json.dumps({"summary": summary}))
                zf.writestr("assessment/data.json", payload)
            s, arts = renewal.read_bundle(zpath, "assessment")
            self.assertEqual(s["commit"], renewal.BASE)
            self.assertEqual(arts["data.json"], payload)

            bad_zip = Path(tmp) / "bad.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("assessment/summary.json", json.dumps({**summary, "commit": "0" * 40}))
                zf.writestr("receipt.json", json.dumps({"summary": {**summary, "commit": "0" * 40}}))
            with self.assertRaisesRegex(ValueError, "Wrong evidence baseline"):
                renewal.read_bundle(bad_zip, "assessment")

        # Full renewal.build() with exact anchor source + 5241 synthetic rows
        src_text = "function view() {\n        return;\n" + renewal.REMOVAL + "}\n"
        src_bytes = src_text.encode("utf-8")
        with mock.patch.object(renewal, "blob", side_effect=lambda b: renewal.REV if b == src_bytes else "b" * 40):
            new_bytes = renewal.candidate(src_bytes)
            self.assertEqual(len(src_bytes.splitlines()) - len(new_bytes.splitlines()), 11)

            flow_body = {
                "id": renewal.ID,
                "path": renewal.TARGET,
                "revision": renewal.REV,
                "flow": {"witnesses": [
                    {"line": 64, "terminatorLine": 62, "kind": "IfStatement"},
                    {"line": 71, "terminatorLine": 62, "kind": "IfStatement"},
                ]},
            }
            flow_fp = renewal.sha(renewal.canonical(flow_body))
            flow_row = {**flow_body, "evidenceFingerprint": flow_fp}
            target_row_body = {
                "id": renewal.ID,
                "path": renewal.TARGET,
                "revision": renewal.REV,
                "mode": "100644",
                "clauses": {"dead-code": {"sites": 32, "unreachable": 2, "score": None, "removableCodeConfirmed": False}},
            }
            target_row = {**target_row_body, "evidenceFingerprint": renewal.sha(renewal.canonical(target_row_body))}
            rows = [target_row]
            nodes = [{"id": renewal.ID, "path": renewal.TARGET, "oid": renewal.REV, "mode": "100644"}]
            for i in range(5240):
                cid = f"cell-{i}"
                p = f"js/f{i}.js"
                rows.append({"id": cid, "path": p, "revision": "a" * 40, "mode": "100644"})
                nodes.append({"id": cid, "path": p, "oid": "a" * 40, "mode": "100644"})
            bounds_lines = "\n".join(json.dumps(r) for r in rows).encode("utf-8")
            graph_bytes = json.dumps({
                "nodes": nodes,
                "edges": [{"kind": "calls", "source": "cell-0", "target": renewal.ID}],
            }).encode("utf-8")
            ctx_bytes = json.dumps({
                "contexts": [{"id": "ctx-1", "kind": "entry-candidate", "label": "EveOS.html"}],
                "memberships": [{"cell": renewal.ID, "context": "ctx-1"}],
            }).encode("utf-8")

            fs_summary = {"evidenceFingerprint": "f" * 64}
            bs_summary = {"priorEvidenceFingerprints": ["f" * 64], "evidenceFingerprint": "b" * 64}
            ds_summary = {"artifactHashes": {"graph.json": renewal.sha(graph_bytes)}}
            out_new, patch, summary, witnesses = renewal.build(
                src_bytes,
                (bs_summary, {"clause-bounds.jsonl": bounds_lines}),
                (fs_summary, {"unreachable-review.json": json.dumps([flow_row]).encode(), "flow-evidence.jsonl": json.dumps(flow_row).encode()}),
                (ds_summary, {"graph.json": graph_bytes, "contexts.json": ctx_bytes}),
            )
            self.assertEqual(out_new, new_bytes)
            self.assertIn(b"--- a/" + renewal.TARGET.encode(), patch)
            self.assertEqual(summary["removedPhysicalLines"], 11)
            self.assertEqual(summary["candidateContexts"], ["EveOS.html"])
            self.assertEqual(len(witnesses), 2)


class RuntimeContinueContracts(unittest.TestCase):
    def test_transfer_matches_environment_and_measurement_guards(self):
        self.assertEqual(len(rc.compiler_digest(compile("x = 1", "<t>", "exec"))), 64)

        # Valid 8-opcode Continue transfer sequence
        valid_seq = [
            {"frame": 1, "iteration": 3 if i < 7 else 4, "offset": rc.OFFSETS[i], "instruction": rc.OPS[i], "args": rc.ARGUMENT}
            for i in range(len(rc.OFFSETS))
        ]
        found = rc.transfer_matches(valid_seq)
        self.assertEqual(len(found), 1)

        # Wrong argument or non-incrementing iteration produces no match
        bad_args = [{**r, "args": "--other"} for r in valid_seq]
        self.assertEqual(rc.transfer_matches(bad_args), [])
        with self.assertRaisesRegex(ValueError, "Malformed Continue event"):
            rc.transfer_matches([{"frame": -1, "iteration": 1, "offset": 0, "instruction": "NOP", "args": None}])

        # capture_environment + verify_environment
        data = {"pattern": rc.PATTERN, "tests": 1, "successfulTests": [rc.IMPORT_NAME], "typedContinue": {"ok": True}}
        env = rc.capture_environment(data)
        self.assertEqual(env["continueRoute"], rc.ROUTE)
        with self.assertRaises(ValueError):
            rc.verify_environment({**env, "launcherRoute": "forbidden"})

        # verify_measurement
        units = [{"ordinal": i, "kind": "Assign", "line": 1, "column": 0, "endLine": 1, "endColumn": 5, "observation": "OK"} for i in range(257)]
        units[156] = {
            "ordinal": 156, "kind": "Continue",
            "line": rc.SPAN[0], "column": rc.SPAN[1], "endLine": rc.SPAN[2], "endColumn": rc.SPAN[3],
            "observation": "ABSTAINED",
        }
        self.assertEqual(rc.verify_measurement({"language": "python", "units": units}, set()), "statement-156")
        with self.assertRaises(ValueError):
            rc.verify_measurement({"language": "python", "units": units}, {"statement-156"})


class CheckoutDiscoveryContracts(unittest.TestCase):
    def test_lexical_helpers_mentions_cache_token_and_two_commit_comparison(self):
        syms, trunc = cd.script_symbols("export function fooBar() {}\nconst apiKeyToken = () => 1;\nwindow.MyPanel = function() {};\n")
        names = [s["name"] for s in syms]
        self.assertIn("fooBar", names)
        self.assertIn("window.MyPanel", names)
        self.assertEqual(trunc, 0)

        self.assertIn("bookmark", cd.stems({"bookmarks", "glass"}))
        self.assertIn("opensearch", cd.source_words("OpenSearch bookmarks search"))

        sm = cd.SourceMentions(["bookmark search query"])
        sm.observe("c1", "source-candidate", ".js", "bookmark search engine query handler")
        sm.observe("c2", "doc", ".md", "bookmark search query")
        sm.observe("c3", "source-candidate", ".js", "unrelated audio playback synthesizer")
        sm.observe("c4", "source-candidate", ".js", "another matrix layout controller")
        sm.select("bookmark search query")
        self.assertGreater(sm.bonus("c1"), 0)
        self.assertEqual(sm.bonus("c2"), 0)
        self.assertTrue(len(sm.match("c1")) >= 2)

        parents = cd.script_parents({"a": "node a.js", "b": "npm run --silent a", "c": "npm run b"})
        self.assertEqual(cd.enclosing_scripts(parents, ["a"]), ["b", "c"])

        with tempfile.TemporaryDirectory(prefix="dex-cd-") as tmp:
            repo, c1, c2 = _make_two_commit_repo(Path(tmp))
            v1 = cd.CheckoutView(repo, c1, queries=["compute signal alpha"])
            v2 = cd.CheckoutView(repo, c2, queries=["compute signal alpha"])
            found = v2.search("compute signal alpha", limit=5)
            self.assertTrue(found["results"])

            alpha_cid = v2.identify("js/alpha.js")
            self.assertEqual(v2.locate(alpha_cid)["path"], "js/alpha.js")
            self.assertIn("counts", v2.describe(alpha_cid, 5))
            self.assertIn("candidateCount", v2.recheck(alpha_cid, 5))
            targets = v2.script_targets("test:all", 5)
            self.assertEqual(targets["nestedCount"], 1)

            comp = cd.comparison(repo, v1, v2, 10)
            changed_by_path = {row["path"]: row for row in comp["sourceChanges"]["items"]}
            self.assertEqual(changed_by_path["EveOS.html"].get("changeDetail"), "asset-version-token-only")
            self.assertEqual(changed_by_path["js/alpha.js"]["change"], "modified")


class ScorecardScopedContracts(unittest.TestCase):
    def test_construct_verify_and_attestation_preview_contracts(self):
        with self.assertRaisesRegex(ValueError, "Exact scoped commit"):
            sc.construct(ROOT, "bad", "ledger.json", "0" * 64, "a" * 40, {}, {})
        with self.assertRaisesRegex(ValueError, "Scoped artifact pin differs"):
            sc.verify(b"abc", "0" * 64, ROOT, "a" * 40, "l", "0" * 64, "b" * 40, {}, {})

        # Valid _attestation_preview roundtrip + rejection checks
        from governed_subjects import CASE, CONTROL_NAME
        logs = {"healthy": b"ok1", "wrong-cell": b"fail1", "restored": b"ok2"}
        log_shas = {k: sc.sha(v) for k, v in logs.items()}
        scope = {
            "commit": "a" * 40, "tree": "b" * 40, "cell": sc.CELL, "entry": "tests/t.py",
            "testSourceGitBlob": "c" * 40, "ledgerSha256": "1" * 64,
            "scopedArtifactSha256": "2" * 64, "bindingSha256": "3" * 64,
        }
        scope_sha = "4" * 64
        readback = {
            "schema": "eveos.dex.scoped-governed-intake.v2",
            "result": "UNKNOWN", "sensitivity": "NOT_SETTLED",
            "globalScorecard": False, "assessmentPerformed": False,
            "scope": scope, "scopeSha256": scope_sha, "referenceSha256": "5" * 64,
            "namedCase": {
                "case": CASE, "entry": "tests/t.py", "namedExecution": "CONFIRMED_RETAINED_DEX_NAMED_PASS",
                "namedReceipt": {"reportSha256": "6" * 64, "artifactSha256": "7" * 64},
            },
            "recordedControl": {
                "recordedSensitivity": "DETECTED", "independentDecision": False,
                "healthySourceSha256": "8" * 64, "controlSourceSha256": "9" * 64,
                "controlRunLogSha256": log_shas,
            },
        }
        control_doc = {
            "candidate": scope["commit"], "tree": scope["tree"], "scopeSha256": scope_sha,
            "maintainedCase": CONTROL_NAME, "testSourceGitBlob": scope["testSourceGitBlob"],
            "testSourceSha256": "e" * 64, "cell": sc.CELL, "independentDecision": False,
            "runs": {
                "healthy": {"ownerSha256": "8" * 64, "logSha256": log_shas["healthy"]},
                "wrong-cell": {"ownerSha256": "9" * 64, "logSha256": log_shas["wrong-cell"]},
                "restored": {"ownerSha256": "8" * 64, "logSha256": log_shas["restored"]},
            },
        }
        control_raw = json.dumps(control_doc).encode("utf-8")
        def _rec(label, start, end):
            changed = label == "wrong-cell"
            return {
                "candidate": scope["commit"], "tree": scope["tree"], "exactScopeSha256": scope_sha,
                "scopeArtifactSha256": scope["scopedArtifactSha256"], "ledgerSha256": scope["ledgerSha256"],
                "caseSourceSha256": "e" * 64, "ownerSha256": "9" * 64 if changed else "8" * 64,
                "logSha256": log_shas[label], "exitCode": 1 if changed else 0,
                "logicalArgv": ["-B", "-m", "unittest", "-v", CONTROL_NAME],
                "gitStatusSha256": sc.sha(b" M tools/dex/clause_evidence.py\0" if changed else b""),
                "started": start, "finished": end,
            }
        cmd_doc = {
            "candidate": scope["commit"], "tree": scope["tree"], "scopeSha256": scope_sha,
            "exactReadback": True, "mutationRestored": True, "globalAssessment": False,
            "independentlyAccepted": False, "qualification": False,
            "records": {
                "healthy": _rec("healthy", "2027-01-01T00:00:01+00:00", "2027-01-01T00:00:02+00:00"),
                "wrong-cell": _rec("wrong-cell", "2027-01-01T00:00:02+00:00", "2027-01-01T00:00:03+00:00"),
                "restored": _rec("restored", "2027-01-01T00:00:03+00:00", "2027-01-01T00:00:04+00:00"),
            },
        }
        cmd_raw = json.dumps(cmd_doc).encode("utf-8")
        cmd_pin = sc.sha(cmd_raw)
        evidence = {
            "commit": scope["commit"], "tree": scope["tree"], "cell": sc.CELL, "entry": "tests/t.py",
            "case": CONTROL_NAME, "testSourceGitBlob": scope["testSourceGitBlob"], "testSourceSha256": "e" * 64,
            "ledgerSha256": scope["ledgerSha256"], "scopeSha256": scope_sha,
            "scopedArtifactSha256": scope["scopedArtifactSha256"], "bindingSha256": scope["bindingSha256"],
            "reportSha256": "6" * 64, "sidecarSha256": "7" * 64, "referenceSha256": "5" * 64,
            "controlSha256": sc.sha(control_raw), "commandObservationsSha256": cmd_pin, "logs": log_shas,
        }
        dec_doc = {
            "schema": "eveos.dex.scoped-command-attestation-review-preview.v1",
            "decision": "ACCEPT_BOUNDED_COMMAND_ATTESTATION",
            "producer": "nova", "reviewer": "eve", "evidence": evidence,
            "issuedAt": "2027-01-01T00:00:05+00:00",
        }
        dec_raw = json.dumps(dec_doc).encode("utf-8")
        dec_pin = sc.sha(dec_raw)
        out = sc._attestation_preview(readback, control_raw, logs, cmd_raw, cmd_pin, dec_raw, dec_pin, {"producer": "nova", "reviewer": "eve"})
        self.assertEqual(out["commandObservations"], "EXACT_RECORDED_TUPLE_VERIFIED")
        self.assertTrue(out["previewOnly"])

        with self.assertRaisesRegex(ValueError, "Separate producer and reviewer"):
            sc._attestation_preview(readback, control_raw, logs, cmd_raw, cmd_pin, dec_raw, dec_pin, {"producer": "nova", "reviewer": "nova"})


if __name__ == "__main__":
    unittest.main()
