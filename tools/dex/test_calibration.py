import copy
import unittest
from calibration import calibrate, canonical, continuity, fingerprint


def fixture():
    rows=[]; ledger={'tree':'tree','records':[]}; graph={'tree':'tree','nodes':[]}
    for i in ('a','b'):
        r=dict(id=i,path=i+'.py',revision='rev'+i,mode='100644',partition='source',qualification='NOT_QUALIFIED',healthScore=None,evidenceFingerprint='e'+i,
            clauses={'dead-code':dict(score=None,sites=10,unreachable=2,unknown=8,state='DIRECT_UNREACHABLE_REVIEW',scope='direct-suite-statement-sites',removableCodeConfirmed=False),
            'dead-file':dict(score=None,registeredRoles=['role'],state='REGISTERED_ROLE_RETAIN_PENDING_REVIEW'),
            'dup-code':dict(score=None,eligibleDefinitions=2,matchingDefinitions=2,state='REVIEW',exactObjectPeer=False,candidateGroups=1,redundancyConfirmed=False),
            'outdated-code':dict(score=None,state='UNASSESSED',supersessionConfirmed=False)})
        rows.append(r); ledger['records'].append(dict(id=i,path=r['path'],oid=r['revision'],mode=r['mode'],state='active'));graph['nodes'].append(dict(ledger['records'][-1]))
    p=dict(groupId='g',kind='exact',partition='source',packetFingerprint='packet',members=[dict(id=r['id'],path=r['path'],revision=r['revision'],ordinal=0,startLine=1,endLine=2) for r in rows])
    return rows,[p],'tree',ledger,graph


