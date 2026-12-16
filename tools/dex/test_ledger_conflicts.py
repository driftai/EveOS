"""Three-draft conflict preview must never authorize a tree or bypass replay."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import unittest
import uuid

from ledger import endpoint_conflicts, reconcile, seed, transition
from ledger_genesis import canonical
from snapshot import snapshot
import test_dex


class ConcurrentDrafts(unittest.TestCase):
    def test_legacy_path_scan_only_visits_side_with_records(self):
        from unittest.mock import patch, ANY
        import ledger_genesis
        row = dict(id='cell', state='active', path='src/a.py', mode='100644')
        base = dict(commit='base', records=[row])
        replayed = dict(commit='replayed', records=[])
        endpoint = dict(commit='endpoint', records=[row])
        for sides, expected in (((replayed, endpoint), ['endpoint']),
                                ((endpoint, replayed), ['endpoint']),
                                ((replayed, replayed), []),
                                ((endpoint, dict(endpoint, commit='other')), ['endpoint', 'other'])):
            with self.subTest(expected=expected), \
                 patch.object(ledger_genesis, 'git', return_value=b'src/a.py\0') as git, \
                 patch.object(ledger_genesis, 'require_continuous_branch_path') as check:
                ledger_genesis.verify_established_active_paths('repo', base, sides)
                self.assertEqual([call.args[-1] for call in git.call_args_list], ['base..'+tip for tip in expected])
                self.assertEqual([call.args[:4] for call in check.call_args_list],
                                 [('repo', row, 'base', tip) for tip in expected])
                for call in check.call_args_list:
                    self.assertEqual(call.args[4:], (None, ANY, 'Established active'))
                    self.assertEqual(call.kwargs, {'allow_merges': True})

    def test_same_byte_restoration_discloses_only_bound_scope_presence(self):
        from cohort_admission import compare_history
        from cohort_packet import change_report
        from ledger_genesis import advance_draft

        f = test_dex.GenesisContract()
        self.addCleanup(f.doCleanups)
        f.setUp()
        repo, p, reader = f.root, 'tools/dex/qualification_observations.json', 'tools/dex/qualification_evidence.py'
        source = Path(__file__).resolve().parents[2]
        for name in (p, reader):
            f.write(name, (source / name).read_bytes())
        f.git('add', '--', p, reader)
        f.git('commit', '-qm', 'Tracked catalog and its exact reader')
        commit, tree, entries = snapshot(repo)
        active = {e.path: str(uuid.uuid4()) for e in entries}
        exact = {e.path: dict(mode=e.mode, oid=e.oid) for e in entries}
        prior = f.base / 'prior.json'
        prior.write_bytes(canonical(seed(commit, tree, entries, active)))
        digest = lambda path: sha256(path.read_bytes()).hexdigest()
        peer = 'docs/README.md'
        targets = [dict(id=active[p], kind='contract-divergence', dependencies={k: exact[k] for k in (p, reader)}),
                   dict(id=active[p], kind='documentation-vitality', dependencies={k: exact[k] for k in (p, peer)})]
        scope = dict(scopes=targets)
        packet = dict(commit=commit, ledgerSha256=digest(prior), cells=[dict(id=active[p], path=p)])
        steps = []

        def advance(label, previous, restores=()):
            out = f.base / label
            advance_draft(repo, previous, digest(previous), 'HEAD', out, restorations=restores)
            steps.append((out, digest(out / 'summary.json')))
            return out / 'identity-ledger-draft.json'

        f.git('rm', '--', reader)
        f.git('commit', '-qm', 'Retire exact reader')
        retired = advance('retired', prior)
        f.write(reader, (source / reader).read_bytes())
        f.git('add', '--', reader)
        f.git('commit', '-qm', 'Restore identical reader')
        restored = advance('restored', retired, [(active[reader], reader)])
        history = compare_history(repo, 'HEAD', prior, digest(prior), (restored, digest(restored)), steps)
        before = canonical(scope)
        report = change_report(repo, 'HEAD', packet, scope, lifecycle_history=history)
        impacted, quiet = report['rows']
        self.assertEqual(impacted['changedDependencies'], [])
        self.assertEqual(impacted['gitEvidence'], 'EXACT_OBJECTS_REUSABLE')
        self.assertIn('boundDependencyPresenceContinuity', impacted)
        proof = impacted['boundDependencyPresenceContinuity']
        self.assertEqual(proof['state'], 'CURRENT_APPLICABILITY_REVIEW_REQUIRED')
        self.assertEqual([row['kind'] for row in proof['events']], ['retire', 'restore'])
        self.assertEqual({row['dependency'] for row in proof['events']}, {reader})
        self.assertEqual(proof['targetLedgerSha256'], digest(restored))
        self.assertFalse(proof['wholeAssessmentCarried'])
        self.assertNotIn('boundDependencyPresenceContinuity', quiet)
        self.assertNotIn('boundDependencyPresenceContinuity', change_report(repo, 'HEAD', packet, scope)['rows'][0])
        self.assertEqual((report['gitEvidenceReused'], report['assessmentsReused'], canonical(scope)), (2, 0, before))

    def test_unchanged_identity_and_equal_revisions_do_not_conceal_two_other_conflicts(self):
        fixture=test_dex.GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        repo=fixture.root
        head,tree,entries=snapshot(repo)
        base=seed(head,tree,entries,{e.path:str(uuid.uuid4()) for e in entries})
        paths=['tools/demo/a.js','tools/demo/b.js']
        def branch(name):
            fixture.git('switch','-q','--detach',head)
            for path in paths:
                fixture.write(path,name.encode())
            fixture.write('space name.py',b'# shared revision')
            fixture.write('new.js',b'// same bytes but separate birth')
            fixture.git('add','--',*paths,'space name.py','new.js')
            fixture.git('commit','-qm',name)
            return transition(base,*snapshot(repo))[0]

        left,right=branch('left'),branch('right')
        actual=endpoint_conflicts(base,left,right)
        self.assertEqual(actual['conflictCount'],3)
        self.assertEqual(sorted(r['base']['path'] for r in actual['conflicts'] if 'base' in r),paths)
        competing=actual['conflicts'][-1]
        self.assertEqual((competing['kind'],competing['path']),('COMPETING_ACTIVE_PATH','new.js'))
        self.assertEqual(len(set(competing['ids'])),2)
        self.assertFalse(actual['historyVerified'] or actual['mergeAuthorized'])
        self.assertEqual(endpoint_conflicts(base,base,right)['conflicts'],[])
        with self.assertRaisesRegex(ValueError,'Concurrent identity conflict'):
            reconcile(base,left,right,*snapshot(repo))

        command=[sys.executable,'-B',str(Path(__file__).with_name('dex.py')),
                 'reconcile-ledgers','--repo',str(repo),'--preview-conflicts']
        for side,doc in zip(('base','left','right'),(base,left,right)):
            file=fixture.base/(side+'.json')
            raw=canonical(doc)
            file.write_bytes(raw)
            command.extend(['--'+side+'-ledger',str(file),'--'+side+'-sha256',sha256(raw).hexdigest()])
        before=snapshot(repo)
        result=subprocess.run(command,check=True,capture_output=True)
        self.assertEqual(json.loads(result.stdout)['conflicts'],actual['conflicts'])
        out=fixture.base/'forbidden'
        for invalid in (command[:-2],command[:-1]+['0'*64],command+['--out',str(out)],command+['--ref','HEAD']):
            self.assertNotEqual(subprocess.run(invalid,capture_output=True).returncode,0)
        self.assertFalse(out.exists())
        self.assertEqual(before,snapshot(repo))

    def test_invalid_history_shape_cannot_be_reported_as_a_clean_endpoint(self):
        from snapshot import Entry
        entry=Entry('a.py','100644','blob','a'*40,1)
        base=seed('b'*40,'c'*40,[entry],{entry.path:str(uuid.uuid4())})
        with self.assertRaisesRegex(ValueError,'dropped a reserved identity'):
            endpoint_conflicts(base,base,dict(base,records=[]))
        with self.assertRaisesRegex(ValueError,'established identity ancestry'):
            endpoint_conflicts(base,base,dict(base,records=[dict(base['records'][0],born='d'*40)]))

    def test_absent_scope_paths_disclose_only_verified_transient_introductions(self):
        from cohort_admission import compare_history
        from cohort_packet import change_report
        from ledger_genesis import advance_draft

        f = test_dex.GenesisContract()
        self.addCleanup(f.doCleanups)
        f.setUp()
        repo, guide = f.root, 'docs/README.md'
        born, moved, origin = 'docs/brief-target.md', 'docs/brief-alias.md', 'docs/original.md'
        f.write(origin, b'# Original\n')
        f.git('add', '--', origin)
        f.git('commit', '-qm', 'Add independent control source')
        commit, tree, entries = snapshot(repo)
        ids = {x.path: str(uuid.uuid4()) for x in entries}
        objects = {x.path: dict(mode=x.mode, oid=x.oid) for x in entries}
        prior = f.base/'prior.json'
        prior.write_bytes(canonical(seed(commit, tree, entries, ids)))
        digest = lambda p: sha256(p.read_bytes()).hexdigest()
        steps = []

        def advance(label, before, moves=()):
            f.git('commit', '-qm', label)
            packet = f.base / label
            advance_draft(repo, before, digest(before), 'HEAD', packet, moves=moves)
            steps.append((packet, digest(packet/'summary.json')))
            return packet/'identity-ledger-draft.json'

        f.write(born, b'# Temporary target\n')
        f.git('add', '--', born)
        present = advance('birth-target', prior)
        f.git('rm', '--', born)
        retired = advance('retire-target', present)
        f.git('mv', '--', origin, moved)
        alias = advance('move-in', retired, [(origin, moved)])
        f.git('mv', '--', moved, origin)
        restored = advance('move-back', alias, [(moved, origin)])
        dependencies = {guide: objects[guide]}
        scope = dict(scopes=[dict(id=ids[guide], kind=kind, dependencies=dependencies, absentPaths=paths)
                             for kind, paths in [('documentation-vitality', [born, moved]),
                                                 ('contract-divergence', ['docs/always-absent.md'])]])
        packet = dict(commit=commit, ledgerSha256=digest(prior), cells=[dict(id=ids[guide], path=guide)])
        history = compare_history(repo, 'HEAD', prior, digest(prior), (restored, digest(restored)), steps)
        result = change_report(repo, 'HEAD', packet, scope, lifecycle_history=history)
        affected, unrelated = result['rows']
        self.assertEqual((affected['changedDependencies'], affected['gitEvidence']), ([], 'EXACT_OBJECTS_REUSABLE'))
        self.assertIn('boundDependencyPresenceContinuity', affected)
        proof = affected['boundDependencyPresenceContinuity']
        self.assertEqual([(row['dependency'], row['kind'], row['premise']) for row in proof['events']],
                         [(moved, 'move', 'ABSENT_AT_BASELINE'), (born, 'birth', 'ABSENT_AT_BASELINE')])
        self.assertFalse(proof['wholeAssessmentCarried'])
        self.assertNotIn('boundDependencyPresenceContinuity', unrelated)
        self.assertNotIn('boundDependencyPresenceContinuity', change_report(repo, 'HEAD', packet, scope)['rows'][0])
        self.assertEqual(result['assessmentsReused'], 0)

    def test_legacy_restoration_checks_changed_path_without_missing_a_transient_removal(self):
        from unittest.mock import patch
        from ledger_genesis import path_object, restoration_proofs

        fixture = test_dex.GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        original, path = 'tools/demo/a.js', 'tools/demo/revived.js'
        entries = snapshot(fixture.root)
        ids = {entry.path:str(uuid.uuid4()) for entry in entries[2]}
        uid = ids[original]
        draft = seed(*entries,ids)
        original_bytes=(fixture.root/original).read_bytes()
        fixture.git('rm','--',original)
        fixture.git('commit','-qm','Retire tracked identity')
        base,_ = transition(draft,*snapshot(fixture.root))
        def put(content,label):
            fixture.write(path,content)
            fixture.git('add','--',path)
            fixture.git('commit','-qm',label)
        put(original_bytes,'Restore exact object')
        restored,_ = transition(base,*snapshot(fixture.root),restores={uid:path})
        for _ in range(2):
            fixture.git('commit','--allow-empty','-qm','Unrelated history')
        put(b'const revised = true;\n','Revise restored object')
        edited=fixture.head()
        fixture.git('commit','--allow-empty','-qm','Unrelated later history')
        branch,_ = transition(restored,*snapshot(fixture.root))
        proof=fixture.base/'legacy-restore.json'
        raw=canonical(restored); proof.write_bytes(raw)
        args=[('left',uid,path,str(proof),sha256(raw).hexdigest())]
        with patch('ledger_genesis.path_object',wraps=path_object) as observed:
            accepted,readback=restoration_proofs(fixture.root,base,(branch,base),args)
        self.assertEqual(accepted,{(0,uid)})
        self.assertEqual(readback[0]['restoredCommit'],restored['commit'])
        self.assertEqual([call.args[1] for call in observed.call_args_list
                          if call.args[2]==path and call.args[1] not in (base['commit'],restored['commit'])],
                         [edited])
        fixture.git('rm','--',path)
        fixture.git('commit','-qm','Temporarily remove restored path')
        put(b'const revised = true;\n','Return identical bytes after interruption')
        interrupted,_ = transition(branch,*snapshot(fixture.root))
        with self.assertRaisesRegex(ValueError,'Restoration .*lineage review'):
            restoration_proofs(fixture.root,base,(interrupted,base),args)
