"""Context identity, shared participation and bounded invalidation tests."""
import unittest
from unittest.mock import patch
from interconnectivity import build,context_index,context_review,summarize
from test_awareness import graph,node


def fixture():
    a,b,c,s,t=[node(i,p) for i,p in [('a','ui/a.html'),('b','ui/b.html'),('c','tools/dashboard.js'),('s','shared/state.js'),('t','tools/test.js')]]
    t['category']='test-candidate'
    return graph([a,b,c,s,t],[('a','c','js-module-candidate'),('b','c','js-module-candidate'),('c','s','js-module-candidate'),('t','s','test-reference-candidate')])


class ContextTests(unittest.TestCase):
    def test_fixture_mounts_are_separate_from_functional_membership(self):
        from interconnectivity import attach_fixture_participation
        v=build(fixture())
        rows=[dict(path='tools/test.js'),dict(path='shared/state.js')]
        evidence=dict(state='EXACT_DECLARED_BROWSER_MOUNTS',contexts=[
            dict(id='fixture:storage.one',declaredLaneCapabilities=['indexeddb'],
                 mounts=[dict(path='tools/test.js',role='probe',route='/probe.js')]),
            dict(id='fixture:storage.two',declaredLaneCapabilities=['reload'],
                 mounts=[dict(path='tools/test.js',role='probe',route='/probe.js')])])
        attach_fixture_participation(v,rows,evidence)
        self.assertFalse(context_index(v)[1]['t'])
        self.assertEqual([r['context'] for r in rows[0]['registeredFixtureContexts']],
                         ['fixture:storage.one','fixture:storage.two'])
        self.assertTrue(all(set(r)=={'context','role','route'} for r in rows[0]['registeredFixtureContexts']))
        self.assertNotIn('registeredFixtureContexts',rows[1])

    def test_responsibility_excerpt_and_exclusion_are_bound_without_context_authority(self):
        from pathlib import Path
        from interconnectivity import attach_source_responsibilities
        v=build(fixture())
        row=dict(id='s',path='shared/state.js',revision='a'*40,mode='100644')
        packet=dict(commit=v['commit'],tree=v['tree'],claims=[
            dict(path=row['path'],revision=row['revision'],context='metadata-preservation',
                 basis=dict(line=1,text='// Own the scoped mirror.'),
                 limits=dict(line=2,text='// No bookmark writes.'))])
        with patch('cell_review_policy.read_json',return_value=packet), patch('snapshot.git',
                side_effect=[b'48',b'// Own the scoped mirror.\n// No bookmark writes.\n']):
            self.assertEqual(attach_source_responsibilities(Path('.'),v,[row],(Path('case.json'),'a'*64))['authority'],'NOT_ASSERTED')
        self.assertIn('metadata-preservation',row['sourceResponsibilityCandidates'])
        self.assertNotIn('metadata-preservation',context_index(v)[1]['s'])
        with patch('cell_review_policy.read_json',return_value=packet), patch('snapshot.git',
                side_effect=[b'48',b'// Own the scoped mirror.\n// Bookmark writes now allowed.\n']):
            with self.assertRaisesRegex(ValueError,'excerpt differs'):
                attach_source_responsibilities(Path('.'),v,[row],(Path('case.json'),'a'*64))

    def test_registered_engineering_entry_requires_a_written_bound_call(self):
        from pathlib import Path
        from interconnectivity import source_context_entry_candidates

        def row(cid,path,category='source-candidate'):
            return dict(id=cid,path=path,mode='100644',revision=cid+'-blob',category=category)
        caller=row('cli','tools/cli.py')
        target=row('selector','tools/selector.py')
        fern=row('fern','tools/GUIDE.md','documentation')
        rows=[caller,target,fern]
        evidence=[dict(cell='selector',context='planning',basis=dict(text='def plan():')),
                  dict(cell='selector',context='other',basis=dict(text='def other():')),
                  dict(cell='fern',context='documentation',basis=dict(text='Documentation guide.'))]
        edges=[dict(source='cli',target=cid,kind='python-import-candidate') for cid in ('selector','fern')]
        role=dict(kind='EXPLICIT_NPM_REGISTRATION',targetId='cli',targetRevision='cli-blob',
                  runtime='python',script='qualify:affected',fingerprint='role-pin')
        body=dict(selector=b'def plan():\n    return []\n',
                  cli=b'from selector import plan\ndef main():\n    return plan()\n')
        def checked(candidate=role, graph=edges, cells=rows, claim=evidence):
            source={key+'-blob':val for key,val in body.items()}
            def read(_repo,_command,kind,oid):
                return str(len(source[oid])).encode() if kind=='-s' else source[oid]
            with patch('snapshot.git',side_effect=read):
                return list(source_context_entry_candidates(Path('.'),cells,claim,graph,[candidate]))
        subject,evidence_row=checked()[0]
        self.assertEqual(subject,('selector','planning'))
        self.assertEqual(len(checked()),1)
        self.assertEqual(evidence_row['sites'],[dict(caller='main',symbol='plan',line=3)])
        self.assertEqual(evidence_row['rootCommands'],[dict(script='qualify:affected',registration='role-pin')])
        self.assertEqual((evidence_row['authority'],evidence_row['execution']),('NOT_ASSERTED','NOT_INFERRED'))
        self.assertEqual(checked(candidate=dict(role,targetRevision='stale')),[])
        self.assertEqual(checked(graph=[]),[])
        self.assertEqual(checked(claim=[evidence[-1]]),[])
        self.assertEqual(checked(claim=[*evidence,dict(evidence[0],context='also-planning')]),[])
        self.assertEqual(checked(cells=[dict(caller,path='elsewhere/cli.py'),target,fern]),[])
        for source in (b'from selector import plan\ndef main():\n    return 1\n',
                       b'from selector import plan\ndef main(plan):\n    return plan()\n'):
            with self.subTest(source=source):
                body['cli']=source
                self.assertEqual(checked(),[])
        body['cli']=b'from selector import plan\ndef main():\n    return plan()\n'
        body['selector']+=b'def plan():\n    return None\n'
        self.assertEqual(checked(),[])

    def test_engineering_evidence_change_reopens_only_the_same_proposal(self):
        from pathlib import Path
        from types import SimpleNamespace
        from interconnectivity import compare_source_responsibilities

        selector=dict(path='tools/selector.py',revision='same-selector',mode='100644')
        peer=dict(path='tools/guide.md',revision='same-guide',mode='100644')
        def claim(cid,row,name,bridge=None):
            result=dict(**row,cell=cid,context=name,state='SOURCE_ANCHORED_PROPOSAL_ONLY',
                        basis=dict(line=1,text='Proposed planning responsibility.'),
                        limits=dict(line=2,text='No membership authority.'))
            if bridge:
                result['engineeringEntryCandidates']=[bridge]
            return result
        def view(bridge, supported=True):
            report=dict(authority='NOT_ASSERTED',claims=[claim('selector',selector,'planning',bridge),
                                                         claim('guide',peer,'guide')])
            if supported:
                report['engineeringEntryProjection']='DIRECT_REGISTERED_PYTHON_WRITTEN_CALL_V1'
            return SimpleNamespace(rows=dict(selector=selector,guide=peer),context_view=dict(sourceResponsibilityEvidence=report))
        def compare(old,new):
            return compare_source_responsibilities(Path('.'),old,new)
        bridge=dict(rootCell='cli',rootRevision='initial-cli',rootCommands=[dict(script='qualify',registration='pin')])
        self.assertEqual(compare(view(bridge),view(bridge))['reassessmentCandidates'],[])
        for change in (dict(bridge,rootRevision='edited-cli'),dict(bridge,rootCommands=[]),None):
            with self.subTest(change=change):
                result=compare(view(bridge),view(change))
                self.assertEqual(result['reassessmentCandidates'],['selector'])
                item=next(r for r in result['proposals'] if r['cell']=='selector')
                self.assertIn('registered-written-call-evidence-changed',item['reasons'])
                self.assertFalse(result['membershipCarried'])
                self.assertFalse(result['wholeAssessmentCarried'])
        legacy=compare(view(None,supported=False),view(bridge))
        self.assertEqual(legacy['reassessmentCandidates'],[])
        row=next(r for r in legacy['proposals'] if r['cell']=='selector')
        self.assertEqual(row['engineeringEntryComparison'],'PROJECTION_UNAVAILABLE')

    def test_advisory_applicability_keeps_limits_and_drops_stale_claims(self):
        from advisory_query import View
        v=View.__new__(View)
        v.rows={'cell':dict(path='shared/scope.js',revision='exact',
                            registeredFixtureContexts=[dict(context='fixture:one',role='mounted-dependency')])}
        v.context_view=dict(sourceResponsibilityEvidence=dict(claims=[
            dict(cell='cell',path='shared/scope.js',revision='exact',limits=dict(line=4,text='No writer authority.')),
            dict(cell='cell',path='shared/scope.js',revision='stale',limits=dict(line=9,text='Unverified.'))]))
        evidence=v.applicability('cell')
        self.assertEqual([c['limits']['line'] for c in evidence['sourceResponsibilityProposals']],[4])
        self.assertEqual(evidence['registeredFixtureMounts'][0]['role'],'mounted-dependency')
        self.assertEqual(evidence['scope'],'REVIEW_INPUTS_ONLY_NOT_WHOLE_CLAUSE_APPLICABILITY')

    def test_fixture_context_continuity_reopens_changed_mount_not_unrelated_lane(self):
        from advisory_query import registered_fixture_context_changes
        from types import SimpleNamespace
        def snapshot(revision, caps):
            first=dict(lane='store',id='fixture:store',declaredLaneCapabilities=caps,
                       mounts=[dict(route='/probe.js',path='shared/probe.js',object=dict(mode='100644',oid=revision))])
            second=dict(lane='backup',id='fixture:backup',declaredLaneCapabilities=['backup'],
                       mounts=[dict(route='/probe.js',path='shared/backup.js',object=dict(mode='100644',oid='steady'))])
            return SimpleNamespace(context_view=dict(fixtureParticipation=
                dict(state='EXACT_DECLARED_BROWSER_MOUNTS',contexts=[first,second])))
        before, after=snapshot('old',['browser']),snapshot('new',['browser','reload'])
        delta=registered_fixture_context_changes(before,after)
        self.assertEqual([item['lane'] for item in delta['changed']],['store'])
        self.assertEqual(delta['changedLaneDeclarations'],['store'])
        self.assertEqual(delta['unchangedCount'],1)
        self.assertFalse(delta['outcomeEvidenceCarried'])
        self.assertEqual(registered_fixture_context_changes(SimpleNamespace(context_view={}),after)['state'],
                         'REGISTRATION_COMPARISON_UNAVAILABLE')

    def test_responsibility_continuity_distinguishes_rebinding_exclusions_and_unknown(self):
        from pathlib import Path
        from types import SimpleNamespace
        from interconnectivity import compare_source_responsibilities
        def claim(cid, object_id, basis='Own this gate.', limits='No writer authority.'):
            return dict(cell=cid, context='scoped-gate',revision=object_id,path=cid+'.js',
                        basis=dict(line=1,text=basis),limits=dict(line=2,text=limits),
                        state='SOURCE_ANCHORED_PROPOSAL_ONLY')
        def view(cells, claims=()):
            return SimpleNamespace(rows={cid:dict(path=cid+'.js',revision=oid,mode='100644') for cid,oid in cells},
                                   context_view=dict(sourceResponsibilityEvidence=dict(authority='NOT_ASSERTED',claims=claims)))
        def compare(old,new):
            report=compare_source_responsibilities(Path('.'),old,new)
            self.assertFalse(report['membershipCarried'])
            self.assertFalse(report['wholeAssessmentCarried'])
            return report
        old=view([('a','old')],[claim('a','old')])
        same=compare(old,view([('a','old')],[claim('a','old')]))
        self.assertEqual(same['proposals'][0]['state'],'EXACT_PROPOSAL_CONTINUES')
        self.assertEqual(same['reassessmentCandidates'],[])
        missing=compare(old,view([('a','old')]))
        self.assertEqual(missing['proposals'][0]['state'],'EXACT_PRIOR_SOURCE_CURRENT_PROPOSAL_UNAVAILABLE')
        self.assertEqual(missing['reassessmentCandidates'],[])
        changed=compare(old,view([('a','new')],[claim('a','new',limits='Writer permitted here.')]))
        self.assertIn('negative-authority-exclusion-changed',changed['proposals'][0]['reasons'])
        self.assertEqual(changed['reassessmentCandidates'],['a'])
        with patch('snapshot.git',side_effect=[b'48',b'Unrelated edit.\nOwn this gate.\nNo writer authority.\n']):
            shifted=compare(old,view([('a','new')]))
        self.assertEqual(shifted['proposals'][0]['state'],'PRIOR_ANCHORS_PRESENT_REBIND_REQUIRED')
        self.assertIsNone(shifted['proposals'][0]['current'])
        with patch('snapshot.git',side_effect=[b'48',b'Own this gate.\nDifferent bound.\n']):
            lost=compare(old,view([('a','new')]))
        self.assertIn('negative-authority-exclusion-unverified',lost['proposals'][0]['reasons'])
        moved=compare(old,view([('b','new')],[claim('b','new')]))
        self.assertEqual(moved['proposals'][0]['state'],'HISTORICAL_CELL_RETIRED')
        self.assertEqual(moved['proposals'][0]['otherCurrentProposalCells'],['b'])
        self.assertEqual(moved['authority'],'NOT_ASSERTED')

    def test_responsibility_recheck_reaches_consumer_without_marking_source_changed(self):
        from invalidation import plan
        g=fixture();report=plan(g,g,responsibility_rechecks=['s'])
        by_id={row['id']:row for row in report['candidates']}
        self.assertEqual(report['changedIds'],[])
        self.assertIn('responsibility-applicability-recheck',by_id['s']['reasons'])
        self.assertIn('dependent:js-module-candidate',by_id['c']['reasons'])
        self.assertEqual(report['completeness'],'UNPROVEN')
        self.assertEqual(report['qualification'],'NOT_QUALIFIED')

    def test_shared_cell(self):
        _,bycell,_,_=context_index(build(fixture()));self.assertEqual(bycell['s'],{'entry:a','entry:b','entry:c'})
    def test_global_call_membership_and_invalidation(self):
        g=fixture();g['edges'][2]['kind']='global-function-call-candidate'
        v=build(g);self.assertEqual(context_index(v)[1]['s'],{'entry:a','entry:b','entry:c'})
        self.assertEqual(set(context_review(v,v,{'s'})['reviewContexts']),{'entry:a','entry:b','entry:c'})
    def test_nested_dashboard(self):
        _,_,_,parents=context_index(build(fixture()));self.assertEqual(parents['entry:c'],{'entry:a','entry:b'})
    def test_no_duplicate_global_identity(self):
        v=build(fixture());self.assertEqual(summarize(v)['functionalMultiMembershipCells'],2)
    def test_physical_not_functional(self):
        _,bycell,_,_=context_index(build(fixture()));self.assertFalse(bycell['t']);self.assertNotIn('scope:shared',bycell['s'])
    def test_invalidation_all_contexts(self):
        v=build(fixture());r=context_review(v,v,{'s'});self.assertEqual(set(r['reviewContexts']),{'entry:a','entry:b','entry:c'})
    def test_no_change(self):
        v=build(fixture());self.assertEqual(context_review(v,v,set())['reviewContexts'],[])
    def test_detachment(self):
        g=fixture();old=build(g);g['edges']=[e for e in g['edges'] if e['source']!='a'];new=build(g)
        r=context_review(old,new,set());self.assertIn('entry:a',r['reviewContexts']);self.assertIn('entry:b',context_index(new)[1]['s'])
    def test_nested_declared(self):
        v=build(fixture(),declarations=[('declared:workspace',['a']),('declared:media',['b'])],parent_links=[('declared:workspace','entry:c'),('declared:media','entry:c')]);r=context_review(v,v,{'c'});self.assertTrue({'declared:workspace','declared:media'}<=set(r['reviewContexts']))
    def test_inherited_membership(self):
        from advisory_query import View
        from interconnectivity import scoped_memberships
        graph=fixture(); v=build(graph,declarations=[('declared:outer',['t'])],parent_links=[('declared:outer','entry:c')])
        self.assertIn('declared:outer',context_index(v)[1]['s']);self.assertNotIn('declared:outer',context_index(v,inherited=False)[1]['s'])
        view=View.__new__(View); view.context_view=v; view.contexts,view.memberships,effective,_=context_index(v)
        view.context_cells=scoped_memberships(v,view.contexts,effective)
        view.rows={row['id']:dict(row,revision=row['oid'],advisory={'populations':{}}) for row in graph['nodes']}
        view.result=lambda **fields:fields
        def basis(context):
            return {cell['id']:cell['membershipKinds'] for cell in view.context(context,12)['cells']}
        self.assertEqual(basis('declared:outer')['t'],['declared-root'])
        self.assertEqual(basis('declared:outer')['s'],['inherited-context-candidate'])
        self.assertEqual(basis('entry:c')['s'],['reachable-candidate'])
        self.assertEqual(basis('scope:shared')['s'],['physical-location'])
    def test_declared_cycle(self):
        v=build(fixture(),declarations=[('declared:x',['t']),('declared:y',['s'])],parent_links=[('declared:x','declared:y'),('declared:y','declared:x')]);self.assertTrue({'declared:x','declared:y'}<=context_index(v)[1]['s']);self.assertTrue({'declared:x','declared:y'}<=context_index(v)[1]['t'])
    def test_cycle(self):
        g=fixture();g['edges'].append(dict(source='c',target='a',kind='js-module-candidate'));v=build(g);r=context_review(v,v,{'s'});self.assertEqual(len(r['reviewContexts']),3)
    def test_no_dangling_declaration(self):
        with self.assertRaises(ValueError):build(fixture(),declarations=[('declared:x',['missing'])])
    def test_budget_fail_closed(self):
        with patch('interconnectivity.MAX_MEMBERSHIPS',1):
            with self.assertRaises(ValueError):build(fixture())
    def test_repeatable(self):
        self.assertEqual(build(fixture()),build(fixture()))
    def test_rename_keeps_entry_identity(self):
        g=fixture();old=build(g);g['nodes'][0]['path']='ui/renamed.html';new=build(g);self.assertIn('entry:a',context_index(new)[0]);self.assertIn('entry:a',context_review(old,new,{'a'})['reviewContexts'])
    def test_membership_change_not_retirement(self):
        g=fixture();old=build(g);g['edges']=[e for e in g['edges'] if e['source']!='b'];new=build(g);self.assertIn('s',context_review(old,new,set())['reviewCellCandidates']);self.assertIn('entry:a',context_index(new)[1]['s'])