class Contracts(unittest.TestCase):
    def test_delegation_finds_protected_call_without_promoting_exception_paths(self):
        from relationships import python_delegation_sites
        owner=b'def verify(value): return value'
        consumer=(b'from owner import verify\ndef check(value):\n    try: verify(value)\n'
                  b'    except ValueError: verify(value)\n    finally: verify(value)\n')
        self.assertEqual(python_delegation_sites(owner,consumer,'owner'),(('check','verify',3),))
        self.assertEqual(python_delegation_sites(owner,consumer.replace(b'except ValueError:',b'except ValueError as verify:'),'owner'),())

    def test_guarded_local_import_must_dominate_the_call(self):
        from relationships import python_delegation_sites
        owner=b'def verify(value): return value'
        prefix=b'def check(enabled, ready):\n    if enabled:\n        from owner import verify\n'
        nested=b'        if ready:\n            verify(ready)\n'
        self.assertEqual(python_delegation_sites(owner,prefix+nested,'owner'),(('check','verify',5),))
        alternatives=(b'    if ready:\n        verify(ready)\n',
                      b'    else:\n        verify(ready)\n',
                      b'        if ready:\n            verify = ready\n            verify(ready)\n',
                      b'        if ready:\n            del verify\n            verify(ready)\n')
        module_binding=prefix.replace(b'    if enabled:',b'    global verify\n    if enabled:')
        self.assertEqual(python_delegation_sites(owner,module_binding+nested,'owner'),())
        for body in alternatives:
            with self.subTest(body=body):
                self.assertEqual(python_delegation_sites(owner,prefix+body,'owner'),())

    def test_lexical_absence_requires_unique_bounded_source_and_no_possible_reference(self):
        from relationships import python_direct_call_absence
        owner=b'def verify(x): return x\n'
        def inspect(body,caller='check',source=owner):
            return python_direct_call_absence(source,body,'verify',caller)
        indirect=b'from owner import route\ndef check(x):\n    return route(x)\n'
        self.assertEqual(inspect(indirect)['endLine'],3)
        self.assertEqual(inspect(b'class C:\n    def check(self): pass','C.check')['startLine'],2)
        for source in (owner+owner,b'',b'bad syntax',b'x'*262145):
            self.assertIsNone(inspect(indirect,source=source))
        for body in (indirect+indirect,b'def other(): pass',b'from owner import *\n'+indirect,
                     b'from owner import verify as run\ndef check(): return [run(x) for x in xs]',
                     b'def check(): return owner.verify(x)',b'def check(): return verify',
                     b'def check(): return getattr(owner,"verify")(x)',b'def check(): return verify(x)',
                     b'def check(): return lambda: verify(x)',b'bad syntax',b'x'*262145):
            with self.subTest(body=body[:50]):
                self.assertIsNone(inspect(body))

    def test_written_projection_abstains_on_rebinding_escape_or_dynamic_keys(self):
        from advisory_source import written_row_projection
        owner=b'def inspect_rows(): return {}\n'
        source=(b'from owner import inspect_rows as collect\ndef use(enabled):\n    if enabled:\n'
                b'        result = collect()\n        return {row["id"] for row in result["rows"]}\n')
        check=lambda text:written_row_projection(owner,text,'owner','inspect_rows','use')
        hit=check(source)
        self.assertEqual((hit['keys'],hit['callLine'],hit['projectionLine']),(['rows','id'],4,5))
        self.assertFalse(hit['semanticCompatibilityEstablished'])
        self.assertEqual(check(source.replace(b'{row["id"]',b'[row["id"]').replace(b'["rows"]}',b'["rows"]]'))['keys'],['rows','id'])
        for old,new in ((b'result["rows"]',b'result[key]'),(b'row["id"]',b'row[key]'),
                        (b'row["id"]',b'other["id"]'),(b'["rows"]}',b'["rows"] if row}'),
                        (b'result =',b'collect = other\n        result ='),
                        (b'        return',b'        consume(result)\n        return'),
                        (b'        return',b'        import other as result\n        return'),
                        (b'        return',b'        def result(): pass\n        return'),
                        (b'        return',b'        class result: pass\n        return'),
                        (b'        return',b'        try: pass\n        except ValueError as result: pass\n        return'),
                        (b'        return',b'        match enabled:\n            case result: pass\n        return'),
                        (b'for row in',b'for row, unused in'),
                        (b'        result = collect()',b'        consume(result)\n        result = collect()'),
                        (b'        return',b'        result = other()\n        return')):
            with self.subTest(old=old,new=new):
                self.assertIsNone(check(source.replace(old,new)))
        self.assertIsNone(written_row_projection(owner+owner,source,'owner','inspect_rows','use'))

    def test_pinned_javascript_child_launch_is_written_only(self):
        import os
        from pathlib import Path
        from types import SimpleNamespace
        from advisory_source import SourceInventory
        code = ("const path = require('node:path'); const {spawnSync} = require('node:child_process');\n"
                "function run() { const child = path.join(__dirname, 'sibling.cjs');\n"
                "const result = spawnSync(process.execPath, [child]); return result.status; }")
        parser=Path(os.environ['DEX_TEST_PARSER'])
        entry=SimpleNamespace(path='tools/smoke/parent.cjs')
        with SourceInventory(parser) as probe:
            probe.observe('valid',entry,None,code,[])
            for n,(old,new) in enumerate((('sibling.cjs','../sibling.cjs'),
                    ("'sibling.cjs'",'dynamicName'),('[child]','[child, ...flags]'),
                    ('function run()', 'function run(spawnSync)'),
                    ('const result = spawnSync', 'child = replacement; const result = spawnSync'))):
                probe.observe(str(n),entry,None,code.replace(old,new),[])
            self.assertEqual(probe.cells['valid']['writtenNodeChildLaunches'],
                    [dict(caller='run',line=3,scope='DIRECT_WITHIN_FUNCTION_BODY',
                          path='tools/smoke/sibling.cjs',executionEstablished=False)])
            self.assertFalse(any(probe.cells[str(n)]['writtenNodeChildLaunches'] for n in range(5)))
        with SourceInventory(None) as unavailable:
            unavailable.observe('unavailable',entry,None,code,[])
            self.assertFalse(unavailable.cells['unavailable']['writtenNodeChildLaunches'])

    def test_delegated_use_reuses_registration_only_for_exact_current_parent(self):
        from advisory_source import bind_written_node_children
        rows={name:dict(id=name,path='tools/'+name+'.cjs',revision=name+'-oid',mode='100644')
              for name in ('parent','child','grandchild')}
        facts={'parent':{'writtenNodeChildLaunches':[dict(path='tools/child.cjs',caller='go',line=7,scope='DIRECT_WITHIN_FUNCTION_BODY')]},
               'child':{'writtenNodeChildLaunches':[dict(path='tools/grandchild.cjs',caller='go',line=5,scope='DIRECT_WITHIN_FUNCTION_BODY')]}}
        role=dict(targetId='parent',targetRevision='parent-oid',kind='EXPLICIT_NPM_REGISTRATION',runtime='node',
                  script='smoke:parent',manifestRevision='package-oid',fingerprint='registration-sha')
        edges=bind_written_node_children(facts,rows,[role,dict(role,targetRevision='stale',script='stale')])
        child,=edges['child']
        self.assertEqual([r['script'] for r in child['parentRegistration']],['smoke:parent'])
        self.assertEqual(child['childRevision'],'child-oid')
        self.assertEqual(child['testEffectiveness'],'UNKNOWN')
        self.assertFalse(child['childRegistrationEstablished'] or child['executionEstablished'])
        self.assertFalse(edges['grandchild'][0]['parentRegistration'])
        self.assertNotIn('child',bind_written_node_children(facts,dict(rows,child=dict(rows['child'],mode='120000')),[role]))
        self.assertNotIn('child',bind_written_node_children(facts,dict(rows,child=dict(rows['child'],path='else/child.cjs')),[role]))
        from advisory_query import View
        from types import SimpleNamespace
        profile=dict(rows['child'],advisory={'writtenDelegatedUse':{'leads':[child],'omitted':0}})
        fake=SimpleNamespace(_file_use_declarations={},rows={'child':profile},operator_use=lambda row,limit:[])
        shown=View.file_use(fake,'child',10)
        self.assertEqual(shown['writtenDelegatedUse']['leads'],[child])
        self.assertEqual(shown['existingUseWitnesses'],[])

    def test_old_written_delegation_reopens_child_only_on_bound_parent_change(self):
        from advisory_source import written_delegation_rechecks
        old=dict(parent=dict(path='p.cjs',revision='p1',mode='100644'),
                 child=dict(path='c.cjs',revision='c1',mode='100644',advisory={'writtenDelegatedUse':{
                    'leads':[dict(parent=dict(id='parent',path='p.cjs',revision='p1'),childRevision='c1',writtenScope='DIRECT_WITHIN_FUNCTION_BODY',executionEstablished=False)]}}),
                 other=dict(path='unused.cjs',revision='o1',mode='100644'))
        now={k:{n:v for n,v in r.items() if n!='advisory'} for k,r in old.items()}
        now['other']['revision']='o2'
        self.assertEqual(list(written_delegation_rechecks(old,now)),[])
        now['parent']['revision']='p2'
        expected=[('child','c.cjs',('historical-written-delegation-parent-recheck',))]
        self.assertEqual(list(written_delegation_rechecks(old,now)),expected)
        now.pop('parent')
        self.assertEqual(list(written_delegation_rechecks(old,now)),expected)
        old['child']['advisory']['writtenDelegatedUse']['leads'][0]['childRevision']='stale'
        self.assertEqual(list(written_delegation_rechecks(old,now)),[])

    def test_native_comparison_preserves_written_delegation_without_graph_edge(self):
        from test_advisory import AdvisorySnapshotTests
        from cell_review import canonical,sha
        from advisory_query import View,compare
        import json
        case=AdvisorySnapshotTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        names=('scheduler','consumer','helper')
        directory,_=case.fixture(case.old,names)
        newer=View(case.repo,case.new,*case.fixture(case.new,names,rewritten=('scheduler',)))
        s=directory/'summary.json'
        older=View(case.repo,case.old,directory,sha(s.read_bytes()))
        base=compare(case.repo,older,newer)
        self.assertNotIn('helper',{r['id'] for r in base['candidateImpacts']})
        p=directory/'cell-scorecard.jsonl'
        rows=[json.loads(line) for line in p.read_bytes().splitlines()]
        parent,child=(next(r for r in rows if r['id']==name) for name in ('scheduler','helper'))
        child['advisory']['writtenDelegatedUse']={'leads':[dict(parent={k:parent[k] for k in ('id','path','revision')},
                                                              childRevision=child['revision'],writtenScope='DIRECT_WITHIN_FUNCTION_BODY',executionEstablished=False)]}
        raw=b''.join(canonical(row) for row in rows)
        p.write_bytes(raw)
        summary=json.loads(s.read_bytes())
        summary['artifactHashes'][p.name]=sha(raw)
        s.write_bytes(canonical(summary))
        projected=View(case.repo,case.old,directory,sha(s.read_bytes()))
        delta=compare(case.repo,projected,newer)
        self.assertEqual(next(r for r in delta['candidateImpacts'] if r['id']=='helper')['reasons'],
                         ['historical-written-delegation-parent-recheck'])
        self.assertEqual(delta['semanticReuseApproved'],0)

    def test_delegated_registration_rechecks_unchanged_source_without_assuming_removal(self):
        from types import SimpleNamespace
        from advisory_source import compare_written_delegations
        from cell_review import canonical
        records={'parent':dict(id='parent',path='p.cjs',revision='p1',mode='100644'),
                 'child':dict(id='child',path='c.cjs',revision='c1',mode='100644')}
        registration=dict(targetId='parent',targetRevision='p1',runtime='node',kind='EXPLICIT_NPM_REGISTRATION',
                          script='smoke:example',ordinal=0,manifestRevision='m1',fingerprint='old-role')
        hit=dict(parent=records['parent'],childRevision='c1',writtenScope='DIRECT_WITHIN_FUNCTION_BODY',
                 executionEstablished=False,parentRegistration=[registration])
        previous={**records,'child':dict(records['child'],advisory={'writtenDelegatedUse':{'leads':[hit]}})}
        def view(rows,data):
            return SimpleNamespace(rows=rows,summary={'artifactHashes':{} if data is None else {'registered-roles.json':'pin'}},
                                   artifact=lambda name:canonical(data))
        old=view(previous,[registration])
        changed='historical-written-delegation-registration-recheck'
        unknown='historical-written-delegation-registration-unavailable'
        cases=[([dict(registration,manifestRevision='m2',fingerprint='rebinding')],[]),
               ([],[('child','c.cjs',(changed,))]),
               ([dict(registration,targetId='elsewhere',fingerprint='redirected')],[('child','c.cjs',(changed,))]),
               (None,[('child','c.cjs',(unknown,))])]
        for data,expected in cases:
            self.assertEqual(list(compare_written_delegations(old,view(records,data))),expected)
        self.assertEqual(list(compare_written_delegations(view(records,[registration]),view(records,[]))),[])
        self.assertEqual(list(compare_written_delegations(view(previous,[dict(registration,fingerprint='stale')]),view(records,[]))),[])
        current=view(records,[registration])
        interrupted=['retire','restore']
        reason='historical-written-delegation-parent-lifecycle-recheck'
        for history,expected in (({},[]),({'parent':['restore']},[]),({'other':interrupted+['move']},[]),
                *(({'parent':kinds},[('child','c.cjs',(reason,))]) for kinds in (interrupted,['move']))):
            self.assertEqual(list(compare_written_delegations(old,current,lifecycle=history)),expected)
        replacement=view({**{k:v for k,v in records.items() if k!='parent'},
                          'new':dict(records['parent'],id='new')},[])
        self.assertEqual(list(compare_written_delegations(old,replacement,lifecycle={'new':interrupted})),
                         [('child','c.cjs',('historical-written-delegation-parent-recheck',))])

    def test_named_assertion_anchor_rejects_deceptive_and_ambiguous_source(self):
        from advisory_source import written_unittest_assertion
        text='self.assertIsNone(value)'
        prefix='class Suite:\n    def test_item(self):\n'
        def inspect(source,line=3,first=text):
            return written_unittest_assertion(source,'Suite.test_item',line,first)
        good=prefix+'        '+text+'\n'
        self.assertEqual(inspect(good)['assertion'],'assertIsNone')
        self.assertIsNone(inspect(good+good))
        self.assertIsNone(inspect(prefix+'        "'+text+'"\n',first='"'+text+'"'))
        self.assertIsNone(inspect(prefix+'        def inner():\n            '+text+'\n',line=4))
        self.assertIsNone(inspect(prefix+'        self = other\n        '+text+'\n',line=4))
        self.assertEqual(inspect(prefix+'        self.assertEqual(value,\n                         2)\n',
                                 first='self.assertEqual(value,')['endLine'],4)

    def test_direct_written_class_method_for_historical_source_comparison(self):
        from advisory_source import written_python_function
        src='class Owner:\n    def run(self):\n        return 1\n'
        self.assertIsNone(written_python_function(src,'Owner.run'))
        self.assertEqual(written_python_function(src,'Owner.run',direct_method=True),'    def run(self):\n        return 1\n')
        for text in (src+src,'@decorator\n'+src,src.replace('    def run','    @wrapper\n    def run')):
            self.assertIsNone(written_python_function(text,'Owner.run',direct_method=True))
        self.assertIsNone(written_python_function(src,'run'))

    def test_historical_function_contrast_refuses_stale_or_ambiguous_source(self):
        from advisory_source import historical_python_contrast
        from cell_review import sha
        healthy='def check(x):\n    return x is None\n'
        changed='def check(x):\n    return True\n'
        a,b=sha(healthy.encode()),sha(changed.encode())
        check=lambda old, pin=b:historical_python_contrast(healthy,old,'check',a,pin)
        self.assertEqual(check(changed)['comparisonSurface'],'EXACT_WRITTEN_FUNCTIONS')
        self.assertFalse(check(changed)['executionEstablished'])
        self.assertTrue(check(changed)['independentEffectRequired'])
        self.assertIsNone(check(changed+'\n'+changed))
        self.assertIsNone(check(changed+'\n',pin='0'*64))
        self.assertIsNone(check('@decorator\n'+changed))
        self.assertIsNone(check(healthy,pin=a))

    def test_historical_test_contrast_refuses_setup_wrong_assertion_and_unconfirmed_effect(self):
        from clause_evidence import verify_historical_test_contrast
        from cell_review import canonical,sha
        from unittest.mock import patch
        from types import SimpleNamespace
        from contextlib import ExitStack
        contents={'s1':b'def op():\n    return True\n','s0':b'def op():\n    return False\n',
                  't':b'class Tests:\n    def test_op(self):\n        self.assertIsNone(value)\n'}
        entries=lambda oid:[SimpleNamespace(path=p,oid=o,mode='100644') for p,o in
                            [('source.py',oid),('test.py','t'),('helper.py','h'),('effect.py','e')]]
        prior=[dict(commit='old',tree='oldtree'),entries('s0'),'ledger-pin']
        current=[dict(commit='new',tree='newtree'),entries('s1'),'current-pin']
        scope=dict(scopes=[dict(id='effect',kind='contract-divergence',dependencies={
            'source.py':dict(oid='s0',mode='100644'),'helper.py':dict(oid='h',mode='100644')})])
        review=dict(commit='old',ledgerSha256='ledger-pin',scopeSha256='scope-pin',cells=[
            dict(id='effect',clauses=[dict(kind='contract-divergence',witness='finding',claimSha256='adverse-claim')])])
        witness={('finding','effect','contract-divergence'):dict(results={'exact-issue':'FAIL'})}
        held=[dict(id='effect',path='effect.py',admission='HELD')]
        desc=dict(source='source.py',testPath='test.py',effectPath='effect.py',subject='exact-issue',
                  bindingHelper='helper.py',function='op',exactCase='known-defect',testName='Tests.test_op')
        doc=dict(commit='new',tree='newtree',scope='ISOLATED_METHOD_REPLACEMENT_DIAGNOSTIC_NO_FORMAL_QUALIFICATION',
                 priorDiagnostic=dict(historicalDefectCommit='old',test='test_op'),sourceObject='s1',oldObject='s0',
                 testObject='t',bindingHelperObject='h',currentFunctionSha256=sha(contents['s1']),
                 historicalFunctionSha256=sha(contents['s0']),reference='PASS',change='EXACT_ASSERTION_FAILURE',
                 exactAssertionFailures=[dict(case='known-defect',line=3,assertion='self.assertIsNone(value)')])
        def check(data,descriptor=desc):
            raw=canonical(data)
            return verify_historical_test_contrast(None,raw,sha(raw),'current-ledger',
                 ('old-ledger','evidence','review-pin','authority','authority-pin'),descriptor=descriptor,
                 mapping_binding='independently-selected-case')
        def approved_case(repo,mapping,binding):
            if binding!='independently-selected-case' or mapping['case']['case']!='known-defect':
                raise ValueError('effect-case mapping differs')
            return {'mappingSha256':'selected'}
        with ExitStack() as stack:
            for path,kwargs in (
                ('clause_evidence.check_historical_effect_case',dict(side_effect=approved_case)),
                ('scorecard.exact_ledger',dict(side_effect=lambda repo,ref,p:prior if ref=='old' else current)),
                ('cell_review_policy.load_review',dict(return_value=(scope,review,witness))),
                ('cell_review_policy.assess',dict(return_value=(held,{}))),
                ('snapshot.git',dict(side_effect=lambda repo,*a:contents[a[-1]] if a[0]=='cat-file' else b'')),
                ('snapshot.snapshot',dict(return_value=('new','newtree',entries('s1')))),
                ('runtime_statement_evidence.fixture_files',dict(return_value={'source.py','test.py','helper.py'}))):
                stack.enter_context(patch(path,**kwargs))
            self.assertEqual(check(doc)['recordedSensitivity'],'DETECTED')
            self.assertFalse(check(doc)['wholeQualificationCarried'])
            with self.assertRaisesRegex(ValueError,'Healthy and exact assertion'):
                check(dict(doc,change='SETUP_FAILURE'))
            with self.assertRaisesRegex(ValueError,'Healthy and exact assertion'):
                check(dict(doc,exactAssertionFailures=[dict(doc['exactAssertionFailures'][0],line=2)]))
            with self.assertRaisesRegex(ValueError,'exact adverse verdict'):
                check(doc,dict(desc,subject='different'))
            alternate=dict(doc,exactAssertionFailures=[dict(doc['exactAssertionFailures'][0],case='different-assertion-cause')])
            with self.assertRaisesRegex(ValueError,'effect-case mapping differs'):
                check(alternate,dict(desc,exactCase='different-assertion-cause'))

    def test_historical_fingerprint_keeps_ascii_escape_boundary(self):
        from workbench import canonical as workspace_canonical
        value = {'label': 'Z\u00fcrich \u00b7 \u0394 \U0001f6b2',
                 'map': {'\u00f6': None, 'a': [True, False, -2]}}
        self.assertEqual(fingerprint(value), '6d6d3aabddf0667a35696f3026644360f2a3480fba9718c743b20f8140b7f6e4')
        self.assertNotEqual(canonical(value), workspace_canonical(value))

    def test_bounds_not_health(self):
        r,q,s=calibrate(*fixture());self.assertEqual(r[0]['metrics']['directUnreachable']['reachableRange'],[0,8]);self.assertIsNone(r[0]['healthScore']);self.assertEqual(s['healthScoresIssued'],0)
    def test_overlap_not_obsolescence(self):
        r,q,s=calibrate(*fixture());self.assertEqual(len(q),1);self.assertIsNone(q[0]['direction']);self.assertFalse(q[0]['supersessionConfirmed'])
    def test_role_not_execution(self):
        self.assertFalse(calibrate(*fixture())[0][0]['metrics']['declaredRoles']['executionProven'])
    def test_duplicate(self):
        f=fixture();f[0].append(f[0][0]);self.assertRaises(ValueError,calibrate,*f)
    def test_stale_packet(self):
        f=fixture();f[1][0]['members'][0]['revision']='wrong';self.assertRaises(ValueError,calibrate,*f)
    def test_wrong_tree(self):
        f=fixture();f[3]['tree']='wrong';self.assertRaises(ValueError,calibrate,*f)
    def test_bad_counts(self):
        f=fixture();f[0][0]['clauses']['dead-code']['unknown']=9;self.assertRaises(ValueError,calibrate,*f)
    def test_injected_score(self):
        f=fixture();f[0][0]['clauses']['dup-code']['score']=100;self.assertRaises(ValueError,calibrate,*f)
    def test_unknown_not_zero(self):
        f=fixture();f[0][0]['clauses']['dead-code'].update(sites=0,unknown=0,unreachable=0,state='NOT_MEASURED');r=calibrate(*f)[0][0];self.assertIsNone(r['metrics']['directUnreachable']['reachableRange'])
    def test_claim_not_promoted(self):
        p=fixture()[1];c=[dict(groupId='g',packetFingerprint='packet',claimFingerprint='claim',disposition='RETAIN')];now=copy.deepcopy(p);now[0]['packetFingerprint']='new';r=continuity(p,c,now,{'a'})[0];self.assertTrue(r['memberRevisionAndSpanUnchanged']);self.assertFalse(r['currentClaimIssued']);self.assertTrue(r['directImpact'])
    def test_changed_span(self):
        p=fixture()[1];c=[dict(groupId='g',packetFingerprint='packet',claimFingerprint='claim',disposition='RETAIN')];now=copy.deepcopy(p);now[0]['members'][0]['endLine']=5;self.assertEqual(continuity(p,c,now)[0]['state'],'STALE_OR_MISSING')
    def test_bad_historical_packet(self):
        p=fixture()[1];c=[dict(groupId='g',packetFingerprint='wrong',claimFingerprint='claim',disposition='RETAIN')];self.assertRaises(ValueError,continuity,p,c,p)

