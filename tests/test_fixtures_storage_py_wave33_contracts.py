"""Behavioral contracts for disposable storage fixture runners (selection, profile, snapshot crash)."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
STORAGE_DIR = ROOT / "tools" / "fixtures" / "storage"


def _load_storage_module(name: str):
    path = STORAGE_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"wave33_storage_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class _CrashExit(BaseException):
    def __init__(self, code: int):
        super().__init__(f"exit:{code}")
        self.code = code


class StorageFixturesPythonContracts(unittest.TestCase):
    def test_selection_probe_all_four_policies(self):
        mod = _load_storage_module("selection_probe")
        expected_status = {
            "conditional": ("PASS", 0),
            "review": ("PASS", 0),
            "commit": ("PASS", 0),
        }
        orig_cwd = os.getcwd()
        orig_env = dict(os.environ)
        for policy, (want_status, want_findings) in expected_status.items():
            with tempfile.TemporaryDirectory(prefix=f"w33-sel-{policy}-") as tmp:
                base = Path(tmp).resolve()
                case = base / "case"
                case.mkdir()
                out = base / f"{policy}.json"
                try:
                    os.chdir(case)
                    mod.run(ROOT, case, out, policy)
                finally:
                    os.chdir(orig_cwd)
                    for k in list(os.environ):
                        if k not in orig_env:
                            os.environ.pop(k, None)
                    os.environ.update(orig_env)
                    for mname in list(sys.modules):
                        if mname.startswith("server_modules") or mname == "modular_storage_facade_smoke":
                            sys.modules.pop(mname, None)
                report = json.loads(out.read_text(encoding="utf-8"))
                self.assertEqual(report["status"], want_status, f"{policy} report={report}")
                self.assertEqual(report["policy"], policy)
                self.assertEqual(len(report["findings"]), want_findings)
                self.assertTrue(report["rows"] and all(r["pass"] for r in report["rows"]))

    def test_facade_profile_actual_synthetic_and_matrix(self):
        mod = _load_storage_module("facade_profile")
        orig_cwd = os.getcwd()
        orig_env = dict(os.environ)
        for synthetic, count, min_ops in ((False, 12, 15), (True, 12, 10)):
            with tempfile.TemporaryDirectory(prefix="w33-prof-") as tmp:
                base = Path(tmp).resolve()
                case = base / "case"
                case.mkdir()
                out = base / "profile.json"
                try:
                    os.chdir(case)
                    mod.child(ROOT, case, out, count, synthetic)
                finally:
                    os.chdir(orig_cwd)
                    for k in list(os.environ):
                        if k not in orig_env:
                            os.environ.pop(k, None)
                    os.environ.update(orig_env)
                    for mname in list(sys.modules):
                        if mname.startswith("server_modules"):
                            sys.modules.pop(mname, None)
                data = json.loads(out.read_text(encoding="utf-8"))
                self.assertEqual(data["status"], "PASS")
                self.assertEqual(data["bookmarks"], count)
                self.assertTrue(data["sourcePreserved"] and data["staleRejected"] and data["journalRetired"])
                self.assertGreaterEqual(len(data["operations"]), min_ops)

        with tempfile.TemporaryDirectory(prefix="w33-prof-mat-") as tmp:
            out_dir = Path(tmp).resolve() / "matrix-out"

            def fake_run(args, cwd, capture_output, timeout):
                out_file = Path(args[args.index("--out") + 1])
                cnt = int(args[args.index("--count") + 1])
                out_file.write_text(json.dumps({"status": "PASS", "bookmarks": cnt, "operations": []}), encoding="utf-8")
                return SimpleNamespace(returncode=0, stdout=b"ok", stderr=b"")

            with patch.object(mod.subprocess, "run", side_effect=fake_run):
                mod.matrix(ROOT, out_dir, True)
            summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["status"], "PASS")
            self.assertEqual(summary["fixture"], "synthetic-storage")
            self.assertEqual(len(summary["results"]), 2)

    def test_snapshot_crash_backup_restore_and_matrix(self):
        mod = _load_storage_module("snapshot_crash")
        orig_cwd = os.getcwd()
        orig_env = dict(os.environ)
        cases = (
            ("backup", "intent", "OLD_PRESERVED"),
            ("backup", "new-promoted", "NEW_COMMITTED"),
            ("backup", "complete", "NO_TRANSACTION"),
            ("restore", "intent", "OLD_RECOVERED"),
            ("restore", "new-promoted", "NEW_RECOVERED"),
        )
        for operation, phase, want_verdict in cases:
            with tempfile.TemporaryDirectory(prefix=f"w33-crash-{operation}-{phase}-") as tmp:
                case = Path(tmp).resolve() / "case"
                case.mkdir()
                try:
                    os.chdir(case)
                    with patch.object(mod.os, "_exit", side_effect=lambda code: (_ for _ in ()).throw(_CrashExit(code))):
                        with self.assertRaises(_CrashExit) as ctx:
                            mod.child(ROOT, case, operation, phase, "crash", False)
                    self.assertEqual(ctx.exception.code, mod.EXIT)
                    for mname in list(sys.modules):
                        if mname.startswith("server_modules"):
                            sys.modules.pop(mname, None)
                    mod.child(ROOT, case, operation, phase, "recover", False)
                finally:
                    os.chdir(orig_cwd)
                    for k in list(os.environ):
                        if k not in orig_env:
                            os.environ.pop(k, None)
                    os.environ.update(orig_env)
                    for mname in list(sys.modules):
                        if mname.startswith("server_modules"):
                            sys.modules.pop(mname, None)
                res = json.loads((case / "result.json").read_text(encoding="utf-8"))
                self.assertEqual(res["verdict"], want_verdict)
                self.assertTrue(res["settingsPreserved"] and res["preCrashTokenRejected"] and res["controlRetired"])

        with tempfile.TemporaryDirectory(prefix="w33-crash-mat-") as tmp:
            out_dir = Path(tmp).resolve() / "snap-matrix"

            def fake_run(cmd, cwd, env, capture_output, timeout):
                action = cmd[cmd.index("--action") + 1]
                case_dir = Path(cmd[cmd.index("--child") + 1])
                if action == "crash":
                    (case_dir / "witness.json").write_text('{"ok":true}', encoding="utf-8")
                    return SimpleNamespace(returncode=mod.EXIT, stdout=b"", stderr=b"")
                (case_dir / "result.json").write_text('{"verdict":"OLD_PRESERVED","controlRetired":true}', encoding="utf-8")
                return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

            with patch.object(mod.subprocess, "run", side_effect=fake_run):
                mod.matrix(ROOT, out_dir, True)
            summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["status"], "PASS")
            self.assertEqual(summary["count"], 14)


if __name__ == "__main__":
    unittest.main()