class SharedLedgerCorrespondence(unittest.TestCase):
    def test_both_consumers_preserve_outputs_and_diagnostic_contracts(self):
        import tempfile, uuid
        from pathlib import Path
        from unittest.mock import patch
        from cell_review import canonical, sha
        from ledger import seed
        from ledger_genesis import profiles_from_draft
        from scorecard import exact_ledger
        from snapshot import Entry
        c,t='1'*40,'2'*40
        entries=[Entry('src/a.js','100644','blob','3'*40,12)]
        draft=seed(c,t,entries,{'src/a.js':str(uuid.uuid4())})
        with tempfile.TemporaryDirectory() as scratch, patch('scorecard.snapshot',return_value=(c,t,entries)):
            f=Path(scratch)/'draft.json'
            raw=canonical(draft)
            f.write_bytes(raw)
            self.assertEqual(exact_ledger(Path(scratch),'HEAD',f),(draft,entries,sha(raw)))
            self.assertEqual(profiles_from_draft(c,t,entries,draft)[0]['path'],'src/a.js')
            for invalid,profile_error,scorecard_error in (
                    (dict(draft,tree='4'*40),'Ledger snapshot mismatch','Scorecard ledger snapshot mismatch'),
                    (dict(draft,records=[]),'Ledger path coverage mismatch','Scorecard ledger differs from Git inventory'),
                    (dict(draft,records=[dict(draft['records'][0],mode='100755')]),
                     'Ledger object mismatch: src/a.js','Scorecard ledger differs from Git inventory')):
                f.write_bytes(canonical(invalid))
                with self.assertRaisesRegex(ValueError,profile_error):
                    profiles_from_draft(c,t,entries,invalid)
                with self.assertRaisesRegex(ValueError,scorecard_error):
                    exact_ledger(Path(scratch),'HEAD',f)


