import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from assessment import assess
from interconnectivity import build


class BootAssetUseTests(unittest.TestCase):
    def test_quick_pins_capture_requires_exact_owned_fixture_and_no_browser_inputs(self):
        from types import SimpleNamespace
        from runtime_statement_evidence import COLLECTOR, NODE, NODE_FIXTURES, QUICK_PINS, QUICK_PINS_VM, fixture_files
        entry=NODE_FIXTURES[QUICK_PINS]
        from snapshot import git
        repo=Path(__file__).resolve().parents[2]
        bound=SimpleNamespace(oid=git(repo,'hash-object','--path='+entry,entry).decode().strip())
        self.assertEqual(len(QUICK_PINS_VM),8)
        self.assertEqual(fixture_files(QUICK_PINS,{entry:bound}),{entry,COLLECTOR,NODE,*QUICK_PINS_VM})
        with self.assertRaisesRegex(ValueError,'VM manifest owner changed'):
            fixture_files(QUICK_PINS,{entry:SimpleNamespace(oid='0'*40)})

    def test_split_keeps_retired_partial_producer_scope_separate(self):
        import json,pathlib,uuid
        from test_dex import GenesisContract
        from advisory import METHODS
        from cell_review import canonical,sha
        from cohort_packet import prepare,ROLE_PLAN,PURPOSES,POLICY
        from cohort_populations import POLICY as POPULATIONS,SEMANTIC,UNESTABLISHED
        from ledger import seed
        from ledger_genesis import advance_draft
        from scorecard import SIZE_POLICY,run
        from snapshot import snapshot
        repo=pathlib.Path(__file__).resolve().parents[2]
        fx=GenesisContract();fx.setUp()
        try:
            path='tools/demo/a.js'
            children=('tools/demo/a-first.js','tools/demo/a-second.js')
            bodies=(b'export function first(){return 1;}\n',b'export function second(){return 2;}\n')
            fx.write(path,b''.join(bodies))
            for owner in {*(f'tools/dex/{part}' for part in METHODS),*POLICY,POPULATIONS,SIZE_POLICY}:
                fx.write(owner,(repo/owner).read_bytes())
            fx.git('add','--','tools');fx.git('commit','-qm','Pin exact synthetic split input and scorecard evaluators')
            old=snapshot(fx.root); ids={e.path:str(uuid.uuid4()) for e in old[2]}; parent=ids[path]
            draft=fx.base/'initial-ledger.json';draft.write_bytes(canonical(seed(*old,ids)))
            scopes={k:dict(applicability='undetermined',method=UNESTABLISHED,evidence=[path],
                    denominator='Not measured by this synthetic one-clause fixture.',counterevidence='Other obligations remain unresolved.') for k in PURPOSES}
            scopes['test-vitality']=dict(applicability='eligible',method=SEMANTIC,evidence=[path],
                    denominator='Two synthetic responsibilities deliberately split after a partial producer assessment.',
                    counterevidence='This fixture has no independent authority. Never treat the new children as reviewed.',
                    subjects={'first-observed':dict(path=path,contract='The initial first responsibility has a bounded fixture observation.'),
                                                            'second-unresolved':dict(path=path,contract='The second responsibility lacks behavior evidence.')},
                    observations={'first-observed':dict(result='PASS',reason='Synthetic observation for the existing controlled scope.'),
                                                                            'second-unresolved':dict(result='UNKNOWN',reason='Synthetic second responsibility intentionally unresolved.')})
            plan=fx.base/'initial-plan.json'
            plan.write_bytes(canonical(dict(schema=ROLE_PLAN,cohort='synthetic-split-assessment',producer='fixture-producer',
                    cells=[dict(path=path,role='Two separable synthetic responsibilities.',criticality='normal',clauses=scopes)])))
            packet=fx.base/'initial-packet'; prepare(fx.root,old[0],draft,plan,packet,None)
            prior=fx.base/'prior-scorecard'
            before=run(fx.root,old[0],draft,prior,advisory=True,cohort_bindings=[(packet,sha((packet/'packet.json').read_bytes()))])
            fx.git('rm','-q','--',path)
            for child,body in zip(children,bodies):fx.write(child,body)
            fx.git('add','--',*children);fx.git('commit','-qm','Replace one analyzed file with two explicitly derived cells')
            lineage=fx.base/'successor-lineage'
            advance_draft(fx.root,draft,sha(draft.read_bytes()),'HEAD',lineage,derivations=[(child,parent) for child in children])
            after_card=fx.base/'successor-scorecard'
            after=run(fx.root,'HEAD',lineage/'identity-ledger-draft.json',after_card,advisory=True,prior_path=draft,
                        prior_scorecard_binding=(prior,sha((prior/'summary.json').read_bytes())),prior_replay=[(lineage,sha((lineage/'summary.json').read_bytes()))])
            r=lambda directory:{x['path']:x for line in (directory/'cell-scorecard.jsonl').read_bytes().splitlines() if (x:=json.loads(line))}
            b=r(prior); a=r(after_card)
            prior_vitality=b[path]['clauses']['test-vitality']['producerCohort']
            keep={child:{'parents':a[child]['parents'],'wholeClause':a[child]['clauses']['test-vitality']['wholeClause'],
                                'specificHistory':a[child]['clauses']['test-vitality'].get('historicalProducerCohorts',[]),
                                'reassessment':a[child].get('candidateImpactReasons')} for child in children}
            ir=json.loads((after_card/'impact.json').read_bytes())
            assert all(v['parents']==[parent] and v['wholeClause']=='UNKNOWN' for v in keep.values())
            assert path not in a and after['clauseObligations']==before['clauseObligations']+10
            trace,=after['historicalCohortContinuity']['retiredProducerScopes']
            assert ir['comparisonScope']=='VERIFIED_LINEAR_REPLAY' and prior_vitality['observedUnits']==1
            assert trace['cell']==parent and trace['clause']=='test-vitality' and trace['assessmentCarried'] is False
            assert set(trace['derivedCandidates'])=={a[child]['id'] for child in children}
            assert all(not row['specificHistory'] for row in keep.values()) and after['completeCells']==0
            fx.write('docs/README.md',b'# Unrelated successor revision\n'); fx.git('commit','-qam','Unrelated successor')
            previous=lineage/'identity-ledger-draft.json'; final=fx.base/'following-lineage'
            advance_draft(fx.root,previous,sha(previous.read_bytes()),'HEAD',final)
            follow=run(fx.root,'HEAD',final/'identity-ledger-draft.json',fx.base/'following-card',advisory=True,prior_path=previous,
                prior_scorecard_binding=(after_card,sha((after_card/'summary.json').read_bytes())))
            assert follow['historicalCohortContinuity']['retiredProducerScopes']==[trace]
        finally:fx.doCleanups()

    def test_historical_browser_comparison_never_carries_current_authority(self):
        import json
        from types import SimpleNamespace
        from unittest.mock import patch
        from browser_execution_evidence import historical_browser_fixtures
        fixture = 'storage.browser.sync'
        receipt = (Path('historical.json'), 'a'*64)
        source = dict(mode='100644',oid='b'*40)
        binding = dict(sha256='c'*64, entries=[dict(path='probe.js',**source)])
        definition = dict(id=fixture,adapter='browser',lane='synthetic')
        observed = dict(fixture=fixture,receiptSha256=receipt[1],inputSha256=binding['sha256'],observations=38)
        report = dict(receiptSha256=receipt[1],fixtures=[observed])
        prior = SimpleNamespace(commit='prior',tree='old-tree',summary={'producerFixtureEvidence':report})
        current = SimpleNamespace(commit='current')
        owner = SimpleNamespace(bind_browser_inputs=lambda *a: binding)
        def compare(rows=(definition,), revision=source['oid'], presence=(), supplied=receipt):
            def native_snapshot(repo, commit):
                return commit,'tree',[SimpleNamespace(path='probe.js',mode='100644',
                    oid=source['oid'] if commit=='prior' else revision)]
            def raw_catalog(repo, command, ref):
                return json.dumps({'fixtures':[definition] if ref.startswith('prior') else rows}).encode()
            with patch('snapshot.snapshot',side_effect=native_snapshot), patch('browser_execution_evidence.git',side_effect=raw_catalog), \
                    patch('scorecard.fixture_observations',return_value=({},report)), \
                    patch('cohort_populations.storage_inventory',return_value=(owner,{})):
                return historical_browser_fixtures(Path('.'),prior,current,supplied,presence)
        good = compare()
        self.assertEqual(good['observations'][0]['state'],'HISTORICAL_MATCHING_DIRECT_INPUTS')
        self.assertFalse(any(good[key] for key in ('executionCarried','qualificationCarried','statementCreditCarried','independentReviewCarried')))
        self.assertEqual(good['observations'][0]['uninterruptedLineage'],'NOT_ESTABLISHED')
        changed,=compare(revision='f'*40)['observations']
        self.assertEqual((changed['state'],changed['changedDirectInputs']),('HISTORICAL_CHANGED_PREMISES',['probe.js']))
        self.assertEqual(compare(rows=())['observations'][0]['registration'],'REMOVED')
        self.assertEqual(compare(rows=(dict(definition,expected=39),))['observations'][0]['registration'],'CHANGED')
        self.assertEqual(compare(supplied=None)['state'],'ORIGIN_NOT_VERIFIED')
        self.assertEqual(compare(supplied=(Path('other.json'),'9'*64))['state'],'ORIGIN_NOT_VERIFIED')
        interrupted,=compare(presence={'probe.js'})['observations']
        self.assertEqual((interrupted['state'],interrupted['knownInterruptedInputs']),('HISTORICAL_INPUT_INTERRUPTION',['probe.js']))

    def test_file_use_keeps_written_boot_candidates_out_of_execution_evidence(self):
        from types import SimpleNamespace
        from advisory_query import View
        from manifest_observations import ASSET_OWNER, CHUNK_LOADER, ENTRY_PAGE, POLICY
        owner,reader,target='chunk.js','loader.js','tracked.js'
        exact={p:dict(mode='100644',oid=p) for p in (owner,reader,target,ENTRY_PAGE,ASSET_OWNER,CHUNK_LOADER,POLICY)}
        exact['unrelated.js']=dict(mode='100644',oid='unrelated.js')
        known={owner:dict(kind='script-chunk',assets=(target,),owners=(CHUNK_LOADER,ASSET_OWNER))}
        boot=dict(readers={'script-chunk':reader},assetOwners={target:[owner,'peer.js']})
        row=lambda path:dict(path=path,revision=path,advisory={})
        view=SimpleNamespace(_file_use_declarations={},_file_use_assets=(exact,known,boot),
                             rows={'bound':row(target),'other':row('unrelated.js')},
                             operator_use=lambda row,limit:[])
        result=View.file_use(view,'bound',5)
        evidence,=result['writtenAssetDeclarations']
        self.assertEqual((evidence['declaration'],evidence['ordinal'],evidence['reader']),(owner,1,reader))
        self.assertEqual(set(evidence['dependencies']),{ENTRY_PAGE,owner,CHUNK_LOADER,ASSET_OWNER,POLICY,reader})
        self.assertEqual(evidence['duplicateDeclaredOwners'],[owner,'peer.js'])
        self.assertFalse(evidence['runtimeLoadingEstablished'])
        self.assertFalse(evidence['wholeClauseCarried'])
        self.assertEqual(result['existingUseWitnesses'],[])
        self.assertEqual(View.file_use(view,'other',5)['writtenAssetDeclarations'],[])
        view._file_use_assets=None
        self.assertEqual(View.file_use(view,'bound',5)['writtenAssetDeclarationState'],'EVALUATOR_UNAVAILABLE')


