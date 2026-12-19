"""Native, isolated Git histories for default three-level merge replay."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid

from ledger import seed
from ledger_genesis import advance_edge, canonical, merge_edge
from ledger_branch_replay import LEDGER, SUMMARY, EVENTS, MERGE_EVENTS, bind_linear_range, scorecard_merge_impact
from snapshot import snapshot


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class History:
    def __init__(self, directory, lengths, *, move=True):
        directory = directory.resolve()
        self.repo = directory / 'git'
        self.evidence = directory / 'evidence'
        self.repo.mkdir()
        self.evidence.mkdir()
        self.git('init', '-q')
        self.git('config', 'user.name', 'DEX isolated fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('config', 'core.autocrlf', 'false')
        self.git('config', 'commit.gpgsign', 'false')
        self.git('config', 'core.hooksPath', str(directory / 'no-hooks'))
        for i in range(len(lengths)):
            (self.repo / f'cell-{i}.txt').write_text(f'initial {i}\n', encoding='utf-8')
        self.git('add', '.')
        self.git('commit', '-qm', 'Common base')
        commit, tree, entries = snapshot(self.repo)
        self.ids = {entry.path: str(uuid.uuid4()) for entry in entries}
        self.base = seed(commit, tree, entries, self.ids)
        self.base_file = self.evidence / 'base.json'
        self.base_file.write_bytes(canonical(self.base))
        self.leaves = [self.leaf(i, count, move and i == 0) for i, count in enumerate(lengths)]

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args], stderr=subprocess.PIPE).decode().strip()

    def write_packet(self, name, packet):
        out = self.evidence / name
        out.mkdir()
        for key, raw in packet.items():
            (out / key).write_bytes(raw)
        return out

    def leaf(self, index, count, move):
        self.git('switch', '-q', '--detach', self.base['commit'])
        prior, digest, steps = self.base, sha(self.base_file), []
        original = f'cell-{index}.txt'
        path = original
        for offset in range(count):
            moves = ()
            if move and offset == 0:
                path = 'moved.txt'
                self.git('mv', original, path)
                moves = ((original, path),)
            else:
                (self.repo / path).write_text(f'leaf {index} step {offset}\n', encoding='utf-8')
                self.git('add', path)
            self.git('commit', '-qm', f'Leaf {index} edge {offset}')
            prior, packet, result = advance_edge(self.repo, prior, digest, self.git('rev-parse', 'HEAD'), moves=moves)
            out = self.write_packet(f'leaf-{index}-{offset}', packet)
            digest = result['ledgerSha256']
            steps.append((out, sha(out / SUMMARY)))
        return prior['commit'], out / LEDGER, steps

    def merged_commit(self, left, right):
        self.git('switch', '-q', '--detach', left[0])
        self.git('merge', '-q', '--no-ff', '-m', 'Exact merge', right[0])
        return self.git('rev-parse', 'HEAD')

    def request(self, left, right, ref):
        files = (self.base_file, left[1], right[1])
        steps = [(side, directory, pin) for side, node in (('left', left), ('right', right))
                 for directory, pin in node[2]]
        return (self.repo, *files, ref), dict(input_pins=tuple(map(sha, files)), branch_steps=steps)

    def merge(self, name, left, right, *, legacy=False):
        ref = self.merged_commit(left, right)
        args, kwargs = self.request(left, right, ref)
        packet, summary = merge_edge(*args, **kwargs, **({'allow_depth_three':False} if legacy else {}))
        out = self.write_packet(name, packet)
        plan = self.evidence / (name + '.json')
        plan.write_bytes(canonical(dict(schema='eveos.dex.merge-replay-plan.v1', packet=name,
            summarySha256=sha(out / SUMMARY), left=left[1].relative_to(self.evidence).as_posix(),
            right=right[1].relative_to(self.evidence).as_posix(), steps=[
                dict(side=side, packet=path.relative_to(self.evidence).as_posix(), sha256=pin)
                for side, path, pin in kwargs['branch_steps']])))
        return (ref, out / LEDGER, [(plan, sha(plan))]), packet, summary

    def topology(self):
        a, b, c, d, e, f, g = self.leaves[:7]
        ab = self.merge('ab', a, b)[0]
        cd = self.merge('cd', c, d)[0]
        left, old_packet, _ = self.merge('left', ab, cd)
        ef = self.merge('ef', e, f)[0]
        right = self.merge('right', ef, g)[0]
        self.four_tip = self.request(ab, cd, left[0]), old_packet
        self.root = self.request(left, right, self.merged_commit(left, right))
        return left, right


class DepthThreeNative(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.history = History(Path(cls.temp.name), [1]*8)
        cls.left, cls.right = cls.history.topology()
        cls.args, cls.kwargs = cls.history.root

    def verify(self, **extra):
        return merge_edge(*self.args, **{**self.kwargs, **extra})

    def test_default_preserves_identity_population_and_move(self):
        observer = Mock()
        packet, summary = self.verify(_observe=observer)
        draft = json.loads(packet[LEDGER])
        actual = {row['id']: row for row in draft['records']}
        self.assertEqual(set(actual), set(self.history.ids.values()))
        self.assertEqual(actual[self.history.ids['cell-0.txt']]['path'], 'moved.txt')
        self.assertEqual(summary['parents'], [self.left[0], self.right[0]])
        self.assertEqual(summary['events'], 7)
        self.assertEqual(actual[self.history.ids['cell-7.txt']],
                         next(row for row in self.history.base['records'] if row['path']=='cell-7.txt'))
        self.assertEqual(summary['identityIssuance'], 'DRAFT_NOT_ISSUED')
        self.assertEqual(summary['publicationQualification'], 'HELD')
        self.assertEqual(observer.call_count, 12)
        depths = [len(call.args[4]['scope']) for call in observer.call_args_list]
        self.assertIn(2, depths)

    def test_stock_four_tip_bytes_unchanged_and_legacy_third_depth_refused(self):
        (args, options), original = self.history.four_tip
        self.assertEqual(merge_edge(*args, **options)[0], original)
        self.assertEqual(merge_edge(*args, **options, allow_depth_three=False)[0], original)
        with self.assertRaisesRegex(ValueError, 'linear parent packets only'):
            self.verify(allow_depth_three=False)

    def test_wrong_order_refused_by_default(self):
        repo, base, left, right, ref = self.args
        pins = self.kwargs['input_pins']
        steps = [('right' if s=='left' else 'left', p, h) for s,p,h in self.kwargs['branch_steps']]
        with self.assertRaisesRegex(ValueError, 'exact two-parent'):
            merge_edge(repo, base, right, left, ref, input_pins=(pins[0],pins[2],pins[1]),
                       branch_steps=steps)

    def test_missing_side_and_external_budget_refused(self):
        with self.assertRaisesRegex(ValueError, 'both complete parent proofs'):
            self.verify(allow_depth_three=True, branch_steps=self.kwargs['branch_steps'][:1])
        with self.assertRaisesRegex(ValueError, 'native shared budget'):
            self.verify(replay_budget=[64])

    def test_deep_event_tamper_refused_and_no_observer_leak(self):
        path = self.history.evidence / 'leaf-6-0' / EVENTS
        raw = path.read_bytes()
        observer = Mock()
        try:
            path.write_bytes(raw + b' ')
            with self.assertRaisesRegex(ValueError, 'events do not match'):
                self.verify(_observe=observer)
            observer.assert_not_called()
        finally:
            path.write_bytes(raw)
        self.verify()

    def test_deep_missing_packet_refused(self):
        path = self.history.evidence / 'leaf-2-0' / LEDGER
        renamed = path.with_suffix('.absent')
        path.rename(renamed)
        try:
            with self.assertRaises((ValueError, OSError)):
                self.verify()
        finally:
            renamed.rename(path)

    def test_top_plan_wrong_pin_and_duplicate_alias_refused(self):
        steps = self.kwargs['branch_steps']
        bad = [steps[0], (steps[1][0], steps[1][1], '0'*64)]
        with self.assertRaisesRegex(ValueError, 'Pinned artifact hash mismatch'):
            self.verify(branch_steps=bad)
        with self.assertRaisesRegex(ValueError, 'Repeated merge plan'):
            self.verify(branch_steps=[steps[0], steps[0], steps[1]])

    def test_traversal_and_symlink_refused(self):
        side, path, pin = self.kwargs['branch_steps'][0]
        traversal = path.parent / 'ab' / '..' / path.name
        with self.assertRaisesRegex(ValueError, 'traversal'):
            self.verify(branch_steps=[(side,traversal,pin),self.kwargs['branch_steps'][1]])
        alias = path.parent / 'alias-plan.json'
        try:
            alias.symlink_to(path)
        except OSError as error:
            self.skipTest(f'Symlink unavailable: {error}')
        try:
            with self.assertRaisesRegex(ValueError, 'symlinks or reparse'):
                self.verify(branch_steps=[(side,alias,pin),self.kwargs['branch_steps'][1]])
        finally:
            alias.unlink()

    def test_copy_alias_refused(self):
        steps = self.kwargs['branch_steps']
        original = steps[0][1]
        copy = original.with_name('copy-plan.json')
        copy.write_bytes(original.read_bytes())
        try:
            with self.assertRaisesRegex(ValueError, 'Repeated merge plan'):
                self.verify(branch_steps=[steps[0], ('left',copy,sha(copy)),steps[1]])
        finally:
            copy.unlink()

    def test_child_cannot_enable_depth_or_add_plan_fields(self):
        side, original, _ = self.kwargs['branch_steps'][0]
        changed = original.with_name('untrusted-mode.json')
        changed.write_bytes(canonical(dict(json.loads(original.read_bytes()),allow_depth_three=True)))
        try:
            with self.assertRaisesRegex(ValueError, 'Invalid merge replay plan'):
                self.verify(branch_steps=[(side,changed,sha(changed)),self.kwargs['branch_steps'][1]])
        finally:
            changed.unlink()

    def test_wrong_nested_base_refused_even_if_repinned(self):
        side, original, _ = self.kwargs['branch_steps'][0]
        plan = json.loads(original.read_bytes())
        summary = original.parent / plan['packet'] / SUMMARY
        raw = summary.read_bytes()
        changed = original.with_name('wrong-base-plan.json')
        try:
            summary.write_bytes(canonical(dict(json.loads(raw),base=self.history.leaves[0][0])))
            plan['summarySha256'] = sha(summary)
            changed.write_bytes(canonical(plan))
            with self.assertRaisesRegex(ValueError, 'disconnected from the preceding pinned draft'):
                self.verify(branch_steps=[(side,changed,sha(changed)),self.kwargs['branch_steps'][1]])
        finally:
            summary.write_bytes(raw)
            changed.unlink()

    def test_per_side_limit_preserved(self):
        steps = self.kwargs['branch_steps']
        with self.assertRaisesRegex(ValueError, 'Branch step limit exceeded'):
            self.verify(branch_steps=[steps[0]]*33+[steps[1]])

    def test_deep_ledger_tamper_refused(self):
        path = self.history.evidence / 'leaf-4-0' / LEDGER
        raw = path.read_bytes()
        try:
            path.write_bytes(raw + b' ')
            with self.assertRaisesRegex(ValueError, 'ledger does not match|Pinned artifact hash mismatch'):
                self.verify()
        finally:
            path.write_bytes(raw)

    def test_depth_four_refused(self):
        # A depth-three packet can be constructed, but cannot itself be nested at the root.
        third = self.history.merge('third', self.left, self.right, legacy=False)[0]
        eighth = self.history.leaves[7]
        args, options = self.history.request(third, eighth, self.history.merged_commit(third,eighth))
        with self.assertRaisesRegex(ValueError, 'depth exceeded'):
            merge_edge(*args, **options)

    def test_default_complete_history_does_not_fall_back_when_side_missing(self):
        with self.assertRaises(ValueError):
            self.verify(branch_steps=self.kwargs['branch_steps'][:1])

    def test_existing_bounded_range_consumes_depth_three_packet(self):
        root, packet, summary = self.history.merge('range-root',self.left,self.right)
        old = self.history.base_file
        repo, base, tip, verify = bind_linear_range(self.history.repo,old,sha(old),root[1],
                                                   sha(root[1]),root[2],allow_bounded_merge=True)
        observer = Mock()
        verify(observer)
        self.assertEqual(tip['commit'],summary['commit'])
        self.assertEqual(observer.call_count,13)

    def test_normal_scorecard_route_replays_depth_three_without_feature_flag(self):
        root, packet, summary = self.history.merge('scorecard-root',self.left,self.right)
        args, options = self.history.request(self.left,self.right,root[0])
        seen = Mock()
        def lifecycle(repo,old,old_pin,new,new_pin,verify,**kwargs):
            self.assertEqual(new['commit'],root[0])
            verify(seen)
            return dict(lifecycleSteps=[])
        # Isolate downstream projection, not proof validation or Git replay.
        with patch.dict(sys.modules, {'invalidation':SimpleNamespace(lifecycle_plan=lifecycle)}):
            request=(root[1].parent,sha(root[1].parent/SUMMARY),
                     (args[2],options['input_pins'][1]),(args[3],options['input_pins'][2]),
                     options['branch_steps'],False)
            result=scorecard_merge_impact(args[0],request,args[1],options['input_pins'][0],sha(root[1]),None)
        self.assertEqual(seen.call_count,13)
        self.assertEqual(result['historicalCoverage'],{'left':'VERIFIED_REPLAY','right':'VERIFIED_REPLAY'})

    def test_shared_budget_boundary_on_actual_git_history(self):
        # Seven leaves + five nested merges: 59 linear edges + 5 merges = 64.
        # A 60th edge distributed over the other branch is not a per-side overflow.
        for last, expected in ((11, True),(12, False)):
            with self.subTest(last=last), tempfile.TemporaryDirectory() as temporary:
                history = History(Path(temporary), [8]*6+[last], move=False)
                history.topology()
                args, options = history.root
                if expected:
                    observer = Mock()
                    packet, summary = merge_edge(*args, **options, _observe=observer)
                    self.assertEqual(summary['records'],7)
                    self.assertEqual(observer.call_count,64)
                else:
                    observer = Mock()
                    with self.assertRaisesRegex(ValueError, 'Total branch replay step budget exceeded'):
                        merge_edge(*args, **options, _observe=observer)
                    observer.assert_not_called()


if __name__ == '__main__':
    unittest.main()
