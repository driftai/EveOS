"""Wave 57 behavioral contracts for DEX admission, runtime_launcher, review_workbench, and workbench."""
from __future__ import annotations

from contextlib import ExitStack
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DEX_DIR = str(ROOT / "tools" / "dex")
if DEX_DIR not in sys.path:
    sys.path.insert(0, DEX_DIR)

import admission as adm
from cell_review import canonical, sha
import clause_evidence as ce
import cohort_populations as cp
import review_workbench as rwb
import runtime_launcher as rl
import runtime_python_trace as rpt
import snapshot as snap_mod
import workbench as wb


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-c", "user.name=Fixture", "-c", "user.email=f@example.invalid",
         "-c", "core.hooksPath=.no-hooks", *args],
        cwd=cwd, check=True, capture_output=True, text=True,
    )
    return res.stdout.strip()


class AdmissionWave57Contracts(unittest.TestCase):
    def test_retirements_decisions_unlaned_cross_system_dups_review_and_cli(self):
        # approved_retirements schema & field validation
        with mock.patch.object(adm, "blob", return_value=json.dumps({"schema": "bad"})):
            with self.assertRaises(ValueError):
                adm.approved_retirements(ROOT)
        with mock.patch.object(adm, "blob", return_value=json.dumps({"schema": "eveos.dex.retirements.v1", "retired": [{"path": "x"}]})):
            with self.assertRaises(ValueError):
                adm.approved_retirements(ROOT)

        # decision_problems schema, missing keys, unknown commit
        with mock.patch.object(adm, "blob", return_value=json.dumps({"schema": "bad"})):
            self.assertTrue(adm.decision_problems(ROOT))
        dec_doc = {
            "schema": "eveos.dex.lineage-decisions.v1",
            "continues": [
                {"commit": "", "path": "a.py", "from": "b.py", "reason": "r"},
                {"commit": "0" * 40, "path": "c.py", "from": "d.py", "reason": "r"},
            ],
        }
        with (
            mock.patch.object(adm, "blob", return_value=json.dumps(dec_doc)),
            mock.patch.object(adm, "run", return_value=types.SimpleNamespace(returncode=1, stdout="")),
        ):
            probs = adm.decision_problems(ROOT)
            self.assertEqual(len(probs), 2)

        # cross_system_deletion_problems: consumer updated, consumer deleted, approved retirement, unapproved block
        fake_view = types.SimpleNamespace(
            paths={"server_modules/shared.py": "c1", "server_modules/other.py": "c2"},
            rows={
                "c1": {"path": "server_modules/shared.py", "category": "source-candidate"},
                "c2": {"path": "js/core/consumer_a.js", "category": "source-candidate"},
                "c3": {"path": "tools/dex/consumer_b.py", "category": "source-candidate"},
                "c4": {"path": "tools/audit/consumer_c.py", "category": "source-candidate"},
            },
            incoming={"c1": [{"source": "c2"}, {"source": "c3"}, {"source": "c4"}]},
        )
        import checkout_discovery
        rows = [
            ("D", "server_modules/shared.py", "server_modules/shared.py"),
            ("D", "tools/dex/consumer_b.py", "tools/dex/consumer_b.py"),
            ("M", "tools/audit/consumer_c.py", "tools/audit/consumer_c.py"),
        ]
        with (
            mock.patch.object(checkout_discovery, "CheckoutView", return_value=fake_view),
            mock.patch.object(adm, "blob", return_value="# no reference anymore\n"),
        ):
            p_unapp, n_unapp = adm.cross_system_deletion_problems(ROOT, rows, {})
            self.assertEqual(len(p_unapp), 1)
            self.assertIn("js/core/consumer_a.js", p_unapp[0])
            p_app, n_app = adm.cross_system_deletion_problems(ROOT, rows, {"server_modules/shared.py": {"reason": "ok"}})
            self.assertEqual(p_app, [])
            self.assertEqual(len(n_app), 1)

        # staged_duplicate_notes: env bypass, reviewed pair skip, and cap at 4 notes
        with mock.patch.object(adm.os, "environ", adm.os.environ | {"DEX_ADMIT_NO_DUP": "1"}):
            self.assertEqual(adm.staged_duplicate_notes(ROOT, [("A", "a.py", "a.py")]), [])
        import dex_blob_cache
        dup_reviews = json.dumps({"reviews": [{"sources": ["a.py"], "replacement": "b.py"}]})
        findings = [("a.py", "b.py", 5)] + [(f"x{i}.py", f"y{i}.py", 3) for i in range(6)]
        with (
            mock.patch.object(adm, "blob", side_effect=lambda _r, spec: dup_reviews if "duplicate_reviews" in spec else "def f(): return 1\n"),
            mock.patch.object(dex_blob_cache, "staged_new_duplicates", return_value=findings),
        ):
            notes = adm.staged_duplicate_notes(ROOT, [("A", "a.py", "a.py")])
            self.assertEqual(len(notes), 4)
            self.assertFalse(any("a.py <-> b.py" in n for n in notes))

        # unlaned() on a real tiny temp git repo
        with tempfile.TemporaryDirectory(prefix="eveos-w57-admit-") as tmp:
            repo = Path(tmp).resolve()
            _git(repo, "init", "-q")
            (repo / "package.json").write_text('{"scripts":{}}', encoding="utf-8")
            _git(repo, "add", "package.json")
            _git(repo, "commit", "-qm", "init")
            (repo / "tests").mkdir()
            (repo / "tests" / "test_unlaned_sample.py").write_text("assert True\n", encoding="utf-8")
            _git(repo, "add", "tests/test_unlaned_sample.py")
            self.assertEqual(adm.unlaned(repo, ["tests/test_unlaned_sample.py"]), ["tests/test_unlaned_sample.py"])

        # review() + cli() exit codes
        with (
            mock.patch.object(adm, "staged", return_value=[("A", "tests/test_x.py", "tests/test_x.py"), ("M", "tests/test_y.py", "tests/test_y.py")]),
            mock.patch.object(adm, "blob", side_effect=lambda _r, s: "assert 1\nassert 2\n" if s.startswith("HEAD:") else "assert 1\n"),
            mock.patch.object(adm, "unlaned", return_value=["tests/test_x.py"]),
            mock.patch.object(adm, "cross_system_deletion_problems", return_value=([], [])),
            mock.patch.object(adm, "staged_duplicate_notes", return_value=[]),
        ):
            probs, notes = adm.review(ROOT)
            self.assertEqual(len(probs), 1)
            self.assertEqual(len(notes), 1)

        args = types.SimpleNamespace(repo=ROOT, no_lanes=True)
        with mock.patch.object(adm, "review", return_value=([], ["one-note"])):
            with self.assertRaises(SystemExit) as ex_ok:
                adm.cli(args)
            self.assertEqual(ex_ok.exception.code, 0)
        with mock.patch.object(adm, "review", return_value=(["one-problem"], [])):
            with self.assertRaises(SystemExit) as ex_fail:
                adm.cli(args)
            self.assertEqual(ex_fail.exception.code, 1)


