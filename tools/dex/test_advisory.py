import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from advisory import SCHEMA, candidates, storage_write_groups
from advisory_health import aggregate, bounds, scope_bounds
from advisory_query import View, compare, native_contract_changes, terms
from advisory_search import protocol_candidates
from advisory_reviews import SCHEMA as INVESTIGATION_SCHEMA, build as review
from advisory_source import SourceInventory
from awareness import SCHEMA as GRAPH_SCHEMA
from cell_review import canonical, sha
from interconnectivity import SCHEMA as CONTEXT_SCHEMA, context_index, scoped_memberships
from snapshot import git

class AdvisoryTests(unittest.TestCase):
    def test_parsed_boolean_signal_links_exact_sites_without_adjudicating_contract(self):
        scripts={
            'writer.js': "if (done) window.completed = true; window.other = false;",
            'consumer.js': "if (true === globalThis['completed'] && missing) fallback();",
            'unrelated.js': "const label = 'window.completed = true'; // window.completed === true",
            'computed.js': "if (window[key] === true) fallback();",
            'test.js': "if (window.completed !== false) fail();",
        }
        with SourceInventory(Path(os.environ['DEX_TEST_PARSER'])) as inventory:
            for path,body in scripts.items():
                inventory.observe(path,SimpleNamespace(path=path),{},body,())
        rows={p:dict(path=p,category='test-candidate' if p=='test.js' else 'source-candidate',
                     subsystem='fixture') for p in scripts}
        groups,omitted,_=candidates(rows,inventory.cells,{'groups':[]})
        signal,=[g for g in groups if g['kind']=='boolean-signal-contract']
        self.assertEqual(signal['members'],['consumer.js','writer.js'])
        self.assertEqual(signal['key'],sha(b'completed'))
        self.assertEqual([(s['role'],s['operator'],s['value']) for s in signal['signalSites']],
                         [('compare','===',True),('write','=',True)])
        self.assertEqual(signal['status'],'INVESTIGATE')
        self.assertEqual(omitted,{})
        from producer_methods import ProducerMethods
        owner=ProducerMethods.__new__(ProducerMethods)
        owner.view=SimpleNamespace(group_membership={'writer.js':[signal]},rows=rows)
        owner.source=SimpleNamespace(exact={p:{'mode':'100644'} for p in rows})
        result=owner.partial(dict(id='writer.js',path='writer.js',advisory={}), 'contract-divergence')
        self.assertEqual(result['applicability'],'undetermined')
        self.assertEqual(result['subjects']['signal-1-write-1']['path'],'writer.js')
        self.assertEqual(result['subjects']['signal-1-compare-1']['path'],'consumer.js')
        self.assertTrue(all(x['result']=='UNKNOWN' for x in result['observations'].values()))

    def test_predicate_shaped_signal_does_not_promote_value_or_arbitrary_calls(self):
        scripts = {
            'writer.js':'window.reviewed = Array.isArray(values) && values.length > 0; '
                        'window.partial = valid && payload; window.optional = Number?.isFinite(value);',
            'reader.js':'if (window.reviewed === true) consume(); '
                        'if (window.partial === true || window.optional === true) another();',
        }
        with SourceInventory(Path(os.environ['DEX_TEST_PARSER'])) as inventory:
            for path,body in scripts.items():
                inventory.observe(path,SimpleNamespace(path=path),{},body,())
        rows={p:dict(path=p,category='source-candidate',subsystem='fixture') for p in scripts}
        groups,_,_=candidates(rows,inventory.cells,{'groups':[]})
        signal,=[g for g in groups if g['kind']=='boolean-signal-contract']
        self.assertEqual(signal['key'],sha(b'reviewed'))
        writer,=[site for site in signal['signalSites'] if site['role']=='write']
        self.assertIsNone(writer['value'])
        self.assertRegex(writer['predicateSha256'],r'^[0-9a-f]{64}$')
        self.assertEqual(signal['status'],'INVESTIGATE')

    def test_storage_groups_bind_literal_scope_and_keep_computed_sites_separate(self):
        rows={cid:dict(category='source-candidate') for cid in ('a','b')}
        literal=dict(family='localStorage',operation='setItem',keySha256=sha(b'exact-key'),dynamic=False,line=1,column=0)
        computed=dict(literal,keySha256=None,dynamic=True,line=2)
        source={cid:dict(storageWrites=[literal,computed]) for cid in rows}
        groups=storage_write_groups(rows,source)
        self.assertEqual([group['cellCount'] for group in groups],[2,1,1])
        self.assertTrue(all(group['disposition']=='WRITER_AUTHORITY_UNVERIFIED' for group in groups))

    def test_bounds_retain_unknown_dormant_and_complementary(self):
        result = bounds(dict(beneficial=55,adverse=21,unknown=19,dormant=2,complementary=3,excluded=8),thresholds=True)
        self.assertEqual(result['boundsPercent'],[55,79])
        self.assertEqual(result['thresholdBand'],'maintainable')
        self.assertEqual(result['evidenceCoveragePercent'],76)
        self.assertIsNone(bounds(dict(excluded=8),thresholds=True)['boundsPercent'])
        self.assertEqual(bounds(dict(unknown=1),thresholds=True)['thresholdBand'],'crosses-thresholds')
        for favorable, expected in [(20,'near-dead-review'),(21,'at-risk'),(50,'critical-maintenance-boundary'),
                                     (54,'critical-maintenance-boundary'),(55,'maintainable'),(100,'fully-fresh')]:
            with self.subTest(favorable=favorable):
                result = bounds(dict(beneficial=favorable,adverse=100-favorable),thresholds=True)
                self.assertEqual(result['thresholdBand'],expected)
        self.assertEqual(bounds(dict(beneficial=1,adverse=1,unknown=1),thresholds=True)['boundsPercent'],[33.33,66.67])
        for malformed in ({'beneficial':True},{'unknown':-1},{'unregistered':1}):
            with self.subTest(outcomes=malformed), self.assertRaisesRegex(ValueError,'^Invalid advisory unit outcomes$'):
                bounds(malformed,thresholds=True)

    def test_typed_statement_readback_keeps_ordinary_counts(self):
        from test_advisory_controls import test_typed_statement_readback
        test_typed_statement_readback(self)

    def test_collector_calibrates_exact_and_renamed_candidates(self):
        from test_advisory_controls import test_collector_calibrates_exact_and_renamed_candidates
        test_collector_calibrates_exact_and_renamed_candidates(self)

    def test_nested_callable_leads_preserve_units_and_bind_safe_syntax_only(self):
        from test_advisory_controls import test_nested_callable_leads_preserve_units_and_bind_safe_syntax_only
        test_nested_callable_leads_preserve_units_and_bind_safe_syntax_only(self)

    def test_nested_callable_occurrence_budget_and_unbound_sites(self):
        from test_advisory_controls import test_nested_callable_occurrence_budget_and_unbound_sites
        test_nested_callable_occurrence_budget_and_unbound_sites(self)

    def test_python_definition_candidates_stay_partitioned_and_nonsemantic(self):
        source = """def settle_total(values):
    total = 0
    for value in values:
        if value > 0:
            total += value * 2
        else:
            total -= value
    return total
"""
        samples = {'alpha.py':source,'beta.py':'# unrelated header\n'+source,
                   'different.py':source.replace('value * 2','value * 3'),
                   'test_alpha.py':source,'unsupported.py':'def incomplete(:\n',
                   'small.py':'def brief():\n    return 1\n'}
        with SourceInventory(None) as inventory:
            for name, body in samples.items():
                inventory.observe(name,SimpleNamespace(path=name),{},body,())
        rows = {name:dict(path=name,subsystem='fixture',category='test-candidate'
                          if name.startswith('test_') else 'source-candidate') for name in samples}
        groups, omitted, counts = candidates(rows,inventory.cells,{'groups':[]})
        matches = [group for group in groups if group['kind']=='exact-definition']
        self.assertEqual([(g['members'],g['status']) for g in matches],
                         [(['alpha.py','beta.py'],'INVESTIGATE')])
        self.assertEqual([d['line'] for d in matches[0]['definitions']],[1,2])
        self.assertEqual(dict(counts),{'alpha.py':1,'beta.py':1})
        self.assertFalse(omitted)
        self.assertEqual(inventory.cells['different.py']['definitionState'],'MEASURED')
        self.assertEqual(inventory.cells['unsupported.py']['definitionState'],'PARSE_OR_BUDGET_UNAVAILABLE')
        self.assertEqual(inventory.cells['small.py']['definitionState'],'NO_ELIGIBLE_DEFINITIONS')

    def test_capability_terms_support_synchronization_alias(self):
        self.assertEqual(terms('Where does AudioFlix synchronization persist queued tracks?'),
                         {'audio','flix','sync','persistence','queue','tracks'})


    def test_deprecation_discovery_uses_parsed_comments_not_string_contents(self):
        from types import SimpleNamespace
        text=(
            'export const fixture="literal";\n'
            'const text = `documentation example\n'
            '// @deprecated this is only an example\n'
            '`;\n'
            'const former=[]; // Deprecated: Moved to Current.VALUE\n'
            '/**\n * @deprecated Use Current.render instead.\n */\n'
            'function previous() {}\n'
            '// Deprecated without an explicit replacement marker\n'
        )
        with SourceInventory(Path(os.environ['DEX_TEST_PARSER'])) as inventory:
            inventory.observe('candidate',SimpleNamespace(path='subject.js'),{},text,set())
        self.assertEqual(inventory.cells['candidate']['deprecationLines'],[5,7])

    def test_candidate_counterparts_require_exact_rare_parsed_tags(self):
        samples = {
            'owner.js': "const replaced = 'WORKSPACE_HOST_REPLACED'; const event = 'workspace_host_ready';",
            'peer.js': "subscribe('workspace_host_ready');",
            'decoy.js': "// subscribe('workspace_host_ready');\nsubscribe('worker_host_ready');",
        }
        with SourceInventory(Path(os.environ['DEX_TEST_PARSER'])) as inventory:
            for name, source in samples.items():
                inventory.observe(name, SimpleNamespace(path=name), {}, source, ())
        rows = {name: dict(advisory=facts) for name, facts in inventory.cells.items()}
        query = terms('workspace host replacement')
        tags, peers = protocol_candidates(rows, rows, query, query)
        self.assertEqual(peers['peer.js'], {'workspace_host_ready'})
        self.assertNotIn('workspace_host_ready', tags['decoy.js'])
        self.assertNotIn('decoy.js', peers)
        self.assertIn('WORKSPACE_HOST_REPLACED', tags['owner.js'])

    def test_contract_continuity_requires_observation_in_current_snapshot(self):
        def row(name, revision, digest=None):
            fixture = [] if digest is None else [dict(fixture='fixture', dependenciesSha256=digest)]
            return dict(id=name,path=f'{name}.js',revision=revision,advisory=dict(nativeContracts=fixture))
        before=SimpleNamespace(rows={item['id']:item for item in (
            row('same','a','inputs-a'),row('reobserved','a','inputs-a'),
            row('changed','a','inputs-a'),row('missing','a','inputs-a'),row('retired','a','inputs-a'))})
        after=SimpleNamespace(rows={item['id']:item for item in (
            row('same','a','inputs-a'),row('reobserved','a','inputs-b'),
            row('changed','b'),row('missing','a'),row('new','a','inputs-a'))})
        result=native_contract_changes(before,after)
        self.assertEqual(result['counts'],dict(FIRST_OBSERVATION=1,FRESH_OBSERVATION_SAME_INPUTS=1,
            FRESH_OBSERVATION_CHANGED_INPUTS=1,HISTORICAL_ONLY_CHANGED_SUBJECT=1,HISTORICAL_ONLY=1,CELL_RETIRED=1))
        changed=next(item for item in result['observations'] if item['id']=='changed')
        self.assertEqual((changed['priorRevision'],changed['revision'],changed['inputs']),('a','b',None))

    def test_historical_native_fixture_checks_registered_inputs_without_reusing_authority(self):
        from qualification_evidence import CATALOG, registered_dependencies
        from snapshot import git, snapshot
        with tempfile.TemporaryDirectory() as directory:
            repo=Path(directory).resolve()
            for options in [('init','-q'),('config','user.name','Fixture'),('config','user.email','fixture@example.invalid')]:
                git(repo,*options)
            policy=dict(entry='fixture.py',sources=['source.py'],dependencies=['dependent.py'],dependencyPrefix='fixture-inputs/')
            files=registered_dependencies(policy,{})|{'unrelated.py'}
            for path in sorted(files):
                dest=repo/path
                dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_bytes(canonical(dict(schema='eveos.dex.qualification-observations.v1',
                    fixtures={'demo':policy})) if path==CATALOG else b'x=1\n')
            def commit(message):
                git(repo,'add','.')
                git(repo,'commit','-qm',message)
                return snapshot(repo)
            before,_,entries=commit('Pinned fixture')
            pins={e.path:e.oid for e in entries}
            digest=sha(canonical({path:pins[path] for path in registered_dependencies(policy,pins)}))
            row=dict(id='s',path='source.py',revision=pins['source.py'],advisory={})
            prior=SimpleNamespace(commit=before,context_view=dict(schema=CONTEXT_SCHEMA,contexts=[],memberships=[],links=[]),rows={'s':dict(row,advisory=dict(
                nativeContracts=[dict(fixture='demo',dependenciesSha256=digest)]))})
            (repo/'unrelated.py').write_bytes(b'x=2\n'); unrelated,_,_=commit('Unrelated revision')
            (repo/'dependent.py').write_bytes(b'x=2\n'); dependent,_,_=commit('Registered input revision')
            unchanged=SimpleNamespace(commit=unrelated,rows={'s':row},candidates={'groups':[]},
                context_view=dict(schema=CONTEXT_SCHEMA,contexts=[],memberships=[],links=[]),graph={'commit':unrelated},summary={'advisory':{'runtimeIdentity':'B'}},
                result=lambda **fields:fields)
            prior.graph,prior.candidates,prior.summary={'commit':before},{'groups':[]},{'advisory':{'runtimeIdentity':'A'}}
            with patch('advisory_query.plan',return_value={'candidates':[]}):
                replay=compare(repo,prior,unchanged)
            observed=replay['nativeContractContinuity']['observations'][0]
            self.assertEqual(observed['registeredInputCheck'],'EXACT_REGISTERED_INPUTS_UNCHANGED')
            self.assertEqual(observed['executionComparability'],'NOT_ESTABLISHED')
            self.assertEqual(observed['state'],'HISTORICAL_ONLY')
            self.assertEqual(replay['semanticReuseApproved'],0)
            candidate=SimpleNamespace(path='fixture-inputs/modeled.py',oid='e'*40,mode='120000',kind='blob')
            with patch('snapshot.snapshot',side_effect=[(before,None,entries),(unrelated,None,[*entries,candidate])]):
                modeled=native_contract_changes(prior,unchanged,repo=repo)['observations'][0]
            self.assertEqual(modeled['registeredInputCheck'],'EXACT_REGISTERED_INPUTS_UNCHANGED')
            for target,state in [(unrelated,'EXACT_REGISTERED_INPUTS_UNCHANGED'),
                                 (dependent,'REGISTERED_INPUTS_CHANGED')]:
                current=SimpleNamespace(commit=target,rows={'s':row})
                report=native_contract_changes(prior,current,repo=repo)['observations'][0]
                self.assertEqual(report['state'],'HISTORICAL_ONLY')
                self.assertEqual(report['registeredInputCheck'],state)
                self.assertEqual(report.get('registeredInputChanges'),{'dependent.py':'revised'} if target==dependent else None)
                self.assertFalse(report['currentQualificationCarried'])
            (repo/'dependent.py').unlink()
            missing,_,_=commit('Missing registered input')
            self.assertEqual(native_contract_changes(prior,SimpleNamespace(commit=missing,rows={'s':row}),
                repo=repo)['observations'][0]['registeredInputCheck'],'UNVERIFIED')
            (repo/CATALOG).write_bytes(canonical(dict(schema='eveos.dex.qualification-observations.v1',fixtures={})))
            removed,_,_=commit('Retire fixture registration')
            self.assertEqual(native_contract_changes(prior,SimpleNamespace(commit=removed,rows={'s':row}),
                repo=repo)['observations'][0]['registeredInputCheck'],'REGISTRATION_REMOVED')
            (repo/'dependent.py').write_bytes(b'x=1\n')
            (repo/CATALOG).write_bytes(canonical(dict(schema='eveos.dex.qualification-observations.v1',
                fixtures={'demo':dict(policy,dependencies=['dependent.py','unrelated.py'])})))
            expanded,_,_=commit('Require another already tracked input')
            expanded_observation=native_contract_changes(prior,SimpleNamespace(commit=expanded,rows={'s':row}),repo=repo)['observations'][0]
            self.assertEqual(expanded_observation['registeredInputCheck'],'REGISTERED_INPUTS_CHANGED')
            self.assertEqual(expanded_observation['registeredInputChanges'],{CATALOG:'revised','unrelated.py':'added'})
            prior.rows['s']['advisory']['nativeContracts'][0]['dependenciesSha256']='0'*64
            invalid=native_contract_changes(prior,current,repo=repo)['observations'][0]
            self.assertEqual(invalid['registeredInputCheck'],'UNVERIFIED')
            self.assertNotIn('registeredInputChanges',invalid)

    def test_scope_populations_match_nested_overlapping_membership(self):
        def context(cid,kind='declared-context'):
            return dict(id=cid,label=cid,kind=kind)

        def member(cid,cell,kind='declared-root'):
            return dict(context=cid,cell=cell,kind=kind)

        scope=dict(schema=CONTEXT_SCHEMA,contexts=[context('scope:tools','physical-scope'),
            context('scope:tools/World-Book','physical-scope'),context('parent'),context('child'),context('empty')],
            links=[dict(parent='parent',child='child',kind='declared-containment'),
                   dict(parent='scope:tools',child='scope:tools/World-Book',kind='physical-containment')],
            memberships=[member('scope:tools','shared','physical-location'),member('scope:tools','disconnected','physical-location'),
                member('scope:tools/World-Book','shared','physical-location'),member('child','shared'),member('child','external'),
                member('parent','shared'),member('parent','shared','reachable-candidate')])
        contexts,functional,effective,_=context_index(scope)
        scopes=scoped_memberships(scope,contexts,effective)
        self.assertEqual(scopes['parent'],{'shared','external'})
        self.assertEqual(scopes['scope:tools'],{'shared','disconnected'})
        self.assertFalse(functional.get('disconnected'))
        rows={cid:dict(id=cid,subsystem='fixture',advisory=dict(populations={
            'first-party-line-policy':{'beneficial':1},'direct-suite-reachability':{'unknown':3}}))
            for cid in ('shared','external','disconnected')}
        result=aggregate(list(rows.values()),scopes)
        counts=result['contexts']
        self.assertEqual(counts['scope:tools/World-Book']['direct-suite-reachability']['unknown'],3)
        self.assertEqual(counts['parent']['first-party-line-policy']['eligible'],2)
        self.assertEqual(counts['parent'],scope_bounds(rows[cid] for cid in scopes['parent']))
        self.assertEqual(counts['empty'],{})
        self.assertEqual(result['repository']['first-party-line-policy']['eligible'],3)
        subsystem=result['subsystems']['fixture']
        self.assertEqual((subsystem['first-party-line-policy']['eligible'],subsystem['direct-suite-reachability']['unknown']),(3,9))
        self.assertEqual(result['cellCoverage'],{'first-party-line-policy':3,'direct-suite-reachability':3})
        self.assertIsNone(result['wholeHealthScore'])
