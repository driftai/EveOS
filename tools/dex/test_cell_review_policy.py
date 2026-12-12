"""Negative controls for review eligibility and population-wide bounds."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import uuid

from cell_review import CLAUSES, canonical, sha
from cell_review_policy import AUTHORITY, SCHEMA, SCOPE, WITNESS, assess, load_review
from ledger import seed
from snapshot import Entry


class PinnedReviewContract(unittest.TestCase):
    def setUp(self):
        self.entries = [Entry('a.js','100644','blob','1'*40,1),
                        Entry('notes.md','100644','blob','2'*40,9)]
        ids = {entry.path:str(uuid.uuid4()) for entry in self.entries}
        self.ledger = seed('a'*40,'b'*40,self.entries,ids)
        binding = dict(commit='a'*40,tree='b'*40,ledgerSha256='3'*64)
        self.scope = dict(schema=SCOPE,scopes=[],**binding)
        self.review = dict(schema=SCHEMA,**binding,producer='producer',reviewer='reviewer',
                           cells=[dict(id=ids['a.js'],criticality='high',clauses=[])])
        self.witnesses = {}
        for kind in sorted(CLAUSES):
            self.observe(self.entries[0],kind,['PASS']*17+['FAIL']*3)

    def test_historical_evaluator_refuses_substituted_git_source(self):
        import io
        import tarfile
        from unittest import mock
        from cohort_admission import verify_historical_cohort
        from test_dex import GenesisContract
        from snapshot import snapshot

        fixture=GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.git('config','core.autocrlf','false')
        fixture_evaluator='tools/fixtures/storage/eveos_storage_fixture_inputs.py'
        unrelated='tools/fixtures/storage/unrelated_evaluator.py'
        verifier=(b'from pathlib import Path\nimport sys\n'
                  + f"assert Path({fixture_evaluator!r}).is_file() and not Path({unrelated!r}).exists()\n".encode()
                  + b'out=Path(sys.argv[sys.argv.index("--out")+1])\n'
                  b'packet=Path(sys.argv[sys.argv.index("--packet")+1])\n'
                  b'out.write_bytes((packet/"packet.json").read_bytes())\n')
        sources={'tools/dex/dex.py':verifier,'tools/dex/support.py':b'approved = True\n',
                 'tools/smoke/first_party_file_size_smoke.js':b'// tracked size policy\n',
                 fixture_evaluator:b'# Exact fixture owner\n',unrelated:b'# Must stay out of historical export\n'}
        for path,content in sources.items():
            fixture.write(path,content)
        fixture.git('add','--',*sources)
        fixture.git('commit','-qm','Pin historical evaluator and its supporting source')
        commit,tree,entries=snapshot(fixture.root)
        archive=io.BytesIO()
        with tarfile.open(fileobj=archive,mode='w') as handle:
            for path,content in sources.items():
                if path==unrelated: continue
                if path.endswith('/support.py'):
                    content=b'approved = False\n'
                member=tarfile.TarInfo(path)
                member.size=len(content)
                handle.addfile(member,io.BytesIO(content))
        packet=fixture.base/'historical-packet'
        packet.mkdir()
        scope=canonical(dict(scopes=[dict(dependencies={fixture_evaluator:'pinned',unrelated:'pinned'})]))
        (packet/'scope.json').write_bytes(scope)
        raw=canonical(dict(commit=commit,tree=tree,scopeSha256=sha(scope),executionReceipts=[]))
        (packet/'packet.json').write_bytes(raw)
        with mock.patch('cohort_admission.git',return_value=archive.getvalue()):
            with self.assertRaisesRegex(ValueError,'does not match Git: tools/dex/support.py'):
                verify_historical_cohort(fixture.root,commit,fixture.base/'ledger.json',packet,sha(raw),
                                         flow_parser=None,scratch_parent=fixture.base)
        self.assertFalse(list(fixture.base.glob('.dex-historical-*')))
        result,scope_result,execution,dependencies=verify_historical_cohort(
            fixture.root,commit,fixture.base/'ledger.json',packet,sha(raw),flow_parser=None,scratch_parent=fixture.base)
        self.assertEqual(canonical(result),raw)
        self.assertEqual(canonical(scope_result),scope)
        self.assertFalse(execution)
        objects={entry.path:entry.oid for entry in entries}
        self.assertEqual([(w['role'],w['path'],w['revision'],w['state']) for w in dependencies],
            [(role,path,objects[path],'HISTORICAL_REPRODUCIBILITY_DEPENDENCY') for role,path in (
                ('invoked-entrypoint','tools/dex/dex.py'),
                ('verified-archive-support','tools/smoke/first_party_file_size_smoke.js'),('verified-fixture-evaluator',fixture_evaluator))])
        self.assertFalse(list(fixture.base.glob('.dex-historical-*')))

    def test_structural_contracts_keep_native_size_and_semantic_evidence_separate(self):
        from cohort_packet import bind_population
        from cohort_populations import STRUCTURAL_CONTRACTS, Populations
        from scorecard import SIZE_POLICY

        evaluator = Populations.__new__(Populations)
        owner = 'tools/dex/ledger.py'
        evaluator.exact = {owner:dict(mode='100644',oid='a'*40)}
        size = dict(units=['first-party-size'], measurement=dict(result='FAIL',lines=451),
                    dependencies=(SIZE_POLICY,),observations={'first-party-size':dict(result='FAIL',reason='Physical line limit.')})
        evaluator.structural = lambda path:size
        criteria = ('size-policy','responsibility')
        subjects = {'owner-boundary':dict(path=owner,contract='Explicit identity owner boundary.')}
        proposed=dict(method=STRUCTURAL_CONTRACTS,applicability='eligible',subjects=subjects)
        population=evaluator.build(owner,'cell','structural-hygiene',proposed,criteria)
        self.assertEqual(population['unit'],STRUCTURAL_CONTRACTS)
        self.assertEqual(set(population['dependencies']),{SIZE_POLICY,owner})
        result=bind_population(proposed,population)['observations']
        self.assertEqual({k:v['result'] for k,v in result.items()},{'first-party-size':'FAIL','owner-boundary':'UNKNOWN'})
        with self.assertRaisesRegex(ValueError,'native evaluator'):
            bind_population(dict(proposed,observations={'first-party-size':dict(result='PASS')}),population)
        with self.assertRaisesRegex(ValueError,'contradicts native deterministic evidence'):
            bind_population(dict(proposed,observations={'first-party-size':dict(result='PASS')}),dict(population,nativeOnly=[]))
        with self.assertRaisesRegex(ValueError,'shadows'):
            evaluator.structural_contracts(owner,{'first-party-size':subjects['owner-boundary']},criteria)
        evaluator.structural = lambda path:evaluator.held('first-party-physical-line-limit','No exact size')
        self.assertIn('populationHold',evaluator.build(owner,'cell','structural-hygiene',proposed,criteria))

    def observe(self, entry, kind, results, reason=None):
        cid = next(r['id'] for r in self.ledger['records'] if r['path']==entry.path)
        key = 'observations.json',cid,kind
        units = {f'u{i}':status for i,status in enumerate(results)}
        row = dict(id=cid,kind=kind,units=list(units),unit='cases',
                   analyzer='notes.md',applicability='eligible' if results else 'not-applicable',
                   dependencies={e.path:dict(mode=e.mode,oid=e.oid) for e in self.entries})
        if reason:
            row['reason'] = reason
        observation = dict(id=cid,kind=kind,scopeFingerprint=sha(canonical(row)),
                           results=units,disqualifying={},reason=reason)
        self.scope['scopes'].append(row)
        self.witnesses[key] = observation
        cell = next((r for r in self.review['cells'] if r['id']==cid),None)
        if cell is None:
            cell = dict(id=cid,criticality='normal',clauses=[])
            self.review['cells'].append(cell)
        cell['clauses'].append(dict(kind=kind,witness=key[0],claimSha256=sha(canonical(observation))))
        return row, observation, cell['clauses'][-1]

    def assess(self):
        return assess(self.entries,self.ledger,self.scope,self.review,self.witnesses)

    def test_maintainable_scope_and_population_bounds(self):
        rows, report = self.assess()
        row = next(row for row in rows if row['path']=='a.js')
        self.assertEqual(row['admission'],'HELD')
        self.assertEqual(row['scopeDisposition'],'REVIEWED_SCOPE_ELIGIBLE')
        self.assertIn('CLAUSE_DENOMINATOR_UNVERIFIED',row['holds'])
        self.assertEqual(report['wholeClauseBounds']['dead-code'],[0,100])
        self.assertEqual(row['clauses']['dead-code']['disposition'],'MAINTAINABLE')
        self.assertEqual(row['clauses']['dup-code']['range'],[15,15])
        summary = next(r for r in report['aggregates'] if r['kind']=='dead-code')
        self.assertEqual(summary['equalCellBounds'],[42.5,92.5])
        self.assertEqual(summary['sizeWeightedBounds'],[8.5,98.5])
        self.assertEqual(summary['applicabilityUnknownCells'],1)
        self.assertEqual(report['heldCells'],2)

    def test_denominator_declaration_stays_separate_from_admission(self):
        scope=next(row for row in self.scope['scopes'] if row['kind']=='structural-hygiene')
        approval=dict(id=scope['id'],kind=scope['kind'],scopeFingerprint=sha(canonical(scope)),
            disposition='WHOLE_CLAUSE_DENOMINATOR',openObjections=[],
            closureRationale='The reviewer explicitly established the fixture population bounds.',
            closureEvidence=['a.js'])
        self.review['denominatorApprovals']=[approval]
        rows,_=self.assess()
        cell=next(row for row in rows if row['id']==scope['id'])
        evidence=cell['clauses'][scope['kind']]['reviewedDenominator']
        self.assertEqual((evidence['state'],cell['admission']),('EXACT_REVIEW_DECLARATION','HELD'))
        self.assertFalse(evidence['wholeQualificationCarried'])
        self.assertIn('CLAUSE_DENOMINATOR_UNVERIFIED',cell['holds'])
        approval['openObjections']=['Unresolved population']
        with self.assertRaisesRegex(ValueError,'closure or objections'):
            self.assess()

    def test_token_pass_scope_cannot_issue_admission(self):
        for scope in self.scope['scopes']:
            scope['units']=['u0']
            observation=self.witnesses['observations.json',scope['id'],scope['kind']]
            observation['scopeFingerprint']=sha(canonical(scope))
            observation['results']={'u0':'PASS'}
            claim=next(r for r in self.review['cells'][0]['clauses'] if r['kind']==scope['kind'])
            claim['claimSha256']=sha(canonical(observation))
        rows,report=self.assess()
        row=next(r for r in rows if r['path']=='a.js')
        self.assertEqual(row['admission'],'HELD')
        self.assertIn('CLAUSE_DENOMINATOR_UNVERIFIED',row['holds'])
        self.assertEqual(report['wholeClauseBounds']['dead-code'],[0,100])

    def test_source_derived_scope_rejects_cherry_picks_and_contradictions(self):
        scoped = next(row for row in self.scope['scopes'] if row['kind']=='dead-code')
        observation = self.witnesses['observations.json',scoped['id'],'dead-code']
        ref = next(row for row in self.review['cells'][0]['clauses'] if row['kind']=='dead-code')
        units = [dict(ordinal=1,observation='UNRESOLVED'),dict(ordinal=2,observation='DIRECTLY_UNREACHABLE')]
        measurement = dict(state='MEASURED',units=units)
        measured = {scoped['id']:dict(analyzerSha256='4'*64,measurement=measurement)}
        scoped.update(unit='direct-suite-statement-sites',units=['statement-1','statement-2'],
                      basis=dict(kind='direct-suite-statement-sites',analyzerSha256='4'*64,
                                 measurementSha256=sha(canonical(measurement))))
        def check(units, results):
            scoped['units'] = units
            observation.update(scopeFingerprint=sha(canonical(scoped)),results=results)
            ref['claimSha256'] = sha(canonical(observation))
            return assess(self.entries,self.ledger,self.scope,self.review,self.witnesses,measured_scopes=measured)
        rows, report = check(['statement-1','statement-2'],{'statement-1':'PASS','statement-2':'FAIL'})
        self.assertEqual(report['sourceDerivedScopes'],1)
        self.assertEqual(report['wholeClauseBounds']['dead-code'],[0,100])
        self.assertEqual(next(row for row in rows if row['path']=='a.js')['admission'],'HELD')
        with self.assertRaisesRegex(ValueError,'omits, adds or reorders'):
            check(['statement-1'],{'statement-1':'PASS'})
        with self.assertRaisesRegex(ValueError,'contradicts'):
            check(['statement-1','statement-2'],{'statement-1':'PASS','statement-2':'PASS'})
        with self.assertRaisesRegex(ValueError,'scope unavailable'):
            self.assess()

    def test_findings_and_unwitnessed_scopes_hold(self):
        claim = self.review['cells'][0]['clauses'].pop()
        ref = self.review['cells'][0]['clauses'][0]
        observation = self.witnesses[(ref['witness'], self.review['cells'][0]['id'],ref['kind'])]
        observation['disqualifying'] = {'u19':'data-loss'}
        ref['claimSha256'] = sha(canonical(observation))
        rows,report = self.assess()
        reviewed = next(row for row in rows if row['path']=='a.js')
        self.assertEqual(reviewed['holds'],['EVIDENCE_INCOMPLETE','DISQUALIFYING_FINDING','CLAUSE_DENOMINATOR_UNVERIFIED'])
        summary = next(r for r in report['aggregates'] if r['kind']==claim['kind'])
        self.assertEqual(summary['units'][0]['bounds'],[0,100])
        self.assertEqual(summary['units'][0]['eligible'],20)

    def test_claim_digest_scope_and_eligible_units_fail_closed(self):
        row = self.scope['scopes'][0]
        row['dependencies']['a.js']['oid'] = '9'*40
        with self.assertRaisesRegex(ValueError,'dependency evidence'):
            self.assess()
        row['dependencies']['a.js']['oid'] = '1'*40
        ref = self.review['cells'][0]['clauses'][0]
        observation = self.witnesses[(ref['witness'], row['id'],ref['kind'])]
        observation['results']['forged'] = 'PASS'
        with self.assertRaisesRegex(ValueError,'Claim-to-witness'):
            self.assess()
        ref['claimSha256'] = sha(canonical(observation))
        with self.assertRaisesRegex(ValueError,'observed units'):
            self.assess()

    def test_not_applicable_requires_supported_scope_and_observation(self):
        reason = 'documentation-excluded-from-executable-scope'
        scope,observation,ref = self.observe(self.entries[1],'dead-code',[],reason)
        _,report = self.assess()
        summary = next(row for row in report['aggregates'] if row['kind']=='dead-code')
        self.assertEqual(summary['notApplicableCells'],1)
        self.assertEqual(summary['equalCellBounds'],[85,85])
        observation['reason'] = 'missing'
        ref['claimSha256'] = sha(canonical(observation))
        with self.assertRaisesRegex(ValueError,'matching evidence'):
            self.assess()
        scope['reason'] = 'missing'
        with self.assertRaisesRegex(ValueError,'Unsupported not-applicable'):
            self.assess()

    def test_authority_binds_distinct_reviewer_and_every_artifact(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            def write(name,doc):
                raw = canonical(doc)
                (root/name).write_bytes(raw)
                return sha(raw)

            scope_hash = write('scope.json',self.scope)
            witness_hash = write('observations.json',dict(schema=WITNESS,scopeSha256=scope_hash,
                                                        observations=list(self.witnesses.values())))
            self.review.update(scopeSha256=scope_hash,witnesses={'observations.json':witness_hash})
            review_hash = write('review.json',self.review)
            authority = dict(schema=AUTHORITY,reviewSha256=review_hash,**{
                key:self.review[key] for key in ('producer','reviewer','commit','tree','ledgerSha256','scopeSha256')})
            authority_hash = write('authority.json',authority)
            self.assertEqual(load_review(root,review_hash,root/'authority.json',authority_hash)[0],self.scope)
            self.assertNotEqual(authority_hash,write('authority.json',{**authority,'reviewer':'Producer'}))
            with self.assertRaisesRegex(ValueError,'Pinned artifact hash'):
                load_review(root,review_hash,root/'authority.json',authority_hash)
            forged = write('authority.json',{**authority,'reviewer':'Producer'})
            with self.assertRaisesRegex(ValueError,'Self-reviewed'):
                load_review(root,review_hash,root/'authority.json',forged)


class BoundedSensitivityContinuity(unittest.TestCase):
    def test_endpoint_objects_are_not_a_lifecycle_witness(self):
        from qualification_evidence import sensitivity_applicability
        inputs={'test.py','scope.py'}
        evidence=dict(baseLedgerSha256='ledger',targetCommit='after',targetLedgerSha256='target-ledger',
            bindings={'test.py':'test','scope.py':'scope','other.py':'other'},
            targetBindings={'test.py':'test','scope.py':'scope','other.py':'other'},
            events={'other':[dict(kind='revise',path='other.py')]})

        def check(state, history=evidence, changed=()):
            value=sensitivity_applicability('before','after','ledger',inputs,changed,history)
            self.assertEqual(value['state'],state)
            self.assertFalse(value['wholeAssessmentCarried'])
            return value

        check('HISTORY_NOT_SUPPLIED',None)
        check('UNCHANGED_BOUND_PREMISES')
        cycle=[dict(kind='retire'),dict(kind='restore')]
        out=check('BOUND_DEPENDENCY_EVENTS_REQUIRE_REVIEW',dict(evidence,events={'scope':cycle}))
        self.assertEqual([r['dependency'] for r in out['verifiedDependencyEvents']],['scope.py','scope.py'])
        changed_history=dict(evidence,targetBindings={'test.py':'replacement','scope.py':'scope'})
        self.assertEqual(check('DEPENDENCY_IDENTITY_NOT_CONTINUOUS',changed_history)['unmatchedDependencyIdentities'],['test.py'])
        check('STALE_DEPENDENCY_BINDING',evidence,['test.py'])
        with self.assertRaisesRegex(ValueError,'does not bind'):
            check('UNUSED',dict(evidence,targetCommit='unrelated'))

    def test_renaming_contract_under_the_same_unit_cannot_reuse_report(self):
        from qualification_evidence import (SENSITIVITY_PIN,SENSITIVITY_SOURCE,SENSITIVITY_SUBJECT,
            SENSITIVITY_SUBJECT_CONTRACT,verify_producer_sensitivity)
        raw=b'{}'
        clause=dict(observations={SENSITIVITY_SUBJECT:dict(result='PASS')},
                    subjects={SENSITIVITY_SUBJECT:dict(SENSITIVITY_SUBJECT_CONTRACT,contract='Qualifies all counting behaviors.')})
        packet={SENSITIVITY_PIN:sha(raw),'cells':[dict(path=SENSITIVITY_SOURCE,clauses={'test-vitality':clause})]}
        with self.assertRaisesRegex(ValueError,'declared assessment subject'):
            verify_producer_sensitivity(Path.cwd(),packet,{},'unused',report_bytes=raw)

    def test_native_linear_replay_distinguishes_unrelated_change_from_same_byte_restoration(self):
        from cohort_admission import compare_history
        from ledger_genesis import advance_draft
        from qualification_evidence import sensitivity_applicability
        from snapshot import snapshot
        from test_dex import GenesisContract

        f=GenesisContract()
        self.addCleanup(f.doCleanups)
        f.setUp()
        commit,tree,entries=snapshot(f.root)
        dependency='tools/demo/a.js'
        ids={e.path:str(uuid.uuid4()) for e in entries}
        original=f.base/'original.json'
        original.write_bytes(canonical(seed(commit,tree,entries,ids)))
        original_pin=sha(original.read_bytes())
        steps=[]

        def advance(label, previous, restores=()):
            f.git('commit','-qm',label)
            out=f.base/label
            advance_draft(f.root,previous,sha(previous.read_bytes()),'HEAD',out,restorations=restores)
            steps.append((out,sha((out/'summary.json').read_bytes())))
            return out/'identity-ledger-draft.json'

        def compare(ledger,history_required=True):
            head=snapshot(f.root)[0]
            history=compare_history(f.root,head,original,original_pin,(ledger,sha(ledger.read_bytes())),steps) if history_required else None
            return sensitivity_applicability(commit,head,original_pin,{dependency},(),history)

        f.write('docs/README.md',b'# New unrelated documentation\n')
        f.git('add','docs/README.md')
        unrelated=advance('unrelated',original)
        self.assertEqual(compare(unrelated,False)['state'],'HISTORY_NOT_SUPPLIED')
        self.assertEqual(compare(unrelated)['state'],'UNCHANGED_BOUND_PREMISES')
        original_source=(f.root/dependency).read_bytes()
        f.git('rm','--',dependency)
        retired=advance('retired',unrelated)
        f.write(dependency,original_source)
        f.git('add','--',dependency)
        restored=advance('restored',retired,[(ids[dependency],dependency)])
        result=compare(restored)
        self.assertEqual(result['state'],'BOUND_DEPENDENCY_EVENTS_REQUIRE_REVIEW')
        self.assertEqual([e['kind'] for e in result['verifiedDependencyEvents']],['retire','restore'])
        self.assertFalse(result['wholeAssessmentCarried'])


class NativeProducerFixtureEvidence(unittest.TestCase):
    def test_ordinary_packet_needs_a_registered_fresh_gate_marker(self):
        from cohort_packet import POLICY, PURPOSES, RELEASE_MANIFEST, ROLE_PLAN, prepare, verified_packet
        from cohort_populations import POLICY as POPULATION_POLICY, SEMANTIC, UNESTABLISHED
        from qualification_evidence import ADAPTER, CATALOG, RUNNER
        from snapshot import snapshot
        from test_dex import GenesisContract

        f=GenesisContract()
        self.addCleanup(f.doCleanups)
        f.setUp()
        source,entry='tools/demo/a.js','tools/example_recovery.py'
        for name in {*POLICY,POPULATION_POLICY,ADAPTER,RUNNER}:
            f.write(name,(Path(__file__).resolve().parents[2]/name).read_bytes())
        f.write(entry,b'# Fixture only\n')
        fixture=dict(gate='example',entry=entry,marker='EXAMPLE_PASS',collector='browser',sources=[source],dependencies=[])
        f.write(CATALOG,canonical(dict(schema='eveos.dex.qualification-observations.v1',fixtures={'example-recovery':fixture})))
        manifest=dict(schema='eveos.qualification-manifest.v3',gates=[dict(id='example',script='example',legacyScript='legacy')])
        f.write(RELEASE_MANIFEST,canonical(manifest))
        f.git('add','tools')
        f.git('commit','-qm','Native producer fixture controls')
        commit,tree,entries=snapshot(f.root)
        ledger,plan_file,release_file=(f.base/name for name in ('ledger.json','plan.json','release.json'))
        ledger.write_bytes(canonical(seed(commit,tree,entries,{row.path:str(uuid.uuid4()) for row in entries})))
        reason=dict(denominator='One bounded named fixture.',counterevidence='Full clause remains open.',applicability='undetermined')
        clauses={kind:dict(reason,method=UNESTABLISHED,evidence=[source]) for kind in PURPOSES}
        unit='current-fixture-1'
        vitality=dict(reason,method=SEMANTIC,evidence=[source,entry,ADAPTER],fixtureClaims={unit:'example-recovery'},
            subjects={unit:dict(path=entry,contract='Verify the registered example-recovery contract is exercised.')},
            observations={unit:dict(result='PASS',reason='A producer assertion cannot replace the source artifact.')})
        vitality['applicability']='eligible'
        vitality['subjects']['wider']=dict(path=source,contract='Establish the rest of the bounded Test Vitality obligation.')
        clauses['test-vitality']=vitality
        plan=dict(schema=ROLE_PLAN,cohort='native-fixture-evidence',producer='fixture',
            cells=[dict(path=source,role='Bounded producer fixture.',criticality='normal',clauses=clauses)])
        report=dict(schema='eveos.timed-qualification.v3',profile='release',status='PASS',releaseEligible=True,
            reusedChecks=0,skippedChecks=[],expectedGates=1,executedChecks=1,inputSourceStable=True,
            observedGates=1,qualificationScope='full-release',dependencyClosureComplete=True,
            coverageManifestIdentity=sha(canonical(manifest).rstrip(b'\n')),
            inputSourceMaterial=dict(head=commit,tree=tree,status=[],workingChanges={}),
            gates=[dict(gate='example',status='PASS',execution='executed',exitCode=0,dependencies=[],qualificationNpmScript='example')])

        def verify(name, markers=None):
            folder=f.base/name
            plan_file.write_bytes(canonical(plan))
            if markers is not None:
                report['gates'][0]['qualificationObservationMarkers']=markers
                release_file.write_bytes(canonical(report))
            packet=prepare(f.root,commit,ledger,plan_file,folder,release_file if markers is not None else None)
            readback,scope=verified_packet(f.root,commit,ledger,folder,sha(canonical(packet)))
            clause=readback['cells'][0]['clauses']['test-vitality']
            self.assertEqual(clause['disposition'],'UNRESOLVED')
            finding=next(s for s in scope['scopes'] if s['kind']=='test-vitality')
            if name=='exact-marker':
                self.assertTrue({CATALOG,ADAPTER,RUNNER,RELEASE_MANIFEST,entry,source,'package.json'}<=finding['dependencies'].keys())
            return next(obs['result'] for key,obs in clause['observations'].items() if key!='wider')

        self.assertEqual(verify('no-release'),'UNKNOWN')
        self.assertEqual(verify('no-marker',[]),'UNKNOWN')
        self.assertEqual(verify('exact-marker',['EXAMPLE_PASS']),'PASS')
        vitality['fixtureClaims']={}
        vitality['subjects']['arbitrary-name']=vitality['subjects'].pop(unit)
        vitality['observations']['arbitrary-name']=vitality['observations'].pop(unit)
        self.assertEqual(verify('renamed-without-proof',['EXAMPLE_PASS']),'UNKNOWN')
        vitality['observations']['arbitrary-name']['result']='FAIL'
        self.assertEqual(verify('unsupported-adverse',['EXAMPLE_PASS']),'UNKNOWN')
        vitality['subjects'][unit]=vitality['subjects'].pop('arbitrary-name')
        vitality['observations'][unit]=vitality['observations'].pop('arbitrary-name')
        vitality['observations'][unit]['result']='PASS'
        vitality['fixtureClaims']={unit:'example-recovery'}
        vitality['subjects'][unit]['contract']='Verify all storage guarantees.'
        with self.assertRaisesRegex(ValueError,'declared producer subject'):
            verify('broader-subject',['EXAMPLE_PASS'])
        vitality['fixtureClaims']['current-fixture-2']='example-recovery'
        vitality['subjects']['current-fixture-2']=dict(path=entry,contract='Verify the registered example-recovery contract is exercised.')
        vitality['observations']['current-fixture-2']=vitality['observations'][unit]
        with self.assertRaisesRegex(ValueError,'reserved producer units'):
            verify('duplicate-fixture',['EXAMPLE_PASS'])


if __name__=='__main__':
    unittest.main()