class RuntimeLauncherWave57Contracts(unittest.TestCase):
    def test_span_verify_events_route_and_run_launcher(self):
        local = ROOT / rl.SOURCE
        raw = local.read_bytes()
        span = rl.launcher_span(raw)
        self.assertEqual(len(span), 4)

        all_pos = sorted({
            tuple(pos)
            for code in rpt.code_objects(compile(raw, "<launcher>", "exec", dont_inherit=True))
            for pos in rpt.positions(code).values()
        })
        call_ev = next(list(p) for p in all_pos if list(p[:4]) == span and p[4] in {"CALL", "CALL_KW", "CALL_METHOD"})
        other_ev = next(list(p) for p in all_pos if list(p[:4]) != span)
        direct_ev = sorted([call_ev, other_ev])
        contrast_ev = [other_ev]
        rl.verify_events(raw, direct_ev, contrast_ev)
        with self.assertRaises(ValueError):
            rl.verify_events(raw, direct_ev, direct_ev)

        env = rl.capture_environment({
            "pattern": rl.PATTERN, "tests": 1, "successfulTests": [rl.DIRECT_NAME],
            "importContrast": {"tests": 1, "successfulTests": [rl.IMPORT_NAME], "events": contrast_ev},
        })
        import platform
        env["python"] = platform.python_version()
        env["platform"] = "Windows-test"

        entry = lambda p, oid="a" * 40: types.SimpleNamespace(path=p, mode="100644", kind="blob", oid=oid)
        exact = {
            rl.SOURCE: entry(rl.SOURCE, rl.SOURCE_BLOB),
            rl.OWNER: entry(rl.OWNER),
            "tools/dex/runtime_python_trace.py": entry("tools/dex/runtime_python_trace.py"),
            "tools/dex/runtime_statement_evidence.py": entry("tools/dex/runtime_statement_evidence.py"),
        }
        with (
            mock.patch.object(cp, "require_evaluator"),
            mock.patch.object(snap_mod, "git", return_value=raw),
        ):
            rl.verify_receipt_route(ROOT, exact, [{"path": rl.SOURCE, "revision": rl.SOURCE_BLOB, "events": direct_ev}], env)

        # Exercise run_launcher() with mocked Trace, runpy, and importlib
        class FakeTrace:
            def __init__(self, events):
                self.events = {rl.SOURCE: set(map(tuple, events))}

            def run(self, fn):
                fn()

        def fake_run_path(_p, run_name=None):
            rl.unittest.runner.TextTestRunner(verbosity=0).run(["direct-suite"])
            raise SystemExit(0)

        fake_mod = types.SimpleNamespace(__file__=str(local))
        t_iter = iter([FakeTrace(direct_ev), FakeTrace(contrast_ev)])
        req = {"start": str(ROOT / "tools" / "dex"), "pattern": rl.PATTERN, "sources": [[rl.SOURCE, str(local), sha(raw)]]}
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(rpt, "Trace", side_effect=lambda *a, **k: next(t_iter)))
            stack.enter_context(mock.patch.object(rl.runpy, "run_path", side_effect=fake_run_path))
            stack.enter_context(mock.patch.object(rl.importlib, "import_module", return_value=fake_mod))
            stack.enter_context(mock.patch.object(rl.unittest.TestLoader, "loadTestsFromName", return_value=["import-suite"]))
            stack.enter_context(mock.patch.object(rpt, "discovery_ids", side_effect=[[rl.DIRECT_NAME], [rl.IMPORT_NAME]]))
            stack.enter_context(mock.patch.object(rpt, "completed_named_outcomes", side_effect=[{rl.DIRECT_NAME: "PASS"}, {rl.IMPORT_NAME: "PASS"}]))
            stack.enter_context(mock.patch.object(rl.unittest.runner.TextTestRunner, "run", return_value=types.SimpleNamespace()))
            out = rl.run_launcher(req)
        self.assertEqual(out["successfulTests"], [rl.DIRECT_NAME])
        self.assertEqual(out["importContrast"]["successfulTests"], [rl.IMPORT_NAME])