class BrowserContainmentEvidenceTests(unittest.TestCase):
    def test_fixture_intake_cannot_hide_a_changed_population_evaluator(self):
        from browser_execution_evidence import POLICY, fixture_intake_identity
        from cohort_populations import POLICY as POPULATIONS, ROUTE_POLICY
        from test_dex import GenesisContract

        fixture=GenesisContract()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        source=Path(__file__).resolve().parents[2]
        for path in (POLICY,POPULATIONS,ROUTE_POLICY,'tools/dex/scorecard.py'):
            fixture.write(path,(source/path).read_bytes())
        fixture.git('add','--','tools')
        fixture.git('commit','-qm','Exact declared intake owners')
        exact=fixture_intake_identity(fixture.root,'HEAD')
        self.assertEqual(exact['scope'],'SNAPSHOT_EXACT_INTERPRETATION')
        self.assertEqual(exact['boundEvaluatorScope'],'NAMED_DIRECT_EVALUATORS_ONLY')
        fixture.write(POPULATIONS,b'# Different population evaluator object\n'+(source/POPULATIONS).read_bytes())
        fixture.git('commit','-qam','Change only the declared population evaluator')
        changed=fixture_intake_identity(fixture.root,'HEAD')
        self.assertEqual(changed['scope'],'CROSS_REVISION_INTERPRETATION_ONLY')
        self.assertEqual([p for p,row in changed['evaluators'].items() if not row['matchesAssessedSnapshot']],[POPULATIONS])

    def test_containment_reuses_exact_fixture_owners_without_renewing_coverage(self):
        from browser_execution_evidence import DRIVER, named_outcomes, native_initial_script_responses, native_request_containment
        from cohort_populations import BROWSER_RUNNER, INVENTORY, ROUTE_POLICY, storage_inventory
        from cell_review import canonical, sha
        from snapshot import git

        source = Path(__file__).resolve().parents[2]
        with TemporaryDirectory() as scratch:
            repo = Path(scratch)
            git(repo, 'init', '--template=')
            exact = {}
            for name in (DRIVER, ROUTE_POLICY, INVENTORY, BROWSER_RUNNER):
                dst = repo / name
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes((source / name).read_bytes())
                oid = git(repo, 'hash-object', '-w', name).decode().strip()
                exact[name] = dict(path=name, mode='100644', oid=oid)
            fixture, inventory = storage_inventory(repo, exact)
            lane = 'selection-native'
            order = sum(fixture.browser_script_phases(inventory, lane), [])
            labels = ['main', 'cold-restart', 'cold-knowledge-resume', 'cold-audio-interrupt',
                      'cold-audio-resume', 'cold-archive-cold']
            phases = [dict(label=label, continued=len(order)+1, blocked=0) for label in labels]
            report = dict(lane=lane, initialization=dict(scriptOrder=order,
                          dependencies=dict(idb=True, probe=True, modules=True, core=True, store=True)),
                          statementExecution=dict(phases=[dict(label=label) for label in labels]),
                          requestContainment=dict(schema=1, scope='intercepted-browser-http', phases=phases))
            binding = dict(lane=lane, entries=list(exact.values()))
            self.assertEqual(native_request_containment(repo,binding,report),
                             dict(scope='INTERCEPTED_BROWSER_HTTP_ONLY',driverObject=exact[DRIVER]['oid'],phases=phases))
            for broken in ('order','count','outside','lane'):
                with self.subTest(broken=broken), self.assertRaisesRegex(ValueError,'containment'):
                    bad = copy.deepcopy(report)
                    if broken == 'order': bad['initialization']['scriptOrder'].pop()
                    if broken == 'count': bad['requestContainment']['phases'].pop()
                    if broken == 'outside': bad['requestContainment']['phases'][0]['blocked'] = 1
                    if broken == 'lane': bad['lane'] = 'store'
                    native_request_containment(repo,binding,bad)
            routes=fixture.browser_scripts(inventory,lane)
            bodies=[]
            for prefix in (b'\xef\xbb\xbf',b''):
                body=prefix+b'const observed = 1;\n'
                (repo/'body.js').write_bytes(body)
                bodies.append((git(repo,'hash-object','-w','body.js').decode().strip(),sha(body)))
            responses=[]
            for index,route in enumerate(order):
                oid,digest=bodies[bool(index)]
                path=routes[route]
                exact[path]=dict(path=path,oid=oid,mode='100644')
                responses.append(dict(route=route,path=path,sha256=digest))
            responses[0]['chromiumStrippedUtf8Signature']=True
            report['initialScriptResponses']=responses
            binding['entries']=list(exact.values())
            proof=native_initial_script_responses(repo,binding,report)
            self.assertEqual((proof['scope'],proof['browserExposedDigestCount'],proof['reportedSignatureWireReadRoutes']),
                             ('INITIAL_BROWSER_SCRIPT_RESPONSES_ONLY',len(order)-1,[order[0]]))
            self.assertEqual(proof['orderBasis'],'REPORTED_DOM_SCRIPT_ORDER')
            named=dict(report,status='QUALIFIED',pageErrors=[],rows=[dict(name='warm',**{'pass':True})])
            def project(value): return native_initial_script_responses(repo,binding,value)
            def read_back(value): return named_outcomes(canonical(value),lane,['warm'],1,initial_responses=project)
            self.assertEqual(read_back(named)['initialScriptResponses'],proof)
            del named['initialScriptResponses']
            self.assertNotIn('initialScriptResponses',read_back(named))
            self.assertEqual(native_initial_script_responses(repo,binding,dict(report,initialScriptResponses=None)),
                             dict(scope='UNAVAILABLE_NO_INITIAL_SCRIPT_RESPONSES'))
            for broken in ('order','missing','path','digest','signature'):
                with self.subTest(broken=broken), self.assertRaisesRegex(ValueError,'Initial served script'):
                    bad=copy.deepcopy(report)
                    received=bad['initialScriptResponses']
                    if broken=='order': received[:2]=received[1::-1]
                    if broken=='missing': received.pop()
                    if broken=='path': received[0]['path']=received[1]['path']
                    if broken=='digest': received[0]['sha256']=received[1]['sha256']
                    if broken=='signature': received[1]['chromiumStrippedUtf8Signature']=True
                    native_initial_script_responses(repo,binding,bad)
            exact[BROWSER_RUNNER]['oid']=exact[routes[order[-1]]]['oid']
            self.assertEqual(native_initial_script_responses(repo,binding,report),
                             dict(scope='UNVERIFIED_EXACT_FIXTURE_OWNER_UNAVAILABLE'))
            (repo / DRIVER).write_text('# different assessed fixture owner\n',encoding='utf-8')
            exact[DRIVER]['oid'] = git(repo,'hash-object','-w',DRIVER).decode().strip()
            self.assertEqual(native_request_containment(repo,binding,report),
                             dict(scope='UNVERIFIED_EXACT_FIXTURE_OWNER_UNAVAILABLE'))


    def test_initial_cdp_signature_pair_uses_utf16_not_wire_offsets(self):
        from browser_execution_evidence import running_text, signature_source_pair
        from cell_review import sha

        decoded = 'const moon = "🌘";\r\n// 🌒'.encode('utf-8')
        source = b'\xef\xbb\xbf'+decoded
        raw_pin, decoded_pin = sha(source), sha(decoded)
        expected_length = len(decoded.decode().encode('utf-16-le'))//2
        observation = dict(leadingUtf8Signature=True,rawSha256=raw_pin,rawBytes=len(source),
                           decodedSha256=decoded_pin)
        observation['browserResponse'] = dict(status=200,resourceType='script',sameMainFrame=True,
                                              digest=decoded_pin,bytes=len(decoded))
        observation['independentSameUrlWire'] = dict(status=200,media='text/javascript; charset=utf-8',
                                                     size=len(source),sha256=raw_pin)
        observation['cdp'] = dict(sha256=decoded_pin,scriptId='49',executionContextId=3,mainDefaultContext=True,
                                  start=[0,0],end=[1,5],sourceMap=False,utf16Length=expected_length,
                                  parsedLength=expected_length,relation='EXACT_SINGLE_LEADING_BOM_REMOVAL')
        paired = signature_source_pair(source,observation)
        self.assertEqual((paired['rawWireBytes'],paired['cdpUtf16Length']), (len(source),expected_length))
        self.assertNotEqual(len(decoded),expected_length)
        self.assertEqual(running_text(decoded,decoded_pin), (decoded.decode(),decoded.decode()))
        with self.assertRaisesRegex(ValueError,'script bytes differ'):
            running_text(source,decoded_pin)
        for obj,key,value in (
                ('cdp','sha256',sha(decoded+b' ')), ('cdp','mainDefaultContext',False),
                ('cdp','scriptId','other-target'), ('cdp','executionContextId',True),
                ('cdp','end',[1,6]), ('cdp','utf16Length',len(decoded)), ('cdp','sourceMap',True),
                ('independentSameUrlWire','sha256',decoded_pin), ('browserResponse','digest',raw_pin)):
            bad = copy.deepcopy(observation)
            bad[obj][key] = value
            with self.subTest(obj=obj,key=key), self.assertRaises(ValueError):
                signature_source_pair(source,bad)
        with self.assertRaisesRegex(ValueError,'exactly one'):
            signature_source_pair(b'\xef\xbb\xbf'+source,observation)


    def test_written_import_expression_sites_respect_binding_boundaries(self):
        from relationships import explicit_python_calls
        source = '\n'.join([
            'from owner import gate, validate',
            'def consume(mode):',
            '    if gate(mode):',
            '        try:',
            '            result = [item for item in gate(validate()) if validate()]',
            '            return validate() or (gate, lambda: gate())',
            '        except RuntimeError:',
            '            return gate()',
            '    return [gate() for gate in range(2)]',
        ])
        self.assertEqual(explicit_python_calls(source,'owner',loop_globals=True),())
        sites = explicit_python_calls(source,'owner',loop_globals=True,expression_sites=True)
        self.assertEqual(sites,(('consume','gate',3),('consume','gate',5),('consume','validate',5),
                                ('consume','validate',6)))
        # A nested predicate and a callback on a shared line must not return
        # as additional positives; an overwritten name remains conservative.
        shadowed = source+'\nfrom other_owner import gate\n'
        self.assertEqual(explicit_python_calls(shadowed,'owner',loop_globals=True,expression_sites=True),
                         (('consume','validate',5),('consume','validate',6)))
        unrelated = 'from owner import gate\ndef pass_callback():\n    return wrap(gate, lambda: gate())\n'
        self.assertEqual(explicit_python_calls(unrelated,'owner',expression_sites=True),())
        budget = 'from owner import gate\ndef oversized():\n    return ('+', '.join(['gate()']*300)+')\n'
        self.assertEqual(explicit_python_calls(budget,'owner',expression_sites=True),())


    def test_written_call_budget_does_not_starve_later_exact_consumers(self):
        from relationships import bounded_written_calls
        dense=[('early',i) for i in range(30)]
        primary=[('timed-owner',i) for i in range(12)]
        rows=bounded_written_calls([dense,[('one-only',0)],primary],8)
        self.assertEqual(rows,(('early',0),('one-only',0),('timed-owner',0),('early',1),
                               ('timed-owner',1),('early',2),('timed-owner',2),('early',3)))
        self.assertEqual(bounded_written_calls([],8),())
        self.assertEqual(bounded_written_calls([primary],8),tuple(primary[:8]))


    def test_written_calls_allow_only_unshadowed_first_level_named_helpers(self):
        from relationships import explicit_python_calls
        text = '\n'.join([
            'from receipt import transition',
            'def outer():',
            '    def record():',
            '        transition("record")',
            '        def deeper():',
            '            transition("deeper")',
            '    @wrap',
            '    def decorated():',
            '        transition("decorated")',
            '    if enabled:',
            '        def conditional():',
            '            transition("conditional")',
        ])
        self.assertEqual(explicit_python_calls(text,'receipt'),())
        self.assertEqual(explicit_python_calls(text,'receipt',expression_sites=True),(('outer.record','transition',4),))
        rebound = text.replace('    def record():','    def record(transition):')
        self.assertEqual(explicit_python_calls(rebound,'receipt',expression_sites=True),())
        duplicate = text+'\n    def record():\n        transition("replacement")\n'
        self.assertEqual(explicit_python_calls(duplicate,'receipt',expression_sites=True),())
        local = 'def outer():\n    def record():\n        from receipt import transition\n        transition("local")\n'
        self.assertEqual(explicit_python_calls(local,'receipt',expression_sites=True),())


