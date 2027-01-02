"""Wave 55A behavioral contracts for case_reuse external-import precision and per-class timed-qualification expansion."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DEX_DIR = str(ROOT / "tools" / "dex")
QUAL_DIR = str(ROOT / "tools" / "qualification")
for d in (DEX_DIR, QUAL_DIR):
    if d not in sys.path:
        sys.path.insert(0, d)

import check_reuse
import eveos_scope_expand as ese
import observe_batch


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=Fixture", "-c", "user.email=f@example.invalid",
         "-c", "core.hooksPath=.no-hooks", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


class ExternalImportReusePrecisionContracts(unittest.TestCase):
    def test_external_package_lazy_lookup_does_not_poison_footprint_with_git(self):
        with tempfile.TemporaryDirectory(prefix="eveos-w55-ext-") as tmp:
            base = Path(tmp).resolve()
            ext_site = base / "external_site"
            ext_pkg = ext_site / "fake_ext_pkg"
            ext_pkg.mkdir(parents=True)
            (ext_pkg / "__init__.py").write_text(
                "def __getattr__(name):\n    if name == 'LazySym':\n        return 42\n    raise AttributeError(name)\n",
                encoding="utf-8",
            )
            repo = base / "repo"
            repo.mkdir()
            _git(repo, "init", "-q")
            (repo / "test_sample.py").write_text(
                "import sys, unittest\n"
                f"sys.path.insert(0, {str(ext_site)!r})\n"
                "from fake_ext_pkg import LazySym\n"
                "class S(unittest.TestCase):\n"
                "    def test_lazy(self):\n"
                "        self.assertEqual(LazySym, 42)\n"
                "if __name__ == '__main__':\n"
                "    unittest.main()\n",
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "init")

            argv = ["python", "-B", "-m", "unittest", "-q", "test_sample.py"]
            rec = observe_batch.run_isolated(repo, argv)
            self.assertEqual(rec["code"], 0, rec.get("output"))
            self.assertNotIn("git:", rec["reads"])
            for crow in rec["cases"].values():
                self.assertNotIn("git:", crow.get("reads") or [])

            # Persist receipt and verify adding an unrelated file inside repo/sub/ does NOT invalidate reuse.
            observe_batch.persist_batch(repo, [rec], source_ok=True)
            carry_before, _, changed_before = check_reuse.decide(repo, argv)
            self.assertTrue(carry_before, changed_before)
            sub = repo / "unrelated_dir"
            sub.mkdir()
            (sub / "new_test.py").write_text("x = 1\n", encoding="utf-8")
            carry_after, _, changed_after = check_reuse.decide(repo, argv)
            self.assertTrue(carry_after, f"unrelated repo file must not invalidate external-pkg check: {changed_after}")

    def test_empty_search_locations_still_fails_closed_to_git(self):
        with tempfile.TemporaryDirectory(prefix="eveos-w55-empty-") as tmp:
            repo = Path(tmp).resolve()
            _git(repo, "init", "-q")
            (repo / "test_empty_path.py").write_text(
                "import types, sys, unittest\n"
                "m = types.ModuleType('ghost_pkg')\n"
                "m.__path__ = []\n"
                "sys.modules['ghost_pkg'] = m\n"
                "class E(unittest.TestCase):\n"
                "    def test_missing_in_empty_path(self):\n"
                "        with self.assertRaises(ModuleNotFoundError):\n"
                "            import ghost_pkg.missing_child\n"
                "if __name__ == '__main__':\n"
                "    unittest.main()\n",
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "init")

            argv = ["python", "-B", "-m", "unittest", "-q", "test_empty_path.py"]
            rec = observe_batch.run_isolated(repo, argv)
            self.assertEqual(rec["code"], 0, rec.get("output"))
            all_case_reads = {r for crow in rec["cases"].values() for r in (crow.get("reads") or [])}
            self.assertIn("git:", all_case_reads)


class TimedQualificationPerClassExpansionContracts(unittest.TestCase):
    def test_expands_timed_qualification_script_into_three_unittest_class_leaves(self):
        argv = ["python", "-B", "tools/qualification/test_eveos_timed_qualification.py", "-q"]
        leaves = ese.expand_test_leaf(argv, ROOT)
        self.assertIsNotNone(leaves)
        stems = [stem for stem, _cmd in leaves]
        self.assertEqual(
            set(stems),
            {"TimedQualificationTests", "TimedExecutionEvidenceTests", "DexGatePassesTests", "GuardrailsExpansionContractTests"},
        )
        for stem, cmd in leaves:
            self.assertEqual(cmd[:4], ["python", "-B", "-m", "unittest"])
            self.assertIn("-q", cmd)
            self.assertTrue(cmd[-1].endswith(f".{stem}"))

    def test_non_target_direct_python_script_stays_unexpanded(self):
        self.assertIsNone(ese.expand_unittest_script(["python", "-B", "tools/smoke/other.py"], ROOT))
        self.assertIsNone(ese.expand_unittest_script(["python", "-B", "tools/qualification/test_eveos_timed_qualification.py", "--bad"], ROOT))


if __name__ == "__main__":
    unittest.main()