class ReviewWorkbenchAndWorkbenchWave57Contracts(unittest.TestCase):
    def test_review_workbench_build_adjudicate_summarize_and_run(self):
        commit, tree = "a" * 40, "b" * 40
        g_obj = {"kind": "exact-file", "partition": "source", "ids": ["c1", "c2"]}
        gid = sha(canonical(g_obj))

        def make_clause_row(cid, path, rev):
            ev = {"snapshot": tree, "revision": rev, "groups": [gid]}
            return {
                "id": cid, "path": path, "revision": rev, "mode": "100644", "category": "source-candidate", "partition": "source",
                "evidence": ev, "evidenceFingerprint": sha(canonical(ev)),
                "duplicationObservation": {"priority": "PRIORITY_REVIEW"},
                "qualification": "NOT_QUALIFIED", "clauses": {"dup": {"score": None}},
            }

        c1 = make_clause_row("c1", "js/a.js", "1" * 40)
        c2 = make_clause_row("c2", "js/b.js", "2" * 40)
        clause_map = {"c1": c1, "c2": c2}
        py_map = {k: {"id": k, "path": v["path"], "revision": v["revision"], "mode": "100644", "category": "source-candidate", "partition": "source", "units": []} for k, v in clause_map.items()}
        js_map = {k: dict(v) for k, v in py_map.items()}

        with (
            mock.patch.object(rwb, "exact_reconstruction", return_value=([g_obj], {})),
            mock.patch.object(rwb, "group_reconstruction", return_value=([], {})),
        ):
            packets = rwb.build_packets(clause_map, py_map, js_map, [g_obj])
            self.assertEqual(len(packets), 1)
            self.assertTrue(packets[0]["priority"])
            claim = {
                "groupId": gid, "packetFingerprint": packets[0]["packetFingerprint"],
                "disposition": "EXTRACTION_CANDIDATE", "reviewer": "astro",
                "rationale": "Both files share an identical helper body ready for consolidation.",
                "sources": [{"path": "js/a.js", "revision": "1" * 40}, {"path": "js/b.js", "revision": "2" * 40}],
            }
            adjudicated = rwb.adjudicate(packets, [claim])
            self.assertEqual(adjudicated[0]["reviewState"], "TRIAGED_NOT_PROVEN")
            cells = rwb.summarize_cells(clause_map, packets, adjudicated)
            self.assertEqual(cells[0]["reviewCoveragePercent"], 100.0)

            with tempfile.TemporaryDirectory(prefix="eveos-w57-rwb-") as tmp:
                base = Path(tmp)
                rev_file = base / "reviews.json"
                rev_file.write_text(json.dumps([claim]), encoding="utf-8")
                out_dir = base / "out"
                s_py = {"commit": commit, "tree": tree, "records": 2, "evidenceFingerprint": "fp-py"}
                s_js = {"commit": commit, "tree": tree, "records": 2, "evidenceFingerprint": "fp-js"}
                s_cl = {"commit": commit, "tree": tree, "records": 2, "evidenceFingerprint": "fp-cl", "priorEvidenceFingerprints": ["fp0", "fp-py", "fp-js"]}
                bundles = [
                    (s_cl, {"review-groups.json": canonical([g_obj])}, [c1, c2]),
                    (s_py, {}, list(py_map.values())),
                    (s_js, {}, list(js_map.values())),
                ]
                with (
                    mock.patch.object(rwb, "read_bundle", side_effect=bundles),
                    mock.patch.object(rwb, "indexed", side_effect=[py_map, js_map]),
                ):
                    summary = rwb.run(base / "p", base / "py", base / "js", rev_file, out_dir)
                self.assertEqual(summary["triagedGroups"], 1)
                self.assertTrue((out_dir / "summary.json").is_file())

    def test_workbench_bundle_status_cell_search_and_verify_repo(self):
        with tempfile.TemporaryDirectory(prefix="eveos-w57-wb-") as tmp:
            diag = Path(tmp)
            artifact = b'{"hello":1}\n'
            summary = {"commit": wb.BASE, "tree": wb.TREE, "artifactHashes": {"a.json": wb.sha(artifact)}}
            zbuf = io.BytesIO()
            with zipfile.ZipFile(zbuf, "w") as zf:
                zf.writestr("p/summary.json", wb.canonical(summary))
                zf.writestr("receipt.json", wb.canonical({"summary": summary}))
                zf.writestr("p/a.json", artifact)
            zbytes = zbuf.getvalue()
            (diag / "sample.zip").write_bytes(zbytes)
            with mock.patch.dict(wb.RECEIPTS, {"demo": ("sample.zip", wb.sha(zbytes))}):
                s_out, a_out = wb.bundle(diag, "demo", "p")
            self.assertEqual(s_out["tree"], wb.TREE)
            self.assertEqual(a_out["a.json"], artifact)

            # Build lightweight 5241-record Workbench fixture in memory (~20ms)
            records, gnodes, bounds_lines = [], [], []
            for idx in range(5241):
                cid = f"id-{idx:04d}"
                pth = f"js/f{idx:04d}.js"
                oid = f"{idx + 1:040x}"
                records.append({"id": cid, "path": pth, "oid": oid, "mode": "100644", "state": "active"})
                gnodes.append({"id": cid, "path": pth, "oid": oid, "mode": "100644"})
                b = {"id": cid, "path": pth, "revision": oid, "mode": "100644", "qualification": "NOT_QUALIFIED", "healthScore": None}
                b["evidenceFingerprint"] = wb.sha(wb.canonical(b))
                bounds_lines.append(json.dumps(b))
            graph_bytes = wb.canonical({"nodes": gnodes, "edges": [{"source": "id-0000", "target": "id-0001", "kind": "imports"}]})
            ctx_bytes = wb.canonical({"contexts": [{"id": "ctx1", "label": "main"}], "memberships": [{"cell": "id-0000", "context": "ctx1", "kind": "entry"}]})
            pkt = {"groupId": "g1", "packetFingerprint": "pf1", "members": [{"id": "id-0000"}]}
            clm = {"groupId": "g1", "packetFingerprint": "pf1", "disposition": "CONTEXT_SENSITIVE"}
            bundle_map = {
                "ledger": ({"inventoryCount": 5241}, {"identity-ledger-draft.json": wb.canonical({"records": records})}),
                "discovery": ({"artifactHashes": {"graph.json": wb.sha(graph_bytes)}}, {"graph.json": graph_bytes, "contexts.json": ctx_bytes}),
                "review": ({"evidenceFingerprint": "rev-fp", "triagedGroups": 1}, {"review-packets.json": wb.canonical([pkt]), "review-claims.json": wb.canonical([clm])}),
                "bounds": ({"evidenceFingerprint": "bnd-fp", "priorEvidenceFingerprints": ["rev-fp"]}, {"clause-bounds.jsonl": "\n".join(bounds_lines).encode(), "review-queues.json": wb.canonical({"q1": ["id-0000"]})}),
                "renewal": ({"priorEvidenceFingerprint": "bnd-fp", "discoveryGraphSha256": wb.sha(graph_bytes), "cellId": "id-0000", "originalRevision": f"{1:040x}"}, {}),
            }
            with (
                mock.patch.object(wb, "bundle", side_effect=lambda _d, k, _p: bundle_map[k]),
                mock.patch.object(wb, "validate", side_effect=lambda x: x),
            ):
                desk = wb.Workbench(diag)
            self.assertEqual(desk.status()["records"], 5241)
            self.assertEqual(desk.cell("js/f0000.js")["reviewGroups"], ["g1"])
            self.assertEqual(len(desk.search("f0000", limit=5)), 1)
            entries = [types.SimpleNamespace(path=r["path"], oid=r["oid"], mode=r["mode"]) for r in records]
            with mock.patch.object(wb, "snapshot", return_value=(wb.BASE, wb.TREE, entries)):
                desk.verify_repo(ROOT)


if __name__ == "__main__":
    unittest.main()
