"""Exercise nested Git history through the native DEX draft reconciliation owner."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
import uuid

from ledger import seed, transition
from ledger_genesis import advance_draft, canonical, merge_edge, reconcile_branches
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
        main = fx.head()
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
        side = fx.head()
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
            move_edge = fx.head()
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
        merge_ref = fx.head()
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
        ref = fx.head()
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


class ComposedRestoration(unittest.TestCase):
    def test_native_advance_chain_binds_the_later_retirement_and_exact_tip(self):
        fx = test_dex.GenesisContract()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        original, target = 'tools/demo/a.js', 'tools/demo/restored.js'
        initial = snapshot(fx.root)
        ids = {entry.path: str(uuid.uuid4()) for entry in initial[2]}
        reserved = ids[original]
        starting = seed(*initial, ids)
        raw = (fx.root / original).read_bytes()
        after_revision = b'export const evolved = 2;\n'
        fx.git('rm', '-q', '--', original)
        fx.git('commit', '-qm', 'Retire original identity')
        base, _ = transition(starting, *snapshot(fx.root))
        base_path = fx.base / 'common.json'
        base_path.write_bytes(canonical(base))
        current, steps = base_path, []
        for i, (kind, data, restore) in enumerate((
                ('restore', raw, True), ('revise', after_revision, False),
                ('retire', None, False), ('restore', after_revision, True))):
            if data is None:
                fx.git('rm', '-q', '--', target)
            else:
                fx.write(target, data)
                fx.git('add', '--', target)
            fx.git('commit', '-qm', 'Lineage ' + kind)
            packet = fx.base / f'advance-{i}'
            advance_draft(fx.root, current, hashlib.sha256(current.read_bytes()).hexdigest(),
                          'HEAD', packet, restorations=((reserved, target),) if restore else ())
            current = packet / 'identity-ledger-draft.json'
            steps.append(('left', packet, hashlib.sha256((packet / 'summary.json').read_bytes()).hexdigest()))
        left_path = current
        left = json.loads(left_path.read_bytes())
        fx.git('switch', '-q', '--detach', base['commit'])
        fx.write('tools/demo/b.js', b'export const detached = 4;\n')
        fx.git('commit', '-qam', 'Revise right-side sibling')
        right, _ = transition(base, *snapshot(fx.root))
        right_path = fx.base / 'right.json'
        right_path.write_bytes(canonical(right))
        fx.git('merge', '--no-ff', '-qm', 'Merge exact branch tips', left['commit'])
        merged = fx.head()
        paths = (base_path, left_path, right_path)
        pins = tuple(hashlib.sha256(entry.read_bytes()).hexdigest() for entry in paths)

        def reject(label, case_steps, error, *, input_pins=pins, legacy=()):
            out = fx.base / label
            with self.assertRaisesRegex(ValueError, error):
                reconcile_branches(fx.root, *paths, merged, out, input_pins=input_pins,
                                   branch_steps=case_steps, restorations=legacy)
            self.assertFalse(out.exists())

        reject('unproven', [], 'exact Git witness')
        reject('unpinned', steps, 'all three exact draft pins', input_pins=(None, None, None))
        reject('skip-revision', steps[:1] + steps[2:], 'preceding pinned draft')
        reject('wrong-summary-pin', [('left', steps[0][1], '0'*64)] + steps[1:], 'Pinned artifact hash mismatch')
        reject('truncated-tip', steps[:-1], 'exact pinned tip')
        reject('wrong-side', [('right', folder, pin) for _, folder, pin in steps], 'exact pinned tip')
        reject('overlap', steps, 'Do not mix', legacy=[('left', reserved, target, left_path, pins[1])])

        events_path = steps[1][1] / 'lineage-advance-events.json'
        raw_events = events_path.read_bytes()
        altered = json.loads(raw_events)
        altered[0]['id'] = ids['tools/demo/b.js']
        events_path.write_bytes(canonical(altered))
        reject('changed-event', steps, 'events do not match')
        events_path.write_bytes(raw_events)

        middle_ledger = steps[1][1] / 'identity-ledger-draft.json'
        raw_ledger = middle_ledger.read_bytes()
        middle_ledger.write_bytes(raw_ledger + b' ')
        reject('changed-intermediate-ledger', steps, 'ledger does not match')
        middle_ledger.write_bytes(raw_ledger)

        out = fx.base / 'verified'
        flags = [arg for label, draft, pin in zip(('base','left','right'), paths, pins)
                 for arg in ('--'+label+'-ledger',str(draft),'--'+label+'-sha256',pin)]
        flags += [arg for label, folder, pin in steps for arg in ('--branch-step',label,str(folder),pin)]
        report = subprocess.run([sys.executable, '-B', str(Path(__file__).with_name('dex.py')),
            'reconcile-ledgers', '--repo', str(fx.root), '--ref', merged, '--out', str(out), *flags],
            capture_output=True, text=True)
        self.assertEqual(report.returncode, 0, report.stderr + report.stdout)
        summary = json.loads((out / 'summary.json').read_bytes())
        self.assertEqual(summary['identityIssuance'], 'DRAFT_NOT_ISSUED')
        self.assertEqual(summary['publicationQualification'], 'HELD')
        candidates,computed = merge_edge(fx.root, *paths, merged, input_pins=pins, branch_steps=steps)
        self.assertEqual(computed, summary)
        self.assertEqual({p.name:p.read_bytes() for p in out.iterdir()}, candidates)
        self.assertEqual(summary['ledgerSha256'], hashlib.sha256(candidates['identity-ledger-draft.json']).hexdigest())
        self.assertEqual(summary['mergeEventsSha256'], hashlib.sha256(candidates['lineage-merge-events.json']).hexdigest())
        self.assertEqual([x['summarySha256'] for x in summary['branchReplayWitnesses']['left']],
                         [step[2] for step in steps])
        result = json.loads((out / 'identity-ledger-draft.json').read_bytes())
        row = next(x for x in result['records'] if x['id'] == reserved)
        self.assertEqual((row['state'], row['path']), ('active', target))
        self.assertEqual(row['oid'], next(x['oid'] for x in left['records'] if x['id'] == reserved))
        self.assertNotEqual(row['oid'], next(x['oid'] for x in base['records'] if x['id'] == reserved))

        # Reconcile the same replay up to its second retirement, then restore
        # from that merged draft. Pinning the changed tombstone alone is insufficient.
        retained = steps[-2][1] / 'identity-ledger-draft.json'
        retained_bytes = retained.read_bytes()
        retired = json.loads(retained_bytes)
        fx.git('switch', '-q', '--detach', right['commit'])
        fx.git('merge', '--no-ff', '-qm', 'Merge branch ending re-retired', retired['commit'])
        merged_retired = fx.head()
        retired_paths = (base_path, retained, right_path)
        retired_pins = (pins[0], hashlib.sha256(retained_bytes).hexdigest(), pins[2])
        with self.assertRaisesRegex(ValueError, 'Retired identity content or history changed'):
            reconcile_branches(fx.root, *retired_paths, merged_retired, fx.base / 'tombstone-unproven',
                               input_pins=retired_pins)
        merged_packet = fx.base / 'retirement-proven'
        reconcile_branches(fx.root, *retired_paths, merged_retired, merged_packet,
                           input_pins=retired_pins, branch_steps=steps[:-1])
        retired_path = merged_packet / 'identity-ledger-draft.json'
        retained_row = next(x for x in retired['records'] if x['id'] == reserved)
        merged_row = next(x for x in json.loads(retired_path.read_bytes())['records'] if x['id'] == reserved)
        self.assertEqual(merged_row, retained_row)
        fx.write(target, after_revision)
        fx.git('add', '--', target)
        fx.git('commit', '-qm', 'Restore the later frozen object after the merge')
        reopened = advance_draft(fx.root, retired_path, hashlib.sha256(retired_path.read_bytes()).hexdigest(),
                                 'HEAD', fx.base / 'post-merge-restoration', restorations=[(reserved,target)])
        self.assertEqual(reopened['events'], {'restore':1})
        self.assertEqual(reopened['identityIssuance'], 'DRAFT_NOT_ISSUED')


class NestedPacketComposition(unittest.TestCase):
    def test_verified_nested_packet_can_feed_a_later_linear_restoration(self):
        fx = test_dex.GenesisContract()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        old,target = 'tools/demo/a.js','tools/demo/revived.js'
        original_bytes = (fx.root / old).read_bytes()
        later_bytes = b'export const later_frozen = 7;\n'
        initial = snapshot(fx.root)
        identities = {entry.path:str(uuid.uuid4()) for entry in initial[2]}
        uid = identities[old]
        genesis = seed(*initial,identities)
        fx.git('rm','-q','--',old)
        fx.git('commit','-qm','Retire the common identity')
        base,_ = transition(genesis,*snapshot(fx.root))
        base_file = fx.base / 'base.json'
        base_file.write_bytes(canonical(base))
        def digest(file):
            return hashlib.sha256(file.read_bytes()).hexdigest()
        def advance(label, prior, path, data, restores=()):
            if data is None:
                fx.git('rm','-q','--',path)
            else:
                fx.write(path,data)
                fx.git('add','--',path)
            fx.git('commit','-qm',label)
            out = fx.base / label
            advance_draft(fx.root,prior,digest(prior),'HEAD',out,restorations=restores)
            return out / 'identity-ledger-draft.json'
        restored = advance('restore-original',base_file,target,original_bytes,[(uid,target)])
        revised = advance('revise-restored',restored,target,later_bytes)
        re_retired = advance('retire-revised',revised,target,None)
        nested_left = json.loads(re_retired.read_bytes())
        fx.git('switch','-q','--detach',base['commit'])
        nested_right = advance('inner-right',base_file,'tools/demo/b.js',b'export const inner = 2;\n')
        inner_right_commit = fx.head()
        fx.git('switch','-q','--detach',nested_left['commit'])
        fx.git('merge','--no-ff','-qm','Merge both verified inner parents',inner_right_commit)
        inner = fx.base / 'inner-merge'
        traces = [('left',p.parent,digest(p.parent / 'summary.json')) for p in (restored,revised,re_retired)]
        traces.append(('right',nested_right.parent,digest(nested_right.parent / 'summary.json')))
        reconcile_branches(fx.root,base_file,re_retired,nested_right,'HEAD',inner,branch_steps=traces,
                           input_pins=tuple(map(digest,(base_file,re_retired,nested_right))))
        plan = {'schema':'eveos.dex.merge-replay-plan.v1','packet':inner.name,
                'summarySha256':digest(inner / 'summary.json'),
                'left':re_retired.relative_to(fx.base).as_posix(),'right':nested_right.relative_to(fx.base).as_posix(),
                'steps':[{'side':side,'packet':folder.name,'sha256':pin} for side,folder,pin in traces]}
        plan_file = fx.base / 'inner-plan.json'
        plan_file.write_bytes(canonical(plan))
        after = advance('restore-after-inner-merge',inner / 'identity-ledger-draft.json',target,later_bytes,[(uid,target)])
        left = json.loads(after.read_bytes())
        fx.git('switch','-q','--detach',base['commit'])
        right = advance('outer-right',base_file,'docs/README.md',b'# Independent outer change\n')
        fx.git('merge','--no-ff','-qm','Merge nested proof with outer side',left['commit'])
        outer = fx.head()
        def verify(label, common=base_file, *, error=None):
            paths = (common,after,right)
            pins = tuple(map(digest,paths))
            steps = [('left',plan_file,digest(plan_file)),('left',after.parent,digest(after.parent / 'summary.json'))]
            out = fx.base / label
            if error:
                with self.assertRaisesRegex(ValueError,error):
                    reconcile_branches(fx.root,*paths,outer,out,input_pins=pins,branch_steps=steps)
                self.assertFalse(out.exists())
                return
            return reconcile_branches(fx.root,*paths,outer,out,input_pins=pins,branch_steps=steps)

        from cohort_admission import compare_history
        cohort=compare_history(fx.root,json.loads((inner / 'summary.json').read_bytes())['commit'],
                               base_file,digest(base_file),(inner / 'identity-ledger-draft.json',digest(inner / 'identity-ledger-draft.json')),
                               [(plan_file,digest(plan_file))],allow_bounded_merge=True)
        self.assertEqual([e['kind'] for e in cohort['events'][uid] if e.get('branchScope')],['restore','revise','retire'])
        result = verify('outer-verified')
        self.assertEqual(result['branchReplayWitnesses']['left'][0]['kind'],'merge')
        self.assertEqual(result['branchReplayWitnesses']['left'][0]['planSha256'],digest(plan_file))
        self.assertEqual(result['identityIssuance'],'DRAFT_NOT_ISSUED')
        substituted = inner / 'identity-ledger-draft.json'
        raw = substituted.read_bytes()
        substituted.write_bytes(raw + b' ')
        verify('bad-inner-ledger',error='Merge replay output differs')
        substituted.write_bytes(raw)
        events = inner / 'lineage-merge-events.json'
        raw_events = events.read_bytes()
        events.write_bytes(raw_events + b' ')
        verify('bad-inner-events',error='Merge replay output differs')
        events.write_bytes(raw_events)
        with patch('ledger_branch_replay.MAX_TOTAL_STEPS',2):
            verify('bounded-proof-cost',error='Total branch replay step budget exceeded')
        other_base = fx.base / 'alternate-common.json'
        other_base.write_bytes(base_file.read_bytes() + b' ')
        verify('disconnected',other_base,error='disconnected from the preceding pinned draft')
        plan_file.write_bytes(canonical(dict(plan,steps=plan['steps'][:-1])))
        verify('missing-parent',error='complete proofs for both parents')
        deeper = dict(plan['steps'][0],packet=plan_file.name)
        plan_file.write_bytes(canonical(dict(plan,steps=[deeper,*plan['steps'][1:]])))
        verify('deeper-plan',error='supports linear parent packets only')


if __name__ == '__main__':
    unittest.main(verbosity=2)

