"""Wave 49B CRITICAL behavioral contracts for tools/qualification/agent_governor.py."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
QUAL_DIR = ROOT / 'tools' / 'qualification'
if str(QUAL_DIR) not in sys.path:
    sys.path.insert(0, str(QUAL_DIR))

import agent_governor as gov  # noqa: E402


def _init_repo(base: Path) -> tuple[Path, str]:
    repo = base / 'repo'
    repo.mkdir()
    def git(*args):
        return subprocess.check_output(['git', '-C', str(repo), *args], stderr=subprocess.PIPE).decode().strip()
    git('init', '-q', '-b', gov.BRANCH)
    (repo / '.gitignore').write_text('data/runtime/\n', encoding='utf-8')
    (repo / 'tools' / 'hooks').mkdir(parents=True)
    (repo / 'tools' / 'hooks' / 'pre-push').write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    (repo / 'app.py').write_text('x = 1\n', encoding='utf-8')
    (repo / 'draft.py').write_text('d = 1\n', encoding='utf-8')
    git('add', '.gitignore', 'tools/hooks/pre-push', 'app.py', 'draft.py')
    git('-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'core.hooksPath=.empty', 'commit', '-qm', 'base')
    return repo, git('rev-parse', 'HEAD')


class AgentGovernorHelpersAndShelfTests(unittest.TestCase):
    def test_baseline_allowable_files_and_codex_command_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, head = _init_repo(Path(tmp))
            with self.assertRaisesRegex(RuntimeError, 'GIT_COMMAND_FAILED'):
                gov.git(repo, 'rev-parse', '--verify', 'refs/does-not-exist')
            with self.assertRaisesRegex(RuntimeError, 'UNEXPECTED_BRANCH_OR_HEAD'):
                gov.verify_baseline(repo, '0' * 40, clean=True)

            # Non-empty worktree & missing pre-push hook checks.
            (repo / 'app.py').write_text('x = 2\n', encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'NONEMPTY_WORKTREE'):
                gov.verify_baseline(repo, head, clean=True)
            gov.verify_baseline(repo, head, clean=True, preserved=['app.py'])
            (repo / 'tools' / 'hooks' / 'pre-push').unlink()
            with self.assertRaisesRegex(RuntimeError, 'PUBLICATION_HOOK_NOT_FOUND'):
                gov.verify_baseline(repo, head, clean=False)
            (repo / 'tools' / 'hooks' / 'pre-push').write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')

            # allowable_files guards: empty, unauthorized, runtime path, unsafe path.
            (repo / 'app.py').write_text('x = 1\n', encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'NO_CODE_CHANGES_TO_QUALIFY'):
                gov.allowable_files(repo, ['app.py'])
            (repo / 'app.py').write_text('x = 2\n', encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'UNAUTHORIZED_FILE_SET'):
                gov.allowable_files(repo, ['other.py'])
            (repo / 'data' / 'runtime').mkdir(parents=True)
            (repo / 'data' / 'runtime' / 'leak.txt').write_text('x', encoding='utf-8')
            with mock.patch.object(gov, 'changed_files', return_value=['app.py', 'data/runtime/leak.txt']):
                with self.assertRaisesRegex(RuntimeError, 'RUNTIME_OR_GIT_PATH_FORBIDDEN'):
                    gov.allowable_files(repo, ['app.py', 'data/runtime/leak.txt'])
            (repo / 'data' / 'runtime' / 'leak.txt').unlink()
            with mock.patch.object(gov, 'changed_files', return_value=['../escape.py']):
                with self.assertRaisesRegex(RuntimeError, 'UNSAFE_WORKTREE_PATH'):
                    gov.allowable_files(repo, ['../escape.py'])

            # codex_command & run_codex contracts.
            folder = repo / 'data/runtime/smoke-results/agent-governor/run1'
            folder.mkdir(parents=True)
            plan = {'model': 'gpt-5-codex', 'effort': 'high'}
            fake_boot = types.ModuleType('codex_exec_bootstrap')
            fake_boot.find_codex_executable = lambda: None
            fake_boot.check_contract = lambda exe: None
            fake_boot.build_argv = lambda exe, r, out: [exe, 'exec', '-o', str(out), '-']
            with mock.patch.dict(sys.modules, {'codex_exec_bootstrap': fake_boot}):
                with self.assertRaisesRegex(RuntimeError, 'CODEX_EXECUTABLE_UNAVAILABLE'):
                    gov.codex_command(repo, folder, plan)
                fake_boot.find_codex_executable = lambda: 'codex-fake'
                with mock.patch.object(gov, 'command', return_value=mock.Mock(returncode=1, stdout='', stderr='')):
                    with self.assertRaisesRegex(RuntimeError, 'CODEX_MODEL_EFFORT_FLAGS_UNAVAILABLE'):
                        gov.codex_command(repo, folder, plan)
                fake_boot.build_argv = lambda exe, r, out: [exe, 'exec', 'bad-tail']
                with mock.patch.object(gov, 'command', return_value=mock.Mock(returncode=0, stdout='--model --config', stderr='')):
                    with self.assertRaisesRegex(RuntimeError, 'UNEXPECTED_CODEX_BOOTSTRAP_LAYOUT'):
                        gov.codex_command(repo, folder, plan)
                fake_boot.build_argv = lambda exe, r, out: [exe, 'exec', '-o', str(out), '-']
                with mock.patch.object(gov, 'command', return_value=mock.Mock(returncode=0, stdout='--model --config', stderr='')):
                    argv = gov.codex_command(repo, folder, plan)
                    self.assertEqual(argv[-5:], ['--model', 'gpt-5-codex', '--config', 'model_reasoning_effort="high"', '-'])

            mission = folder / 'mission.txt'
            mission.write_text('hello mission', encoding='utf-8')
            py_echo = [sys.executable, '-B', '-c', 'import sys; print("GOT:" + sys.stdin.read())']
            with mock.patch.object(gov, 'codex_command', return_value=py_echo):
                rc = gov.run_codex(repo, folder, mission, plan)
            self.assertEqual(rc, 0)
            self.assertIn('GOT:hello mission', (folder / 'codex-run.log').read_text(encoding='utf-8'))

    def test_shelf_and_restore_preserved_error_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, _ = _init_repo(Path(tmp))
            folder = repo / 'run'
            folder.mkdir()
            self.assertIsNone(gov.shelf_preserved(repo, folder, ['draft.py']))
            self.assertIsNone(gov.restore_preserved(repo, None, {}))

            (repo / 'untracked.py').write_text('u = 1\n', encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'PRESERVED_FILE_MUST_BE_TRACKED'):
                gov.shelf_preserved(repo, folder, ['untracked.py'])
            (repo / 'untracked.py').unlink()

            (repo / 'draft.py').write_text('d = 2\n', encoding='utf-8')
            hashes = gov.hash_files(repo, ['draft.py'])
            with mock.patch.object(gov, 'command', side_effect=[
                mock.Mock(returncode=0, stdout=' M draft.py\n'),
                mock.Mock(returncode=0, stdout='draft.py\n'),
                mock.Mock(returncode=1, stdout=''),
                mock.Mock(returncode=1, stdout=''),
            ]):
                with self.assertRaisesRegex(RuntimeError, 'PRESERVED_FILE_SHELVE_FAILED'):
                    gov.shelf_preserved(repo, folder, ['draft.py'])

            # Real stash shelve & restore failure guards.
            shelf = gov.shelf_preserved(repo, folder, ['draft.py'])
            self.assertIsNotNone(shelf)
            with mock.patch.object(gov, 'command', return_value=mock.Mock(returncode=1)):
                with self.assertRaisesRegex(RuntimeError, 'PRESERVED_FILE_RESTORE_FAILED'):
                    gov.restore_preserved(repo, shelf, hashes)

            # Real restore succeeds cleanly; verify drop-failed and uncertain-stash guards.
            with mock.patch.object(gov, 'command', side_effect=[
                mock.Mock(returncode=0),  # stash apply
                mock.Mock(returncode=1),  # stash drop fails
            ]), mock.patch.object(gov, 'verify_preserved'), \
                    mock.patch.object(gov, 'changed_files', return_value=['draft.py']), \
                    mock.patch.object(gov, 'git', side_effect=[f"stash@{{0}}\t{shelf['oid']}", shelf['oid']]):
                with self.assertRaisesRegex(RuntimeError, 'PRESERVED_STASH_DROP_FAILED'):
                    gov.restore_preserved(repo, shelf, hashes)

            with mock.patch.object(gov, 'command', return_value=mock.Mock(returncode=0)), \
                    mock.patch.object(gov, 'verify_preserved'), \
                    mock.patch.object(gov, 'changed_files', return_value=['draft.py']), \
                    mock.patch.object(gov, 'git', return_value=''):
                with self.assertRaisesRegex(RuntimeError, 'PRESERVED_STASH_IDENTITY_UNCERTAIN'):
                    gov.restore_preserved(repo, shelf, hashes)

            gov.restore_preserved(repo, shelf, hashes)
            self.assertEqual((repo / 'draft.py').read_text(encoding='utf-8'), 'd = 2\n')


class AgentGovernorPublishAndMainTests(unittest.TestCase):
    def test_publish_guard_branches(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, head = _init_repo(Path(tmp))
            folder = repo / 'data/runtime/smoke-results/agent-governor/pub'
            folder.mkdir(parents=True)
            (repo / 'app.py').write_text('x = 2\n', encoding='utf-8')
            hashes = gov.hash_files(repo, ['app.py'])
            base_receipt = {
                'schema': 'eveos.agent-governor.v1', 'state': 'QUALIFIED', 'expectedHead': head,
                'preservedFiles': [], 'preservedHashes': {}, 'sourceHashes': hashes, 'commitMessage': 'feat: test pub',
            }

            with self.assertRaisesRegex(RuntimeError, 'NOT_QUALIFIED'):
                gov.publish(repo, folder, {**base_receipt, 'state': 'PREFLIGHT'}, ['app.py'])
            with self.assertRaisesRegex(RuntimeError, 'SOURCE_CHANGED_SINCE_QUALIFICATION'):
                gov.publish(repo, folder, {**base_receipt, 'sourceHashes': {'app.py': '0' * 64}}, ['app.py'])
            with mock.patch.object(gov, 'remote_sha', return_value='1' * 40):
                with self.assertRaisesRegex(RuntimeError, 'REMOTE_ADVANCED'):
                    gov.publish(repo, folder, dict(base_receipt), ['app.py'])
            with mock.patch.object(gov, 'remote_sha', return_value=head), \
                    mock.patch.object(gov, 'git', side_effect=[gov.BRANCH, head, ' M app.py', ' M app.py', 'wrong/hooks']):
                with self.assertRaisesRegex(RuntimeError, 'CANONICAL_HOOKS_NOT_ENABLED'):
                    gov.publish(repo, folder, dict(base_receipt), ['app.py'])

            # Hooks enabled -> diff check fail, stage fail, staged mismatch, commit fail.
            subprocess.check_call(['git', '-C', str(repo), 'config', '--local', 'core.hooksPath', 'tools/hooks'])
            real_cmd = gov.command
            with mock.patch.object(gov, 'remote_sha', return_value=head):
                with mock.patch.object(gov, 'command', side_effect=lambda argv, **kw: (
                        mock.Mock(returncode=1) if argv[:2] == ['git', 'diff'] else real_cmd(argv, **kw))):
                    with self.assertRaisesRegex(RuntimeError, 'DIFF_CHECK_FAILED'):
                        gov.publish(repo, folder, dict(base_receipt), ['app.py'])
                with mock.patch.object(gov, 'command', side_effect=lambda argv, **kw: (
                        mock.Mock(returncode=1) if argv[:2] == ['git', 'add'] else real_cmd(argv, **kw))):
                    with self.assertRaisesRegex(RuntimeError, 'STAGE_FAILED'):
                        gov.publish(repo, folder, dict(base_receipt), ['app.py'])
                with mock.patch.object(gov, 'command', side_effect=lambda argv, **kw: (
                        mock.Mock(returncode=1) if argv[:2] == ['git', 'commit'] else real_cmd(argv, **kw))):
                    with self.assertRaisesRegex(RuntimeError, 'COMMIT_FAILED_PRESERVE_INDEX'):
                        gov.publish(repo, folder, dict(base_receipt), ['app.py'])
                # Reset index after mocked commit fail and test fetch fail + push blocked.
                subprocess.check_call(['git', '-C', str(repo), 'reset', '-q', 'HEAD'])
                with mock.patch.object(gov, 'command', side_effect=lambda argv, **kw: (
                        mock.Mock(returncode=1) if argv[:2] == ['git', 'fetch'] else real_cmd(argv, **kw))):
                    with self.assertRaisesRegex(RuntimeError, 'FETCH_FAILED'):
                        gov.publish(repo, folder, dict(base_receipt), ['app.py'])

    def test_main_phases_plan_status_lock_validation_run_qualify_and_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, head = _init_repo(Path(tmp))
            gov_root = repo / 'data/runtime/smoke-results/agent-governor'
            run_dir = gov_root / 'case1'
            mission = repo / 'data/runtime/mission.txt'
            mission.parent.mkdir(parents=True, exist_ok=True)
            mission.write_text('do work\n', encoding='utf-8')

            # Reject run_dir outside ignored governor root.
            with self.assertRaises(SystemExit):
                gov.main(['status', '--repo', str(repo), '--run-dir', str(repo / 'bad')])

            # status (no receipt) & plan.
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(gov.main(['status', '--repo', str(repo), '--run-dir', str(run_dir)]), 0)
            self.assertIn('NO_RECEIPT', buf.getvalue())

            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(gov.main(['plan', '--repo', str(repo), '--run-dir', str(run_dir), '--tier', 'medium']), 0)
            self.assertTrue(json.loads(buf.getvalue())['publishRequiresAuthorization'])

            # Existing lock stops cleanly with SystemExit.
            run_dir.mkdir(parents=True)
            (run_dir / 'governor.lock').write_text('', encoding='utf-8')
            with self.assertRaises(SystemExit):
                gov.main(['run', '--repo', str(repo), '--run-dir', str(run_dir)])
            (run_dir / 'governor.lock').unlink()

            # Validation failures in `run` return exit code 7.
            bad_invocations = [
                ['run', '--repo', str(repo), '--run-dir', str(run_dir)],  # missing head/mission
                ['run', '--repo', str(repo), '--run-dir', str(run_dir), '--expected-head', head, '--mission', str(mission),
                 '--allow-file', 'app.py', '--preserve-file', 'app.py'],  # overlap
                ['run', '--repo', str(repo), '--run-dir', str(run_dir), '--expected-head', head, '--mission', str(mission),
                 '--allow-file', 'app.py', '--preserve-file', 'missing.py'],  # invalid preserved
                ['run', '--repo', str(repo), '--run-dir', str(run_dir), '--expected-head', head, '--mission', str(mission),
                 '--allow-file', 'app.py', '--commit-message', 'bad'],  # short message
                ['run', '--repo', str(repo), '--run-dir', str(run_dir), '--expected-head', head, '--mission', str(repo / 'app.py'),
                 '--allow-file', 'app.py'],  # mission outside runtime
                ['run', '--repo', str(repo), '--run-dir', str(run_dir), '--expected-head', head, '--mission', str(mission)],  # empty allow
            ]
            for args in bad_invocations:
                with redirect_stderr(io.StringIO()):
                    self.assertEqual(gov.main(args), 7)

            # Full `run` -> codex nonzero (exit 4), unverified model (exit 4), then success -> gate fail (exit 5) -> qualify drift (exit 6) -> publish unauthorized (exit 7) -> publish authorized (exit 0).
            q_ok = {'state': 'OK', 'fiveHourRemainingPct': 80, 'weeklyRemainingPct': 80}
            plan = {'model': 'gpt-5-codex', 'effort': 'medium'}
            for sub_name, codex_rc, log_txt, want_rc in (
                ('fail_rc', 2, 'model: gpt-5-codex\nreasoning effort: medium\n', 4),
                ('bad_id', 0, 'model: wrong-model\nreasoning effort: medium\n', 4),
            ):
                rd = gov_root / sub_name
                def _fake_codex(r, f, m, p, _rc=codex_rc, _txt=log_txt):
                    (f / 'codex-run.log').write_text(_txt, encoding='utf-8')
                    return _rc
                with mock.patch.object(gov, 'choose', return_value=plan), \
                        mock.patch.object(gov, 'quota', return_value=q_ok), \
                        mock.patch.object(gov, 'quota_decision', return_value={'permitted': True}), \
                        mock.patch.object(gov, 'burn_observation', return_value={'valid': True}), \
                        mock.patch.object(gov, 'codex_command', return_value=['codex']), \
                        mock.patch.object(gov, 'run_codex', side_effect=_fake_codex), \
                        redirect_stdout(io.StringIO()):
                    rc = gov.main(['run', '--repo', str(repo), '--run-dir', str(rd), '--expected-head', head,
                                   '--mission', str(mission), '--allow-file', 'app.py'])
                    self.assertEqual(rc, want_rc)

            # Successful run -> gate failure (exit 5), then qualify with source drift (exit 6), then qualify pass (exit 0), then publish.
            rd_ok = gov_root / 'happy'
            def _edit_codex(r, f, m, p):
                (f / 'codex-run.log').write_text('model: gpt-5-codex\nreasoning effort: medium\n', encoding='utf-8')
                (r / 'app.py').write_text('x = 99\n', encoding='utf-8')
                return 0
            with mock.patch.object(gov, 'choose', return_value=plan), \
                    mock.patch.object(gov, 'quota', return_value=q_ok), \
                    mock.patch.object(gov, 'quota_decision', return_value={'permitted': True}), \
                    mock.patch.object(gov, 'burn_observation', return_value={'valid': True}), \
                    mock.patch.object(gov, 'codex_command', return_value=['codex']), \
                    mock.patch.object(gov, 'run_codex', side_effect=_edit_codex), \
                    mock.patch.object(gov, 'sync_runtime_assets'), \
                    mock.patch.object(gov, 'run_gates', return_value=False), \
                    redirect_stdout(io.StringIO()):
                self.assertEqual(gov.main(['run', '--repo', str(repo), '--run-dir', str(rd_ok), '--expected-head', head,
                                           '--mission', str(mission), '--allow-file', 'app.py']), 5)

            # Qualify phase: mutate file during run_gates to hit SOURCE_DRIFT_AFTER_QUALIFICATION (exit 6).
            def _drift_gates(r, f, rec):
                (r / 'app.py').write_text('x = 100\n', encoding='utf-8')
                rec['state'] = 'QUALIFIED'
                return True
            with mock.patch.object(gov, 'sync_runtime_assets'), \
                    mock.patch.object(gov, 'run_gates', side_effect=_drift_gates), \
                    redirect_stdout(io.StringIO()):
                self.assertEqual(gov.main(['qualify', '--repo', str(repo), '--run-dir', str(rd_ok)]), 6)

            # Clean qualify pass -> publish without --authorize-publish (exit 7) -> publish with --authorize-publish (exit 0).
            rec_path = rd_ok / 'receipt.json'
            rec_data = json.loads(rec_path.read_text(encoding='utf-8'))
            rec_data['state'] = 'EXECUTED_NOT_QUALIFIED'
            rec_path.write_text(json.dumps(rec_data), encoding='utf-8')
            def _pass_gates(r, f, rec):
                gov.event(f, rec, 'QUALIFIED')
                return True
            with mock.patch.object(gov, 'sync_runtime_assets'), \
                    mock.patch.object(gov, 'run_gates', side_effect=_pass_gates), \
                    redirect_stdout(io.StringIO()):
                self.assertEqual(gov.main(['qualify', '--repo', str(repo), '--run-dir', str(rd_ok)]), 0)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(gov.main(['publish', '--repo', str(repo), '--run-dir', str(rd_ok)]), 7)
            rec_data = json.loads(rec_path.read_text(encoding='utf-8'))
            rec_data['state'] = 'QUALIFIED'
            rec_path.write_text(json.dumps(rec_data), encoding='utf-8')
            with mock.patch.object(gov, 'publish') as m_pub, redirect_stdout(io.StringIO()):
                self.assertEqual(gov.main(['publish', '--repo', str(repo), '--run-dir', str(rd_ok), '--authorize-publish']), 0)
                m_pub.assert_called_once()


if __name__ == '__main__':
    unittest.main()
