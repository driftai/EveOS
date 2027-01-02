"""Behavioral contracts for agent_governor, eveos_publication_scope, and tlo_rehearsal_support."""

from __future__ import annotations

import http.server
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
QUAL_DIR = ROOT / "tools" / "qualification"
if str(QUAL_DIR) not in sys.path:
    sys.path.insert(0, str(QUAL_DIR))

import agent_governor as gov
from agent_governor_test import isolated_git_environment
import eveos_publication_scope as pub_scope
import tlo_rehearsal_support as tlo_sup


def _init_temp_git_repo(base: Path) -> tuple[Path, Path, str]:
    remote = base / "remote.git"
    repo = base / "repo"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    subprocess.run(["git", "init", "-b", gov.BRANCH, str(repo)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    for k, v in (
        ("user.name", "Test Bot"),
        ("user.email", "test@example.invalid"),
        ("core.hooksPath", "tools/hooks"),
    ):
        subprocess.run(["git", "-C", str(repo), "config", k, v], check=True)
    (repo / "tools/hooks").mkdir(parents=True)
    (repo / "tools/hooks/pre-push").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (repo / ".gitignore").write_text("data/runtime/\n", encoding="utf-8")
    (repo / "app.txt").write_text("v1\n", encoding="utf-8")
    (repo / "draft.txt").write_text("draft-v1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, stdout=subprocess.PIPE)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", str(remote)], check=True)
    subprocess.run(["git", "-C", str(repo), "push", "-u", "origin", gov.BRANCH], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    head = gov.git(repo, "rev-parse", "HEAD")
    return repo, remote, head


class AgentGovernorContracts(unittest.TestCase):
    def setUp(self):
        # Hooks can select the parent checkout. On Windows, restoring a patched
        # environment can also drop empty Git config values but leave their count.
        self.enterContext(isolated_git_environment())

    def test_baseline_shelf_restore_gates_assets_and_publish(self):
        with tempfile.TemporaryDirectory(prefix="gov-w29-") as tmp:
            base = Path(tmp)
            repo, _remote, head = _init_temp_git_repo(base)
            run_dir = repo / "data/runtime/smoke-results/agent-governor/r1"
            run_dir.mkdir(parents=True)

            gov.verify_baseline(repo, head, clean=True)
            with self.assertRaisesRegex(RuntimeError, "UNEXPECTED_BRANCH_OR_HEAD"):
                gov.verify_baseline(repo, "0" * 40, clean=True)

            # Dirty tracked preserved file + allowed file
            (repo / "draft.txt").write_text("draft-wip\n", encoding="utf-8")
            (repo / "app.txt").write_text("v2\n", encoding="utf-8")
            self.assertEqual(gov.changed_files(repo), ["app.txt", "draft.txt"])
            self.assertEqual(gov.allowable_files(repo, ["app.txt"], preserved=["draft.txt"]), ["app.txt"])
            with self.assertRaisesRegex(RuntimeError, "UNAUTHORIZED_FILE_SET"):
                gov.allowable_files(repo, ["other.txt"], preserved=["draft.txt"])

            draft_hashes = gov.hash_files(repo, ["draft.txt"])
            gov.verify_preserved(repo, ["draft.txt"], draft_hashes)

            # atomic_json, event, observed_codex_identity, quota
            receipt = {
                "schema": "eveos.agent-governor.v1",
                "expectedHead": head,
                "preservedFiles": ["draft.txt"],
                "preservedHashes": draft_hashes,
                "allowedFiles": ["app.txt"],
                "sourceHashes": gov.hash_files(repo, ["app.txt"]),
                "commitMessage": "test(gov): publish wave29",
            }
            gov.event(run_dir, receipt, "QUALIFIED")
            self.assertEqual(json.loads((run_dir / "receipt.json").read_text(encoding="utf-8"))["state"], "QUALIFIED")

            log_path = run_dir / "codex-run.log"
            log_path.write_text("model: gpt-5.2-codex\nreasoning effort: medium\n", encoding="utf-8")
            self.assertEqual(gov.observed_codex_identity(log_path), {"model": "gpt-5.2-codex", "effort": "medium"})
            self.assertEqual(gov.observed_codex_identity(run_dir / "missing.log"), {"model": None, "effort": None})

            with mock.patch.object(gov, "command", return_value=mock.Mock(returncode=0, stdout='{"state":"OK"}')):
                q = gov.quota(repo, run_dir, "before")
                self.assertEqual(q["state"], "OK")
            with mock.patch.object(gov, "command", return_value=mock.Mock(returncode=0, stdout="not-json")):
                q_bad = gov.quota(repo, run_dir, "bad")
                self.assertEqual(q_bad["state"], "UNAVAILABLE")

            # run_gates pass & fail
            with mock.patch.object(gov, "GATES", [("g1", ["python", "-V"])]), \
                 mock.patch.object(gov, "command", return_value=mock.Mock(returncode=0)):
                self.assertTrue(gov.run_gates(repo, run_dir, receipt))
            with mock.patch.object(gov, "GATES", [("g1", ["python", "-V"])]), \
                 mock.patch.object(gov, "command", return_value=mock.Mock(returncode=1)):
                self.assertFalse(gov.run_gates(repo, run_dir, receipt))
                self.assertEqual(receipt["failedGate"], "g1")

            # sync_runtime_assets ok + failure
            real_cmd = gov.command
            def _fake_npm(argv, **kw):
                return mock.Mock(returncode=0) if argv and argv[0] == "npm" else real_cmd(argv, **kw)
            with mock.patch.object(gov, "command", side_effect=_fake_npm):
                gov.sync_runtime_assets(repo, run_dir, ["app.txt"], ["draft.txt"])
            with mock.patch.object(gov, "command", return_value=mock.Mock(returncode=2)):
                with self.assertRaisesRegex(RuntimeError, "ASSET_SYNC_FAILED"):
                    gov.sync_runtime_assets(repo, run_dir, ["app.txt"], ["draft.txt"])

            # Full publish against real temp bare remote, shelving & restoring preserved draft.txt
            receipt["state"] = "QUALIFIED"
            gov.publish(repo, run_dir, receipt, ["app.txt"])
            self.assertEqual(receipt["state"], "PUBLISHED")
            self.assertEqual((repo / "draft.txt").read_text(encoding="utf-8"), "draft-wip\n")
            self.assertEqual(gov.remote_sha(repo), gov.git(repo, "rev-parse", "HEAD"))

    def test_main_status_plan_and_quota_blocked_run(self):
        with tempfile.TemporaryDirectory(prefix="gov-main-") as tmp:
            base = Path(tmp)
            repo, _remote, head = _init_temp_git_repo(base)
            run_dir = repo / "data/runtime/smoke-results/agent-governor/r2"
            mission = repo / "data/runtime/mission.txt"
            mission.parent.mkdir(parents=True, exist_ok=True)
            mission.write_text("do work", encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(gov.main(["status", "--repo", str(repo), "--run-dir", str(run_dir)]), 0)
            self.assertIn("NO_RECEIPT", buf.getvalue())

            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(gov.main(["plan", "--repo", str(repo), "--run-dir", str(run_dir)]), 0)
            self.assertIn("modelPolicy", buf.getvalue())

            with self.assertRaises(SystemExit):
                gov.main(["status", "--repo", str(repo), "--run-dir", str(base / "outside")])

            with mock.patch.object(gov, "quota", return_value={"state": "BLOCKED"}), \
                 mock.patch.object(gov, "quota_decision", return_value={"permitted": False, "reason": "low"}):
                rc = gov.main([
                    "run", "--repo", str(repo), "--run-dir", str(run_dir),
                    "--expected-head", head, "--mission", str(mission),
                    "--allow-file", "app.txt",
                ])
                self.assertEqual(rc, 3)


class PublicationScopeContracts(unittest.TestCase):
    def test_publication_keeps_custom_browser_identity_and_redacts_misses(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sys, 'path', [str(ROOT/'tools/dex'), *sys.path]):
            import check_reuse
            import observe_batch
            root = Path(tmp)
            argv = ['node', 'check.js']
            (root/'check.js').write_text('process.exit(0)')
            (root/'package.json').write_text(json.dumps({'scripts': {'suite': 'node check.js'}}))
            env = {'PLAYWRIGHT_BROWSERS_PATH': 'private-install', 'PATH': os.environ['PATH']}
            def execute(_, command, *, log_path, **kwargs):
                self.assertEqual(command, argv)
                log_path.touch()
                return {'code': 0}
            with mock.patch.object(pub_scope, 'ROOT', root), mock.patch.object(os, 'environ', env), \
                 mock.patch.object(pub_scope, '_can_reuse', return_value=True), \
                 mock.patch.object(check_reuse, 'source_witness', return_value=None), \
                 mock.patch.object(observe_batch, 'run_isolated', side_effect=execute) as run, \
                 mock.patch.object(observe_batch, 'persist_batch'), redirect_stdout(io.StringIO()):
                check_reuse.record(root, argv, 0, {'check.js': 1}, source_stable=True,
                                   caseImportPolicy=check_reuse.CASE_IMPORT_POLICY)
                self.assertEqual(pub_scope.run_publication(['suite']), 0)
                run.assert_not_called()
                env['PLAYWRIGHT_BROWSERS_PATH'] = 'other-private-install'
                self.assertEqual(pub_scope.run_publication(['suite']), 0)
                run.assert_called_once()
            reports = sorted((root/'data/runtime/smoke-results/publication').glob('*/reuse.json'))
            self.assertEqual([json.loads(p.read_text())['reused'] for p in reports], [1, 0])
            self.assertEqual(json.loads(reports[-1].read_text())['reasons'], {'context: browser': 1})
            self.assertNotIn('private-install', reports[-1].read_text())

    def test_owned_fast_guardrails_use_fresh_leaves_and_block_after_failure(self):
        import shutil
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('tools/smoke/eveos_profile_runner.mjs', 'tools/smoke/helpers/quiet_child_suite.js'):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, root / name)
            owner = root / 'tools/qualification/eveos_publication_scope.py'
            owner.parent.mkdir()
            owner.write_text("import sys; print('guard arguments', *sys.argv[1:]); sys.exit(7)")
            (root / 'package.json').write_text(json.dumps({'scripts': {
                'dex:guardrails': 'python -B tools/qualification/eveos_publication_scope.py --guardrails',
                'test:guardrails': 'node -e "console.log(123456); process.exit(2)"',
                'smoke:regressions': 'node -e "console.log(654321)"'}}))
            env = dict(os.environ, EVEOS_EVENT_BUS_OWNED_RUN='fixture', EVEOS_REQUIRE_FRESH_SMOKES='1',
                       EVEOS_VISIBLE_TEST_CONSOLE='0', EVEOS_SERIAL_PROFILE='0', DEX_OBSERVE='1', DEX_FULL='0')
            for key in ('DEX_OBSERVE_ROOT', 'EVEOS_DEX_CAPTURE_DIR'):
                env.pop(key, None)
            env.pop('EVEOS_TIMED_CHILD_REPORT_DIR', None)
            def fail_guard(**overrides):
                result = subprocess.run(['node', 'tools/smoke/eveos_profile_runner.mjs', '--profile', 'fast',
                                         '--scoped', '--verbose'], cwd=root, env={**env, **overrides},
                                        text=True, capture_output=True, timeout=30)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('654321', result.stdout)
                return result.stdout
            self.assertIn('guard arguments --guardrails --full', fail_guard())
            self.assertIn('123456', fail_guard(EVEOS_SERIAL_PROFILE='1'))

    def test_windows_publication_matches_explicit_console_and_browser_settings(self):
        import ntpath
        def launch(env, console=True, extra=()):
            seen = []
            def capture(scripts, *, fresh):
                seen.append((dict(os.environ), fresh))
                return 0
            with mock.patch.object(os, 'environ', env.copy()), mock.patch.object(sys, 'platform', 'win32'), \
                 mock.patch.object(sys, 'argv', ['publish', '--guardrails', *extra]), \
                 mock.patch.object(os, 'open', return_value=27, side_effect=None if console else OSError()), \
                 mock.patch.object(os, 'close'), mock.patch.object(pub_scope, 'run_publication', capture):
                self.assertEqual(pub_scope.main(), 0)
            return seen[0]

        base = {'LOCALAPPDATA': r'C:\Fixture User\Local'}
        explicit = dict(base, EVEOS_VISIBLE_TEST_CONSOLE='1',
                        PLAYWRIGHT_BROWSERS_PATH=ntpath.join(base['LOCALAPPDATA'], 'ms-playwright'))
        self.assertEqual(launch(base), (explicit, False))
        self.assertEqual(launch(explicit), (explicit, False))
        override = dict(base, EVEOS_VISIBLE_TEST_CONSOLE='0', PLAYWRIGHT_BROWSERS_PATH='0')
        self.assertEqual(launch(override, extra=['--full']), (override, True))
        for key in ('NPM_CONFIG_PLAYWRIGHT_BROWSERS_PATH', 'NPM_PACKAGE_CONFIG_PLAYWRIGHT_BROWSERS_PATH'):
            custom = {**base, key: 'custom'}
            detached, _ = launch(custom, console=False)
            self.assertEqual(detached['PLAYWRIGHT_BROWSERS_PATH'], 'custom')
            self.assertNotIn('EVEOS_VISIBLE_TEST_CONSOLE', detached)
        self.assertEqual(launch({}, console=False), ({}, False))

    def test_direct_parts_parallel_safety_lpt_and_plan_cli(self):
        self.assertEqual(pub_scope.publication_scripts([{"label": "other"}]), ["test:guardrails"])
        self.assertEqual(
            pub_scope.publication_scripts([
                {"label": "guardrails"},
                {"label": "x", "script": "smoke:audioflix-mode-requirements"},
            ]),
            ["test:guardrails:shared", "smoke:audioflix-mode-requirements"],
        )

        self.assertEqual(
            pub_scope._direct_parts("python3 -B a.py && npm run --silent sub && node --test tests/*_contracts.test.cjs"),
            [("argv", ["python", "-B", "a.py"]), ("npm-run", "sub"), ("argv", ["node", "--test", "tests/*_contracts.test.cjs"])],
        )
        self.assertIsNone(pub_scope._direct_parts("node a.js | cat"))
        self.assertIsNone(pub_scope._direct_parts("bash script.sh"))
        self.assertIsNone(pub_scope._direct_parts("node *.js"))
        self.assertIsNotNone(pub_scope._direct_parts("python -m unittest discover -s tests -p 'test_*.py'"))

        self.assertTrue(pub_scope.is_parallel_safe_leaf(["python", "-B", "-c", "print(1)"]))
        self.assertFalse(pub_scope.is_parallel_safe_leaf(["node", "tools/smoke/require-eveos-control-plane.js"]))
        self.assertFalse(pub_scope.is_parallel_safe_leaf(["npm", "run", "x"]))

        self.assertEqual(pub_scope._lpt_weight(("x", ["node", "a.js"]), {"node a.js": {"seconds": 9.5}}), 9.5)
        self.assertGreater(pub_scope._lpt_weight(("test:publication-hooks", ["node", "b.js"]), {}), 10.0)
        self.assertGreaterEqual(pub_scope._guardrail_jobs(3), 1)
        self.assertFalse(pub_scope._can_reuse(fresh=True))

        # Test expand_guardrail_commands and run_publication / run_profile_leaves with isolated mocked runners
        expanded = pub_scope.expand_guardrail_commands(["test:guardrails:shared"])
        self.assertTrue(len(expanded) >= 5)

        with tempfile.TemporaryDirectory(prefix="pubscope-w29-") as tmp:
            fake_root = Path(tmp)
            fake_pkg = {"scripts": {"s1": "python -B -c 'print(1)'", "s2": "node -e 'process.exit(0)'"}}
            (fake_root / "package.json").write_text(json.dumps(fake_pkg), encoding="utf-8")
            with mock.patch.object(pub_scope, "ROOT", fake_root), \
                 mock.patch.object(pub_scope, "_can_reuse", return_value=False), \
                 mock.patch.object(pub_scope.subprocess, "run", return_value=mock.Mock(returncode=0)):
                self.assertEqual(pub_scope.run_publication(["s1", "s2"], fresh=True), 0)
                with mock.patch.object(os, "environ", os.environ | {"DEX_OBSERVE": "0"}):
                    self.assertEqual(pub_scope.run_profile_leaves(["s1", "s2"], fresh=True), 0)

            with mock.patch.object(pub_scope, "ROOT", fake_root), \
                 mock.patch.object(pub_scope, "_can_reuse", return_value=False), \
                 mock.patch.object(pub_scope.subprocess, "run", return_value=mock.Mock(returncode=1)):
                self.assertEqual(pub_scope.run_publication(["s1"], fresh=True), 1)

        buf = io.StringIO()
        with mock.patch.object(sys, "argv", ["prog", "--scripts", "test:guardrails:shared", "--plan"]), \
             redirect_stdout(buf):
            self.assertEqual(pub_scope.main(), 0)
        plan_doc = json.loads(buf.getvalue())
        self.assertGreater(plan_doc["total"], 0)


class TloRehearsalSupportContracts(unittest.TestCase):
    def test_binding_validation_bounded_lines_paths_http_and_git_preflight(self):
        rev = tlo_sup.profile_revision()
        self.assertEqual(len(rev), 16)
        with self.assertRaises(tlo_sup.RehearsalError):
            tlo_sup.profile_revision(ROOT / "nonexistent-tlo-profile.md")

        ver = tlo_sup.server_status_version()
        self.assertTrue(len(ver) > 0)

        binding = tlo_sup.repository_binding()
        self.assertIn(binding["status"], ("MATCH", "VERSION_MISMATCH"))
        self.assertIn("runtime", binding["expected"])

        proc_ok = tlo_sup.run_process([sys.executable, "-c", "print('hi')"], timeout=10)
        self.assertEqual(proc_ok["status"], 0)
        proc_err = tlo_sup.run_process(["__nonexistent_bin_w29__"], timeout=5)
        self.assertIsNone(proc_err["status"])
        self.assertTrue(proc_err["error"])

        lines = tlo_sup.bounded_lines("\x1b[31mError: bad\x1b[0m\nnormal line\nFAIL case")
        self.assertEqual(lines, ["Error: bad", "FAIL case"])
        self.assertEqual(tlo_sup.bounded_lines("alpha\nbeta"), ["alpha", "beta"])

        nexus_tests = sorted((ROOT / "tools/Nexus-Browser/tests").glob("*.js"))
        self.assertTrue(nexus_tests)
        rel = nexus_tests[0].relative_to(ROOT).as_posix()
        self.assertEqual(tlo_sup.safe_test_path(rel), nexus_tests[0].resolve())
        with self.assertRaises(tlo_sup.RehearsalError):
            tlo_sup.safe_test_path("package.json")

        # Ephemeral loopback HTTP server for http_json
        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({"ok": True, "service": "eveos-local-server"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *args):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with mock.patch.object(tlo_sup, "eveos_port", return_value=srv.server_address[1]):
                code, payload = tlo_sup.http_json("GET", "/api/status", timeout=5)
                self.assertEqual(code, 200)
                self.assertEqual(payload["service"], "eveos-local-server")
        finally:
            srv.shutdown()
            srv.server_close()

        # validate_running_eveos & validate_live_tlo
        expected_bind = {
            "expected": {
                "serverStatusVersion": "2.0",
                "provider": "local-moe",
                "runtime": {"modelId": "qwen-test"},
            }
        }
        with mock.patch.object(tlo_sup, "eveos_port", return_value=8765):
            ok_ev = tlo_sup.validate_running_eveos(
                {"service": "eveos-local-server", "version": "2.0", "port": 8765, "sourceFingerprint": "fp1"},
                expected_bind,
                expected_fingerprint="fp1",
            )
            self.assertEqual(ok_ev["status"], "MATCH")
            bad_ev = tlo_sup.validate_running_eveos({"service": "other", "version": "1.0", "port": 1}, expected_bind, expected_fingerprint="fp1")
            self.assertEqual(bad_ev["status"], "VERSION_MISMATCH")

        ok_tlo = tlo_sup.validate_live_tlo(
            {
                "canChat": True, "state": "ready",
                "agent": {"provider": "local-moe", "activeModelId": "qwen-test", "configuredModelId": "qwen-test", "definition": {"revision": "r1"}},
                "localMoe": {"state": "running", "runtimeReady": True, "owned": True},
            },
            expected_bind,
        )
        self.assertEqual(ok_tlo["status"], "MATCH")
        bad_tlo = tlo_sup.validate_live_tlo({"canChat": False, "state": "down", "agent": {}, "localMoe": {}}, expected_bind)
        self.assertEqual(bad_tlo["status"], "VERSION_MISMATCH")
        self.assertGreaterEqual(len(bad_tlo["mismatches"]), 4)

        # git_preflight branches via mocks
        with mock.patch.object(tlo_sup, "run_process", return_value={"status": 0, "stdout": "", "stderr": "", "error": ""}), \
             mock.patch.object(tlo_sup, "git_text", side_effect=["main", "a" * 40, "a" * 40, ""]), \
             mock.patch.object(tlo_sup, "git_worktree_paths", return_value=[]):
            pf = tlo_sup.git_preflight("main")
            self.assertTrue(pf["worktreeClean"])

        with mock.patch.object(tlo_sup, "run_process", return_value={"status": 0, "stdout": "", "stderr": "", "error": ""}), \
             mock.patch.object(tlo_sup, "git_text", side_effect=["other", "a" * 40, "a" * 40, ""]), \
             mock.patch.object(tlo_sup, "git_worktree_paths", return_value=[]):
            with self.assertRaises(tlo_sup.RehearsalError) as ctx:
                tlo_sup.git_preflight("main")
            self.assertEqual(ctx.exception.state, "BRANCH_MISMATCH")

        with mock.patch.object(tlo_sup, "run_process", return_value={"status": 0, "stdout": "", "stderr": "", "error": ""}), \
             mock.patch.object(tlo_sup, "git_text", side_effect=["main", "a" * 40, "a" * 40, " M foo.js"]), \
             mock.patch.object(tlo_sup, "git_worktree_paths", return_value=["foo.js"]), \
             mock.patch.object(tlo_sup, "worktree_digest", return_value="d" * 64):
            with self.assertRaises(tlo_sup.RehearsalError) as ctx:
                tlo_sup.git_preflight("main", allowed_dirty_paths=["bar.js"])
            self.assertEqual(ctx.exception.state, "DIRTY_WORKTREE")


if __name__ == "__main__":
    unittest.main()
