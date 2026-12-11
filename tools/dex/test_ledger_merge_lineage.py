"""Exercise nested Git history through the native DEX draft reconciliation owner."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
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
        if variant in ('unproven-move', 'valid-move'):
            moved = 'tools/demo/moved.js'
            fx.git('rm', '-q', '--', path)
            fx.write(moved, raw if variant == 'valid-move' else b'export const unrelated = 101;\n')
            fx.git('add', '--', moved)
            fx.git('commit', '-qm', 'Move or replace path')
            move_edge = snapshot(fx.root)[0]
            if variant == 'valid-move':
                fx.write(moved, b'export const after_move = 2;\n')
                fx.git('commit', '-qam', 'Revise after explicit move')
        left_tip, left_tree, left_entries = snapshot(fx.root)
        if variant == 'nested-revival':
            left = dict(revived, commit=left_tip, tree=left_tree)
        elif variant == 'unrelated':
            left, _ = transition(base, left_tip, left_tree, left_entries)
        else:
            left = dict(base, commit=left_tip, tree=left_tree)
        if variant in ('unproven-move', 'valid-move'):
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
        elif variant in ('unproven-move', 'valid-move'):
            exact_move = ('left', ids[path], move_edge)
            with self.assertRaisesRegex(ValueError, 'explicit lineage review'):
                reconcile_branches(fx.root, *paths, merge_ref, out, input_pins=pins)
            if variant == 'unproven-move':
                with self.assertRaisesRegex(ValueError, 'exact prior object'):
                    reconcile_branches(fx.root, *paths, merge_ref, out, input_pins=pins, moves=[exact_move])
                self.assertFalse(out.exists())
            else:
                for bad_move in [('right', ids[path], move_edge), ('left', ids[path], right['commit']),
                                 ('left', ids['tools/demo/b.js'], move_edge)]:
                    with self.assertRaisesRegex(ValueError, 'Branch move witness'):
                        reconcile_branches(fx.root, *paths, merge_ref, out, input_pins=pins, moves=[bad_move])
                    self.assertFalse(out.exists())
                with self.assertRaisesRegex(ValueError, 'all three exact draft pins'):
                    reconcile_branches(fx.root, *paths, merge_ref, out, moves=[exact_move])
                options = [option for name, file, pin in zip(('base', 'left', 'right'), paths, pins)
                           for option in ('--' + name + '-ledger', str(file), '--' + name + '-sha256', pin)]
                report = subprocess.run([sys.executable, '-B', str(Path(__file__).with_name('dex.py')),
                    'reconcile-ledgers', '--repo', str(fx.root), '--ref', merge_ref, '--out', str(out),
                    *options, '--branch-move', *exact_move], capture_output=True, text=True)
                self.assertEqual(report.returncode, 0, report.stderr + report.stdout)
                result = json.loads((out / 'summary.json').read_bytes())
                self.assertEqual(result['moveWitnesses'][0]['moveCommit'], move_edge)
                self.assertEqual(result['moveWitnesses'][0]['tipCommit'], left_tip)
                self.assertEqual(result['moveWitnesses'][0]['id'], ids[path])
                self.assertEqual(result['identityIssuance'], 'DRAFT_NOT_ISSUED')
        elif variant == 'unrelated':
            summary = reconcile_branches(fx.root, *paths, merge_ref, out, input_pins=pins)
            self.assertEqual(summary['identityIssuance'], 'DRAFT_NOT_ISSUED')
            self.assertEqual(summary['events'], 2)
        else:
            with self.assertRaisesRegex(ValueError, 'Established active path history'):
                reconcile_branches(fx.root, *paths, merge_ref, out, input_pins=pins)
            self.assertFalse(out.exists())

    def test_nested_revival_needs_an_applicable_lineage_witness(self):
        self.exercise('nested-revival')

    def test_exact_move_witness_is_bound_to_its_branch_and_identity(self):
        self.exercise('valid-move')

    def test_exact_pins_do_not_authorize_an_unproven_move(self):
        self.exercise('unproven-move')

    def test_nested_side_removal_and_recreation_is_not_continuity(self):
        self.exercise('side-recreation')

    def test_merge_commit_only_removal_is_not_continuity(self):
        self.exercise('merge-only-recreation')

    def test_nested_merge_without_path_changes_preserves_continuity(self):
        self.exercise('unrelated')


class RestorationSelection(unittest.TestCase):
    def exercise_prior_occupation(self, earlier_matches):
        fx = test_dex.GenesisContract()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        old, target = 'tools/demo/a.js', 'tools/demo/revived.js'
        raw = (fx.root / old).read_bytes()
        origin = snapshot(fx.root)
        ids = {entry.path: str(uuid.uuid4()) for entry in origin[2]}
        original = seed(*origin, ids)
        fx.git('rm', '-q', '--', old)
        fx.git('commit', '-qm', 'Retire original identity')
        base, _ = transition(original, *snapshot(fx.root))
        fx.write(target, raw if earlier_matches else b'export const unrelated = 90;\n')
        fx.git('add', '--', target)
        fx.git('commit', '-qm', 'Earlier occupation')
        fx.git('rm', '-q', '--', target)
        fx.git('commit', '-qm', 'Remove earlier occupation')
        fx.write(target, raw)
        fx.git('add', '--', target)
        fx.git('commit', '-qm', 'Nominate later exact restoration')
        left, _ = transition(base, *snapshot(fx.root), restores={ids[old]: target})
        fx.git('switch', '-q', '--detach', base['commit'])
        fx.write('tools/demo/b.js', b'export const other = 11;\n')
        fx.git('commit', '-qam', 'Revise outer sibling')
        right, _ = transition(base, *snapshot(fx.root))
        fx.git('merge', '--no-ff', '-qm', 'Reconcile restoration', left['commit'])
        paths, pins = [], []
        for key, draft in zip(('base', 'left', 'right'), (base, left, right)):
            blob = canonical(draft)
            p = fx.base / (key + '.json')
            p.write_bytes(blob)
            paths.append(p)
            pins.append(hashlib.sha256(blob).hexdigest())
        witness = ('left', ids[old], target, paths[1], pins[1])
        out = fx.base / 'output'
        ref = snapshot(fx.root)[0]
        if earlier_matches:
            with self.assertRaisesRegex(ValueError, 'Earlier exact-object introduction'):
                reconcile_branches(fx.root, *paths, ref, out, input_pins=pins, restorations=[witness])
            self.assertFalse(out.exists())
        else:
            receipt = reconcile_branches(fx.root, *paths, ref, out, input_pins=pins, restorations=[witness])
            self.assertEqual(receipt['restorationWitnesses'][0]['restoredCommit'], left['commit'])
            self.assertEqual(receipt['identityIssuance'], 'DRAFT_NOT_ISSUED')

    def test_later_pin_cannot_bypass_earlier_identical_introduction(self):
        self.exercise_prior_occupation(True)

    def test_unrelated_earlier_occupation_does_not_block_exact_restoration(self):
        self.exercise_prior_occupation(False)


if __name__ == '__main__':
    unittest.main(verbosity=2)