class ProducerCategorization(unittest.TestCase):
    def test_written_decoder_comparison_withholds_ambiguous_sites(self):
        from advisory_source import written_json_decoder_comparison as compare
        plain=b'import json\ndef read(raw):\n    return json.loads(raw)\n'
        named=plain.replace(b'loads(raw)',b'loads(raw, object_pairs_hook=checker)')
        self.assertEqual(compare(plain,'read',named,'read')['state'],'DIFFERENT_WRITTEN_HOOK_MODES')
        other=named.replace(b'=checker',b'=other_checker')
        same=compare(named,'read',other,'read')
        self.assertEqual(same['state'],'SAME_WRITTEN_HOOK_MODE')
        self.assertFalse(same['effectiveDecoderPolicyEstablished'])
        ambiguous=plain.replace(b'    return',b'    json.loads(raw)\n    return')
        self.assertEqual(compare(ambiguous,'read',named,'read')['state'],'UNKNOWN')
        dynamic=plain.replace(b'loads(raw)',b'loads(raw, **settings)')
        self.assertEqual(compare(dynamic,'read',named,'read')['state'],'UNKNOWN')

    def test_unittest_source_observation_is_independent_of_path_and_does_not_accept_helpers(self):
        from relationships import explicit_unittest_methods
        text=(b'import unittest\nclass Checks(unittest.TestCase):\n'
              b'    def test_direct(self):\n        self.assertFalse(True)\n'
              b'    def helper(self):\n        self.assertTrue(True)\n'
              b'    def test_no_assertion(self): return True\n'
              b'class Custom(Checks):\n    def test_unbound(self): self.assertTrue(True)\n')
        self.assertEqual(explicit_unittest_methods(text),(('Checks','test_direct',3),))
        self.assertEqual(explicit_unittest_methods(text+b'unittest=adapter\n'),())

    def test_capability_search_separates_exact_independent_categorization_from_rank(self):
        from collections import defaultdict
        from types import SimpleNamespace
        from advisory_search import rank
        rows={name:dict(path='tools/dex/'+name,subsystem='tools/dex',category='source-candidate',advisory={},clauses={})
              for name in ('branch_replay.py','replay_peer.py')}
        view=SimpleNamespace(rows=rows,contexts={},memberships=defaultdict(set),incoming=defaultdict(list),
                             outgoing=defaultdict(list),group_membership=defaultdict(list),
                             locate=lambda key:dict(path=rows[key]['path']),result=lambda **fields:fields)
        before=rank(view,'branch replay',rows,None,8)['results']
        subjects={'draft-replay-responsibility':'PASS','declared-functional-membership':'UNKNOWN'}
        rows['branch_replay.py']['clauses']['categorization']={'independentScope':{'subjectReview':dict(
            state='INDEPENDENT_BOUNDED_SUBJECTS',scopeFingerprint='a'*64,reviewSha256='b'*64,
            subjects=subjects,omittedSubjects=0,wholeClauseCarried=False)}}
        after=rank(view,'branch replay',rows,None,8)['results']
        self.assertEqual([item['path'] for item in before],[item['path'] for item in after])
        entry=next(item for item in after if item['path'].endswith('branch_replay.py'))
        self.assertEqual(entry['independentCategorization']['subjects'],subjects)
        self.assertFalse(entry['independentCategorization']['wholeClauseCarried'])
        self.assertNotIn('independentCategorization',next(item for item in after if item is not entry))

    def test_written_unittest_checks_include_direct_with_bodies_only(self):
        from relationships import explicit_unittest_methods
        text=(b'import unittest\nclass Checks(unittest.TestCase):\n'
              b'    def test_context(self):\n        with scratch() as root:\n            self.assertEqual(root, expected)\n'
              b'    def test_shadowed(self):\n        with substitute() as self:\n            self.assertTrue(True)\n'
              b'    def test_conditional(self):\n        if enabled:\n            self.assertTrue(True)\n'
              b'    def test_nested_helper(self):\n        with scratch():\n            def helper(): self.assertTrue(True)\n')
        self.assertEqual(explicit_unittest_methods(text),(('Checks','test_context',3),))

    def test_written_python_call_does_not_promote_shadowed_indirect_or_unused_imports(self):
        from relationships import explicit_python_calls
        source=(b'from scoped import op as run\n'
                b'def directly():\n    return run()\n'
                b'def indirectly():\n    if ready:\n        return run()\n'
                b'def locally():\n    from scoped import next_op as local\n    token = local()\n'
                b'def shadowed(arg):\n    from scoped import ignored as other\n    other = arg\n    return other()\n'
                b'def unused():\n    from scoped import another\n    return True\n')
        self.assertEqual(explicit_python_calls(source,'scoped'),
                         (('directly','op',3),('locally','next_op',9)))
        self.assertNotIn(('directly','op',3),explicit_python_calls(source+b'\nfrom arbitrary import *\n','scoped'))

    def test_class_constructor_delegation_requires_explicit_opt_in_and_call(self):
        from relationships import explicit_python_calls
        data=(b'from owner import check\nclass Reader:\n'
              b'    def __init__(self, raw):\n        self.contents = raw\n        check(raw)\n'
              b'    def reference(self):\n        return check\n')
        self.assertEqual(explicit_python_calls(data,'owner'),())
        self.assertEqual(explicit_python_calls(data,'owner',class_methods=True),(('Reader.__init__','check',5),))

    def test_comprehension_target_does_not_shadow_outer_import_but_walrus_does(self):
        from relationships import explicit_python_calls
        before=b'from owner import index\ndef use(raw):\n    return index(raw)\n'
        scoped=before+b'def enumerate_other(rows):\n    return [index for index in rows]\n'
        self.assertEqual(explicit_python_calls(scoped,'owner'),(('use','index',3),))
        rebound=before+b'values = [(index := value) for value in range(2)]\n'
        self.assertEqual(explicit_python_calls(rebound,'owner'),())

    def test_guard_withholds_pattern_and_exception_captures(self):
        from relationships import explicit_python_calls
        prefix=b'def use(value):\n    from scoped import op as run\n'
        suffix=b'    return run()\n'
        captures=(b'    match value:\n        case run:\n            pass\n',
                  b'    match value:\n        case [*run]:\n            pass\n',
                  b'    match value:\n        case {"key": _, **run}:\n            pass\n',
                  b'    try:\n        pass\n    except ValueError as run:\n        pass\n')
        for body in captures:
            with self.subTest(body=body):
                self.assertEqual(explicit_python_calls(prefix+body+suffix,'scoped'),())
        self.assertEqual(explicit_python_calls(prefix+b'    run(); run()\n','scoped'),(('use','op',3),))

    def test_unshadowed_module_import_can_be_used_inside_a_loop_without_opening_local_arms(self):
        from relationships import explicit_python_calls
        source=(b'from owner import apply\n'
                b'def process(rows):\n    for row in rows:\n        if row:\n            left, right = apply(row)\n'
                b'def also(rows):\n    for row in rows:\n        from owner import alternate\n'
                b'        alternate(row)\n')
        self.assertEqual(explicit_python_calls(source,'owner'),())
        self.assertEqual(explicit_python_calls(source,'owner',loop_globals=True),(('process','apply',5),))
        self.assertEqual(explicit_python_calls(source.replace(b'for row',b'for apply'),'owner',loop_globals=True),())
        self.assertEqual(explicit_python_calls(source+b'apply = lambda row: row\n',
                                               'owner',loop_globals=True),())

    def test_same_arm_import_and_call_is_not_borrowed_from_sibling(self):
        from relationships import explicit_python_calls
        source=(b'def select(kind):\n    if kind == "a":\n'
                b'        from scoped import collect as run\n        return run()\n'
                b'    elif kind == "b":\n        from other import collect as run\n'
                b'        return run()\n    else:\n        return run()\n')
        self.assertEqual(explicit_python_calls(source,'scoped'),(('select','collect',4),))

    def test_registered_role_is_distinct_from_physical_kind_and_functional_ownership(self):
        from types import SimpleNamespace
        from producer_methods import ProducerMethods
        from cohort_populations import INVENTORY, ROUTE_POLICY
        methods=ProducerMethods.__new__(ProducerMethods)
        methods.catalogs={}
        anchors={path:dict(mode='100644',oid=str(i)*40) for i,path in enumerate(
                 ('tools/fixtures/catalog.json',INVENTORY,ROUTE_POLICY),1)}
        paths=dict(anchors)
        roles=[dict(id='fixture:mount',mounts=[
            dict(path='assets/shared.js',role='probe',route='/probe.js',object=dict(mode='100644',oid='f'*40)),
            dict(path='assets/shared.js',role='mounted-dependency',route='/dep.js',object=dict(mode='100644',oid='f'*40))])]
        evidence=dict(state='EXACT_DECLARED_BROWSER_MOUNTS',anchors=anchors,contexts=roles)
        methods.view=SimpleNamespace(context_view={'fixtureParticipation':evidence})
        methods.source=SimpleNamespace(exact=paths)
        row=dict(path='assets/shared.js',category='source-candidate',functionalMemberships=[],mode='100644',revision='f'*40)
        scope=methods.categorization(row)
        self.assertTrue(anchors.keys()<=set(scope['evidence']))
        self.assertEqual({name:item['result'] for name,item in scope['observations'].items()},
                         {'inventory-classification':'UNKNOWN','functional-ownership':'UNKNOWN',
                          'fixture-mounted-dependency':'PASS','fixture-probe':'PASS'})
        with self.assertRaisesRegex(ValueError,'exact mounted source'):
            methods.categorization(dict(row,revision='a'*40))
        paths[ROUTE_POLICY]=dict(mode='100644',oid='a'*40)
        stale=methods.categorization(row)['observations']
        self.assertNotIn('fixture-probe',stale)
        self.assertEqual(stale['functional-ownership']['result'],'UNKNOWN')


if __name__=='__main__':unittest.main(verbosity=2)