def fixture():
    nodes=[dict(id=i,path=p,oid=o,mode='100644',category=c,coverage='candidate-analysis',subsystem='x',flags=[]) for i,p,o,c in [
        ('a','a/index.html','1','source-candidate'),('b','b/index.html','2','source-candidate'),('c','shared.js','3','source-candidate'),('d','copy.js','3','source-candidate'),('t','tests/test.js','4','test-candidate'),('r','recovery.py','5','source-candidate')]]
    g=dict(schema='eveos.dex.awareness.v1',commit='c',tree='t',nodes=nodes,edges=[dict(source=a,target=b,kind=k) for a,b,k in [('a','c','literal-reference-candidate'),('b','c','literal-reference-candidate'),('t','d','test-reference-candidate')]],groups=[dict(kind='exact-blob-candidate',key='3',ids=['c','d'])])
    a=dict(schema='eveos.dex.asset-evidence.v1',commit='c',tree='t',candidates=[dict(source='a',target='c',sensor='html-asset')])
    return g,build(g),a


class Tests(unittest.TestCase):
    def run_fixture(self):
        g,v,a=fixture(); return assess(g,v,a,analyzer='fixture')
    def test_total(self):self.assertEqual(len(self.run_fixture()[0]),6)
    def test_shared(self):
        r={r['id']:r for r in self.run_fixture()[0]}['c'];self.assertEqual(len(r['observations']['functionalContexts']),2);self.assertEqual(r['observations']['incomingFunctionalCandidates'],2)
    def test_test_not_runtime(self):
        r={r['id']:r for r in self.run_fixture()[0]}['d'];self.assertEqual(r['observations']['incomingFunctionalCandidates'],0);self.assertEqual(r['observations']['incomingTestCandidates'],1)
    def test_dormant_unknown(self):
        r={r['id']:r for r in self.run_fixture()[0]}['r'];self.assertIn('no-detected-functional-connection',r['reviewFlags']);self.assertIsNone(r['clauses']['dead-file']['score'])
    def test_exact_not_redundancy(self):
        r={r['id']:r for r in self.run_fixture()[0]}['c'];self.assertIn('exact-content-review',r['reviewFlags']);self.assertIsNone(r['clauses']['dup-code']['score'])
    def test_context_tamper(self):
        g,v,a=fixture();v['memberships'].pop();self.assertRaises(ValueError,assess,g,v,a,analyzer='fixture')
    def test_wrong_asset_snapshot(self):
        g,v,a=fixture();a['tree']='wrong';self.assertRaises(ValueError,assess,g,v,a,analyzer='fixture')
    def test_bad_sensor(self):
        g,v,a=fixture();a['candidates'][0]['target']='r';self.assertRaises(ValueError,assess,g,v,a,analyzer='fixture')
    def test_duplicate_edge(self):
        g,v,a=fixture();g['edges'].append(g['edges'][0]);self.assertRaises(ValueError,assess,g,build(g),a,analyzer='fixture')
    def test_exact_group_tamper(self):
        g,v,a=fixture();g['groups'][0]['ids'].append('r');self.assertRaises(ValueError,assess,g,v,a,analyzer='fixture')
    def test_version_invalidation(self):
        g,v,a=fixture();self.assertNotEqual(assess(g,v,a,analyzer='old')[2]['evidenceFingerprint'],assess(g,v,a,analyzer='new')[2]['evidenceFingerprint'])
    def test_reproducible(self):self.assertEqual(self.run_fixture(),self.run_fixture())
    def test_never_qualified(self):
        rows,_,report=self.run_fixture();self.assertEqual(report['scoresIssued'],0);self.assertTrue(all(r['qualification']=='NOT_QUALIFIED' for r in rows))



