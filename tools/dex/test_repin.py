import hashlib, io, subprocess, tempfile, unittest
from contextlib import redirect_stdout
from pathlib import Path

import repin


def git(root, *args):
    subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)


class Repin(unittest.TestCase):
    def repo(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        git(root, 'init', '-q')
        git(root, 'config', 'core.autocrlf', 'false')
        git(root, 'config', 'user.name', 'Fixture')
        git(root, 'config', 'user.email', 'fixture@example.invalid')
        (root / 'owner.py').write_text('value = 1\n', newline='\n')
        old = hashlib.sha256(b'value = 1\n').hexdigest()
        (root / 'pins.py').write_text(f"PIN = '{old}'\n", newline='\n')
        (root / 'history.py').write_text(f"OLD = '{old}'\nNEW = 'placeholder'\n", newline='\n')
        git(root, 'add', '.')
        git(root, 'commit', '-qm', 'base')
        return root, old

    def run_tool(self, root, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = repin.main(['--repo', str(root), *args])
        return code, out.getvalue()

    def test_staged_edit_reports_and_rewrites_only_live_pins(self):
        root, old = self.repo()
        (root / 'owner.py').write_text('value = 2\n', newline='\n')
        new = hashlib.sha256(b'value = 2\n').hexdigest()
        (root / 'history.py').write_text(f"OLD = '{old}'\nNEW = '{new}'\n", newline='\n')
        git(root, 'add', 'owner.py', 'history.py')
        code, text = self.run_tool(root, '--check')
        self.assertEqual(code, 1)
        self.assertIn('pins.py:1 pins owner.py', text)
        self.assertNotIn('history.py', text)  # Old value kept beside the new one is history.
        self.run_tool(root, '--write')
        self.assertEqual((root / 'pins.py').read_text(), f"PIN = '{new}'\n")
        self.assertIn(old, (root / 'history.py').read_text())

    def test_asset_generation_deltas_include_already_stale_owners(self):
        root,_ = self.repo()
        current = repin.blob_id((root/'owner.py').read_bytes())
        (root/'owner.py').write_text('value = 2\n',newline='\n')
        git(root,'add','owner.py')
        expected={'owner.py':current,'pins.py':'a'*40,'missing.py':'b'*40}
        delta=repin.asset_generation_deltas(root,':',expected)
        self.assertEqual(delta['owner.py'],(current,repin.blob_id(b'value = 2\n')))
        self.assertEqual(delta['pins.py'],('a'*40,repin.blob_id((root/'pins.py').read_bytes())))
        self.assertEqual(delta['missing.py'],('b'*40,None))
        self.assertEqual((root/'owner.py').read_text(),'value = 2\n')
        self.assertEqual(expected['pins.py'],'a'*40)  # diagnostic never accepts a successor

    def test_unchanged_repository_reports_nothing(self):
        root, _ = self.repo()
        code, text = self.run_tool(root, '--check', '--quiet')
        self.assertEqual((code, text), (0, ''))

    def test_commit_range_reads_pins_at_the_target_revision(self):
        root, old = self.repo()
        (root / 'owner.py').write_text('value = 3\n', newline='\n')
        git(root, 'commit', '-qam', 'edit owner')
        code, text = self.run_tool(root, '--from', 'HEAD~1', '--to', 'HEAD', '--check')
        self.assertEqual(code, 1)
        self.assertIn(old[:12], text)

    def test_generation_chained_pins_are_held_not_reported_or_rewritten(self):
        root, old = self.repo()
        held = root / repin.HELD[0]
        held.parent.mkdir(parents=True)
        held.write_text(f"GEN = '{old}'\n", newline='\n')
        git(root, 'add', '.')
        git(root, 'commit', '-qm', 'generation pin')
        (root / 'owner.py').write_text('value = 4\n', newline='\n')
        git(root, 'add', 'owner.py')
        code, text = self.run_tool(root, '--write')
        self.assertIn('held 1 generation pin', text)
        self.assertNotIn(repin.HELD[0] + ':', text)
        self.assertEqual(held.read_text(), f"GEN = '{old}'\n")
        self.assertNotIn(old, (root / 'pins.py').read_text())

    def test_stage_preserves_historical_qualification_and_reader_pins(self):
        root, old = self.repo()
        names = ('tools/dex/current_asset_audit.py', 'tools/dex/markdown_reference_evidence.py',
                 'tools/dex/qualification_log_evidence.py', 'tools/dex/test_qualification_event_bus.py', 'tools/qualification/eveos_qualification_manifest.py')
        original = f"HISTORICAL = {{'source': '{old}'}}\n".encode()
        for name in names:
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(original)
        git(root, 'add', '.')
        git(root, 'commit', '-qm', 'bound historical evidence')
        (root / 'owner.py').write_text('value = 5\n', newline='\n')
        git(root, 'add', 'owner.py')
        code, output = self.run_tool(root, '--stage', '--check')
        self.assertEqual(code, 0)
        self.assertIn(f'held {len(names)} generation pin', output)
        for name in names:
            self.assertEqual((root / name).read_bytes(), original)
            self.assertEqual(repin.revision_bytes(root, ':', name), original)
        self.assertNotIn(old, (root / 'pins.py').read_text())

    def test_frozen_loader_tuple_is_not_actionable_or_rewritten(self):
        root, old = self.repo()
        frozen = root / repin.FROZEN[0]
        frozen.parent.mkdir(parents=True)
        original = f"REVIEWED = {{'owner.py': '{old}'}}\n"
        frozen.write_text(original, newline='\n')
        git(root, 'add', '.')
        git(root, 'commit', '-qm', 'reviewed tuple')
        (root / 'owner.py').write_text('value = 5\n', newline='\n')
        git(root, 'add', 'owner.py')
        code, text = self.run_tool(root, '--check')
        self.assertEqual(code, 1)
        self.assertIn('preserved 1 historical pin', text)
        self.assertIn('pins.py:1 pins owner.py', text)
        self.assertNotIn(repin.FROZEN[0] + ':', text)
        self.run_tool(root, '--write')
        self.assertEqual(frozen.read_text(), original)
        self.assertNotIn(old, (root / 'pins.py').read_text())
        # Stage the refreshed live pin and remove the separate synthetic history lead.
        (root / 'history.py').write_text("NO_PINS = True\n", newline='\n')
        git(root, 'add', 'pins.py', 'history.py')
        self.assertEqual(self.run_tool(root, '--check', '--quiet'), (0, ''))

    def chained(self):
        """audit.py pins pins.py by blob id, the way current_asset_audit pins other DEX readers."""
        root, old = self.repo()
        pins = (root / 'pins.py').read_bytes()
        (root / 'audit.py').write_text(f"OWNERS = {{'pins.py': '{repin.blob_id(pins)}'}}\n", newline='\n')
        git(root, 'add', '.')
        git(root, 'commit', '-qm', 'chained pin')
        (root / 'owner.py').write_text('value = 6\n', newline='\n')
        git(root, 'add', 'owner.py')
        return root

    def test_write_follows_a_pin_chain_until_nothing_is_stale(self):
        root = self.chained()
        self.run_tool(root, '--write')
        git(root, 'add', '.')
        self.assertIn(repin.blob_id((root / 'pins.py').read_bytes()), (root / 'audit.py').read_text())
        self.assertEqual(self.run_tool(root, '--check', '--quiet'), (0, ''))

    def test_stage_commits_current_pins_so_a_pull_needs_no_repeat_work(self):
        root = self.chained()
        code, text = self.run_tool(root, '--stage', '--quiet')
        self.assertEqual(code, 0)
        self.assertIn('staged audit.py', text)
        git(root, 'commit', '-qm', 'edit owner')
        self.assertEqual(subprocess.run(['git', 'status', '--porcelain'], cwd=root, capture_output=True).stdout, b'')
        self.assertEqual(self.run_tool(root, '--from', 'HEAD~1', '--to', 'HEAD', '--check', '--quiet'), (0, ''))

    def test_stage_never_restages_a_file_with_unstaged_edits(self):
        root = self.chained()
        (root / 'pins.py').write_text((root / 'pins.py').read_text() + '# local note\n', newline='\n')
        code, text = self.run_tool(root, '--stage', '--check')
        self.assertEqual(code, 1)
        self.assertIn('left pins.py', text)
        self.assertIn('# local note', (root / 'pins.py').read_text())
    def evidence_repo(self, test_body):
        root, old = self.repo()
        dex = root / 'tools/dex'
        dex.mkdir(parents=True)
        (dex / 'case_evidence.py').write_text(f"PIN = '{old}'\n", newline='\n')
        (dex / 'test_case_evidence.py').write_text('import unittest\nimport case_evidence\n\n'
            'class T(unittest.TestCase):\n    def test_contract(self):\n        ' + test_body + '\n', newline='\n')
        git(root, 'add', '.')
        git(root, 'commit', '-qm', 'evidence pin')
        (root / 'owner.py').write_text('value = 7\n', newline='\n')
        git(root, 'add', 'owner.py')
        return root, old

    def test_evidence_pins_refresh_only_when_owning_tests_requalify_them(self):
        root, old = self.evidence_repo('self.assertTrue(case_evidence.PIN)')
        code, text = self.run_tool(root, '--stage', '--quiet')
        self.assertIn('staged tools/dex/case_evidence.py', text)
        self.assertNotIn(old, (root / 'tools/dex/case_evidence.py').read_text())

    def test_failing_owning_test_keeps_the_evidence_pin_for_an_agent(self):
        root, old = self.evidence_repo('self.fail("behavior changed")')
        code, text = self.run_tool(root, '--stage', '--quiet')
        self.assertIn('held tools/dex/case_evidence.py', text)
        self.assertIn(old, (root / 'tools/dex/case_evidence.py').read_text())
        staged = subprocess.run(['git', 'show', ':tools/dex/case_evidence.py'], cwd=root, capture_output=True).stdout
        self.assertIn(old.encode(), staged)


    def test_worktree_uses_git_normalized_hashes_and_preserves_crlf(self):
        root, old = self.repo()
        git(root, 'config', 'core.autocrlf', 'true')
        (root / 'owner.py').write_bytes(b'value = 12\r\n')
        pins = root / 'pins.py'
        pins.write_bytes(f"PIN = '{old}'\r\n".encode())
        self.assertEqual(self.run_tool(root, '--worktree', '--check')[0], 1)
        self.assertEqual(self.run_tool(root, '--worktree', '--write')[0], 0)
        expected = hashlib.sha256(b'value = 12\n').hexdigest()
        self.assertEqual(pins.read_bytes(), f"PIN = '{expected}'\r\n".encode())
        git(root, 'add', '.')
        self.assertEqual(self.run_tool(root, '--check', '--quiet'), (0, ''))
        git(root, 'commit', '-qm', 'first normalized edit')
        (root / 'owner.py').write_bytes(b'value = 13\r\n')
        git(root, 'add', 'owner.py')
        self.assertEqual(self.run_tool(root, '--stage', '--check')[0], 0)
        expected = hashlib.sha256(b'value = 13\n').hexdigest()
        self.assertEqual(pins.read_bytes(), f"PIN = '{expected}'\r\n".encode())

    def staged_evidence_chain(self, test_body):
        root, _ = self.repo()
        dex = root / 'tools/dex'
        dex.mkdir(parents=True)
        evidence = dex / 'derived_evidence.py'
        evidence.write_text(f"PIN = '{repin.blob_id((root / 'pins.py').read_bytes())}'\n", newline='\n')
        (dex / 'test_derived_evidence.py').write_text('import unittest\nimport derived_evidence\n'
            'class T(unittest.TestCase):\n    def test_contract(self):\n        ' + test_body + '\n', newline='\n')
        (root / 'dependent.py').write_text(f"PIN = '{repin.blob_id(evidence.read_bytes())}'\n", newline='\n')
        git(root, 'add', '.')
        git(root, 'commit', '-qm', 'evidence chain')
        (root / 'owner.py').write_text('value = 9\n', newline='\n')
        evidence.write_text(evidence.read_text() + '# intentional staged edit\n', newline='\n')
        git(root, 'add', 'owner.py', 'tools/dex/derived_evidence.py')
        return root, evidence

    def test_stage_tracks_intermediate_pin_generations(self):
        root, evidence = self.staged_evidence_chain('self.assertTrue(derived_evidence.PIN)')
        code, _ = self.run_tool(root, '--stage', '--check')
        self.assertEqual(code, 0)
        self.assertIn(repin.blob_id(evidence.read_bytes()), (root / 'dependent.py').read_text())
        self.assertIn('# intentional staged edit', evidence.read_text())

    def test_failed_chain_requalification_preserves_exact_staged_changes(self):
        root, evidence = self.staged_evidence_chain('self.fail("changed behavior")')
        targets = [root / 'pins.py', evidence, root / 'dependent.py']
        before = {path: path.read_bytes() for path in targets}
        _, output = self.run_tool(root, '--stage', '--check')
        self.assertIn('held tools/dex/derived_evidence.py', output)
        for path, original in before.items():
            self.assertEqual(path.read_bytes(), original, path)
            self.assertEqual(repin.revision_bytes(root, ':', path.relative_to(root).as_posix()), original)

if __name__ == '__main__':
    unittest.main()