class SupersessionTests(unittest.TestCase):
    def test_bound_advisory_keeps_coverage_activation_and_closure_separate(self):
        from advisory_reviews import SCHEMA, build
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from cell_review import canonical, sha

        revisions={'old.py':'old', 'new.py':'new', 'consumer.py':'caller'}
        view=SimpleNamespace(commit='commit',tree='tree',scorecard_sha256='scorecard',
            candidates={'groups':[]},identify=lambda name:name,
            locate=lambda name:dict(id=name,path=name,revision=revisions[name]),
            incoming={p:[] for p in revisions},memberships={p:[] for p in revisions},result=lambda **kw:kw)
        item=dict(key='migration',clause='outdated-code',disposition='unresolved',confidence='bounded-static',
            cells=[dict(path=path,revision=rev) for path,rev in revisions.items()],tests=[],
            criticality='unreviewed',supersessionContract='claim.json',
            **dict.fromkeys(('population','responsibilities','contracts','sideEffects',
                             'platformLimits','uncertainty','nextAction'),'Bounded fixture scope.'))
        active=dict(consumer='consumer.py',coverage='equivalent',activation='routed',basis='Exact fixture proof.')
        claim=dict(schema='eveos.dex.supersession-premise.v1',commit=view.commit,tree=view.tree,
            revisions=revisions.copy(),predecessor='old.py',successor='new.py',scope='A named consumer scope.',
            obligations={'supported-inputs':active},consumerClosure='bounded')
        with TemporaryDirectory() as scratch:
            root=Path(scratch).resolve()
            def replay(doc, proof_pin=None):
                raw=canonical(doc)
                (root/'claim.json').write_bytes(raw)
                item['proofs']=[dict(path='claim.json',sha256=proof_pin or sha(raw))]
                plan=root/'plan.json'
                plan.write_bytes(canonical(dict(schema=SCHEMA,commit=view.commit,tree=view.tree,
                    scorecardSha256=view.scorecard_sha256,items=[item])))
                result=build(root,view,plan,root)
                self.assertEqual((result['authority'],result['admission']),('PRODUCER_ADVISORY','HELD'))
                finding=result['findings'][0]
                self.assertEqual(finding['state'],'INVESTIGATED_UNRESOLVED')
                self.assertFalse(finding['supersessionComparison']['retirementAuthorized'])
                return finding['supersessionComparison']
            self.assertEqual(replay(claim)['result'],'COVERED_IN_SCOPE')
            for changed in (dict(coverage='retained'),dict(activation='legacy')):
                result=replay(dict(claim,obligations={'supported-inputs':active, 'historical':dict(active,**changed)}))
                self.assertEqual((result['result'],result['retained']),('RETAINED_OBLIGATION',['historical']))
            self.assertEqual(replay(dict(claim,consumerClosure='unresolved'))['result'],'UNKNOWN')
            self.assertEqual(replay(dict(claim,obligations={'supported-inputs':dict(active,activation='unknown')}))
                             ['unresolved'],['supported-inputs'])
            with self.assertRaisesRegex(ValueError,'exact snapshot'):
                replay(dict(claim,revisions=dict(revisions,**{'consumer.py':'stale'})))
            with self.assertRaisesRegex(ValueError,'nonempty bounded denominator'):
                replay(dict(claim,obligations={}))
            with self.assertRaisesRegex(ValueError,'Invalid supersession obligation'):
                replay(dict(claim,obligations={'outside':dict(active,consumer='external.py')}))
            with self.assertRaises(ValueError):
                replay(claim,'0'*64)
            item['disposition']='confirmed-supersession'
            with self.assertRaisesRegex(ValueError,'does not issue a finding'):
                replay(claim)


    def test_historical_scope_binds_functions_across_same_file_revision(self):
        from advisory_reviews import historical_supersession
        from pathlib import Path
        import subprocess
        from tempfile import TemporaryDirectory
        from snapshot import git

        with TemporaryDirectory() as scratch:
            root=Path(scratch).resolve()
            git(root,'init','-q')
            name='owner.py'
            path=root/name

            def commit(source):
                path.write_text(source,encoding='ascii')
                git(root,'add','--',name)
                git(root,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                    '-c','core.hooksPath=hooks-disabled','-c','commit.gpgsign=false','commit','-qm','Fixture')
                return tuple(git(root,'rev-parse','HEAD',f'HEAD:{name}').decode().splitlines())

            before,old=commit('def old():\n    return 1\n')
            after,new=commit('def new():\n    return 1\n')
            claim=dict(commit=before,revision=old,oldFunction='old',newFunction='new')
            self.assertEqual(historical_supersession(root,after,name,name,claim,{name:new}),claim)
            with self.assertRaisesRegex(ValueError,'source object differs'):
                historical_supersession(root,after,name,name,dict(claim,revision='1'*40),{name:new})
            with self.assertRaisesRegex(ValueError,'missing or ambiguous'):
                historical_supersession(root,after,name,name,dict(claim,newFunction='absent'),{name:new})
            with self.assertRaises(subprocess.CalledProcessError):
                historical_supersession(root,before,name,name,dict(claim,commit=after,revision=new,
                    oldFunction='new',newFunction='old'),{name:old})


if __name__=='__main__':unittest.main(verbosity=2)