import hashlib
from assessment import scope_population

def obj(raw):return hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
RAW=b'def f(x):\n    y = x + 1\n    z = y * 2\n    q = z - 3\n    return q\n    print(q)\n'
class Population(unittest.TestCase):
    def setUp(self):
        self.raw={'a.py':RAW,'b.py':RAW,'tests/c.py':RAW,'d.js':b'const a=1;'}
        nodes=[];self.census=[]
        for i,(path,raw) in enumerate(self.raw.items()):
            cid=str(i);oid=obj(raw);category='test-candidate' if path.startswith('tests') else 'source-candidate'
            nodes.append(dict(id=cid,path=path,oid=oid,mode='100644',category=category,subsystem='fixture',coverage='candidate-analysis',flags=[]))
            self.census.append(dict(id=cid,path=path,revision=oid,mode='100644',state='TEXT_MEASURED',bytes=len(raw),physicalLines=len(raw.splitlines()),exactObjectPeers=2 if path.endswith('.py') else 0))
        self.graph=dict(schema='eveos.dex.awareness.v1',commit='fixture',tree='fixture-tree',nodes=nodes,edges=[],groups=[])
    def run_scope(self,reader=None):return scope_population(self.graph,self.census,reader or (lambda r:self.raw[r['path']]),analyzer='fixture')
    def test_population(self):
        rows,g,s=self.run_scope();self.assertEqual(s['activeCells'],4);self.assertEqual(s['clauseObligations'],40);self.assertEqual(s['wholeClauseScoresIssued'],0);self.assertTrue(all(r['admission']=='HELD' for r in rows))
    def test_flow(self):
        r=self.run_scope()[0][0];self.assertEqual(r['pythonFlow']['provenUnreachableSites'],1);self.assertEqual(r['pythonFlow']['provenReachableSites'],0)
    def test_partition(self):
        rows,g,s=self.run_scope();self.assertEqual(len(g),1);self.assertEqual(g[0]['partition'],'source');self.assertEqual(rows[2]['definitionOverlap']['matching'],0)
    def test_no_semantic_score(self):self.assertFalse(self.run_scope()[0][0]['definitionOverlap']['semanticRedundancyConfirmed'])
    def test_missing_bytes(self):self.assertEqual(self.run_scope(lambda r:None)[0][0]['scopeState'],'SOURCE_UNAVAILABLE_OR_EXCLUDED')
    def test_wrong_bytes(self):
        with self.assertRaisesRegex(ValueError,'Source object mismatch'):self.run_scope(lambda r:b'x'*r['bytes'])
    def test_stale_revision(self):
        self.census[0]['revision']='bad'
        with self.assertRaisesRegex(ValueError,'Census object mismatch'):self.run_scope()
    def test_incomplete_population(self):
        self.census.pop()
        with self.assertRaisesRegex(ValueError,'Census identity mismatch'):self.run_scope()
    def test_duplicate(self):
        self.census.append(copy.deepcopy(self.census[0]))
        with self.assertRaisesRegex(ValueError,'Census identity mismatch'):self.run_scope()
    def test_excluded_never_read(self):
        self.census[0]['state']='SENSITIVE_NAME_METADATA_ONLY';called=[]
        self.run_scope(lambda r:(called.append(r['path']) or self.raw[r['path']]));self.assertNotIn('a.py',called)
    def test_non_python_unknown(self):self.assertIsNone(self.run_scope()[0][3]['pythonFlow'])
    def test_deterministic(self):self.assertEqual(self.run_scope(),self.run_scope())

if __name__=='__main__':unittest.main(verbosity=2)
