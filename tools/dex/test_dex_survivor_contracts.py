"""Behavioral contracts closing high-value mutation survivors across tools/dex."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import asset_discovery
import awareness
import check_reuse_store
import genesis
import ledger_genesis
import named_unittest_evidence
import qualification_log_evidence


class DexSurvivorContracts(unittest.TestCase):
    def test_watchfusion_bundle_inputs_rejects_case_colliding_rows(self):
        owner_path = ROOT / asset_discovery._WATCHFUSION_BUNDLE_OWNER
        raw = owner_path.read_bytes()
        base_rows = {
            asset_discovery._WATCHFUSION_BUNDLE_OWNER: {'mode': '100644', 'oid': 'owner_oid'},
            asset_discovery._WATCHFUSION_CONFIG: {'mode': '100644', 'oid': asset_discovery._WATCHFUSION_ROOT_BINDING},
        }
        # Populate declared client files from the actual owner file.
        match = asset_discovery._WATCHFUSION_LIST.search(raw)
        self.assertIsNotNone(match)
        client_paths = [
            asset_discovery._WATCHFUSION_PUBLIC + m[1].decode('ascii')
            for line in match[1].splitlines()
            for m in [asset_discovery._WATCHFUSION_ITEM.fullmatch(line)] if m
        ]
        for p in client_paths:
            base_rows[p] = {'mode': '100644', 'oid': 'file_oid'}

        def fake_git(_repo, *args):
            if args == ('cat-file', '-s', 'owner_oid'):
                return str(len(raw))
            if args == ('cat-file', 'blob', 'owner_oid'):
                return raw
            raise AssertionError(args)

        with patch('snapshot.git', side_effect=fake_git):
            clean = asset_discovery.watchfusion_bundle_inputs(str(ROOT), base_rows)
            self.assertEqual(clean, client_paths)
            # Adding a case-colliding duplicate path must fail closed (return None).
            colliding = dict(base_rows)
            colliding[client_paths[0].upper()] = {'mode': '100644', 'oid': 'dup_oid'}
            self.assertIsNone(asset_discovery.watchfusion_bundle_inputs(str(ROOT), colliding))

    def test_awareness_read_reason_rejects_nonregular_sensitive_and_oversized_entries(self):
        regular = SimpleNamespace(path='js/app.js', mode='100644', kind='blob', size=100)
        self.assertIsNone(awareness.read_reason(regular, {'category': 'source-candidate'}))
        symlink = SimpleNamespace(path='js/link.js', mode='120000', kind='blob', size=10)
        self.assertEqual(awareness.read_reason(symlink, {'category': 'source-candidate'}), 'nonregular-metadata-only')
        tree_entry = SimpleNamespace(path='js/dir', mode='100644', kind='tree', size=10)
        self.assertEqual(awareness.read_reason(tree_entry, {'category': 'source-candidate'}), 'nonregular-metadata-only')
        secret = SimpleNamespace(path='config/api_secret.txt', mode='100644', kind='blob', size=10)
        self.assertEqual(awareness.read_reason(secret, {'category': 'source-candidate'}), 'sensitive-name-metadata-only')
        self.assertEqual(awareness.read_reason(regular, {'category': 'binary'}), 'category-metadata-only')
        huge = SimpleNamespace(path='js/huge.js', mode='100644', kind='blob', size=awareness.LIMIT + 1)
        self.assertEqual(awareness.read_reason(huge, {'category': 'source-candidate'}), 'size-budget-metadata-only')

    def test_check_reuse_store_invalidate_marks_suite_and_child_cases_unstable(self):
        checks = {
            'node --test a.js': {'exit': 0, 'sourceStable': True},
            'node --test a.js :: case1': {'exit': 0, 'sourceStable': True},
            'node --test b.js': {'exit': 0, 'sourceStable': True},
        }
        check_reuse_store.invalidate(checks, 'node --test a.js', 1)
        self.assertFalse(checks['node --test a.js']['sourceStable'])
        self.assertFalse(checks['node --test a.js :: case1']['sourceStable'])
        self.assertEqual(checks['node --test a.js']['lastUnstableExit'], 1)
        self.assertTrue(checks['node --test b.js']['sourceStable'])

    def test_genesis_verify_detects_changed_birth_commit_on_issued_identity(self):
        base_ledger = {'records': [{'id': 'id-1', 'path': 'a.py', 'state': 'active', 'born': 'c0'}]}
        tampered_head = {'records': [{'id': 'id-1', 'path': 'a.py', 'state': 'active', 'born': 'c_tampered'}]}
        sealed_digest, sealed_cells = genesis.digest(base_ledger)
        sealed = {'commit': 'c0', 'digest': sealed_digest, 'cells': sealed_cells}
        with patch.object(genesis, 'load', return_value=sealed), \
                patch.object(genesis.subprocess, 'run', return_value=SimpleNamespace(returncode=0)), \
                patch.object(genesis, 'derive', return_value=((tampered_head, []), (base_ledger, []))):
            problems = genesis.verify(str(ROOT), 'HEAD')
        self.assertTrue(any('changed birth' in p for p in problems), problems)

    def test_named_unittest_outcomes_rejects_tampered_sha256_and_accepts_valid_seal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            run_dir = root / 'data/runtime/smoke-results/timed-qualification/affected-20261228T120000000000Z'
            child_dir = run_dir / 'dex-contracts.child-reports'
            child_dir.mkdir(parents=True)
            log_path = run_dir / 'dex-contracts.log'
            log_bytes = b'----------------------------------------------------------------------\nRan 1 test in 0.010s\n\nOK\n'
            log_path.write_bytes(log_bytes)
            payload_obj = {
                'schema': named_unittest_evidence.SCHEMA,
                'logicalArgv': named_unittest_evidence.ARGV,
                'testsRun': 1,
                'outcomes': {'test_demo.Case.test_ok': 'PASS'},
            }
            art_bytes = json.dumps(payload_obj).encode('utf-8')
            art_path = child_dir / named_unittest_evidence.ARTIFACT
            art_path.write_bytes(art_bytes)
            good_sha = hashlib.sha256(art_bytes).hexdigest()
            log_sha = hashlib.sha256(log_bytes).hexdigest()
            witness = {
                'logicalArgv': named_unittest_evidence.ARGV,
                'selectionAttestation': 'VERIFIED_AFFECTED_SELECTION',
            }
            gate = {
                'gate': 'dex-contracts',
                'status': 'PASS',
                'execution': 'executed',
                'exitCode': 0,
                'log': log_path.relative_to(root).as_posix(),
                'logSha256': log_sha,
                'namedUnittestOutcomes': {
                    'name': named_unittest_evidence.ARTIFACT,
                    'bytes': len(art_bytes),
                    'sha256': good_sha,
                },
            }
            report_path = run_dir / 'report.json'
            report_path.write_text('{}', encoding='utf-8')
            ok = named_unittest_evidence._named_outcomes(str(root), str(report_path), gate, witness)
            self.assertIsNotNone(ok)
            self.assertEqual(ok['testsRun'], 1)

            bad_gate = dict(gate, namedUnittestOutcomes=dict(gate['namedUnittestOutcomes'], sha256='0' * 64))
            self.assertIsNone(named_unittest_evidence._named_outcomes(str(root), str(report_path), bad_gate, witness))

    def test_combined_named_gate_requires_verified_affected_selection(self):
        report = {
            'profile': 'affected',
            'status': 'PASS',
            'qualificationScope': 'partial',
            'releaseEligible': False,
            'dependencyClosureComplete': True,
            'expectedGates': 2,
            'observedGates': 2,
            'executedChecks': 2,
            'reusedChecks': 0,
            'metadata': {'changedFiles': ['tools/dex/a.py']},
            'skippedChecks': [],
            'gates': [
                {'gate': 'fast', 'status': 'PASS', 'execution': 'executed', 'exitCode': 0},
                {'gate': 'dex-contracts', 'status': 'PASS', 'execution': 'executed', 'exitCode': 0},
            ],
            'inputSourceMaterial': {'tree': 't' * 40},
        }
        manifest_json = json.dumps({'gates': [{'id': 'fast'}, {'id': 'dex-contracts'}]}).encode('utf-8')
        with patch('snapshot.git', return_value=manifest_json), \
                patch('role_obligations.affected_dex_command', return_value={'selectionAttestation': 'UNVERIFIED'}):
            self.assertEqual(
                qualification_log_evidence.combined_named_gate(str(ROOT), 'a' * 40, 'report.json', report),
                {},
            )

    def test_ledger_genesis_merge_tracks_replayed_retired_identities(self):
        base = {'commit': 'b' * 40, 'tree': 't0' * 20, 'records': [
            {'id': 'res-1', 'path': 'old.py', 'state': 'retired', 'born': 'b' * 40},
        ]}
        left = {'commit': 'l' * 40, 'tree': 't1' * 20, 'records': [
            {'id': 'res-1', 'path': 'old.py', 'state': 'active', 'born': 'b' * 40},
        ]}
        right = {'commit': 'r' * 40, 'tree': 't2' * 20, 'records': [
            {'id': 'res-1', 'path': 'old.py', 'state': 'retired', 'born': 'b' * 40},
        ]}
        captured = {}

        def fake_reconcile(*_args, **kwargs):
            captured.update(kwargs)
            return {'records': []}, []

        with patch('ledger_branch_replay.depth_context', return_value=None), \
                patch('ledger_branch_replay.verify_branch_replays', return_value={'left': {}, 'right': {}}), \
                patch.object(ledger_genesis, 'merge_inputs', return_value=([base, left, right], {'base': 'd0', 'left': 'd1', 'right': 'd2'})), \
                patch.object(ledger_genesis, 'snapshot', return_value=('m' * 40, 'tm' * 20, [], ['l' * 40, 'r' * 40])), \
                patch.object(ledger_genesis, 'established_move_proofs', return_value=(set(), {})), \
                patch.object(ledger_genesis, 'verify_established_active_paths'), \
                patch.object(ledger_genesis, 'branch_active_birth_proofs', return_value={}), \
                patch.object(ledger_genesis, 'branch_retirement_proofs', return_value={}), \
                patch.object(ledger_genesis, 'restoration_proofs', return_value=(set(), {})), \
                patch.object(ledger_genesis, 'reconcile', side_effect=fake_reconcile):
            _packet, summary = ledger_genesis.merge_edge(
                str(ROOT), Path('base.json'), Path('left.json'), Path('right.json'), 'm' * 40
            )
        self.assertIn((0, 'res-1'), captured['verified_restorations'])
        self.assertIn((1, 'res-1'), captured['verified_retirements'])
        self.assertEqual(summary['commit'], 'm' * 40)


if __name__ == '__main__':
    unittest.main()
