"""Behavioral contracts targeting Wave 17 DEX module boundaries and error guards."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import analyzer_lanes
import cohort_admission
import doc_vitality
import freshness_effects
import genesis
import identity_readiness_preview
import ledger_genesis
import named_case_evidence


class DexWave17Contracts(unittest.TestCase):
    def test_freshness_effects_contrasts_calls_reviewed_and_runs_contrast_pair(self):
        policy = {'entry': 't.py', 'sources': ['s.py'], 'dependencies': [], 'collector': 'python', 'marker': 'OK_MARK'}
        files = {'t.py': b'assert True\n', 's.py': b'X = 1\n'}
        controls = [(1, 'X = 1', 'X = 2', 1, 'assert True')]
        seen = []

        def fake_run(cmd, **_kwargs):
            seen.append(cmd)
            if len(seen) == 1:
                return subprocess.CompletedProcess(cmd, 0, stdout='OK_MARK\n', stderr='')
            return subprocess.CompletedProcess(cmd, 1, stdout='', stderr='AssertionError')

        with patch.object(freshness_effects, 'reviewed', return_value=(files, 'pin-1', controls)) as rev_mock, \
                patch.object(freshness_effects, 'effect_source', return_value='s.py'), \
                patch.object(freshness_effects, 'detected_python', return_value=True), \
                patch.object(freshness_effects.subprocess, 'run', side_effect=fake_run):
            out = freshness_effects.contrasts('demo', policy, files)
        rev_mock.assert_called_once()
        self.assertEqual(len(out), 1)
        self.assertEqual(len(seen), 2)

    def test_analyzer_lanes_documented_lanes_collects_unittest_discover_targets(self):
        snap = SimpleNamespace(
            text={'README.md': 'Run `python -m unittest discover -s tests -p test_demo.py`'},
            by_path={'tests/test_demo.py': object(), 'README.md': object()},
        )
        manual = analyzer_lanes.documented_lanes(snap, ['tests/test_demo.py', 'README.md'])
        self.assertIn('documented-discover:README.md', manual['tests/test_demo.py'])

    def test_named_case_evidence_owned_written_effect_subjects_abstains_on_mismatch(self):
        self.assertEqual(
            named_case_evidence.owned_written_effect_subjects({}, 'other.py', 'other-cell', 'dead-code'),
            {},
        )

    def test_genesis_verify_reports_changed_birth_commit_for_issued_identity(self):
        base_rec = {'id': 'dex-id-9', 'path': 'js/demo.js', 'born': '1' * 40, 'state': 'active'}
        head_rec = {'id': 'dex-id-9', 'path': 'js/demo.js', 'born': '2' * 40, 'state': 'active'}
        base_ledger = {'commit': '1' * 40, 'tree': 'a' * 40, 'records': [base_rec]}
        head_ledger = {'commit': '2' * 40, 'tree': 'b' * 40, 'records': [head_rec]}
        sealed = {'commit': '1' * 40, 'digest': 'dg', 'cells': 1}
        with patch.object(genesis, 'load', return_value=sealed), \
                patch.object(genesis.subprocess, 'run', return_value=SimpleNamespace(returncode=0)), \
                patch.object(genesis, 'derive', return_value=((head_ledger, {}), (base_ledger, {}))), \
                patch.object(genesis, 'issued', return_value={'base': base_ledger}), \
                patch.object(genesis, 'digest', return_value=('dg', 1)):
            problems = genesis.verify(str(ROOT), 'HEAD')
        self.assertTrue(any('changed birth' in p for p in problems))

    def test_cohort_admission_verify_historical_passes_staged_verified_json_path(self):
        from cell_review_policy import canonical, sha

        with tempfile.TemporaryDirectory() as ext:
            ext_dir = Path(ext)
            ledger = ext_dir / 'ledger.json'
            ledger.write_text('{}', encoding='utf-8')
            pkt_dir = ext_dir / 'pkt'
            pkt_dir.mkdir()
            scope = {'scopes': []}
            scope_bytes = canonical(scope)
            (pkt_dir / 'scope.json').write_bytes(scope_bytes)
            packet = {'commit': 'c' * 40, 'tree': 't' * 40, 'scopeSha256': sha(scope_bytes), 'cells': []}
            packet_bytes = canonical(packet)
            (pkt_dir / 'packet.json').write_bytes(packet_bytes)
            pkt_sha = sha(packet_bytes)

            def git_oid(raw):
                return hashlib.sha1(f'blob {len(raw)}\0'.encode() + raw).hexdigest()

            dex_bytes = b'print("ok")\n'
            smoke_bytes = b'module.exports = {};\n'
            entries = [
                SimpleNamespace(path='tools/dex/dex.py', oid=git_oid(dex_bytes), mode='100644'),
                SimpleNamespace(path='tools/smoke/first_party_file_size_smoke.js', oid=git_oid(smoke_bytes), mode='100644'),
            ]
            tar_buf = io.BytesIO()
            with tarfile.open(fileobj=tar_buf, mode='w') as tf:
                for name, raw in [('tools/dex/dex.py', dex_bytes), ('tools/smoke/first_party_file_size_smoke.js', smoke_bytes)]:
                    info = tarfile.TarInfo(name=name)
                    info.size = len(raw)
                    tf.addfile(info, io.BytesIO(raw))

            captured_cmd = []

            def fake_subproc(cmd, **_kw):
                captured_cmd.extend(cmd)
                out_path = Path(cmd[cmd.index('--out') + 1])
                out_path.write_bytes(packet_bytes)
                return subprocess.CompletedProcess(cmd, 0, stdout='', stderr='')

            with patch('snapshot.snapshot', return_value=('c' * 40, 't' * 40, entries)), \
                    patch.object(cohort_admission, 'packet_receipts', return_value=[]), \
                    patch.object(cohort_admission, 'git', return_value=tar_buf.getvalue()), \
                    patch('subprocess.run', side_effect=fake_subproc):
                out_pkt, _sc, _ex, repro = cohort_admission.verify_historical_cohort(
                    str(ROOT), 'c' * 40, ledger, pkt_dir, pkt_sha,
                    flow_parser=None, scratch_parent=ext_dir,
                )
            self.assertEqual(out_pkt, packet)
            self.assertIn('--out', captured_cmd)
            self.assertTrue(captured_cmd[captured_cmd.index('--out') + 1].endswith('verified.json'))
            self.assertTrue(any(r['path'] == 'tools/dex/dex.py' for r in repro))

    def test_ledger_genesis_merge_inputs_requires_pins_when_moves_supplied(self):
        with self.assertRaisesRegex(ValueError, 'Branch moves require all three exact draft pins'):
            ledger_genesis.merge_inputs(
                str(ROOT), Path('b.json'), Path('l.json'), Path('r.json'),
                (None, None, None), moves=[('left', 'a.py', 'b.py')],
            )

    def test_doc_vitality_resolve_relative_rejects_repo_escape(self):
        self.assertIsNone(doc_vitality.resolve_relative('docs/sub/a.md', '../../../escape.md'))
        self.assertIsNone(doc_vitality.resolve_relative('README.md', '.'))
        self.assertEqual(doc_vitality.resolve_relative('docs/sub/a.md', '../b.md'), 'docs/b.md')

    def test_identity_readiness_preview_rejects_duplicate_draft_identities(self):
        with tempfile.TemporaryDirectory() as tmp:
            sidecar = Path(tmp) / 'sidecar.json'
            ledger = {
                'commit': 'c' * 40,
                'tree': 't' * 40,
                'records': [
                    {'id': 'dup-1', 'path': 'a.js', 'state': 'active'},
                    {'id': 'dup-1', 'path': 'b.js', 'state': 'active'},
                ],
            }
            proof = {
                'schema': 'machine-spaces-draft-lineage-readback-v1',
                'authority': 'DRAFT_NOT_ISSUED',
                'physicalPermanentIdsIssued': 0,
                'commit': 'c' * 40,
                'tree': 't' * 40,
                'currentLedgerSHA256': 'pin-l',
                'active': 2,
                'unknown': [],
                'unknownAncestry': 0,
                'preservedAuthenticatedDraftIds': 2,
                'reservedAuthenticTombstones': 0,
            }
            raw = json.dumps(proof).encode('utf-8')
            sidecar.write_bytes(raw)
            sidecar_pin = hashlib.sha256(raw).hexdigest()
            with patch.object(identity_readiness_preview, 'exact_ledger', return_value=(ledger, [object(), object()], 'pin-l')):
                with self.assertRaisesRegex(ValueError, 'Duplicate draft identity'):
                    identity_readiness_preview.preview(
                        str(ROOT), 'HEAD', Path(tmp) / 'l.json', 'pin-l', sidecar, sidecar_pin, []
                    )


if __name__ == '__main__':
    unittest.main()