class AdvisorySnapshotTests(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root=Path(directory.name)
        self.repo=self.root/'repo'
        self.repo.mkdir()
        for command in [('init','-q'),('config','user.name','Fixture'),('config','user.email','fixture@example.invalid')]:
            git(self.repo,*command)
        self.old=self.commit('Initial')
        self.new=self.commit('Peer birth')

    def commit(self,message):
        (self.repo/'evidence.md').write_text(message,encoding='utf-8')
        git(self.repo,'add','--','evidence.md')
        git(self.repo,'commit','-qm',message)
        return git(self.repo,'rev-parse','HEAD').decode().strip()

    def fixture(self,commit,names,peer=False,*,rewritten=(),stable=False,definition_line=None):
        directory=self.root/commit
        directory.mkdir()
        tree=git(self.repo,'rev-parse',commit+'^{tree}').decode().strip()
        identity=dict(commit=commit,tree=tree)
        rows=[dict(id=name,path=f'fixture/{name}.js',revision='r-'+name+('-new' if name in rewritten else ''),
                   subsystem='fixture',category='source-candidate',advisory=dict(populations={},
                   symbols=[dict(name='restorePlayback',line=6)] if name=='scheduler' else []))
              for name in names]
        graph=dict(schema=GRAPH_SCHEMA,**identity,nodes=[{key:value for key,value in row.items() if key!='advisory'}
                   for row in rows],groups=[],edges=[dict(source='consumer',target='scheduler',kind='js-module-candidate')])
        contexts=dict(schema=CONTEXT_SCHEMA,**identity,contexts=[dict(id='context',label='Queue',kind='declared')],links=[],
                      memberships=[dict(context='context',cell=name,kind='declared-member') for name in names])
        groups=[dict(id='shape',kind='exact-definition',members=['scheduler','peer'])] if peer else []
        if definition_line is not None:
            groups[0]['definitions']=[dict(cell='scheduler',line=definition_line,endLine=8,symbol='schedule')]
        if stable: groups.append(dict(id='stable',kind='exact-definition',members=['helper','stable']))
        artifacts={'cell-scorecard.jsonl':b''.join(canonical(row) for row in rows),'graph.json':canonical(graph),
                   'contexts.json':canonical(contexts),'advisory-candidates.json':canonical(dict(groups=groups,deprecations=[]))}
        for name,raw in artifacts.items():
            (directory/name).write_bytes(raw)
        summary=canonical(dict(**identity,activeCells=len(rows),advisory=dict(schema=SCHEMA,health=dict(contexts={})),
                               artifactHashes={name:sha(raw) for name,raw in artifacts.items()}))
        (directory/'summary.json').write_bytes(summary)
        return directory,sha(summary)

    def test_callable_site_readback_exact_utf16_and_independent_cap(self):
        from test_advisory_controls import test_callable_site_readback_exact_utf16_and_independent_cap
        test_callable_site_readback_exact_utf16_and_independent_cap(self)

    def test_queries_reuse_identity_and_peer_birth_without_import(self):
        old_args=self.repo,self.old,*self.fixture(self.old,('scheduler','consumer'))
        with patch('snapshot.git',wraps=git) as reads: old=View(*old_args)
        self.assertEqual([call.args[1] for call in reads.call_args_list],['show'])
        new=View(self.repo,self.new,*self.fixture(self.new,('scheduler','consumer','peer'),peer=True))
        self.assertEqual(new.search('Where is playback restored?',context='Queue')['results'][0]['id'],'scheduler')
        profile=new.profile('fixture/scheduler.js',6)
        self.assertEqual(profile['callableSiteReview']['state'],'NO_REPORTED_CALLABLE_GROUPS')
        self.assertEqual(profile['callableSiteReview']['sitesReturned'],0)
        self.assertEqual(profile['consumers'][0]['id'],'consumer')
        self.assertEqual(profile['definitionPeerReview'][0]['state'],'DEFINITION_SITE_PROVENANCE_UNAVAILABLE')
        self.assertEqual(new.context('Queue',6)['members'],3)
        self.assertEqual(new.retirement('scheduler',6)['affected'][0]['id'],'consumer')
        self.assertEqual(new.retirement('scheduler',6)['relatedPeerCells'],1)
        self.assertEqual(new.retirement('scheduler',6)['fileUseReview']['qualificationDeclarations'],[])
        self.assertEqual(new.retirement('scheduler',6)['closure'],'UNPROVEN')
        self.assertEqual({row['id'] for row in compare(self.repo,old,new)['advisoryPeers']},{'scheduler','peer'})

    def test_unchanged_shape_group_rechecks_only_peers_of_a_revised_member(self):
        names=('scheduler','consumer','peer','helper','stable')
        older=View(self.repo,self.old,*self.fixture(self.old,names,peer=True,stable=True))
        newer=View(self.repo,self.new,*self.fixture(self.new,names,peer=True,stable=True,rewritten=('peer',)))
        delta=compare(self.repo,older,newer)
        self.assertEqual((delta['changedAdvisoryGroups'],delta['refreshedAdvisoryGroups']),(1,1))
        self.assertEqual({row['id'] for row in delta['advisoryPeers']},{'scheduler','peer'})
        self.assertEqual(delta['semanticReuseApproved'],0)

    def test_stable_membership_rechecks_changed_observation_payload_only(self):
        names=('scheduler','consumer','peer','helper','stable')
        older=View(self.repo,self.old,*self.fixture(self.old,names,peer=True,stable=True,definition_line=6))
        newer=View(self.repo,self.new,*self.fixture(self.new,names,peer=True,stable=True,definition_line=7))
        delta=compare(self.repo,older,newer)
        self.assertEqual((delta['candidateImpactCount'],delta['changedAdvisoryGroups'],
                          delta['refreshedAdvisoryGroups']),(0,1,1))
        self.assertEqual({row['id']:row['reasons'] for row in delta['advisoryPeers']},
                         {cid:['exact-definition','group-observation-changed'] for cid in ('scheduler','peer')})
        self.assertEqual(delta['semanticReuseApproved'],0)

    def test_discovery_surfaces_exact_fixture_contract_without_claiming_ownership(self):
        view=View(self.repo,self.old,*self.fixture(self.old,('scheduler','consumer')))
        view.rows['scheduler']['advisory']['nativeContracts']=[dict(fixture='emergency-storage-fallback',gate='example',
            scope='Fixture exercised a registered fallback')]
        result=view.search('where is emergency storage fallback',limit=2)['results'][0]
        self.assertEqual(result['id'],'scheduler')
        self.assertEqual(result['matched']['fixture'],['emergency','fallback','storage'])
        self.assertEqual(result['fixtureContracts'][0]['gate'],'example')
        self.assertNotEqual(result['responsibility'],'owner-candidate')

    def test_attacks_on_hash_bound_snapshot_are_held(self):
        directory,pin=self.fixture(self.old,('scheduler','consumer'))
        with self.assertRaisesRegex(ValueError,'stale'):
            View(self.repo,self.new,directory,pin)
        with self.assertRaisesRegex(ValueError,'summary digest'):
            View(self.repo,self.old,directory,'0'*64)
        (directory/'graph.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError,'artifact digest'):
            View(self.repo,self.old,directory,pin)

    def test_replay_producer_finding_and_reject_changed_evidence(self):
        view=View(self.repo,self.old,*self.fixture(self.old,('scheduler','consumer')))
        evidence=self.root/'proof.json'
        evidence.write_bytes(b'{}')
        proof=dict(path=evidence.name,sha256=sha(b'{}'))
        plan=self.root/'plan.json'
        binding=dict(path='fixture/scheduler.js',revision='r-scheduler')
        notes={key:'Scoped fixture observation requiring review.' for key in (
            'population','responsibilities','contracts','sideEffects','platformLimits','uncertainty','nextAction')}
        item=dict(key='fixture-overlap',clause='dup-code',cells=[binding],tests=[],
                  disposition='unresolved',confidence='unknown',criticality='unreviewed',proofs=[proof],**notes)
        scope=dict(schema=INVESTIGATION_SCHEMA,commit=view.commit,tree=view.tree,
                   scorecardSha256=view.scorecard_sha256,items=[item])
        plan.write_bytes(canonical(scope))
        result=review(self.repo,view,plan,self.root)
        self.assertEqual(result['authority'],'PRODUCER_ADVISORY')
        self.assertEqual(result['findings'][0]['consumerCandidates'][0]['id'],'consumer')
        self.assertEqual(result,review(self.repo,view,plan,self.root))
        interface=dict(item,key='fixture-interface',clause='contract-divergence',disposition='compatible-interface',
                       confidence='bounded-static',cells=[binding,dict(path='fixture/consumer.js',revision='r-consumer')])
        interface_scope=dict(scope,items=[interface])
        plan.write_bytes(canonical(interface_scope))
        compared=review(self.repo,view,plan,self.root)
        self.assertEqual(compared['findings'][0]['state'],'SUPPORTED_FINDING')
        self.assertEqual((compared['authority'],compared['admission']),('PRODUCER_ADVISORY','HELD'))
        for invalid in (dict(interface,cells=[binding]),dict(interface,confidence='unknown'),
                        dict(interface,clause='dup-code')):
            plan.write_bytes(canonical(dict(scope,items=[invalid])))
            with self.assertRaisesRegex(ValueError,'Bounded compatibility'):
                review(self.repo,view,plan,self.root)
        plan.write_bytes(canonical(scope))
        evidence.write_bytes(b'{"altered": true}')
        with self.assertRaisesRegex(ValueError,'digest differs'):
            review(self.repo,view,plan,self.root)
        proof['path']='../proof.json'
        plan.write_bytes(canonical(scope))
        with self.assertRaisesRegex(ValueError,'path or digest'):
            review(self.repo,view,plan,self.root)
