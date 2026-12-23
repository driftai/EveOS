"""Native capture contracts. No server, installed runtime or provider session."""
import json
import os
from pathlib import Path
import tempfile
import unittest

import qualification_capture as capture
from analyzer_evidence import replay_capture, Snapshot
from cell_review import canonical, sha
from snapshot import git


class Capture(unittest.TestCase):
    def test_exact_points_include_registered_vm_and_ignore_changed_body(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for file in (capture.NODE_TOOL, 'tools/fixtures/storage/statement_points.cjs'):
                (root/file).parent.mkdir(parents=True, exist_ok=True)
                (root/file).write_bytes((capture.ROOT/file).read_bytes())
            entry = root/'smoke.js'
            source = b'globalThis.verified = true;\n'
            (root/'unit.js').write_bytes(source)
            for raw, expected in ((source, True), (b'globalThis.verified = null;\n', False)):
                entry.write_text("require('vm').runInNewContext(" + json.dumps(raw.decode()) +
                                 ",{}, {filename:'unit.js'});\n")
                _, events = capture.run_node(entry, {'unit.js':source}, repo=root,
                                             points={'unit.js':[(0, 0), (0, 11)]})
                if expected:
                    reference = [r[1] for r in events['unit.js'] if r[0]=='POINT']
                self.assertEqual(any(row[0] == 'POINT' for row in events['unit.js']), expected)

            bom = b'\xef\xbb\xbf' + source
            entry.write_text("require('vm').runInNewContext(" + json.dumps(bom.decode()) +
                             ",{}, {filename:'unit.js'});\n")
            _, events = capture.run_node(entry, {'unit.js':bom}, repo=root,
                                         points={'unit.js':[(0, 0), (0, 11)]})
            self.assertEqual([r[1] for r in events['unit.js'] if r[0]=='POINT'], reference)

    def test_scope_limits_debugger_to_registered_source(self):
        sources = {'unit.js': b'run()', 'busy.js': b'loop()'}
        self.assertEqual(capture.point_sources(sources, 'unit.js'), {'unit.js':b'run()'})
        with self.assertRaises(ValueError):
            capture.point_sources(sources, 'other.js')

    def test_continuity_preserves_unrelated_edits_but_not_changed_or_restored_inputs(self):
        from freshness import unchanged_capture_origin
        from qualification_capture import observation_paths

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            git(root, 'init', '-q')
            def commit():
                git(root, 'add', '.')
                git(root, '-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                    '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')

            policy = dict(entry='test.js', sources=['cell.js'], dependencies=['owner.js'],
                          collector='node', effectKind='NECESSARY_FOR_TESTED_BEHAVIOR')
            for path in observation_paths(policy, {}, points=True):
                file = root/path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(b'initial')
            commit()
            original = Snapshot(root)
            doc = dict(commit=original.commit, tree=original.tree, environment=dict(statementPoints=True),
                       inputObjects={p:[e.mode,e.oid] for p,e in original.by_path.items()})
            (root/'notes.md').write_bytes(b'documentation only')
            commit()
            current = Snapshot(root)
            self.assertEqual(unchanged_capture_origin(current, doc, policy, {}),
                             (original.commit, original.tree))
            with self.assertRaisesRegex(ValueError, 'FRESHNESS_BINDING_MISMATCH:.*bindings'):
                unchanged_capture_origin(current, dict(doc, inputObjects={}), policy, {})
            (root/'owner.js').write_bytes(b'changed behavior')
            commit()
            with self.assertRaisesRegex(ValueError, 'FRESHNESS_CHANGED_INPUTS:.*changed in history'):
                unchanged_capture_origin(Snapshot(root), doc, policy, {})
            (root/'owner.js').write_bytes(b'initial')
            commit()
            with self.assertRaisesRegex(ValueError, 'FRESHNESS_CHANGED_INPUTS:.*changed in history'):
                unchanged_capture_origin(Snapshot(root), doc, policy, {})

    def test_rejected_capture_reasons_are_bounded_and_legacy_digests_remain(self):
        import json
        from types import SimpleNamespace
        from unittest.mock import patch
        import freshness
        snap = SimpleNamespace(text={freshness.CATALOG: json.dumps({'fixtures': {'fixture': {}}})})
        receipts = [(b'{"fixture":"fixture"}', 'first'), (b'{"fixture":"fixture"}', 'second')]
        with patch.object(freshness, 'local_receipts', return_value=receipts),              patch.object(freshness, 'unchanged_capture_origin',
                          side_effect=[ValueError('FRESHNESS_HISTORY_UNVERIFIED: Capture history is not continuous'), None]),              patch.object(freshness, 'replay_capture', side_effect=ValueError('unexpected raw detail')):
            runtime, rejected = freshness.observations(snap, {'cell.js'}, object())
        self.assertEqual(dict(runtime), {})
        self.assertEqual(list(rejected), ['first', 'second'])
        self.assertEqual(rejected, {'first': 'FRESHNESS_HISTORY_UNVERIFIED', 'second': 'CAPTURE_VALIDATION_REJECTED'})

    def test_browser_and_python_use_existing_capture_replay(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            git(repo, 'init', '-q')
            git(repo, 'config', 'core.autocrlf', 'false')
            for path, body in [('unit.js', b'run();\n'), ('unit.py', b'print(1)\n')]:
                (repo/path).write_bytes(body)
            git(repo, 'add', '.')
            git(repo, '-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')
            snap = Snapshot(repo)
            for path, kind in [('unit.js', 'browser'), ('unit.py', 'python')]:
                policy = dict(collector=kind, sources=[path])
                cell, state = snap.identity(path)
                data = capture.capture_document('example', policy, {path:(repo/path).read_bytes()}, {},
                                                {path:[['POINT', 0, 1]] if kind == 'browser' else []})
                data.update(commit=snap.commit, tree=snap.tree, advisory='ADVISORY_ONLY')
                data['cells'][0].update(draftIdentity=cell, identityState=state, revision=snap.by_path[path].oid)
                data['captureSha256'] = sha(canonical(data))
                raw = canonical(data)
                row = replay_capture(snap, raw, sha(raw), {'example':policy}, os.environ['DEX_TEST_PARSER'])
                self.assertEqual(len(row['cells'][0]['observed']), int(kind == 'browser'))

