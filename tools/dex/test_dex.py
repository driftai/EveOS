"""Executable fixture contract; no real repository mutation."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import uuid

from dex import inventory
from registry import query


class GenesisContract(unittest.TestCase):
    def test_written_dependency_slice_rejects_rebinding(self):
        from flow_evidence import pinned_literal_function
        import ast; from cell_review import sha
        source="PIN='owner'\ndef inputs():\n    return PIN\n"; pin=sha(ast.dump(ast.parse(source).body[1],include_attributes=False).encode())
        self.assertTrue(all(pinned_literal_function(source+s,'inputs',('PIN',),pin)==(pin,{'PIN':'owner'}) for s in ("","getattr(module,'unrelated',None)\n"))); self.assertTrue(all(pinned_literal_function(source+s,'inputs',('PIN',),pin) is None for s in ("PIN='alias'\n","module.PIN='alias'\n","from builtins import setattr as replace\n","def inputs():\n    return PIN\n","module.__setattr__\n","module.__delattr__\n","module.__getattribute__\n","getattr(module,'PIN')\n","getattr(*items,'unrelated')\n","getattr(module,'unrelated',*items)\n","from helpers import inspect_owner as getattr\ngetattr(module,'unrelated')\n")))
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base/'repo'
        self.root.mkdir()
        self.hooks=self.base/'empty-hooks'; self.hooks.mkdir()
        self.git('init','-q','--template=')
        self.git('config','user.name','DEX fixture')
        self.git('config','user.email','fixture@example.invalid')
        for name, content in {
            'tools/demo/a.js': b'export const a = 1;\n',
            'tools/demo/b.js': b'export const a = 1;\n',
            'tools/demo/tests/a.test.js': b'// test\n',
            'docs/README.md': b'# Docs\n',
            'package.json': b'{}\n',
            'vendor/lib.js': b'// external\n',
            'assets/data.bin': b'\0\xff',
            'space name.py': b'print(1)\n',
            'large.js': b'x'*(1024*1024+1),
            'ignored.txt': b'not ignored until configured\n',
        }.items(): self.write(name,content)
        self.git('add','.')
        self.git('commit','-qm','fixture')
        self.write('untracked.py',b'not part of snapshot')

    def git(self,*args):
        env={k:v for k,v in os.environ.items() if not k.upper().startswith('GIT_')}
        env.update(GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(['git','-C',str(self.root),'-c','core.hooksPath='+str(self.hooks),'-c','commit.gpgsign=false','-c','core.autocrlf=false',*args],env=env)

    def head(self):return self.git('rev-parse','--verify','HEAD^{commit}').decode('ascii').strip()

    def write(self,name,content):
        p=self.root/name; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(content)

    def scan(self, name='result'):
        with contextlib.redirect_stdout(io.StringIO()):
            return inventory(self.root,'HEAD',self.base/name)
    def test_admission_refuses_review_contradicting_deterministic_evidence(self):
        self.check_exact_independent_denominators(deterministic=True)
    def test_reviewed_cohort_admits_only_exact_independent_denominators(self):
        self.check_exact_independent_denominators()

    def check_exact_independent_denominators(self, *, deterministic=False):
        from cell_review import canonical, sha
        from cohort_admission import inspect, replay, write_result
        from cohort_packet import ROLE_PLAN, POLICY, PURPOSES, RELEASE_MANIFEST, prepare, verified_packet, change_report
        from cohort_populations import POLICY as POPULATION_POLICY, SEMANTIC, DOC_POLICY, FRAGMENT_POLICY, DOC_LINKS
        from ledger import seed
        from scorecard import SIZE_POLICY, run
        from snapshot import snapshot
        source = Path(__file__).resolve().parents[2]
        for name in (*POLICY,POPULATION_POLICY,SIZE_POLICY,DOC_POLICY,FRAGMENT_POLICY,'tools/dex/invalidation.py'):
            self.write(name,(source/name).read_bytes())
        manifest = {'schema':'eveos.qualification-manifest.v3','gates':[{'id':'fixture-check'}]}
        self.write(RELEASE_MANIFEST,canonical(manifest))
        if deterministic:
            self.write('tools/dex/snapshot.py',(source/'tools/dex/snapshot.py').read_bytes())
            self.write('docs/README.md',b'# Docs\n\n[Missing fixture target](missing.md)\n')
        self.git('add','tools','docs/README.md')
        self.git('commit','-qm','Example cohort policy and gate')
        commit,tree,entries=snapshot(self.root)
        active = {e.path:str(uuid.uuid4()) for e in entries}
        ledger = seed(commit,tree,entries,active)
        ledger_path,plan_path = self.base/'ledger.json',self.base/'plan.json'
        ledger_path.write_bytes(canonical(ledger))
        cell = 'docs/README.md'
        clauses = {kind:dict(applicability='eligible',method=SEMANTIC,evidence=[cell],
            denominator='Synthetic complete contract under test.',counterevidence='Synthetic negative controls evaluated.',
            subjects={'fixture-subject':dict(path=cell,contract=f'Synthetic {kind} subject backed by a fixture.')},
            observations={'fixture-subject':dict(result='PASS',reason='Synthetic fixture witness.')})
            for kind in PURPOSES}
        clauses['dead-code'] = dict(applicability='not-applicable',evidence=[cell],
            denominator='Fixture has a documentation role.',counterevidence='Synthetic negative controls evaluated.',
            reason='documentation-excluded-from-executable-scope')
        if deterministic:
            del clauses['documentation-vitality']['subjects'],clauses['documentation-vitality']['observations']
            clauses['documentation-vitality']['method']=DOC_LINKS
        plan=dict(schema=ROLE_PLAN,cohort='cohort-test',producer='fixture-producer',
                  cells=[dict(path=cell,role='Synthetic example program.',criticality='normal',clauses=clauses)])
        plan_path.write_bytes(canonical(plan))
        scope_dir, review_dir, release = self.base/'packet', self.base/'review', self.base/'release.json'
        release.write_bytes(canonical(dict(schema='eveos.timed-qualification.v3',profile='release',
            status='PASS',releaseEligible=True,reusedChecks=0,skippedChecks=[],expectedGates=1,executedChecks=1,
            observedGates=1,qualificationScope='full-release',dependencyClosureComplete=True,inputSourceStable=True,
            coverageManifestIdentity=sha(canonical(manifest).rstrip(b'\n')),
            inputSourceMaterial=dict(head=commit,tree=tree,status=[],workingChanges={}),
            gates=[dict(gate='fixture-check',status='PASS',execution='executed',exitCode=0,dependencies=[])])))
        packet=prepare(self.root,commit,ledger_path,plan_path,scope_dir,release)
        self.assertEqual(packet['readyForReviewCells'],int(not deterministic))
        if deterministic:
            native=packet['cells'][0]['clauses']['documentation-vitality']['observations']
            self.assertEqual([unit['result'] for unit in native.values()],['FAIL'])
        packet_pin=sha((scope_dir/'packet.json').read_bytes())
        with self.assertRaisesRegex(ValueError,'Pinned artifact hash mismatch'):
            verified_packet(self.root,commit,ledger_path,scope_dir,'0'*64)
        packet,scope=verified_packet(self.root,commit,ledger_path,scope_dir,packet_pin)
        self.assertEqual(len(inspect(packet,scope,packet_pin)['cells'][0]['decisions']),10)
        if not deterministic:
            from cell_registry import build
            from registry import connect_readonly
            registry=self.base/'cell-registry.sqlite3'
            ledger_pin=sha(ledger_path.read_bytes())
            report=build(self.root,commit,ledger_path,ledger_pin,registry,cohorts=[(scope_dir,packet_pin)])
            self.assertEqual(report['producerClauses'],{'READY_FOR_REVIEW':10})
            self.assertEqual(report['independentlyAdmittedCells'],0)
            self.assertEqual(query(registry,active[cell],1)[0]['id'],active[cell])
            with contextlib.closing(connect_readonly(registry)) as conn:
                self.assertEqual(conn.execute('SELECT count(*) FROM assessment_queue').fetchone()[0],10)
            duplicate=self.base/'duplicate.sqlite3'
            with self.assertRaisesRegex(ValueError,'Duplicate cell'):
                build(self.root,commit,ledger_path,ledger_pin,duplicate,cohorts=[(scope_dir,packet_pin)]*2)
            self.assertFalse(duplicate.exists())
        from test_cell_review import exact_admission_review
        review,approvals,exercise=exact_admission_review(self,scope,packet,review_dir,ledger_path,scope_dir,packet_pin)
        authority_file=self.base/'authority.json'
        if deterministic:
            finding=next(row for row in approvals if row['kind']=='documentation-vitality')
            finding.update(findingDisposition='RESOLVED_ACCEPTABLE',findingResolution='Synthetic reviewer claims the exact finding was resolved.')
            with self.assertRaisesRegex(ValueError,'Independent claim contradicts native deterministic evidence'):
                exercise(review,'fixture-admitter')
            return
        result=exercise(review,'fixture-admitter')
        self.assertEqual((result['independentlyQualifiedCells'],result['independentlyQualifiedClauses'],result['genesis']),(1,10,'HELD'))
        receipt = self.base/'admission.json'
        content = canonical(result)
        write_result(receipt,content)
        write_result(receipt,content)
        with self.assertRaisesRegex(ValueError,'Existing cohort record differs'):
            write_result(receipt,canonical(dict(result,tree='0'*40)))
        self.assertEqual(replay(self.root,commit,ledger_path,scope_dir,packet_pin,review_dir,sha(canonical(review)),
                                authority_file,sha(authority_file.read_bytes()),receipt,sha(content)),result)
        binding = (scope_dir,packet_pin,review_dir,sha(canonical(review)),authority_file,
                   sha(authority_file.read_bytes()),receipt,sha(content))
        with self.assertRaisesRegex(ValueError,'externally pinned signed registry'):
            run(self.root,commit,ledger_path,self.base/'unregistered-scorecard',admission_bindings=[binding])
        from test_admission_registry import signed_registry_fixture
        signed=self.base.resolve()/'signed-fixture'
        signed.mkdir()
        exported,trust=signed_registry_fixture(signed,result,dict(producer=(scope_dir/'packet.json').read_bytes(),
            reviewer=(review_dir/'review.json').read_bytes(),admitter=authority_file.read_bytes()))
        registered=signed/'registered.json'
        registered.write_bytes(canonical(exported))
        signed_binding=(*binding[:6],registered,sha(registered.read_bytes()))
        with self.assertRaisesRegex(ValueError,'externally pinned head differs'):
            run(self.root,commit,ledger_path,self.base/'stale-scorecard',admission_bindings=[signed_binding],
                admission_trust=(*trust[:-1],'0'*64))
        with self.assertRaisesRegex(ValueError,'signed registry export'):
            run(self.root,commit,ledger_path,self.base/'unsigned-scorecard',admission_bindings=[binding],admission_trust=trust)
        report = run(self.root,commit,ledger_path,self.base/'admission-scorecard',admission_bindings=[signed_binding],
                     admission_trust=trust)
        self.assertEqual((report['completeCells'],report['completeWholeClauses']),(1,10))
        coverage=report['signedAdmissionCoverage']
        self.assertEqual((coverage['signedCells'],coverage['missingSignedCells']),(1,report['activeCells']-1))
        self.assertFalse(coverage['complete'])
        self.assertEqual(report['clauses']['dead-code']['independentlyAdmittedWholeClauses'],1)
        proposal=self.base/'scope-proposal.json'
        proposal.write_bytes(canonical(dict(scope,schema='eveos.dex.review-scope-proposal.v1')))
        assessment=run(self.root,commit,ledger_path,self.base/'reviewed-scorecard',proposal_path=proposal,
                       review_binding=(review_dir,sha(canonical(review)),authority_file,sha(authority_file.read_bytes())),
                       cohort_bindings=[(scope_dir,packet_pin)])
        self.assertEqual(assessment['producerCohorts']['cellsReadyForReview'],1)
        self.assertEqual(assessment['clauses']['documentation-vitality']['independentlyReviewedScopes'],1)
        self.assertEqual(assessment['clauses']['test-vitality']['proposedScopes'],1)
        self.assertEqual(assessment['completeCells'],0)
        with self.assertRaisesRegex(ValueError,'more than one admitted cohort'):
            run(self.root,commit,ledger_path,self.base/'duplicate-scorecard',admission_bindings=[signed_binding,signed_binding],
                admission_trust=trust)
        with self.assertRaisesRegex(ValueError,'Pinned artifact hash mismatch'):
            replay(self.root,commit,ledger_path,scope_dir,packet_pin,review_dir,sha(canonical(review)),
                   authority_file,sha(authority_file.read_bytes()),receipt,'0'*64)
        with self.assertRaisesRegex(ValueError,'Three distinct'):
            exercise(review,'fixture-REVIEWER')
        with self.assertRaisesRegex(ValueError,'denominator approval'):
            exercise(dict(review,denominatorApprovals=approvals[:-1]),'fixture-admitter')
        missing_closure = next(index for index,row in enumerate(approvals) if row['kind']!='dead-code')
        revised = [dict(row,closureEvidence=[]) if index==missing_closure else row for index,row in enumerate(approvals)]
        with self.assertRaisesRegex(ValueError,'needs exact evidence beyond'):
            exercise(dict(review,denominatorApprovals=revised),'fixture-admitter')
        changed=dict(approvals[0],openObjections=['unverified consumer'])
        with self.assertRaisesRegex(ValueError,'objections'):
            exercise(dict(review,denominatorApprovals=[changed,*approvals[1:]]),'fixture-admitter')
        finding=clauses['test-vitality']
        finding['observations']['fixture-subject']=dict(result='FAIL',reason='Synthetic known test deficiency.')
        plan_path.write_bytes(canonical(plan))
        found=prepare(self.root,commit,ledger_path,plan_path,self.base/'finding-packet',release)
        self.assertEqual(found['cellsWithCompleteProducerAssessments'],1)
        self.assertEqual(found['readyForReviewCells'],0)
        finding_path=self.base/'finding-packet'
        with self.assertRaisesRegex(ValueError,'findings must be resolved'):
            exercise(review,'fixture-admitter',(finding_path,sha((finding_path/'packet.json').read_bytes())))
        self.write('ignored.txt',b'An unrelated doc change.')
        self.git('add','ignored.txt')
        self.git('commit','-qm','Unrelated source edit')
        result=change_report(self.root,'HEAD',packet,scope)
        self.assertEqual((result['gitEvidenceReused'],result['assessmentsReused']),(10,0))
        self.write(cell,b'# Changed documentation')
        self.git('add',cell)
        self.git('commit','-qm','Changed reviewed source')
        result=change_report(self.root,'HEAD',packet,scope)
        self.assertEqual((result['gitEvidenceReused'],result['assessmentsReused']),(0,0))
    def test_complete_snapshot(self):
        r=self.scan(); self.assertEqual(r['inventoryCount'],10); self.assertTrue(r['inventoryComplete'])
        self.assertEqual(r['commit'],self.git('rev-parse','HEAD').decode().strip())
        self.assertEqual(r['qualification'],'NOT_QUALIFIED'); self.assertIsNone(r['healthScore'])
    def test_classification_and_query(self):
        self.scan(); db=self.base/'result/registry.sqlite3'
        self.assertEqual(query(db,'space name',10)[0]['category'],'source-candidate')
        self.assertEqual(query(db,'vendor',10)[0]['category'],'excluded-scope')
        self.assertEqual(query(db,'a.test.js',10)[0]['category'],'test-candidate')
        self.assertEqual(query(db,'large.js',10)[0]['placement'],'external-proposal')
        self.assertEqual(query(db,'%',10),[])
        self.assertEqual(query(db,'untracked',10),[])
    def test_duplicate_blobs_not_duplicate_ids(self):
        r=self.scan(); self.assertEqual(len(r['exactSourceBlobDuplicateCandidates']),1)
        self.assertEqual(r['exactSourceBlobDuplicateCandidates'][0]['members'],2)
        rows=query(self.base/'result/registry.sqlite3','tools/demo',10)
        self.assertEqual(len({x['id'] for x in rows}),len(rows))
    def test_reproducible_proposals_and_dirty_isolation(self):
        self.scan(); self.write('tools/demo/a.js',b'changed worktree\n'); self.scan('again')
        self.assertEqual(query(self.base/'result/registry.sqlite3','',100),query(self.base/'again/registry.sqlite3','',100))

    def test_inline_observed_and_duplicate_rejected(self):
        uid=str(uuid.uuid4()); marker=f'// @dex-id: {uid}\n'.encode()
        self.write('tools/demo/a.js',marker); self.git('add','tools/demo/a.js'); self.git('commit','-qm','one marker')
        self.scan(); row=query(self.base/'result/registry.sqlite3',uid,10)[0]
        self.assertEqual(row['identity_state'],'observed-unqualified')
        self.write('tools/demo/b.js',marker); self.git('add','tools/demo/b.js'); self.git('commit','-qm','duplicate marker')
        with self.assertRaisesRegex(ValueError,'Duplicate identity'): self.scan('duplicate')
        self.assertFalse((self.base/'duplicate').exists())

    def test_bad_marker_rejected(self):
        self.write('tools/demo/a.js',b'// @dex-id: garbage\n')
        self.git('add','tools/demo/a.js'); self.git('commit','-qm','bad marker')
        with self.assertRaisesRegex(ValueError,'Malformed identity'): self.scan()

    def test_identity_marker_comment_and_prefix_contract(self):
        from identity import MARKER_PREFIX_LINES, identity
        from snapshot import Entry
        marker = str(uuid.uuid4())
        def parse(path, lines):
            return identity(Entry(path,'100644','blob','0'*40,None),'test',lines,'inline-candidate')
        self.assertEqual(parse('owner.py',['"""',f'# @dex-id: {marker}','"""'])[1],'genesis-proposed')
        self.assertEqual(parse('owner.py',[f'# @dex-id: {marker}','value = """unfinished'])[0],marker)
        self.assertEqual(parse('owner.js',['']*(MARKER_PREFIX_LINES-1)+[f'/* @dex-id: {marker} */'])[0],marker)
        self.assertEqual(parse('owner.js',['']*MARKER_PREFIX_LINES+[f'// @dex-id: {marker}'])[1],'genesis-proposed')
        self.assertEqual(parse('owner.js',['const s = '+chr(96),f'// @dex-id: {marker}',chr(96)+';'])[1],'genesis-proposed')
        self.assertEqual(parse('owner.js',['/* License',f'// @dex-id: {marker}','*/'])[1],'genesis-proposed')
        self.assertEqual(parse('owner.mjs',['#!/usr/bin/env node','// License',f'// @dex-id: {marker}'])[0],marker)
        self.assertEqual(parse('owner.rs',[f'// @dex-id: {marker}'])[1],'genesis-proposed')
        self.assertEqual(parse('owner.bat',[f'rEm @dex-id: {marker}']),(marker,'observed-unqualified'))
        self.assertEqual(parse('owner.ps1',['<#',f'# @dex-id: {uuid.uuid4()}','#>',
                                          f'# @dex-id: {marker}']),(marker,'observed-unqualified'))
        for invalid in (f'/* @dex-id: {marker}',f'/* @dex-id: {marker} -->',f'// @dex-id: {marker} */'):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError,'Malformed identity marker'):
                parse('owner.js',[invalid])

    def test_identity_marker_collisions_invalid_values_and_header_boundaries(self):
        from identity import identity
        from snapshot import Entry
        marker=str(uuid.uuid4())
        def inspect(lines):
            return identity(Entry('module.js','100644','blob','0'*40,None),
                            'test',lines,'inline-candidate')
        for lines in (['/* license','*/ const value = 1;',f'// @dex-id: {marker}'],
                      ['/* license */ const value = 1;',f'// @dex-id: {marker}']):
            self.assertEqual(inspect(lines)[1],'genesis-proposed')
        with self.assertRaisesRegex(ValueError,'Multiple identity markers'):
            inspect([f'// @dex-id: {marker}',f'// @dex-id: {marker}'])
        for marker_value in ('deadbeef','00000000-0000-0000-0000-000000000000',marker.replace('-','')):
            with self.subTest(marker_value=marker_value), self.assertRaisesRegex(ValueError,'Invalid canonical identity'):
                inspect([f'// @dex-id: {marker_value}'])

    def test_no_overwrite(self):
        self.scan()
        before=(self.base/'result/summary.json').read_bytes()
        with self.assertRaises(FileExistsError): self.scan()
        self.assertEqual(before,(self.base/'result/summary.json').read_bytes())

    def test_gitlinks_and_symlinks(self):
        commit=self.git('rev-parse','HEAD').decode().strip()
        self.git('update-index','--add','--cacheinfo',f'160000,{commit},submodule')
        self.write('outside-target',b'outside/path')
        oid=self.git('hash-object','-w','outside-target').decode().strip()
        self.git('update-index','--add','--cacheinfo',f'120000,{oid},link')
        self.git('commit','-qm','gitlink and symlink')
        r=self.scan(); self.assertEqual(r['inventoryCount'],12)
        self.assertEqual(r['categories']['gitlink'],1); self.assertEqual(r['categories']['symlink'],1)

    def test_documentation_destination_scope_is_exact_and_skips_examples(self):
        from documentation_observations import observations
        from snapshot import snapshot
        self.write('docs/check.md', b'''[positive](../tools/demo/a.js)
[broken](missing.md)
~~~
[ignored](example.md)
~~~
    [indented](sample.md)
<!-- [comment](example.md) -->
[anchor](missing.md#heading)
~~~html
<!--
[fenced](example.md)
~~~
[after fence](../tools/demo/a.js)
<!--
~~~
[comment fence](example.md)
-->
[after comment](../tools/demo/a.js)
[root relative](/tools/demo/a.js)
[extensionless](target)
[remote](https://example.invalid/file.md)
[encoded](space%20name.md)
[heading](../tools/demo/a.js#heading)
[reference][elsewhere]

[elsewhere]: ../tools/demo/a.js "Maintainer reference"
[collapsed]: ../tools/demo/b.js (Compatibility)

[COLLAPSED][]
[ambiguous][duplicate]
[interrupted][unrecognized]
A paragraph before an apparent definition
[unrecognized]: ../tools/demo/a.js

[duplicate]: https://example.invalid/external.js
[duplicate]: ../tools/demo/a.js
''')
        self.git('add','docs/check.md')
        self.git('commit','-qm','Documentation destination controls')
        _,_,entries = snapshot(self.root)
        self.write('docs/missing.md',b'Untracked file must not satisfy the Git destination\n')
        per_document,counts = observations(self.root,entries)
        self.assertEqual((counts['eligibleLinks'],counts['passedLinks'],counts['failedLinks']),(10,7,3))
        links = per_document['docs/check.md']['links']
        self.assertEqual([(row['line'],row['destination'],row['result']) for row in links],
                         [(1,'tools/demo/a.js','PASS'),(2,'docs/missing.md','FAIL'),(8,'docs/missing.md','FAIL'),
                          (13,'tools/demo/a.js','PASS'),(18,'tools/demo/a.js','PASS'),(19,'tools/demo/a.js','PASS'),
                          (22,'docs/space name.md','FAIL'),(23,'tools/demo/a.js','PASS'),
                          (24,'tools/demo/a.js','PASS'),(29,'tools/demo/b.js','PASS')])
        self.assertEqual([link['fragmentStatus'] for link in links if 'fragment' in link],['UNASSESSED','UNASSESSED'])

    def test_documentation_reports_over_budget_blobs_and_ignores_out_of_tree_paths(self):
        from documentation_observations import CAP, observations
        from snapshot import snapshot
        self.write('docs/large.md',b'x'*(CAP+1))
        self.write('docs/Document appendix.md',b'# Appendix\n')
        self.write('docs/links.md',b'[outside](../../outside.md)\n[inside](README.md)\n'
                   b'[appendix](<Document appendix.md>)\n[missing](<Missing appendix.md>)\n'
                   b'<div>[example](<Ignored appendix.md>)</div>\n\n'
                   b'![image](<Ignored image.png>)\n[quoted](<Document appendix.md> "title")\n'
                   b'[missing from root](</Ignored appendix.md>)\n\x60[example](<Ignored appendix.md>)\x60\n'
                   b'<PRE data-demo>\n[raw example](never.md)\n\n~~~\n[also raw](other.md)\n'
                   b'</pre>[still raw](also.md)\n[after raw](README.md)\n'
                   b'<textarea>[ignored](raw.md)</textarea>\n')
        self.git('add','docs')
        self.git('commit','-qm','Markdown population boundaries')
        _,_,entries=snapshot(self.root)
        report,counts=observations(self.root,entries,{'docs/large.md','docs/links.md'})
        self.assertEqual(counts['unresolvedDocuments'],1)
        self.assertNotIn('docs/large.md',report)
        self.assertEqual([(link['destination'],link['result']) for link in report['docs/links.md']['links']],
                         [('docs/README.md','PASS'),('docs/Document appendix.md','PASS'),('docs/Missing appendix.md','FAIL'),
                          ('docs/Document appendix.md','PASS'),('Ignored appendix.md','FAIL'),('docs/README.md','PASS')])

    def test_native_file_use_does_not_activate_held_dead_code(self):
        from unittest.mock import patch
        from cohort_populations import EXECUTED_FILE, Populations, UNESTABLISHED
        from types import SimpleNamespace
        hold=dict(applicability='undetermined',method=UNESTABLISHED)
        plan=[dict(path='a.py',clauses={'dead-code':hold,'dead-file':{'method':EXECUTED_FILE}})]
        with patch('cohort_populations.measure_review_scopes',return_value={'one':{}}) as measure:
            pops=Populations(None,[],{}, {},{'a.py':{'id':'one'}},plan,None,source=SimpleNamespace(verify_policy=lambda _:None),file_uses={'a.py'})
            self.assertEqual(measure.call_args.args[3]['scopes'],[{'id':'one','basis':True}])
            self.assertIn('populationHold',pops.build('a.py','one','dead-code',hold,()))
            self.assertEqual(pops.build('a.py','one','dead-file',plan[0]['clauses']['dead-file'],())['unit'],EXECUTED_FILE)
    def test_scorecard_counts_exact_policy_evidence_but_leaves_admission_held(self):
        import json
        from cell_review import canonical
        from ledger import seed, transition
        from scorecard import SIZE_POLICY, run
        from snapshot import snapshot

        policy = Path(__file__).resolve().parents[2]/SIZE_POLICY
        self.write(SIZE_POLICY,policy.read_bytes())
        self.write('package.json',b'{"scripts":{"run-demo":"node tools/demo/a.js"}}\n')
        self.write('docs/README.md',b'# Usage\n\n[Jump](#usage)\n')
        self.git('add',SIZE_POLICY,'package.json','docs/README.md')
        self.git('commit','-qm','Fixture size policy and command role')
        commit,tree,entries = snapshot(self.root)
        prior = seed(commit,tree,entries,{entry.path:str(uuid.uuid4()) for entry in entries})
        prior_path = self.base/'prior.json'
        prior_path.write_bytes(canonical(prior))
        self.write('tools/demo/a.js',b'// line\r\n'*451)
        self.git('add','tools/demo/a.js')
        self.git('commit','-qm','Fixture line-limit finding')
        commit,tree,entries = snapshot(self.root)
        ledger,_ = transition(prior,commit,tree,entries)
        ledger_path, result = self.base/'ledger.json', self.base/'card'
        ledger_path.write_bytes(canonical(ledger))
        self.write('tools/demo/a.js',b'// dirty file must not influence the scorecard\n')

        report = run(self.root,'HEAD',ledger_path,result,prior_path=prior_path)
        self.assertEqual(report['clauses']['structural-hygiene']['policyFail'],1)
        self.assertEqual(report['registeredTargetCells'],1)
        self.assertEqual(report['clauses']['structural-hygiene']['independentlyReviewedScopes'],0)
        self.assertEqual((report['completeWholeClauses'],report['completeCells']),(0,0))
        rows = [json.loads(line) for line in (result/'cell-scorecard.jsonl').read_bytes().splitlines()]
        row = next(record for record in rows if record['path']=='tools/demo/a.js')
        self.assertEqual(row['historicalEvidence'],'STALE_SNAPSHOT_BOUND')
        self.assertTrue(row['revisionChanged'])
        self.assertEqual(row['clauses']['structural-hygiene']['reproducibleObservation']['lines'],451)
        self.assertEqual(row['clauses']['structural-hygiene']['wholeClause'],'UNKNOWN')
        roles = json.loads((result/'registered-roles.json').read_bytes())
        self.assertEqual(roles[0]['targetRevision'],row['revision'])
        self.assertEqual(row['clauses']['dead-file']['registeredCommandRoles'],[roles[0]['fingerprint']])
        self.assertEqual(row['clauses']['dead-file']['wholeClause'],'UNKNOWN')
        documentation=next(record for record in rows if record['path']=='docs/README.md')
        self.assertEqual(documentation['clauses']['documentation-vitality']['reproducibleObservation']['fragments'],
                         {'PASS':1})


if __name__=='__main__': unittest.main(verbosity=2)
