"""Exercise native producer staging, exact recovery and conservative readiness."""
from pathlib import Path
import json
import os
import unittest
import uuid
from types import SimpleNamespace

import test_dex
from advisory import METHODS
from cell_registry import build
from advisory_query import View
from cell_review import canonical, sha
from cohort_packet import CohortSource, POLICY as PACKET_POLICY, RELEASE_MANIFEST, change_report, prepare, publish_packet, verified_packet
from cohort_populations import POLICY as POPULATIONS, SEMANTIC
from ledger import seed, transition
from manifest_observations import (ASSET_ASSEMBLY, ASSET_OWNER, CHUNK_ASSEMBLY, CHUNK_LOADER, CHUNK_START, ENTRY_PAGE,
                                   POLICY as MANIFEST_POLICY, READERS, STYLES_START, boot_population, declarations)
from producer_batches import EVALUATOR, execute
from producer_methods import CATALOGS, POLICY, ProducerMethods, catalog_rule
from catalog_observations import catalog_consumer_pins
from review_pack_measurement import ANALYZER_FILES
from runtime_statement_evidence import COLLECTOR, PYTHON, acquire
from scorecard import SIZE_POLICY, run
from snapshot import git, snapshot


class ProducerScopeRulesTest(unittest.TestCase):
    def test_packet_publication_reuses_exact_retry_and_preserves_conflict(self):
        import tempfile

        with tempfile.TemporaryDirectory() as work:
            packet = Path(work).resolve()/'packet'
            exact = {'packet.json':b'packet','execution/evidence.json':b'witness'}
            publish_packet(packet,exact)
            publish_packet(packet,exact)
            with self.assertRaisesRegex(ValueError,'differs or is incomplete'):
                publish_packet(packet,dict(exact, **{'packet.json':b'conflicting packet'}))
            self.assertEqual((packet/'packet.json').read_bytes(),exact['packet.json'])

    def test_reference_renderer_preserves_unknown_documentation_accuracy(self):
        methods=ProducerMethods.__new__(ProducerMethods)
        methods.declarations={}
        methods.incoming_documents={}
        path='docs/guide.md'
        methods.documents={path:{'links':[dict(result='PASS',fragmentStatus='UNASSESSED',
                                             referenceFragmentStatus='PASS')]}}
        scope=methods.documentation(dict(path=path))
        self.assertEqual({key:row['result'] for key,row in scope['observations'].items()},
                         {'documentation-accuracy':'UNKNOWN','result':'PASS',
                          'fragmentstatus':'UNKNOWN','referencefragmentstatus':'PASS'})
        self.assertIn('tools/dex/markdown_renderer.ps1',scope['evidence'])

    def test_discovery_links_do_not_decide_documentation_role(self):
        methods=ProducerMethods.__new__(ProducerMethods)
        methods.catalogs,methods.declarations={},{}
        methods.view=SimpleNamespace(group_membership={'one':[]})
        path,guide='docs/rules.md','docs/review.md'
        row=dict(path=path,id='one',advisory={},category='document',functionalMemberships=[])
        for parents in ({guide},set()):
            methods.incoming_documents={path:parents}
            for kind in ('dead-file','categorization'):
                result=methods.clause(row,kind)
                units=result['observations']
                if parents:
                    self.assertEqual(units['documentation-entry-1']['result'],'PASS')
                    self.assertEqual(result['subjects']['documentation-entry-1']['path'],guide)
                else:
                    self.assertNotIn('documentation-entry-1',units)
                self.assertNotIn('FAIL',[item['result'] for item in units.values()])
                role='documented-role' if kind=='dead-file' else 'functional-ownership'
                self.assertEqual(units[role]['result'],'UNKNOWN')
                if kind=='dead-file':
                    self.assertEqual(result['applicability'],'undetermined')
                    self.assertEqual(units['whole-clause-closure']['result'],'UNKNOWN')

    def test_route_enforcement_is_complementary_only_for_the_exact_pair(self):
        from types import SimpleNamespace
        from cell_review_policy import ROUTE_DATA_PATH, ROUTE_DATA_PINS
        from cohort_populations import ROUTE_POLICY

        methods=ProducerMethods.__new__(ProducerMethods)
        methods.view=SimpleNamespace(group_membership={'one':[]})
        exact={path:dict(mode='100644',oid=oid) for path,oid in ROUTE_DATA_PINS.items()}
        methods.source=SimpleNamespace(exact=exact)
        for path in (ROUTE_DATA_PATH,ROUTE_POLICY):
            row=dict(path=path,id='one',advisory=dict(definitionOverlap=dict(eligible=1,withExactPeer=1)))
            clause=methods.partial(row,'dup-code')
            self.assertEqual(clause['observations']['declaration-enforcement-boundary']['result'],'PASS')
            self.assertEqual(clause['observations']['candidate-definitions']['result'],'UNKNOWN')
            self.assertEqual(clause['observations']['whole-clause-closure']['result'],'UNKNOWN')
            self.assertTrue(set(ROUTE_DATA_PINS)<=set(clause['evidence']))
        for owner in exact:
            methods.source.exact=dict(exact,**{owner:dict(mode='100644',oid='f'*40)})
            self.assertNotIn('declaration-enforcement-boundary',methods.partial(row,'dup-code')['observations'])

    def test_bound_fixture_pass_leaves_unmeasured_test_and_supersession_contracts_open(self):
        methods=ProducerMethods.__new__(ProducerMethods)
        methods.view=SimpleNamespace(group_membership={'example':[]},relationship_rows=lambda *_: [])
        contract=dict(revision='current-source',evidenceKind='VALIDATED_FIXTURE_CONTRACT',
                      entry='tools/smoke/example.js',fixture='controlled-recovery',gate='regressions',scope='recovery')
        row=dict(id='example',path='js/example.js',revision='current-source',
                 advisory=dict(nativeContracts=[contract],deprecationLines=[12]))
        for kind in ('test-vitality','outdated-code'):
            clause=methods.partial(row,kind)
            self.assertEqual(clause['applicability'],'undetermined')
            self.assertEqual(clause['observations']['current-fixture-1']['result'],'PASS')
            self.assertEqual(clause['observations']['whole-clause-closure']['result'],'UNKNOWN')
        for patch in (dict(revision='older-source'),dict(evidenceKind='UNVERIFIED_FIXTURE_HINT')):
            row['advisory']['nativeContracts']=[dict(contract,**patch)]
            for kind in ('test-vitality','outdated-code'):
                with self.subTest(patch=patch,kind=kind), self.assertRaisesRegex(ValueError,'does not bind'):
                    methods.partial(row,kind)

    def test_catalog_scope_refuses_unreviewed_consumer_or_nested_fields(self):
        path='tools/fixtures/catalog.json'
        rule=CATALOGS[path]
        owner=rule[0]
        body=dict(schema=1,families={'storage':'definition'},fixtures=[{'id':'storage.example'}],profiles={'all':['storage.example']})
        documents={path:[json.dumps(body)],owner:['catalog.json']}
        exact={p:dict(mode='100644',oid=oid) for p,oid in catalog_consumer_pins(path,owner)}
        self.assertEqual(set(catalog_rule(path,rule,documents,exact)[3]),{*exact,'tools/dex/catalog_observations.py'})
        for anchor in exact:
            with self.subTest(anchor=anchor):
                self.assertIsNone(catalog_rule(path,rule,documents,{**exact,anchor:dict(mode='100644',oid='0'*40)}))
        body['fixtures'][0]['unreviewedResponsibility']=True; documents[path]=[json.dumps(body)]
        self.assertIsNone(catalog_rule(path,rule,documents,exact))

    def test_literal_manifest_roles_follow_registered_owners_across_source_edits(self):
        path='custom/literal-module.js'
        target='js/modules/core/example.js'
        style='custom/static-styles.js'
        sheet='css/example.css'
        valid=(CHUNK_START+f"['{target}',]);").splitlines()
        page=[f'<script src="{file}"></script>' for file in (path,CHUNK_LOADER,style,ASSET_OWNER)]
        documents={path:valid,style:(STYLES_START+json.dumps([sheet])+';').splitlines(), ENTRY_PAGE:page,
                   CHUNK_LOADER:CHUNK_ASSEMBLY,ASSET_OWNER:ASSET_ASSEMBLY}
        exact={name:{'mode':'100644'} for name in (target,sheet)}
        observed=declarations(exact,documents)
        self.assertEqual(observed[path],dict(kind='script-chunk',owners=(CHUNK_LOADER,ASSET_OWNER),assets=(target,)))
        self.assertEqual(observed[style],dict(kind='stylesheet-catalog',owners=(ASSET_OWNER,),assets=(sheet,)))
        documents[CHUNK_LOADER]=('// A verified comment-only edit',*CHUNK_ASSEMBLY)
        self.assertEqual(declarations(exact,documents),observed)
        self.assertNotIn(path,declarations(exact,dict(documents, **{ENTRY_PAGE:list(reversed(page))})))
        for replacement in (f'<script src="{path}" async></script>',
                            f'<template><script src="{path}"></script></template>',
                            f'<textarea><script src="{path}"></script></textarea>',
                            f'<noscript><script src="{path}"></script></noscript>'):
            self.assertNotIn(path,declarations(exact,dict(documents, **{ENTRY_PAGE:[replacement,*page[1:]]})))
        self.assertNotIn(path,declarations(exact,dict(documents, **{path:valid+['window.sideEffect();']})))
        self.assertNotIn(path,declarations({sheet:exact[sheet]},documents))
        self.assertNotIn(path,declarations(exact,dict(documents, **{CHUNK_LOADER:[*CHUNK_ASSEMBLY,'modified();']})))

    def test_manifest_assembly_tracks_opaque_contributors_duplicates_and_changed_readers(self):
        parts='js/config/manifest/scripts.parts/'
        chunk,peer=(parts+name for name in ('first.js','peer.js'))
        target='js/a.js'
        reader,revision=READERS['script-chunk']
        page=[f'<script src="{file}"></script>' for file in (chunk,peer,CHUNK_LOADER,ASSET_OWNER,reader)]
        exact={target:{'mode':'100644'},reader:{'mode':'100644','oid':revision}}
        documents={ENTRY_PAGE:page,CHUNK_LOADER:CHUNK_ASSEMBLY,ASSET_OWNER:ASSET_ASSEMBLY,
                   chunk:(CHUNK_START+f"['{target}']);").splitlines(),
                   peer:(CHUNK_START+"['https://example.invalid/reference.js']);").splitlines()}
        def scope():
            return boot_population(exact,documents,declarations(exact,documents))
        self.assertEqual(scope()['opaque'],[])
        self.assertEqual(scope()['assetOwners'],{})
        self.assertEqual(scope()['readers'],{'script-chunk':reader})
        documents[parts+'unregistered.js']=['opaqueNeighbor();']
        for damaged in ((chunk,),(peer,),(chunk,peer)):
            saved={name:documents[name] for name in damaged}
            documents.update({name:['unrecognized();'] for name in damaged})
            self.assertEqual(scope()['opaque'],list(damaged))
            documents.update(saved)
        documents[peer]=(CHUNK_START+f"['{target}','https://example.invalid/reference.js']);").splitlines()
        self.assertEqual(scope()['assetOwners'],{target:[chunk,peer]})
        documents[ENTRY_PAGE]=[page[0],'<script>unknownRuntimeContributor()</script>',*page[1:]]
        self.assertEqual(scope()['opaque'],['inline-script'])
        exact[reader]['oid']='0'*40
        self.assertEqual(scope()['readers'],{})
        documents.update({ENTRY_PAGE:page,CHUNK_LOADER:[*CHUNK_ASSEMBLY,'unrecognizedAssembler();']})
        self.assertEqual(scope()['opaque'],[chunk,peer,CHUNK_LOADER])

