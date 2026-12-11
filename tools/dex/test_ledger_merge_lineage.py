"""Exercise nested Git history through the native DEX draft reconciliation owner."""
import hashlib
import unittest
import uuid

from ledger import seed, transition
from ledger_genesis import canonical, reconcile_branches
from snapshot import snapshot
import test_dex


class NestedMergeLineage(unittest.TestCase):
    def exercise(self, variant):
        fx = test_dex.GenesisContract()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        path = 'tools/demo/a.js'
        raw = (fx.root / path).read_bytes()
        common, tree, entries = snapshot(fx.root)
        ids = {entry.path: str(uuid.uuid4()) for entry in entries}
        base = seed(common, tree, entries, ids)
        if variant == 'nested-revival':
            fx.git('rm', '-q', '--', path)
            fx.git('commit', '-qm', 'Retire identity in the common history')
            base, _ = transition(base, *snapshot(fx.root))
            common = base['commit']
        fx.git('commit', '--allow-empty', '-qm', 'Main nested branch')
        main = snapshot(fx.root)[0]
        fx.git('switch', '-q', '--detach', common)
        if variant == 'side-recreation':
            fx.git('rm', '-q', '--', path)
            fx.git('commit', '-qm', 'Remove established path on side branch')
            fx.write(path, raw)
            fx.git('add', '--', path)
            fx.git('commit', '-qm', 'Recreate the identical object on side branch')
        elif variant == 'nested-revival':
            fx.write(path, raw)
            fx.git('add', '--', path)
            fx.git('commit', '-qm', 'Legitimate exact revival on nested side')
            revived, _ = transition(base, *snapshot(fx.root), restores={ids[path]: path})
        elif variant == 'unrelated':
            fx.write('docs/README.md', b'# Unrelated side revision\n')
            fx.git('commit', '-qam', 'Revise unrelated cell in nested side')
        else:
            fx.git('commit', '--allow-empty', '-qm', 'Unrelated side commit')
        side = snapshot(fx.root)[0]
        fx.git('switch', '-q', '--detach', main)
        if variant == 'merge-only-recreation':
            fx.git('merge', '--no-ff', '--no-commit', side)
            fx.git('rm', '-q', '--', path)
            fx.git('commit', '-qm', 'Remove established path in nested merge only')
            fx.write(path, raw)
            fx.git('add', '--', path)
            fx.git('commit', '-qm', 'Recreate path after nested merge')
        else:
            fx.git('merge', '--no-ff', '-qm', 'Merge nested side', side)
        if variant == 'unproven-move':
            moved = 'tools/demo/moved.js'
            fx.git('rm', '-q', '--', path)
            fx.write(moved, b'export const unrelated = 101;\n')
            fx.git('add', '--', moved)
            fx.git('commit', '-qm', 'Replace path without move evidence')
        left_tip, left_tree, left_entries = snapshot(fx.root)
        if variant == 'nested-revival':
            left = dict(revived, commit=left_tip, tree=left_tree)
        elif variant == 'unrelated':
            left, _ = transition(base, left_tip, left_tree, left_entries)
        else:
            left = dict(base, commit=left_tip, tree=left_tree)
        if variant == 'unproven-move':
            replacement = next(entry for entry in left_entries if entry.path == moved)
            left['records'] = [dict(row, path=moved, oid=replacement.oid)
                               if row['id'] == ids[path] else row for row in base['records']]
        fx.git('switch', '-q', '--detach', common)
        fx.write('tools/demo/b.js', b'export const independent = 3;\n')
        fx.git('commit', '-qam', 'Edit unrelated sibling on outer side')
        right, _ = transition(base, *snapshot(fx.root))
        fx.git('merge', '--no-ff', '-qm', 'Reconcile outer branches', left_tip)
        paths, pins = [], []
        for slot, draft in zip(('base', 'left', 'right'), (base, left, right)):
            packet = canonical(draft)
            file = fx.base / (slot + '.json')
            file.write_bytes(packet)
            paths.append(file)
            pins.append(hashlib.sha256(packet).hexdigest())
        out = fx.base / 'nested-output'
        merge_ref = snapshot(fx.root)[0]
        if variant == 'nested-revival':
            pinned_revive = fx.base / 'revival.json'
            raw_draft = canonical(revived)
            pinned_revive.write_bytes(raw_draft)
            witness = ('left', ids[path], path, pinned_revive, hashlib.sha256(raw_draft).hexdigest())
            with self.assertRaisesRegex(ValueError, 'linear branch history'):
                reconcile_branches(fx.root, *paths, merge_ref, out, input_pins=pins, restorations=[witness])
            self.assertFalse(out.exists())
        elif variant == 'unrelated':
            summary = reconcile_branches(fx.root, *paths, merge_ref, out, input_pins=pins)
            self.assertEqual(summary['identityIssuance'], 'DRAFT_NOT_ISSUED')
            self.assertEqual(summary['events'], 2)
        else:
            held = 'explicit lineage review' if variant == 'unproven-move' else 'Established active path history'
            with self.assertRaisesRegex(ValueError, held):
                reconcile_branches(fx.root, *paths, merge_ref, out, input_pins=pins)
            self.assertFalse(out.exists())

    def test_nested_revival_needs_an_applicable_lineage_witness(self):
        self.exercise('nested-revival')

    def test_exact_pins_do_not_authorize_an_unproven_move(self):
        self.exercise('unproven-move')

    def test_nested_side_removal_and_recreation_is_not_continuity(self):
        self.exercise('side-recreation')

    def test_merge_commit_only_removal_is_not_continuity(self):
        self.exercise('merge-only-recreation')

    def test_nested_merge_without_path_changes_preserves_continuity(self):
        self.exercise('unrelated')


if __name__ == '__main__':
    unittest.main(verbosity=2)

