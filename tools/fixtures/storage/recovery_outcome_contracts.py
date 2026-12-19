"""Focused tests of internal return-only recovery evidence on synthetic files."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server_modules.eve_state_store_transaction import Transaction, root_lock, scan


class RecoveryOutcomeContracts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()/'store'
        self.root.mkdir()
        (self.root/'a').write_text('old', encoding='utf-8')
        self.transaction = Transaction(self.root)

    def _recovery_outcome_plan(self, target='new'):
        tx = self.transaction
        tx.control.mkdir()
        tx.stage.mkdir()
        (tx.stage/'a').write_text(target, encoding='utf-8')
        old, new = scan(self.root), scan(tx.stage)
        tx.write_plan(old, new)
        return tx, old, new

    def test_recovery_outcome_restored_old(self):
        tx, old, new = self._recovery_outcome_plan()
        self.root.rename(tx.backup)
        with root_lock(self.root, 3):
            result = tx.recover_outcome()
            no_tx = tx.recover_outcome()
        self.assertEqual((result['legacyVerdict'], result['disposition']), ('OLD_RESTORED', 'OLD_RESTORED'))
        self.assertEqual((result['oldFingerprint'], result['newFingerprint'], result['verifiedActiveFingerprint']), (old, new, old))
        self.assertTrue(result['verificationComplete'] and result['cleanupComplete'])
        self.assertFalse(any(result[k] for k in ('writeAuthorized', 'settlementAuthorized', 'rollbackAuthorized')))
        self.assertTrue(all(result[k] is None for k in ('transactionId', 'checkpoint', 'resultingGeneration')))
        self.assertEqual(scan(self.root), old)
        self.assertEqual(no_tx['disposition'], 'NO_TRANSACTION')
        self.assertFalse(no_tx['verificationComplete'] or no_tx['cleanupComplete'])
        self.assertIsNone(no_tx['verifiedActiveFingerprint'])

    def test_recovery_outcome_observes_promoted_target(self):
        tx, old, new = self._recovery_outcome_plan()
        self.root.rename(tx.backup)
        tx.stage.rename(tx.root)
        with root_lock(self.root, 3):
            result = tx.recover_outcome()
        self.assertEqual((result['legacyVerdict'], result['disposition']), ('NEW_COMMITTED', 'TARGET_OBSERVED'))
        self.assertEqual((result['oldFingerprint'], result['newFingerprint'], result['verifiedActiveFingerprint']), (old, new, new))
        self.assertTrue(result['verificationComplete'] and result['cleanupComplete'])
        self.assertEqual(scan(self.root), new)
        self.assertFalse(tx.control.exists())

    def test_recovery_outcome_matching_content_is_not_rollback(self):
        tx, old, new = self._recovery_outcome_plan('old')
        self.assertEqual(old, new)
        with root_lock(self.root, 3):
            result = tx.recover_outcome()
        self.assertEqual(result['legacyVerdict'], 'NEW_COMMITTED')
        self.assertEqual(result['disposition'], 'MATCHED_BOTH_NOT_ATTRIBUTED')
        self.assertEqual(result['verifiedActiveFingerprint'], old)
        self.assertTrue(result['verificationComplete'] and result['cleanupComplete'])
        self.assertFalse(result['rollbackAuthorized'])

    def test_recovery_outcome_refuses_ambiguous_or_invalid(self):
        tx, _, _ = self._recovery_outcome_plan()
        (self.root/'a').write_text('unrelated', encoding='utf-8')
        with root_lock(self.root, 3), self.assertRaisesRegex(ValueError, 'Ambiguous generation'):
            tx.recover_outcome()
        self.assertTrue(tx.plan.exists() and tx.stage.exists())
        tx.plan.write_text('{"schema":2}', encoding='utf-8')
        with root_lock(self.root, 3), self.assertRaisesRegex(ValueError, 'Invalid plan'):
            tx.recover_outcome()
        self.assertTrue(tx.plan.exists() and tx.stage.exists())

    def test_recovery_outcome_no_success_on_verification_failure(self):
        tx, _, _ = self._recovery_outcome_plan()
        self.root.rename(tx.backup)
        snapshot=tx.snapshot
        def failed_readback(path):
            return None if path == tx.root and tx.root.exists() else snapshot(path)
        with root_lock(self.root, 3), patch.object(tx, 'snapshot', side_effect=failed_readback):
            with self.assertRaisesRegex(ValueError, 'Rollback fingerprint mismatch'):
                tx.recover_outcome()
        self.assertTrue(tx.plan.exists() and tx.stage.exists())

    def test_recovery_outcome_no_success_on_cleanup_failure(self):
        tx, old, _ = self._recovery_outcome_plan()
        with root_lock(self.root, 3), patch.object(tx, 'cleanup', side_effect=OSError('fixture cleanup failure')):
            with self.assertRaisesRegex(OSError, 'fixture cleanup failure'):
                tx.recover_outcome()
        self.assertEqual(scan(self.root), old)
        self.assertTrue(tx.plan.exists() and tx.stage.exists())

    def test_recovery_outcome_old_content_preserved_without_restore(self):
        tx, old, new = self._recovery_outcome_plan()
        with root_lock(self.root, 3):
            result = tx.recover_outcome()
        self.assertEqual((result['legacyVerdict'], result['disposition']), ('OLD_PRESERVED', 'OLD_PRESERVED'))
        self.assertEqual((result['oldFingerprint'], result['newFingerprint'], result['verifiedActiveFingerprint']), (old, new, old))
        self.assertTrue(result['verificationComplete'] and result['cleanupComplete'])
        self.assertFalse(tx.control.exists())

    def test_ambiguous_prepared_copy_preserves_entire_layout(self):
        tx, old, new = self._recovery_outcome_plan()
        (tx.stage/'a').write_bytes(b'other')
        for moved in (False, True):
            if moved:
                self.root.rename(tx.backup)
            with root_lock(self.root, 3), self.assertRaisesRegex(ValueError, 'Ambiguous generation'):
                tx.recover()
            self.assertEqual(tx.read_plan(), (old,new))
            self.assertEqual((tx.stage/'a').read_bytes(), b'other')
            self.assertEqual(self.root.exists(), not moved)
            self.assertEqual(scan(tx.backup if moved else self.root), old)

    def test_foreign_backup_survives_promotion_and_recovery(self):
        tx = self.transaction
        def write(stage):
            stage.mkdir()
            (stage/'a').write_bytes(b'new')
            return {'ok':True}
        def interfere(phase):
            if phase=='verified':
                (tx.backup/'other').write_bytes(b'foreign')
        with root_lock(self.root, 3):
            with self.assertRaisesRegex(ValueError, 'Ambiguous generation'):
                tx.save(write, lambda stage: None, interfere)
            with self.assertRaisesRegex(ValueError, 'Ambiguous generation'):
                tx.recover_outcome()
        self.assertEqual((tx.backup/'other').read_bytes(), b'foreign')
        self.assertEqual((tx.backup/'a').read_bytes(), b'old')
        self.assertEqual((self.root/'a').read_bytes(), b'new')
        self.assertTrue(tx.plan.exists())

    def test_recovery_rejects_invalid_journal_before_cleanup(self):
        tx, old, new = self._recovery_outcome_plan()
        original = tx.plan.read_bytes()
        for key, replacement in ((b'"schema": 1', b'"schema": true'),
                                 (b'"schema": 1', b'"schema": 2, "schema": 1'),
                                 (b'"count": 1', b'"count": 0, "count": 1'),
                                 (b'"count": 1', b'"count": 0')):
            with self.subTest(replacement=replacement):
                raw = original.replace(key,replacement)
                self.assertNotEqual(raw, original)
                tx.plan.write_bytes(raw)
                with root_lock(self.root, 3), self.assertRaisesRegex(ValueError, 'Invalid plan'):
                    tx.recover_outcome()
                self.assertEqual(tx.plan.read_bytes(), raw)
                self.assertEqual((scan(self.root),scan(tx.stage)), (old,new))

    def test_recovery_allows_incomplete_stage_only_before_preparation(self):
        tx, old, _ = self._recovery_outcome_plan()
        tx.write_plan(old,None)
        (tx.stage/'a').write_bytes(b'partial')
        with root_lock(self.root, 3):
            self.assertEqual(tx.recover(), 'OLD_PRESERVED')
        self.assertEqual(scan(self.root), old)
        self.assertFalse(tx.control.exists())

    def test_cleanup_rechecks_the_plan_bound_to_the_observed_winner(self):
        tx, old, new = self._recovery_outcome_plan()
        cleanup = tx.cleanup
        def replace_plan(**options):
            tx.write_plan(old, None)
            cleanup(**options)
        with root_lock(self.root, 3), patch.object(tx, 'cleanup', side_effect=replace_plan):
            with self.assertRaisesRegex(ValueError, 'Transaction plan changed'):
                tx.recover_outcome()
        self.assertEqual((scan(self.root), scan(tx.stage)), (old,new))
        self.assertTrue(tx.plan.exists())