class ProducerBatchTest(unittest.TestCase):
    def setUp(self):
        fixture=test_dex.GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.fixture=fixture
        self.root,self.repo=fixture.base.resolve(),fixture.root.resolve()
        source=Path(__file__).resolve().parents[2]
        for path in (*('tools/dex/'+name for name in METHODS),*PACKET_POLICY,POPULATIONS,POLICY,EVALUATOR,SIZE_POLICY,MANIFEST_POLICY,
                     'tools/dex/catalog_observations.py','tools/dex/documentation_observations.py','tools/dex/snapshot.py','tools/fixtures/run.py','tools/fixtures/fixture_catalog_reader.py','tools/fixtures/catalog.json'):
            fixture.write(path,(source/path).read_bytes())
        manifest=dict(schema='eveos.qualification-manifest.v3',gates=[dict(id='fixture-gate')])
        fixture.write(RELEASE_MANIFEST,canonical(manifest))
        fixture.git('add','tools')
        fixture.git('commit','-qm','Producer contract inputs')
        head,tree,entries=snapshot(self.repo)
        self.head=head
        ledger=seed(head,tree,entries,{row.path:str(uuid.uuid4()) for row in entries})
        self.ledger=self.root/'ledger.json'
        self.ledger.write_bytes(canonical(ledger))
        self.registry=self.root/'registry.sqlite3'
        self.registry_pin=build(self.repo,head,self.ledger,sha(self.ledger.read_bytes()),self.registry)['registrySha256']
        self.scorecard=self.root/'scorecard'
        run(self.repo,head,self.ledger,self.scorecard,advisory=True)
        self.scorecard_pin=sha((self.scorecard/'summary.json').read_bytes())
        self.release=self.root/'release.json'
        self.release.write_bytes(canonical(dict(schema='eveos.timed-qualification.v3',profile='release',
            releaseEligible=True,status='PASS',reusedChecks=0,expectedGates=1,executedChecks=1,observedGates=1,skippedChecks=[],
            coverageManifestIdentity=sha(canonical(manifest).rstrip(b'\n')),qualificationScope='full-release',
            dependencyClosureComplete=True,inputSourceStable=True,gates=[dict(gate='fixture-gate',status='PASS',execution='executed',exitCode=0,dependencies=[])],
            inputSourceMaterial=dict(head=head,tree=tree,status=[],workingChanges={}))))
        self.release_pin=sha(self.release.read_bytes())
        self.output=self.root/'producer'

    def execute(self, **options):
        return execute(self.repo,self.head,self.ledger,self.registry,self.registry_pin,self.scorecard,self.scorecard_pin,
                       self.release,self.release_pin,self.output,batch_size=3,**options)

    def test_exact_closed_boolean_duplication_is_replayed_by_the_native_population(self):
        from cohort_packet import PURPOSES, ROLE_PLAN, packet_for, bind_population
        body=("def decide(flag, alternate):\n"
              "    if type(flag) is not bool or type(alternate) is not bool: raise TypeError\n"
              "    def _one(value): return not value\n"
              "    def _two(value): return SECOND\n"
              "    return _two(flag) if alternate else _one(flag)\n")
        variants={'equivalent':'value is False','different':'value','unknown':'observe(value)'}
        for name, expression in variants.items():
            self.fixture.write('tools/'+name+'.py',body.replace('SECOND',expression).encode())
        open_domain=body.replace('type(flag) is not bool or ','')
        self.fixture.write('tools/wider.py',open_domain.replace('SECOND','value is False').encode())
        self.fixture.write('tools/widerequal.py',open_domain.replace('SECOND','not value').encode())
        self.fixture.write('tools/separate.py',body.replace('SECOND','value is False').encode()
                           +b'\ndef different_owner(flag): return not flag\n')
        self.fixture.git('add','tools')
        self.fixture.git('commit','-qm','Closed behavior and differing or unproved controls')
        current=snapshot(self.repo)
        ledger,_=transition(json.loads(self.ledger.read_bytes()),*current)
        source=self.root/'closed-ledger.json'
        source.write_bytes(canonical(ledger))
        plan=dict(schema=ROLE_PLAN,cohort='closed-semantics',producer='fixture-producer',cells=[])
        for label in (*variants,'wider','widerequal','separate'):
            path='tools/'+label+'.py'
            clauses={name:dict(applicability='undetermined',method='unestablished-population',evidence=[path],
                               denominator='Out of scope.',counterevidence='No conclusion.') for name in PURPOSES}
            clauses['dup-code']=dict(method=SEMANTIC,applicability='eligible',evidence=[path],
                denominator='Two implementations in the named Boolean dispatcher.',counterevidence='Other contracts are out of scope.',
                subjects={'same-role':dict(path=path,contract='Compare both private behavioral implementations.',
                                           closedBooleanPair=['decide','_one','_two'])})
            plan['cells'].append(dict(path=path,role='Controlled behavior',criticality='unreviewed',clauses=clauses))
        plan_path,out=self.root/'closed-plan.json',self.root/'closed-packet'
        plan_path.write_bytes(canonical(plan))
        prepare(self.repo,current[0],source,plan_path,out,None)
        packet,scope=verified_packet(self.repo,current[0],source,out,sha((out/'packet.json').read_bytes()))
        results={Path(c['path']).stem:c['clauses']['dup-code']['observations']['same-role']['result'] for c in packet['cells']}
        self.assertEqual(results,{'equivalent':'FAIL','different':'PASS','unknown':'UNKNOWN',
                                  'wider':'PASS','widerequal':'UNKNOWN','separate':'UNKNOWN'})
        self.assertEqual(packet['admission'],'AWAITING_INDEPENDENT_REVIEW_AND_AUTHORITY')
        plan['cells'][2]['clauses']['dup-code']['observations']={'same-role':dict(result='FAIL',reason='Unsupported assertion.')}
        with self.assertRaisesRegex(ValueError,'exact native evaluator'):
            packet_for(self.repo,current[0],source,plan)
        self.fixture.write('tools/equivalent.py',body.replace('SECOND','value').encode())
        self.fixture.git('commit','-qam','Change only one exact behavior anchor')
        report=change_report(self.repo,'HEAD',packet,scope)
        row,=[r for r in report['rows'] if r.get('closedBooleanContinuity')]
        self.assertEqual([p['observation']['result'] for p in row['closedBooleanContinuity']],['PASS'])
        self.assertEqual((row['semanticAssessment'],report['assessmentsReused']),('STALE_CLOSURE_UNPROVEN',0))
        self.fixture.write(POPULATIONS,(self.repo/POPULATIONS).read_bytes()+b'\n# evaluator changed\n')
        self.fixture.git('commit','-qam','Change exact evaluator')
        stale,=[r for r in change_report(self.repo,'HEAD',packet,scope)['rows'] if r.get('closedBooleanContinuity')]
        self.assertEqual(stale['closedBooleanContinuity'][0]['state'],'RECHECK_REQUIRED')

    def test_verified_semantic_input_converts_only_its_current_producer_scope(self):
        path='docs/README.md'
        kind='documentation-vitality'
        source=CohortSource(self.repo,self.head,self.ledger)
        view=View(self.repo,self.head,self.scorecard)
        plan=ProducerMethods(source,view).plan('fixture-reviewed','fixture-producer',[view.identify(path)])
        plan['cells'][0]['clauses'][kind]=dict(method=SEMANTIC,applicability='eligible',evidence=[path],
            denominator='The complete one-heading synthetic directory introduction.',
            counterevidence='The example makes no claims about commands or external services.',
            subjects={'directory-introduction':dict(path=path,contract='Check the documented title of the fixture.')},
            observations={'directory-introduction':dict(result='PASS',reason='The tracked introduction has the intended heading.')})
        plan_file=self.root/'semantic-plan.json'
        plan_file.write_bytes(canonical(plan))
        original=self.root/'semantic-packet'
        packet=prepare(self.repo,self.head,self.ledger,plan_file,original,self.release)
        pin=sha(canonical(packet))
        with self.assertRaisesRegex(ValueError,'digest|hash'):
            self.execute(cells=[path],semantic_packets=[(original,'0'*64)])
        result=self.execute(cells=[path],semantic_packets=[(original,pin)])
        shard=json.loads((self.output/result['packets'][0]['path']/'packet.json').read_bytes())
        actual=shard['cells'][0]['clauses']
        self.assertEqual(actual[kind]['disposition'],'READY_FOR_REVIEW')
        self.assertEqual(actual[kind]['semanticSource']['packetSha256'],pin)
        self.assertEqual(actual['test-vitality']['disposition'],'UNRESOLVED')
        self.assertEqual(result['independentlyAdmittedCellsAdded'],0)
    def test_partial_run_resumes_into_native_registry_without_promoting_holds(self):
        partial=self.execute(max_batches=1)
        self.assertFalse(partial['complete'])
        self.assertEqual((partial['producerRecordsAdded'],len(partial['packets'])),(30,1))
        completed=self.execute(jobs=2)
        self.assertTrue(completed['complete'])
        self.assertEqual(completed['obligationsStillMissing'],0)
        self.assertEqual(completed['independentlyAdmittedCellsAdded'],0)
        expected={p for p,(owner,*_) in CATALOGS.items() if p!=RELEASE_MANIFEST and all(git(self.repo,'rev-parse','HEAD:'+dep).decode().strip()==oid for dep,oid in catalog_consumer_pins(p,owner))}
        for kind in ('categorization','structural-hygiene'):
            ready={cell['path'] for row in completed['packets'] for cell in
                   json.loads((self.output/row['path']/'packet.json').read_bytes())['cells']
                   if cell['clauses'][kind]['disposition']=='READY_FOR_REVIEW'}
            self.assertEqual(ready,expected)
        self.assertEqual(completed['dispositionsByClause']['dead-code']['UNRESOLVED'],completed['activeCells'])
        new=build(self.repo,self.head,self.ledger,sha(self.ledger.read_bytes()),self.root/'updated.sqlite3',
                  producer_runs=[(self.output,completed['producerManifestSha256'])])
        self.assertEqual(new['unassessedClauses'],0)
        self.assertEqual(new['producerClauses']['READY_FOR_REVIEW'],2*len(expected))
        self.assertEqual(new['independentlyAdmittedCells'],0)
        replay=self.execute()
        self.assertFalse(any(row['created'] for row in replay['packets']))
        self.assertEqual(replay['producerManifestSha256'],completed['producerManifestSha256'])
    def test_refuses_tampered_shard_and_different_inputs(self):
        self.execute(max_batches=1)
        with self.assertRaisesRegex(ValueError,'binding differs'):
            self.execute(producer='Different')
        scope=self.output/'producer-00001'/'scope.json'
        data=json.loads(scope.read_bytes())
        data['tree']='a'*40
        scope.write_bytes(canonical(data))
        with self.assertRaisesRegex(ValueError,'hash mismatch'):
            self.execute()
    def test_pinned_sample_resumes_and_leaves_outside_obligations_missing(self):
        selected=['tools/fixtures/catalog.json','tools/dex/producer_methods.py']
        run=self.execute(cells=selected)
        self.assertTrue(run['complete'])
        self.assertEqual((run['scopeCells'],run['scopeObligationsStillMissing'],run['producerRecordsAdded']),(2,0,20))
        self.assertEqual(run['obligationsStillMissing'],run['activeCells']*10-20)
        self.assertEqual(run['newlyReviewReadyClauses'],2)
        self.assertTrue(run['missingEvidenceGroups'])
        self.assertTrue(all(group['obligations']>=group['cells'] for group in run['missingEvidenceGroups']))
        replay=self.execute(cells=list(reversed(selected)))
        self.assertEqual((replay['newlyReviewReadyClauses'],replay['replayedProducerRecords']),(0,20))
        self.assertEqual(replay['producerManifestSha256'],run['producerManifestSha256'])
        self.assertEqual(replay['missingEvidenceGroups'],run['missingEvidenceGroups'])
        with self.assertRaisesRegex(ValueError,'binding differs'):
            self.execute(cells=[selected[0]])

    def test_manifest_population_replays_and_tracks_exact_asset_dependency(self):
        stylesheet,alias,distinct=('css/'+name+'.css' for name in ('runtime','alias','distinct'))
        declaration='owned/styles.js'
        fixture=self.fixture
        for asset in (stylesheet,alias,distinct):
            fixture.write(asset,b'body {color: blue}\n' if asset==distinct else b'body {color: black}\n')
        fixture.write(declaration,(STYLES_START+json.dumps([stylesheet,alias,distinct])+';').encode())
        fixture.write(ASSET_OWNER,'\n'.join(ASSET_ASSEMBLY).encode())
        reader,_=READERS['stylesheet-catalog']
        fixture.write(reader,(Path(__file__).resolve().parents[2]/reader).read_bytes().replace(b'\r\n',b'\n'))
        fixture.write(ENTRY_PAGE,''.join(f'<script src="{path}"></script>' for path in
                                       (declaration,ASSET_OWNER,reader)).encode())
        fixture.git('add',stylesheet,alias,distinct,declaration,ASSET_OWNER,ENTRY_PAGE,reader)
        fixture.git('commit','-qm','Exact Styles fixture')
        commit,tree,entries=snapshot(self.repo)
        ledger,_=transition(json.loads(self.ledger.read_bytes()),commit,tree,entries)
        path=self.root/'manifest-ledger.json'
        path.write_bytes(canonical(ledger))
        card=self.root/'assets-scorecard'
        run(self.repo,commit,path,card,advisory=True)
        source=CohortSource(self.repo,commit,path)
        view=View(self.repo,commit,card)
        plan=ProducerMethods(source,view).plan('manifest-fixture','producer',[view.identify(declaration)])
        plan_file=self.root/'manifest-plan.json'
        plan_file.write_bytes(canonical(plan))
        packet_dir=self.root/'manifest-packet'
        packet=prepare(self.repo,commit,path,plan_file,packet_dir,None)
        actual,scope=verified_packet(self.repo,commit,path,packet_dir,sha(canonical(packet)))
        clauses=actual['cells'][0]['clauses']
        for kind in ('categorization','dead-file','contract-divergence','fragmentation'):
            self.assertEqual(clauses[kind]['disposition'],'READY_FOR_REVIEW')
        for kind in ('dup-code','test-vitality','outdated-code','documentation-vitality'):
            self.assertEqual(clauses[kind]['disposition'],'UNRESOLVED')
        self.assertEqual(clauses['dup-code']['measurement']['identicalDeclaredBlobs'],{source.exact[stylesheet]['oid']:[stylesheet,alias]})
        self.assertEqual(clauses['dup-code']['observations']['equivalent-implementation']['result'],'UNKNOWN')
        from cohort_admission import worksheet
        sheet=worksheet(self.repo,actual,scope,sha(canonical(packet)),('contract-divergence',))
        cell=actual['cells'][0]; review=cell['clauses']['contract-divergence']
        for literal in (review['scopeFingerprint'],sha(canonical(cell)),'### contract-divergence','```text\n'+'\n'.join(review['units'])+'\n```'):
            self.assertTrue(literal in sheet and '### test-vitality' not in sheet,literal)
        fixture.write(stylesheet,b'body {color: blue}\n')
        fixture.git('add',stylesheet)
        fixture.git('commit','-qm','Change a manifest dependency')
        change=change_report(self.repo,'HEAD',actual,scope)
        row=next(row for row in change['rows'] if row['kind']=='categorization')
        self.assertEqual(row['changedDependencies'],[stylesheet])
        self.assertEqual(row['semanticAssessment'],'STALE_CLOSURE_UNPROVEN')

    def test_producer_routes_exact_runtime_to_the_matching_batch(self):
        path='tools/dex/producer_capture_sample.py'
        untouched='tools/demo/a.js'
        fixture=self.fixture
        project=Path(__file__).resolve().parents[2]
        for source in (*(f'tools/dex/{name}' for name in ANALYZER_FILES),COLLECTOR,PYTHON):
            fixture.write(source,(project/source).read_bytes())
        fixture.write(path,b'answer = 7\n\ndef get_answer():\n    return answer\n')
        fixture.write('tools/dex/test_capture_sample.py',
                      b'import unittest\nfrom producer_capture_sample import get_answer\n'
                      b'class TestSample(unittest.TestCase):\n    def test_value(self):\n'
                      b'        self.assertEqual(get_answer(),7)\n')
        fixture.write('.gitignore',b'/untracked.py\n')
        fixture.git('add','tools/dex','.gitignore')
        fixture.git('commit','-qm','Registered runtime source fixture')
        commit,tree,entries=snapshot(self.repo)
        ledger,_=transition(json.loads(self.ledger.read_bytes()),commit,tree,entries)
        ledger_path=self.root/'runtime-ledger.json'
        ledger_path.write_bytes(canonical(ledger))
        registry=self.root/'runtime.sqlite3'
        registry_pin=build(self.repo,commit,ledger_path,sha(ledger_path.read_bytes()),registry)['registrySha256']
        card=self.root/'runtime-scorecard'
        run(self.repo,commit,ledger_path,card,advisory=True)
        release=self.root/'runtime-release.json'
        report=json.loads(self.release.read_bytes())
        report['inputSourceMaterial']=dict(head=commit,tree=tree,status=[],workingChanges={})
        release.write_bytes(canonical(report))
        parser=Path(os.environ['DEX_TEST_PARSER'])
        capture=self.root/'capture'
        acquire(self.repo,ledger_path,parser,'dex-native',[path],capture)
        output=self.root/'runtime-producer'
        args=(self.repo,commit,ledger_path,registry,registry_pin,card,sha((card/'summary.json').read_bytes()),
              release,sha(release.read_bytes()),output)
        receipt=capture/'execution.json'
        options=dict(cells=[path,untouched],flow_parser=parser,runtime_paths=[receipt],batch_size=1)
        result=execute(*args,**options)
        self.assertEqual(result['scopedRuntimeCells'],1)
        found={}
        for row in result['packets']:
            packet=json.loads((output/row['path']/'packet.json').read_bytes())
            [cell]=packet['cells']
            self.assertEqual(cell['criticality'],'unreviewed')
            found[cell['path']]=(cell['clauses']['dead-code']['disposition'],
                                cell['clauses']['dead-file']['disposition'],packet.get('executionReceipts'))
        self.assertEqual(found[path],('READY_FOR_REVIEW','READY_FOR_REVIEW',[sha(receipt.read_bytes())]))
        self.assertEqual(found[untouched],('UNRESOLVED','UNRESOLVED',None))
        self.assertEqual(execute(*args,**options)['replayedProducerRecords'],20)
        invalid=json.loads(receipt.read_bytes())
        invalid['tree']='f'*40
        receipt.write_bytes(canonical(invalid))
        with self.assertRaisesRegex(ValueError,'differs from the exact snapshot'):
            execute(*args,**options)
